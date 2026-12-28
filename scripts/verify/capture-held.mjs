#!/usr/bin/env node
/**
 * Photograph pages at chosen scroll offsets with their clock and films held, so
 * that two visits differ only when the pages do. Reads one JSON plan on stdin:
 * { visits: [{ name, url }], offsets: [{ y, steps }], position, out, width,
 *   height, intro: [ms], hovers: [selector], presses: [selector], hoverMs: [ms],
 *   introMs, settleMs, movingMs, frameMs, click, sameRandom, wheels: [px] }. Used by `python -m ui_clone.fast held`.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { nativeScrollLimit, containerProbe, hoverProbe, observeCanvasVideos } from './held-state.mjs';
import { installPageClock } from '../../skills/visual-debug/scripts/page-clock.mjs';
import { loadMotionRuntime } from '../extract/motion-runtime.mjs';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const { chromium } = loadMotionRuntime();
const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
mkdirSync(plan.out, { recursive: true });
const start = Date.now();
/** Say on stderr how far the capture came. The caller shows it when time runs out. */
const progress = (text) => process.stderr.write(`${((Date.now() - start) / 1000).toFixed(1)} s ${text}\n`);
/** Closing can stall. The pictures are taken by then, so stop waiting after 10 s. */
const close = (what, thing) => {
  let timer;
  return Promise.race([thing.close().catch((error) => progress(`${what}: ${error.message}`)),
    new Promise((done) => { timer = setTimeout(() => { progress(`${what} did not close in 10 s`); done(); }, 10000); })]).finally(() => clearTimeout(timer));
};

/** Runs in the page: draw frames of the same length for ms on the held clock. */
const run = async ([ms, frameMs]) => {
  const clock = window.__pageClock, until = clock.now() + ms;
  while (clock.now() < until) await clock.to(Math.min(until, clock.now() + frameMs));
};

