import { contradictsCubic, fitCubic, fitShortLeg, sampleCubic } from './cubic.js';

// A restriction of a cubic Bezier is another cubic. Fit only the observed
// interior of each leg, then extend its time and position coordinates together.
function span(rows, start, end, points) {
  const first = rows[start],
    last = rows[end];
  return { start, end, first, last, points, dt: last.ms - first.ms, dy: last.px - first.px };
}

function longest(rows, start, tolerance) {
  const first = rows[start];
  let end = start;
  while (end + 1 < rows.length && rows[end + 1].px === first.px) end++;
  if (end > start) return span(rows, start, end, null);
  // Exact plateaus in unquantized traces may be shorter than a single
  // validation fold. Keep their evidence out of both adjoining cubics.
  let limit = start + 1;
  while (limit < rows.length && rows[limit].px !== rows[limit + 1]?.px) limit++;
  for (let j = start + 2; j < limit; j++) {
    const s = (rows[j].px - first.px) / (rows[j].ms - first.ms);
    let good = true;
    for (let k = start + 1; k < j; k++)
      if (Math.abs(first.px + s * (rows[k].ms - first.ms) - rows[k].px) > tolerance) {
        good = false;
        break;
      }
    if (!good) break;
    end = j;
  }
  if (end - start >= 3 && Math.abs(rows[end].px - first.px) > 32 * tolerance)
    return span(rows, start, end, null);
  // Probe successively longer prefixes, then bracket the last supported one.
  let low = start + 6,
    high = limit,
    best = null;
  for (let probe = start + 7; low + 1 < high; ) {
    const fitted = contradictsCubic(rows, start, probe, tolerance)
      ? null
      : fitCubic(rows.slice(start, probe + 1));
    if (fitted && fitted.status !== 'insufficient' && fitted.maxErrorPx <= tolerance) {
      best = span(rows, start, probe, fitted.points);
      low = probe;
      if (high === limit && low + 1 < high) {
        probe = Math.min(high - 1, start + 2 * (low - start));
        continue;
      }
    } else high = probe;
    probe = Math.floor((low + high) / 2);
  }
  return best;
}

const coord = (u, a, b) => 3 * u * (1 - u) * ((1 - u) * a + u * b) + u ** 3;
const slope = (u, a, b) => 3 * ((1 - u) ** 2 * a + 2 * u * (1 - u) * (b - a) + u * u * (1 - b));

// Return the end of the adjacent increasing branch of x(u). Its derivative
// is quadratic, so its minimum lies at an endpoint or at the vertex.
function branch(edge, direction, a, c) {
  let stop = edge + direction * 0.75;
  const curvature = 1 + 3 * (a - c);
  if (curvature > 0) {
    const vertex = (2 * a - c) / curvature;
    if ((vertex - edge) * direction > 0 && (vertex - stop) * direction < 0 && slope(vertex, a, c) <= 0)
      stop = vertex;
  }
  if (slope(edge, a, c) <= 0) return edge;
  if (slope(stop, a, c) > 0) return stop;
  let safe = edge;
  for (let i = 0; i < 40; i++) {
    const mid = (safe + stop) / 2;
    if (slope(mid, a, c) > 0) safe = mid;
    else stop = mid;
  }
  return safe;
}

