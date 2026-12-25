import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fitMotion,
  fitLinear,
  fitSeekableMotion,
  fitCubic,
  probeKeyframeClock,
  playback,
  samplePlayback,
  sampleCubic,
} from '../skills/visual-debug/scripts/motion-fit/index.js';
import { stepCuts } from '../skills/visual-debug/scripts/motion-fit/steps.js';
import { fitShortLeg } from '../skills/visual-debug/scripts/motion-fit/cubic.js';

const earlier = 0.5 - Number.EPSILON / 4;
const clock = (middle = earlier) => ({
  delayMs: 0,
  durationMs: 1000,
  offsets: [0, 0.5, 1],
  progress: [0, middle, 1],
});
const item = (delay = 0) => ({
  timing: { direction: 'normal', delay, duration: 1000, easing: 'linear', iterations: 1, iterationStart: 0 },
  keyframes: [0, 0.5, 1].map((computedOffset) => ({ computedOffset })),
});
const edge = [0, 100, 250, 400, 499.999984, 499.999992, 500.000008, 500.000016, 550, 650, 900, 1000];
const samples = edge.map((ms) => ({ ms, px: ms < 500 ? 9 : 79 }));











test('the packaged CLI reads a separate source clock and rejects mixed flags', async () => {
  const { mkdtempSync, writeFileSync, rmSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const { join } = await import('node:path');
  const { spawnSync } = await import('node:child_process');
  const { fileURLToPath } = await import('node:url');
  const cli = fileURLToPath(new URL('../skills/visual-debug/scripts/motion-fit/cli.mjs', import.meta.url));
  const dir = mkdtempSync(join(tmpdir(), 'curve-clock-'));
  try {
    const file = join(dir, 'clock.json');
    writeFileSync(file, JSON.stringify(clock()));
    const run = (...args) =>
      spawnSync(process.execPath, [cli, '--motion', '--source-clock', file, ...args, '-'], {
        input: JSON.stringify(samples),
        encoding: 'utf8',
      });
    const result = run();
    assert.equal(result.status, 0, result.stderr);
    assert.equal(JSON.parse(result.stdout).sourceTiming.progressCuts[0].side, 'before');
    assert.equal(run('--source-keyframes', file).status, 1);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