/** Runs in the page: wait in real time for images in view, then stop each film in view at one time. */
const holdMedia = async () => {
  const pauseReal = (ms) => new Promise((done) => window.__realTimeout(done, ms)); // the page's own timers are held
  const inView = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.right > 0 && r.left < innerWidth && r.bottom > 0 && r.top < innerHeight; };
  // Which images the browser itself counts as on screen: an observer also knows what an ancestor clips away.
  // A lazy image that is clipped is never fetched, so waiting for it would never end.
  const shown = () => new Promise((done) => {
    const images = [...document.images].filter(inView);
    if (!images.length) return done([]);
    const watch = new IntersectionObserver((entries) => { watch.disconnect(); done(entries.filter((e) => e.isIntersecting).map((e) => e.target)); });
    images.forEach((e) => watch.observe(e));
  });
  const pending = async () => (await shown()).filter((e) => !e.complete);
  for (let i = 0; i < 80 && (await pending()).length; i++) await pauseReal(100);
  window.__holdFilms = true;
  // A lazy film that has no address yet shows nothing and cannot be moved to a time.
  const hasSource = (film) => Boolean(film.currentSrc || film.srcObject || film.getAttribute('src') || [...film.querySelectorAll('source')].some((source) => source.getAttribute('src')));
  // A player element such as <mux-video> keeps its film in a shadow root.
  const all = [], walk = (root) => { for (const e of root.querySelectorAll('*')) { if (e.tagName === 'VIDEO') all.push(e); if (e.shadowRoot) walk(e.shadowRoot); } };
  walk(document);
  const films = all.filter((film) => inView(film) && hasSource(film));
  const playable = (film) => !film.error && film.networkState !== HTMLMediaElement.NETWORK_NO_SOURCE;
  const wanted = films.map(() => null);
  // A seek to the frame a film already shows presents nothing, so a film that an earlier row left there is moved away first.
  const prepare = async (film, i) => {
    wanted[i] = Math.min(2, film.duration / 2);
    if (Math.abs(film.currentTime - wanted[i]) >= 0.05) return;
    let shown = !film.requestVideoFrameCallback;
    const id = film.requestVideoFrameCallback?.(() => { shown = true; });
    film.currentTime = wanted[i] / 2;
    for (let n = 0; n < 20 && (film.seeking || !shown); n++) await pauseReal(50);
    if (id !== undefined) film.cancelVideoFrameCallback?.(id);
  };
  // A seek timestamp alone cannot identify the frame sent to the compositor.
  const frames = films.map(() => null);
  const epochs = films.map(() => ({ assigned: false, seeked: false, staleCallbacks: 0, callbacks: 0 }));
  const callbacks = films.map(() => undefined);
  const listeners = films.map(() => null);
  const seek = async (film, i) => {
    await prepare(film, i);
    if (!playable(film)) return;
    const state = epochs[i];
    let register = () => {};
    const onSeeked = () => {
      if (state.assigned && Math.abs(film.currentTime - wanted[i]) < 0.05) {
        state.seeked = true;
        if (callbacks[i] !== undefined) film.cancelVideoFrameCallback?.(callbacks[i]);
        register(true);
      }
    };
    film.addEventListener('seeked', onSeeked);
    listeners[i] = onSeeked;
    register = (afterSeek = false) => {
      if (state.callbacks >= 100) return;
      state.callbacks++;
      callbacks[i] = film.requestVideoFrameCallback?.((_, meta) => {
        if (state.assigned && state.seeked && afterSeek && !film.seeking &&
            Math.abs(film.currentTime - wanted[i]) < 0.05 && Number.isFinite(meta.mediaTime)) {
          frames[i] = { mediaTime: meta.mediaTime, presentedFrames: meta.presentedFrames, seekEpochVerified: true };
        } else {
          state.staleCallbacks++;
          if (!state.seeked || afterSeek) register(afterSeek);
        }
      });
    };
    register();
    film.currentTime = wanted[i];
    state.assigned = true;
  };
  const there = (film, i) => playable(film) && wanted[i] !== null && !film.seeking && film.readyState >= 2 && Math.abs(film.currentTime - wanted[i]) < 0.05;
  const held = (film, i) => there(film, i) && (!film.requestVideoFrameCallback || frames[i] !== null);
  films.forEach((film) => film.pause());
  // Metadata may arrive while the page clock is held. Share the existing
  // wait budget with seeks and never count a failed source as a held film.
  for (let i = 0; i < 50; i++) {
    await Promise.all(films.map((film, index) => {
      if (playable(film) && wanted[index] === null && Number.isFinite(film.duration)) return seek(film, index);
    }));
    if (films.every((film, index) => !playable(film) || held(film, index))) break;
    await pauseReal(100);
  }
  await pauseReal(300);
  callbacks.forEach((id, i) => { if (id !== undefined) films[i].cancelVideoFrameCallback?.(id); });
  listeners.forEach((listen, i) => { if (listen) films[i].removeEventListener('seeked', listen); });
  // A picture that is fully transparent, such as the preview inside a button, changes no pixel.
  const visible = (e) => !e.checkVisibility || e.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const late = (await pending()).filter(visible).map((e) => (e.currentSrc || e.getAttribute('src') || '').split('?')[0].slice(-80));
  return { imagesReady: !late.length, imagesPending: late.slice(0, 5),
    unheldCanvasVideos: window.__unheldCanvasVideos?.(films, inView) ?? 0,
    films: films.map((film, i) => ({ presented: frames[i], wanted: wanted[i], at: film.currentTime, loaded: film.readyState > 0, seekEpoch: epochs[i], held: held(film, i), playable: playable(film), canSeek: film.seekable.length > 0 && film.seekable.end(film.seekable.length - 1) > 0 })) };
};

/** Runs in the page: play what the page wanted to play while its films were stopped. */
const releaseMedia = () => {
  window.__holdFilms = false;
  for (const film of window.__resumeFilms) film.play().catch(() => {});
  window.__resumeFilms.clear();
};

