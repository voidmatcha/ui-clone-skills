import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { checkTimes } from '../skills/visual-debug/scripts/motion-fit/read-plan.mjs';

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

test('a read schedule is searched far enough on fine clocks and long gaps', (t) => {
  const invoke = workspace(t);
  const plan = (train, width) => invoke(train, null, null, { program: [cli, '--motion', '--max-gap-ms', String(width)] }).report.checkPlan;
  const rising = (u) => 60 * (u + 0.05 * Math.sin(2 * Math.PI * u));
  const arch = (u) => 137 * 4 * u * (1 - u);
  const track = (gaps, tick, start, curve) => {
    let k = 0;
    const times = [start, ...gaps.map((gap) => start + (k += gap) * tick)];
    const end = times.at(-1) - start;
    return { times, read: (ms) => ({ ms, px: curve((ms - start) / end), subjectKey: 'dot', readbackMs: ms, resolutionMs: tick }) };
  };
  const longGap = (count, at, gap, wide) => Array.from({ length: count }, (_, i) => (i === at ? wide : gap));
  for (const [gaps, tick, start, curve, width, status, reads, maxGapMs = width] of [
    // Near 1.7e12 ms a double holds quarters of a microsecond. A part of exactly the width can then read back
    // wider, so parts one tick under it are needed, and the clock guard wants three ticks between reads, also
    // beside a training time.
    [longGap(11, 10, 1223, 3294), 0.005, 1700000573113, rising, 0.025, 'meets-request', 3864],
    [longGap(11, 5, 1223, 3294), 0.005, 1700000573113, rising, 0.025, 'meets-request', 3863],
    // A width between two whole ticks on a long side: the fewest parts are far from the first count that meets it.
    [longGap(11, 5, 948, 3465), 0.01, 1700000636504, rising, 4.9546915125101805 * 0.01, 'meets-request', 3318],
    [Array(24).fill(12.5), 1, 0, arch, 3.75, 'meets-request', 91],
    // Nothing meets a width under a tick. The narrowest parts are printed, however many parts were asked for,
    // and also where the first narrowest split leaves a read too near the training time.
    [Array(24).fill(200), 1, 0, arch, 0.01, 'wider-than-requested', 2363, 3],
    [Array(12).fill(77.51), 0.005, 1.7e12, rising, 0.005, 'wider-than-requested', 287, 0.02001953125],
    // A schedule file holds 4096 holdout times, and this plan has exactly that many.
    [Array(8).fill(1027), 1, 0, arch, 2, 'wider-than-requested', 4096, 3],
  ]) {
    const { times, read } = track(gaps, tick, start, curve);
    const train = times.map(read);
    const printed = plan(train, width);
    const label = [gaps.length, tick, start, width].join(' ');
    assert.deepEqual([printed.status, printed.reads, printed.schedule?.holdout.length, printed.schedule?.maxGapMs], [status, reads, reads, maxGapMs], label);
    const held = printed.schedule.holdout.map(read);
    const { exit, report } = invoke(train, held, printed.schedule);
    // Straight lines over the long gap can miss the budget. That verdict is the same without the diagnostic.
    assert.notEqual(exit, 1, label);
    assert.equal(exit, invoke(train, held, printed.schedule).exit, label);
    assert.equal(report.readCoverage.status, 'read-to-declared-gap', label);
    assert.deepEqual(report.readCoverage.reasons, [], label);
  }
  // A side that must pass the limit is not built first. The first of these plans would need over a million reads.
  for (const [gap, tick, width] of [[200_000, 0.001, 0.003], [1000, 0.001, 0.005]]) {
    const fine = track(Array(24).fill(gap), tick, 0, arch);
    const job = spawnSync(process.execPath, [cli, '--motion', '--max-gap-ms', String(width), '-'], { input: JSON.stringify(fine.times.map(fine.read)), encoding: 'utf8', timeout: 20_000 });
    assert.equal(job.status, 0);
    assert.equal(JSON.parse(job.stdout).checkPlan.status, 'too-many-reads');
  }
});