// Interpolate the time coordinate only on the adjacent monotone branch.
// Near a vertical tangent, seed a short continuation with a local secant.
// Its result is a hypothesis and must still survive refitting and replay.
function continuation(run, from, to) {
  if (!run.points) return (ms) => run.first.px + run.dy * ((ms - run.first.ms) / run.dt);
  const [a, b, c, d] = run.points;
  const direction = Math.sign(to - from),
    edge = direction > 0 ? 1 : 0;
  const end = branch(edge, direction, a, c);
  const x = (u) => coord(u, a, c),
    y = (u) => run.first.px + run.dy * coord(u, b, d);
  const reach = (x(end) - edge) * direction;
  const gap = Math.abs(to - from) / run.dt;
  if (!(gap > 0) || gap > 0.4) return null;
  const value = (distance) => {
    let lo = edge,
      hi = end;
    for (let i = 0; i < 40; i++) {
      const mid = (lo + hi) / 2;
      if ((x(mid) - edge) * direction < distance) lo = mid;
      else hi = mid;
    }
    return y((lo + hi) / 2);
  };
  const step = gap / 32;
  const limit = reach >= gap ? gap : Math.max(0, reach - step);
  const atLimit = limit === 0 ? y(edge) : value(limit);
  const before =
    limit >= step
      ? value(limit - step)
      : run.first.px + run.dy * sampleCubic(edge + direction * (limit - step), run.points);
  return (ms) => {
    const distance = Math.abs(ms - from) / run.dt;
    if (distance <= limit) return value(distance);
    return atLimit + ((distance - limit) * (atLimit - before)) / step;
  };
}

// Measure the largest backwards increment along one continuation.
// This is a screening heuristic. Check the entire refitted cubic below.
function backtrack(fn, from, to, dy) {
  let previous = fn(from),
    worst = 0;
  for (let i = 1; i <= 32; i++) {
    const current = fn(from + (to - from) * (i / 32));
    worst = Math.max(worst, (previous - current) * Math.sign(dy));
    previous = current;
  }
  return worst;
}

// Only seek intersections within the single unobserved interval. Neither
// endpoint of the recording nor any observation is shifted.
function crossing(left, right, context) {
  const { tolerance, reasons, rows, turns, maxErrorPx } = context;
  const start = left.last.ms,
    end = right.first.ms,
    gap = end - start;
  const first = continuation(left, start, end),
    second = continuation(right, end, start);
  if (!first || !second) return null;
  const diff = (ms) => first(ms) - second(ms);
  const crossings = [];
  let best = start,
    min = Math.abs(diff(start));
  let previous = diff(start),
    last = start;
  // Sample the difference to reject competing crossings and bracket a
  // tangential meeting with a stationary hold.
  const step = gap / 16;
  for (let i = 1; i <= 16; i++) {
    const t = i === 16 ? end : start + i * step,
      delta = diff(t);
    if (!Number.isFinite(delta)) return null;
    if (Math.abs(delta) < min) {
      min = Math.abs(delta);
      best = t;
    }
    if (delta !== 0) {
      if (previous * delta < 0) {
        crossings.push([last, t]);
      }
      previous = delta;
      last = t;
    }
  }
  if (crossings.length > 2) return null;
  if (crossings.length) {
    const roots = crossings.map(([a, b]) => {
      const sign = Math.sign(diff(a));
      for (let i = 0; i < 40; i++) {
        const mid = a + (b - a) / 2;
        if (Math.sign(diff(mid)) === sign) a = mid;
        else b = mid;
      }
      return b;
    });
    best = roots[0];
    if (roots.length === 2) {
      // Near a stationary join, roundoff can split one tangency into two
      // intersections. Reject competing paths with visible separation or a
      // new reversal on either side. Keep the timing ambiguity explicit.
      const [a, b] = roots;
      if (left.dy * right.dy < 0) {
        // At a turn, one root can introduce another reversal inside the
        // gap. Require monotone observations and a unique continuation.
        for (const run of [left, right])
          for (let i = run.start; i < run.end; i++)
            if ((rows[i + 1].px - rows[i].px) * Math.sign(run.dy) <= 0) return null;
        // A real overshoot can fall entirely between the observations.
        // Reject turns when the paths visibly disagree inside the gap.
        for (let i = 1; i < 32; i++)
          if (!(Math.abs(diff(a + (b - a) * (i / 32))) + 8 * tolerance <= maxErrorPx)) return null;
        const scores = roots.map((t) =>
          Math.max(backtrack(first, start, t, left.dy), backtrack(second, t, end, right.dy)),
        );
        if (Math.min(...scores) !== 0 || !(Math.max(...scores) > 8 * tolerance)) return null;
        best = scores[0] === 0 ? a : b;
        reasons.add('estimated-turn');
        turns.add(left);
        turns.add(right);
        reasons.add('multiple-join-candidates');
        return { ms: best, px: first(best) / 2 + second(best) / 2 };
      }
      let allowFirst = true,
        allowLast = true;
      for (let i = 0; i <= 16; i++) {
        const t = a + (b - a) * (i / 16);
        if (!(Math.abs(diff(t)) <= 8 * tolerance)) return null;
        if ((second(t) - second(a)) * Math.sign(right.dy) < -tolerance) allowFirst = false;
        if ((first(b) - first(t)) * Math.sign(left.dy) < -tolerance) allowLast = false;
      }
      if (!allowFirst && !allowLast) return null;
      if (!allowFirst || (!left.dy && allowLast)) best = b;
      reasons.add('multiple-join-candidates');
    }
  } else {
    let lo = Math.max(start, best - step);
    let hi = Math.min(end, best + step);
    for (let i = 0; i < 30; i++) {
      const a = lo + (hi - lo) / 3,
        b = hi - (hi - lo) / 3;
      if (Math.abs(diff(a)) < Math.abs(diff(b))) hi = b;
      else lo = a;
    }
    if (Math.abs(diff(lo)) < min) best = lo;
  }
  if (!(Math.abs(diff(best)) <= tolerance * 8)) return null;
  if (best - start < gap * 1e-7 && (right.dy || left.last.px === right.first.px)) return left.last;
  if (end - best < gap * 1e-7 && (left.dy || left.last.px === right.first.px)) return right.first;
  const px = !left.dy ? left.last.px : !right.dy ? right.first.px : first(best) / 2 + second(best) / 2;
  return { ms: best, px };
}

