import test from 'node:test';
import assert from 'node:assert/strict';
import { fitScrollLayer, projectScrollLayer } from '../skills/visual-debug/scripts/motion-fit/index.js';

const row = (scrollPx) => ({ scrollPx, box: [10, 110 - Math.min(30, scrollPx), 20, 20] });
const down = [0, 60, 80, 100].map(row);
const up = [100, 80, 65, 30, 20, 10, 5, 0].map(row);
const visit = Array.from({ length: 21 }, (_, i) => row(i * 4));
const validation = { down: visit, up: visit.toReversed() };
const withoutValidation = (model) => {
  const copy = structuredClone(model);
  delete copy.validation;
  return copy;
};

test('learn a reversible corner only on a separate complete round trip', () => {
  const original = fitScrollLayer(down, up);
  const held = [0, 7, 29, 35, 58, 74];
  const expected = held.map((s) => row(s).box);
  assert.notDeepEqual(projectScrollLayer(original, 'down', held).boxes, expected);
  const pooled = fitScrollLayer(down, up, { validation });
  assert.equal(pooled.reversible.observed, 42);
  assert.ok(pooled.reversible.directionalMaxErrorPx > 10);
  assert.ok(pooled.reversible.maxErrorPx < 1e-9);
  assert.equal(pooled.validation.status, 'pass');
  assert.equal(pooled.validation.observed, 42);
  assert.equal(pooled.validation.unsupported, 0);
  assert.deepEqual(projectScrollLayer(pooled, 'down', held).boxes, expected);
  assert.equal(projectScrollLayer(pooled, 'up', [102, 94]).boxes[0], null);
  assert.ok(!pooled.directions.down.knots.some((p) => p.scrollPx === 4));
  assert.equal(pooled.acceptanceEligible, false);
});

test('one conflicting frame, conflicting direction or short visit keeps the directional model', () => {
  const base = fitScrollLayer(down, up);
  for (const v of [0, 2, 20]) {
    const trial = structuredClone(validation);
    trial.up[v].box[0] += 0.501;
    const checked = fitScrollLayer(down, up, { validation: trial });
    assert.deepEqual(withoutValidation(checked), base);
    assert.equal(checked.validation.status, 'fail');
  }
  for (const trial of [
    { down, up },
    { ...validation, up: visit.slice(0, 2) },
    { ...validation, down: [...visit, row(101)] },
    { ...validation, up: visit },
  ])
    assert.deepEqual(withoutValidation(fitScrollLayer(down, up, { validation: trial })), base);
  const shifted = structuredClone(up);
  shifted.at(-1).box[0] += 2;
  assert.deepEqual(
    withoutValidation(fitScrollLayer(down, shifted, { validation })),
    fitScrollLayer(down, shifted),
  );
  assert.throws(() => fitScrollLayer(down, up, { validation: { down: [null, null], up } }));
});
