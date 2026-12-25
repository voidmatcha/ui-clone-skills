import { samplePlayback } from './playback.js';
import { checkKeys } from './probe.js';
import { readTrack } from './track.js';

const fields = new Set(['ms', 'px', 'animationMs', 'subjectKey', 'gapBefore', 'reason']);
const summary = () => ({ count: 0, maxErrorPx: null, worstIndex: null, missing: [], outside: [] });

function measure(plan, clock, ms, px, index) {
  if (ms === null) {
    clock.missing.push(index);
    return null;
  }
  if (ms < 0 || ms > plan.durationMs) {
    clock.outside.push(index);
    return null;
  }
  const error = Math.abs(samplePlayback(plan, ms) - px);
  if (!Number.isFinite(error)) throw new RangeError('Nonfinite playback error');
  clock.count++;
  if (clock.maxErrorPx === null || error > clock.maxErrorPx) {
    clock.maxErrorPx = error;
    clock.worstIndex = index;
  }
  return error;
}

// Compare a fixed plan to the very same positions on two recorded clocks.
// Never fit an offset, extrapolate missing frames or choose a better clock.
export function inspectPlaybackClocks(plan, frames) {
  if (!Array.isArray(frames)) throw new TypeError('Expected live frames');
  const { samples } = readTrack(frames);
  samplePlayback(plan, 0); // Validate the plan even if no time falls inside it.
  const input = summary(),
    animation = summary();
  const paired = { count: 0, inputMaxErrorPx: null, animationMaxErrorPx: null };
  let previous = -Infinity;
  for (const [i, { ms, px }] of samples.entries()) {
    checkKeys(frames[i], fields, 'live frame');
    const { animationMs } = frames[i];
    if (animationMs !== null) {
      if (!Number.isFinite(animationMs) || animationMs < previous)
        throw new RangeError('Expected a forward animationMs clock or null');
      previous = animationMs;
    }
    const a = measure(plan, input, ms, px, i);
    const b = measure(plan, animation, animationMs, px, i);
    if (a !== null && b !== null) {
      paired.count++;
      paired.inputMaxErrorPx = Math.max(paired.inputMaxErrorPx ?? 0, a);
      paired.animationMaxErrorPx = Math.max(paired.animationMaxErrorPx ?? 0, b);
    }
  }
  return {
    diagnosticOnly: true,
    acceptanceEligible: false,
    sampleCount: samples.length,
    input,
    animation,
    paired,
  };
}

