import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fitMotion } from '../skills/visual-debug/scripts/motion-fit/index.js';

const root = fileURLToPath(new URL('..', import.meta.url));
const cli = join(root, 'skills/visual-debug/scripts/motion-fit/cli.mjs');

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

test('a refusal keeps its wording and adds the rows and the time to correct', (t) => {
  const invoke = workspace(t);
  const row = (ms) => ({ ms, px: 300 * (ms / 1200) ** 2, subjectKey: 'card', readbackMs: ms, resolutionMs: 1 });
  const times = Array.from({ length: 16 }, (_, i) => i * 80);
  const planned = times.slice(1).map((ms) => ms - 37);
  const [fit, held] = [times.map(row), planned.map(row)];
  const plan = { fit: times, holdout: planned };
  const change = (rows, at, value) => rows.map((r, i) => (i === at ? { ...r, ...value } : r));
  const ordered = (rows) => [...rows].sort((a, b) => a.ms - b.ms);
  const held7 = held.filter((_, i) => i !== 7);
  const bare = (rows) => rows.map(({ readbackMs: _readbackMs, resolutionMs: _resolutionMs, ...r }) => r);
  const inSeconds = (rows) => rows.map((r) => ({ ...r, readbackMs: r.ms / 1000 }));
  const seconds = (n, of, example) => 'Conflicting recorded clock evidence: ' + n + ' of ' + of + ' readbacks are neither the requested ' +
    'time nor its seconds round trip, for example ' + example + ' ms. The source may have kept moving, its clock may round, or the readback ' +
    'is not in elapsed milliseconds.';
  for (const [rows, checks, schedule, message] of [
    [fit, [...held.slice(9), ...held.slice(0, 9)], plan, 'Sample times must strictly increase in the --holdout rows: 43 ms follows 1163 ms'],
    [fit, [...held.slice(0, 4), ...held.slice(3)], plan, 'Sample times must strictly increase in the --holdout rows: 283 ms follows 283 ms'],
    [[...fit.slice(0, 5), fit[6], fit[5], ...fit.slice(7)], held, plan, 'Sample times must strictly increase in the training rows: 400 ms follows 480 ms'],
    // Without a second input there is only one place to look.
    [[fit[1], fit[0]], null, null, 'Sample times must strictly increase: 0 ms follows 80 ms'],
    [fit, change(held, 7, { px: null }), plan, 'Sample 7 needs finite elapsed ms and px in the --holdout rows, counting from 0'],
    [change(fit, 3, { px: '12' }), held, plan, 'Sample 3 needs finite elapsed ms and px in the training rows, counting from 0'],
    // Both are wrong in the same way: the training rows come first.
    [change(fit, 2, { px: null }), change(held, 2, { px: null }), plan, 'Sample 2 needs finite elapsed ms and px in the training rows, counting from 0'],
    [fit, [held[3]], plan, 'Expected 2 to 4096 observed samples in the --holdout rows, got 1'],
    [fit, { rows: held }, plan, 'Expected 2 to 4096 observed samples in the --holdout rows'],
    [change(fit, 4, { subjectKey: 'box' }), held, plan, 'Missing or changed subjectKey within one motion recording in the training rows'],
    [fit, held7, plan, 'Observed sample count differs from schedule.holdout in the --holdout rows: 1 planned without a row, first 603 ms'],
    [fit, ordered([...held, row(160)]), plan, 'Observed sample count differs from schedule.holdout in the --holdout rows: 1 read but not planned, first 160 ms'],
    [fit, ordered([...held7, row(1001)]), plan,
      'Observed timestamp differs from schedule.holdout at index 7 in the --holdout rows: 1 planned without a row, first 603 ms. 1 read but not planned, first 1001 ms'],
    [held, fit, plan, 'Observed sample count differs from schedule.fit in the training rows: 16 planned without a row, first 0 ms. 15 read but not planned, first 43 ms'],
    // The rows are right and the plan is not: sorted as text, or with a time twice.
    [fit, held, { ...plan, fit: [...times].sort() }, 'Observed timestamp differs from schedule.fit at index 1: the planned times are out of order or repeated'],
    [fit, held, { ...plan, holdout: [...planned.slice(0, 4), ...planned.slice(3)] },
      'Observed sample count differs from schedule.holdout: the planned times are out of order or repeated'],
    [fit, [...held, row(1240)], null, 'Holdout samples must be inside the fitted window: 1240 ms is outside 0 to 1200 ms'],
    [fit, ordered([...held, row(160)]), null, 'Conflicting recorded clock evidence: 160 ms in the --holdout rows and 160 ms in the training rows'],
    // Readbacks in seconds come before a time in both files.
    [inSeconds(fit), ordered([...held, row(160)]), null, seconds(15, 16, '0.08 for 80')],
    [fit, inSeconds(ordered([...held, row(160)])), null, seconds(16, 16, '0.043 for 43')],
    // A time that is only close is not in both files, and both times are named.
    [fit, ordered([...held, row(160.0000001)]), null,
      'Conflicting recorded clock evidence: the requests at 160 and 160.0000001 ms are closer than the declared resolutionMs.'],
    // Without clock fields such a row is refused for another reason.
    [bare(fit), bare(ordered([...held, row(160.0000001)])), null,
      'Holdout timestamps must be disjoint from fit timestamps: 160.0000001 ms in the --holdout rows and 160 ms in the training rows'],
    // Nothing is added when the message is about something else, even if the rows have a fault of their own.
    [fit, ordered([...held, row(160)]).map((r) => ({ ...r, subjectKey: 'box' })), null, 'Fit and holdout must have the same subjectKey'],
    [fit, held, { status: 'meets-request', schedule: plan }, 'A schedule requires fit and holdout clocks and observed holdout samples'],
    ...[held, change(held, 3, { px: null }), [null, ...held.slice(1)]].map((checks) =>
      [fit, checks, { ...plan, fineTimesMs: [1] }, 'Expected distinct interior fineTimesMs without timing hints']),
  ]) {
    const refused = invoke(rows, checks, schedule ?? undefined);
    assert.deepEqual([refused.exit, refused.report], [1, null], message);
    assert.equal(refused.stderr.trim(), message);
    // The library's own message is the start of it, word for word.
    assert.throws(
      () => fitMotion(structuredClone(rows), { maxErrorPx: 0.5, ...(checks && { holdout: structuredClone(checks) }), ...(schedule && { schedule }) }),
      (error) => message.startsWith(error.message),
      message,
    );
  }
  for (const flag of ['--holdout', '--schedule']) {
    const program = [cli, '--motion', ...(flag === '--schedule' ? ['--holdout', '/dev/null'] : []), flag, '/dev/null'];
    assert.equal(invoke(fit, null, null, { program }).stderr.trim(), '/dev/null: Unexpected end of JSON input');
  }
  assert.match(invoke(undefined).stderr, /^stdin: /);
});

