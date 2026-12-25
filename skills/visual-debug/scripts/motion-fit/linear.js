import { sampleRange, refuse } from './samples.js';

// CSS linear() approximation of one complete observed scalar displacement.
// The error limit applies to supplied samples. Motion between them is unknown.

function interpolate(x, x0, y0, x1, y1) {
  const fraction = (x - x0) / (x1 - x0);
  return y0 * (1 - fraction) + y1 * fraction;
}

/** Reduce time-stamped pixel samples to explicit CSS linear() stops. */
export function fitLinear(rows, { maxErrorPx = 0.5 } = {}) {
  return reduce(rows, maxErrorPx, 0);
}

// A ramp with two holds needs only four stops. Look for a slower
// entrance and exit and extra stops on both halves of the movement.
function hasHeldBend(rows, stops, limit) {
  const first = rows[0],
    last = rows.at(-1);
  if (stops.length < 6 || rows[1].px !== first.px || rows.at(-2).px !== last.px) return false;
  const left = rows.findIndex((r) => r.px !== first.px) - 1;
  const right = rows.findLastIndex((r) => r.px !== last.px) + 1;
  const speed = (i, j) => Math.abs((rows[j].px - rows[i].px) / (rows[j].ms - rows[i].ms));
  return (
    Math.abs(rows[left + 1].px - first.px) < limit &&
    Math.abs(rows[right - 1].px - last.px) < limit &&
    speed(left, left + 1) < speed(left, right) &&
    speed(right - 1, right) < speed(left, right) &&
    stops.some(([, value]) => value > 0 && value < 0.5) &&
    stops.some(([, value]) => value > 0.5 && value < 1)
  );
}

// Use this only for a complete movement selected for linear() playback.
// Windowed curves and synthetic samples already have their own error allocation.
export function refineArc(rows, linear, limit, reversalLeg = false) {
  if (linear.stops.length <= 2 || linear.maxErrorPx <= limit / 2) return linear;
  const first = rows[0],
    last = rows.at(-1),
    span = last.px - first.px;
  // A reversing leg can cross its chord, so the one-sided margin below
  // cannot describe it. Keep the original reduction and split only
  // where neighboring residuals support a common interior peak.
  const turns =
    rows[1].px === first.px &&
    rows.at(-2).px === last.px &&
    rows.some((r, i) => i && Math.sign(span) * (r.px - rows[i - 1].px) < 0);
  if (turns || reversalLeg)
    return preferReduction(linear, reduce(rows, limit, 0, false, turns ? 'oscillation' : 'smooth'));
  const heldBend = hasHeldBend(rows, linear.stops, limit);
  let side = 0,
    crossesChord = false;
  for (let i = 1; i < rows.length; i++) {
    const { ms, px } = rows[i];
    const delta = px - rows[i - 1].px;
    if (Math.sign(span) * delta < 0) return linear;
    if (heldBend) {
      // Do not use a compressed chord to bridge an under-sampled bend.
      // Every interior value must also agree with its immediate neighbors.
      if (i < rows.length - 1) {
        const a = rows[i - 1],
          b = rows[i + 1];
        if (Math.abs(interpolate(ms, a.ms, a.px, b.ms, b.px) - px) > limit) return linear;
      }
      continue;
    }
    // A change beside a plateau may be a jump.
    if (
      Math.abs(delta) > limit &&
      (rows[i - 2]?.px === rows[i - 1].px || rows[i + 1]?.px === px)
    )
      return linear;
    const residual = px - interpolate(ms, first.ms, first.px, last.ms, last.px);
    if (!side) side = Math.sign(residual);
    if (side * residual < 0) crossesChord = true;
  }
  // Opposite residuals can cancel in a mean. Use the local peak
  // instead, after checking the entire track for jumps and reversals.
  if (crossesChord) return preferReduction(linear, reduce(rows, limit, 0, false, 'smooth'));
  return preferReduction(linear, reduce(rows, limit, side, heldBend));
}

function preferReduction(linear, candidate) {
  return candidate.status === 'approximation' &&
    candidate.maxErrorPx <= linear.maxErrorPx &&
    candidate.rmsePx <= linear.rmsePx
    ? candidate
    : linear;
}

