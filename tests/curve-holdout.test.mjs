import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fitMotion } from '../skills/visual-debug/scripts/motion-fit/index.js';

const train = Array.from({ length: 17 }, (_, i) => ({ ms: 50 + i * 20, px: 80 - i * 5 }));
const between = train.slice(1).map(({ ms, px }) => ({ ms: ms - 10, px: px + 2.5 }));
const mutant = between.map((row, i) => (i === 7 ? { ...row, px: row.px + 5 } : row));




test('CLI separates a suggested playback from unavailable, invalid and over-budget evidence', () => {
  const dir = mkdtempSync(join(tmpdir(), 'curve-holdout-'));
  try {
    const path = join(dir, 'between.json');
    const plan = join(dir, 'plan.json');
    writeFileSync(plan, JSON.stringify({ fit: train.map((r) => r.ms), holdout: between.map((r) => r.ms) }));
    const run = (samples, held, ...flags) => {
      writeFileSync(path, JSON.stringify(held));
      return spawnSync(
        process.execPath,
        [
          fileURLToPath(new URL('../bin/ui-clone', import.meta.url)),
          'fit-motion',
          '-',
          '--holdout',
          path,
          ...flags,
        ],
        { encoding: 'utf8', input: JSON.stringify(samples), timeout: 10000 },
      );
    };
    const result = run(train, mutant);
    assert.equal(result.status, 3, result.stderr);
    assert.equal(JSON.parse(result.stdout).holdout.status, 'over-budget');
    assert.equal(run(train, between).status, 0);
    const hints = join(dir, 'keyframes.json');
    writeFileSync(hints, '[50,170,370]');
    const timed = run(train, between, '--keyframes', hints, '--schedule', plan);
    assert.equal(timed.status, 0, timed.stderr);
    assert(JSON.parse(timed.stdout).segments.reasons.includes('measured-keyframes'));
    writeFileSync(hints, '[50,171,370]');
    assert.equal(run(train, between, '--keyframes', hints).status, 1);
    assert.equal(JSON.parse(run(train, between, '--schedule', plan).stdout).holdout.scheduleChecked, true);
    assert.equal(run(train, between.slice(1), '--schedule', plan).status, 1);
    assert.equal(run(train, between.slice(1)).status, 3);
    assert.equal(run(train, train).status, 1);
    assert.equal(
      run(
        train.map((s) => ({ ...s, px: 0 })),
        between,
      ).status,
      2,
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
