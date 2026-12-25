import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { compareScrollLayers, compareScrollRepeats } from '../skills/visual-debug/scripts/motion-fit/index.js';

function trial() {
  const timesMs = Array.from({ length: 60 }, (_, i) => 16 * (i + 1));
  const offsetsPx = [0, ...timesMs.map((_, i) => i + 1)];
  const roles = ['nav', 'copy', 'hero'];
  const boxes = {
    nav: offsetsPx.map(() => [1, 1, 100, 20]),
    copy: offsetsPx.map((s) => [2, 120 - s, 10, 20]),
    hero: offsetsPx.map((s) => [3, 200 - s * 0.5, 30, 40]),
  };
  const [input, ...frames] = offsetsPx.map((s, frame) => {
    const px = { documentPx: s };
    for (const role of roles)
      for (const [j, key] of ['x', 'y', 'width', 'height'].entries())
        px[role + '.' + key] = boxes[role][frame][j];
    return { frame, ms: 10 + 16 * frame, rafMs: frame ? 10 + 16 * frame : null, px };
  });
  const plan = { roles, timesMs, deltaY: 60, clientX: 50, clientY: 100 };
  const subjects = roles.map((role) => ({
    role,
    visible: true,
    count: 1,
    selector: '#' + role,
    identity: { tag: 'div', attr: { id: role } },
  }));
  const trace = {
    input,
    frames,
    previousRafMs: 10,
    inputMs: 10,
    eventMs: 10,
    action: { type: 'wheel', deltaX: 0, deltaMode: 0, deltaY: 60, clientX: 50, clientY: 100 },
  };
  return {
    plan,
    reference: { trace, subjects },
    candidate: { kind: 'projection', boxes, offsetsPx, timesMs: [...timesMs] },
  };
}







test('CLI reports incomplete evidence distinctly from numeric mismatch', () => {
  const f = trial();
  for (const code of [0, 3, 2]) {
    if (code === 3) f.candidate.boxes.hero[1][0]++;
    if (code === 2) f.candidate.boxes.hero[2] = null;
    const p = spawnSync(process.execPath, ['bin/ui-clone', 'fit-motion', '--scroll-layers'], {
      input: JSON.stringify(f),
      encoding: 'utf8',
    });
    assert.equal(p.status, code, p.stderr);
    assert.equal(JSON.parse(p.stdout).coverage.planned, 3);
  }
});









test('scroll CLI distinguishes repeats from individual forecasts', () => {
  const { plan, reference, candidate } = trial();
  const captures = [reference, structuredClone(reference)];
  const check = (input, code) => {
    const r = spawnSync(process.execPath, ['bin/ui-clone', 'fit-motion', '--scroll-layers'], {
      input: JSON.stringify(input), encoding: 'utf8',
    });
    assert.equal(r.status, code, r.stderr);
    if (code !== 1) assert.equal(JSON.parse(r.stdout).kind, 'repeats');
  };
  check({plan, captures}, 0);
  captures[1].trace.input.px['hero.x']++;
  check({plan, captures}, 3);
  check({plan, captures:[...captures,null]}, 2);
  check({plan, captures, reference, candidate}, 1);
});
