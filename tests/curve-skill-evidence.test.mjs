import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import * as api from '../skills/visual-debug/scripts/motion-fit/index.js';

const track = Array.from({ length: 21 }, (_, i) => ({ ms: i * 40, px: i * 6, subjectKey: 'card' }));
const cli = fileURLToPath(new URL('../skills/visual-debug/scripts/motion-fit/cli.mjs', import.meta.url));
for (const defect of ['changed', 'blank', 'missing']) {
  test('direct fitters reject ' + defect + ' subject identity', () => {
    // Supply enough points to exercise even the spring fitter (40 minimum).
    const rows = Array.from({ length: 81 }, (_, i) => ({
      ms: i * 10,
      px: i + Math.sin(i / 8),
      subjectKey: 'card',
    }));
    if (defect === 'missing') delete rows[11].subjectKey;
    else rows[11].subjectKey = defect === 'changed' ? 'next' : ' ';
    for (const fit of [api.fitLinear, api.fitCubic, api.fitSpring, api.fitSteps, api.splitMotion]) {
      assert.equal(fit(rows).reason, 'invalid-subject', fit.name);
    }
    assert.throws(() => api.fitMotion(rows), /subjectKey/);
  });
}
test('fit explanations retain measured coverage and refuse a stale success', () => {
  const all = Array.from({ length: 41 }, (_, i) => ({
    ms: i * 20,
    px: i * 3,
    readbackMs: i * 20,
    resolutionMs: 1,
    subjectKey: 'card',
  }));
  const fit = all.filter((_, i) => i % 2 === 0),
    holdout = all.filter((_, i) => i % 2 === 1);
  const report = api.fitMotion(fit, {
    holdout,
    schedule: { fit: fit.map((r) => r.ms), holdout: holdout.map((r) => r.ms) },
  });
  assert.equal(api.explainFit(report).status, 'supported-observations');
  report.holdout.comparison.maxErrorPx = 12;
  assert.equal(api.explainFit(report).status, 'contradicted');
  delete report.holdout.comparison;
  assert.equal(api.explainFit(report).status, 'unverified');
});
test('explanation is optional, scoped and never promotes the fit', () => {
  const invoke = (...args) =>
    spawnSync(process.execPath, [cli, '--motion', ...args, '-'], {
      input: JSON.stringify(track),
      encoding: 'utf8',
    });
  const raw = invoke(),
    explained = invoke('--explain');
  assert.equal(raw.status, 0, raw.stderr);
  assert.equal(explained.status, 0, explained.stderr);
  const { explanation, ...fit } = JSON.parse(explained.stdout);
  assert.deepEqual(fit, JSON.parse(raw.stdout));
  assert.equal(explanation.status, 'unverified');
  assert(explanation.reasons.includes('holdout-missing'));
  assert.equal(explanation.acceptanceEligible, false);
  assert.equal(invoke('--explain', '--explain').status, 1);
});



const positions = (fn = (t) => 130 * t) =>
  Array.from({ length: 21 }, (_, i) => ({
    ms: 100 + i * 45,
    px: fn(i / 20),
    subjectKey: 'slide',
    readbackMs: 100 + i * 45,
    resolutionMs: 1,
  }));
