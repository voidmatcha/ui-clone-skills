import test from 'node:test';
import assert from 'node:assert/strict';
import { inspectCapture } from '../skills/ui-capture/scripts/capture-ready/index.js';

test('refuses invalid arguments before reading a page', async () => {
  let calls = 0;
  const page = { evaluate: () => calls++ };
  await assert.rejects(inspectCapture(null, { selector: 'body' }), TypeError);
  for (const selector of [false, ' ', null, 'a'.repeat(4097)])
    await assert.rejects(inspectCapture(page, { selector }), TypeError);
  for (const timeoutMs of [0, NaN, 0.1, 30001, Infinity])
    await assert.rejects(inspectCapture(page, { selector: 'body', timeoutMs }), RangeError);
  assert.equal(calls, 0);
});

test('an unavailable or unresponsive page is inconclusive on the first attempt and leaks no errors', async () => {
  for (const [reason, evaluate] of [
    ['evaluation-timeout', () => new Promise(() => {})],
    [
      'evaluation-failed',
      () => {
        throw Error('private details');
      },
    ],
    [
      'evaluation-failed',
      async () => {
        throw Error('private details');
      },
    ],
  ]) {
    let calls = 0;
    const page = {
      evaluate: () => {
        calls++;
        return evaluate();
      },
    };
    const reading = await inspectCapture(page, { selector: '#private', timeoutMs: 10 });
    assert.deepEqual(reading, {
      schemaVersion: 1,
      diagnosticOnly: true,
      acceptanceEligible: false,
      status: 'inconclusive',
      reasons: [reason],
      metrics: null,
      sampledAtMs: null,
    });
    assert.equal(calls, 1);
  }
});

test('a partial or contradictory page result cannot report clear', async () => {
  const metrics = { nodes: 2, activeAnimations: 0, infiniteAnimations: 0, pendingImages: 0, failedImages: 0 };
  const valid = { status: 'clear', sampledAtMs: 1, reasons: [], metrics };
  for (const data of [
    null,
    { status: 'clear' },
    { ...valid, sampledAtMs: NaN },
    { ...valid, metrics: null },
    { ...valid, reasons: ['active-animation'] },
    { ...valid, metrics: { ...metrics, activeAnimations: 1 } },
    { ...valid, metrics: { ...metrics, nodes: -1 } },
  ]) {
    const result = await inspectCapture({ evaluate: async () => data }, { selector: 'body' });
    assert.equal(result.status, 'inconclusive');
    assert.deepEqual(result.reasons, ['invalid-observation']);
    assert.equal(result.acceptanceEligible, false);
  }
  const page = { evaluate: async () => ({ ...valid, acceptanceEligible: true, html: 'private' }) };
  const result = await inspectCapture(page, { selector: 'body' });
  assert.equal(result.status, 'clear');
  assert.equal(result.acceptanceEligible, false);
  assert.equal('html' in result, false);
});

test('the full screenshot interval determines whether a capture missed its target', async () => {
  const { inspectCaptureTiming } = await import('../skills/ui-capture/scripts/capture-ready/index.js');
  const read = (beforeMs, afterMs) =>
    inspectCaptureTiming({ requestedMs: 940, beforeMs, afterMs, earlyMs: 5, lateMs: 100 });
  assert.equal(read(935, 1040).status, 'within-window');
  assert.deepEqual(read(934, 941).reasons, ['early-start']);
  assert.deepEqual(read(1041, 1043).reasons, ['late-start']);
  const slow = read(964, 1251);
  assert.equal(slow.status, 'outside-window');
  assert.equal(slow.diagnosticOnly, true);
  assert.equal(slow.acceptanceEligible, false);
  assert.deepEqual(slow.reasons, ['late-finish']);
  assert.equal(slow.startOffsetMs, 24);
  assert.equal(slow.durationMs, 287);
  assert.equal(slow.finishOffsetMs, 311);
  assert.deepEqual(read(931, 1047).reasons, ['early-start', 'late-finish']);
  for (const pair of [[-1, 4], [3, 2], [null, 5], ['936', 940], [940, Infinity], [NaN, NaN]]) {
    const item = read(...pair);
    assert.equal(item.status, 'inconclusive');
    assert.equal(item.durationMs, null);
    assert.deepEqual(item.reasons, ['invalid-clock']);
  }
  assert.equal(inspectCaptureTiming({
    requestedMs: 0, beforeMs: 0, afterMs: 0, earlyMs: 0, lateMs: 0,
  }).status, 'within-window');
  for (const lateMs of [undefined, -1, Infinity, '100']) {
    assert.throws(() => inspectCaptureTiming({ requestedMs: 0, earlyMs: 0, lateMs }), RangeError);
  }
});
