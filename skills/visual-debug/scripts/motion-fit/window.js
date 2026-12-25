import { contradictsCubic, fitCubic } from './cubic.js';
import { fitLinear, measureStops } from './linear.js';
import { refuse } from './samples.js';

// Work from validated observations only. Three equal observations provide
// some evidence of a hold, but pixel rounding can produce the same pattern.
function edge(rows, direction) {
  const bound = direction > 0 ? 0 : rows.length - 1;
  let i = bound;
  while (rows[i + direction]?.px === rows[bound].px) i += direction;
  if (Math.abs(i - bound) < 2) return [bound];
  return [i, i - direction];
}

// Bake the active cubic and its holds into one full-duration CSS easing.
// Sampling the Bezier parameter keeps knots close at steep time gradients.
function bake(rows, startMs, endMs, cubic, limit) {
  const first = rows[0],
    last = rows.at(-1);
  const span = last.px - first.px;
  const [x1, y1, x2, y2] = cubic.points;
  const curve = [{ ms: startMs, px: first.px }];
  const count = 128;
  for (let i = 1; i < count; i++) {
    const u = i / count;
    const coord = (a, b) => 3 * u * (1 - u) * ((1 - u) * a + u * b) + u ** 3;
    curve.push({
      ms: startMs + coord(x1, x2) * cubic.durationMs,
      px: first.px + coord(y1, y2) * span,
    });
  }
  curve.push({ ms: endMs, px: last.px });
  if (startMs > first.ms) curve.unshift(first);
  if (endMs < last.ms) curve.push(last);
  const reduced = fitLinear(curve, { maxErrorPx: Math.min(0.025, limit / 8) });
  if (reduced.status === 'insufficient') return null;

  // Validate the serialized whole clip against every original observation.
  const { stops, css } = reduced;
  const { violations, maxErrorPx, rmsePx } = measureStops(rows, stops, limit);
  return violations.length ? null : { css, stops, rmsePx, maxErrorPx };
}

// For CSS time x(u), x(u)/u^3 = 1 + 3*x2*r + 3*x1*r^2, r=(1-u)/u.
// This is nonincreasing, so doubling elapsed time multiplies u by at
// least cbrt(2) > 5/4. For four such parameters each factor of a
// Lagrange weight at zero is at most 5. If y minus the plateau is
// within e at all four, its endpoint magnitude cannot exceed 4*5^3*e.
// Reversing time gives the same bound at the other endpoint.
export function flatWindowConflict(rows, starts, ends, tolerance) {
  if (!(ends[0] - starts[0] >= 5) || !(tolerance >= 0)) return false;
  const left = rows[starts.at(-1)], right = rows[ends.at(-1)];
  const duration = right?.ms - left?.ms;
  if (!(duration > 0) || !Number.isFinite(duration)) return false;
  const scale = Math.max(1, Math.abs(left.px), Math.abs(right.px));
  for (const step of [1, -1]) {
    const origin = step > 0 ? left : right;
    const start = step > 0 ? starts[0] : ends[0];
    const end = step > 0 ? ends[0] : starts[0];
    // Only use shared interior readings. Measuring from the farthest
    // endpoint keeps doubling valid for every subframe boundary.
    let level, last, count;
    for (let i = start + step; i !== end; i += step) {
      const { ms, px } = rows[i];
      const elapsed = step * (ms - origin.ms);
      if (px !== level) {
        level = px;
        last = elapsed;
        count = 1;
      } else if (elapsed > 2 * last + duration * 1e-7) {
        last = elapsed;
        if (++count !== 4) continue;
        // Leave slack for time inversion and position arithmetic.
        const slack = 1e-7 * Math.max(scale, Math.abs(level));
        const distance = Math.abs(level - origin.px);
        if (Number.isFinite(distance) && distance > 500 * (tolerance + slack)) return true;
      }
    }
  }
  return false;
}

// A fold uses only the selected prediction. Require a contradiction
// inside every possible active window, including the full track. The
// larger of the two limits also excludes a linear-equivalent cubic.
export function rejectFoldCubic(rows, maxErrorPx) {
  const start = edge(rows, 1)[0] + 1, end = edge(rows, -1)[0] - 1;
  const noise = 0.0001 * Math.abs(rows.at(-1).px - rows[0].px);
  const limit = Math.max(noise, maxErrorPx);
  return contradictsCubic(rows, start, end, limit) &&
    contradictsCubic(rows, 0, rows.length - 1, limit);
}

