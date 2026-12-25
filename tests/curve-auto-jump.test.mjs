import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { fitMotion, fitSeekableMotion } from '../skills/visual-debug/scripts/motion-fit/index.js';

const expectedTimesMs = Array.from({ length: 41 }, (_, i) => 12.125 + 25 * i);
const position = (ms) => ms < 173.4821 ? -12 : ms < 510.1237 ? 46 : ms < 804.3027 ? -18 : 20;
const run = (options = {}, measure = (ms) => ({ ms, px: position(ms) })) =>
  fitSeekableMotion({ expectedTimesMs, maxSamples: 500, measure, ...options });



test('a saved schedule reproduces fine timing through the API and CLI', async (t) => {
  const path = mkdtempSync(join(tmpdir(), 'seek-jump-'));
  t.after(() => rmSync(path, { recursive: true, force: true }));
  const result = await run({ refineJumpTimes: true });
  const { training, holdout, schedule, fineTimesMs } = JSON.parse(JSON.stringify(result));
  assert.deepEqual(schedule.fineTimesMs, fineTimesMs);
  assert.deepEqual(fitMotion(training, { holdout, schedule }), result.fit);
  assert.deepEqual(fitMotion(training, { holdout, schedule, fineTimesMs }), result.fit);
  assert.throws(() => fitMotion(training, { holdout, schedule, fineTimesMs: [] }), /fineTimesMs/);
  for (const invalid of [null, [0], [fineTimesMs[0], fineTimesMs[0]], [holdout[0].ms]]) {
    assert.throws(() => fitMotion(training, { holdout, schedule: { ...schedule, fineTimesMs: invalid } }), /fineTimesMs/);
  }
  for (const [name, value] of Object.entries({ training, holdout, schedule }))
    writeFileSync(join(path, name), JSON.stringify(value));
  const cli = fileURLToPath(new URL('../skills/visual-debug/scripts/motion-fit/cli.mjs', import.meta.url));
  const child = spawnSync(process.execPath, [
    cli, '--motion', '--holdout', join(path, 'holdout'), '--schedule', join(path, 'schedule'), join(path, 'training'),
  ], { encoding: 'utf8' });
  assert.equal(result.status, 'over-budget');
  assert.equal(child.status, 3, child.stderr);
  assert.deepEqual(JSON.parse(child.stdout), JSON.parse(JSON.stringify(result.fit)));
});