// Estimate the peak of the signed residual on an irregular clock. A
// predicted excursion requests a measured stop, never a synthetic one.
function residualPeak(rows, left, right, i, smooth) {
  const a = rows[i - 1],
    b = rows[i],
    c = rows[i + 1];
  const error = ({ ms, px }) =>
    px - interpolate(ms, rows[left].ms, rows[left].px, rows[right].ms, rows[right].px);
  const leftError = error(a),
    y = error(b),
    rightError = error(c);
  // Two interior residuals can straddle a peak. A cubic through
  // both zero endpoints has the form t*(1-t)*(a+b*t). Interpolate
  // its linear factor inside the observed pair, never extrapolate.
  if (smooth && right - left === 3) {
    const start = rows[left].ms,
      duration = rows[right].ms - start;
    const u = (rows[left + 1].ms - start) / duration,
      v = (rows[left + 2].ms - start) / duration;
    const x = error(rows[left + 1]),
      z = error(rows[left + 2]);
    if (u > 0 && u < 0.5 && v > 0.5 && v < 1 && x * z > 0) {
      const a = x / (u * (1 - u)),
        b = z / (v * (1 - v));
      const mid = interpolate(0.5, u, a, v, b);
      if (Number.isFinite(mid)) {
        // With s = t - 1/2 the residual is (1/4 - s²)(mid + slope*s).
        // Solve for the stationary point on the same lobe as the midpoint.
        // Use the rationalized root to avoid cancellation near symmetry.
        const slope = (b - a) / (v - u);
        const root = Math.hypot(mid, Math.sqrt(0.75) * slope);
        const s = slope / (4 * (mid + Math.sign(mid) * root));
        if (u < 0.5 + s && 0.5 + s < v)
          return Math.max(Math.abs(mid) / 4, Math.abs((0.25 - s * s) * (mid + slope * s)));
        return Math.abs(mid) / 4;
      }
    }
  }
  // A reversal across the chord or an endpoint alone gives too
  // little evidence for a smooth interior extremum.
  if (!(leftError * y > 0 && rightError * y > 0)) return 0;
  // An extra stop on one side can amplify an opposite residual on
  // the same chord, particularly near a change of slope.
  if (smooth) {
    for (let j = left + 1; j < right; j++) {
      if (y * error(rows[j]) < 0) return 0;
    }
  }
  const before = (y - leftError) / (b.ms - a.ms);
  const after = (rightError - y) / (c.ms - b.ms);
  if (!(before * after < 0)) return 0;
  // The second divided difference is the quadratic coefficient.
  const curvature = (after - before) / (c.ms - a.ms);
  const offset = -((b.ms - a.ms) + before / curvature) / 2;
  if (!(a.ms < b.ms + offset && b.ms + offset < c.ms)) return 0;
  return Math.abs(y - curvature * offset * offset);
}

