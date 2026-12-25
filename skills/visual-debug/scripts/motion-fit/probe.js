import { compareMotion } from './compare.js';
import { readbackLog } from './readback.js';
import { ticks } from './schedule.js';

const fields = new Set([
  'expectedTimesMs',
  'keyframeTimesMs',
  'maxSamples',
  'maxErrorPx',
  'maxErrorRatePxPerMs',
  'measure',
]);
const observation = new Set([
  'ms', 'referencePx', 'candidatePx', 'referenceReadbackMs', 'candidateReadbackMs', 'resolutionMs',
]);
const nonnegative = (x) => Number.isFinite(x) && x >= 0;
const scale = ticks(1);

export function checkKeys(value, keys, label) {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new TypeError(label + ' must be an object');
  for (const key of Reflect.ownKeys(value)) {
    if (!keys.has(key)) throw new TypeError('Unknown ' + label + ' field ' + String(key));
  }
}

export function seedClock(times, maxSamples) {
  if (!Array.isArray(times) || times.length < 2 || times.length > 4096)
    throw new RangeError('expectedTimesMs requires 2 to 4096 timestamps');
  if (!Number.isSafeInteger(maxSamples) || maxSamples < times.length || maxSamples > 4096)
    throw new RangeError('maxSamples must cover every seed and cannot exceed 4096');
  // Snapshot the entire plan before invoking caller code, including async callbacks.
  const clock = Array.from({ length: times.length }, (_, i) => times[i]);
  for (let i = 0; i < clock.length; i++) {
    if (!nonnegative(clock[i]) || (i && clock[i] <= clock[i - 1]))
      throw new RangeError('expectedTimesMs must be finite, nonnegative and strictly increasing');
  }
  return clock;
}

// Project timing metadata only. The caller seeks every effect on a shared
// animation.currentTime clock, not a document or scroll timeline.
export function keyframeTimes(items) {
  if (!Array.isArray(items)) throw new TypeError('Expected animation timing items');
  const times = new Set();
  for (const item of items) {
    const t = item?.timing;
    if (
      !t ||
      !nonnegative(t.duration) ||
      !Number.isFinite(t.delay) ||
      t.iterations !== 1 ||
      t.iterationStart !== 0 ||
      t.easing !== 'linear' ||
      !['normal', 'reverse'].includes(t.direction) ||
      !Array.isArray(item.keyframes)
    )
      continue;
    // Duplicate offsets and different effects can share a request.
    // Distinct offsets of a moving clock must survive projection.
    const projected = new Map();
    for (const frame of item.keyframes) {
      const offset = frame?.computedOffset;
      if (!nonnegative(offset) || offset > 1) continue;
      const ms = t.delay + t.duration * (t.direction === 'reverse' ? 1 - offset : offset);
      if (!nonnegative(ms)) continue;
      if (t.duration > 0 && projected.has(ms) && projected.get(ms) !== offset)
        throw new RangeError('Insufficient resolution for distinct keyframe offsets');
      projected.set(ms, offset);
      times.add(ms);
      if (times.size > 4096) throw new RangeError('Too many distinct keyframe times');
    }
  }
  return [...times].sort((a, b) => a - b);
}

function landmarks(times, clock) {
  if (!Array.isArray(times) || times.length > 4096)
    throw new RangeError('Expected at most 4096 keyframeTimesMs');
  const seeds = new Set(clock);
  const hints = new Set();
  for (let i = 0; i < times.length; i++) {
    const ms = times[i];
    if (!nonnegative(ms)) throw new RangeError('Expected finite nonnegative keyframeTimesMs');
    if (ms > clock[0] && ms < clock.at(-1) && !seeds.has(ms)) hints.add(ms);
  }
  return [...hints].sort((a, b) => a - b);
}

// Cap metadata at half the extra requests (rounded up). Spread a limited
// budget across the ordered hints so a long prefix cannot consume it all.
function selectLandmarks(sorted, clock, remaining) {
  const count = Math.min(sorted.length, Math.ceil(remaining / 2));
  if (count === sorted.length || !count) return sorted.slice(0, count);

  // A short excursion can have two stationary edges and a moving center.
  // Cover the middle event in each seed interval before revisiting its edges.
  const centers = new Set();
  let start = 0;
  for (let i = 1; i < clock.length; i++) {
    let end = start;
    while (end < sorted.length && sorted[end] < clock[i]) end++;
    if (end > start) centers.add(sorted[Math.floor((start + end) / 2)]);
    start = end;
  }
  const spread = (list, n) =>
    Array.from({ length: n }, (_, i) => list[Math.floor(((i + 0.5) * list.length) / n)]);
  if (centers.size >= count) return spread([...centers], count);
  const extra = spread(
    sorted.filter((ms) => !centers.has(ms)),
    count - centers.size,
  );
  return [...centers, ...extra].sort((a, b) => a - b);
}

