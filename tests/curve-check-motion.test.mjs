import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { checkMotion, layoutUnit, moving, pickRows, thinPath } from '../skills/visual-debug/scripts/check-motion.mjs';

const rows = (...px) => px.map((value, i) => ({ ms: i * 10, px: value }));

test('the movement is found between its first and its last change', () => {
  assert.deepEqual(moving(rows(0, 0, 3, 5, 9, 9, 9)), { start: [10, 20], end: [30, 40] });
  assert.deepEqual(moving(rows(0, 4, 0, 0)), { start: [0, 10], end: [10, 20] });
  assert.equal(moving(rows(2, 2, 2)), null);
});

test('rows keep the measured edges and leave room for a check beside them', () => {
  const all = Array.from({ length: 21 }, (_, i) => ({ ms: i * 10, px: i }));
  const picked = pickRows(all, 40, [{ ms: 33, px: 0 }, { ms: 164, px: 9 }]);
  assert.deepEqual(picked.map((r) => r.ms), [33, 80, 120, 164]);
});

test('the layout unit is declared only when fractions show it', () => {
  assert.equal(layoutUnit(rows(0, 1.015625, 2.5)), true);
  assert.equal(layoutUnit(rows(0, 1, 2)), false);
  assert.equal(layoutUnit(rows(0, 1.3, 2.5)), false);
});

test('wrong input and an existing folder end with exit 1 before a browser opens', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'check-motion-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const command = fileURLToPath(new URL('../skills/visual-debug/scripts/check-motion.mjs', import.meta.url));
  const good = ['--url', 'file:///page.html', '--selector', 'p', '--property', 'x', '--watch-ms', '500'];
  const run = (...args) => spawnSync(process.execPath, [command, ...args], { encoding: 'utf8' });
  for (const args of [[], [...good, '--out', join(dir, 'a'), '--max-gap-ms', '9'], [...good, '--out', join(dir, 'b'), '--property', 'color']]) {
    const { status, stderr } = run(...args);
    assert.equal(status, 1);
    assert.match(stderr, /--watch-ms is longer than the movement/);
  }
  const taken = run(...good, '--out', dir);
  assert.deepEqual([taken.status, /earlier evidence/.test(taken.stderr)], [1, true]);
});

test('a thinned path keeps every movement within the tolerance', () => {
  const path = Array.from({ length: 101 }, (_, ms) => ({ ms, px: ms * 2 + (ms > 40 && ms < 44 ? 30 : 0) }));
  const kept = thinPath(path, 0.05);
  assert(kept.length < 12);
  for (const { ms, px } of path) {
    const i = Math.max(1, kept.findIndex((r) => r.ms >= ms)), [a, b] = [kept[i - 1], kept[i]];
    assert(Math.abs(a.px + ((b.px - a.px) * (ms - a.ms)) / (b.ms - a.ms) - px) <= 0.0501);
  }
});

// The page as a function of time, so that many cases run without a browser.
const smooth = (ms, start = 0, length = 1200) => { const u = Math.min(1, Math.max(0, (ms - start) / length)); return 200 * u * u * (3 - 2 * u); };
const measure = async (t, page, copied, watchMs = 1500) => {
  const out = mkdtempSync(join(tmpdir(), 'check-motion-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  let visits = 0;
  const open = async ({ times, frameMs, start = true, copy }) => {
    const visit = visits++;
    return times.map((ms) => ({ ms, px: (copy ? copied : page)(start ? ms : -1, frameMs, visit), subjectKey: 'card', readbackMs: ms, resolutionMs: 1 }));
  };
  return { ...(await checkMotion(open, { property: 'x', watchMs, copy: Boolean(copied), out })), file: (name) => JSON.parse(readFileSync(join(out, name), 'utf8')) };
};

test('a value that was read and contradicts the curve is never dropped', async (t) => {
  const bump = (ms) => smooth(ms) + (ms >= 3 && ms <= 21 ? 40 : 0);
  const [clean, bumped, copied] = await Promise.all([measure(t, (ms) => smooth(ms)), measure(t, bump), measure(t, bump, (ms) => smooth(ms))]);
  assert.deepEqual([clean.verdict, clean.curve.model], ['match', 'cubic']);
  assert.equal(bumped.curve.model, 'path');
  assert(bumped.file('path.json').some((r) => r.px > 39));
  assert.deepEqual([copied.verdict, copied.copy.largestDifference], ['mismatch', 40]);
});

test('a copy is compared before, during and after the movement of the original', async (t) => {
  const page = (ms) => smooth(ms, 400, 300);
  const copies = {
    same: page,
    before: (ms) => page(ms) + (ms >= 50 && ms <= 350 ? 80 : 0),
    after: (ms) => page(ms) + (ms >= 750 && ms <= 850 ? 80 : 0),
    random: (ms, frameMs, visit) => page(ms) + (ms >= 0 && visit % 2 ? 80 : 0),
    frames: (ms, frameMs) => page(ms) + (ms > 400 && ms < 700 ? frameMs - 16 : 0),
  };
  const results = await Promise.all(Object.values(copies).map((copy) => measure(t, page, copy, 900)));
  assert.deepEqual(results.map((r) => r.verdict), ['match', 'mismatch', 'mismatch', 'mismatch', 'mismatch']);
  assert(results.every((r) => r.widestUnreadMs <= 10));
});

test('a start on the next frame is measured and a share per frame is not', async (t) => {
  const late = (ms, frameMs) => smooth(ms, 130 + (frameMs > 2 ? frameMs % 5 : 0), 400);
  const share = (ms, frameMs) => (ms < 0 ? 0 : 300 * (1 - 0.9 ** Math.floor(ms / frameMs)));
  const [started, follower] = await Promise.all([measure(t, late, null, 700), measure(t, share, null, 700)]);
  assert.deepEqual([started.verdict, started.startsOnFrame, started.startMs], ['match', true, 130]);
  assert.deepEqual([follower.verdict, follower.kind], ['not-measured', 'depends-on-frames']);
});

test('movements without an answer or an easing say so', async (t) => {
  const pulse = (ms) => (ms > 100 && ms < 400 ? 50 * Math.sin(((ms - 100) / 300) * Math.PI) : 0);
  const [tiny, back, endless] = await Promise.all([measure(t, (ms) => smooth(ms, 0, 300) / 450, null, 600), measure(t, pulse, null, 600), measure(t, (ms) => Math.max(0, ms), null, 600)]);
  assert.match(tiny.reason, /within the budget/);
  assert.deepEqual([back.verdict, back.curve.model, back.curve.css], ['match', 'path', undefined]);
  assert.match(endless.reason, /still moves/);
  const [still, random] = await Promise.all([measure(t, () => 7, null, 600), measure(t, (ms, frameMs, visit) => (ms < 0 ? 0 : smooth(ms, 0, 300) * (1 + (visit % 3))), null, 600)]);
  assert.deepEqual([still.verdict, still.kind, random.verdict, random.kind], ['not-measured', 'no-movement', 'not-measured', 'varies-between-visits']);
});
