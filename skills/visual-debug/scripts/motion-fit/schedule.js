import { frameGap, ticks } from './frame-gap.js';
export { ticks };

// A plan is provided independently of the observations. Every timestamp must
// occur exactly once and in order. Missing boundaries count as missing data.
export function matchSchedule(samples, expected, label, minimum = 2) {
  if (!Array.isArray(expected) || expected.length < minimum || expected.length > 4096)
    throw new TypeError(label + ' must be an array of ' + minimum + ' to 4096 timestamps');
  if (expected.length !== samples.length) throw new RangeError('Observed sample count differs from ' + label);
  // readTrack already requires finite, nonnegative, strictly ordered times.
  for (let i = 0; i < samples.length; i++) {
    if (samples[i].ms !== expected[i])
      throw new RangeError('Observed timestamp differs from ' + label + ' at index ' + i);
  }
}

export function checkGaps(samples, limit) {
  const gapAt = frameGap(samples, limit);
  for (let i = 1; i < samples.length; i++) {
    if (gapAt(i)) {
      const gap = samples[i].ms - samples[i - 1].ms;
      throw new RangeError('Observed sampling gap exceeds maxGapMs at index ' + i + ' (' + gap + ' ms)');
    }
  }
}

export function clockTolerance(ms) {
  return Math.max(1e-6, 16 * Number.EPSILON * ms);
}

export function midpoint(a, b) {
  const ms = a + (b - a) / 2;
  const tolerance = clockTolerance(ms);
  if (ms - a <= tolerance || b - ms <= tolerance)
    throw new RangeError('Insufficient resolution for an independent midpoint');
  return ms;
}

// MotionSchedule.scan. Both clocks are strictly increasing. Every consumed
// point must be strictly inside one training interval. Count the interval
// once, regardless of how many reserved observations it contains.
export function scanIntervals(training, observed) {
  if (observed[0].ms < training[0].ms || observed.at(-1).ms > training.at(-1).ms)
    throw new RangeError('Holdout samples must be inside the fitted window');
  const intervalCount = training.length - 1;
  let cursor = 0,
    coveredIntervals = 0,
    firstUncoveredMs = null;
  for (let i = 0; i < intervalCount; i++) {
    const left = training[i].ms,
      right = training[i + 1].ms;
    const start = cursor;
    while (cursor < observed.length && observed[cursor].ms <= right) {
      const ms = observed[cursor++].ms;
      const tolerance = clockTolerance(ms);
      if (ms - left <= tolerance || right - ms <= tolerance)
        throw new RangeError('Holdout timestamps must be disjoint from fit timestamps');
    }
    if (cursor !== start) coveredIntervals++;
    else firstUncoveredMs ??= [left, right];
  }
  return { coveredIntervals, intervalCount, firstUncoveredMs };
}

export function checkGapLimit(limit) {
  if (!Number.isFinite(limit) || limit <= 0)
    throw new RangeError('maxGapMs must be a finite positive number');
}

// Allocate diagnostic reads using only the existing clocks. Split each
// original interval into equal parts, giving the next read to the widest
// remaining spacing. This can divide a gap in thirds on a two-read budget.
export function gapProbes(requests, limit, spare) {
  const clock = [...requests].sort((a, b) => a - b);
  const intervals = [];
  for (let i = 1; i < clock.length; i++) {
    const a = clock[i - 1], b = clock[i];
    if (b - a > limit) intervals.push({ a, b, pieces: 1, width: b - a });
  }
  for (let i = 0; i < spare; i++) {
    let best;
    for (const gap of intervals) {
      if (gap.width <= limit || (best && gap.width <= best.width)) continue;
      if ((gap.b - gap.a) / (gap.pieces + 1) > clockTolerance(gap.b)) best = gap;
    }
    if (!best) break;
    best.width = (best.b - best.a) / ++best.pieces;
  }
  const times = [];
  for (const { a, b, pieces } of intervals) {
    let previous = a;
    for (let j = 1; j < pieces; j++) {
      const ms = a + (b - a) * (j / pieces);
      if (ms - previous <= clockTolerance(b) || b - ms <= clockTolerance(b)) continue;
      times.push(ms);
      previous = ms;
    }
  }
  // Equal mathematical subintervals may round in opposite directions.
  // Split any represented excess once more, within the original cap.
  if (times.length < spare) {
    const ordered = clock.concat(times).sort((a, b) => a - b);
    const budget = ticks(limit);
    for (let i = 1; i < ordered.length && times.length < spare; i++) {
      const a = ordered[i - 1], b = ordered[i];
      if (ticks(b) - ticks(a) <= budget) continue;
      const ms = a + (b - a) / 2;
      if (ms - a > clockTolerance(b) && b - ms > clockTolerance(b)) times.push(ms);
    }
  }
  return times;
}

// Measure coverage on the union of training and independent reads. Check
// the actual binary timestamps, including after rounding a subdivision.
export function gapCoverage(training, observed, maxGapMs) {
  checkGapLimit(maxGapMs);
  const times = [...training, ...observed].map((r) => r.ms).sort((a, b) => a - b);
  let widest = 0n, widestIntervalMs, overLimit = 0;
  const limit = ticks(maxGapMs);
  let previous = ticks(times[0]);
  for (let i = 1; i < times.length; i++) {
    const current = ticks(times[i]), span = current - previous;
    if (span > limit) overLimit++;
    if (span > widest) {
      widest = span;
      widestIntervalMs = [times[i - 1], times[i]];
    }
    previous = current;
  }
  const widestMs = widestIntervalMs[1] - widestIntervalMs[0];
  return { maxGapMs, widestMs, widestIntervalMs, overLimit };
}
