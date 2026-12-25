import { sampleRange, refuse } from './samples.js';

// A monotone CSS time coordinate can have a zero derivative. Keep a
// bracket even during Newton steps, then bisect flat or divergent cases.
function parameter(x, a, b) {
  const c1 = 3 * a,
    c2 = 3 * b - 6 * a,
    c3 = 1 - c1 - c2;
  return invert(x, c1, c2, c3);
}

function invert(x, c1, c2, c3) {
  let lo = 0,
    hi = 1,
    t = x;
  for (let i = 0; i < 48; i++) {
    const diff = ((c3 * t + c2) * t + c1) * t - x;
    if (diff === 0 || hi - lo < 1e-12) break;
    if (diff > 0) hi = t;
    else lo = t;
    const slope = (3 * c3 * t + 2 * c2) * t + c1;
    const delta = diff / slope;
    if (slope > 1e-8 && Math.abs(delta) < 1e-12) break;
    const next = t - delta;
    t = i < 8 && slope > 1e-8 && next > lo && next < hi ? next : (lo + hi) * 0.5;
  }
  return t;
}

export function sampleCubic(x, points) {
  if (
    !Number.isFinite(x) ||
    x < 0 ||
    x > 1 ||
    !Array.isArray(points) ||
    points.length !== 4 ||
    ![...points].every(Number.isFinite) ||
    points[0] < 0 ||
    points[0] > 1 ||
    points[2] < 0 ||
    points[2] > 1
  ) {
    throw new RangeError('Expected a normalized time and four valid CSS control coordinates');
  }
  const [x1, y1, x2, y2] = points;
  if (x === 0 || x === 1) return x;
  const u = parameter(x, x1, x2);
  return 3 * u * (1 - u) * ((1 - u) * y1 + u * y2) + u ** 3;
}

// x coordinates determine the time mapping. For fixed x, solve the two
// y coordinates by least squares. All residuals are in input pixels.
export function fitCubic(rows, { pixelStep = 0 } = {}) {
  return solveCubic(rows, pixelStep, 8);
}

// A short leg bounded by neighboring segments has five interior readings
// for four controls. Require every four-point refit to predict the fifth.
// These fits never change the public single-curve sample minimum.
export function fitShortLeg(rows, maxErrorPx) {
  if (rows.length !== 7) return;
  const first = rows[0],
    last = rows.at(-1);
  const span = last.px - first.px,
    duration = last.ms - first.ms;
  const tolerance = Math.min(0.002, maxErrorPx / 8);
  if (
    Math.abs(span) < 1 ||
    !tolerance ||
    rows.slice(1).some((r, i) => (r.px - rows[i].px) * span <= 0 || r.ms - rows[i].ms > duration / 3)
  )
    return;
  const fit = solveCubic(rows, 0, 7);
  if (fit.status !== 'approximation' || fit.maxErrorPx > tolerance || fit.points.some((v) => v < 0 || v > 1))
    return;
  for (let i = 1; i < rows.length - 1; i++) {
    const check = solveCubic(
      rows.filter((_, j) => j !== i),
      0,
      6,
    );
    if (check.status === 'insufficient' || check.maxErrorPx > tolerance) return;
    const predicted = first.px + span * sampleCubic((rows[i].ms - first.ms) / duration, check.points);
    if (Math.abs(predicted - rows[i].px) > tolerance) return;
  }
  return { ...fit, status: 'ambiguous', reasons: ['sparse-leg'] };
}

// A stable three-way sort preserves the search path even when losses tie.
// Only swap adjacent, strictly out-of-order vertices.
function orderTriangle(t) {
  if (t[0].rmsePx > t[1].rmsePx) swap(t, 0);
  if (t[1].rmsePx > t[2].rmsePx) {
    swap(t, 1);
    if (t[0].rmsePx > t[1].rmsePx) swap(t, 0);
  }
}

