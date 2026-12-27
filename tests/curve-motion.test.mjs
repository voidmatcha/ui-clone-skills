import assert from 'node:assert/strict';
import test from 'node:test';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  fitMotion,
} from '../skills/visual-debug/scripts/motion-fit/index.js';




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