// MotionSampling.priority in units of 2^-2148. Keep both products and the
// inclusive threshold exact, even if the represented gap is subnormal.
function envelope(left, right, rate) {
  const a = ticks(left.error) * scale;
  const b = ticks(right.error) * scale;
  const growth = rate * (ticks(right.ms) - ticks(left.ms));
  return { priority: a + b + growth, contradicted: a > b + growth || b > a + growth };
}

// Without an external growth bound, prioritize wide gaps, moving targets
// and residuals near the limit. Capped weights keep flat stretches in play.
function heuristic(left, right, limit) {
  const relative = (x) => (x === 0 ? 0 : Math.min(1, x / limit));
  const travel = Math.max(
    Math.abs(right.referencePx - left.referencePx),
    Math.abs(right.candidatePx - left.candidatePx),
  );
  const weight = 1 + 1.25 * relative(travel) + 4 * relative(Math.max(left.error, right.error));
  return (right.ms - left.ms) * (weight / 6.25);
}

// Equal readbacks can drift together. Recheck each requested certificate
// on the actual clock without letting it change the order of acquisition.
function supportsBound(gaps, readings, rate, threshold) {
  const times = new Map(readings.map(({ ms, readbackMs }) => [ms, readbackMs]));
  // Outside the readback span there is only one endpoint to bound
  // the error. The two-sided envelope would underestimate this tail.
  for (const [row, direction] of [[gaps[0].left, 1n], [gaps.at(-1).right, -1n]]) {
    const tail = direction * (ticks(times.get(row.ms)) - ticks(row.ms));
    if (tail > 0n && 2n * (ticks(row.error) * scale + rate * tail) > threshold) return false;
  }
  for (const { left, right, priority } of gaps) {
    const a = times.get(left.ms), b = times.get(right.ms);
    if (a === left.ms && b === right.ms) continue;
    const native = envelope({ ...left, ms: a }, { ...right, ms: b }, rate);
    if (native.contradicted || (priority <= threshold && native.priority > threshold)) return false;
  }
  return true;
}

const span = ({ left, right }) => [left.ms, right.ms];