test('a read schedule for a stated width is printed before any read and holds when read as printed', (t) => {
  const invoke = workspace(t);
  const plan = (train, width) => invoke(train, null, null, { program: [cli, '--motion', '--max-gap-ms', String(width)] });
  const arc = (end, start = 0) => (ms) => 137 * 4 * ((ms - start) / end) * (1 - (ms - start) / end);
  const fit = Array.from({ length: 25 }, (_, i) => i * 200);
  for (const native of [false, true]) {
    const read = reader(arc(4800), 'dot', (ms) => ({ readbackMs: native ? (ms / 1000) * 1000 : ms, resolutionMs: 1 }));
    const train = fit.map(read);
    const bare = invoke(train);
    const { exit, report } = plan(train, 50);
    // The flag adds one block and changes nothing else, the exit code included.
    const { checkPlan, ...rest } = report;
    assert.equal(exit, bare.exit);
    assert.deepEqual(rest, bare.report);
    assert.equal(checkPlan.status, 'meets-request');
    assert.equal(checkPlan.requestedMaxGapMs, 50);
    assert.equal(checkPlan.gapsWiderThanRequested, 0);
    assert.equal(checkPlan.diagnosticOnly, true);
    const { fit: declaredFit, holdout, maxGapMs } = checkPlan.schedule;
    assert.deepEqual(declaredFit, fit);
    assert.equal(maxGapMs, 50);
    assert.equal(holdout.length, checkPlan.reads);
    // Every library check time is in the plan. The rest are whole ticks, two or more from any other read.
    // They form a grid of the stated width through each check: 106 in the first gap, 287 in the second.
    assert.ok(checkTimes(train).every((ms) => holdout.includes(ms)));
    assert.deepEqual(holdout.slice(0, 7), [6, 56, 106, 156, 237, 287, 337]);
    // The grid moves with the rotated check, so its place inside the gap differs from gap to gap.
    const phases = new Set(checkTimes(train).map((ms) => (ms % 200) % 50));
    assert.ok(phases.size >= 16);
    const all = [...fit, ...holdout].sort((a, b) => a - b);
    assert.ok(all.every((ms, i) => !i || (Number.isInteger(ms) && ms - all[i - 1] >= 2 && ms - all[i - 1] <= 50)));
    // Read as printed: not refused, complete, and the primary verdict is what it is without the schedule.
    const held = holdout.map(read);
    const checked = invoke(train, held, checkPlan.schedule);
    assert.equal(checked.stderr, '');
    assert.equal(checked.exit, 0);
    assert.equal(checked.report.holdout.status, 'within-budget');
    assert.equal(checked.report.readCoverage.status, 'read-to-declared-gap');
    assert.deepEqual(checked.report.readCoverage.reasons, []);
    assert.equal(checked.report.readCoverage.declaredMaxGapMs, 50);
    assert.ok(checked.report.readCoverage.widestUnobservedMs <= 50);
    assert.equal(checked.report.readCoverage.diagnosticOnly, true);
    // A departure as long as the declared width is read wherever it starts. A shorter one can fall between reads.
    for (const from of [237, 1500.5, 3333, 4700]) {
      const wide = (ms) => arc(4800)(ms) + (ms >= from && ms <= from + 50 ? 6 : 0);
      const seen = invoke(train, holdout.map(reader(wide, 'dot', (ms) => ({ readbackMs: native ? (ms / 1000) * 1000 : ms, resolutionMs: 1 }))), checkPlan.schedule);
      assert.equal(seen.report.holdout.status, 'over-budget', String(from));
      assert.equal(seen.exit, 3);
    }
    const gap = all.findIndex((ms, i) => i && ms - all[i - 1] >= 40);
    const narrow = (ms) => arc(4800)(ms) + (ms > all[gap - 1] + 1 && ms < all[gap] - 1 ? 6 : 0);
    const missed = invoke(train, holdout.map(reader(narrow, 'dot', (ms) => ({ readbackMs: native ? (ms / 1000) * 1000 : ms, resolutionMs: 1 }))), checkPlan.schedule);
    assert.equal(missed.report.readCoverage.status, 'read-to-declared-gap');
    assert.equal(missed.report.readCoverage.widestUnobservedMs >= 40, true);
  }

  // A width the clock cannot meet is not declared. The plan says what its reads do reach.
  const frame = 1000 / 60;
  const frames = Array.from({ length: 25 }, (_, i) => i * 12 * frame);
  const onFrames = reader(arc(frames.at(-1)), 'dot', (ms) => ({ readbackMs: (ms / 1000) * 1000, resolutionMs: frame }));
  const coarse = plan(frames.map(onFrames), 20).report.checkPlan;
  assert.equal(coarse.status, 'wider-than-requested');
  assert.equal(coarse.gapsWiderThanRequested, 24);
  assert.ok(coarse.schedule.maxGapMs > 3 * frame - 1e-9 && coarse.schedule.maxGapMs < 3 * frame + 1e-9);
  const coarseRead = invoke(frames.map(onFrames), coarse.schedule.holdout.map(onFrames), coarse.schedule);
  assert.equal(coarseRead.exit, 0);
  assert.equal(coarseRead.report.readCoverage.status, 'read-to-declared-gap');
  assert.equal(coarseRead.report.readCoverage.declaredMaxGapMs, coarse.schedule.maxGapMs);
  // Three frames are exactly 50 ms in some places and one unit in the last place more in others. A request for
  // 50 ms is met only where the clock gives exactly that, and the difference is declared, not absorbed.
  const fifty = plan(frames.map(onFrames), 50).report.checkPlan;
  assert.equal(fifty.status, 'wider-than-requested');
  assert.ok(fifty.schedule.maxGapMs > 50 && fifty.schedule.maxGapMs - 50 < 1e-9);
  assert.ok(fifty.gapsWiderThanRequested > 0 && fifty.gapsWiderThanRequested < 24);
  // A step wider than a quarter of the gap cannot rotate through itself: the sides get equal parts instead.
  const halfGap = plan(fit.map(reader(arc(4800), 'dot')), 100).report.checkPlan;
  assert.equal(halfGap.status, 'meets-request');
  assert.deepEqual(halfGap.schedule.holdout.slice(0, 4), [53, 106, 287, 344]);
  // The stated width decides, not the step that happens to be tried: one tick over a quarter is equal parts.
  const overQuarter = plan(fit.map(reader(arc(4800), 'dot')), 51).report.checkPlan;
  assert.deepEqual(overQuarter.schedule.holdout.slice(0, 4), [35, 71, 106, 153]);
  // A width of six 0.1 ms ticks divides out as 5.999…, and still counts as six: the grid steps by six
  // where six ticks read back inside the width, and by five where they come out a fraction over.
  const tenths = Array.from({ length: 25 }, (_, i) => i * 28 * 0.1);
  const onTenths = reader(arc(tenths.at(-1)), 'dot', (ms) => ({ readbackMs: ms, resolutionMs: 0.1 }));
  const sixTicks = plan(tenths.map(onTenths), 0.6).report.checkPlan;
  assert.equal(sixTicks.status, 'meets-request');
  assert.equal(sixTicks.schedule.maxGapMs, 0.6);
  assert.deepEqual(sixTicks.schedule.holdout.slice(0, 5).map((ms) => Math.round(ms / 0.1)), [3, 9, 15, 20, 25]);
  // A grid read that would sit one tick from a training read moves to the tick two away.
  const edge = plan(fit.map(reader(arc(4800), 'dot')), 35).report.checkPlan.schedule.holdout;
  assert.deepEqual(edge.slice(0, 6), [2, 36, 71, 106, 141, 176]);
  // On a 1 ms clock whose readbacks pass through seconds, two reads requested 50 ms apart can come back a
  // fraction farther apart. The grid takes a step of 49 on that side and stays inside the stated width.
  const late = Array.from({ length: 25 }, (_, i) => 4025 + i * 200);
  const viaSeconds = reader(arc(4800, 4025), 'dot', (ms) => ({ readbackMs: (ms / 1000) * 1000, resolutionMs: 1 }));
  const shaved = plan(late.map(viaSeconds), 50).report.checkPlan;
  assert.equal(shaved.status, 'meets-request');
  assert.equal(shaved.schedule.maxGapMs, 50);
  assert.deepEqual(shaved.schedule.holdout.slice(0, 4), [4033, 4082, 4131, 4181]);
  const shavedRead = invoke(late.map(viaSeconds), shaved.schedule.holdout.map(viaSeconds), shaved.schedule);
  assert.equal(shavedRead.exit, 0);
  assert.equal(shavedRead.report.readCoverage.status, 'read-to-declared-gap');
  assert.deepEqual(shavedRead.report.readCoverage.reasons, []);
  // A width that asks for nothing beyond the planned checks prints them alone, and the coverage says how much stays unread.
  const read = reader(arc(4800), 'dot');
  const loose = plan(fit.map(read), 500).report.checkPlan;
  assert.equal(loose.status, 'meets-request');
  assert.deepEqual([loose.reads, loose.readsBesideChecks, loose.gapsWithoutRead], [24, 0, 0]);
  const looseRead = invoke(fit.map(read), loose.schedule.holdout.map(read), loose.schedule).report.readCoverage;
  assert.equal(looseRead.widestUnobservedMs, 124);
  // No schedule is printed when it could not be a schedule file: no check time fits, or over 4096 reads.
  const tight = Array.from({ length: 25 }, (_, i) => i * 3);
  const none = plan(tight.map(reader(arc(72), 'dot')), 2).report.checkPlan;
  assert.equal(none.status, 'too-few-reads');
  assert.equal('schedule' in none, false);
  const fine = Array.from({ length: 25 }, (_, i) => i * 200);
  const many = plan(fine.map(reader(arc(4800), 'dot', (ms) => ({ readbackMs: ms, resolutionMs: 0.01 }))), 0.5).report.checkPlan;
  assert.equal(many.status, 'too-many-reads');
  assert.equal('schedule' in many, false);
  // A plan that stopped early has no counts to print.
  assert.equal('reads' in many || 'gapsWiderThanRequested' in many, false);
  // The limit is the schedule file's: 4091 reads are printed and the next longer recording is not.
  const even = (count, width) => plan(Array.from({ length: 25 }, (_, i) => i * count).map(reader(arc(24 * count), 'dot')), width).report.checkPlan;
  assert.deepEqual([even(344, 2).status, even(344, 2).reads, even(344, 2).schedule.holdout.length], ['wider-than-requested', 4091, 4091]);
  assert.deepEqual(Object.keys(even(348, 2)), ['requestedMaxGapMs', 'status', 'diagnosticOnly']);
  // Planning stops as soon as the reads cannot fit a schedule file, however fine the clock. Without that
  // limit this input ran for most of a minute, and a caller with a timeout lost the primary verdict too.
  const epoch = Array.from({ length: 25 }, (_, i) => 1.7e12 + i * 16).map(reader(arc(384, 1.7e12), 'dot', (ms) => ({ readbackMs: ms, resolutionMs: 0.001 })));
  const quick = spawnSync(process.execPath, [cli, '--motion', '--max-gap-ms', '0.005', '-'], { input: JSON.stringify(epoch), encoding: 'utf8', timeout: 20_000 });
  assert.equal(quick.status, invoke(epoch).exit);
  assert.equal(JSON.parse(quick.stdout).checkPlan.status, 'too-many-reads');
  // One planned read is not a schedule either.
  const lone = plan(Array.from({ length: 25 }, (_, i) => i * 20).map(reader(arc(480), 'dot', (ms) => ({ readbackMs: ms, resolutionMs: ms === 240 || ms === 260 ? 1 : 8 }))), 20).report.checkPlan;
  assert.deepEqual([lone.status, lone.reads, 'schedule' in lone], ['too-few-reads', 1, false]);
  // Without a declared resolution there is no tick to put a further read on. The status names that, and
  // not the clock. A width the check times meet alone still prints them.
  for (const extra of [() => ({}), (ms) => ({ readbackMs: ms })]) {
    const bare = (width) => plan(fit.map(reader(arc(4800), 'dot', extra)), width).report.checkPlan;
    assert.deepEqual(bare(50), { requestedMaxGapMs: 50, status: 'resolution-undeclared', diagnosticOnly: true });
    assert.deepEqual(bare(123), { requestedMaxGapMs: 123, status: 'resolution-undeclared', diagnosticOnly: true });
    assert.deepEqual([bare(124).status, bare(124).reads, bare(124).schedule.maxGapMs], ['meets-request', 24, 124]);
  }
  // A gap without a check time counts as wider only when it is wider. Gaps of 3 ticks have no check and
  // gaps of 5 leave a stretch of 3 beside theirs.
  const ragged = Array.from({ length: 25 }, (_, i) => Math.floor(i / 5) * 20 + [0, 4, 7, 11, 16][i % 5]);
  const raggedPlan = (width) => plan(ragged.map(reader(arc(96), 'dot')), width).report.checkPlan;
  assert.deepEqual([raggedPlan(2).status, raggedPlan(2).gapsWiderThanRequested, raggedPlan(2).reads, raggedPlan(2).schedule.maxGapMs], ['wider-than-requested', 10, 19, 3]);
  assert.deepEqual([raggedPlan(3).status, raggedPlan(3).gapsWiderThanRequested, raggedPlan(3).reads, raggedPlan(3).schedule.maxGapMs], ['meets-request', 0, 19, 3]);
  // The five gaps that get no read are counted, because no replay of this plan can cover them.
  assert.deepEqual([raggedPlan(3).gapsWithoutRead, raggedPlan(3).readsBesideChecks], [5, 0]);
  const raggedRead = invoke(ragged.map(reader(arc(96), 'dot')), raggedPlan(3).schedule.holdout.map(reader(arc(96), 'dot')), raggedPlan(3).schedule);
  assert.deepEqual([raggedRead.report.holdout.status, raggedRead.exit], ['partial', 3]);
  // The last grid read before a training time moves to the tick two away from it, never the tick beside it.
  assert.deepEqual(even(200, 31).schedule.holdout.filter((ms) => ms < 200), [13, 44, 75, 106, 137, 168, 198]);
  // Rows that declare different resolutions are planned on the coarser one of each gap, and the printed
  // reads are accepted whichever of the two a read declares.
  const coarseFine = Array.from({ length: 25 }, (_, i) => i * 40).map((ms, i) => ({ ...reader(arc(960), 'dot')(ms), resolutionMs: i % 2 ? 5 : 1 }));
  const blend = plan(coarseFine, 6).report.checkPlan;
  assert.deepEqual([blend.status, blend.gapsWiderThanRequested, blend.reads, blend.schedule.maxGapMs], ['wider-than-requested', 24, 56, 15]);
  assert.deepEqual(blend.schedule.holdout.slice(0, 6), [10, 20, 30, 55, 70, 95]);
  for (const resolutionMs of [1, 5]) {
    const blendRead = invoke(coarseFine, blend.schedule.holdout.map(reader(arc(960), 'dot', (ms) => ({ readbackMs: ms, resolutionMs }))), blend.schedule);
    assert.equal(blendRead.exit, 0, String(resolutionMs));
    assert.equal(blendRead.report.readCoverage.status, 'read-to-declared-gap', String(resolutionMs));
    assert.deepEqual(blendRead.report.readCoverage.reasons, [], String(resolutionMs));
  }
  // A gap that is not a whole number of ticks is planned on the same ticks whatever the tick's binary value.
  const halves = [1, 1000 / 60, 1000 / 120, 0.001, 0.1].map((tick) =>
    plan(Array.from({ length: 40 }, (_, i) => i * 12.5 * tick).map(reader(arc(487.5 * tick), 'dot', (ms) => ({ readbackMs: ms, resolutionMs: tick }))), 0.7 * tick)
      .report.checkPlan.schedule.holdout.map((ms) => Math.round((ms / tick) * 1e3) / 1e3));
  for (const ticks of halves) assert.deepEqual(ticks, halves[0]);
  assert.deepEqual(halves[0].slice(0, 8), [2, 5, 7, 10, 15.5, 17.5, 20.5, 22.5]);
  // The plan is fixed before the reads: the flag is refused without a number and twice.
  const usage = (args, held) => invoke(fit.map(read), held, null, { program: [cli, '--motion', ...args] }).exit;
  for (const args of [['--max-gap-ms', '0'],
    ['--max-gap-ms', '-5'], ['--max-gap-ms', 'wide'], ['--max-gap-ms', 'Infinity'],
    ['--max-gap-ms', '50', '--max-gap-ms', '40']])
    assert.equal(usage(args), 1, args.join(' '));
  // The plan belongs to a scalar track of one motion.
  assert.equal(usage(['--max-gap-ms', '50', '--axis', 'x']), 1);
  assert.equal(invoke({ samples: fit.map(read) }, null, null, { program: [cli, '--motion', '--max-gap-ms', '50'] }).exit, 1);
});

