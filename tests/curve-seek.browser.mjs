// An end-step segment close to its deadline can render the new value
// before a JS sampler would. Inspect the CSS replay on both sides of
// every interior cut as well as the exact offset, with no serving page.
import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import { loadMotionRuntime } from '../scripts/extract/motion-runtime.mjs';
import {
  fitMotion,
  probeKeyframeClock,
  fitSeekableMotion,
  playback,
  samplePlayback,
} from '../skills/visual-debug/scripts/motion-fit/index.js';

// Keep six independent offline contexts inside the same 45-second process budget.
let browser;
before(async () => {
  const { chromium } = loadMotionRuntime();
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.UI_CLONE_CHROMIUM_PATH,
  });
});
after(async () => {
  await browser?.close();
});

test('serialized step and ramp segments keep their measured sides in Chromium', async () => {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    await page.setContent(
      '<!doctype html><div id="target" style="position:absolute;left:0;width:12px;height:12px"></div>',
    );
    for (const [duration, held] of [
      [333, false],
      [1000, false],
      [7000, false],
      [1307, true],
    ]) {
      const start = 71,
        join = start + duration * 0.41;
      const first = start + duration * 0.205;
      const position = (ms) =>
        ms < first
          ? 0
          : held
            ? ms < join
              ? 80
              : 160
            : ms <= join
              ? 80
              : 160 - (40 * (ms - join)) / duration;
      const fit = await fitSeekableMotion({
        expectedTimesMs: Array.from({ length: 81 }, (_, i) => start + (duration * i) / 80),
        keyframeTimesMs: [start, join, start + duration],
        maxSamples: 500,
        measure: (ms) => ({ ms, px: position(ms) }),
      });
      assert.equal(fit.status, 'within-budget');
      const plan = playback(JSON.parse(JSON.stringify(fit.fit)));
      if (held) {
        assert.equal(fit.fit.segments.parts[0].steps.css, 'steps(2, end)');
        assert.equal(plan.parts[0].css, 'steps(2, jump-none)');
        assert.equal(plan.parts[0].jumpToPx, 160);
      }
      const parts = plan.parts.map((p) => ({
        from: p.fromPx,
        to: p.toPx,
        offset: p.offsetMs,
        duration: p.motion.duration * 1000,
        css: p.css,
      }));
      const probes = [first, join].flatMap((ms) => [-0.01, -0.0001, 0.0001, 0.01].map((d) => ms - start + d));
      const times = [...probes, join - start, ...parts.map((p) => p.offset), duration].sort((a, b) => a - b);
      const rendered = await page.evaluate(
        ({ parts, times }) =>
          (() => {
            const target = document.querySelector('#target');
            const animations = parts.map((p) => {
              const anim = target.animate(
                [p.from, p.to].map((x) => ({ transform: 'translateX(' + x + 'px)' })),
                { duration: p.duration, easing: p.css, fill: 'both' },
              );
              anim.cancel();
              return anim;
            });
            return times.map((ms) => {
              const i = parts.findLastIndex((p) => p.offset <= ms);
              const anim = animations[i];
              anim.currentTime = ms - parts[i].offset;
              const x = target.getBoundingClientRect().left;
              anim.cancel();
              return x;
            });
          })(),
        { parts, times },
      );
      for (const [i, t] of times.entries()) {
        assert(Math.abs(rendered[i] - samplePlayback(plan, t)) < 0.001, 'CSS at ' + t);
        if (probes.includes(t) || t === join - start)
          assert(Math.abs(rendered[i] - position(t + start)) < 0.001, 'reference at ' + t);
      }
    }
    // Seeking back from the end into the delay can produce a different
    // first plateau than seeking forward from rest. Use the browser as
    // the measurement callback and score an increasing clock separately.
    const delay = 147.625,
      duration = 1253,
      change = delay + 0.46 * duration;
    await page.evaluate(
      ({ delay, duration }) =>
        (() => {
          window.source = document.querySelector('#target').animate(
            [
              { transform: 'translateX(20px)', offset: 0, easing: 'steps(2, start)' },
              { transform: 'translateX(-120px)', offset: 0.46 },
              { transform: 'translateX(60px)', offset: 1 },
            ],
            { duration, delay, fill: 'both' },
          );
          window.source.pause();
        })(),
      { delay, duration },
    );
    const measure = (ms) =>
      page.evaluate(
        (ms) =>
          (() => {
            window.source.currentTime = ms;
            return { ms, px: document.querySelector('#target').getBoundingClientRect().left };
          })(),
        ms,
      );
    const delayed = await fitSeekableMotion({
      expectedTimesMs: Array.from({ length: 61 }, (_, i) => ((delay + duration) * i) / 60),
      keyframeTimesMs: [delay, change, delay + duration],
      maxSamples: 321,
      measure,
    });
    assert.equal(delayed.status, 'within-budget');
    const plan = playback(delayed.fit);
    const second = (delay + change) / 2;
    for (const t of [
      0,
      delay - 1,
      delay,
      delay + 0.000004,
      delay + 0.002,
      second - 0.0001,
      second + 0.0001,
      change,
      change + 20,
    ]) {
      assert(Math.abs((await measure(t)).px - samplePlayback(plan, t)) <= 0.5, 'delayed start at ' + t);
    }
  } finally {
    await context.close();
  }
});