function materialize(run, rows, a, b, tolerance, stationaryEnd = false) {
  const dt = b.ms - a.ms,
    dy = b.px - a.px;
  if (dt / 1000 <= 0 || !Number.isFinite(dt) || !Number.isFinite(a.ms + dt) || !Number.isFinite(dy))
    return null;
  const part = { startMs: a.ms, durationMs: dt, fromPx: a.px, toPx: b.px };
  if (!run.dy) return dy === 0 ? { ...part, selected: 'hold', hold: { css: 'linear' } } : null;
  if (!dy) return null;
  const observed = rows.slice(run.start, run.end + 1);
  let points = null;
  if (run.points) {
    // The inferred endpoints constrain the model, but do not count as
    // observations for admission, residuals or independent validation.
    const interior = observed.filter((r) => r.ms > a.ms && r.ms < b.ms);
    const fit = fitCubic([a, ...interior, b]);
    if (fit.status === 'insufficient' || fit.points.some((p) => p < -1 || p > 2)) return null;
    points = stationaryEnd ? [...fit.points.slice(0, 3), 1] : fit.points;
  }
  const residuals = observed.map((r) => {
    const x = (r.ms - a.ms) / dt;
    return Math.abs(a.px + dy * (points ? sampleCubic(x, points) : x) - r.px);
  });
  const score = {
    rmsePx: Math.hypot(...residuals) / Math.sqrt(observed.length),
    maxErrorPx: Math.max(...residuals),
  };
  if (!(score.maxErrorPx <= tolerance * 8)) return null;
  if (!points)
    return {
      ...part,
      selected: 'linear',
      linear: {
        ...score,
        status: 'approximation',
        css: 'linear',
        stops: [
          [0, 0],
          [1, 1],
        ],
      },
    };
  return {
    ...part,
    selected: 'cubic',
    cubic: {
      ...score,
      status: 'ambiguous',
      reasons: ['estimated-boundaries'],
      points,
      durationMs: dt,
      roundingSensitivityPx: null,
      css: 'cubic-bezier(' + points.join(', ') + ')',
    },
  };
}

