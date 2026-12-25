import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  fitMotion,
  fitSeekableMotion,
  playback,
  samplePlayback,
  sampleCubic,
} from '../skills/visual-debug/scripts/motion-fit/index.js';

const clock = Array.from({ length: 41 }, (_, i) => 50 + 20 * i);
const bend = 395.5;
const curve = (ms) =>
  ms <= bend
    ? 100 * sampleCubic((ms - 50) / (bend - 50), [0.25, 0.15, 0.8, 0.9])
    : 100 - 160 * sampleCubic((ms - bend) / (850 - bend), [0.3, 0.18, 0.75, 0.9]);
const observe = (ms) => ({ ms, px: curve(ms) });
const samples = clock.map(observe);
const opts = { sourceKeyframeTimesMs: [bend] };
const train = [
  [0, 0],
  [3, 0],
  [8, 0],
  [14, 0],
  [27.47, 0],
  [27.53, 7],
  [34, 7],
  [47.47, 7],
  [47.53, 14],
  [54, 14],
  [67.499, 14],
  [67.5, 21],
].map(([ms, px]) => ({ ms, px }));




test('checkout CLI keeps the measured clock strict and makes the alternative explicit', () => {
  const folder = mkdtempSync(join(tmpdir(), 'curve-clock-'));
  try {
    const hints = join(folder, 'source.json');
    writeFileSync(hints, JSON.stringify([bend]));
    const run = (...args) =>
      spawnSync(
        process.execPath,
        [fileURLToPath(new URL('../bin/ui-clone', import.meta.url)), 'fit-motion', ...args, '-'],
        { input: JSON.stringify(samples), encoding: 'utf8' },
      );
    assert.equal(run('--keyframes', hints).status, 1);
    assert.equal(run('--keyframes', hints, '--source-keyframes', hints).status, 1);
    const ok = run('--source-keyframes', hints);
    assert.equal(ok.status, 0, ok.stderr);
    assert.equal(JSON.parse(ok.stdout).sourceTiming.estimates[0].ms, bend);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});
