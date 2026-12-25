import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const command = fileURLToPath(new URL('../skills/visual-debug/scripts/check-motion.mjs', import.meta.url));
const opened = `n.animate({ height: ['0px', '75px'] }, { duration: 200, easing: 'cubic-bezier(0.87, 0, 0.13, 1)', fill: 'both' })`;
const pages = {
  height: opened,
  bump: `${opened}; const s = performance.now(); (function f() { const m = performance.now() - s; n.style.paddingTop = m > 81 && m < 122 ? '20px' : '0px'; if (m < 200) requestAnimationFrame(f); })()`,
  created: `const m = document.createElement('div'); m.id = 'm'; document.body.append(m); m.animate({ opacity: [0, 1] }, { duration: 200, fill: 'both' })`,
};

test('one command measures a page element and says when there is no answer', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'check-motion-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  for (const [name, body] of Object.entries(pages))
    writeFileSync(join(dir, name + '.html'), `<!doctype html><button id="go">x</button><div id="n" style="position:absolute;left:0;width:50px;height:50px"></div><div id="n"></div><script>const n = document.querySelector('#n'); document.querySelector('#go').onclick = () => { ${body} };</script>`);
  const url = (name) => pathToFileURL(join(dir, name + '.html')).href;
  const run = (name, { property = 'x', copy, selector = '#n' } = {}) => new Promise((done) => {
    const out = join(dir, name + (copy ?? '')), job = spawn(process.execPath, [command, '--url', url(name), '--click', '#go', '--selector', selector, '--property', property,
      '--watch-ms', '260', '--out', out, ...(copy ? ['--copy', url(copy)] : [])]);
    let stdout = '', stderr = '';
    job.stdout.on('data', (d) => (stdout += d));
    job.stderr.on('data', (d) => (stderr += d));
    job.on('close', (code) => done({ code, out, stderr, ...(stdout && JSON.parse(stdout)) }));
  });
  // The other answers are tested without a browser in curve-check-motion.test.mjs.
  const [height, created] = await Promise.all([run('height', { property: 'height', copy: 'bump' }), run('created', { property: 'opacity', selector: '#m' })]);
  assert.deepEqual([height.curve?.model, height.curve?.checks, height.layoutUnit], ['cubic', 'within-budget', '1/64 px'], height.stderr);
  assert.deepEqual([height.diagnosticOnly, height.acceptanceEligible], [true, false]);
  assert.match(height.note, /matches 2 elements/);
  // The copy ends in the same place at the same time and jumps by 20 px on the way.
  assert.deepEqual([height.code, height.verdict], [3, 'mismatch']);
  assert(Math.abs(height.copy.largestDifference - 20) < 0.1 && height.copy.atMs > 81 && height.copy.atMs < 122);
  assert.equal(JSON.parse(readFileSync(join(height.out, 'result.json'), 'utf8')).verdict, 'mismatch');
  assert.deepEqual([created.code, created.verdict, created.from, created.to], [0, 'match', 0, 1], created.stderr);
});