const browser = await chromium.launch(executablePath ? { executablePath } : { channel: process.env.UI_CLONE_BROWSER_CHANNEL ?? 'chrome' });
try {
  const visit = async ({ name, url }) => {
    const context = await browser.newContext({ viewport: { width: plan.width, height: plan.height } });
    try {
      const page = await context.newPage();
      await page.addInitScript(([start, sameRandom, trackStreams]) => {
        Date.now = () => start; // the held clock counts every visit from the same date and time
        window.__realTimeout = window.setTimeout.bind(window);
        // A page often starts a paused film again at once. While a picture is taken it has to wait.
        const play = HTMLMediaElement.prototype.play, pause = HTMLMediaElement.prototype.pause;
        window.__holdFilms = false;
        window.__resumeFilms = new Set();
        HTMLMediaElement.prototype.play = function () {
          if (!window.__holdFilms) return play.call(this);
          window.__resumeFilms.add(this);
          return Promise.resolve();
        };
        HTMLMediaElement.prototype.pause = function () {
          if (!window.__holdFilms) return pause.call(this);
          window.__resumeFilms.delete(this);
          return pause.call(this);
        };
        const random = Math.random, streams = new Map();
        // Preserve stream insertion order within a visit. No stack text leaves the page.
        const counts = trackStreams && sameRandom ? new Map() : null;
        if (counts) window.__heldCounts = () => counts.size <= 256 ? [...counts.values()] : null;
        // Every line of code that asks gets the same numbers from its own start, so
        // two pages agree even when they ask in another order.
        const same = () => {
          const depth = Error.stackTraceLimit;
          Error.stackTraceLimit = 3;
          const line = new Error().stack.split('\n')[3] ?? '';
          Error.stackTraceLimit = depth;
          const state = ((streams.get(line) ?? 0) + 0x6d2b79f5) | 0;
          streams.set(line, state);
          if (counts && counts.size <= 256) counts.set(line, (counts.get(line) ?? 0) + 1);
          let t = Math.imul(state ^ (state >>> 15), 1 | state);
          t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
          return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
        window.__randomCalls = 0;
        const next = () => { window.__randomCalls++; return random(); };
        const nextSame = () => { window.__randomCalls++; return same(); };
        Math.random = sameRandom ? nextSame : next;
      }, [start, plan.sameRandom === true, plan.intro.length >= 2]);
      await page.addInitScript(observeCanvasVideos);
      await page.addInitScript(installPageClock);
      const response = await page.goto(url, { waitUntil: 'load', timeout: 60000 });
      if (response && response.status() >= 400) throw Error(`${url} answered with HTTP ${response.status()}.`);
      const loaded = async () => {
        // A font that arrives after the clock has moved changes line breaks, and so every height below it.
        await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {}); // a streaming film never goes idle
        const ready = await page.evaluate(() => Promise.race([document.fonts.ready.then(() => document.fonts.status === 'loaded'),
          new Promise((done) => window.__realTimeout(() => done(false), 15000))]));
        await page.waitForTimeout(1000); // scripts that start once the fonts are there
        return ready;
      };
      let fontsReady = await loaded();
      const initialCounts = plan.countSelectors?.length
        ? await page.evaluate(list => list.map(css => document.querySelectorAll(css).length), plan.countSelectors)
        : undefined;
      const shots = [];
      let scrollScheduleTruncated = false;
      const shoot = async (id, extra = {}) => {
        const media = await page.evaluate(holdMedia), file = join(plan.out, `${name}-${shots.length}.png`);
        const scrollLimit = await page.evaluate(plan.scrollContainer && (extra.scrollStep || extra.requested !== undefined)
          ? containerProbe : nativeScrollLimit, [plan.scrollContainer, plan.axis]);
        await page.screenshot({ path: file });
        shots.push({ id, file, scrollLimit, reached: plan.scrollContainer && (extra.scrollStep || extra.requested !== undefined)
          ? scrollLimit.actual : await page.evaluate(extra.scrollStep || extra.requested !== undefined ? plan.position : plan.pagePosition), fontsReady,
          ...await page.evaluate(intro => ({
            randomCalls: window.__randomCalls,
            ...(intro && typeof window.__heldCounts === 'function' ? {randomStreams: window.__heldCounts()} : {}),
          }), id.startsWith('intro ')), scrollScheduleTruncated, ...media, ...extra });
        await page.evaluate(releaseMedia);
        progress(`${name}: ${id}`);
      };
      let introAt = 0, scrolls = 0;
      for (const ms of plan.intro) {
        await page.evaluate(run, [ms - introAt, plan.frameMs]);
        introAt = ms;
        await shoot(`intro ${ms} ms`);
      }
      await page.evaluate(run, [Math.max(0, plan.introMs - introAt), plan.frameMs]);
      if (plan.click) {
        // A consent button often reloads the page. The new page starts its own held clock.
        await page.evaluate(() => { window.__beforeClick = true; });
        const left = (error) => { if (!/context was destroyed|navigat/i.test(error.message)) throw error; };
        await page.locator(plan.click).first().dispatchEvent('click').catch(left);
        await page.evaluate(run, [1500, plan.frameMs]).catch(left);
        await page.waitForTimeout(500);
        await page.waitForLoadState('load', { timeout: 60000 });
        if (await page.evaluate(() => window.__beforeClick !== true)) {
          progress(`${name}: the click loaded ${page.url()}`);
          fontsReady = await loaded();
          await page.evaluate(run, [plan.introMs, plan.frameMs]);
        }
      }
      let containerAt = 0;
      if (plan.scrollContainer) {
        await page.evaluate(containerProbe, [plan.scrollContainer, plan.axis, null, true]);
        await page.evaluate(run, [plan.settleMs, plan.frameMs]);
      }
      for (const { y, steps: plannedSteps } of plan.offsets) {
        let steps = plannedSteps;
        if (plan.scrollContainer) {
          const receipt = await page.evaluate(containerProbe, [plan.scrollContainer, plan.axis]);
          const size = receipt.valid ? Math.max(1, Math.floor(receipt.viewport)) : null;
          const stops = [];
          if (size) for (let at = containerAt + size; at < y && stops.length < 512; at += size) stops.push(at);
          scrollScheduleTruncated = Boolean(size && stops.length === 512 && stops.at(-1) + size < y);
          stops.push(y);
          steps = stops.map((at) => `(${containerProbe.toString()})(${JSON.stringify([plan.scrollContainer, plan.axis, at])})`);
          containerAt = y;
        }
        // Scroll inside a frame of the held clock. Before it, a page's timer would let the
        // browser draw the new position early, and an observer would report one frame too soon.
        for (const step of steps) {
          const first = plan.movingMs[0] ?? 320;
          await page.evaluate(`(async () => { requestAnimationFrame(() => { ${step}; }); await (${run})([${first}, ${Number(plan.frameMs)}]); })()`);
          if (!plan.movingMs.length) continue;
          scrolls++;
          let at = first;
          for (const ms of plan.movingMs) {
            if (ms > at) await page.evaluate(run, [ms - at, plan.frameMs]);
            await shoot(`${ms} ms after scroll ${scrolls}`, { scrollStep: scrolls, sampleMs: ms });
            at = ms;
          }
          await page.evaluate(run, [320 - at, plan.frameMs]);
        }
        await page.evaluate(run, [plan.settleMs, plan.frameMs]);
        await shoot(String(y), { requested: y });
      }
      // A page that draws its own scroll has no offset to ask for. Turn a real wheel instead, alike on both pages.
      let turned = 0;
      for (const distance of plan.wheels ?? []) {
        if (!turned) await page.mouse.move(plan.width / 2, plan.height / 2);
        for (; turned < distance; turned += Math.min(100, distance - turned)) {
          await page.mouse.wheel(0, Math.min(100, distance - turned));
          await page.evaluate(run, [plan.frameMs, plan.frameMs]);
        }
        await page.evaluate(run, [plan.settleMs, plan.frameMs]);
        await shoot(`wheel ${distance} px`, { wheel: distance });
      }
      const targets = [...plan.hovers.map((selector) => ['hover', selector]), ...(plan.presses ?? []).map((selector, i) => ['press', selector, `press ${i + 1} `])];
      for (const [kind, selector, label = 'hover '] of targets) {
        const target = page.locator(selector), count = await target.count(), found = count === 1;
        if (kind === 'hover') await page.mouse.move(0, 0);
        // A press leaves the page where it is when the target can be seen: scrolling could close what an earlier press opened.
        if (found) await target.evaluate((e, always) => {
          const r = e.getBoundingClientRect();
          if (always || r.bottom < 1 || r.top > innerHeight - 1) e.scrollIntoView({ block: 'center', behavior: 'instant' });
        }, kind === 'hover');
        await page.evaluate(run, [plan.settleMs, plan.frameMs]);
        const box = found ? await target.boundingBox() : null;
        const edges = box && [Math.max(0, box.x), Math.max(0, box.y), Math.min(plan.width, box.x + box.width), Math.min(plan.height, box.y + box.height)];
        const inView = edges !== null && edges[2] - edges[0] >= 1 && edges[3] - edges[1] >= 1;
        const receipt = found ? await target.evaluateHandle(hoverProbe, true) : null;
        const point = receipt ? await receipt.evaluate(state => state.point ?? state)
          : { status: count ? 'ambiguous' : 'missing' };
        if (point.status === 'ready') await page.mouse.move(point.x, point.y);
        if (point.status === 'ready' && kind === 'press') { await page.mouse.down(); await page.mouse.up(); }
        // A hover may change its own label or draw an overlay. The pre-input hit
        // and trusted event path establish delivery, not the resulting appearance.
        const delivered = Boolean(receipt && await receipt.evaluate(state => state.finish?.()));
        if (receipt) await receipt.dispose();
        let at = 0;
        for (const ms of plan.hoverMs) {
          await page.evaluate(run, [ms - at, plan.frameMs]);
          at = ms;
          await shoot(`${label}${selector} ${ms} ms`, { targetKind: kind, hoverFound: found, hoverInView: inView,
            hoverBox: inView && kind === 'hover' ? edges : null, hoverPoint: point, hoverReceipt: { ...point, trusted: delivered } });
        }
      }
      return { name, url, shots, initialCounts };
    } finally { await close(name, context); }
  };
  const visits = await Promise.all(plan.visits.map(visit));
  await new Promise((done) => process.stdout.write(JSON.stringify(visits), done));
} finally { await close('browser', browser); }
process.exit(); // a browser that did not close must not keep this process waiting