function reduce(rows, maxErrorPx, side, heldBend = false, peakMode) {
  if (typeof maxErrorPx !== 'number' || !Number.isFinite(maxErrorPx) || maxErrorPx < 0)
    return refuse('invalid-error-limit');
  const range = sampleRange(rows, 2);
  if (range.status) return range;
  const { first, last, duration, span } = range;

  // Materialize exactly what CSS will parse, including the percent round trip.
  // Keep full Number precision to avoid introducing a fixed rounding tolerance.
  const knots = rows.map((row, i) => {
    const time = i === 0 ? 0 : i === rows.length - 1 ? 1 : (row.ms - first.ms) / duration;
    const value = i === 0 ? 0 : i === rows.length - 1 ? 1 : (row.px - first.px) / span;
    const percent = String(time * 100);
    return { time: Number(percent) / 100, value: Number(String(value)), percent };
  });
  if (
    knots.some(
      (k, i) =>
        !Number.isFinite(k.value) || !Number.isFinite(k.time) || (i && k.time <= knots[i - 1].time),
    )
  )
    return refuse('serialization-resolution');

  // Iterative Ramer-Douglas-Peucker uses vertical error at the measured times.
  // A perpendicular line distance would give the wrong pixel-error contract.
  const selected = new Set([0, rows.length - 1]);
  const pending = [[0, rows.length - 1]];
  while (pending.length) {
    const [left, right] = pending.pop();
    let peak = 0,
      bias = 0,
      split = -1;
    for (let i = left + 1; i < right; i++) {
      const expected = interpolate(
        rows[i].ms,
        rows[left].ms,
        rows[left].px,
        rows[right].ms,
        rows[right].px,
      );
      const error = Math.abs(expected - rows[i].px);
      if (side || heldBend) bias += (rows[i].px - expected) / (right - left - 1);
      if (error > peak) {
        peak = error;
        split = i;
      }
    }
    // A bend between holds can cross its chord. Allow either sign of
    // bias inside the movement when more than one sample supports it.
    const inside = heldBend && left > 0 && right < rows.length - 1 && right - left > 2;
    const margin = inside ? Math.abs(bias) : Math.max(0, side * bias);
    if (
      split !== -1 &&
      (peak + margin > maxErrorPx ||
        (peakMode && residualPeak(rows, left, right, split, peakMode === 'smooth') > maxErrorPx))
    ) {
      selected.add(split);
      pending.push([left, split], [split, right]);
    }
  }

  // Normalization and decimal serialization can change the reduction's error.
  // Add every violating observation and recheck the serialized result itself.
  for (let pass = 0; pass <= rows.length; pass++) {
    const indices = [...selected].sort((a, b) => a - b);
    const stops = indices.map((i) => [knots[i].time, knots[i].value]);
    const {
      violations,
      maxErrorPx: peak,
      rmsePx: rootMeanSquare,
    } = measureStops(rows, stops, maxErrorPx);
    if (!violations.length) {
      const css =
        'linear(' + indices.map((i) => `${knots[i].value} ${knots[i].percent}%`).join(', ') + ')';
      return { status: 'approximation', css, stops, maxErrorPx: peak, rmsePx: rootMeanSquare };
    }
    const size = selected.size;
    for (const i of violations) selected.add(i);
    if (selected.size === size) return refuse('serialization-resolution');
  }
  return refuse('serialization-resolution');
}

// Recheck the exact normalized stops exported to CSS. The original timestamps
// and endpoints stay authoritative even if the candidate used a shorter window.
export function measureStops(rows, stops, limit) {
  const first = rows[0],
    last = rows.at(-1);
  const span = last.px - first.px,
    duration = last.ms - first.ms;
  const violations = [];
  let segment = 1,
    peak = 0,
    rmse = 0;
  for (const [i, { ms, px }] of rows.entries()) {
    const t = (ms - first.ms) / duration;
    while (segment < stops.length - 1 && t > stops[segment][0]) segment++;
    const [a, from] = stops[segment - 1],
      [b, to] = stops[segment];
    const error = Math.abs(first.px + interpolate(t, a, from, b, to) * span - px);
    if (!Number.isFinite(error) || error > limit) violations.push(i);
    peak = Math.max(peak, error);
    rmse = Math.hypot(rmse, error / Math.sqrt(rows.length));
  }
  return { violations, maxErrorPx: peak, rmsePx: rmse };
}

// The two adjacent observations can already be explicit linear() stops.
// If refitting the entire movement loses precision, preserve those stops
// and insert just the intersection in their unobserved interval.
export function insertCorner(rows, part, joined, maxErrorPx) {
  const { startMs, durationMs, fromPx, toPx, linear } = part;
  const { startMs: ms, fromPx: px } = joined.parts[1];
  const i = joined.ranges[1].startIndex;
  const percent = (t) => ((t - startMs) / durationMs) * 100;
  const left = percent(rows[i - 1].ms) / 100;
  const right = percent(rows[i].ms) / 100;
  const j = linear.stops.findIndex(([t]) => t === right);
  const time = percent(ms) / 100,
    value = (px - fromPx) / (toPx - fromPx);
  if (j < 1 || linear.stops[j - 1][0] !== left || !(left < time && time < right) || !Number.isFinite(value))
    return;
  const stops = linear.stops.slice();
  stops.splice(j, 0, [time, value]);
  if (stops.some(([t]) => (t * 100) / 100 !== t)) return;
  const score = measureStops(rows, stops, maxErrorPx);
  if (score.violations.length || score.maxErrorPx > linear.maxErrorPx || score.rmsePx > linear.rmsePx) return;
  const css = 'linear(' + stops.map(([t, y]) => `${y} ${t * 100}%`).join(', ') + ')';
  return { ...part, linear: { ...linear, stops, css, maxErrorPx: score.maxErrorPx, rmsePx: score.rmsePx } };
}