test('the documented steps run as printed and find a hidden movement', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'turn-recipe-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const readme = readFileSync(join(root, 'skills/visual-debug/scripts/motion-fit/guide/checking.md'), 'utf8');
  const start = readme.indexOf('### Check a paused animation down to a chosen movement');
  const section = readme.slice(start, readme.indexOf('\n### ', start));
  const blocks = (kind) => [...section.matchAll(new RegExp('```' + kind + '\\n([^`]*)```', 'g'))].map((m) => m[1]);
  const [plan, predict, save, check, show, ...rest] = blocks('bash').flatMap((b) => b.split('\n')).map((l) => l.trim()).filter(Boolean);
  assert.equal(rest.length, 0);
  const [row] = JSON.parse(blocks('json')[0]);
  const file = (name) => JSON.parse(readFileSync(join(dir, name), 'utf8'));
  const run = (command) =>
    spawnSync('sh', ['-c', command.replace('node ', '"$NODE" ').replace(' cli.mjs', ' "$CLI"')], {
      cwd: dir, encoding: 'utf8', env: { ...process.env, NODE: process.execPath, CLI: cli },
    });
  // The 40 ms movement of the example, in the gap between the reads at 1200 and 1280 ms.
  const movement = 40, at = 1231;
  const ease = (u) => u ** 2 * (3 - 2 * u);
  // Neither end of the pause, at 444 and 744 ms, is a training read.
  const pause = (u) => (u < 0.37 ? ease(u / 0.37) : u < 0.62 ? 1 : 1 + ease((u - 0.62) / 0.38)) / 2;
  // A spring as design tools export it, straight lines between 24 stops, over 1404.5 ms. The jump at 1009 ms
  // needs reads 1 ms apart where this clock brings some of them closer.
  const spring = (u) => {
    const stop = (i) => (i === 24 ? 1 : 1 - Math.exp(-i / 4) * Math.cos((2 * i) / 3));
    const i = Math.min(23, Math.floor(u * 24));
    return stop(i) + (stop(i + 1) - stop(i)) * (u * 24 - i) + (u * 1404.5 < 1009 ? 0 : 0.1);
  };
  // Clean, with that movement, a short loop whose last read is before it starts again, two moves around a pause, and the spring.
  for (const { end, step, closer = step, hidden, loop, curve = ease } of [
    { end: 2400, step: 80 },
    { end: 2400, step: 80, hidden: true },
    { end: 300, step: 40, closer: 20, loop: true },
    { end: 1200, step: 80, closer: 40, curve: pause },
    { end: 1404.5, step: 80, closer: 10, curve: spring },
  ]) {
    const read = (ms) => {
      const bump = hidden && ms > at && ms < at + movement ? 6 * Math.sin((Math.PI * (ms - at)) / movement) : 0;
      return { ...row, ms, readbackMs: (ms / 1000) * 1000, px: 300 * curve((loop ? ms % end : ms) / end) + bump };
    };
    const planned = (every) => {
      const reads = Array.from({ length: Math.ceil(end / every) }, (_, i) => i * every);
      writeFileSync(join(dir, 'fit.json'), JSON.stringify([...reads, loop ? end - 1 : end].map(read)));
      assert.equal(run(plan).status, 0);
      const shown = run(predict).stdout;
      assert.match(shown, /plan: 'meets-request',\s+gapsWithoutRead: 0/);
      return shown.includes("rows: 'within-budget'");
    };
    const checked = () => {
      assert.equal(run(save).status, 0);
      writeFileSync(join(dir, 'checks.json'), JSON.stringify(file('plan.json').holdout.map(read)));
      return run(check);
    };
    // Halve the step until the rows predict each other. Without that the clean pause and the clean spring fail their checks.
    let every = step, close;
    for (; !(close = planned(every)) && every > movement / 4; every /= 2)
      if (!loop) assert.equal(checked().status, 3);
    assert.deepEqual([every, close], [closer, curve !== spring]);
    if (!close) {
      // Half the width is the end of it. The rows support no simple model, and the guide sends the reader to check-motion.
      assert.match(section, /`check-motion\.mjs`/);
      continue;
    }
    const job = checked(), report = file('report.json'), { fit, holdout, maxGapMs } = file('plan.json');
    assert.equal(maxGapMs, movement / 2);
    // The stated step and cost: four widths, and 125 reads for 2 s at 20 ms.
    if (every === step) assert(step === 4 * maxGapMs && Math.abs((fit.length + holdout.length) / (end / 2000) / 125 - 1) < 0.05);
    // At half the movement, some read sees half of a triangular bump wherever the bump is.
    const times = [...fit, ...holdout];
    for (let from = 0; from <= fit.at(-1) - movement; from++)
      assert(Math.max(...times.map((ms) => 1 - Math.abs(ms - from - movement / 2) / (movement / 2))) >= 0.5, 'bump at ' + from);
    assert.equal(job.status, hidden ? 3 : 0, job.stderr);
    assert.equal(report.holdout.status, hidden ? 'over-budget' : 'within-budget');
    assert(report.holdout.gaps.widestMs <= movement / 2);
    if (hidden) assert(report.holdout.comparison.worstMs > at && report.holdout.comparison.worstMs < at + movement);
    const shown = run(show).stdout;
    for (const field of [report.selected, report.holdout.status, report.validation.status]) assert(shown.includes(`'${field}'`), shown);
  }
});