function swap(t, i) {
  const v = t[i];
  t[i] = t[i + 1];
  t[i + 1] = v;
}

function solveCubic(rows, pixelStep, minimum) {
  if (!Number.isFinite(pixelStep) || pixelStep < 0) return refuse('invalid-pixel-step');
  const range = sampleRange(rows, minimum, pixelStep);
  if (range.status) return range;
  const { first, last, duration, span } = range;

  const n = rows.length - 2;
  const times = new Array(n), positions = new Array(n);
  for (let i = 0; i < n; i++) {
    const row = rows[i + 1];
    const t = (row.ms - first.ms) / duration, y = (row.px - first.px) / span;
    if (!Number.isFinite(y) || !(t > 0 && t < 1) || (i > 0 && t <= times[i - 1]))
      return refuse('unstable-fit');
    times[i] = t;
    positions[i] = y;
  }
  // All search candidates share this buffer. A fit retains only its four
  // controls and loss, avoiding per-sample allocations in the inner loop.
  const basis = new Float64Array(3 * n);
  // Clamping a simplex to the unit square can revisit the same edge
  // many times. Reuse only exact pairs within this one least-squares fit.
  const edges = [new Map(), new Map(), new Map(), new Map()];
  function solve(x1, x2) {
    const vertical = x1 === 0 || x1 === 1;
    if (!vertical && x2 !== 0 && x2 !== 1) return evaluate(x1, x2);
    const edge = edges[vertical ? x1 : 2 + x2];
    const key = vertical ? x2 : x1;
    const cached = edge.get(key);
    if (cached !== undefined) return cached;
    const result = evaluate(x1, x2);
    edge.set(key, result);
    return result;
  }
  function evaluate(x1, x2) {
    const c1 = 3 * x1,
      c2 = 3 * x2 - 6 * x1,
      c3 = 1 - c1 - c2;
    let aa = 0,
      ab = 0,
      bb = 0,
      ac = 0,
      bc = 0;
    for (let i = 0; i < n; i++) {
      const x = times[i],
        y = positions[i];
      const u = invert(x, c1, c2, c3);
      const a = 3 * (1 - u) ** 2 * u,
        b = 3 * (1 - u) * u ** 2,
        c = y - u ** 3;
      aa += a * a;
      ab += a * b;
      bb += b * b;
      ac += a * c;
      bc += b * c;
      basis[3 * i] = a;
      basis[3 * i + 1] = b;
      basis[3 * i + 2] = c;
    }
    const det = aa * bb - ab * ab;
    if (det < 1e-12) return null;
    const y1 = (bb * ac - ab * bc) / det,
      y2 = (aa * bc - ab * ac) / det;
    let error = 0;
    for (let i = 0; i < basis.length; i += 3) {
      const a = basis[i],
        b = basis[i + 1],
        c = basis[i + 2];
      const residual = Math.abs((a * y1 + b * y2 - c) * span);
      error += residual ** 2;
    }
    if (!Number.isFinite(error)) return null;
    return { points: [x1, y1, x2, y2], rmsePx: Math.sqrt(error / rows.length) };
  }
  const grid = [];
  for (let i = 0; i <= 10; i++)
    for (let j = 0; j <= 10; j++) {
      const v = solve(i / 10, j / 10);
      if (v) grid.push(v);
    }
  if (!grid.length) return refuse('unstable-fit');
  const ordered = (a, b) => a.rmsePx - b.rmsePx;
  // Bounded Nelder-Mead in two dimensions, with spatially distinct starts.
  // Optimize the pair together to follow narrow valleys in the loss.
  const starts = [];
  for (const trial of grid.sort(ordered)) {
    if (starts.every((s) => Math.hypot(s.points[0] - trial.points[0], s.points[2] - trial.points[2]) > 0.11))
      starts.push(trial);
    if (starts.length === 5) break;
  }
  function project(cx, cy, last, k) {
    const x = cx + k * (cx - last[0]);
    const y = cy + k * (cy - last[2]);
    return solve(Math.min(1, Math.max(0, x)), Math.min(1, Math.max(0, y)));
  }
  const solutions = starts
    .map((start) => {
      const [a, , b] = start.points;
      const triangle = [
        start,
        solve(a + (a < 0.5 ? 0.04 : -0.04), b),
        solve(a, b + (b < 0.5 ? 0.04 : -0.04)),
      ];
      if (!triangle[1] || !triangle[2]) return start;
      for (let i = 0; i < 100; i++) {
        orderTriangle(triangle);
        const [best, mid, last] = triangle;
        if (best.rmsePx < 1e-9 || last.rmsePx - best.rmsePx < 1e-11) break;
        const cx = (best.points[0] + mid.points[0]) / 2,
          cy = (best.points[2] + mid.points[2]) / 2;
        const reflected = project(cx, cy, last.points, 1);
        if (reflected && reflected.rmsePx < best.rmsePx) {
          const expanded = project(cx, cy, last.points, 2);
          triangle[2] = expanded && expanded.rmsePx < reflected.rmsePx ? expanded : reflected;
        } else if (reflected && reflected.rmsePx < mid.rmsePx) {
          triangle[2] = reflected;
        } else {
          const contracted = project(cx, cy, last.points, reflected && reflected.rmsePx < last.rmsePx ? 0.5 : -0.5);
          if (contracted && contracted.rmsePx < Math.min(last.rmsePx, reflected?.rmsePx ?? Infinity)) {
            triangle[2] = contracted;
          } else {
            for (let j = 1; j <= 2; j++) {
              const p = triangle[j].points;
              triangle[j] = solve((p[0] + best.points[0]) / 2, (p[2] + best.points[2]) / 2) || triangle[j];
            }
          }
        }
      }
      orderTriangle(triangle);
      return triangle[0];
    })
    .sort(ordered);
  // Report errors for the exported coordinates, including serialization.
  const points = solutions[0].points.map((v) => Number(v.toFixed(8)));
  const residuals = times.map((t, i) =>
    Math.abs(first.px + sampleCubic(t, points) * span - rows[i + 1].px),
  );
  const best = {
    points,
    rmsePx: Math.hypot(...residuals) / Math.sqrt(rows.length),
    maxErrorPx: Math.max(...residuals),
  };
  if (!Number.isFinite(best.rmsePx)) return refuse('unstable-fit');
  const reasons = [];
  const noise = Math.max(pixelStep / 2, 0.0001 * Math.abs(span));
  if (best.maxErrorPx > Math.max(1.5 * pixelStep, 0.0001 * Math.abs(span))) reasons.push('large-residual');
  if (times.every((x, i) => Math.abs(x - positions[i]) * Math.abs(span) <= noise)) reasons.push('linear-equivalent');
  // An idle lead-in or tail can look like an extreme easing. Keep the
  // original clock and surface the ambiguity rather than trimming the clip.
  if (
    positions.slice(0, 2).every((y) => Math.abs(y * span) <= noise) ||
    positions.slice(-2).every((y) => Math.abs((1 - y) * span) <= noise)
  )
    reasons.push('possible-edge-hold');
  const competing = [...solutions, ...grid].some(
    (c) => c.rmsePx <= best.rmsePx + noise && c.points.some((v, i) => Math.abs(v - best.points[i]) > 0.1),
  );
  if (competing) reasons.push('competing-controls');
  const roundingSensitivityPx = sensitivity(times, best.points, pixelStep);
  if (roundingSensitivityPx === null) reasons.push('ill-conditioned');
  else if (roundingSensitivityPx > 1) reasons.push('rounding-sensitive');
  return {
    ...best,
    roundingSensitivityPx,
    status: reasons.length ? 'ambiguous' : 'approximation',
    reasons,
    durationMs: duration,
    css: 'cubic-bezier(' + points.join(', ') + ')',
  };
}

