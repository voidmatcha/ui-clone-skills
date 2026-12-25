import test from 'node:test';
import assert from 'node:assert/strict';
import { connectScrollController } from '../skills/visual-debug/scripts/scroll-controller.mjs';
import { installFrameClock, projectFrameClock } from '../skills/visual-debug/scripts/scroll-clock.mjs';

async function fixture(browser, expose = '', independent = false) {
  const page = await browser.newPage({ offline: true });
  const html = `<!DOCTYPE html><div style="height:2400px"></div>
    <script type="module">
      export class Scroll {
        constructor() {
          this.options = { wrapper: window, smoothWheel: true, wheelMultiplier: 1.25, lerp: 0.1 };
          this.animatedScroll = this.targetScroll = this.time = 0;
          this.limit = document.scrollingElement.scrollHeight - innerHeight;
          this.raf = t => {
            const dt = t - this.time;
            this.time = t;
            if (this.targetScroll !== this.animatedScroll) {
              const alpha = 1 - Math.exp(-0.1 * dt * 0.06);
              this.animatedScroll += alpha * (this.targetScroll - this.animatedScroll);
            }
            requestAnimationFrame(this.raf);
          };
          this.onNativeScroll = () => { this.targetScroll = this.animatedScroll = this.actualScroll; };
          addEventListener('scroll', this.onNativeScroll);
          addEventListener('wheel', e => {
            e.preventDefault();
            this.scrollTo(this.targetScroll + e.deltaY * this.options.wheelMultiplier);
          }, { passive: false });
          requestAnimationFrame(this.raf);
        }
        get actualScroll() { return scrollY; }
        scrollTo(y) { y = Math.round(y); this.targetScroll = y; }
        destroy() { removeEventListener('scroll', this.onNativeScroll); }
      }
      const instance = new Scroll();
      ${expose}
      window.probes = new Set();
      const add = window.addEventListener, remove = window.removeEventListener;
      window.addEventListener = (t, f, o) => {
        if (t === 'wheel') probes.add(f);
        return add.call(window, t, f, o);
      };
      window.removeEventListener = (t, f, o) => {
        probes.delete(f);
        return remove.call(window, t, f, o);
      };
    </script>`;
  if (independent) {
    await installFrameClock(page);
    await page.goto('data:text/html,' + encodeURIComponent(html));
  } else {
    await page.setContent(html);
  }
  await page.mouse.move(90, 90);
  return page;
}