// A source clock constrains the end of each leg, but says nothing about
// its position. Fit each side independently using only real observations.
function sourceRun(rows, start, end, tolerance) {
  if (end <= start) return null;
  const run = span(rows, start, end, null);
  const observed = rows.slice(start, end + 1);
  if (!run.dy) return observed.every((r) => r.px === run.first.px) ? run : null;
  if (observed.length < 4) return null;
  const line = continuation(run, run.first.ms, run.last.ms);
  if (observed.every((r) => Math.abs(r.px - line(r.ms)) <= tolerance)) return run;
  if (observed.length < 8 || contradictsCubic(rows, start, end, tolerance)) return null;
  const fit = fitCubic(observed);
  if (fit.status === 'insufficient' || fit.maxErrorPx > tolerance) return null;
  return span(rows, start, end, fit.points);
}

// Invert the position coordinate of a measured prefix only on the adjoining
// increasing branches of both coordinates. A later intersection after a
// reversal would make the time of arrival at the plateau ambiguous.
function arrival(run, px) {
  if (!run?.dy) return null;
  const level = (px - run.first.px) / run.dy;
  if (!(level > 1)) return null;
  let x = level,
    stationary = false;
  if (run.points) {
    const [a, b, c, d] = run.points;
    let lo = 1,
      hi = Math.min(branch(1, 1, a, c), branch(1, 1, b, d));
    // Float rounding can split a tangency into two roots or erase it.
    // Test the adjacent extremum only within single-precision noise.
    const distance = coord(hi, b, d) - level;
    const noise = Math.min(4 * 2 ** -23, 0.002 / Math.abs(run.dy));
    stationary = Math.abs(slope(hi, b, d)) < 1e-9 && Math.abs(distance) <= noise;
    if (!stationary) {
      if (distance <= 0) return null;
      for (let i = 0; i < 48; i++) {
        const u = (lo + hi) / 2;
        if (coord(u, b, d) < level) lo = u;
        else hi = u;
      }
    }
    x = coord(hi, a, c);
  }
  return x > 1 && x <= 1.4 ? { ms: run.first.ms + x * run.dt, stationary } : null;
}

// The same projection works backwards when a repeated initial position
// bounds the start of a movement. Reverse both Bezier coordinates.
function departure(run, px) {
  if (!run) return null;
  const p = run.points;
  return arrival({
    first: run.last, dt: -run.dt, dy: -run.dy,
    points: p && [1 - p[2], 1 - p[3], 1 - p[0], 1 - p[1]],
  }, px);
}

// For an eight-reading approach, each seven-reading refit must pass
// interior leave-one-out checks and predict the excluded moving edge.
function reducedApproach(rows, start, end, tolerance, omitted) {
  const fit = fitShortLeg(rows.slice(start, end + 1), 8 * tolerance);
  if (!fit) return null;
  const run = span(rows, start, end, fit.points);
  const from = omitted < start ? run.first : run.last;
  const { ms, px } = rows[omitted];
  const predicted = continuation(run, from.ms, ms)?.(ms);
  return Math.abs(predicted - px) <= tolerance ? run : null;
}