const seekable = { seekable: true };
const source = { ...seekable, sourceKeyframeTimesMs: [100, 145, 247.5, 249, 252.5, 1000] };
test('a stable line can hide a pulse, request every missing source marker with the original clock', () => {
  const rows = positions();
  const plan = api.planMotionReads(rows, source);
  assert.equal(plan.status, 'requested');
  assert.equal(plan.strategy, 'source-keyframes');
  assert.deepEqual(plan.additionalTimesMs, [247.5, 249, 252.5]);
  assert.deepEqual(
    plan.fitTimesMs,
    [...rows.map((r) => r.ms), 247.5, 249, 252.5].sort((a, b) => a - b),
  );
  assert.ok(plan.diagnosticOnly && !plan.acceptanceEligible);
  assert.ok(Object.isFrozen(plan) && Object.isFrozen(plan.additionalTimesMs));
  assert.equal(api.planMotionReads(rows, { ...source, seekable: false }).status, 'blocked');
  assert.equal(api.planMotionReads(rows).status, 'blocked');
  assert.equal(api.planMotionReads(rows, seekable).status, 'not-requested');
});
test('plans never spend only part of the source budget or repurpose a check position', () => {
  for (const [fields, expected] of [
    [{ maxExtraSamples: 2 }, 'read-budget'],
    [{ reservedTimesMs: [249] }, 'reserved-time'],
    [{ reservedTimesMs: [248.9] }, 'clock-resolution'],
    [{ sourceKeyframeTimesMs: [248, 248.5] }, 'clock-resolution'],
  ]) {
    const report = api.planMotionReads(positions(), { ...source, ...fields });
    assert.equal(report.reason, expected);
    assert.equal(report.status, 'blocked');
    assert.deepEqual(report.additionalTimesMs, []);
    assert.deepEqual(report.fitTimesMs, []);
  }
});
test('a source marker on the training clock cannot authorize another reading', () => {
  const known = api.planMotionReads(positions(), { ...seekable, sourceKeyframeTimesMs: [100, 145, 1000] });
  assert.equal(known.status, 'not-requested');
  assert.equal(known.reason, 'source-already-observed');
  for (const values of [[99], [1001], [105, 105], [107, 103], [NaN], Array(3), null]) {
    assert.throws(() => api.planMotionReads(positions(), { ...source, sourceKeyframeTimesMs: values }));
  }
  for (const reservedTimesMs of [[145], [0], [101, 101], [115, 112], [NaN], Array(3), null]) {
    assert.throws(() => api.planMotionReads(positions(), { ...source, reservedTimesMs }));
  }
});
test('plans reject gaps, mixed targets, malformed budgets and inaccurate readbacks', () => {
  for (const defect of [
    { gapBefore: true },
    { subjectKey: 'new' },
    { readbackMs: 2 },
    { px: null },
    { reason: 'missing' },
  ]) {
    const rows = positions();
    Object.assign(rows[3], defect);
    assert.throws(() => api.planMotionReads(rows, source));
  }
  for (const field of ['subjectKey', 'readbackMs']) {
    const rows = positions();
    for (const row of rows) delete row[field];
    assert.equal(api.planMotionReads(rows, source).status, 'blocked');
  }
  for (const bad of [
    { maxExtraSamples: -1 },
    { maxExtraSamples: 1.1 },
    { maxExtraSamples: 4097 },
    { maxErrorPx: NaN },
    { bad: true },
  ])
    assert.throws(() => api.planMotionReads(positions(), { ...source, ...bad }));
});
test('request one round of midpoints only for unstable fits', () => {
  const rows = positions((t) => 140 * Math.sin(2 * Math.PI * t));
  const request = api.planMotionReads(rows, seekable);
  assert.deepEqual(
    request.additionalTimesMs,
    Array.from({ length: 20 }, (_, i) => 123 + i * 45),
  );
  assert.equal(request.strategy, 'midpoints');
  assert.equal(api.planMotionReads(rows, { ...seekable, reservedTimesMs: [123] }).status, 'blocked');
  assert.equal(api.planMotionReads(rows, { ...seekable, maxExtraSamples: 19 }).status, 'blocked');
  assert.equal(api.planMotionReads(rows, source).strategy, 'source-keyframes');
});

test('CLI read plans leave the complete base and holdout verdict intact', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'plans-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const file = join(dir, 'clock.json'),
    held = join(dir, 'hold.json');
  writeFileSync(file, JSON.stringify(source.sourceKeyframeTimesMs));
  const run = (...args) =>
    spawnSync(process.execPath, [cli, '--motion', '--explain', ...args, '-'], {
      input: JSON.stringify(positions()),
      encoding: 'utf8',
    });
  const flags = ['--source-keyframes', file];
  const base = run(...flags);
  const planned = run('--plan-reads', ...flags);
  assert.equal(planned.status, base.status, planned.stderr);
  const { readPlan, ...original } = JSON.parse(planned.stdout);
  assert.deepEqual(original, JSON.parse(base.stdout));
  assert.deepEqual(readPlan.additionalTimesMs, [247.5, 249, 252.5]);
  writeFileSync(
    held,
    JSON.stringify([249, 600].map((ms) => ({ ms, px: 500, readbackMs: ms, subjectKey: 'slide' }))),
  );
  const compare = run(...flags, '--holdout', held);
  const guarded = run('--plan-reads', ...flags, '--holdout', held);
  assert.equal(guarded.status, 3, guarded.stderr);
  assert.equal(compare.status, guarded.status);
  const { readPlan: blocked, ...previous } = JSON.parse(guarded.stdout);
  assert.equal(blocked.reason, 'reserved-time');
  assert.deepEqual(previous, JSON.parse(compare.stdout));
  assert.equal(run('--plan-reads', '--plan-reads').status, 1);
  for (const flag of ['--smooth', '--smooth-turns']) assert.equal(run(flag).status, 1);
});