test('the reads of a plan test the selected model', (t) => {
  const invoke = workspace(t);
  const ask = (train, width) => invoke(train, null, null, { program: [cli, '--motion', '--max-gap-ms', String(width)] });
  // A plain ease. The selected curve fits it.
  const ease = (ms) => 300 * (ms / 4800) ** 2 * (3 - (2 * ms) / 4800);
  const fit = Array.from({ length: 25 }, (_, i) => i * 200);
  const train = fit.map(reader(ease, 'dot'));
  const bare = invoke(train);
  const { exit, report } = ask(train, 50);
  const { checkPlan, ...rest } = report;
  assert.equal(exit, 0);
  assert.deepEqual(rest, bare.report);
  assert.deepEqual([checkPlan.status, checkPlan.gapsWiderThanRequested, checkPlan.schedule.maxGapMs], ['meets-request', 0, 50]);
  assert.ok(checkTimes(train).every((ms) => checkPlan.schedule.holdout.includes(ms)));
  // A pulse longer than the width and clear of every training time. Without the reads nothing shows it.
  const pulse = (ms) => ease(ms) + 20 * Math.max(0, Math.sin((Math.PI * (ms - 2440)) / 100)) * (ms > 2440 && ms < 2540);
  assert.deepEqual(fit.map(pulse), fit.map(ease));
  assert.deepEqual(ask(fit.map(reader(pulse, 'dot')), 50).report, report);
  for (const [curve, status, code] of [[ease, 'within-budget', 0], [pulse, 'over-budget', 3]]) {
    const held = checkPlan.schedule.holdout.map(reader(curve, 'dot'));
    const read = invoke(train, held, checkPlan.schedule);
    assert.deepEqual([read.report.holdout.status, read.exit], [status, code]);
    assert.equal(read.report.holdout.gaps.widestMs, 50);
    assert.equal('checkPlan' in read.report, false);
    assert.deepEqual([read.report.readCoverage.status, read.report.readCoverage.widestUnobservedMs], ['read-to-declared-gap', 50]);
  }
  // The plan says what its reads leave open: here one gap of three ticks that no read can cover, so the
  // replay of a clean recording ends as partial, and a width that asks for one read per gap only.
  const near = [...fit, 2003].sort((a, b) => a - b).map(reader(ease, 'dot'));
  const open = ask(near, 50).report.checkPlan;
  assert.deepEqual([open.status, open.gapsWithoutRead, open.reads, open.readsBesideChecks], ['meets-request', 1, 95, 71]);
  const openRead = invoke(near, open.schedule.holdout.map(reader(ease, 'dot')), open.schedule);
  assert.deepEqual([openRead.report.holdout.status, openRead.report.holdout.coveredIntervals, openRead.exit], ['partial', 24, 3]);
  const wide = ask(train, 500).report.checkPlan;
  assert.deepEqual([wide.status, wide.gapsWithoutRead, wide.reads, wide.readsBesideChecks], ['meets-request', 0, 24, 0]);
  // Over budget means the selected model is wrong between the training times. A clean step does that too.
  const step = reader((ms) => (ms < 2450 ? 0 : 200), 'dot');
  const stepped = ask(fit.map(step), 50).report;
  const stepRead = invoke(fit.map(step), stepped.checkPlan.schedule.holdout.map(step), stepped.checkPlan.schedule);
  assert.deepEqual([stepRead.report.holdout.status, stepRead.exit], ['over-budget', 3]);
  // Short and long recordings are planned alike.
  for (const [count, step, width] of [[3, 100, 25], [300, 16, 8]]) {
    const end = (count - 1) * step;
    const other = ask(Array.from({ length: count }, (_, i) => i * step).map(reader((ms) => (90 * ms) / end, 'dot')), width).report;
    assert.equal(other.checkPlan.status, 'meets-request');
  }
  // A recording without a fit says so.
  assert.deepEqual(ask(fit.map(reader(ease, 'dot', () => ({}))), 50).report.checkPlan,
    { requestedMaxGapMs: 50, status: 'resolution-undeclared', diagnosticOnly: true });
  const still = ask(fit.map(reader(() => 5, 'dot')), 50);
  assert.equal(still.exit, 2);
  assert.deepEqual(still.report.checkPlan, { requestedMaxGapMs: 50, status: 'no-model-selected', diagnosticOnly: true });
});