test('a declared width reports lost frames that a match would hide, and changes nothing else', (t) => {
  const invoke = workspace(t);
  const curve = (ms) => 200 * (ms / 1200) ** 2 * (3 - ms / 600);
  // 20 px and 60 ms, in a stretch where neither recording has a frame.
  const moved = (ms) => curve(ms) + (ms > 610 && ms < 670 ? 20 * Math.sin((Math.PI * (ms - 610)) / 60) : 0);
  const frames = (phase, read, lost = () => false) =>
    Array.from({ length: 72 }, (_, i) => Math.round((phase + (i * 1000) / 60) * 10) / 10)
      .filter((ms) => !lost(ms)).map((ms) => ({ ms, px: read(ms), subjectKey: 'dot' }));
  const fit = frames(0, moved, (ms) => ms > 590 && ms < 690);
  const held = frames(8.1, moved, (ms) => ms > 605 && ms < 672).filter((r) => r.ms < fit.at(-1).ms);
  const times = [...fit, ...held].map((r) => r.ms).sort((a, b) => a - b);
  const [widest, at] = times.slice(1).map((ms, i) => [ms - times[i], times[i]]).sort((a, b) => b[0] - a[0])[0];
  const check = (train, between, args, program = [cli, '--motion']) => invoke(train, between, null, { program: [...program, ...args] });
  const plain = check(fit, held, []);
  assert.deepEqual([plain.exit, plain.report.holdout.status, plain.report.holdout.gaps], [0, 'within-budget', undefined]);
  for (const [width, status, exit] of [[34, 'partial', 3], [widest - 0.1, 'partial', 3], [widest, 'within-budget', 0], [500, 'within-budget', 0]]) {
    const { exit: code, report } = check(fit, held, ['--max-gap-ms', String(width)]);
    assert.deepEqual([code, report.holdout.status], [exit, status], width + ' ms');
    const { gaps, ...holdout } = report.holdout;
    assert.deepEqual([gaps.maxGapMs, gaps.widestMs, gaps.widestIntervalMs[0]], [width, widest, at]);
    // Everything else but the coverage is the report of the same command without the flag. No schedule was checked.
    assert.deepEqual({ ...report, readCoverage: 0, holdout: { ...holdout, status: 0 } }, { ...plain.report, readCoverage: 0, holdout: { ...plain.report.holdout, status: 0 } });
  }
  // The same for the object form of a track, and for one axis of a video report.
  assert.equal(check({ samples: fit }, { samples: held }, ['--max-gap-ms', '34']).report.holdout.status, 'partial');
  const video = (rows) => ({
    schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false, wholeCloneCertified: false, status: 'observed', issues: [], dpr: 2,
    axis: 'xy', samples: [], axes: Object.fromEntries(['x', 'y'].map((axis) => [axis, { axis, issues: [], samples: rows.map((r) => ({ ...r, px: axis === 'x' ? r.px : 0 })) }])),
  });
  const whole = [frames(0, curve), frames(8.1, curve).slice(0, -1)].map(video);
  for (const [width, status] of [[8, 'partial'], [9, 'within-budget']])
    assert.equal(check(...whole, ['--axis', 'x', '--max-gap-ms', String(width)]).report.holdout.status, status);
  // A miss stays a miss, and the explanation names the lost stretch.
  const miss = check(fit, held.map((r, i) => (i === 5 ? { ...r, px: r.px + 9 } : r)), ['--max-gap-ms', '34', '--explain']);
  assert.deepEqual([miss.exit, miss.report.holdout.status], [3, 'over-budget']);
  for (const reason of ['holdout-sampling-gap', 'holdout-schedule-unchecked'])
    assert(JSON.stringify(miss.report.explanation).includes(reason), reason);
  // A refused input gets the same message as without the flag.
  const swapped = [...fit.slice(0, 4), fit[5], fit[4], ...fit.slice(6)];
  for (const [train, between] of [[swapped, held], [fit, []], [fit, [...held, fit[7]]], [fit, held.map((r) => ({ ...r, ms: String(r.ms) }))], [fit, { px: 1 }], [[], held]]) {
    const [without, withFlag] = [[], ['--max-gap-ms', '34']].map((args) => check(train, between, args));
    assert.deepEqual([withFlag.exit, withFlag.stderr.replace(/\n +at .*/g, '')], [1, without.stderr.replace(/\n +at .*/g, '')]);
  }
  // A schedule declares its own width, so the width is refused beside one.
  const plan = { fit: fit.map((r) => r.ms), holdout: held.map((r) => r.ms) };
  assert.equal(invoke(fit, held, plan, { program: [cli, '--motion', '--max-gap-ms', '34'] }).exit, 1);
});