test('stable observations do not resolve a missing source interval', () => {
  const all = Array.from({ length: 41 }, (_, i) => ({
    ms: i * 25,
    px: i * 3,
    subjectKey: 'card',
    readbackMs: i * 25,
    resolutionMs: 1,
  }));
  const fit = all.filter((_, i) => !(i % 2)),
    holdout = all.filter((_, i) => i % 2);
  const make = (sourceKeyframeTimesMs) =>
    api.fitMotion(fit, {
      holdout,
      sourceKeyframeTimesMs,
      schedule: { fit: fit.map((r) => r.ms), holdout: holdout.map((r) => r.ms) },
    });
  assert.equal(api.explainFit(make([0, 1000])).status, 'supported-observations');
  const report = make([210, 215]);
  assert.equal(report.sourceTiming.validation.status, 'stable');
  assert.equal(report.holdout.status, 'within-budget');
  assert.deepEqual(report.sourceTiming.unresolvedTimesMs, [210, 215]);
  const result = api.explainFit(report);
  assert.equal(result.status, 'unverified');
  assert(result.reasons.includes('source-timing-unresolved'));
  for (const changed of [
    null,
    {},
    { missingTimesMs: Array(2), unresolvedTimesMs: [] },
    { missingTimesMs: [], unresolvedTimesMs: [210] },
    { missingTimesMs: [210], unresolvedTimesMs: [] },
  ]) {
    const retained = api.explainFit({
      ...report,
      sourceTiming: {
        ...report.sourceTiming,
        missingTimesMs: undefined,
        unresolvedTimesMs: undefined,
        ...changed,
      },
    });
    assert.equal(retained.status, 'unverified');
  }
  report.holdout.comparison.maxErrorPx = 4;
  assert.equal(api.explainFit(report).status, 'contradicted');
});


const observedAt = (ms, px = ms) => ({ ms, px, readbackMs: ms, resolutionMs: 1, subjectKey: 'slide' });
const recoil = (ms) => 100 * Math.cos(23 * ((ms - 100) / 900)) * Math.exp(-3 * ((ms - 100) / 900));
const recoilRows = Array.from({ length: 91 }, (_, i) => {
  const ms = 100 + 10 * i;
  return observedAt(ms, recoil(ms));
});










test('fixed-update decay learns from nonuniform frame numbers and never estimates elapsed time', () => {
  const at = frame => 52 - 120 * Math.pow(0.91, frame - 5);
  const input = [5,7,9,12,15,17,23,25,30,32,47,60].map((frame,i) =>
    ({ms: 15*i + (i%3)*5, frame, px: at(frame), subjectKey: 'item' }));
  const candidate = api.fitFrameDecay(input);
  assert.equal(candidate.status, 'candidate');
  assert.equal(candidate.acceptanceEligible, false);
  assert.equal(candidate.subjectKnown, true);
  assert(Math.abs(candidate.retention-0.91) < 1e-12);
  assert(Math.abs(candidate.targetPx-52) < 1e-10);
  for(let i=5;i<=60;i++) assert(Math.abs(candidate.sampleFrame(i)-at(i)) < 1e-10);
  for(const bad of [4,61,5.5,NaN]) assert.equal(candidate.sampleFrame(bad),null);
  input[0].px = -123;
  assert.equal(candidate.sampleFrame(5),-68);
  for(const patch of [{frame:5},{frame:7.5},{px:999},{px:at(7)+1}]){
    const broken=input.map(r=>({...r,px:at(r.frame)}));
    Object.assign(broken[1],patch);
    assert.equal(api.fitFrameDecay(broken).status,'refused');
  }
  for(const patch of [{gapBefore:true},{subjectKey:'next'},{reason:'missing'}]){
    assert.throws(()=>api.fitFrameDecay([...input.slice(0,-1),{...input.at(-1),...patch}]));
  }
});