// Predict the same arrival twice, once without the final approach sample.
// Both estimates must land inside the actual gap. Neither is an observation.
export function estimateArrival(rows, index, maxErrorPx, start = 0, shortKind) {
  const count = index - start;
  const short = shortKind === 'cubic' && count === 8 && start >= 2 &&
    rows[start - 2].px === rows[start - 1].px && rows[index]?.px === rows[index + 1]?.px;
  // A straight return can keep four readings after each endpoint omission.
  const line = shortKind === 'line' && count >= 5 && count < 9;
  if ((!short && !line && count < 9) || count > 192 || !rows[index]) return null;
  const before = rows[index - 1],
    after = rows[index];
  const tolerance = legTolerance(Math.abs(after.px - rows[0].px), maxErrorPx);
  const direction = Math.sign(after.px - rows[0].px);
  for (let i = Math.max(1, start); i <= index; i++)
    if ((rows[i].px - rows[i - 1].px) * direction <= 0) return null;
  const run = sourceRun(rows, start, index - 1, tolerance);
  if ((short && !run?.points) || (line && run?.points)) return null;
  const refit = short ? reducedApproach : sourceRun;
  const estimate = arrival(run, after.px);
  if (!estimate || !(before.ms < estimate.ms && estimate.ms < after.ms)) return null;
  const reduced = arrival(refit(rows, start, index - 2, tolerance, index - 1), after.px);
  if (!reduced || !(before.ms < reduced.ms && reduced.ms < after.ms)) return null;
  const estimatedMs = estimate.ms,
    reducedMs = reduced.ms;
  let begin = rows[0], departureBracket;
  if (start) {
    const a = rows[start - 1], b = rows[start];
    const full = departure(run, a.px);
    const shorter = departure(refit(rows, start + 1, index - 1, tolerance, start), a.px);
    if (
      !full || !shorter || !(a.ms < full.ms && full.ms < b.ms) ||
      !(a.ms < shorter.ms && shorter.ms < b.ms) ||
      Math.abs(full.ms - shorter.ms) > (estimatedMs - full.ms) / 100
    ) return null;
    departureBracket = { before: a, after: b, estimatedMs: full.ms, reducedMs: shorter.ms };
    begin = { ms: full.ms, px: a.px };
  }
  const curve = materialize(run, rows, begin, { ms: estimatedMs, px: after.px }, tolerance, estimate.stationary);
  if (!curve || curve.cubic?.points.some((v) => v < 0 || v > 1)) return null;
  if (short) curve.cubic.reasons.push('sparse-leg');
  return { curve, entryBracket: { before, after, estimatedMs, reducedMs }, departureBracket };
}

// Check a measured near-level endpoint independently by withholding it
// from the moving leg. Never extrapolate into the adjoining flat interval.
export function nearLevelCubic(rows, start, end, tolerance, leading, trailing) {
  if (end - start < 8 || end - start > 191) return null;
  const fit = fitCubic(rows.slice(start, end + 1));
  if (fit.status !== 'approximation' || fit.maxErrorPx > tolerance ||
      fit.points.some((v) => v < 0 || v > 1)) return null;
  function predicts(run, edge, from) {
    if (!run?.points) return false;
    const { ms, px } = rows[edge];
    return Math.abs(continuation(run, rows[from].ms, ms)?.(ms) - px) <= tolerance;
  }
  if (leading && !predicts(sourceRun(rows, start + 1, end, tolerance), start, start + 1)) return null;
  if (trailing && !predicts(sourceRun(rows, start, end - 1, tolerance), end, end - 1)) return null;
  return fit;
}

