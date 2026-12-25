import { compareScrollLayers, observeInputFrames, readEffectClock } from './motion-fit/index.js';
import { bindScrollSubjects } from './scroll-subjects.mjs';

// Serialized in a caller-owned page. Keep the callback capture independent
// from the optional second read, including when that read fails.
function arm(observe, bind, subjects, count, paired, clock) {
  const root = document.scrollingElement;
  if (!root) throw Error('Missing document scroller');
  const aborter = new AbortController();
  const events = [], marks = [], follow = [];
  let tick = -1, serial = 0, problem = null, binding;
  // Effect reads can flush style. Collect them only on a separate opt-in run.
  const effects = [], transitionEnds = [], targets = new Map();
  if (clock) document.addEventListener('transitionend', (event) => {
    const role = targets.get(event.target);
    if (role && event.isTrusted && transitionEnds.length < 1000) {
      transitionEnds.push({
        role, ms: performance.now(), property: event.propertyName,
        pseudoElement: event.pseudoElement, elapsed: event.elapsedTime,
      });
    }
  }, { signal: aborter.signal });
  const inspect = (records, secondary) => {
    const clocks = [];
    for (const { node, key } of records) {
      if (!key.endsWith('.x')) continue;
      const role = key.slice(0, -2);
      targets.set(node, role);
      try {
        const animations = node.getAnimations();
        if (animations.length > 32) throw Error('Too many effects');
        clocks.push({ role, animations: animations.map((a) => ({
          animation: a.animationName, property: a.transitionProperty,
          pseudoElement: a.effect?.pseudoElement, state: a.playState, pending: a.pending,
          clock: clock(a),
        })) });
      } catch {
        clocks.push({ role, animations: null });
      }
    }
    effects.push({ tick, secondary, ms: performance.now(), ends: transitionEnds.length, clocks });
  };
  const onScroll = (event) => {
    if (tick < 0) return;
    serial++;
    if (events.length < 1000)
      events.push({ kind: 'scroll', trusted: event.isTrusted, ms: performance.now(), tick, serial });
  };
  const read = (secondary) => {
    if (root !== document.scrollingElement) throw Error('Document scroller changed');
    const records = secondary ? binding.readFollow() : binding.readAvailable();
    if (clock) inspect(records, secondary);
    return [{ node: root, key: 'documentPx', value: root.scrollTop }, ...records];
  };
  document.addEventListener('scroll', onScroll, { signal: aborter.signal });
  const pending = observe('wheel', () => {
    tick++;
    binding ??= bind(subjects);
    const values = read(false);
    marks.push({ tick, ms: performance.now(), serial });
    return values;
  }, count, 120000, aborter.signal).then(
    (trace) => ({ trace }),
    (error) => ({ error: error.message, partial: error.partial }),
  );
  return {
    get ready() { return tick >= 0; },
    post(frame) {
      if (problem || !paired) return;
      try {
        const ms = performance.now();
        if (tick !== frame || frame !== follow.length + 1 || marks[frame]?.ms !== ms)
          throw Error('Unexpected second read');
        const px = Object.fromEntries(read(true).map((r) => [r.key, r.value]));
        const endMs = performance.now();
        if (endMs !== ms) throw Error('Second read crossed a clock boundary');
        follow.push({ frame, ms, endMs, serial, px });
      } catch (error) {
        problem = error.message;
      }
    },
    async finish() {
      // The virtual timer cannot expire while the page is paused.
      if (tick !== count) aborter.abort();
      const raw = await pending;
      return {
        ...raw, paired, follow, marks, events, problem, subjects: binding?.subjects,
        ...(clock ? { effects, transitionEnds } : {}),
      };
    },
    cancel() { aborter.abort(); },
  };
}

/** The caller owns an isolated page with a paused Playwright clock and a positioned pointer. */
export async function recordScrollPhases(page, {
  plan, subjects, holdMs, leadMs, paired = true, effectClocks = false,
}) {
  compareScrollLayers({ plan, reference: null, candidate: null });
  const { timesMs, roles, deltaY } = plan;
  if (
    typeof effectClocks !== 'boolean' || !Array.isArray(subjects) || subjects.length !== roles.length ||
    !roles.every((role, i) => subjects[i]?.role === role) ||
    !Number.isSafeInteger(holdMs) || holdMs <= 0 ||
    !Number.isSafeInteger(leadMs) || leadMs <= 0 || typeof paired !== 'boolean' ||
    !timesMs.every(Number.isSafeInteger) || leadMs + timesMs.at(-1) >= 120000
  ) throw new TypeError('Expected matching subjects, integer clock steps and fixed waits');
  const handle = await page.evaluateHandle(
    '(() => (' + arm + ')((' + observeInputFrames + '), (' + bindScrollSubjects + '), ' +
    JSON.stringify(subjects) + ', ' + timesMs.length + ', ' + paired + ', ' +
    (effectClocks ? '(' + readEffectClock + ')' : 'null') + '))()',
  );
  const wall = [];
  try {
    await page.clock.runFor(leadMs);
    const start = performance.now();
    await page.mouse.wheel(0, deltaY);
    while (!(await handle.evaluate((probe) => (() => probe.ready)()))) {
      if (performance.now() - start > 2000) throw Error('No trusted wheel on paused clock');
      await page.waitForTimeout(20);
    }
    for (const [i, ms] of timesMs.entries()) {
      const before = performance.now();
      await page.clock.runFor(ms - (timesMs[i - 1] ?? 0));
      const advanced = performance.now();
      await page.waitForTimeout(holdMs);
      const held = performance.now();
      if (paired) await handle.evaluate((probe, frame) => (() => probe.post(frame))(), i + 1);
      wall.push({
        frame: i + 1, elapsed: before - start, step: advanced - before,
        hold: held - advanced, read: performance.now() - held,
      });
    }
    const result = await handle.evaluate((probe) => (() => probe.finish())());
    return { ...result, wall, hold: holdMs };
  } finally {
    await handle.evaluate((probe) => (() => probe.cancel())()).catch(() => {});
    await handle.dispose().catch(() => {});
  }
}