// Internal fallback. Never alter the original time base, including for
// rejected fits. Estimates are bounded by measured frames, not a clock shift.
export function fitWindow(rows, cubic, pixelStep, maxErrorPx) {
  if (cubic.status === 'insufficient' || !cubic.reasons.includes('large-residual')) {
    return refuse('no-window-evidence');
  }
  const starts = edge(rows, 1),
    ends = edge(rows, -1);
  if (starts.length === 1 && ends.length === 1) return refuse('no-edge-hold');
  const limit = Math.min(maxErrorPx, 0.5 + pixelStep / 2);
  // These interior observations occur in every candidate window, including
  // all subframe searches. Use the same peak cap as the large-residual gate.
  const noise = Math.max(1.5 * pixelStep, 0.0001 * Math.abs(rows.at(-1).px - rows[0].px));
  if (contradictsCubic(rows, starts[0] + 1, ends[0] - 1, Math.min(limit, noise))) return refuse('no-supported-window');
  if (flatWindowConflict(rows, starts, ends, Math.min(limit, noise))) return refuse('no-supported-window');
  let best = null;
  function estimate(start, end, lead = 0, tail = 0) {
    const subframe = lead !== 0 || tail !== 0;
    if (end - start < (subframe ? 9 : 7)) return null;
    const segment = rows.slice(start, end + 1);
    // Only the model boundaries vary. Original observations are immutable.
    const startMs = rows[start].ms + lead * (rows[start + 1].ms - rows[start].ms);
    const endMs = rows[end].ms - tail * (rows[end].ms - rows[end - 1].ms);
    segment[0] = { ms: startMs, px: rows[0].px };
    segment[segment.length - 1] = { ms: endMs, px: rows.at(-1).px };
    const fit = fitCubic(segment, { pixelStep });
    return fit.status === 'insufficient' ? null : { fit, startMs, endMs, subframe };
  }
  function attempt(start, end, lead = 0, tail = 0, estimated) {
    const model = estimated ?? estimate(start, end, lead, tail);
    if (!model) return;
    const { fit, startMs, endMs, subframe } = model;
    if (fit.status === 'insufficient' || fit.maxErrorPx > limit || fit.reasons.includes('large-residual'))
      return;
    const baked = bake(rows, startMs, endMs, fit, limit);
    if (!baked || baked.rmsePx >= cubic.rmsePx * 0.75) return;
    if (best && best.rmsePx <= baked.rmsePx + pixelStep * 0.01) return;
    best = {
      status: 'ambiguous',
      ...baked,
      active: { css: fit.css, points: fit.points, durationMs: fit.durationMs },
      startMs,
      endMs,
      subframe,
      delayMs: startMs - rows[0].ms,
      endDelayMs: rows.at(-1).ms - endMs,
      reasons: ['estimated-window', ...fit.reasons],
    };
  }
  for (const start of starts) for (const end of ends) attempt(start, end);
  // A change can begin inside a sampling interval. Only try subframes
  // after the observed boundaries fail, and bound work on large inputs.
  if (!best && ends[0] - starts[0] <= 128) {
    const offsets = (indices) => (indices.length === 1 ? [0] : [0, 0.25, 0.5, 0.75]);
    for (const lead of offsets(starts))
      for (const tail of offsets(ends)) {
        if (lead || tail) attempt(starts[0], ends[0], lead, tail);
      }
  }
  // A one-sided hold can end between the quarter-frame probes. Refine its
  // original observed bracket using training residuals only. Restrict the
  // additional work to dense, unquantized tracks and retain all final gates.
  if (
    !best &&
    pixelStep === 0 &&
    rows.length >= 18 &&
    rows.length <= 129 &&
    starts.length > 1 !== ends.length > 1
  ) {
    const leading = starts.length > 1;
    const start = starts[0],
      end = ends[0];
    const evaluate = (fraction) => estimate(start, end, leading ? fraction : 0, leading ? 0 : fraction);
    const loss = (model) => model?.fit.rmsePx ?? Infinity;
    const ratio = (Math.sqrt(5) - 1) / 2;
    let left = 0,
      right = 1 - 1e-6;
    let x = right - ratio * (right - left),
      y = left + ratio * (right - left);
    let a = evaluate(x),
      b = evaluate(y);
    for (let i = 0; i < 22; i++) {
      if (loss(a) <= loss(b)) {
        right = y;
        y = x;
        b = a;
        x = right - ratio * (right - left);
        a = evaluate(x);
      } else {
        left = x;
        x = y;
        a = b;
        y = left + ratio * (right - left);
        b = evaluate(y);
      }
    }
    const fraction = loss(a) <= loss(b) ? x : y;
    attempt(start, end, leading ? fraction : 0, leading ? 0 : fraction, loss(a) <= loss(b) ? a : b);
  }
  return best ?? refuse('no-supported-window');
}
