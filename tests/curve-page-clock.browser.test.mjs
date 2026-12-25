import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright-core';
import { installPageClock, readHeld } from '../skills/visual-debug/scripts/page-clock.mjs';

const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
const ease = (u) => u * u * (3 - 2 * u);
const box = '<div id="n" style="position:absolute;left:0;width:50px;height:50px"></div>';
const read = () => document.getElementById('n').getBoundingClientRect().left;
const every = (step, end) => Array.from({ length: end / step + 1 }, (_, i) => i * step);

test('a held page clock reads a script-driven animation at any time', { skip: !executablePath, concurrency: true }, async (t) => {
  const browser = await chromium.launch({ headless: true, executablePath });
  t.after(() => browser.close());
  const context = await browser.newContext();
  await context.addInitScript(installPageClock);
  // Every visit is a page of its own, so the parts wait for rendering at the same time.
  const parts = [], part = (name, run) => parts.push(t.test(name, run));
  const visit = async (options, html = box) => {
    const page = await context.newPage();
    await page.goto('data:text/html,' + encodeURIComponent(html));
    try { return await readHeld(page, { read, ...options }); } finally { await page.close(); }
  };
  part('a script that takes a start time of 0 for none still moves', async () => {
    const html = box + `<script>let start = performance.now();
      (function draw(now) { if (start && now) n.style.left = Math.min(100, now - start) + 'px'; requestAnimationFrame(draw); })();</script>`;
    const rows = await visit({ times: [0, 400] }, html);
    assert.equal(rows[1].px, 100);
  });
  const frame = () => {
    const from = performance.now(), node = document.getElementById('n');
    (function draw(now) {
      const u = Math.min(1, ((now ?? from) - from) / 900);
      node.style.transform = `translateX(${300 * u * u * (3 - 2 * u)}px)`;
      if (u < 1) requestAnimationFrame(draw);
    })();
  };
  part('frames, and any spacing between them', async () => {
    for (const frameMs of [16, 7]) {
      const rows = await visit({ start: frame, times: every(9, 900), frameMs });
      for (const { ms, px, readbackMs, resolutionMs } of rows) {
        assert(Math.abs(px - 300 * ease(ms / 900)) < 0.02, ms + ' ms: ' + px);
        assert(Math.abs(readbackMs - ms) < 1e-6 && resolutionMs === 1);
      }
    }
  });
  part('the first frame comes at the start, whatever is read first', async () => {
    // This tween counts from its first frame, so a read list that begins later must not move it.
    const start = () => {
      const node = document.getElementById('n');
      let from;
      requestAnimationFrame(function draw(now) { from ??= now; node.style.transform = `translateX(${Math.min(300, (now - from) / 3)}px)`; requestAnimationFrame(draw); });
    };
    for (const times of [[0, 450], [37, 450]]) assert(Math.abs((await visit({ start, times, frameMs: 7 })).at(-1).px - 150) < 0.02, String(times));
  });
  part('timers run in order at their own times', async () => {
    const start = () => {
      const node = document.getElementById('n'), from = Date.now(), log = [];
      const put = (value) => { log.push(value + '@' + (Date.now() - from)); node.title = log.join(' '); };
      setTimeout(put, 30, 'c'); setTimeout(put, 10, 'a'); setTimeout(put, 10, 'b');
      clearTimeout(setTimeout(put, 5, 'never'));
      const key = setInterval(() => { put('i'); if (log.length > 5) clearInterval(key); }, 12);
    };
    const [row] = await visit({ start, times: [50], read: () => document.getElementById('n').title });
    assert.equal(row.px, 'a@10 b@10 i@12 i@24 c@30 i@36');
  });
  part('CSS and Web Animations move with it, and what the page paused stays', async () => {
    const run = (more) => `() => { const a = document.getElementById('n').animate([{ transform: 'none' }, { transform: 'translateX(300px)' }], { duration: 900, fill: 'both', delay: 100 }); ${more} }`;
    const at = async (more) => (await visit({ start: run(more), times: [50, 550, 1000, 1200] })).map((r) => Math.round(r.px));
    assert.deepEqual(await at(''), [0, 150, 300, 300]);
    assert.deepEqual(await at('setTimeout(() => a.pause(), 550);'), [0, 150, 150, 150]);
    assert.deepEqual(await at('a.pause(); setTimeout(() => a.play(), 500);'), [0, 0, 133, 200]);
    const style = `<style>#n{transition:transform 900ms linear}</style>${box}`;
    const rows = await visit({ start: () => { const n = document.getElementById('n'); n.offsetLeft; n.style.transform = 'translateX(300px)'; }, times: [0, 450, 900] }, style);
    assert.deepEqual(rows.map((r) => Math.round(r.px)), [0, 150, 300]);
  });
  part('chained, paused, cancelled and late-started motion reads as the page asked', async () => {
    const animate = `const n = document.getElementById('n'), go = (x, y, ms) => n.animate([{ transform: \`translateX(\${x}px)\` }, { transform: \`translateX(\${y}px)\` }], { duration: ms, fill: 'both' });`;
    const keyframes = (more) => `<style>@keyframes k{to{transform:translateX(300px)}}#n{animation:k 900ms linear both}${more}</style>${box}`;
    const times = [0, 200, 400, 600, 800, 1000];
    const inner = `<script>const s=performance.now();(function f(){n.style.left=Math.min(300,(performance.now()-s)/3)+'px';requestAnimationFrame(f)})()</script>`;
    const cases = {
      onfinish: [`${animate} go(0, 300, 300).onfinish = () => go(300, 600, 600);`, [0, 200, 350, 450, 550, 600]],
      transitionend: [`const n = document.getElementById('n'); n.style.transition = 'transform 300ms linear'; n.offsetLeft; n.style.transform = 'translateX(300px)';
        n.addEventListener('transitionend', () => { n.style.transition = 'transform 600ms linear'; n.style.transform = 'translateX(600px)'; }, { once: true });`, [0, 200, 350, 450, 550, 600]],
      'startTime set back': [`${animate} go(0, 300, 900).startTime = document.timeline.currentTime - 450;`, [150, 217, 283, 300, 300, 300]],
      'toggled by playState': [`${animate} const a = go(0, 300, 900); setTimeout(() => a.playState === 'running' ? a.pause() : a.play(), 400);`, [0, 67, 133, 133, 133, 133]],
      'paused, then reversed': [`${animate} const a = go(0, 300, 900); setTimeout(() => a.pause(), 400); setTimeout(() => a.reverse(), 600);`, [0, 67, 133, 133, 67, 0]],
      'frame cancelled by an earlier frame': [`const n = document.getElementById('n'); let x = 0, id; (function stop() { if (performance.now() >= from + 200) cancelAnimationFrame(id); requestAnimationFrame(stop); })();
        (function draw() { n.style.left = (x = performance.now() - from) + 'px'; id = requestAnimationFrame(draw); })();`.replace('let x', 'const from = performance.now(); let x'), [0, 184, 184, 184, 184, 184]],
      'nested timers wait 4 ms': [`const n = document.getElementById('n'); let x = 0; (function step() { n.style.left = ++x + 'px'; setTimeout(step, 0); })();`, [6, 54, 104, 154, 204, 254]],
      'awaited zero-delay loop': [`const n = document.getElementById('n'); (async () => { for (let x = 1; ; x++) { n.style.left = x + 'px'; await new Promise((done) => setTimeout(done, 0)); } })();`, [6, 54, 104, 154, 204, 254]],
      'CSS-paused animation played by the page': [`document.getElementById('n').getAnimations()[0].play();`, [0, 67, 133, 200, 267, 300], keyframes('#n{animation-play-state:paused}'), 0],
      'shadow root written in the HTML': ['', [0, 67, 133, 200, 267, 300],
        `<div id="n"><template shadowrootmode="open"><style>@keyframes k{to{transform:translateX(300px)}}div{position:absolute;left:0;width:50px;height:50px;animation:k 900ms linear both}</style><div></div></template></div>`,
        0, () => document.getElementById('n').shadowRoot.querySelector('div').getBoundingClientRect().left],
      'cancelled, then moved by the page': [`${animate} const a = go(0, 300, 900); setTimeout(() => { a.cancel(); a.currentTime = 450; }, 300);`, [0, 67, 150, 150, 150, 150]],
      'paused by CSS': ['', [0, 0, 0, 0, 0, 0], keyframes('#n{animation-play-state:paused}'), 0],
      'paused by a class': [`setTimeout(() => document.getElementById('n').classList.add('p'), 400);`, [0, 67, 133, 133, 133, 133], keyframes('.p{animation-play-state:paused!important}'), 0],
      'observer starts it': [`${animate} new IntersectionObserver((_, o) => { o.disconnect(); go(0, 300, 900); }).observe(n);`, [0, 67, 133, 200, 267, 300]],
      'a timer that throws': [`${animate} go(0, 300, 900); setTimeout(() => { throw Error('page bug'); }, 100);`, [0, 67, 133, 200, 267, 300]],
      'handler attached after loading': [`document.getElementById('n').click();`, [0, 67, 133, 200, 267, 300],
        `${box}<script>setTimeout(() => { n.onclick = () => n.animate([{ transform: 'none' }, { transform: 'translateX(300px)' }], { duration: 900, fill: 'both' }); }, 300)</script>`],
      'inside a shadow root': [`const host = document.getElementById('n'), n = document.createElement('div'); n.style.cssText = 'position:absolute;left:0;width:50px;height:50px';
        const css = document.createElement('style'); css.textContent = '@keyframes k{to{transform:translateX(300px)}}div{animation:k 900ms linear both}';
        host.attachShadow({ mode: 'open' }).append(css, n); host.inner = n;`, [0, 67, 133, 200, 267, 300], box, undefined, () => document.getElementById('n').inner.getBoundingClientRect().left],
      'SVG animation added later': [`document.body.insertAdjacentHTML('beforeend', '<svg width="400" height="50" style="position:absolute;left:0;top:0"><rect id="r" width="50" height="50"><animate attributeName="x" from="0" to="300" dur="0.9s" fill="freeze"/></rect></svg>');`,
        [0, 67, 133, 200, 267, 300], box, undefined, () => document.getElementById('r').getBoundingClientRect().left],
      'inside a frame': [`const f = document.createElement('iframe'); f.srcdoc = ${JSON.stringify(box + inner)}; f.id = 'f'; document.body.append(f); await new Promise((done) => (f.onload = done));`, null],
    };
    await Promise.all(Object.entries(cases).map(async ([name, [code, expected, html = box, leadMs, readOther]]) => {
      const options = { start: `async () => { ${code} }`, times, frameMs: 8, ...(leadMs === undefined ? {} : { leadMs }) };
      if (readOther) options.read = readOther;
      if (!expected) options.read = () => document.getElementById('f').contentDocument.getElementById('n').getBoundingClientRect().left;
      const px = (await visit(options, html)).map((r) => r.px);
      if (!expected) return assert(px[2] - px[1] > 60 && px[2] - px[1] < 73, name + ': ' + px);
      px.forEach((x, i) => assert(Math.abs(x - expected[i]) <= 9, `${name} at ${times[i]} ms: ${px.map(Math.round)}`));
    }));
  });
  part('start may return an animation that has not finished', async () => {
    const rows = await visit({ start: () => document.getElementById('n').animate([{ transform: 'none' }, { transform: 'translateX(300px)' }], { duration: 900, fill: 'both' }).finished, times: [0, 450] });
    assert.deepEqual(rows.map((r) => Math.round(r.px)), [0, 150]);
    await assert.rejects(visit({ start: () => { throw Error('start failed'); }, times: [0] }), /start failed/);
  });
  part('an iframe that leaves, reloads or arrives late does not stop the clock', async () => {
    const start = () => document.getElementById('n').animate([{ transform: 'none' }, { transform: 'translateX(300px)' }], { duration: 900, fill: 'both' });
    const frames = [
      '<iframe srcdoc="<script>setTimeout(() => frameElement.remove(), 1300)</script>"></iframe>',
      '<iframe srcdoc="<script>setTimeout(() => location.reload(), 1300)</script>"></iframe>',
      `<script>addEventListener('load', () => { const f = document.createElement('iframe'); f.src = '/late'; document.body.append(f); })</script>`,
    ];
    await Promise.all(frames.map(async (frame) => {
      const page = await context.newPage();
      await page.route('**/*', async (route) => {
        const late = route.request().url().endsWith('/late');
        if (late) await new Promise((done) => setTimeout(done, 300));
        await route.fulfill({ contentType: 'text/html', body: late ? '<p>late</p>' : box + frame });
      });
      await page.goto('http://local.test/');
      const rows = await readHeld(page, { start, read, times: [0, 300, 600, 900] });
      assert.deepEqual(rows.map((r) => Math.round(r.px)), [0, 100, 200, 300], frame);
      await page.close();
    }));
  });
  part('motion that counts frames differs between two spacings', async () => {
    const start = () => {
      const node = document.getElementById('n');
      let x = 0;
      (function draw() { x += (300 - x) * 0.1; node.style.transform = `translateX(${x}px)`; requestAnimationFrame(draw); })();
    };
    const [a, b] = await Promise.all([16, 7].map((frameMs) => visit({ start, times: every(80, 800), frameMs })));
    assert(Math.max(...a.map((r, i) => Math.abs(r.px - b[i].px))) > 20);
  });
  part('a page without the clock and times out of order are refused', async () => {
    const plain = await browser.newPage();
    await assert.rejects(readHeld(plain, { times: [0, 10], read: () => 0 }), /installPageClock/);
    await assert.rejects(visit({ times: [10, 10] }), /strictly increase/);
  });
  part('an observer reports in the frame that brings its element into view', async () => {
    const page = await context.newPage();
    await page.goto('data:text/html,' + encodeURIComponent('<body style="height:9000px"><div id="n" style="margin-top:3000px;height:50px"></div>'));
    const seen = await page.evaluate(async () => {
      const clock = window.__pageClock, frames = [];
      let shown = null;
      new IntersectionObserver((entries) => { shown = entries.at(-1).isIntersecting; }).observe(document.getElementById('n'));
      await clock.to(16);
      for (let i = 0; i < 40; i++) {
        scrollTo(0, i % 2 ? 0 : 2900);
        await clock.to(clock.now() + 16);
        frames.push(shown === !(i % 2)); // a report that is one frame late says the opposite
      }
      return frames;
    });
    assert.deepEqual(seen, Array(40).fill(true));
  });
  part('the documented code runs as printed', async () => {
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
  await Promise.all(parts);
});