// Estimate how rounding of measured interior samples could affect unseen
// positions. Linearize the fitted curve at fixed times and project bounded
// input errors through the least-squares solution. This is a local estimate,
// not a statistical confidence interval or a guaranteed error bound.
function sensitivity(times, points, pixelStep) {
  if (!pixelStep) return 0;
  const [x1, y1, x2, y2] = points;
  function jacobian(x) {
    const u = parameter(x, x1, x2),
      s = 1 - u;
    const a = 3 * s * s * u,
      b = 3 * s * u * u;
    const slope = (p, q) => s * s * p + 2 * u * s * (q - p) + u * u * (1 - q);
    const dx = slope(x1, x2);
    if (dx < 1e-8) return null;
    const ratio = slope(y1, y2) / dx;
    return [-a * ratio, a, -b * ratio, b];
  }
  const rows = times.map(jacobian);
  if (rows.some((r) => !r)) return null;
  const dot = (r, t) => r.reduce((v, w, j) => v + w * t[j], 0);
  const indices = [0, 1, 2, 3];
  const matrix = indices.map((i) => [
    ...indices.map((j) => rows.reduce((v, r) => v + r[i] * r[j], 0)),
    ...indices.map((j) => +(j === i)),
  ]);
  for (const i of indices) {
    let pivot = i;
    for (let j = i + 1; j < 4; j++) if (Math.abs(matrix[j][i]) > Math.abs(matrix[pivot][i])) pivot = j;
    [matrix[i], matrix[pivot]] = [matrix[pivot], matrix[i]];
    const divisor = matrix[i][i];
    if (!Number.isFinite(divisor) || Math.abs(divisor) < 1e-9) return null;
    matrix[i] = matrix[i].map((v) => v / divisor);
    for (const j of indices)
      if (j !== i) {
        const scale = matrix[j][i];
        matrix[j] = matrix[j].map((v, k) => v - scale * matrix[i][k]);
      }
  }
  const inverse = matrix.map((row) => row.slice(4));
  let peak = 0;
  for (let i = 1; i < 128; i++) {
    const j = jacobian(i / 128);
    if (!j) return null;
    const projected = inverse.map((row) => dot(row, j));
    const norm = rows.reduce((v, r) => v + Math.abs(dot(r, projected)), 0);
    peak = Math.max(peak, (norm * pixelStep) / 2);
  }
  return Number.isFinite(peak) ? peak : null;
}