test('Chromium wheel capture binds the registered controller and releases failed probes', {
  skip: !process.env.UI_CLONE_CHROMIUM_PATH && 'Set UI_CLONE_CHROMIUM_PATH for offline Chromium',
}, async t => {
  const { loadMotionRuntime } = await import('../scripts/extract/motion-runtime.mjs');
  const { chromium } = loadMotionRuntime();
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  try {
    for (const [source, expose] of [
      ['global', 'window.lenis = instance;'],
      ['constructor', 'window.Lenis = Scroll;'],
      ['listener', ''],
    ]) {
      await t.test(source, async () => {
        const page = await fixture(browser, expose);
        if (source !== 'global') await assert.rejects(connectScrollController(page), /No exposed/);
        const controller = await connectScrollController(page, { inspectModule: source !== 'global' });
        try {
          assert.equal(controller.source, source);
          assert.equal(controller.acceptanceEligible, false);
          assert.deepEqual(controller.rule, { wheelMultiplier: 1.25, roundTarget: true, lerp: 0.1 });
          const { initial, trace } = await controller.recordWheel(140, { count: 4 });
          assert.equal(initial.startPx, 0);
          assert.equal(trace.frames.length, 4);
          assert.equal(trace.input.px.documentPx, 0);
          assert.ok(trace.frames[3].px.controllerMs > trace.input.px.controllerMs);
          assert.equal(trace.acceptanceEligible, false);
          assert.equal(await page.evaluate(() => (() => window.probes.size)()), 0);
        } finally {
          await controller.close();
          await controller.close();
          await page.close();
        }
      });
    }
    await t.test('isolate recycled and replaced subjects without losing neighboring observations', async () => {
      const page = await fixture(browser, 'window.lenis = instance;');
      const probe = await connectScrollController(page);
      try {
        await page.evaluate(() => (() => {
          const div = document.querySelector('div');
          div.innerHTML = '<p>Card A</p><p>Card B</p><p>Static</p>';
          window.addEventListener('wheel', () => {
            const [first, second, third] = div.children;
            first.textContent = 'Card C';
            second.replaceWith(second.cloneNode(true));
            third.classList.add('is-active');
            third.style.transform = 'translateY(5px)';
          }, { once: true });
        })());
        const subjects = ['recycled', 'replaced', 'stable'].map((role, i) => ({
          role, selector: 'p:nth-of-type(' + (i + 1) + ')',
        }));
        const r = await probe.recordWheel(60, { subjects, count: 4 });
        assert.equal(r.subjects[0].reason, 'identity changed');
        assert.deepEqual(r.subjects[0].changedFields, ['text']);
        assert.equal(r.subjects[0].lostFrame, 1);
        assert.equal(r.subjects[1].reason, 'replaced');
        assert.equal(r.subjects[2].reason, undefined);
        assert.equal(r.trace.frames.length, 4);
        assert.ok(r.trace.input.px['replaced.width'] > 0);
        for (const frame of r.trace.frames) {
          assert.equal(frame.px['recycled.width'], undefined);
          assert.equal(frame.px['replaced.width'], undefined);
          assert.ok(frame.px['stable.width'] > 0);
          assert.equal(frame.px['stable.y'] - r.trace.input.px['stable.y'], 5);
        }
      } finally {
        await probe.close();
        await page.close();
      }
    });
    await t.test('rebind planned boxes for each input and keep refused roles', async () => {
      const page = await fixture(browser, 'window.lenis = instance;');
      const probe = await connectScrollController(page);
      try {
        const subjects = [{ role: 'hero', selector: 'div' }, { role: 'copy', selector: 'article' }];
        const first = await probe.recordWheel(60, { subjects, count: 3 });
        assert.equal(first.subjects[0].identity.tag, 'div');
        assert.equal(first.subjects[1].reason, 'missing');
        assert.equal(first.trace.input.px['hero.height'], 2400);
        assert.equal(first.trace.frames.at(-1).px['hero.height'], 2400);
        assert.equal(first.trace.frames.at(-1).px['copy.height'], undefined);
        subjects[0].identity = first.subjects[0].identity;
        await page.evaluate(() => (() => { document.querySelector('div').id = 'other'; })());
        const back = await probe.recordWheel(-60, { subjects, count: 3 });
        assert.equal(back.subjects[0].reason, 'identity mismatch');
        assert.deepEqual(back.subjects[0].changedFields, ['attr.id']);
        assert.equal(back.trace.input.px['hero.height'], undefined);
        assert.equal(back.trace.frames.length, 3);
        await assert.rejects(probe.recordWheel(60, { subjects, read: () => [] }), /wheel options/);
        await assert.rejects(probe.recordWheel(60, { subjects: Array(16).fill(subjects[0]) }), /wheel options/);
      } finally {
        await probe.close();
        await page.close();
      }
    });

    await t.test('pre-input calibration drives a separate prediction of the native wheel response', async () => {
      const page = await fixture(browser, 'window.lenis = instance;', true);
      const controller = await connectScrollController(page);
      try {
        const capture = await controller.recordWheel(140, {
          count: 12, frameClock: true,
          read: () => [{ node: document.scrollingElement, key: 'actual', value: window.lenis.animatedScroll }],
        });
        const prediction = projectFrameClock(capture, controller.rule);
        assert.equal(prediction.mode, 'raf');
        assert.equal(prediction.acceptanceEligible, false);
        assert.equal(prediction.positions.length, 12);
        for (const [i, f] of capture.trace.frames.entries()) {
          assert.ok(Math.abs(f.px.actual - prediction.positions[i]) < 1e-6);
        }
        assert.ok(prediction.positions.at(-1) > 0);
      } finally {
        await controller.close();
        await page.close();
      }
    });
    await t.test('preflight waits for input availability without sending a wheel', async () => {
      const page = await fixture(browser, 'window.lenis = instance; instance.isStopped = true;');
      const controller = await connectScrollController(page);
      try {
        await assert.rejects(controller.waitForReady(125), /stopped/);
        await assert.rejects(controller.recordWheel(120), /stopped/);
        await page.evaluate(() => (() => { window.lenis.isStopped = false; })());
        const ready = await controller.waitForReady(3000);
        assert.ok(ready.waitMs > 0 && ready.limitPx > 0);
        assert.equal(ready.acceptanceEligible, false);
        assert.equal(await page.evaluate(() => (() => window.lenis.targetScroll)()), 0);
      } finally {
        await controller.close();
        await page.close();
      }
    });
    await t.test('a detached native listener cannot certify a stale instance', async () => {
      const page = await fixture(browser, 'window.lenis = instance;');
      const controller = await connectScrollController(page);
      try {
        await page.evaluate(() => (() => window.lenis.destroy())());
        await assert.rejects(controller.recordWheel(120), /unique document scroll listener/);
      } finally {
        await controller.close();
        await page.close();
      }
    });
    await t.test('failed dispatch, stale configuration, and close during lead-in', async () => {
      const page = await fixture(browser, 'window.lenis = instance;');
      const client = {
        context: () => ({ newCDPSession: () => page.context().newCDPSession(page) }),
        waitForTimeout: () => Promise.resolve(),
        mouse: { wheel: () => { throw Error('Dispatch failed'); } },
      };
      const controller = await connectScrollController(client);
      const outstanding = () => page.evaluate(() => (() => window.probes.size)());
      try {
        await assert.rejects(controller.recordWheel(140), /Dispatch failed/);
        assert.equal(await outstanding(), 0);
        await page.evaluate(() => (() => { window.lenis.options.wheelMultiplier += 1; })());
        await assert.rejects(controller.recordWheel(140), /failed to arm/);
        assert.equal(await outstanding(), 0);
        await page.evaluate(() => (() => { window.lenis.options.wheelMultiplier -= 1; })());
        client.waitForTimeout = () => controller.close();
        await assert.rejects(controller.recordWheel(140), /closed/);
        assert.equal(await outstanding(), 0);
      } finally {
        await controller.close();
        await page.close();
      }
    });
    await t.test('in-place drift during capture retains only complete readings', async () => {
      const page = await fixture(browser, 'window.lenis = instance;');
      const controller = await connectScrollController(page);
      try {
        await assert.rejects(controller.recordWheel(120, {
          read: () => { window.lenis.options.lerp = 0.3; return []; },
        }), e => /Changed controller/.test(e.message) &&
          e.partial.status === 'incomplete' && e.partial.frames.length === 0);
      } finally {
        await controller.close();
        await page.close();
      }
    });
  } finally {
    await browser.close();
  }
});