test('decay replay consumes the original display ticks with a distinct first tick and cap', () => {
  const o = {startPx: 0,targetPx: 100, fraction: 0.5};
  const clock = {previousRafMs:0,intervalMs:16,maxDeltaMs:32};
  const times = [16,64,80];
  const step = api.projectFrameDecay(times,{...o,clock:'per-frame'});
  assert.deepEqual(step.positions,[50,75,87.5]);
  assert.deepEqual(api.projectFrameDecay(times,{...o,clock}).positions,[50,87.5,93.75]);
  assert.deepEqual(api.projectFrameDecay(times,{...o,clock,snapPx:10}).positions,[50,87.5,100]);
  assert.equal(api.projectFrameDecay([16],{...o,clock,targetPx:1e20,fraction:1e-20}).positions[0],1);
  assert.equal(api.projectFrameDecay([16],{...o,clock,startPx:1e20,targetPx:1,fraction:1}).positions[0],1);
  assert.equal(step.acceptanceEligible,false);
  assert(Object.isFrozen(step.positions));
  for(const bad of [null,{}, {...clock,previousRafMs:null},{...clock,maxDeltaMs:0}])
    assert.throws(()=>api.projectFrameDecay(times,{...o,clock:bad}));
  for(const bad of [[],[0,1],[2,2],[5,2],[NaN]])
    assert.throws(()=>api.projectFrameDecay(bad,{...o,clock}));
  assert.throws(()=>api.projectFrameDecay(times,{...o,clock,holdout:[]}));
});


test('only the most recent pre-input display tick anchors the first update', async () => {
  const { runInNewContext } = await import('node:vm');
  const record = async (after) => {
    let pending, handler, now = 40;
    const observe = runInNewContext('(' + api.observeInputFrames.toString() + ')', {
      window: {
        addEventListener: (_, fn) => { handler = fn; },
        removeEventListener: () => { handler = null; },
      },
      requestAnimationFrame: (fn) => { pending = fn; return 1; },
      cancelAnimationFrame: () => { pending = null; },
      performance: { now: () => ++now },
      setTimeout, clearTimeout,
    });
    const node = { isConnected: true };
    const result = observe('wheel', () => [{ key: 'scroll', node, value: 1 }], 2);
    pending(32);
    pending(32);
    if (handler) handler({ isTrusted: true, timeStamp: 40, target: node, deltaY: 88, deltaMode: 0 });
    for (const t of after) if (pending) pending(t);
    return result;
  };
  const receipt = await record([48, 64]);
  assert.equal(receipt.previousRafMs, 32);
  assert.equal(receipt.action.deltaY, 88);
  assert.equal(receipt.frames.length, 2);
  await assert.rejects(record([32, 64]), /Indistinct display clock/);
  await assert.rejects(record([48, 48]), /Indistinct display clock/);
});

test('interrupted input keeps only complete rows and clears its listener', async () => {
  const { runInNewContext } = await import('node:vm');
  for (const interruption of ['clock', 'replacement', 'second input', 'timeout', 'reader']) {
    let pending, handler, expire, now = 90;
    const observe = runInNewContext('(' + api.observeInputFrames.toString() + ')', {
      window: {
        addEventListener: (_, fn) => { handler = fn; },
        removeEventListener: () => { handler = null; },
      },
      requestAnimationFrame: fn => { pending = fn; return 1; },
      cancelAnimationFrame: () => { pending = null; },
      performance: { now: () => ++now },
      setTimeout: fn => { expire = fn; return 2; },
      clearTimeout: () => { expire = null; },
    });
    const node = { isConnected: true };
    let reads = 0;
    const result = observe('wheel', () => {
      if (++reads === 3 && interruption === 'reader') throw new Error('missing layer');
      return [{ key: 'top', node, value: reads }];
    }, 2);
    pending(64);
    const dispatch = isTrusted => handler?.({ isTrusted, target: node, timeStamp: 89, deltaY: 90, deltaMode: 0 });
    dispatch(true);
    pending(80);
    dispatch(false);
    if (interruption === 'replacement') node.isConnected = false;
    if (interruption === 'second input') dispatch(true);
    if (interruption === 'timeout') expire();
    if (pending) pending(interruption === 'clock' ? 80 : 96);
    await assert.rejects(result, error => {
      const { partial } = error;
      assert.equal(partial.status, 'incomplete');
      assert.equal(partial.acceptanceEligible, false);
      assert.equal(partial.expectedFrames, 2);
      assert.equal(partial.action.deltaY, 90);
      assert.equal(partial.input.px.top, 1);
      assert.equal(partial.frames.length, 1);
      assert.equal(partial.frames[0].px.top, 2);
      assert.equal(partial.previousRafMs, 64);
      assert(!JSON.stringify(partial).includes('isConnected'));
      return true;
    });
    assert.equal(pending, null);
    assert.equal(expire, null);
    assert.equal(handler, null);
  }
});
