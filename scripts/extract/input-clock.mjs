/** Fixed input-time screenshots for scripted reveals in a fresh browser context. */
import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';

const check = (condition, reason) => { if (!condition) throw new Error(reason); };
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

function validate(options, side, out) {
  check(['a', 'b', 'c'].includes(side) && path.isAbsolute(out), 'Invalid clock output');
  check(typeof options.url === 'string' && /^(https?:|data:)/.test(options.url), 'Invalid clock URL');
  check(typeof options.selector === 'string' && options.selector.trim()
    && options.selector.length <= 4096, 'A unique selector is required');
  for (const [key, low, high] of [['width', 7, 10000], ['height', 7, 10000],
    ['durationMs', 16, 10000], ['readyWaitMs', 0, 30000], ['stepMs', 1, 100],
    ['startPx', 0, 1000000], ['endPx', 0, 1000000]]) {
    check(Number.isInteger(options[key]) && options[key] >= low && options[key] <= high,
      'Invalid clock option ' + key);
  }
  check(options.controlCss === undefined || typeof options.controlCss === 'boolean', 'Invalid controlCss');
  check(options.setupMs === undefined || (Number.isInteger(options.setupMs)
    && options.setupMs >= 0 && options.setupMs <= 10000), 'Invalid clock setupMs');
  check(options.width * options.height <= 40000000, 'Clock viewport exceeds 40 MP');
  check(options.endPx > options.startPx, 'Clock end must exceed start');
  check(options.durationMs / options.stepMs <= 1000, 'Clock sample limit exceeded');
  check(options.viaPx === undefined || (Number.isInteger(options.viaPx)
    && options.viaPx > options.endPx && options.viaPx <= 1000000), 'Invalid clock viaPx');
}

