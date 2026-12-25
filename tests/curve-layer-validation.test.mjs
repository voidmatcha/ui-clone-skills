import test from 'node:test';
import assert from 'node:assert/strict';
import { fitScrollLayer, projectScrollLayer } from '../skills/visual-debug/scripts/motion-fit/index.js';

const offsets = Array.from({ length: 21 }, (_, i) => i * 5);
const row = (scrollPx, y = 100 - scrollPx, width = 100) => ({
  scrollPx,
  box: [20, y, width, 60],
});
const visit = (make = row, values = offsets) => ({
  down: values.map((s) => make(s)),
  up: values.toReversed().map((s) => make(s)),
});
const fit = ({ down, up }, validation) =>
  fitScrollLayer(down, up, validation ? { validation } : {});

test('no separate validation preserves the original model and projection contract', () => {
  const training = visit();
  const model = fit(training);
  assert.equal(model.kind, 'document');
  assert.equal(Object.hasOwn(model, 'validation'), false);
  assert.deepEqual(projectScrollLayer(model, 'up', [120, 0]).boxes, [row(120).box, row(0).box]);
  assert.deepEqual(fit(training), model);
});

test('fixed and document models report a complete agreeing separate visit', () => {
  for (const make of [(s) => row(s, 30), row]) {
    const training = visit(make);
    const validation = visit(make, offsets.map((s) => s * 0.8));
    const before = structuredClone(validation);
    const baseline = fit(training);
    const checked = fit(training, validation);
    assert.deepEqual(checked.validation, {
      status: 'pass',
      tolerancePx: 0.5,
      planned: 42,
      observed: 42,
      unsupported: 0,
      passing: 42,
      failed: 0,
      maxErrorPx: 0,
      maxLayoutErrorPx: 0,
      relativeMaxErrorPx: 0,
      directions: Object.fromEntries(
        ['down', 'up'].map((direction) => [
          direction,
          {
            status: 'pass',
            planned: 21,
            observed: 21,
            unsupported: 0,
            passing: 21,
            failed: 0,
            maxErrorPx: 0,
            layoutErrorPx: 0,
            relativeMaxErrorPx: 0,
          },
        ]),
      ),
    });
    assert.deepEqual(validation, before);
    assert(Object.isFrozen(checked.validation.directions.down));
    assert.deepEqual(
      projectScrollLayer(checked, 'down', [0, 34, 72]),
      projectScrollLayer(baseline, 'down', [0, 34, 72]),
    );
  }
});

test('a changed return scale contradicts a document rule while relative motion still agrees', () => {
  const training = visit();
  const validation = visit();
  for (const sample of validation.up) {
    sample.box[0] += 2.5;
    sample.box[2] *= 0.95;
  }
  const checked = fit(training, validation);
  assert.equal(checked.kind, 'document');
  assert.equal(checked.validation.status, 'fail');
  assert.equal(checked.validation.passing, 21);
  assert.equal(checked.validation.failed, 21);
  assert.equal(checked.validation.maxErrorPx, 5);
  assert.equal(checked.validation.maxLayoutErrorPx, 5);
  assert.equal(checked.validation.relativeMaxErrorPx, 0);
  assert.equal(checked.validation.directions.up.layoutErrorPx, 5);
  assert.equal(checked.validation.directions.down.status, 'pass');
  assert.deepEqual(projectScrollLayer(checked, 'up', offsets).boxes, offsets.map((s) => row(s).box));
});

test('a single error over the unchanged half-pixel threshold is retained', () => {
  const validation = visit();
  validation.down[5].box[3] += 0.5;
  let checked = fit(visit(), validation);
  assert.equal(checked.validation.status, 'pass');
  assert.equal(checked.validation.maxErrorPx, 0.5);
  validation.up[7].box[3] += 0.501;
  checked = fit(visit(), validation);
  assert.equal(checked.validation.status, 'fail');
  assert.equal(checked.validation.failed, 1);
  assert.equal(checked.validation.passing, 41);
  assert.equal(checked.validation.maxLayoutErrorPx, 0);
  assert.equal(checked.validation.maxErrorPx, 0.5009999999999977);
});

