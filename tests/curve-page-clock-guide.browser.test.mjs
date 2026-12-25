import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright-core';
import { installPageClock, readHeld } from '../skills/visual-debug/scripts/page-clock.mjs';

const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
const ease = (u) => u * u * (3 - 2 * u);

test('the documented code for a held page clock runs as printed', { skip: !executablePath }, async (t) => {
  const browser = await chromium.launch({ headless: true, executablePath });
  t.after(() => browser.close());
  const readme = readFileSync(new URL('../skills/visual-debug/scripts/motion-fit/guide/checking.md', import.meta.url), 'utf8');
  const code = readme.slice(readme.indexOf('### Read a script-driven animation with a held clock')).match(/```js\n([^`]*)```/)[1];
  const body = code.replace(/^import .*\n/gm, '').replace("'https://example.com'", '`data:text/html,${encodeURIComponent(html)}`');
  const html = `<button id="open">x</button><div class="card" style="position:absolute;left:0;width:50px;height:50px"></div><script>document.querySelector('#open').onclick = () => { const s = performance.now(), n = document.querySelector('.card'); (function f() { const u = Math.min(1, (performance.now() - s) / 1200); n.style.left = 300 * u * u * (3 - 2 * u) + 'px'; if (u < 1) requestAnimationFrame(f); })(); };</script>`;
  const saved = {};
  await new (async () => {}).constructor('browser', 'installPageClock', 'readHeld', 'writeFileSync', 'html', body)(
    browser, installPageClock, readHeld, (name, text) => (saved[name] = JSON.parse(text)), html);
  const rows = saved['fit.json'];
  assert.equal(rows.at(-1).ms, 1200);
  for (const { ms, px } of rows) assert(Math.abs(px - 300 * ease(ms / 1200)) < 0.02, ms + ' ms: ' + px);
});
