/**
 * Hold a page's clock and move it to chosen times, so that an animation run by
 * the page's own script can be read at any time. Diagnostic only: it shows what
 * the page draws at a time, not when a browser would have drawn it.
 */

/** Runs in the page. Pass it to page.addInitScript before the first navigation. */
export function installPageClock() {
  const NativeDate = Date, epoch = NativeDate.now(), proto = Animation.prototype;
  const { pause, play, reverse, cancel } = proto, nativeFrame = window.requestAnimationFrame.bind(window);
  const property = (name) => Object.getOwnPropertyDescriptor(proto, name);
  const state = property('playState').get, position = property('currentTime'), origin = property('startTime');
  const timers = new Map(), held = new WeakSet(), parked = new WeakSet(), played = new WeakSet(), drawings = new WeakMap();
  const nativeTimeout = window.setTimeout.bind(window), nativeIdle = window.requestIdleCallback?.bind(window) ?? ((run) => nativeTimeout(run, 0)), shadows = new Set(), roots = () => [document, ...shadows], channel = new MessageChannel();
  // Not 0: a page never reads exactly 0, and some libraries take 0 for a time that is not set yet.
  let now = 1, id = 0, level = 0, moving = false, frames = new Map(), due = new Map(), wake;
  const guarded = (run) => { try { run(); } catch (error) { reportError(error); } };

  // Script clocks, frames and timers.
  performance.now = () => now;
  class HeldDate extends NativeDate {
    constructor(...args) { super(...(args.length ? args : [epoch + now])); }
    static now() { return epoch + now; }
  }
  window.Date = new Proxy(HeldDate, { apply: () => new HeldDate().toString() });
  Object.defineProperty(document.timeline, 'currentTime', { configurable: true, get: () => now });
  const stamps = new WeakMap();
  Object.defineProperty(Event.prototype, 'timeStamp', { configurable: true, get() { if (!stamps.has(this)) stamps.set(this, now); return stamps.get(this); } });
  window.requestAnimationFrame = (callback) => (frames.set(++id, callback), id);
  window.cancelAnimationFrame = (key) => { frames.delete(key); due.delete(key); };
  const timer = (repeats) => (callback, delay, ...args) => {
    // Browsers wait at least 4 ms once timers are nested more than five deep.
    const nested = level + 1, wait = Math.max(nested > 5 ? 4 : 0, repeats ? 1 : 0, Number(delay) || 0);
    // oxlint-disable-next-line no-eval -- browsers evaluate string timer callbacks in global scope
    const run = () => (typeof callback === 'function' ? callback(...args) : (0, eval)(callback));
    timers.set(++id, { at: now + wait, every: repeats ? wait : 0, nested, run });
    return id;
  };
  window.setTimeout = timer(false);
  window.setInterval = timer(true);
  window.clearTimeout = window.clearInterval = (key) => { timers.delete(key); };
  window.requestIdleCallback = (callback) => window.setTimeout(callback, 1, { didTimeout: false, timeRemaining: () => 10 });
  window.cancelIdleCallback = window.clearTimeout;

  // CSS and Web Animations follow the browser's clock. Each is paused and moved,
  // while the page still sees the state it asked for.
  const stopped = (a) => {
    if (!(a instanceof CSSAnimation) || !a.effect?.target || played.has(a)) return false;
    const css = getComputedStyle(a.effect.target, a.effect.pseudoElement);
    const states = css.animationPlayState.split(', '), at = css.animationName.split(', ').indexOf(a.animationName);
    return at >= 0 && states[at % states.length] === 'paused';
  };
  const ours = (a) => held.has(a) && !parked.has(a) && state.call(a) === 'paused' && !stopped(a);
  const place = (a, time) => { pause.call(a); position.set.call(a, time); held.add(a); };
  proto.pause = function () { parked.add(this); played.delete(this); return pause.call(this); };
  proto.play = function () { parked.delete(this); played.add(this); return play.call(this); };
  proto.cancel = function () { held.delete(this); return cancel.call(this); };
  proto.reverse = function () { parked.delete(this); return reverse.call(this); };
  Object.defineProperty(proto, 'playState', { configurable: true, get() { return ours(this) ? 'running' : state.call(this); } });
  Object.defineProperty(proto, 'currentTime', {
    configurable: true, get: position.get,
    set(time) { position.set.call(this, time); if (time !== null && state.call(this) === 'running' && this.timeline === document.timeline) place(this, time); },
  });
  Object.defineProperty(proto, 'startTime', {
    configurable: true,
    get() { return ours(this) && this.playbackRate ? now - position.get.call(this) / this.playbackRate : origin.get.call(this); },
    set(time) {
      if (time === null || this.timeline !== document.timeline) origin.set.call(this, time);
      else { parked.delete(this); place(this, (now - time) * this.playbackRate); }
    },
  });
  const attach = Element.prototype.attachShadow;
  Element.prototype.attachShadow = function (options) { const root = attach.call(this, options); shadows.add(root); return root; };
  addEventListener('DOMContentLoaded', () => { // roots written in the HTML
    const find = (root) => { for (const e of root.querySelectorAll('*')) if (e.shadowRoot) { shadows.add(e.shadowRoot); find(e.shadowRoot); } };
    find(document);
  });
  const animations = () => roots().flatMap((root) => root.getAnimations()).filter((a) => a.effect && a.timeline === document.timeline);
  const end = (a) => a.effect.getComputedTiming().endTime;
  const hold = (elapsed) => {
    for (const root of roots()) for (const svg of root.querySelectorAll('svg')) {
      if (svg.ownerSVGElement) continue;
      if (!drawings.has(svg)) { if (svg.animationsPaused()) continue; svg.pauseAnimations(); drawings.set(svg, now); }
      if (svg.animationsPaused()) svg.setCurrentTime((now + elapsed - drawings.get(svg)) / 1000);
      else drawings.delete(svg);
    }
    for (const a of animations()) {
      if (parked.has(a) || stopped(a)) continue;
      if (state.call(a) === 'running') place(a, held.has(a) || a.pending ? position.get.call(a) ?? 0 : 0);
      else if (elapsed && ours(a)) {
        const next = position.get.call(a) + elapsed * a.playbackRate;
        if (a.playbackRate > 0 ? next >= end(a) - 1e-6 : a.playbackRate < 0 && next <= 1e-6) a.finish();
        else position.set.call(a, next);
      }
    }
  };
  const nextEnd = () => Math.min(...animations().filter((a) => ours(a) && a.playbackRate)
    .map((a) => now + (a.playbackRate > 0 ? end(a) - position.get.call(a) : position.get.call(a)) / Math.abs(a.playbackRate))
    .filter((time) => time > now + 1e-6));

  // Tasks and promises run after every timer. Observers and the events of
  // finished animations need the browser to render once as well.
  channel.port1.onmessage = () => wake();
  const settle = (rendered) => new Promise((done) => {
    const send = () => { if (wake === done) channel.port2.postMessage(0); };
    wake = done;
    if (!rendered) return send();
    // Observers report in a task after the frame callbacks, and a framework may
    // answer a report in two more tasks, one to render and one for its effects.
    nativeFrame(() => nativeTimeout(() => nativeIdle(send, { timeout: 200 }), 0));
    // An iframe that loads another page can keep this clock and never draw again.
    if (window !== window.parent) nativeTimeout(send, 200);
  });
  // What starts while nobody moves the clock, such as during loading, is held at once.
  (function watch() { if (!moving) hold(0); nativeFrame(watch); })();

  window.__pageClock = {
    now: () => now,
    /** Run what is due on the way, then one animation frame at exactly ms. */
    async to(ms) {
      if (moving || !(ms >= now)) throw new RangeError('The page clock moves forward only, one move at a time');
      moving = true;
      const from = now;
      try {
        hold(0);
        for (;;) {
          const [next] = [...timers].filter(([, t]) => t.at <= ms).sort((a, b) => a[1].at - b[1].at || a[0] - b[0]);
          const finish = nextEnd();
          if (finish <= ms && finish < (next?.[1].at ?? Infinity)) {
            hold(finish - now);
            now = finish;
            await settle(true);
          } else if (next) {
            const [key, t] = next;
            hold(Math.max(0, t.at - now));
            now = Math.max(now, t.at);
            level = t.nested;
            if (t.every) { t.nested += 1; t.every = Math.max(t.nested > 5 ? 4 : 0, t.every); t.at += t.every; }
            else timers.delete(key);
            guarded(t.run);
            await settle(false);
            level = 0; // after its promises, which may set the next timer
          } else break;
          hold(0);
        }
        hold(ms - now);
        now = ms;
        due = frames;
        frames = new Map();
        for (const [key, callback] of due) if (due.has(key)) guarded(() => callback(now));
        hold(0);
        const clockOf = (frame) => {
          try { return frame.contentWindow.__pageClock; } catch { return null; } // another origin cannot be read here either
        };
        let over = false;
        const follow = (frame) => {
          const clock = clockOf(frame);
          // An iframe that is removed or loads another page never answers.
          const gone = new Promise((done) => {
            // oxlint-disable-next-line no-unused-expressions -- the ternary either polls again or resolves
            (function look() { if (!over) clockOf(frame) === clock ? nativeFrame(look) : done(); })();
          });
          return clock && Promise.race([clock.to(clock.now() + ms - from), gone]);
        };
        const inner = roots().flatMap((root) => [...root.querySelectorAll('iframe')]);
        await Promise.all([settle(true), ...inner.map(follow)]);
        over = true;
        hold(0);
      } finally {
        moving = false;
      }
    },
  };
}