// A delayed movement can lose the reading at departure. Fit the moving
// leg twice, omitting its first reading on the second pass. Keep the
// measured endpoint and require a repeated level beyond each split.
export function estimateDepartureLeg(rows, part, range, maxErrorPx) {
  const { startIndex, endIndex } = range;
  const first = rows[startIndex], last = rows[endIndex];
  if (
    endIndex - startIndex < 10 || endIndex - startIndex >= 192 ||
    part.startMs !== first.ms || rows[startIndex - 1]?.px !== first.px ||
    rows[endIndex + 1]?.px !== last.px || first.px === last.px
  )
    return null;
  const tolerance = legTolerance(Math.abs(last.px - first.px), maxErrorPx);
  const direction = Math.sign(last.px - first.px);
  // The first moving value can round back to the level. Exclude at
  // most one near-level value from projection, never from replay.
  for (let begin = startIndex + 1; begin <= startIndex + 2; begin++) {
    if (begin > startIndex + 1 && Math.abs(rows[begin - 1].px - first.px) > 4 * tolerance) break;
    const run = sourceRun(rows, begin, endIndex, tolerance);
    if (!run?.points) continue;
    if (rows.slice(begin + 1, endIndex + 1).some((r, j) => (r.px - rows[begin + j].px) * direction <= 0))
      continue;
    const estimate = departure(run, first.px);
    const reduced = departure(sourceRun(rows, begin + 1, endIndex, tolerance), first.px);
    const after = rows[begin];
    if (
      !estimate || !reduced || !(first.ms < estimate.ms && estimate.ms < after.ms) ||
      !(first.ms < reduced.ms && reduced.ms < after.ms) ||
      Math.abs(estimate.ms - reduced.ms) > (last.ms - estimate.ms) / 100
    )
      continue;
    const curve = materialize(run, rows, { ms: estimate.ms, px: first.px }, last, tolerance);
    if (curve?.selected !== 'cubic' || curve.cubic.points.some((v) => v < 0 || v > 1)) continue;
    return {
      curve,
      bracket: { before: first, after, estimatedMs: estimate.ms, reducedMs: reduced.ms },
    };
  }
  return null;
}

// A source time alone gives no position. Extend the observed curve
// toward two matching samples on the adjoining plateau. A missing
// departure uses the same continuation in the reverse direction.
export function approachHold(rows, part, range, maxErrorPx, { leading, trailing }) {
  const { startIndex, endIndex } = range;
  const start = leading === undefined ? startIndex : startIndex + 1;
  const end = trailing === undefined ? endIndex : endIndex - 1;
  if (end - start + 1 < 8) return null;
  if (leading !== undefined && rows[startIndex - 1]?.px !== rows[startIndex].px) return null;
  if (trailing !== undefined && rows[endIndex + 1]?.px !== rows[endIndex].px) return null;
  const tolerance = Math.min(0.002, maxErrorPx / 8);
  const run = sourceRun(rows, start, end, tolerance);
  if (!run?.points) return null;
  // When both markers are absent, the same interior fit must predict
  // each plateau independently before either level constrains the refit.
  const estimates = [];
  for (const [ms, atStart] of [[leading, true], [trailing, false]]) {
    if (ms === undefined) continue;
    const level = rows[atStart ? startIndex : endIndex].px;
    const right = atStart ? start : endIndex;
    if (!(rows[right - 1].ms < ms && ms < rows[right].ms)) return null;
    const from = atStart ? run.first.ms : run.last.ms;
    const px = continuation(run, from, ms)?.(ms);
    if (!(Math.abs(px - level) <= 4 * tolerance)) return null;
    estimates.push({
      ms,
      px: level,
      beforeMs: rows[right - 1].ms,
      afterMs: rows[right].ms,
      fromLeftPx: atStart ? level : px,
      fromRightPx: atStart ? px : level,
    });
  }
  const begin = leading === undefined ? { ms: part.startMs, px: part.fromPx } : estimates[0];
  const finish = trailing === undefined ? rows[endIndex] : estimates.at(-1);
  const curve = materialize(run, rows, begin, finish, tolerance);
  if (curve?.selected !== 'cubic' || curve.cubic.points.some((v) => v < 0 || v > 1)) return null;
  return { curve, estimates };
}