// A fixed fraction of the remaining distance per update produces an exponential
// in update number. Wall-clock jitter must never move these measured updates.
export function fitFrameDecay(input) {
  const base = { diagnosticOnly: true, acceptanceEligible: false };
  const refuse = (reason) => Object.freeze({ ...base, status: 'refused', reason });
  if (!Array.isArray(input) || input.length < 8 || input.length > 256) return refuse('sample-count');
  const rows = Array.from(input, (r) => ({
    ms: r?.ms,
    px: r?.px,
    frame: r?.frame,
    gapBefore: r?.gapBefore,
    reason: r?.reason,
    subjectKey: r?.subjectKey,
    readbackMs: r?.readbackMs,
    resolutionMs: r?.resolutionMs,
  }));
  readTrack(rows);
  const first = rows[0],
    last = rows.at(-1);
  if (
    rows.some(
      ({ frame }, i) => !Number.isSafeInteger(frame) || frame < 0 || (i && frame <= rows[i - 1].frame),
    )
  )
    return refuse('frame-clock');
  const distance = last.px - first.px;
  if (!Number.isFinite(distance) || Math.abs(distance) < 1) return refuse('displacement');
  const length = last.frame - first.frame;
  const y = rows.map((r) => (r.px - first.px) / distance);
  if (y.some((v, i) => !Number.isFinite(v) || (i && v < y[i - 1]))) return refuse('non-monotone');
  if (new Set(y).size < 6) return refuse('too-few-levels');
  // For each interior x, (1-exp(-k*x))/(1-exp(-k)) increases from x to 1.
  // Match its sum to the normalized observations. Include actual skipped
  // update counts and never use an inferred frame rate or external test row.
  const x = rows.map((r) => (r.frame - first.frame) / length);
  const shape = (u, k) => Math.expm1(-k * u) / Math.expm1(-k);
  const solve = (skip) => {
    let lo = 0,
      hi = 32;
    const residual = (k) => {
      let sum = 0;
      for (let i = 1; i < rows.length - 1; i++) if (i !== skip) sum += (k ? shape(x[i], k) : x[i]) - y[i];
      return sum;
    };
    if (residual(lo) >= 0 || residual(hi) <= 0) return null;
    for (let j = 0; j < 48; j++) {
      const mid = (lo + hi) / 2;
      if (residual(mid) < 0) lo = mid;
      else hi = mid;
    }
    return (lo + hi) / 2;
  };
  const k = solve(-1);
  if (!k) return refuse('decay-unresolved');
  const retention = Math.exp(-k / length);
  const targetPx = first.px + distance / -Math.expm1(-k);
  if (!(retention < 1) || !Number.isFinite(targetPx)) return refuse('unsafe-numerics');
  const sampleFrame = (frame) => {
    if (!Number.isSafeInteger(frame) || frame < first.frame || frame > last.frame) return null;
    if (frame === first.frame) return first.px;
    if (frame === last.frame) return last.px;
    return first.px + distance * shape((frame - first.frame) / length, k);
  };
  let cvErrorPx = 0,
    maxErrorPx = 0;
  for (let i = 1; i < rows.length - 1; i++) {
    const estimate = solve(i);
    if (!estimate) return refuse('decay-unresolved');
    const withheld = first.px + distance * shape(x[i], estimate);
    cvErrorPx = Math.max(cvErrorPx, Math.abs(withheld - rows[i].px));
    maxErrorPx = Math.max(maxErrorPx, Math.abs(sampleFrame(rows[i].frame) - rows[i].px));
    if (!(Math.max(cvErrorPx, maxErrorPx) <= 0.05)) return refuse('unstable-frame-decay');
  }
  return Object.freeze({
    ...base,
    status: 'candidate',
    method: 'frame-decay',
    retention,
    targetPx,
    sampleFrame,
    cvErrorPx,
    maxErrorPx,
    subjectKnown: first.subjectKey !== undefined,
    limitations: Object.freeze([
      'update-clock-required',
      'elapsed-time-unverified',
      'clone-fidelity-unverified',
    ]),
  });
}