/**
 * Read a freshly loaded page that has the clock at the given times. With start,
 * the page first runs for leadMs, so that its own loading work is done, and the
 * times count from start. The page gets a frame at every time and at least every
 * frameMs. Both functions run in the page. after(ms) runs here once a time is
 * read, while the page stands still. Returns rows for motion-fit.
 */
export async function readHeld(page, { times, start, read, after, leadMs = start ? 1000 : 0, frameMs = 16, subjectKey = 'card' }) {
  if (!times.length || times.some((ms, i) => !(ms >= 0) || (i && !(ms > times[i - 1]))) || !(frameMs > 0) || !(leadMs >= 0))
    throw new RangeError('times must be nonnegative and strictly increase, frameMs must be positive and leadMs nonnegative');
  const move = async ([until, frameMs]) => {
    const clock = window.__pageClock;
    if (!clock) throw Error('The page clock is missing: add installPageClock before the page loads');
    until ??= clock.now();
    do await clock.to(Math.min(until, clock.now() + frameMs)); while (clock.now() < until);
    return clock.now();
  };
  const call = (body) => page.evaluate(typeof body === 'string' ? `(${body})()` : body);
  const loaded = await page.evaluate(move, [null, frameMs]);
  const origin = await page.evaluate(move, [loaded + leadMs, frameMs]);
  // Do not wait for what start returns: an animation resolves only once the clock moves.
  if (start) await Promise.race([call(start), page.evaluate(() => 0)]);
  // The first frame comes at the start, not at the first read, so every visit counts from the same frame.
  if (times[0] > 0) await page.evaluate(move, [origin, frameMs]);
  const rows = [];
  for (const ms of times) {
    const readbackMs = (await page.evaluate(move, [origin + ms, frameMs])) - origin;
    rows.push({ ms, px: await call(read), subjectKey, readbackMs, resolutionMs: 1 });
    await after?.(ms);
  }
  return rows;
}