export function sourceLegs(rows, base, times) {
  if (base.pixelStep || !base.maxErrorPx || !times.length || times.length > 128) return null;
  const tolerance = Math.min(0.002, base.maxErrorPx / 8);
  const clock = [rows[0].ms, ...times, rows.at(-1).ms];
  const runs = [];
  let start = 0;
  for (const ms of clock.slice(1)) {
    let end = start;
    while (end + 1 < rows.length && rows[end + 1].ms <= ms) end++;
    const run = sourceRun(rows, start, end, tolerance);
    if (!run) return null;
    runs.push(run);
    start = rows[end].ms === ms ? end : end + 1;
  }
  if (!runs.some((run) => run.dy)) return null;
  const knots = [rows[0]],
    estimates = [];
  for (let i = 1; i < runs.length; i++) {
    const left = runs[i - 1],
      right = runs[i],
      ms = clock[i];
    if (left.last.ms === ms) {
      knots.push(left.last);
      continue;
    }
    if (ms - left.last.ms > left.dt * 0.4 || right.first.ms - ms > right.dt * 0.4) return null;
    const a = continuation(left, left.last.ms, ms)?.(ms);
    const b = continuation(right, right.first.ms, ms)?.(ms);
    if (!(Math.abs(a - b) <= tolerance * 4)) return null;
    const px = !left.dy ? a : !right.dy ? b : a + (b - a) / 2;
    estimates.push({
      ms,
      px,
      beforeMs: left.last.ms,
      afterMs: right.first.ms,
      fromLeftPx: a,
      fromRightPx: b,
    });
    knots.push({ ms, px });
  }
  knots.push(rows.at(-1));
  const parts = runs.map((run, i) => materialize(run, rows, knots[i], knots[i + 1], tolerance));
  if (!estimates.length || !parts.every(Boolean)) return null;
  return {
    status: 'segmented',
    reasons: ['estimated-keyframes', 'source-timed-joins'],
    estimates,
    parts,
    ranges: runs.map((run) => ({ startIndex: run.start, endIndex: run.end })),
  };
}

export function legTolerance(travel, maxErrorPx) {
  return Math.min(0.002, travel * 1e-5, maxErrorPx / 8);
}

export function estimateLegs(rows, base) {
  if (base.pixelStep || !base.maxErrorPx || rows.length < 16 || rows.length > 192) return null;
  const values = rows.map((r) => r.px),
    travel = Math.max(...values) - Math.min(...values);
  if (!Number.isFinite(travel) || travel < 1) return null;
  const tolerance = legTolerance(travel, base.maxErrorPx);
  const runs = [];
  let movements = 0;
  for (let i = 0; i < rows.length; ) {
    if (runs.length === 12) return null;
    const run = longest(rows, i, tolerance);
    if (!run) return null;
    if (run.dy) movements++;
    if (movements > 6) return null;
    runs.push(run);
    i = run.end + 1;
  }
  if (runs.length < 2) return null;
  // A series of short straight ramps can look like a staircase at a
  // coarse cadence. Require four collinear positions on each ramp and
  // repeated stationary observations separating every pair of ramps.
  if (!runs.some((r) => r.points) && (
    movements < 3 || runs.some((r, i) => i && !!runs[i - 1].dy === !!r.dy)
  )) return null;
  const knots = [rows[0]];
  const turns = new Set();
  const reasons = new Set(['estimated-keyframes', 'independent-leg-easing']);
  const context = { rows, tolerance, reasons, turns, maxErrorPx: base.maxErrorPx };
  for (let i = 1; i < runs.length; i++) {
    const knot = crossing(runs[i - 1], runs[i], context);
    if (!knot) return null;
    knots.push(knot);
  }
  knots.push(rows.at(-1));
  const parts = runs.map((r, i) => materialize(r, rows, knots[i], knots[i + 1], tolerance));
  if (!parts.every(Boolean)) return null;
  // A cubic's vertical derivative has Bernstein coefficients b, d-b,
  // 1-d up to a positive factor. Require it to be nonnegative on [0,1].
  for (const [i, run] of runs.entries()) {
    if (!turns.has(run)) continue;
    const part = parts[i];
    if (Math.sign(part.toPx - part.fromPx) !== Math.sign(run.dy)) return null;
    if (part.cubic) {
      const [, b, , d] = part.cubic.points;
      if (b < 0 || d > 1 || d - b < -Math.sqrt(b * (1 - d))) return null;
    }
  }
  return {
    status: 'segmented',
    reasons: [...reasons],
    ranges: runs.map((r) => ({ startIndex: r.start, endIndex: r.end })),
    parts,
  };
}