// Keep the native input, previous display tick, per-frame clock and actual
// read interval separate. This probe must serialize into an isolated page.
export function observeInputFrames(type, read, count = 60, timeoutMs = 15000, signal) {
  if (
    !['wheel', 'pointermove', 'pointerdown', 'pointerup'].includes(type) ||
    !Number.isInteger(count) ||
    count < 1 ||
    count > 256 ||
    typeof read !== 'function' ||
    !Number.isSafeInteger(timeoutMs) ||
    timeoutMs < 1 ||
    timeoutMs > 120000
  )
    throw new TypeError('Expected an input type, reader, frame count and finite timeout');
  return new Promise((resolve, reject) => {
    const nodes = new Map(),
      optional = new Set(),
      lostKeys = [],
      frames = [];
    let previousRafMs = null,
      request,
      input,
      inputMs,
      eventMs,
      action;
    const fail = (error) => {
      clear();
      // Never resolve a truncated run. Save only finished reads, without
      // retaining page nodes or treating the failed tick as an observation.
      const failure = new Error(error instanceof Error ? error.message : String(error), { cause: error });
      failure.partial = {
        status: 'incomplete',
        diagnosticOnly: true,
        acceptanceEligible: false,
        expectedFrames: count,
        previousRafMs,
        eventMs: eventMs ?? null,
        inputMs: inputMs ?? null,
        action: action ?? null,
        input: input ?? null,
        frames,
        ...(lostKeys.length && { lostKeys }),
      };
      reject(failure);
    };
    const abort = () => fail(new Error('Input capture aborted'));
    const timer = setTimeout(() => fail(new Error('Input frame timeout')), timeoutMs);
    function clear() {
      clearTimeout(timer);
      cancelAnimationFrame(request);
      window.removeEventListener(type, start, true);
      signal?.removeEventListener('abort', abort);
    }
    function take(frame, rafMs) {
      const ms = performance.now();
      const values = read();
      if (
        !Array.isArray(values) ||
        !values.length ||
        values.length > 64 ||
        (frame && values.length !== nodes.size && !optional.size)
      )
        throw new Error('Missing or changed subjects');
      const px = Object.create(null);
      for (const { node, key, value, allowLoss } of values) {
        if (
          !node?.isConnected ||
          typeof key !== 'string' ||
          !key.trim() ||
          Object.hasOwn(px, key) ||
          !Number.isFinite(value) ||
          (frame && nodes.get(key) !== node)
        )
          throw new Error('Invalid reading or changed subject');
        nodes.set(key, node);
        if (!frame && allowLoss === true) optional.add(key);
        px[key] = value;
      }
      // Only keys explicitly marked on the trusted input may disappear. A
      // removed key can never resume, even with the same physical node.
      if (frame && values.length !== nodes.size) {
        for (const key of nodes.keys()) {
          if (Object.hasOwn(px, key)) continue;
          if (!optional.delete(key)) throw new Error('Missing or changed subjects');
          nodes.delete(key);
          lostKeys.push({ key, frame });
        }
      }
      return { frame, rafMs, ms, endMs: performance.now(), px };
    }
    function tick(rafMs) {
      try {
        const prior = frames.at(-1)?.rafMs ?? previousRafMs;
        // Waiting callbacks are not position samples. Repeated timestamps
        // before dispatch leave the same anchor. After dispatch every tick
        // must move forward, including the first update after the anchor.
        if (!Number.isFinite(rafMs) || rafMs < 0 ||
            (prior !== null && (rafMs < prior || (input && rafMs === prior))))
          throw new Error('Indistinct display clock');
        if (!input) previousRafMs = rafMs;
        else {
          const row = take(frames.length + 1, rafMs);
          if (frames.length && row.ms <= frames.at(-1).ms) throw new Error('Indistinct read clock');
          frames.push(row);
          if (frames.length === count) {
            clear();
            resolve({
              diagnosticOnly: true,
              acceptanceEligible: false,
              previousRafMs,
              eventMs,
              inputMs,
              action,
              input,
              frames,
              ...(lostKeys.length && { lostKeys }),
            });
            return;
          }
        }
        request = requestAnimationFrame(tick);
      } catch (error) {
        fail(error);
      }
    }
    function start(event) {
      if (!event.isTrusted) return;
      if (input) {
        fail(new Error('Second trusted input during capture'));
        return;
      }
      inputMs = performance.now();
      eventMs = event.timeStamp;
      try {
        if (!Number.isFinite(eventMs) || eventMs < 0 || eventMs > inputMs)
          throw new Error('Invalid event clock');
        const pointer = { type, clientX: event.clientX, clientY: event.clientY, targetKeys: [] };
        action =
          type === 'wheel'
            ? { ...pointer, deltaMode: event.deltaMode, deltaX: event.deltaX, deltaY: event.deltaY }
            : { ...pointer, button: event.button, pointerType: event.pointerType };
        input = take(0, null);
        action.targetKeys = [...nodes].filter(([, node]) => node === event.target).map(([key]) => key);
      } catch (error) {
        fail(error);
      }
    }
    if (signal?.aborted) return abort();
    signal?.addEventListener('abort', abort, { once: true });
    request = requestAnimationFrame(tick);
    window.addEventListener(type, start, { capture: true, passive: true });
  });
}

