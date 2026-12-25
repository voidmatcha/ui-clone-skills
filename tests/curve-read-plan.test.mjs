import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { checkTimes } from '../skills/visual-debug/scripts/motion-fit/read-plan.mjs';
import { recordedClock } from '../skills/visual-debug/scripts/motion-fit/readback.js';

const root = fileURLToPath(new URL('..', import.meta.url));
const cli = join(root, 'skills/visual-debug/scripts/motion-fit/cli.mjs');
const budget = 0.5;

const answers = new Map();
function workspace(t) {
  const dir = mkdtempSync(join(tmpdir(), 'turn-coverage-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  let serial = 0;
  // Each call writes its own files. A schedule is the plan declared before the reads.
  return function invoke(train, held, schedule, { program = [cli, '--motion'] } = {}) {
    const args = [...program];
    // The same files give the same report, so a repeated question starts no second process.
    const key = JSON.stringify([args, train, held, schedule]);
    if (answers.has(key)) return JSON.parse(answers.get(key));
    const stem = join(dir, String(serial++));
    if (held) {
      writeFileSync(stem + '-held.json', JSON.stringify(held));
      args.push('--holdout', stem + '-held.json');
    }
    if (schedule) {
      writeFileSync(stem + '-plan.json', JSON.stringify(schedule));
      args.push('--schedule', stem + '-plan.json');
    }
    const job = spawnSync(process.execPath, [...args, '-'], { input: JSON.stringify(train), encoding: 'utf8' });
    const answer = { exit: job.status, stderr: job.stderr, report: job.stdout ? JSON.parse(job.stdout) : null };
    answers.set(key, JSON.stringify(answer));
    return answer;
  };
}

const step = 150,
  intervals = 24,
  duration = step * intervals;
const base = (ms) => 64 * Math.sin((Math.PI * ms) / duration) ** 2 * (1 + 0.25 * Math.sin((2 * Math.PI * ms) / duration));
const trainTimes = Array.from({ length: intervals + 1 }, (_, i) => i * step);
const reader = (curve, subjectKey, extra = (ms) => ({ readbackMs: ms, resolutionMs: 1 })) =>
  (ms) => ({ ms, px: curve(ms), subjectKey, ...extra(ms) });
// Declared before any read: the suggested checks plus every multiple of the gap.
const planned = (checks, maxGapMs, end = duration) =>
  [...new Set([
    ...checks,
    ...(maxGapMs ? Array.from({ length: end / maxGapMs }, (_, i) => i * maxGapMs).filter((ms) => ms % step) : []),
  ])].sort((a, b) => a - b);


















test('a planned time stays readable on an inexact tick and through the seconds round trip', () => {
  const accepted = (rows) => {
    try {
      recordedClock(rows);
      return true;
    } catch {
      return false;
    }
  };
  // A list of counts gives uneven spacing: each interval takes the next entry.
  const withheld = (count, tick, start, native = false) => {
    const total = (i) => (Array.isArray(count) ? Array.from({ length: i }, (_, j) => count[j % count.length]).reduce((a, b) => a + b, 0) : i * count);
    const read = (ms) => ({ ms, px: 0, readbackMs: native ? (ms / 1000) * 1000 : ms, resolutionMs: tick });
    const rows = Array.from({ length: 25 }, (_, i) => ({ ...read(start + total(i) * tick), px: 137 * ((u) => 4 * u * (1 - u))(total(i) / total(24)) }));
    const label = [count, tick, start, native].join(' ');
    assert.ok(accepted(rows), label);
    const checks = checkTimes(rows);
    for (const [i, ms] of checks.entries()) {
      if (ms === null) continue;
      const a = rows[i],
        b = rows[i + 1],
        ticksInGap = Math.round((b.ms - a.ms) / tick),
        k = Math.round((ms - a.ms) / tick);
      // On the tick lattice, two ticks clear of both reads, and in the middle quarter of the gap rounded
      // outward, on exact and inexact ticks alike.
      assert.ok(Math.abs((ms - a.ms) / tick - k) < 1e-6, label);
      assert.ok(k >= 2 && ticksInGap - k >= 2, label);
      assert.ok(k >= Math.floor((3 * ticksInGap) / 8) && k <= Math.ceil((5 * ticksInGap) / 8), label);
    }
    // Reading every planned time as planned never makes the clock guard refuse the recording.
    const reads = checks.filter((ms) => ms !== null).map(read);
    assert.ok(accepted([...rows, ...reads].sort((a, b) => a.ms - b.ms)), label);
    return checks.length - reads.length;
  };
  const inexact = [1000 / 60, 1000 / 120, 0.1, 0.001];
  // Whole-tick gaps are withheld under four ticks and planned from four, on exact and inexact ticks alike.
  for (const tick of [...inexact, 1, 2.5, 0.25])
    for (const start of [0, 1000]) {
      assert.equal(withheld(3, tick, start), 24, '3 ' + tick);
      for (const count of [4, 5, 6, 7, 8, 12, 16, 50, 200]) assert.equal(withheld(count, tick, start), 0, count + ' ' + tick);
    }
  // Uneven spacing follows the same rule gap by gap: only the gaps under four ticks lose their time.
  for (const tick of inexact) {
    assert.equal(withheld([6, 7, 6, 8, 7], tick, 1000), 0);
    assert.equal(withheld([4, 5, 4, 6, 5], tick, 1000), 0);
    assert.equal(withheld([4, 3, 4, 5, 4], tick, 1000), 5);
  }
  // On a 1 ms clock a request can read back a fraction early. A time one tick before the next
  // read was refused there. No planned time is.
  for (const start of [2000, 63, 4025])
    for (const count of [3, 4, 5, 6, 7, 8, 11]) assert.equal(withheld(count, 1, start, true), count < 4 ? 24 : 0, start + ' ' + count);
});
test('rotation follows the gap, not how a tick rounds, and the margin is a tick and a half', () => {
  const phase = (Math.sqrt(5) - 1) / 2;
  const band = (count) => [Math.max(2, Math.floor((3 * count) / 8)), Math.min(Math.ceil((5 * count) / 8), count - 2)];
  const rotated = (count, i) => {
    const [lo, hi] = band(count);
    return lo + Math.floor((((i + 1) * phase) % 1) * (hi - lo + 1));
  };
  const planned = (times, tick) => {
    const end = times.at(-1) - times[0];
    const rows = times.map((ms) => ({ ms, px: 137 * ((u) => 4 * u * (1 - u))((ms - times[0]) / end), ...(tick && { resolutionMs: tick }) }));
    return { rows, checks: checkTimes(rows) };
  };
  for (const tick of [1000 / 60, 1000 / 120, 1000 / 144, 0.1, 0.005, 0.001, 1, 0.25])
    for (const count of [8, 9, 10, 12, 13, 16])
      for (const offset of [0, 252, 1000, 99991])
        for (const times of [
          Array.from({ length: 25 }, (_, i) => (offset + count * i) * tick),
          Array.from({ length: 25 }, (_, i) => offset * tick + i * count * tick),
        ]) {
          const { rows, checks } = planned(times, tick),
            ticks = checks.map((ms, i) => Math.round((ms - rows[i].ms) / tick)),
            label = [tick, count, offset].join(' ');
          // Three eighths of 8 or 16 ticks is a whole number. A quotient that comes out just under or over
          // it on an inexact tick must not move the band: every clock plans the same ticks.
          assert.deepEqual(ticks, ticks.map((_, i) => rotated(count, i)), label);
          assert.ok(new Set(ticks).size >= 3, label);
        }
  // Without a declared tick the time is the plain 61.8% point, whatever the spacing or the start.
  const uneven = planned(Array.from({ length: 25 }, (_, i) => 123456.75 + i * 40 + (i % 3) * 7.3));
  assert.deepEqual(uneven.checks, uneven.rows.slice(1).map((b, i) => uneven.rows[i].ms + (b.ms - uneven.rows[i].ms) * phase));
  // Off the tick lattice the last usable tick still needs more than a tick and a half on both sides.
  const ticksOf = (count) =>
    planned(Array.from({ length: 25 }, (_, i) => i * count), 1)
      .checks.slice(0, 6)
      .map((ms, i) => Math.round(ms - i * count));
  assert.deepEqual(ticksOf(7.7), [4, 2, 5, 3, 2, 4]);
  assert.deepEqual(ticksOf(4.75), [3, 2, 3, 2, 2, 3]);
  assert.deepEqual(ticksOf(4.4), [2, 2, 2, 2, 2, 2]);
  assert.deepEqual(ticksOf(3.6), [2, 2, 2, 2, 2, 2]);
  // The margin is a tick and a half and no less: 3.45 ticks would leave 1.45 on the right.
  for (const count of [3.4, 3.45, 3.5])
    assert.ok(planned(Array.from({ length: 25 }, (_, i) => i * count), 1).checks.every((ms) => ms === null), String(count));
  // The larger of two declared resolutions is the tick, whichever side of the gap declares it.
  const twoTicks = Array.from({ length: 25 }, (_, i) => ({ ms: i * 40, px: 137 * ((u) => 4 * u * (1 - u))(i / 24), resolutionMs: i % 2 ? 5 : 1 }));
  assert.deepEqual(checkTimes(twoTicks).slice(0, 6), [20, 55, 105, 140, 175, 225]);
  // A gap a whole number of ticks and a half wide keeps every check, on exact and inexact ticks, and no time
  // is planned closer than the margin.
  for (const count of [4.5, 5.5, 6.5, 7.5, 12.5])
    for (const tick of [1000 / 60, 1000 / 120, 0.1, 1]) {
      const { rows, checks } = planned(Array.from({ length: 25 }, (_, i) => i * count * tick), tick);
      for (const [i, ms] of checks.entries())
        assert.ok(ms !== null && Math.min(ms - rows[i].ms, rows[i + 1].ms - ms) > 1.5 * tick + 1e-6, count + ' ' + tick + ' ' + i);
    }
});
test('a clock refusal names a read behind it', (t) => {
  const invoke = workspace(t);
  const curve = (ms) => 64 * Math.sin((Math.PI * (ms - 1000)) / 72) ** 2;
  const fit = Array.from({ length: 25 }, (_, i) => 1000 + i * 3);
  const native = reader(curve, 'dot', (ms) => ({ readbackMs: (ms / 1000) * 1000, resolutionMs: 1 }));
  const exact = reader(curve, 'dot');
  // Three ticks per gap leave no clear tick, so nothing is planned. These reads are chosen by hand.
  assert.ok(checkTimes(fit.map(exact)).every((ms) => ms === null));
  const checks = fit.slice(0, -1).map((ms) => ms + 2);
  assert.equal(invoke(fit.map(exact), checks.map(exact)).exit, 0);
  // Requests one declared tick apart can read back a fraction closer.
  assert.ok(native(1003).readbackMs - native(1002).readbackMs < 1);
  {
    const refused = invoke(fit.map(native), checks.map(native));
    assert.equal(refused.exit, 1);
    assert.equal(refused.report, null);
    assert.match(refused.stderr, /^Conflicting recorded clock evidence: in \d+ pair\(s\) the requests are a full resolutionMs apart/);
    assert.match(refused.stderr, /seconds round trip/);
  }
  // A readback that is not the request or its round trip is a source that moved or a clock that rounds.
  const drift = checks.map(exact);
  drift[2].readbackMs += 0.25;
  drift[5].readbackMs += 3;
  assert.equal(invoke(fit.map(exact), drift).stderr.trim(),
    'Conflicting recorded clock evidence: 2 of 49 readbacks are neither the requested time nor its seconds round trip, for example 1008.25 for 1008 ms. ' +
      'The source may have kept moving, its clock may round, or the readback is not in elapsed milliseconds.');
  // A native round trip is not counted, so the number is that of the readbacks that need an explanation.
  const mixed = checks.map(native);
  mixed[2].readbackMs = 0;
  assert.match(invoke(fit.map(exact), mixed).stderr, /: 1 of 49 readbacks are neither .* for example 0 for 1008 ms\./);
  // Requests that are themselves closer than the declared resolution are named as such.
  const tooClose = 'Conflicting recorded clock evidence: the requests at 1002 and 1002.5 ms are closer than the declared resolutionMs.';
  const close = [...checks.map(exact), exact(1002.5)].sort((a, b) => a.ms - b.ms);
  assert.equal(invoke(fit.map(exact), close).stderr.trim(), tooClose);
  // A training time requested again as a holdout is a collision, with or without clock fields.
  const bare = ({ ms, px, subjectKey }) => ({ ms, px, subjectKey });
  for (const again of [[1006, 1009].map(exact), [1006, 1009].map(exact).map(bare)]) {
    const repeated = invoke(fit.map(native), again);
    assert.equal(repeated.exit, 1);
    assert.equal(repeated.stderr.trim(), 'Conflicting recorded clock evidence: 1006 ms in the --holdout rows and 1006 ms in the training rows');
  }
  // A missing readback leaves requests closer than the declared tick. That is no round trip.
  const unread = [...checks.map(exact), { ms: 1002.5, px: curve(1002.5), subjectKey: 'dot', resolutionMs: 1 }];
  assert.equal(invoke(fit.map(exact), unread.sort((a, b) => a.ms - b.ms)).stderr.trim(), tooClose);
  // A tick declared on the holdout alone still separates full-tick requests from the round trip.
  const undeclared = fit.map(native).map(({ resolutionMs, ...row }) => row);
  assert.match(invoke(undeclared, checks.map(native)).stderr, /^Conflicting recorded clock evidence: in \d+ pair\(s\)/);
  // The path without --motion refuses the same recording with the same wording.
  const track = [...fit.map(native), ...checks.map(native)].sort((a, b) => a.ms - b.ms);
  const still = invoke(track, null, null, { program: [cli] });
  assert.equal(still.exit, 1);
  assert.match(still.stderr, /^Conflicting recorded clock evidence: in \d+ pair\(s\)/);
  // A holdout that is not a flat sample array is never explained.
  const step = Array.from({ length: 73 }, (_, i) => native(1000 + i));
  const nested = { samples: [1020.4, 1020.6].map((ms) => ({ ...exact(ms), readbackMs: 1020 })) };
  const wrapped = invoke(step, nested);
  assert.equal(wrapped.exit, 1);
  assert.doesNotMatch(wrapped.stderr, /round trip|No request collided/);
});
test('a refusal names close and colliding requests, and stays bare for wrapped ones', (t) => {
  const invoke = workspace(t);
  const curve = (ms) => 64 * Math.sin((Math.PI * (ms - 1000)) / 72) ** 2;
  const native = reader(curve, 'dot', (ms) => ({ readbackMs: (ms / 1000) * 1000, resolutionMs: 1 }));
  const bare = (ms) => ({ ms, px: 0, subjectKey: 'dot' });
  const back = (ms) => ({ ...bare(ms), readbackMs: (ms / 1000) * 1000 });
  // Training reads one tick apart are refused on their own, with the explanation.
  const steps = Array.from({ length: 73 }, (_, i) => native(1000 + i));
  assert.match(invoke(steps).stderr, /No request collided/);
  // A pair narrowed by the round trip never hides one that was requested too close.
  for (const [held, why] of [
    [[native(1002.5), native(1010.5)], ': the requests at 1002 and 1002.5 ms are closer than the declared resolutionMs.'],
    [[bare(2000), bare(2000)], ''],
    [[back(63), back(63.00000000000001)], ': the requests at 63 and 63.00000000000001 ms returned the same time.'],
    [{ ms: 2000, samples: [] }, ''],
  ]) {
    const refused = invoke(steps, held);
    assert.equal(refused.exit, 1);
    assert.equal(refused.stderr.trim(), 'Conflicting recorded clock evidence' + why, JSON.stringify(held));
  }
});

test('rotated reads show a cycle that one shared tick would hide', (t) => {
  const invoke = workspace(t);
  const arc = (ms) => 64 * Math.sin((Math.PI * ms) / 4800) ** 2;
  // Zero at every training read and at every even tick between them.
  const hidden = (ms) => arc(ms) + 20 * Math.sin((Math.PI * 100 * ms) / 200);
  const train = Array.from({ length: 25 }, (_, i) => i * 200).map(reader(arc, 'dot'));
  const checks = checkTimes(train);
  assert.deepEqual(checks.slice(0, 4), [106, 287, 518, 699]);
  const verdict = (times, curve) => {
    const { exit, report } = invoke(train, times.map(reader(curve, 'dot')));
    return [report.holdout.status, exit];
  };
  assert.deepEqual(verdict(checks, arc), ['within-budget', 0]);
  assert.deepEqual(verdict(checks, hidden), ['over-budget', 3]);
  assert.deepEqual(verdict(checks.map((_, i) => i * 200 + 106), hidden), ['within-budget', 0]);
});

test('coverage tells a missing read from a seconds round trip and never moves the verdict', (t) => {
  const invoke = workspace(t);
  const end = 4500, fit = Array.from({ length: end / step + 1 }, (_, i) => i * step);
  const curve = (ms) => 64 * Math.sin((Math.PI * ms) / end) ** 2;
  const exact = reader(curve, 'card', (ms) => ({ readbackMs: ms, resolutionMs: 0.001 }));
  const native = reader(curve, 'card', (ms) => ({ readbackMs: (ms / 1000) * 1000, resolutionMs: 0.001 }));
  const times = planned(checkTimes(fit.map(exact)), 25, end), fewer = times.filter((ms) => ms !== 2025);
  // The same requests on a clock that reports through seconds.
  assert.equal(native(4025).readbackMs - native(4000).readbackMs, 25.000000000000455);
  for (const [read, holdout, maxGapMs, status, exit, reasons] of [
    [exact, times, 25, 'within-budget', 0, []],
    [native, times, 25, 'partial', 3, ['native-round-trip-excess']],
    [exact, fewer, 25, 'partial', 3, ['gap-over-declared-limit']],
    [native, fewer, 25, 'partial', 3, ['gap-over-declared-limit', 'native-round-trip-excess']],
  ]) {
    const run = invoke(fit.map(read), holdout.map(read), { fit, holdout, ...(maxGapMs && { maxGapMs }) });
    const cover = run.report.readCoverage, label = [status, ...reasons].join(' ');
    assert.deepEqual([run.report.holdout.status, run.exit, cover.reasons], [status, exit, reasons], label);
    assert.equal(cover.status, reasons.length ? 'unmeasured' : 'read-to-declared-gap', label);
    assert.equal(cover.widestUnobservedMs > 25, holdout === fewer, label);
    assert.equal(cover.nativeRoundTripOnly > 0, reasons.includes('native-round-trip-excess'), label);
    assert.equal(cover.diagnosticOnly, true);
  }
  // Without a declared gap the default report stays as it is, and --explain names what is unmeasured.
  const [bare, told] = [[], ['--explain']].map((flags) => invoke(fit.map(exact), times.map(exact), null, { program: [cli, '--motion', ...flags] }));
  assert.deepEqual([bare.exit, 'readCoverage' in bare.report, told.exit], [0, false, 0]);
  assert.deepEqual([told.report.readCoverage.status, told.report.readCoverage.reasons], ['unmeasured', ['max-gap-undeclared']]);
});
