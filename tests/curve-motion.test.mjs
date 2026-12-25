import assert from 'node:assert/strict';
import test from 'node:test';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  fitSpring,
  analyzeTrack,
  compareMotion,
  fitMotion,
  playback,
  samplePlayback,
} from '../skills/visual-debug/scripts/motion-fit/index.js';

function response({ frequency = 14, decay = 2, offset = 0, step = 0, hz = 60 } = {}) {
  // Evaluate in amplitude / phase form independently of the solver basis.
  return Array.from({ length: 4 * hz + 1 }, (_, i) => {
    const t = i / hz;
    const px =
      47 -
      156 *
        (1 -
          Math.hypot(1, decay / frequency) *
            Math.exp(-decay * t) *
            Math.cos(frequency * t - Math.atan(decay / frequency) + offset));
    return { ms: 55 + 1000 * t, px: step ? Math.round(px / step) * step : px };
  });
}



const trip = Array.from({ length: 51 }, (_, i) => ({ ms: 7 + i * 10, px: Math.min(i, 20, 50 - i) * 5 }));



test('checkout and npm commands share opt-in motion results, exit codes and stdin', () => {
  const run = (file, opts, input) =>
    spawnSync(process.execPath, [fileURLToPath(new URL(file, import.meta.url)), ...opts], {
      input: JSON.stringify(input),
      encoding: 'utf8',
      timeout: 10000,
    });
  const bin = '../bin/ui-clone',
    cli = '../skills/visual-debug/scripts/motion-fit/cli.mjs';
  const output = run(bin, ['fit-motion', '-'], trip);
  assert.equal(output.status, 0, output.stderr);
  assert.deepEqual(JSON.parse(output.stdout), fitMotion(trip));
  assert.equal(output.stdout, run(cli, ['--motion', '-'], trip).stdout);
  assert.equal(run(cli, ['-'], trip).status, 2);
  assert.equal(run(bin, ['fit-motion'], []).status, 1);
  assert.equal(
    run(
      bin,
      ['fit-motion'],
      trip.map((s) => ({ ...s, px: 0 })),
    ).status,
    2,
  );
});
