import test from 'node:test';
import assert from 'node:assert/strict';
import { classifyMotion } from '../skills/visual-debug/scripts/page-clock.mjs';

const times = [0, 50, 100];
// Each call is one visit. The n counts the visits, as a page that changes on every load would.
const visits = (px) => {
  let n = 0;
  return async (visit) => { const own = n++; return times.map((ms) => ({ ms, px: px({ ...visit, ms, n: own }) })); };
};
const kind = async (px) => {
  const report = await classifyMotion(visits(px));
  assert.deepEqual([report.diagnosticOnly, report.visits, 'acceptanceEligible' in report], [true, 6, false]);
  return [report.kind, report.runsWithoutStart];
};

test('a motion is sorted by what changes between visits, and nothing is accepted', async () => {
  assert.deepEqual(await kind(({ start, ms }) => (start ? ms : 0)), ['time-based', false]);
  assert.deepEqual(await kind(({ start, ms, frameMs }) => (start ? ms * frameMs : 0)), ['depends-on-frames', false]);
  assert.deepEqual(await kind(({ start, ms, n }) => (start ? ms * n : 0)), ['varies-between-visits', false]);
  // Each visit stands still, at a place of its own.
  assert.deepEqual(await kind(({ start, n }) => (start ? n * 9 : 0)), ['varies-between-visits', false]);
  assert.deepEqual(await kind(() => 5), ['no-movement', false]);
  assert.deepEqual(await kind(({ ms }) => ms), ['time-based', true]);
});

test('visits that cannot be compared are refused', async () => {
  const bad = [
    async () => [],
    async () => times.map((ms) => ({ ms, px: NaN })),
    async ({ frameMs }) => times.map((ms) => ({ ms: ms + frameMs, px: 1 })),
  ];
  for (const visit of bad) await assert.rejects(classifyMotion(visit), RangeError);
});