// Project positions from an independently established update rule. The
// projection has no access to subsequent measured positions or read times.
export function projectFrameDecay(rafTimesMs, options) {
  checkKeys(options, new Set(['startPx', 'targetPx', 'fraction', 'snapPx', 'clock']), 'decay');
  const { startPx, targetPx, fraction, snapPx = 0, clock } = options;
  if (
    !Number.isFinite(startPx) ||
    !Number.isFinite(targetPx - startPx) ||
    !Number.isFinite(targetPx) ||
    !(fraction > 0 && fraction <= 1) ||
    !Number.isFinite(fraction) ||
    !Number.isFinite(snapPx) ||
    snapPx < 0
  )
    throw new RangeError('Invalid decay values');
  if (!Array.isArray(rafTimesMs) || !rafTimesMs.length || rafTimesMs.length > 4096)
    throw new RangeError('Expected 1 to 4096 RAF timestamps');
  let previous = -1,
    interval,
    cap;
  if (clock !== 'per-frame') {
    checkKeys(clock, new Set(['previousRafMs', 'intervalMs', 'maxDeltaMs']), 'elapsed clock');
    previous = clock.previousRafMs;
    interval = clock.intervalMs;
    cap = clock.maxDeltaMs;
    if (
      !Number.isFinite(previous) ||
      previous < 0 ||
      !Number.isFinite(interval) ||
      interval <= 0 ||
      !Number.isFinite(cap) ||
      cap <= 0 ||
      !Number.isFinite(cap / interval)
    )
      throw new RangeError('Expected prior RAF, positive interval and delta cap');
  }
  let px = startPx;
  const positions = Array.from(rafTimesMs, (ms) => {
    if (!Number.isFinite(ms) || ms < 0 || ms <= previous) throw new RangeError('Invalid display clock');
    const weight =
      clock === 'per-frame' || fraction === 1
        ? fraction
        : -Math.expm1(Math.log1p(-fraction) * (Math.min(cap, ms - previous) / interval));
    previous = ms;
    px = weight === 1 ? targetPx : px + (targetPx - px) * weight;
    if (!Number.isFinite(px)) throw new RangeError('Unsafe decay');
    if (Math.abs(targetPx - px) < snapPx) px = targetPx;
    return px;
  });
  return Object.freeze({
    diagnosticOnly: true,
    acceptanceEligible: false,
    positions: Object.freeze(positions),
  });
}

// Self-contained for an isolated browser realm. Read only the local effect
// clock. A percentage on a scroll timeline need not span 100 percent.
export function readEffectClock(animation) {
  const missing = (reason) => ({ status: 'unmeasured', reason, fraction: null });
  const effect = animation?.effect;
  if (typeof effect?.getComputedTiming !== 'function') return missing('missing effect');
  try {
    const timing = effect.getComputedTiming();
    const current = animation.currentTime;
    const unit = typeof current === 'number' ? 'ms' : current?.unit;
    if (unit !== 'ms' && unit !== 'percent') return missing('missing clock');
    const number = (value) => {
      if (typeof value === 'number') return unit === 'ms' || value === 0 ? value : null;
      return value?.unit === unit ? value.value : null;
    };
    const time = number(current), delay = number(timing.delay), duration = number(timing.duration);
    if (![time, delay, duration].every(Number.isFinite) || duration <= 0)
      return missing('incompatible clock or duration');
    if (timing.iterations !== 1 || timing.iterationStart !== 0 || timing.direction !== 'normal')
      return missing('complex iteration');
    // A negative end delay truncates the active interval. Reject unusual
    // end delays instead of reporting a phase with the wrong boundary.
    if (number(timing.endDelay) !== 0) return missing('unsupported end delay');
    const position = (time - delay) / duration;
    if (!Number.isFinite(position)) return missing('invalid clock ratio');
    if ((position < 0 && !['backwards', 'both'].includes(timing.fill)) ||
        (position >= 1 && !['forwards', 'both'].includes(timing.fill)))
      return missing('inactive effect');
    return {
      status: 'measured', unit, time, delay, duration,
      phase: position < 0 ? 'before' : position >= 1 ? 'after' : 'active',
      fraction: Math.max(0, Math.min(1, position)),
    };
  } catch {
    return missing('effect read failed');
  }
}