test('a separate timing probe predicts the withheld side of a fractional keyframe', async () => {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    const item = await page.evaluate(() =>
      (() => {
        const el = document.body.appendChild(document.createElement('div'));
        el.style.cssText = 'position:absolute;left:0;width:10px;height:10px';
        window.target = el.animate(
          [
            { transform: 'translateX(0px)', easing: 'steps(1,end)', offset: 0 },
            { transform: 'translateX(80px)', offset: 0.5491 },
            { transform: 'translateX(80px)', offset: 1 },
          ],
          { delay: 62.28125, duration: 2113, fill: 'both' },
        );
        window.target.pause();
        const timing = window.target.effect.getTiming();
        const keyframes = window.target.effect
          .getKeyframes()
          .map(({ computedOffset }) => ({ computedOffset }));
        window.timer = document.createElement('div').animate([{ opacity: 0 }, { opacity: 1 }], timing);
        window.timer.pause();
        return { timing, keyframes };
      })(),
    );
    const clock = await probeKeyframeClock(item, (ms) =>
      page.evaluate(
        (ms) =>
          (() => {
            window.timer.currentTime = ms;
            return window.timer.effect.getComputedTiming().progress;
          })(),
        ms,
      ),
    );
    const t = clock.delayMs + clock.offsets[1] * clock.durationMs;
    const times = [
      0,
      clock.delayMs,
      350,
      800,
      t - 0.000016,
      t - 0.000008,
      t + 0.000008,
      t + 0.000016,
      1450,
      1600,
      1990,
      clock.delayMs + clock.durationMs,
    ];
    const measure = (times) =>
      page.evaluate(
        (times) =>
          (() =>
            times.map((ms) => {
              window.target.currentTime = ms;
              return { ms, px: window.target.effect.target.getBoundingClientRect().left };
            }))(),
        times,
      );
    const rows = await measure(times);
    assert.equal(rows[5].px, 0);
    assert.equal(rows[6].px, 80);
    const f = fitMotion(rows, { sourceClock: clock });
    const predicted = samplePlayback(playback(f), t);
    assert.equal(predicted, (await measure([t]))[0].px);
    assert(f.sourceTiming.unresolvedTimesMs.includes(t));
    assert.equal(f.acceptanceEligible, false);
  } finally {
    await context.close();
  }
});