// Any projection y(u) - slope * x(u) of a parametric cubic is still
// cubic. Four alternating increases/decreases would force three derivative
// roots. Only count changes larger than the joint error of both endpoints.
// This is a rejection test only. Failing to find a witness proves nothing.
export function contradictsCubic(rows, start, end, tolerance) {
  if (end - start < 4) return false;
  let low = Infinity,
    high = -Infinity;
  for (let i = start; i <= end; i++) {
    low = Math.min(low, rows[i].px);
    high = Math.max(high, rows[i].px);
  }
  const span = high - low,
    origin = rows[start].ms,
    duration = rows[end].ms - origin;
  if (!Number.isFinite(span) || !span || !(duration > 0)) return false;
  const threshold = 2 * tolerance + 1e-8 * Math.max(1, span, Math.abs(low), Math.abs(high));
  for (const factor of [0, 1, -1, 0.5, -0.5, 2, -2, 4, -4]) {
    let extreme = rows[start].px,
      direction = 0,
      turns = 0;
    for (let i = start + 1; i <= end; i++) {
      const value = rows[i].px - factor * span * ((rows[i].ms - origin) / duration);
      if (!Number.isFinite(value)) return false;
      const delta = value - extreme;
      if (direction * delta > 0) extreme = value;
      else if (Math.abs(delta) > threshold) {
        if (direction && ++turns > 2) return true;
        direction = Math.sign(delta);
        extreme = value;
      }
    }
  }
  return false;
}
