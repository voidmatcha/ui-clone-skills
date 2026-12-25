import test from 'node:test';
import assert from 'node:assert/strict';
import { inspectScrollPhases } from '../skills/visual-debug/scripts/motion-fit/index.js';
import { bindScrollSubjects } from '../skills/visual-debug/scripts/scroll-subjects.mjs';
import { recordScrollPhases } from '../skills/visual-debug/scripts/scroll-phases.mjs';

test('a phase probe retains the trusted callback clock, including when follow-up is disabled', {
  skip: !process.env.UI_CLONE_CHROMIUM_PATH && 'Set UI_CLONE_CHROMIUM_PATH for offline Chromium',
}, async () => {
  const { loadMotionRuntime } = await import('../scripts/extract/motion-runtime.mjs');
  const { chromium } = loadMotionRuntime();
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  try {
    for (const paired of [false, true]) {
      const page = await browser.newPage({ offline: true });
      try {
        const epoch = Date.UTC(2026, 1, 1);
        await page.clock.install({ time: new Date(epoch) });
        await page.setContent(
          '<body style="height:4000px"><div id="card">Card</div>' +
          '<style>#card{animation:shade 1s linear both;animation-timeline:scroll(root);' +
          'animation-range:0 200px}@keyframes shade{from{opacity:1}to{opacity:.6}}</style>',
        );
        await page.clock.pauseAt(new Date(epoch + 64000));
        await page.mouse.move(50, 50);
        await page.evaluate(() => (() => {
          let step = 0;
          addEventListener('wheel', (e) => { e.preventDefault(); step = 1; }, { passive: false });
          function update() {
            if (step > 0 && step <= 4) scrollTo(0, 16 * step++);
            requestAnimationFrame(update);
          }
          requestAnimationFrame(update);
        })());
        const subjects = [{ role: 'card', selector: '#card' }];
        const plan = {
          roles: ['card'], inputMs: 64064, deltaY: 64, clientX: 50, clientY: 50,
          timesMs: [16, 32, 48, 64],
        };
        const holdMs = 56;
        const capture = await recordScrollPhases(page, {
          plan, subjects, holdMs, leadMs: 64, paired, effectClocks: paired,
        });
        assert.equal(capture.error, undefined);
        assert.equal(capture.trace.inputMs, plan.inputMs);
        assert.deepEqual(capture.trace.frames.map((f) => f.px.documentPx), [16, 32, 48, 64]);
        assert.equal(capture.follow.length, paired ? 4 : 0);
        const result = inspectScrollPhases({ plan, holdMs, capture });
        assert.equal(result.status, paired ? 'stable' : 'unmeasured');
        if (paired) {
          assert.equal(result.rows[0].maxShiftPx, 0);
          assert.equal(capture.effects.length, 9);
          const first = capture.effects[0];
          assert.equal(first.tick, 0);
          assert.equal(first.secondary, false);
          const last = capture.effects.at(-1);
          assert.equal(last.secondary, true);
          assert.equal(last.clocks[0].role, 'card');
          const [animation] = last.clocks[0].animations;
          assert.equal(animation.animation, 'shade');
          assert.equal(animation.clock.unit, 'percent');
          assert.ok(animation.clock.duration < 100);
          assert.ok(Math.abs(animation.clock.fraction - 64 / 200) < 0.001);
        } else {
          assert.equal(capture.effects, undefined);
        }
        // A lost confirmation must not rewrite the primary subject or consume a frame.
        const lost = await page.evaluate('(() => { ' +
          'scrollTo(0, 0); const b = (' + bindScrollSubjects + ')(' + JSON.stringify(subjects) + ');' +
          'b.read(); const card = document.querySelector("#card"); card.textContent = "B";' +
          'const rejected = b.readFollow().length === 0;' +
          'const clean = !b.subjects[0].reason; b.readAvailable();' +
          'return [rejected, clean, b.subjects[0].lostFrame]; })()');
        assert.deepEqual(lost, [true, true, 1]);
      } finally {
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
});