/** The caller owns the fresh context and closes it after this call. */
export async function recordClock(page, options, side, out) {
  const data = { status: 'unmeasurable', issues: [], options: { ...options },
    side, driver: 'input-clock', diagnosticOnly: true, frames: [], events: [], setup: [] };
  let installed = false;
  try {
    validate(options, side, out);
    check(page.url() === 'about:blank', 'Clock requires a fresh blank page');
    check(!(await page.context().pages()).some(p => p !== page), 'Clock requires an isolated context');
    await fs.mkdir(out, { recursive: true });
    const horizon = options.durationMs + 2 * options.stepMs;
    const schedule = new Set([options.durationMs, horizon]);
    for (let t = 0; t <= horizon; t += options.stepMs) schedule.add(t);
    const times = [...schedule].sort((a,b) => a-b);
    for (let i = 0; i < times.length; i++) {
      try { await fs.access(path.join(out, `clock-${side}-${i}.png`)); }
      catch (error) { if (error.code === 'ENOENT') continue; throw error; }
      throw new Error('Refusing to overwrite clock evidence');
    }
    const epoch = 1700000000000;
    await page.clock.install({ time: new Date(epoch) });
    await page.clock.pauseAt(new Date(epoch + 10000));
    installed = true;
    await page.addInitScript(({ controlCss }) => (() => {
      const queue = new Map();
      let id = 0;
      const state = window.__uiCloneInputClock = { events: [], active: false, inputAt: null };
      function event(type, extra = {}) {
        if (state.active && state.events.length >= 5000) state.truncated = true;
        else if (state.active) {
          state.events.push({ type, ms: performance.now() - state.inputAt, ...extra });
        }
      }
      state.event = event;
      // Observe the native threshold decision. Do not synthesize an intersection
      // or replace the callback's entries, receiver or observer argument.
      let observerId = 0;
      window.IntersectionObserver = new Proxy(window.IntersectionObserver, {
        construct(Native, args, newTarget) {
          const [callback, ...rest] = args;
          if (typeof callback !== 'function') return Reflect.construct(Native, args, newTarget);
          const id = ++observerId;
          function deliver(entries, observer) {
            if (!state.active) return Reflect.apply(callback, this, arguments);
            event('intersection-begin', { id, rootMargin: observer.rootMargin,
              count: entries.length, entries: entries.slice(0, 24).map(entry => ({
                subject: entry.target === state.target, tag: entry.target.localName,
                intersecting: entry.isIntersecting, ratio: entry.intersectionRatio
              })) });
            try { return Reflect.apply(callback, this, arguments); }
            finally { event('intersection-end', { id }); }
          }
          return Reflect.construct(Native, [deliver, ...rest], newTarget);
        }
      });
      const owned = new Map();
      state.cssIssues = [];
      state.cssRecords = [];
      const nativePause = Animation.prototype.pause;
      if (controlCss) Animation.prototype.pause = function (...args) {
        if (owned.has(this)) state.cssIssues.push('Owned animation was paused by the page');
        return nativePause.apply(this, args);
      };
      state.syncCss = () => {
        if (!controlCss) return;
        for (const animation of document.getAnimations()) {
          if (animation.timeline !== document.timeline || !(animation.playbackRate > 0)) {
            state.cssIssues.push('Unsupported animation timeline or reversed playback');
            continue;
          }
          let record = owned.get(animation);
          if (!record) {
            const current = animation.currentTime;
            if (current !== null && (typeof current !== 'number' || current < 0 ||
                (current > 1 && animation.playState !== 'paused'))) {
              state.cssIssues.push('Animation was already advancing when first observed');
              continue;
            }
            record = { createdAt: performance.now(), initial: current || 0,
              rate: animation.playbackRate, held: animation.playState === 'paused',
              expected: current || 0, id: owned.size + 1,
              timing: Object.fromEntries(Object.entries(animation.effect.getTiming()).map(([k,v]) =>
                [k, v === Infinity ? 'infinite' : v])) };
            owned.set(animation, record);
            state.cssRecords.push(record);
            nativePause.call(animation);
            animation.currentTime = record.expected;
            record.readBack = animation.currentTime;
            event('animation-owned', { id: record.id, held: record.held });
          } else if (animation.playbackRate !== record.rate ||
              (animation.playState !== 'paused' && animation.playState !== 'finished') ||
              animation.currentTime !== record.readBack) {
            state.cssIssues.push('Owned animation was resumed, reversed or sought by the page');
            continue;
          }
          record.expected = record.initial + (record.held ? 0 :
            (performance.now() - record.createdAt) * record.rate);
          animation.currentTime = record.expected;
          record.readBack = animation.currentTime;
        }
      };
      const nativeAnimate = Element.prototype.animate;
      if (controlCss) Element.prototype.animate = function (...args) {
        const animation = nativeAnimate.apply(this, args);
        state.syncCss();
        return animation;
      };
      window.requestAnimationFrame = cb => {
        const key = ++id;
        queue.set(key, cb);
        event('raf-request', { id: key });
        return key;
      };
      window.cancelAnimationFrame = key => queue.delete(key);
      state.frame = () => {
        state.syncCss();
        // oxlint-disable-next-line unicorn/no-useless-spread -- snapshot: callbacks queue new frames during the loop
        for (const key of [...queue.keys()]) {
          const cb = queue.get(key);
          if (!cb) continue;
          queue.delete(key);
          event('raf-begin', { id: key });
          cb(performance.now());
          event('raf-end', { id: key });
        }
        state.syncCss();
      };
      function detectAutonomous() {
        if (controlCss) { state.syncCss(); return; }
        if (!state.active) return;
        const count = document.getAnimations().filter(a => a.playState === 'running' || a.pending).length;
        if (count && !state.autonomous) {
          state.autonomous = true;
          event('autonomous-animation', { count });
        }
      }
      addEventListener('load', detectAutonomous, {capture:true});
      new MutationObserver(detectAutonomous).observe(document, { subtree: true, childList: true, attributes: true });
      addEventListener('scroll', () => {
        event('scroll', { y: scrollY });
        queueMicrotask(detectAutonomous);
      }, { capture: true });
    })(), { controlCss: options.controlCss === true });
    const errors = [];
    const onError = error => errors.push(error.message);
    page.on('pageerror', onError);
    data._removeErrors = () => page.off('pageerror', onError);
    const response = await page.goto(options.url, { waitUntil: 'domcontentloaded', timeout: 45000 });
    check(response?.ok(), 'Clock navigation failed');
    data.url = page.url();
    // Network requests and native lazy loading do not run on the virtual clock.
    // Give all arms the same bounded wall-time budget before the input.
    const settleMs = Math.max(120, options.readyWaitMs);
    await wait(settleMs);
    const advance = async ms => {
      while (ms > 0) {
        const step = Math.min(options.stepMs, ms);
        await page.clock.runFor(step);
        await page.evaluate(() => (() => window.__uiCloneInputClock.frame())());
        ms -= step;
      }
    };
    await advance(options.readyWaitMs);
    await page.waitForLoadState('load', { timeout: 10000 });
    // Release the host timer when fonts settle so it cannot keep a short audit alive.
    let fontTimer;
    try {
      await Promise.race([
        page.evaluate(() => (async () => { await document.fonts.ready; })()),
        new Promise((_, reject) => {
          fontTimer = setTimeout(() => reject(new Error('Clock font readiness timed out')), 10000);
        }),
      ]);
    } finally {
      clearTimeout(fontTimer);
    }
    data.identity = await page.evaluate(selector => (() => {
      const matches = document.querySelectorAll(selector);
      if (matches.length !== 1) throw new Error('Clock selector must match one target');
      const el = window.__uiCloneInputClock.target = matches[0];
      return { tag: el.localName, role: el.getAttribute('role'),
        text: el.textContent.trim().replace(/\s+/g, ' '), label: el.getAttribute('aria-label'), alt: el.getAttribute('alt') };
    })(), options.selector);
    const read = () => page.evaluate(({ selector, width, height }) => (() => {
      const state = window.__uiCloneInputClock, el = state.target;
      state.syncCss();
      if (state.cssIssues.length) throw new Error(state.cssIssues[0]);
      if (!el?.isConnected || document.querySelectorAll(selector).length !== 1
          || document.querySelector(selector) !== el) throw new Error('Clock target disappeared or was replaced');
      if (innerWidth !== width || innerHeight !== height) throw new Error('Clock viewport mismatch');
      const rect = el.getBoundingClientRect(), css = getComputedStyle(el);
      let effectiveOpacity = 1, displayed = true, layoutAvailable = true;
      for (let p = el; p; p = p.parentElement) {
        const style = getComputedStyle(p);
        effectiveOpacity *= Number(style.opacity);
        layoutAvailable &&= style.display !== 'none';
        displayed &&= style.display !== 'none' && style.visibility === 'visible';
      }
      const assetsReady = [el, ...el.querySelectorAll('img')].every(im =>
        !(im instanceof HTMLImageElement) || !im.getClientRects().length || (im.complete && im.naturalWidth > 0));
      return { ms: state.inputAt === null ? performance.now() : performance.now() - state.inputAt,
        y: scrollY, top: rect.top, left: rect.left, width: rect.width, height: rect.height,
        opacity: Number(css.opacity), effectiveOpacity, displayed, visible: displayed,
        backgroundColor: css.backgroundColor, text: el.innerText ?? el.textContent ?? '',
        layoutAvailable, preReveal: !displayed && layoutAvailable,
        transform: css.transform, translation: el.style.transform, assetsReady, fontStatus: document.fonts.status,
        autonomousObserved: state.autonomous === true, controlledAnimations: state.cssRecords.length,
        animations: document.getAnimations().filter(a => a.playState === 'running' || a.pending).length };
    })(), options).then(({text, ...sample}) => ({
      ...sample, textSha256: createHash('sha256').update(text).digest('hex')
    }));
    for (const y of [options.startPx, ...(options.viaPx === undefined ? [] : [options.viaPx])]) {
      await page.evaluate(y => (() => scrollTo({ top: y, behavior: 'instant' }))(), y);
      await wait(Math.min(550, settleMs));
      // Extending the recording must not change a running ticker's input phase.
      const setupMs = options.setupMs ?? 1200;
      const started = await page.evaluate(() => (() => performance.now())());
      await advance(setupMs);
      const state = await read();
      const advancedMs = state.ms - started;
      data.setup.push({...state, advancedMs});
      check(advancedMs === setupMs, 'Clock setup dwell differs from plan');
      check(state.y === y, 'Unreachable clock setup position');
    }
    await page.evaluate(y => (() => {
      const state = window.__uiCloneInputClock;
      state.active = true;
      state.inputAt = performance.now();
      state.event('input', { from: scrollY, to: y });
      scrollTo({ top: y, behavior: 'instant' });
    })(), options.endPx);
    await wait(Math.min(550, settleMs));
    let now = 0, first = null, lastSignature = null;
    for (const [i, requestedMs] of times.entries()) {
      await advance(requestedMs - now);
      now = requestedMs;
      const before = await read();
      check(before.ms === requestedMs && before.y === options.endPx, 'Clock time or position differs from requested input');
      check(before.animations === 0 && !before.autonomousObserved, 'Autonomously advancing CSS or WAAPI animation');
      check((before.displayed || before.preReveal) && before.width > 0 && before.height > 0 && before.assetsReady
        && before.fontStatus === 'loaded', 'Clock target assets, fonts or geometry unavailable');
      const signature = !before.visible || before.effectiveOpacity === 0 ? 'hidden' :
        JSON.stringify([before.top, before.left, before.width, before.height,
        before.effectiveOpacity, before.transform, before.backgroundColor, before.textSha256]);
      if (lastSignature !== null && signature !== lastSignature) {
        await page.evaluate(type => (() => window.__uiCloneInputClock.event(type))(),
          first === null ? 'first-change' : 'change');
        first ??= requestedMs;
      }
      lastSignature = signature;
      const file = `clock-${side}-${i}.png`;
      await page.screenshot({ path: path.join(out, file), animations: 'allow' });
      const after = await read();
      const drift = Object.keys(before).filter(k => before[k] !== after[k]);
      check(!drift.length, 'Clock target moved across screenshot: ' + drift.join(', '));
      data.frames.push({ ...before, requestedMs, endMs: after.ms, after, file });
    }
    if (data.frames.some(f => f.preReveal)) {
      const last = data.frames.at(-1), initial = data.frames[0];
      check(last.visible && last.effectiveOpacity > 0, 'Hidden target never became visible');
      const changed = (a,b) => ['top','left','width','height','effectiveOpacity','visible',
        'transform','backgroundColor','textSha256'].some(k => a[k] !== b[k]);
      const active = data.frames.filter(f => f.visible && f.effectiveOpacity > 0 &&
        changed(f,initial) && changed(f,last));
      check(active.length >= 2, 'Hidden reveal has fewer than two visible intermediate frames');
    }
    check(page.url() === data.url, 'Clock URL changed during capture');
    check(!errors.length, 'Page runtime error: ' + errors.join(' | ').slice(0, 500));
    data.motionObserved = first !== null;
    data.firstChangeMs = first;
    data.status = 'observed';
  } catch (error) {
    data.issues.push(String(error.message || error));
  } finally {
    if (installed) {
      const receipt = await page.evaluate(() => (() => {
        const state = window.__uiCloneInputClock;
        if (!state) return null;
        state.active = false;
        return {events:state.events, truncated:state.truncated, cssRecords:state.cssRecords.map(r => ({id:r.id,
          startMs:state.inputAt === null ? null : r.createdAt-state.inputAt,
          rate:r.rate, held:r.held, initialCurrentTime:r.initial, timing:r.timing,
          lastRequestedTime:r.expected, lastReadBackTime:r.readBack})), cssIssues:state.cssIssues};
      })()).catch(() => null);
      const events = receipt ?? {events:[], cssRecords:[], cssIssues:['Missing clock receipt']};
      if (events.cssIssues.length) {
        data.status = 'unmeasurable';
        for (const issue of new Set(events.cssIssues)) {
          if (!data.issues.includes(issue)) data.issues.push(issue);
        }
      }
      data.cssControl = {enabled:options.controlCss===true, records:events.cssRecords, issues:events.cssIssues};
      data.events.push(...events.events);
      if (events.truncated) {
        data.status = 'unmeasurable';
        data.issues.push('Clock callback trace exceeded 5000 events');
      }
    }
    data._removeErrors?.();
    delete data._removeErrors;
  }
  return data;
}