test('unsupported curve observations retain their denominator and prevent validation success', () => {
  const make = (s) => row(s, 100 - 0.5 * s);
  const training = visit(make);
  const baseline = fit(training);
  const validation = visit(make, offsets.map((s) => s * 1.2 - 10));
  const checked = fit(training, validation);
  assert.equal(checked.kind, 'curves');
  assert.equal(checked.validation.status, 'insufficient');
  assert.equal(checked.validation.planned, 42);
  assert.equal(checked.validation.observed, 34);
  assert.equal(checked.validation.unsupported, 8);
  assert.equal(checked.validation.passing, 34);
  assert.equal(checked.validation.failed, 0);
  assert.equal(checked.validation.maxLayoutErrorPx, null);
  assert.equal(checked.validation.relativeMaxErrorPx, null);
  assert.equal(checked.validation.maxErrorPx, 0);
  assert.deepEqual(
    projectScrollLayer(checked, 'down', [-10, 50, 110]),
    projectScrollLayer(baseline, 'down', [-10, 50, 110]),
  );
  validation.down[10].box[0] += 1;
  const conflicting = fit(training, validation);
  assert.equal(conflicting.validation.status, 'fail');
  assert.equal(conflicting.validation.failed, 1);
  assert.equal(conflicting.validation.unsupported, 8);
});

test('a fully unsupported visit has no invented zero error or passing observations', () => {
  const make = (s) => row(s, 100 - 0.5 * s);
  const training = visit(make);
  const validation = {
    down: offsets.map((s) => make(s - 201)),
    up: offsets.toReversed().map((s) => make(s + 201)),
  };
  const checked = fit(training, validation);
  assert.equal(checked.validation.status, 'insufficient');
  assert.equal(checked.validation.planned, 42);
  assert.equal(checked.validation.observed, 0);
  assert.equal(checked.validation.unsupported, 42);
  assert.equal(checked.validation.passing, 0);
  assert.equal(checked.validation.maxErrorPx, null);
  assert.equal(checked.validation.maxLayoutErrorPx, null);
  assert.equal(checked.validation.relativeMaxErrorPx, null);
});

test('sparse, repeated-only and wrong-direction visits do not establish validation success', () => {
  for (const validation of [
    visit(row, [0, 100]),
    visit(row, Array(10).fill(0).concat(Array(10).fill(100))),
    { down: offsets.toReversed().map((s) => row(s)), up: offsets.map((s) => row(s)) },
  ]) {
    const checked = fit(visit(), validation);
    assert.equal(checked.validation.status, 'insufficient');
    assert.equal(checked.validation.failed, 0);
    assert.equal(checked.validation.unsupported, 0);
    assert.equal(checked.validation.passing, checked.validation.planned);
  }
});

test('separate visits validate learned callback lag without rewriting its projections', () => {
  const values = Array.from({ length: 41 }, (_, i) => i * i);
  const make = (offsets) =>
    offsets.map((s, i) => row(s, 828 - s + 0.08 * offsets[Math.max(0, i - 1)]));
  const training = { down: make(values), up: make(values.toReversed()) };
  const validation = {
    down: make(values.map((s) => 10 + s * 0.8)),
    up: make(values.map((s) => 10 + s * 0.8).toReversed()),
  };
  const baseline = fit(training);
  const checked = fit(training, validation);
  assert.equal(checked.directions.down.lag, 1);
  assert.equal(checked.validation.status, 'pass');
  assert.equal(checked.validation.observed, 82);
  assert(checked.validation.maxErrorPx < 1e-9);
  assert.equal(Object.hasOwn(checked, 'reversible'), false);
  assert.deepEqual(
    projectScrollLayer(checked, 'down', [0, 27, 128, 519]),
    projectScrollLayer(baseline, 'down', [0, 27, 128, 519]),
  );
});