test('a short Chromium excursion exposes a miss without moving the original clock', async () => {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    await page.setContent('<!doctype html><div style="position:absolute;left:0;width:12px;height:12px"></div>');
    await page.evaluate(() => {
      const target = document.querySelector('div');
      const frames = [[0, 0], [6, 6], [7.5, 15.5], [9, 9], [120, 120]];
      const animation = target.animate(
        frames.map(([ms, px]) => ({ offset: ms / 120, transform: 'translateX(' + px + 'px)' })),
        { duration: 120, fill: 'both' },
      );
      animation.pause();
      window.readAt = (ms) => {
        animation.currentTime = ms;
        return { ms, px: target.getBoundingClientRect().left };
      };
    });
    const options = {
      expectedTimesMs: Array.from({ length: 13 }, (_, i) => 10 * i),
      maxSamples: 220,
      measure: (ms) => page.evaluate((time) => window.readAt(time), ms),
    };
    const original = await fitSeekableMotion(options);
    const checked = await fitSeekableMotion({ ...options, maxGapMs: 1 });
    assert.equal(original.status, 'within-budget');
    assert.equal(checked.status, 'over-budget');
    assert.deepEqual(checked.reserved, original.reserved);
    assert.deepEqual(checked.training, original.training);
    assert.deepEqual(checked.requestsMs.slice(0, original.requestsMs.length), original.requestsMs);
    assert.equal(checked.fit.holdout.gaps.overLimit, 0);
    assert.ok(checked.fit.holdout.comparison.maxErrorPx > 4);
    assert.ok(checked.requestsMs.length <= options.maxSamples);
  } finally {
    await context.close();
  }
});

test('native readback separates repeated geometry from a quantized seek', async () => {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    await page.setContent('<div style="position:absolute;left:0;width:10px;height:10px"></div>');
    await page.evaluate(() => (() => {
      window.anim = document.querySelector('div').animate(
        [{ transform: 'translateX(0px)' }, { transform: 'translateX(1px)' }],
        { duration: 1000.1113, fill: 'both' },
      );
      window.anim.pause();
    })());
    const times = Array.from({ length: 9 }, (_, i) => 500.001 + i * 0.000004);
    for (const rounded of [false, true]) {
      const progress = new Set(), positions = new Set();
      const result = await fitSeekableMotion({
        expectedTimesMs: times, maxSamples: 17,
        async measure(ms) {
          const row = await page.evaluate(({ ms, rounded }) => (() => {
            window.anim.currentTime = rounded ? Math.round(ms) : ms;
            return {
              readbackMs: window.anim.currentTime,
              progress: window.anim.effect.getComputedTiming().progress,
              px: document.querySelector('div').getBoundingClientRect().left,
            };
          })(), { ms, rounded });
          progress.add(row.progress);
          positions.add(row.px);
          return { ms, px: row.px, readbackMs: row.readbackMs, resolutionMs: null };
        },
      });
      assert.equal(result.requestsMs.length, 17);
      assert.ok(positions.size < result.requestsMs.length);
      assert.equal(progress.size, rounded ? 1 : 17);
      assert.equal(result.acquisition.status, rounded ? 'conflict' : 'unknown');
      assert.equal(result.acquisition.collisions.length, rounded ? 16 : 0);
      assert.deepEqual(result.acquisition.readings.map((r) => r.ms), result.requestsMs);
    }
  } finally {
    await context.close();
  }
});