test('the package command takes the declared width for recorded rows', (t) => {
  const row = (ms) => ({ ms, px: ms / 4, subjectKey: 'dot' });
  const args = ['fit-motion', '--max-gap-ms', '34'];
  const check = (held) => workspace(t)([0, 40, 80, 120, 160].map(row), held.map(row), null, { program: [join(root, 'bin/ui-clone'), ...args] });
  assert.equal(check([20, 60, 100, 140]).report.holdout.status, 'within-budget');
  const lost = check([20, 60, 81, 140]);
  assert.deepEqual([lost.exit, lost.report.holdout.status, lost.report.holdout.gaps.widestIntervalMs], [3, 'partial', [81, 120]]);
});

test('the documented steps for a running animation split one recording and report lost frames', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'running-recipe-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const readme = readFileSync(join(root, 'skills/visual-debug/scripts/motion-fit/guide/checking.md'), 'utf8');
  const start = readme.indexOf('### Check a recording of a running animation');
  const section = readme.slice(start, readme.indexOf('\n### ', start));
  const blocks = (kind) => [...section.matchAll(new RegExp('```' + kind + '\\n([^`]*)```', 'g'))].map((m) => m[1]);
  const [widest, split, check, show, ...rest] = blocks('bash').flatMap((b) => b.split('\n')).map((l) => l.trim()).filter(Boolean);
  assert.equal(rest.length, 0);
  // The printed recorder, on frames 16.667 ms apart, one repeated, for an animation of its own clock and for a script.
  const taken = [], tick = (animated) => {
    let queue = [], now = 5000;
    const node = { getAnimations: () => (animated ? [{ get currentTime() { return now < 5030 ? 0 : Math.min(200, now - 5030); } }] : []), getBoundingClientRect: () => ({ left: now }) };
    const record = new Function('requestAnimationFrame', blocks('js')[0] + '\nreturn record;')((f) => queue.push(f));
    taken.push(record(node, 200));
    for (; queue.length; now += 16.667) for (const f of queue.splice(0)) f(now);
  };
  tick(true);
  tick(false);
  const [own, script] = await Promise.all(taken);
  assert.deepEqual([own[0].ms, own.at(-1).ms, script[0].ms], [0, 200, 0]);
  assert(script.at(-1).ms <= 200 && script.at(-1).ms > 180);
  for (const list of [own, script]) assert(list.every((r, i) => !i || r.ms > list[i - 1].ms));
  const row = { subjectKey: own[0].subjectKey };
  const file = (name) => JSON.parse(readFileSync(join(dir, name), 'utf8'));
  const run = (command) =>
    spawnSync('sh', ['-c', command.replace('node ', '"$NODE" ').replace(' cli.mjs', ' "$CLI"')], {
      cwd: dir, encoding: 'utf8', env: { ...process.env, NODE: process.execPath, CLI: cli },
    });
  const curve = (ms) => 200 * (ms / 1200) ** 2 * (3 - ms / 600);
  const step = (ms) => curve(ms) + (ms > 600 ? 12 : 0);
  for (const [read, lost, exit, status] of [
    [curve, [], 0, 'within-budget'],
    [curve, [71], 0, 'within-budget'],
    [curve, [20], 0, 'within-budget'],
    [curve, [20, 21], 3, 'partial'],
    [(ms) => curve(ms) + 8 * Math.sin((Math.PI * ms) / 40), [], 3, 'over-budget'],
    [step, [], 3, 'over-budget'],
  ]) {
    const rows = Array.from({ length: 73 }, (_, i) => Math.round(i * 16.667 * 10) / 10)
      .filter((_, i) => !lost.includes(i)).map((ms) => ({ ...row, ms, px: read(Math.min(1200, ms)) }));
    writeFileSync(join(dir, 'recording.json'), JSON.stringify(rows));
    assert.equal(Number(run(widest).stdout) > 34, status === 'partial');
    assert.equal(run(split).status, 0);
    const [fit, checks] = [file('fit.json'), file('checks.json')];
    // Every row is used once, the ends belong to the fit, and each of its intervals has a row to check.
    assert.deepEqual([...fit, ...checks].sort((a, b) => a.ms - b.ms), rows);
    assert.deepEqual([fit[0], fit.at(-1)], [rows[0], rows.at(-1)]);
    assert(fit.slice(1).every((r, i) => checks.some(({ ms }) => ms > fit[i].ms && ms < r.ms)));
    const job = run(check), report = file('report.json'), shown = run(show);
    assert.deepEqual([job.status, report.holdout.status], [exit, status], job.stderr + ' lost ' + lost);
    assert.equal(shown.status, 0, shown.stderr);
    for (const text of [`'${status}'`, 'widestMs: ' + report.holdout.gaps.widestMs]) assert(shown.stdout.includes(text), shown.stdout);
    if (status === 'partial') assert.deepEqual(report.holdout.gaps.widestIntervalMs, [316.7, 366.7]);
  }
});

