/** Record an unpaused scroll response and its actual screenshot windows. */
import fs from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";

function checkOptions(options, side, out) {
  if (!['a', 'b', 'c'].includes(side) || !path.isAbsolute(out)) throw new Error('Invalid native output');
  if (typeof options.selector !== 'string' || !options.selector.trim() || options.selector.length > 4096) {
    throw new Error('A selector of 1..4096 characters is required');
  }
  for (const [name, min, max] of [
    ['startPx', 0, 1000000], ['endPx', 0, 1000000], ['durationMs', 100, 10000],
    ['settleMs', 0, 30000], ['width', 1, 10000], ['height', 1, 10000],
  ]) {
    if (!Number.isInteger(options[name]) || options[name] < min || options[name] > max) {
      throw new Error(`Invalid native option ${name}`);
    }
  }
  if (options.endPx <= options.startPx) throw new Error('endPx must exceed startPx');
  if (options.viaPx !== undefined && (!Number.isInteger(options.viaPx)
      || options.viaPx <= options.endPx || options.viaPx > 1000000)) throw new Error('viaPx must exceed endPx');
}

/** The caller owns navigation, browser lifecycle, provenance and comparison. */
export async function recordNative(page, options, side, out) {
  checkOptions(options, side, out);
  const filenames = Array.from({ length: 4 }, (_, i) => path.join(out, `native-${side}-${i}.png`));
  await fs.mkdir(out, { recursive: true });
  for (const file of filenames) {
    try { await fs.access(file); } catch (error) {
      if (error.code === 'ENOENT') continue;
      throw error;
    }
    throw new Error(`Refusing to overwrite ${path.basename(file)}`);
  }
  const key = '__uiCloneNative_' + randomUUID().replaceAll('-', '');
  const result = { diagnosticOnly: true, driver: 'native', input: 'instant-scroll',
    side, selector: options.selector, options: { ...options }, status: 'unmeasurable',
    setup: [], legs: [], frames: [], issues: [] };
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  await page.evaluate(({ key, options }) => (() => {
    if (innerWidth !== options.width || innerHeight !== options.height) throw new Error('Native viewport mismatch');
    const matches = document.querySelectorAll(options.selector);
    if (matches.length !== 1) throw new Error('Native selector must identify exactly one node');
    const target = matches[0];
    const state = { target, active: null, last: null, issues: [] };
    function read(start = performance.now()) {
      const ms = performance.now() - start;
      if (!target.isConnected || document.querySelectorAll(options.selector).length !== 1
          || document.querySelector(options.selector) !== target) {
        throw new Error('Native target disappeared or was replaced');
      }
      const rect = target.getBoundingClientRect(), css = getComputedStyle(target);
      let opacity = 1, displayed = true;
      for (let el = target; el; el = el.parentElement) {
        const s = getComputedStyle(el);
        opacity *= Number(s.opacity);
        displayed &&= s.display !== 'none' && s.visibility !== 'hidden' && s.visibility !== 'collapse';
      }
      const assets = [target, ...target.querySelectorAll('img')].filter(el => {
        if (!(el instanceof HTMLImageElement)) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(el).display !== 'none';
      }).map(el => ({ complete: el.complete, width: el.naturalWidth }));
      return { ms, y: scrollY, top: rect.top, documentTop: rect.top + scrollY,
        left: rect.left, width: rect.width, height: rect.height, opacity: Number(css.opacity),
        effectiveOpacity: opacity, transform: css.transform, displayed,
        inViewport: rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth,
        assetsReady: assets.every(a => a.complete && a.width > 0), fontStatus: document.fonts.status };
    }
    state.read = read;
    state.start = (name, to, horizon) => {
      if (state.active) throw new Error('Native leg already recording');
      const start = performance.now(), first = read(start);
      first.ms = 0;
      const leg = { name, from: scrollY, to, startedAt: start, samples: [first], issues: [] };
      const active = state.active = { start, leg, stopped: false, raf: 0 };
      function stop() {
        if (active.stopped) return;
        active.stopped = true;
        cancelAnimationFrame(active.raf);
        clearTimeout(active.timer);
        try { leg.samples.push(read(start)); } catch (error) { leg.issues.push(error.message); }
        leg.endedAt = performance.now();
        state.last = leg;
        state.active = null;
      }
      active.stop = stop;
      function sample() {
        if (active.stopped) return;
        try { leg.samples.push(read(start)); } catch (error) { leg.issues.push(error.message); stop(); return; }
        if (leg.samples.length >= 2000) { leg.issues.push('Native sample limit reached'); stop(); return; }
        if (performance.now() - start >= horizon) { stop(); return; }
        active.raf = requestAnimationFrame(sample);
      }
      active.raf = requestAnimationFrame(sample);
      active.timer = setTimeout(stop, horizon + 250);
      leg.inputMs = performance.now() - start;
      window.scrollTo({ top: to, behavior: 'instant' });
      return { startedAt: start + leg.inputMs, first };
    };
    window[key] = state;
  })(), { key, options });

  async function move(to, phase) {
    const start = await page.evaluate(({ key, to }) => (() => {
      const s = window[key], before = s.read();
      window.scrollTo({ top: to, behavior: 'instant' });
      return { before, requested: to };
    })(), { key, to });
    await wait(options.settleMs);
    const after = await page.evaluate(key => (() => window[key].read())(), key);
    result.setup.push({ phase, ...start, after });
    if (Math.abs(after.y - to) > 1) result.issues.push(`${phase} could not reach requested scroll position`);
  }

  async function finish() {
    return page.evaluate(key => (() => {
      const state = window[key];
      if (state.active) state.active.stop();
      return state.last;
    })(), key);
  }

  try {
    await move(options.startPx, 'start');
    if (options.viaPx !== undefined) await move(options.viaPx, 'jump-past');
    for (const [name, to] of [['entry', options.endPx], ['reverse', options.startPx], ['reentry', options.endPx]]) {
      const horizon = options.durationMs + (name === 'entry' ? 600 : 300);
      const initial = await page.evaluate(({ key, name, to, horizon }) => (() =>
        window[key].start(name, to, horizon))(), { key, name, to, horizon });
      if (name === 'entry') {
        const times = [options.durationMs / 12, options.durationMs * 3 / 8,
          options.durationMs * 3 / 4, options.durationMs + 300];
        for (let i = 0; i < times.length; i++) {
          const before = await page.evaluate(({ key, start, requested }) => (async () => {
            while (performance.now() < start + requested) {
              await new Promise(resolve => setTimeout(resolve, Math.max(1, start + requested - performance.now())));
            }
            return window[key].read(start);
          })(), { key, start: initial.startedAt, requested: times[i] });
          await page.screenshot({ path: filenames[i], animations: 'allow' });
          const after = await page.evaluate(({ key, start }) => (() => window[key].read(start))(),
            { key, start: initial.startedAt });
          result.frames.push({ ...before, requestedMs: times[i], endMs: after.ms, after,
            file: path.basename(filenames[i]) });
        }
      } else await wait(horizon);
      const leg = await finish();
      if (!leg || leg.name !== name) throw new Error('Native leg receipt missing');
      const final = leg.samples.at(-1);
      if (Math.abs(final.y - to) > 1) leg.issues.push('Requested scroll position not reached');
      if (leg.samples.length < 4) leg.issues.push('Insufficient native frames');
      if (final.width <= 0 || final.height <= 0 || !final.displayed) leg.issues.push('Target has no visible geometry');
      if (name !== 'reverse' && (!final.inViewport || final.effectiveOpacity <= 0)) leg.issues.push('Target never became visible');
      if (!final.assetsReady || final.fontStatus !== 'loaded') leg.issues.push('Target assets or fonts are not ready');
      const active = leg.samples.filter(row => row.ms > 0);
      leg.motionObserved = active.some(row => Math.abs(row.documentTop - leg.samples[0].documentTop) > 0.01
        || Math.abs(row.opacity - leg.samples[0].opacity) > 0.0001 || row.transform !== leg.samples[0].transform);
      leg.maxFrameGapMs = Math.max(...leg.samples.slice(1).map((row, i) => row.ms - leg.samples[i].ms));
      result.legs.push(leg);
      result.issues.push(...leg.issues.map(issue => `${name}: ${issue}`));
      await wait(options.settleMs);
    }
    if (!result.issues.length) result.status = 'observed';
  } catch (error) {
    result.issues.push(String(error.message || error));
    const partial = await finish().catch(() => null);
    if (partial && !result.legs.some(leg => leg.name === partial.name)) result.legs.push(partial);
  } finally {
    await page.evaluate(key => (() => {
      const state = window[key];
      if (state?.active) state.active.stop();
      delete window[key];
    })(), key).catch(() => {});
  }
  return result;
}
