import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const cli = fileURLToPath(new URL('../skills/visual-debug/scripts/motion-fit/cli.mjs', import.meta.url));
const root = fileURLToPath(new URL('../bin/ui-clone', import.meta.url));
const input = Array.from({ length: 21 }, (_, i) => ({ ms: i * 20, px: 120 - i * 5 }));
const holdout = input.slice(1).map(({ ms, px }, i) => ({ ms: ms - 10, px: px + (i === 3 ? 10 : 2.5) }));
const curve = { input, options: { maxErrorPx: 0.1 } };
const missed = { input, motion: true, options: { holdout } };
const flat = { input: [{ ms: 0, px: 7 }, { ms: 100, px: 7 }] };

function call(data, args, bin = cli) {
  const out = spawnSync(process.execPath, [bin, ...args], {
    input: JSON.stringify(data), encoding: 'utf8', timeout: 15000,
  });
  assert.ifError(out.error);
  return out;
}

test('batch keeps the order and evidence for valid, rejected and invalid jobs', () => {
  const jobs = [missed, curve, flat, null, { input, options: { holdout } }, curve];
  const serial = call(jobs, ['--batch', '1']);
  assert.equal(serial.status, 1);
  assert.equal(serial.stderr, '');
  const rows = JSON.parse(serial.stdout);
  assert.deepEqual(rows.map((r) => r.exitCode), [3, 0, 2, 1, 1, 0]);
  assert.equal(rows[0].result.holdout.status, 'over-budget');
  assert.deepEqual(rows[1].result, JSON.parse(call(input, ['--max-error-px', '0.1']).stdout));
  assert.equal(rows[2].result.selected, null);
  assert.match(rows[3].error, /input/);
  assert.match(rows[4].error, /Scalar/);
  assert.deepEqual(rows[5], rows[1]);
  for (const n of ['2', '4']) {
    const parallel = call(jobs, ['--batch', n, '-']);
    assert.equal(parallel.status, 1);
    assert.equal(parallel.stderr, '');
    assert.equal(parallel.stdout, serial.stdout);
  }
});

test('checkout batch carries the motion default and preserves nonzero evidence exits', () => {
  const plain = call(input, ['--motion']);
  const batch = call([{ input }, { input, motion: false }], ['fit-motion', '--batch', '2'], root);
  assert.equal(batch.status, 0, batch.stderr);
  const [a, b] = JSON.parse(batch.stdout);
  assert.deepEqual(a.result, JSON.parse(plain.stdout));
  assert.deepEqual(b.result, JSON.parse(call(input, []).stdout));
  assert.equal(call([missed], ['--batch', '4']).status, 3);
  assert.equal(call([curve, flat, missed], ['--batch', '2']).status, 2);
});

test('invalid worker counts and mixed file flags fail before starting a batch', () => {
  for (const args of [[], ['0'], ['5'], ['1.5'], ['NaN'], ['2', '--holdout'], ['1', '-', '-']]) {
    const out = call([curve], ['--batch', ...args]);
    assert.equal(out.status, 1);
    assert.equal(out.stdout, '');
    assert.match(out.stderr, /--batch/);
  }
  for (const data of [[], {}]) {
    const out = call(data, ['--batch', '2']);
    assert.equal(out.status, 1);
    assert.equal(out.stdout, '');
    assert.match(out.stderr, /nonempty/);
  }
});