/**
 * Tell which way of measuring fits a motion, before any copy is made.
 * visit({ frameMs, start }) returns the rows of readHeld from a page of its own,
 * for the same times each time, without the start action when start is false.
 * The kind describes these visits only. It accepts nothing.
 */
export async function classifyMotion(visit, { budgetPx = 0.05 } = {}) {
  const all = await Promise.all([[16, false], [16, true], [16, true], [16, true], [7, true], [7, true]].map(([frameMs, start]) => visit({ frameMs, start })));
  const idle = all[0], wide = all.slice(1, 4), narrow = all.slice(4);
  if (all.some((rows) => rows.length !== idle.length || rows.length < 2 || rows.some((r, i) => r.ms !== idle[i].ms || !Number.isFinite(r.px))))
    throw new RangeError('Every visit must read a finite px at the same two or more times');
  const range = (rows) => Math.max(...rows.map((r) => r.px)) - Math.min(...rows.map((r) => r.px));
  const apart = (a, b) => Math.max(...a.map((r, i) => Math.abs(r.px - b[i].px)));
  const spread = (visits) => Math.max(...visits.flatMap((a, i) => visits.slice(i + 1).map((b) => apart(a, b))));
  const report = {
    idleRangePx: range(idle),
    rangePx: Math.max(...[...wide, ...narrow].map(range)),
    sameFramesApartPx: Math.max(spread(wide), spread(narrow)),
    otherFramesApartPx: Math.max(...wide.flatMap((a) => narrow.map((b) => apart(a, b)))),
  };
  let kind = 'time-based';
  if (report.sameFramesApartPx > budgetPx) kind = 'varies-between-visits';
  else if (report.rangePx <= budgetPx) kind = 'no-movement';
  else if (report.otherFramesApartPx > budgetPx) kind = 'depends-on-frames';
  return { kind, runsWithoutStart: report.idleRangePx > budgetPx, ...report, budgetPx, visits: all.length, diagnosticOnly: true };
}
