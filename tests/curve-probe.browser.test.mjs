import test from 'node:test';
import assert from 'node:assert/strict';
import { probeMotion, keyframeTimes } from '../skills/visual-debug/scripts/motion-fit/probe.js';

test(
  'timing signals expose a brief ancestor excursion missed by an equally sized regular clock',
  {
    skip: !process.env.UI_CLONE_CHROMIUM_PATH && 'Set UI_CLONE_CHROMIUM_PATH for offline Chromium',
  },
  async () => {
    const { loadMotionRuntime } = await import('../scripts/extract/motion-runtime.mjs');
    const { collectMotionSignals } = await import('../scripts/extract/motion-signals.mjs');
    const { chromium } = loadMotionRuntime();
    const browser = await chromium.launch({
      headless: true,
      executablePath: process.env.UI_CLONE_CHROMIUM_PATH,
    });
    try {
      const page = await browser.newPage({ offline: true });
      await page.setContent('<div id="source">A</div><section><div id="copy">B</div></section>');
      await page.evaluate(() =>
        (() => {
          const animation = document.querySelector('section').animate(
            [0, 0.28, 0.3125, 0.34, 1].map((offset) => ({
              offset,
              transform: offset === 0.3125 ? 'translateX(6px)' : 'translateX(0px)',
            })),
            { duration: 160, fill: 'both' },
          );
          animation.pause();
          animation.currentTime = 0;
        })(),
      );
      const signals = await page.evaluate(collectMotionSignals);
      const hints = keyframeTimes(signals.waapi.items);
      assert(hints.includes(50));
      const measure = (ms) =>
        page.evaluate(
          (ms) =>
            (() => {
              const [animation] = document.getAnimations();
              animation.currentTime = ms;
              return {
                ms,
                referencePx: document.querySelector('#source').getBoundingClientRect().left,
                candidatePx: document.querySelector('#copy').getBoundingClientRect().left,
              };
            })(),
          ms,
        );
      const options = { maxSamples: 9, maxErrorPx: 0.5, measure };
      const uniform = await probeMotion({
        ...options,
        expectedTimesMs: Array.from({ length: 9 }, (_, i) => i * 20),
      });
      const guided = await probeMotion({
        ...options,
        expectedTimesMs: [0, 40, 80, 120, 160],
        keyframeTimesMs: hints,
      });
      assert.equal(uniform.status, 'no-miss-observed');
      assert.equal(guided.comparison.sampleCount, uniform.comparison.sampleCount);
      assert.equal(guided.comparison.maxErrorPx, 6);
      assert.equal(guided.comparison.worstMs, 50);
      assert.equal(guided.status, 'over-budget');
    } finally {
      await browser.close();
    }
  },
);

test('live input uses distinct clocks, retains the action and rejects replacement', { skip: !process.env.UI_CLONE_CHROMIUM_PATH }, async () => {
  const { chromium } = await import('playwright-core');
  const { observeInputFrames } = await import('../skills/visual-debug/scripts/motion-fit/index.js');
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  try {
    const page = await browser.newPage({ offline: true });
    await page.setContent('<style>body{margin:0}div{height:120px}</style><div></div>');
    await page.evaluate('(() => { window.observe = (' + observeInputFrames.toString() + '); })()');
    const arm = async (replace = false) => page.evaluate(replace => (async () => {
      const tick = () => new Promise(resolve => requestAnimationFrame(resolve));
      const read = () => {
        const node = document.querySelector('div');
        if (replace) node.replaceWith(node.cloneNode());
        return [{ node: replace ? document.querySelector('div') : node, key: 'box', value: 43 }];
      };
      window.run = window.observe('wheel', read, 3, 4000).catch(error => ({ error: String(error), partial: error.partial }));
      window.dispatchEvent(new WheelEvent('wheel', {deltaY:1}));
      await tick();
      await tick();
    })(), replace);
    await page.mouse.move(20,20);
    await arm();
    await page.mouse.wheel(0, 140);
    const result = await page.evaluate(() => (() => window.run)());
    assert.equal(result.acceptanceEligible, false);
    assert.equal(result.action.deltaY, 140);
    assert.equal(result.action.deltaMode, 0);
    assert.deepEqual(result.action.targetKeys, ['box']);
    assert.equal(result.frames.length, 3);
    assert.equal(result.input.rafMs,null);
    assert(Number.isFinite(result.previousRafMs));
    assert(result.eventMs <= result.inputMs && result.inputMs <= result.input.ms);
    assert(result.frames.every((r,i) => r.frame===i+1 && r.px.box===43 &&
      r.rafMs > (result.frames[i-1]?.rafMs ?? result.previousRafMs) && r.endMs>=r.ms));
    await arm(true);
    await page.mouse.wheel(0, 50);
    const broken = await page.evaluate(() => (() => window.run)());
    assert.match(broken.error, /changed subject/);
    assert.equal(broken.partial.status, 'incomplete');
    assert.equal(broken.partial.acceptanceEligible, false);
    assert.equal(broken.partial.action.deltaY, 50);
    assert.deepEqual(broken.partial.frames, []);
    const timedOut = await page.evaluate(() => (async () => {
      try { await window.observe('wheel', () => [], 3, 50); }
      catch (e) { return { error: String(e), partial: e.partial }; }
    })());
    assert.match(timedOut.error, /timeout/);
    assert.equal(timedOut.partial.input, null);
    assert.deepEqual(timedOut.partial.frames, []);
    await page.evaluate(() => (() => {
      const bound = document.querySelector('div');
      const read = () => [{ node: bound, key: 'box', value: bound.offsetHeight }];
      window.run = window.observe('wheel', read, 3, 4000);
      bound.before(document.createElement('div'));
    })());
    await page.mouse.wheel(0, 80);
    const moved = await page.evaluate(() => (() => window.run)());
    assert(moved.frames.every(f => f.px.box === 120));
    for (const mode of ['loss', 'resume', 'required', 'late', 'replace']) {
      await page.evaluate(mode => (() => {
        const node = document.querySelector('div');
        let i = 0;
        window.run = window.observe('wheel', () => {
          const frame = i++;
          const required = {node, key: 'required', value: 100};
          const extra = {
            node: mode === 'replace' && frame ? node.nextElementSibling : node,
            key: 'optional', value: 120, allowLoss: mode !== 'late' || frame > 0,
          };
          if (!frame || mode === 'replace' || (mode === 'resume' && frame > 1)) return [required, extra];
          return mode === 'required' ? [extra] : [required];
        }, 3, 4000).catch(error => ({ error: String(error), partial: error.partial }));
      })(), mode);
      await page.mouse.wheel(0, 60);
      const run = await page.evaluate(() => (() => window.run)());
      if (mode === 'loss') {
        assert.deepEqual(run.lostKeys, [{ key: 'optional', frame: 1 }]);
        assert(run.frames.every(f => f.px.required === 100 && !('optional' in f.px)));
      } else {
        assert.match(run.error, /changed subject/);
        assert.equal(run.partial.frames.length, mode === 'resume' ? 1 : 0);
      }
    }
  } finally {
    await browser.close();
  }
});
