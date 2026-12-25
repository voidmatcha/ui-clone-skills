import test from 'node:test';
import assert from 'node:assert/strict';
import { fitScrollLayer, projectScrollLayer } from '../skills/visual-debug/scripts/motion-fit/layer.js';

const offsets = Array.from({ length: 41 }, (_, i) => i * i);
const row = (scrollPx, y) => ({ scrollPx, box: [20, y, 100, 60] });
const lagRows = (values) => values.map((s, i) => row(s, 828 - s + 0.08 * values[Math.max(0, i - 1)]));

// Callback order can differ even when scroll and observation timestamps agree.
// This diagnostic uses only the fitted rule and the planned input offsets.
test('lag sensitivity reports callback-order exposure without changing projection', () => {
  const model = fitScrollLayer(lagRows(offsets), lagRows(offsets.toReversed()));
  const held = [0, 112, 204, 280, 344, 397];
  const result = projectScrollLayer(model, 'down', held);
  assert(Math.abs(result.sensitivity.maxLagEffectPx - 112 * 0.08) < 1e-9);
  assert.equal(result.sensitivity.maxCalibrationSpreadPx, 0);
  assert.equal(result.acceptanceEligible, false);
  assert(Object.isFrozen(result.sensitivity));
  for (const [i, s] of held.entries()) {
    const expected = [20, 828 - s + 0.08 * held[Math.max(0, i - 1)], 100, 60];
    assert(result.boxes[i].every((value, j) => Math.abs(value - expected[j]) < 1e-9));
  }
  const saved = JSON.parse(JSON.stringify(model));
  assert.deepEqual(projectScrollLayer(saved, 'down', held), result);
});

test('lag sensitivity remains unknown when the input extends beyond measured geometry', () => {
  const model = fitScrollLayer(lagRows(offsets), lagRows(offsets.toReversed()));
  const result = projectScrollLayer(model, 'down', [0, 1700]);
  assert.equal(result.boxes[1], null);
  assert.equal(result.sensitivity.maxLagEffectPx, null);
});

test('conflicting repeated positions retain their measured spread', () => {
  const down = [row(0, 10), row(50, 20), row(50, 26), row(100, 30)];
  const up = [row(100, 30), row(50, 22), row(50, 24), row(0, 10)];
  const model = fitScrollLayer(down, up);
  assert.equal(model.directions.down.lag, 0);
  const result = projectScrollLayer(model, 'down', [0, 50, 100]);
  assert.deepEqual(result.sensitivity, {
    maxLagEffectPx: null,
    maxCalibrationSpreadPx: 6,
  });
  assert.equal(result.boxes[1][1], 23);
  assert.equal(projectScrollLayer(model, 'up', [100, 50]).sensitivity.maxCalibrationSpreadPx, 2);
});

test('fixed and document rules have no callback lag or duplicate-position ambiguity', () => {
  for (const make of [(s) => row(s, 30), (s) => row(s, 300 - s)]) {
    const model = fitScrollLayer(offsets.map(make), offsets.toReversed().map(make));
    const result = projectScrollLayer(model, 'down', [0, 100]);
    assert.deepEqual(result.sensitivity, { maxLagEffectPx: 0, maxCalibrationSpreadPx: 0 });
  }
});

test('an unrepresentable sensitivity stays unknown while finite boxes remain available', () => {
  const model = JSON.parse(
    JSON.stringify(fitScrollLayer(lagRows(offsets), lagRows(offsets.toReversed()))),
  );
  const curve = model.directions.down;
  curve.basis = 0;
  curve.knots = [
    { scrollPx: 0, box: [0, -Number.MAX_VALUE, 100, 60], spreadPx: 0 },
    { scrollPx: 1, box: [0, Number.MAX_VALUE, 100, 60], spreadPx: 0 },
  ];
  curve.rangePx = [0, 1];
  const result = projectScrollLayer(model, 'down', [0, 1]);
  assert(result.boxes.flat().every(Number.isFinite));
  assert.equal(result.sensitivity.maxLagEffectPx, null);
});
