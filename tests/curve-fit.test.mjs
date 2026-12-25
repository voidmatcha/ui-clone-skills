import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { analyzeTrack, fitCubic, fitLinear, sampleCubic } from '../skills/visual-debug/scripts/motion-fit/index.js';

const rows = (values) => values.map((px, i) => ({ ms: 100 + (i * 50) / 3, px }));
const straight = rows([0, 1, 2, 3, 4, 5, 6, 7, 8]);








test('CLI distinguishes playback, valid but insufficient, and malformed input', () => {
  const cli = fileURLToPath(new URL('../skills/visual-debug/scripts/motion-fit/cli.mjs', import.meta.url));
  const run = (input, args = []) =>
    spawnSync(process.execPath, [cli, ...args], {
      input: JSON.stringify(input),
      encoding: 'utf8',
      timeout: 10000,
    });
  const ok = run(straight, ['--max-error-px', '0.1', '-']);
  assert.equal(ok.status, 0, ok.stderr);
  assert.deepEqual(JSON.parse(ok.stdout), analyzeTrack(straight, { maxErrorPx: 0.1 }));
  const empty = run(rows([1, 1]));
  assert.equal(empty.status, 2);
  assert.equal(JSON.parse(empty.stdout).selected, null);
  for (const bad of [run({}), run(straight, ['--axis', 'z']), run(straight, ['--max-error-px', 'NaN'])]) {
    assert.equal(bad.status, 1);
    assert.equal(bad.stdout, '');
    assert.ok(bad.stderr);
  }
});