test('a declared layout unit returns the curve of a short movement and buys no larger error', (t) => {
  const invoke = workspace(t), unit = ['--pixel-step', '0.015625'];
  const run = (rows, held, flags) => invoke(rows, held, null, { program: [cli, '--motion', ...flags] });
  // cubic-bezier(0.87, 0, 0.13, 1) over 75 px in 300 ms, cut to 1/64 px as Chromium stores a height.
  const height = (ms) => {
    const at = (a, b, u) => 3 * a * u * (1 - u) ** 2 + 3 * b * u * u * (1 - u) + u ** 3;
    let low = 0, high = 1;
    for (let i = 0; i < 60; i++) { const u = (low + high) / 2; if (at(0.87, 0.13, u) < ms / 300) low = u; else high = u; }
    return Math.floor(75 * at(0, 1, high) * 64) / 64;
  };
  const rows = (times, extra = () => 0) => times.map((ms) => ({ ms, px: (ms === 300 ? 75 : height(ms)) + extra(ms), subjectKey: 'panel' }));
  const train = rows(Array.from({ length: 16 }, (_, i) => i * 20));
  const checks = train.slice(1).map((r, i) => r.ms - [13, 9, 7][i % 3]);
  const bare = run(train, rows(checks), []);
  assert.deepEqual([bare.exit, bare.report.holdout.status], [3, 'over-budget']);
  const declared = run(train, rows(checks), unit);
  assert.deepEqual([declared.exit, declared.report.selected, declared.report.maxErrorPx], [0, 'cubic', 0.5]);
  assert.deepEqual(declared.report.cubic.points.map((v) => Math.round(v * 100) / 100 + 0), [0.87, 0, 0.13, 1]);
  // Movement that the curve does not make still fails, in the checks and in the rows.
  assert.ok(checks.includes(151));
  assert.equal(run(train, rows(checks, (ms) => (ms === 151 ? 0.6 : 0)), unit).exit, 3);
  assert.notEqual(run(rows(train.map((r) => r.ms), (ms) => (ms === 80 ? 2 : 0)), null, unit).report.selected, 'cubic');
  // The unit belongs to plain rows of --motion and is one positive number.
  for (const flags of [['--pixel-step', '0'], ['--pixel-step', 'x'], ['--pixel-step'], [...unit, ...unit], [...unit, '--axis', 'x']])
    assert.equal(run(train, null, flags).exit, 1, flags.join(' '));
  assert.equal(invoke(train, null, null, { program: [cli, ...unit] }).exit, 1);
});
