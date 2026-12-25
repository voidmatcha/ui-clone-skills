import { sampleCubic } from './cubic.js';
import { fitLinear } from './linear.js';

const clocks = {
  linear: null,
  ease: [0.25, 0.1, 0.25, 1],
  'ease-in': [0.42, 0, 1, 1],
  'ease-out': [0, 0, 0.58, 1],
  'ease-in-out': [0.42, 0, 0.58, 1],
};

// One measured extremum can separate two lines when each reaches
// its level inside a different gap. Require four samples on each
// moving side. The intersections and full replay are checked below.
function isolatedTurn(rows, z, start, previous, tolerance) {
  if (!previous || previous.end - previous.start < 3 || start + 4 >= rows.length) return false;
  const sign = Math.sign(previous.slope);
  const rise = (rows[start].px - rows[start - 1].px) * sign;
  const fall = (rows[start].px - rows[start + 1].px) * sign;
  if (Math.min(rise, fall) <= 8 * tolerance) return false;
  const slope = (rows[start + 4].px - rows[start + 1].px) / (z[start + 4] - z[start + 1]);
  // The outgoing line must reach the observed level strictly after
  // the extremum. Otherwise keep the original reversal.
  return -sign * slope * (z[start + 1] - z[start]) > fall + 8 * tolerance;
}

// In a shared easing coordinate each straight leg constrains one slope.
// Keep the intersection of allowed slopes through the first point. A short
// unsupported leg invalidates the entire hypothesis, including at the ends.
function lines(rows, z, tolerance, shortHolds) {
  const runs = [];
  let start = 0;
  while (start < rows.length) {
    if (runs.length >= 12) return null;
    if (shortHolds && isolatedTurn(rows, z, start, runs.at(-1), tolerance)) {
      runs.push({ start, end: start, slope: 0, intercept: rows[start].px });
      start++;
      continue;
    }
    let low = -Infinity,
      high = Infinity,
      end = start;
    while (end + 1 < rows.length) {
      const dx = z[end + 1] - z[start],
        dy = rows[end + 1].px - rows[start].px;
      if (dx <= 0) return null;
      low = Math.max(low, (dy - tolerance) / dx);
      high = Math.min(high, (dy + tolerance) / dx);
      if (low > high) break;
      end++;
    }
    // Exact repeats fix a hold level even when the interval is brief.
    if (end === start || (end - start < 3 && (!shortHolds || rows[end].px !== rows[start].px)))
      return null;
    const span = rows[end].px - rows[start].px;
    if (
      Math.abs(span) <= 8 * tolerance &&
      rows.slice(start, end + 1).some((row) => row.px !== rows[start].px)
    )
      return null;
    const slope = span / (z[end] - z[start]);
    runs.push({ start, end, slope, intercept: rows[start].px - slope * z[start] });
    start = end + 1;
  }
  return runs.length >= 2 ? runs : null;
}

function join(rows, z, runs, clock, base, tolerance) {
  const knots = [{ ms: base.startMs, px: base.fromPx, z: 0 }];
  for (let i = 1; i < runs.length; i++) {
    const a = runs[i - 1],
      b = runs[i];
    const gap = z[b.start] - z[a.end];
    const change = a.slope - b.slope;
    if (Math.abs(change) * gap <= 8 * tolerance) return null;
    const x = (b.intercept - a.intercept) / change;
    const margin = (4 * tolerance) / Math.abs(change);
    if (!Number.isFinite(x) || x < z[a.end] - margin || x > z[b.start] + margin) return null;
    // Only infer a bend in the observed gap. Never slide the source clock.
    const pos = Math.max(z[a.end], Math.min(z[b.start], x));
    // Preserve an observed exact boundary instead of approximating its inverse
    // through bisection. This also preserves exact plateau start positions.
    if (pos === z[a.end] || pos === z[b.start]) {
      const index = pos === z[a.end] ? a.end : b.start;
      knots.push({ ms: rows[index].ms, px: rows[index].px, z: pos });
      continue;
    }
    let lo = rows[a.end].ms,
      hi = rows[b.start].ms;
    for (let step = 0; step < 40; step++) {
      const mid = lo + (hi - lo) / 2;
      if (clock((mid - base.startMs) / base.durationMs) < pos) lo = mid;
      else hi = mid;
    }
    // A flat run fixes the exact height on both sides of the hold.
    // Re-evaluating the incoming line can create a fictitious movement.
    const px = b.slope === 0 ? b.intercept : a.slope * pos + a.intercept;
    knots.push({ ms: hi, px, z: pos });
  }
  knots.push({ ms: rows.at(-1).ms, px: base.toPx, z: 1 });
  return knots;
}

// Bake the restricted portions of the global easing into per-leg linear()
// stops. The caller checks this serialization against every original sample.
function bake(a, b, clock, budget) {
  const durationMs = b.ms - a.ms;
  if (durationMs <= 0 || b.z <= a.z) return null;
  if (a.px === b.px)
    return { startMs: a.ms, durationMs, fromPx: a.px, toPx: b.px, selected: 'hold', hold: { css: 'linear' } };
  const samples = Array.from({ length: 129 }, (_, i) => {
    if (i === 0) return { ms: 0, px: a.px };
    if (i === 128) return { ms: 1, px: b.px };
    const t = i / 128;
    const f = (clock(a.ms + t * durationMs) - a.z) / (b.z - a.z);
    return { ms: t, px: a.px + f * (b.px - a.px) };
  });
  const linear = fitLinear(samples, { maxErrorPx: Math.min(0.005, budget / 8) });
  if (linear.status === 'insufficient') return null;
  return { startMs: a.ms, durationMs, fromPx: a.px, toPx: b.px, selected: 'linear', linear };
}

export function estimateKeyframes(rows, base) {
  if (base.pixelStep || rows.length < 12 || rows.length > 512 || !base.maxErrorPx) return null;
  const px = rows.map((r) => r.px);
  const tolerance = Math.min(0.005, (Math.max(...px) - Math.min(...px)) * 1e-5);
  // Try sparse holds only after all fully supported clocks fail.
  for (const [name, points, shortHolds] of [...Object.entries(clocks), ['linear', null, true]]) {
    const clock = points ? (t) => sampleCubic(t, points) : (t) => t;
    const at = (ms) => clock((ms - base.startMs) / base.durationMs);
    const z = rows.map((row) => at(row.ms));
    const runs = lines(rows, z, tolerance, shortHolds);
    if (!runs) continue;
    const knots = join(rows, z, runs, clock, base, tolerance);
    if (!knots) continue;
    const parts = runs.map((_, i) => bake(knots[i], knots[i + 1], at, base.maxErrorPx));
    if (parts.every(Boolean))
      return {
        status: 'segmented',
        reasons: shortHolds
          ? ['estimated-keyframes', 'estimated-clock-linear', 'uncertain-hold-edge']
          : ['estimated-keyframes', 'estimated-clock-' + name],
        ranges: runs.map(({ start, end }) => ({ startIndex: start, endIndex: end })),
        parts,
      };
  }
  return null;
}