test('a submillisecond linear ramp between holds retains its rendered edges', async () => {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    await page.setContent('<div style="position:absolute;left:0;width:12px;height:12px"></div>');
    const check = async (plan, times, px) => {
      const parts = plan.parts.map((p) => ({
        start: p.offsetMs, duration: p.motion.duration * 1000, from: p.fromPx, to: p.toPx, css: p.css,
      }));
      const rendered = await page.evaluate(({ parts, times }) => (() => {
        const el = document.querySelector('div');
        const values = [];
        for (const [i, part] of parts.entries()) {
          const anim = el.animate([part.from, part.to].map((v) => ({ transform: 'translateX(' + v + 'px)' })),
            { duration: part.duration, easing: part.css, fill: 'both' });
          anim.pause();
          for (const t of times) {
            if (t < part.start || t >= parts[i + 1]?.start) continue;
            anim.currentTime = t - part.start;
            values.push(el.getBoundingClientRect().left);
          }
          anim.cancel();
        }
        return values;
      })(), { parts, times });
      assert.equal(rendered.length, times.length);
      for (const [i, t] of times.entries()) {
        assert.ok(Math.abs(samplePlayback(plan, t) - px(t)) <= 0.5, 'JS at ' + t);
        assert.ok(Math.abs(rendered[i] - px(t)) <= 0.5, 'CSS at ' + t);
      }
    };
    for (const [bent, drift] of [[false, 0], [true, 0], [false, 0.002]]) {
      const start = 379.41, width = 0.032;
      const px = (ms) => {
        const u = Math.min(1, Math.max(0, (ms - start) / width));
        const v = u < 0.4 ? u / 2 : 0.2 + (u - 0.4) * (0.8 / 0.6);
        return 78 + drift * ms - 131 * (bent ? v : u);
      };
      const result = await fitSeekableMotion({
        expectedTimesMs: Array.from({ length: 25 }, (_, i) => i * 40),
        maxSamples: 800, refineRamps: true, measure: (ms) => ({ ms, px: px(ms) }),
      });
      const plan = playback(result.fit);
      const times = Array.from({ length: 221 }, (_, j) => start + width * ((j - 10) / 200));
      await check(plan, times, px);
    }
    // The two edges of an internal hold can snap in opposite directions.
    const clock = [0, 20, 40, 60, 80, 99.9998, 100, 120, 140, 160, 180, 200, 200.0002, 220, 240, 260, 280, 300];
    const edge = (ms) => 1.8 * Math.max(0, Math.min(1, (ms - 99.9998) / 0.0002, (200.0002 - ms) / 0.0002));
    const fit = fitMotion(clock.map((ms) => ({ ms, px: ms >= 100 && ms <= 200 ? 1.8 : 0 })));
    const times = [100, 200].flatMap((ms) => Array.from({ length: 241 }, (_, i) => ms + (i - 120) * 0.00001));
    await check(playback(fit), times, edge);

    // A third short change sits between two internal holds.
    const knots = [0, 98, 98.0002, 215, 215.0002, 340, 340.0002, 460];
    const levels = [0, 0, 1.6, 1.6, -1.4, -1.4, 0, 0];
    const rows = [{ ms: 0, px: 0 }];
    for (let i = 1; i < knots.length; i++) {
      if (levels[i - 1] === levels[i]) {
        for (let j = 1; j < 12; j++)
          rows.push({ ms: knots[i - 1] + j * (knots[i] - knots[i - 1]) / 12, px: levels[i] });
      }
      rows.push({ ms: knots[i], px: levels[i] });
    }
    const middle = Array.from({ length: 121 }, (_, i) => 215 + (i - 10) * 0.000002);
    await check(playback(fitMotion(rows)), middle,
      (ms) => 1.6 - 3 * Math.max(0, Math.min(1, (ms - 215) / 0.0002)));

    // The full excursion can be long while each moving leg is brief.
    const corners = [0, 80, 80.042, 125, 125.135, 180];
    const positions = [1, 1, 83, 83, -19, -19];
    const ramps = corners.slice(1).map((t, i) => ({
      startMs: corners[i], durationMs: t - corners[i], fromPx: positions[i], toPx: positions[i + 1],
      ...(i % 2 ? { selected: 'linear', linear: { status: 'approximation', css: 'linear(0 0%, 1 100%)' } }
        : { selected: 'hold', hold: { css: 'linear' } }),
    }));
    const separated = playback({
      startMs: 0, durationMs: 180, fromPx: 1, toPx: -19, selected: 'segments',
      segments: { status: 'segmented', reasons: ['estimated-clock-linear'], parts: ramps },
    });
    const probes = corners.slice(1, -1).flatMap((t) =>
      Array.from({ length: 81 }, (_, i) => t + (i - 40) * 0.00005));
    const unit = (x) => Math.max(0, Math.min(1, x));
    await check(separated, probes, (t) => 1 + 82 * unit((t - 80) / 0.042) - 102 * unit((t - 125) / 0.135));

    // A fast reversal can snap early on each side of its peak.
    for (const toPx of [5, 28]) {
      const boundary = [0, 88, 88.002, 88.005, 210];
      const endpoints = [5, 5, 76, toPx, toPx];
      const parts = boundary.slice(1).map((t, i) => ({
        startMs: boundary[i], durationMs: t - boundary[i], fromPx: endpoints[i], toPx: endpoints[i + 1],
        ...(i === 0 || i === 3 ? { selected: 'hold', hold: { css: 'linear' } } :
          { selected: 'linear', linear: { status: 'approximation', css: 'linear(0 0%, 1 100%)' } }),
      }));
      const plan = playback({
        startMs: 0, durationMs: 210, fromPx: 5, toPx, selected: 'segments',
        segments: { status: 'segmented', reasons: ['estimated-clock-linear'], parts },
      });
      await check(plan, Array.from({ length: 141 }, (_, j) => 87.999 + j * 0.00005),
        (t) => t <= 88 ? 5 : t < 88.002 ? 5 + 71 * (t - 88) / 0.002 :
          t < 88.005 ? toPx + (76 - toPx) * (88.005 - t) / 0.003 : toPx);
    }

    const end = 0.6875;
    const terminal = playback({
      startMs: 0, durationMs: end, fromPx: 7, toPx: 25, selected: 'steps',
      steps: { css: 'steps(1, end)' },
    }, { terminalSet: true });
    await check(terminal, [0, end - 0.0012, end - 0.0001, end - 1e-9, end],
      (ms) => ms < end ? 7 : 25);
  } finally {
    await context.close();
  }
});