/** Seek both targets to the same clock. A probe never replaces a planned sample. */
export async function probeMotion(options) {
  checkKeys(options, fields, 'probe');
  const { expectedTimesMs, maxSamples, maxErrorPx, maxErrorRatePxPerMs, measure } = options;
  const clock = seedClock(expectedTimesMs, maxSamples);
  const { keyframeTimesMs = [] } = options;
  const available = landmarks(keyframeTimesMs, clock);
  const hints = selectLandmarks(available, clock, maxSamples - clock.length);
  if (!nonnegative(maxErrorPx)) throw new RangeError('Expected a finite nonnegative maxErrorPx');
  if (maxErrorRatePxPerMs !== undefined && !nonnegative(maxErrorRatePxPerMs))
    throw new RangeError('Expected a finite nonnegative maxErrorRatePxPerMs');
  if (typeof measure !== 'function') throw new TypeError('Expected a measure function');

  const rate = maxErrorRatePxPerMs === undefined ? null : ticks(maxErrorRatePxPerMs);
  const threshold = 2n * ticks(maxErrorPx) * scale;
  const requestsMs = [];
  const reference = readbackLog(), candidate = readbackLog(), skewMs = [];
  let clockSupplied = false;
  let contradiction = null;
  async function read(ms) {
    const row = await measure(ms);
    checkKeys(row, observation, 'measurement');
    const { ms: actual, referencePx, candidatePx } = row;
    if (actual !== ms) throw new RangeError('Measurement clock differs from request at ' + ms + ' ms');
    if (!Number.isFinite(referencePx) || !Number.isFinite(candidatePx))
      throw new RangeError('Expected finite paired positions at ' + ms + ' ms');
    const error = Math.abs(referencePx - candidatePx);
    if (!Number.isFinite(error)) throw new RangeError('Nonfinite position difference at ' + ms + ' ms');
    const { resolutionMs, referenceReadbackMs, candidateReadbackMs } = row;
    reference.record(ms, referenceReadbackMs, resolutionMs);
    candidate.record(ms, candidateReadbackMs, resolutionMs);
    clockSupplied ||= resolutionMs !== undefined || referenceReadbackMs !== undefined || candidateReadbackMs !== undefined;
    if (referenceReadbackMs !== undefined && candidateReadbackMs !== undefined && referenceReadbackMs !== candidateReadbackMs)
      skewMs.push(ms);
    requestsMs.push(ms);
    return { ms, referencePx, candidatePx, error };
  }

  function interval(left, right) {
    const midpoint = left.ms + (right.ms - left.ms) / 2;
    const gap = {
      left,
      right,
      midpoint,
      weight: heuristic(left, right, maxErrorPx),
      priority: null,
    };
    if (rate !== null && !contradiction) {
      const bound = envelope(left, right, rate);
      if (bound.contradicted) contradiction = span(gap);
      gap.priority = bound.priority;
    }
    return gap;
  }

  // Preserve chronological order for deterministic ties and the final comparison.
  const gaps = [];
  const initial = [];
  for (const ms of [...clock, ...hints]) initial.push(await read(ms));
  initial.sort((a, b) => a.ms - b.ms);
  for (let i = 1; i < initial.length; i++) gaps.push(interval(initial[i - 1], initial[i]));

  let stopReason = 'sample-limit';
  while (requestsMs.length < maxSamples) {
    const bounded = rate !== null && !contradiction;
    const key = bounded ? 'priority' : 'weight';
    let best = -1;
    for (let i = 0; i < gaps.length; i++) {
      if (bounded && gaps[i].priority <= threshold) continue;
      const { left, right, midpoint } = gaps[i];
      if (left.ms < midpoint && midpoint < right.ms && (best < 0 || gaps[i][key] > gaps[best][key])) best = i;
    }
    if (best < 0) {
      stopReason =
        bounded && gaps.every((gap) => gap.priority <= threshold) ? 'conditional-bound' : 'resolution-limit';
      break;
    }
    const { left, right, midpoint } = gaps[best];
    const mid = await read(midpoint);
    gaps.splice(best, 1, interval(left, mid), interval(mid, right));
  }

  let bound = null;
  if (rate !== null) {
    bound = contradiction
      ? { status: 'contradicted', maxErrorRatePxPerMs, intervalMs: contradiction }
      : {
          status: 'conditional',
          maxErrorRatePxPerMs,
          unresolvedIntervals: gaps.filter((g) => g.priority > threshold).length,
          worstIntervalMs: span(gaps.reduce((a, b) => (b.priority > a.priority ? b : a))),
        };
  }
  const samples = [...gaps.map((g) => g.left), gaps.at(-1).right];
  const measured = new Set(requestsMs);
  const comparison = compareMotion(
    samples.map(({ ms, referencePx }) => ({ ms, px: referencePx })),
    samples.map(({ ms, candidatePx }) => ({ ms, px: candidatePx })),
  );
  const acquisition = { reference: reference.report(), candidate: candidate.report(), skewMs };
  // Preserve the request sequence, including the original stopping point.
  // A bound on simultaneous errors does not cover two different clocks.
  if (
    bound?.status === 'conditional' &&
    clockSupplied &&
    (skewMs.length || acquisition.reference.status !== 'separated' ||
      acquisition.candidate.status !== 'separated' ||
      !supportsBound(gaps, acquisition.reference.readings, rate, threshold))
  ) {
    bound = null;
    if (stopReason === 'conditional-bound') stopReason = 'unverified-clock';
  }
  return {
    acquisition,
    diagnosticOnly: true,
    acceptanceEligible: false,
    status: comparison.maxErrorPx > maxErrorPx ? 'over-budget' : 'no-miss-observed',
    maxErrorPx,
    maxSamples,
    stopReason,
    bound,
    comparison,
    seedTimesMs: clock,
    keyframeProbesMs: hints,
    unmeasuredKeyframesMs: available.filter((ms) => !measured.has(ms)),
    requestsMs,
    samples: samples.map(({ ms, referencePx, candidatePx }) => ({ ms, referencePx, candidatePx })),
  };
}
