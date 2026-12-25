import assert from 'node:assert/strict';
import test from 'node:test';
import { identifyFrameClock, projectFrameClock } from '../skills/visual-debug/scripts/scroll-clock.mjs';

function capture(mode) {
  const at = serial => ({
    serial, display: serial * 16.7, raf: serial * 16.7,
    wall: Math.ceil(serial * 16.7) + 5 + serial % 3,
  });
  const calibration = Array.from({ length: 24 }, (_, i) => {
    const row = at(i + 1);
    return { ...row, controller: row[mode] - 5 };
  });
  const row = frame => {
    const { serial, raf, display, wall } = at(frame + 30);
    const px = {
      frameSerial: serial, frameDisplayMs: display, frameWallMs: wall,
      get controllerMs() { throw Error('read the answer'); },
      get documentPx() { throw Error('read the answer'); },
    };
    return { frame, rafMs: frame ? raf : null, px };
  };
  return {
    initial: { startPx: 0, targetPx: 0, limitPx: 800 },
    calibration, plannedFrames: 6,
    trace: {
      action: { type: 'wheel', deltaY: 500, deltaX: 0, deltaMode: 0 },
      previousRafMs: at(30).raf, input: row(0),
      frames: Array.from({ length: 6 }, (_, i) => row(i + 1)),
    },
  };
}
const rule = { durationMs: 500, samples: [0, 1], roundTarget: false, wheelMultiplier: 1 };

for (const mode of ['raf', 'wall']) {
  test('pre-input ' + mode + ' projection never reads reference positions or engine ticks', () => {
    const data = capture(mode);
    const expected = mode === 'raf' ? 16.7 : 18;
    const result = projectFrameClock(data, rule);
    assert.equal(result.mode, mode);
    assert.equal(result.acceptanceEligible, false);
    assert.equal(result.diagnosticOnly, true);
    assert.equal(result.positions.length, 6);
    assert.ok(Math.abs(result.positions[0] - expected) < 1e-8);
    assert.ok(Object.isFrozen(result.positions));
  });
}

test('ambiguous, paused and unmatched tickers remain unresolved before input', () => {
  const rows = capture('wall').calibration;
  const identical = rows.map(f => ({ ...f, raf: f.wall, display: f.wall }));
  assert.equal(identifyFrameClock(identical).reason, 'ambiguous-clock');
  rows[2].controller += 1;
  assert.equal(identifyFrameClock(rows).mode, 'wall');
  rows[2].controller++;
  assert.equal(identifyFrameClock(rows).reason, 'unresolved-clock');
  rows[2].controller = rows[1].controller;
  assert.equal(identifyFrameClock(rows).reason, 'discontinuous-clock');
  assert.throws(() => identifyFrameClock(rows.slice(1)), /24 calibration/);
});

test('a projection preserves gaps, stale samples, wrong origins and reordered ticks as errors', () => {
  for (const corrupt of [
    d => d.trace.frames.splice(2, 1),
    d => d.trace.frames.pop(),
    d => d.trace.action.type = 'pointerdown',
    d => ++d.trace.frames[1].px.frameSerial,
    d => d.trace.frames[0].px.frameWallMs = NaN,
    d => d.trace.frames[0].px.frameWallMs = d.trace.input.px.frameWallMs,
    d => d.trace.frames[0].px.frameDisplayMs++,
    d => d.trace.input.px.frameSerial = 1,
    d => d.trace.action.deltaX++,
    d => d.calibration[1].wall += 3,
  ]) {
    const data = capture('wall');
    corrupt(data);
    assert.throws(() => projectFrameClock(data, rule));
  }
});

function repeatedMillisecond() {
  const data = capture('wall');
  const [first, second, third] = data.trace.frames;
  second.px.frameWallMs = first.px.frameWallMs;
  first.ms = first.rafMs + 16.6;
  second.ms = first.ms + 0.6;
  third.ms = third.rafMs + 1;
  return data;
}

test('an isolated sub-millisecond pair keeps both display updates and the zero engine step', () => {
  const data = repeatedMillisecond();
  const result = projectFrameClock(data, rule);
  assert.deepEqual(result.repeatedWallFrames, [2]);
  assert.ok(Object.isFrozen(result.repeatedWallFrames));
  assert.equal(result.positions.length, 6);
  assert.equal(result.positions[1], result.positions[0]);
  assert.equal(result.positions[2], projectFrameClock(capture('wall'), rule).positions[2]);
  assert.equal(result.acceptanceEligible, false);
});

test('equal wall stamps require independent, consecutive, sub-millisecond reads', () => {
  for (const corrupt of [
    ([a]) => { delete a.ms; },
    ([, b]) => { b.ms = NaN; },
    ([a, b]) => { b.ms = a.ms; },
    ([a, b]) => { b.ms = a.ms + 1; },
    ([a, b]) => { b.ms = a.ms - 0.2; },
    ([a, b]) => { b.px.frameWallMs = a.px.frameWallMs - 1; },
    ([a, b]) => { b.rafMs = b.px.frameDisplayMs = a.rafMs; },
    ([, b]) => { b.px.frameSerial++; },
    ([, b, c]) => { c.px.frameWallMs = b.px.frameWallMs; c.ms = b.ms + 0.2; },
  ]) {
    const data = repeatedMillisecond();
    corrupt(data.trace.frames);
    assert.throws(() => projectFrameClock(data, rule), /Inconsistent frame clock/);
  }
});