test('one in-page fit preserves the complete driver result for a paused fixture', async () => {
  const { readFileSync } = await import('node:fs');
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    const root = new URL('../skills/visual-debug/scripts/motion-fit/', import.meta.url);
    const { files } = JSON.parse(readFileSync(new URL('package.json', root), 'utf8'));
    const url = 'https://motion.test/';
    await page.route(url, (route) => route.fulfill({
      contentType: 'text/html',
      body: '<!doctype html><div style="position:absolute;left:0;width:10px;height:10px"></div>',
    }));
    for (const file of files.filter((name) => name.endsWith('.js'))) {
      await page.route(url + file, (route) => route.fulfill({
        contentType: 'text/javascript',
        body: readFileSync(new URL(file, root)),
      }));
    }
    await page.goto(url);
    await page.evaluate(() => (async () => {
      const { fitSeekableMotion } = await import('/index.js');
      const el = document.querySelector('div');
      const animation = el.animate([{ left: '0px' }, { left: '120px' }], {
        duration: 1000, easing: 'steps(7, end)', fill: 'both',
      });
      animation.pause();
      window.measure = (ms) => {
        animation.currentTime = ms;
        return { ms, px: el.getBoundingClientRect().left, readbackMs: animation.currentTime, resolutionMs: null };
      };
      window.fitHere = (options) => fitSeekableMotion({ ...options, measure: window.measure });
    })());
    const options = { expectedTimesMs: Array.from({ length: 31 }, (_, i) => i * 1000 / 30), maxSamples: 240 };
    const driver = await fitSeekableMotion({
      ...options,
      measure: (ms) => page.evaluate((t) => (() => window.measure(t))(), ms),
    });
    const local = await page.evaluate((opts) => (() => window.fitHere(opts))(), options);
    assert.ok(driver.requestsMs.length > options.expectedTimesMs.length);
    assert.equal(driver.acquisition.readings.length, driver.requestsMs.length);
    assert.ok(driver.acquisition.readings.every((reading) => Number.isFinite(reading.readbackMs)));
    assert.deepEqual(local, driver);
  } finally {
    await context.close();
  }
});
