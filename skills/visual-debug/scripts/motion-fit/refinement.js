import { clockTolerance, midpoint } from './schedule.js';
import { stepCuts, jumpResolutionMs, joinProbeSpan } from './steps.js';
import { estimateArrival } from './legs.js';

// When no grid locates a step, playback can switch at the first
// observed new level. A midpoint can miss an earlier clock transition.
export function checkUnlocatedSteps(rows, diagnostics, hints, spare) {
  // Leave marker approaches to the dedicated join probes, including
  // delayed starts where a rewind can change the observed position.
  const interior = stepCuts(rows, hints).filter(
    ({ right, atMs }) =>
      atMs === undefined && !hints.some((ms) => Math.abs(right.ms - ms) <= jumpResolutionMs),
  );
  if (interior.length < 2) return;
  for (const { left, right } of interior) {
    if (!spare) break;
    const ms = right.ms - joinProbeSpan(right.ms);
    if (
      ms - left.ms <= clockTolerance(ms) ||
      diagnostics.some((t) => Math.abs(ms - t) <= clockTolerance(ms))
    )
      continue;
    diagnostics.push(ms);
    spare--;
  }
  diagnostics.sort((a, b) => a - b);
}

// Preserve every existing validation point, including multiple checks in
// the same interval. Triples of insertions keep old rows in their original
// leave-every-third-out folds. Never select a split using withheld values.
function splitBracket(left, right, checks, fine, dense) {
  const span = right - left;
  const margin = fine ? 3 * clockTolerance(right) : 3 * joinProbeSpan(right);
  const cuts = [left];
  // Scans in multiples of six use an odd denominator to leave the
  // reserved midpoint intact and triples preserve earlier fold indices.
  const pieces = dense ? dense + 1 : 4;
  for (let i = 1; i < pieces; i++) {
    const cut = (fine ? [0, -1, 1, -0.5, 0.5] : [0, -1, 1])
      .map((offset) => left + (span * (4 * i + offset)) / (4 * pieces))
      .find((ms) => checks.every((t) => Math.abs(ms - t) > clockTolerance(t)));
    if (cut === undefined || cut - cuts.at(-1) <= margin) return null;
    cuts.push(cut);
  }
  if (right - cuts.at(-1) <= margin) return null;
  cuts.push(right);
  return completeSplit(cuts, checks);
}

function completeSplit(cuts, checks) {
  const extra = [];
  for (let i = 1; i < cuts.length; i++) {
    const a = cuts[i - 1], b = cuts[i];
    if (!checks.some((t) => a < t && t < b)) extra.push(midpoint(a, b));
  }
  return { times: cuts.slice(1, -1), extra };
}

// If each apparent jump yielded an intermediate position, check for a
// short continuous movement on either side of that reading. A third
// position alone does not justify replacing the gap by a straight line.
function rampEdges(training, gaps) {
  if (gaps.length < 2 || gaps.length > 6 || !gaps.every((g) => g.ramp)) return [];
  const edges = [];
  for (const { left, right } of gaps) {
    const i = training.indexOf(left);
    const middle = training[i + 1];
    if (
      training[i + 2] !== right ||
      (middle.px - left.px) * (right.px - middle.px) <= 0
    ) return [];
    edges.push({ left, right: middle, edge: 'start' }, { left: middle, right, edge: 'end' });
  }
  return edges;
}

// With two sustained rests a single change may hide an entire ramp.
// One excursion between equal rests may instead have two moving sides.
// Choose a complete subdivision from the training clock and budget alone.
function isolatedEdges(rows, spare, maxErrorPx) {
  const edges = [];
  for (let i = 1; i < rows.length; i++) {
    const left = rows[i - 1], right = rows[i];
    if (left.px === right.px) continue;
    if (i < 3 || i > rows.length - 3 || Math.abs(right.px - left.px) <= maxErrorPx) return [];
    edges.push({ left, right });
    if (edges.length > 2) return [];
  }
  if (edges.length === 2 && (edges[0].right !== edges[1].left ||
      edges[0].left.px !== edges[1].right.px)) return [];
  return denseEdges(edges, rows, spare);
}

function denseEdges(edges, rows, spare) {
  const count = [48, 24, 12].find((n) => spare >= 2 * n * edges.length &&
    rows.length + n * edges.length <= 512);
  return count ? edges.map((edge) => ({ ...edge, dense: count, isolated: true })) : [];
}

// A seed can already be inside a rapid movement. Such a transition
// never starts jump bisection. Look for short monotone runs separated
// by repeated levels, then seek both edges before fitting any new leg.
function sparseRamps(rows, spare, maxErrorPx, segments) {
  // An apparently static track can hide a return between any two
  // seeds. Reserve enough for a complete first pass before starting.
  if (rows.every((r) => r.px === rows[0].px) &&
      spare >= 6 * (rows.length - 1) && 4 * rows.length - 3 <= 512) {
    return rows.slice(1).map((right, i) => ({ left: rows[i], right, scan: true }));
  }
  const arrival = rows.findIndex((r, i) => r.px === rows[i + 1]?.px);
  const atRest = arrival === 0 && rows.at(-1).px === rows.at(-2).px;
  if (atRest) {
    const isolated = isolatedEdges(rows, spare, maxErrorPx);
    if (isolated.length) return isolated;
  }
  if (arrival === -1) {
    const i = rows.findIndex((r, j) => j && Math.abs(r.px - rows[j - 1].px) > 2 * maxErrorPx);
    if (i < 3 || i > rows.length - 3) return [];
    const bounded = (part) => {
      const values = part.map((r) => r.px);
      if (Math.max(...values) - Math.min(...values) <= maxErrorPx) return true;
      // Slow drift can exceed the budget over an entire rest. Require
      // small adjacent changes and a consistent trend on each side.
      const a = part[0], b = part.at(-1);
      return part.every(({ ms, px }, j) => {
        const fraction = (ms - a.ms) / (b.ms - a.ms);
        return (!j || Math.abs(px - part[j - 1].px) <= maxErrorPx) &&
          Math.abs(px - (a.px + fraction * (b.px - a.px))) <= maxErrorPx;
      });
    };
    if (!bounded(rows.slice(0, i)) || !bounded(rows.slice(i))) return [];
    return denseEdges([{ left: rows[i - 1], right: rows[i], noisy: true }], rows, spare);
  }
  // Require a resolved moving approach before assuming continuous
  // ramps between later holds. Coarsely rounded tracks can look alike.
  if (!atRest && !estimateArrival(rows, arrival, maxErrorPx)) return [];
  const runs = [];
  let start;
  for (let i = 1; i < rows.length; i++) {
    if (rows[i].px !== rows[i - 1].px) continue;
    if (start !== undefined && i > start + 1) {
      const end = i - 1;
      const direction = Math.sign(rows[end].px - rows[start].px);
      const monotone = rows.slice(start, end).every((r, j) =>
        (rows[start + j + 1].px - r.px) * direction > 0);
      runs.push({ start, end, monotone });
    }
    start = i;
  }
  if (runs.length < (atRest ? 1 : 2) || runs.length > 6) return [];
  const short = runs.every(({ start, end, monotone }) =>
    monotone && end - start >= 2 && end - start <= 4);
  // An isolated sample among several reversals is ambiguous. Require
  // at least one longer monotone run before extending the short series.
  if (!short && (runs.length < 2 || segments.reasons?.includes('estimated-keyframes') ||
      runs.some(({ start, end }) => end - start < 2) ||
      !runs.some(({ start, end, monotone }) => monotone && end - start > 4))) return [];
  const edges = [];
  for (const { start, end, monotone } of runs) {
    for (let j = start; j < end; j++) {
      // Long monotone runs already have interior support. Check both
      // boundaries. At a reversal the interior can also hide a turn.
      if (!short && monotone && end - start > 4 && j !== start && j !== end - 1) continue;
      edges.push({ left: rows[j], right: rows[j + 1], dense: short || end - start <= 3 ? 12 : 6 });
    }
  }
  const count = edges.reduce((sum, edge) => sum + edge.dense, 0);
  if (spare < 2 * count || (!short && rows.length + count > 512)) return [];
  return edges;
}

function unmarkedJumps({ jumpBrackets: brackets, parts, reasons }, training, maxErrorPx, spare) {
  if (
    !brackets || brackets.length < 2 || brackets.length > 64 ||
    reasons.includes('estimated-step-grid') ||
    parts.some((p) => p.selected === 'steps' && p.steps.count > 1) ||
    brackets.some(({ before, after, estimatedMs }) =>
      (estimatedMs !== after.ms && !reasons.includes('centered-step-brackets')) ||
      after.ms - before.ms > jumpResolutionMs)
  ) return [];
  const pending = brackets.map(({ before, after }) => ({ left: before, right: after }));
  // Confirming a later singleton can finally support the first jump.
  // Revisit the original observations only after the ordinary probes.
  // Even if all new samples land on the second level, the first level
  // still needs a measured repeat to qualify as a step.
  const i = training.findIndex((r, j) => r.px === training[j + 1]?.px);
  if (i < 10) return pending;
  const left = training[i - 1], right = training[i];
  const height = right.px - left.px;
  const { before, after } = brackets[0];
  const width = right.ms - left.ms;
  // Each split leaves at most 6/16 of the interval. Reserve enough
  // complete batches to reach the ordinary jump resolution first.
  const batches = Math.ceil(Math.log(width / jumpResolutionMs) / Math.log(16 / 6));
  if (
    before.px === right.px && Math.abs(height) > 2 &&
    Math.abs(after.px - before.px - height) <= Math.abs(height) * 1e-5 &&
    spare >= 6 * Math.max(1, batches) + 3 * (brackets.length + 1) &&
    estimateArrival(training, i - 1, maxErrorPx)
  ) pending.unshift({ left, right });
  return pending;
}

// Use remaining capacity only after the ordinary checks are scheduled.
export async function refineJumps(fit, training, gaps, diagnostics, spare, read, fine = false) {
  if (spare < 6) return;
  const pending = fit.segments.jumpBrackets
    ? unmarkedJumps(fit.segments, training, fit.maxErrorPx, spare)
    : fine ? sparseRamps(training, spare, fit.maxErrorPx, fit.segments) : rampEdges(training, gaps);
  return refinePending(fit, training, pending, diagnostics, spare, read, fine);
}

// When the first scan still sees a single level, revisit the widest
// training gaps. Leave room to support both sides of a new excursion.
export async function rescanRest(fit, training, diagnostics, spare, read, noisy) {
  // A triple creates four subintervals. If more than one contains
  // motion, share the remaining reads across all observed edges.
  const support = 4 * 24;
  const count = Math.min(
    Math.floor((spare - 2 * support) / 6),
    Math.floor((512 - training.length - support) / 3),
  );
  if (count <= 0 || (noisy && count < training.length - 1)) return;
  const pending = training.slice(1).map((right, i) => ({ left: training[i], right, scan: true }));
  pending.sort((a, b) => (b.right.ms - b.left.ms) - (a.right.ms - a.left.ms));
  const scan = await refinePending(fit, training, pending.slice(0, count), diagnostics, spare, read, true, true);
  if (!noisy || !scan) return scan;
  return followBends(fit, training, diagnostics, spare, read, scan);
}

// A brief deviation can disappear between samples of an otherwise
// straight movement. Use only the training positions to find bends.
// Keep three insertions per interval so existing folds stay intact.
function chordSpread(training) {
  const n = training.length - 1;
  // Opposite residuals can each be within budget yet imitate a turn.
  // Check the full spread around the chord before spending more reads.
  const first = training[0], last = training[n];
  const offsets = training.map(({ ms, px }) =>
    px - first.px - (last.px - first.px) * ((ms - first.ms) / (last.ms - first.ms)));
  return Math.max(...offsets) - Math.min(...offsets);
}

export async function scanChord(fit, training, diagnostics, spare, read, turn, smooth = false) {
  // Reserve four rounds of two-sided quartering for up to four
  // corners of a return. Existing checks often cover every new interval.
  const support = 4 * 4 * 2 * 3;
  const scan = { trainingTimesMs: [], holdoutTimesMs: [] };
  let remaining = spare;
  // A smooth cubic gets one search pass. A wide chord can reflect
  // its ordinary curvature, so avoid a second broad subdivision.
  const passes = smooth ? 1 : 2;
  for (let pass = 0; pass < passes && remaining > 2 * support; pass++) {
    // A single reversal may separate two straight legs. Exclude the
    // uncertain apex from this test, but keep it in the fit and scan.
    if (turn) {
      const i = training.indexOf(turn);
      if (i < 3 || i > training.length - 4 ||
          chordSpread(training.slice(0, i)) > fit.maxErrorPx ||
          chordSpread(training.slice(i + 1)) > fit.maxErrorPx) break;
    } else if (!smooth && chordSpread(training) > fit.maxErrorPx) break;
    const intervals = training.slice(1).map((r, i) => [training[i].ms, r.ms]);
    intervals.sort(([a, b], [c, d]) => (d - c) - (b - a));
    const before = training.length;
    for (const [a, b] of intervals) {
      if (remaining < 2 * support + 3 || training.length + 3 + support > 512) break;
      const checks = diagnostics.filter((t) => a < t && t < b);
      const batch = splitBracket(a, b, checks, true, 3);
      if (!batch || remaining - batch.times.length - batch.extra.length < 2 * support) continue;
      for (const t of batch.times) training.push(await read(t));
      diagnostics.push(...batch.extra);
      scan.trainingTimesMs.push(...batch.times);
      scan.holdoutTimesMs.push(...batch.extra);
      remaining -= batch.times.length + batch.extra.length;
    }
    if (training.length === before) break;
    training.sort((a, b) => a.ms - b.ms);
    diagnostics.sort((a, b) => a - b);
  }
  if (scan.trainingTimesMs.length) return followBends(fit, training, diagnostics, spare, read, scan, { wide: true });
}

// A two-sample rest at the beginning or end lacks the support needed
// for jump subdivision. Measure that rest first, then recheck the change.
export async function supportRest(fit, rows, diagnostics, spare, read) {
  if (spare < 12 || rows.length < 5 || rows.length + 6 > 512) return;
  const changes = rows.flatMap((r, i) =>
    i && Math.abs(r.px - rows[i - 1].px) > fit.maxErrorPx ? [i] : []);
  if (changes.length !== 1) return;
  const i = changes[0];
  if (i !== 2 && i !== rows.length - 2) return;
  const j = i === 2 ? 0 : i;
  const gap = { left: rows[j], right: rows[j + 1], dense: 3 };
  return refinePending(fit, rows, [gap], diagnostics, spare, read, true);
}

// A sustained run through intermediate levels can hide both corners.
// Include slow drift when the large changes form one monotone run.
export async function traceRamp(fit, rows, diagnostics, spare, read) {
  const first = rows[0].px, last = rows.at(-1).px;
  const changes = rows.flatMap((r, i) =>
    i && Math.abs(r.px - rows[i - 1].px) > fit.maxErrorPx ? [i] : []);
  const start = changes[0], end = changes.at(-1);
  if (changes.length < 2 || start < 3 || end > rows.length - 3) return;
  for (let i = start; i <= end; i++)
    if ((rows[i].px - rows[i - 1].px) * (last - first) <= 0) return;
  const scan = { trainingTimesMs: [], holdoutTimesMs: [] };
  await followBends(fit, rows, diagnostics, spare, read, scan);
  if (scan.trainingTimesMs.length) return scan;
}

// Intersect slope intervals for every pair. Endpoint jitter can
// tilt the chord. A compatible trend guides acquisition only, never
// fitting or validation. Each flank can have a different intercept.
export function possibleDrift(rows, spread, tail = []) {
  let low = -Infinity, high = Infinity;
  for (const part of [rows, tail]) {
    for (let i = 1; i < part.length; i++) {
      for (let j = 0; j < i; j++) {
        const dt = part[i].ms - part[j].ms;
        const dx = part[i].px - part[j].px;
        low = Math.max(low, (dx - spread) / dt);
        high = Math.min(high, (dx + spread) / dt);
        if (low > high) return false;
      }
    }
  }
  return low <= high;
}

// A single reversal between two rests can leave only a few moving
// samples. Cover both legs together, including the interval containing
// the apex. As for short monotone ramps, keep the old folds and checks.
export async function traceReturn(fit, training, diagnostics, spare, read) {
  if (fit.segments.jumpBrackets || !fit.segments.reasons.includes('directional-reversal')) return;
  const edges = [];
  let turn;
  for (let i = 1; i < training.length; i++) {
    const left = training[i - 1], right = training[i];
    if (left.px === right.px) continue;
    const prior = edges.at(-1);
    if (i < 3 || i > training.length - 3 || edges.length === 4 || (prior && prior.right !== left)) return;
    if (prior && Math.sign(left.px - prior.left.px) !== Math.sign(right.px - left.px)) {
      if (turn) return;
      turn = left;
    }
    edges.push({ left, right, dense: 12 });
  }
  if (!turn || Math.abs(turn.px - training[0].px) <= fit.maxErrorPx ||
      Math.abs(turn.px - training.at(-1).px) <= fit.maxErrorPx) return;
  // One interior reading could be a turn, a curved shoulder or two
  // jumps. Reserve a full round of bend checks on both sides before
  // starting. Each subinterval can need another triple. If the
  // larger scan cannot fit, six readings still leave the midpoint
  // untouched and preserve each earlier fold on both legs.
  const budget = Math.min(Math.floor(spare / 2), 512 - training.length);
  if (edges.length === 2) {
    const dense = [12, 6].find((n) => 2 * (n + (n + 1) * 3) <= budget);
    if (!dense) return;
    for (const edge of edges) edge.dense = dense;
  } else if (budget < 12 * edges.length) return;
  const compact = edges[0].dense === 6;
  const scan = await refinePending(fit, training, edges, diagnostics, spare, read, true);
  if (scan) return followBends(fit, training, diagnostics, spare, read, scan, { compact });
}

// A scan may expose a short plateau between opposite changes. Follow
// both edges while preserving the earlier checks and withheld folds.
export async function tracePlateau(fit, training, diagnostics, spare, read) {
  if (spare < 12 || !fit.segments.reasons.includes('directional-reversal')) return;
  const changes = [];
  for (let i = 1; i < training.length; i++) {
    const delta = training[i].px - training[i - 1].px;
    if (delta === 0) continue;
    if (i < 3 || i > training.length - 3 || Math.abs(delta) <= fit.maxErrorPx || changes.length === 2) return;
    changes.push(i);
  }
  const [a, b] = changes;
  if (!b || b - a < 2 || (training[a].px - training[0].px) * (training[b].px - training[a].px) >= 0) return;
  // Unlike a moving shoulder the surrounding levels already have
  // support. Only subdivide the changes until an intermediate appears.
  const edges = changes.map((i) => ({ left: training[i - 1], right: training[i] }));
  // Reserve two checks per possible jump. Even if every subdivision
  // already has a check, the training clock must fit in 512 points.
  const budget = Math.min(spare - 4, 512 - training.length);
  return refinePending(fit, training, edges, diagnostics, budget, read, true);
}

// A drifting baseline can hide a short return without a repeated
// position. Require measured support on both sides of a local bend.
export async function traceDrift(fit, training, diagnostics, spare, read) {
  if (training.some((r, i) => i && r.px === training[i - 1].px)) return;
  const bends = [];
  for (let i = 1; i < training.length - 1; i++) {
    if (offChord(training[i - 1], training[i], training[i + 1], fit.maxErrorPx)) bends.push(i);
  }
  if (bends.length < 2) return;
  const first = bends[0], last = bends.at(-1);
  if (first < 3 || last > training.length - 4) return;
  // Adjacent residuals may describe just one switch. Only follow it
  // when both flanks, including the two bracket endpoints, support
  // parallel lines to within single-precision geometry roundoff.
  const adjacent = last === first + 1;
  if (adjacent) {
    const scale = Math.max(...training.map((r) => Math.abs(r.px)));
    const noise = Math.min(fit.maxErrorPx, scale * 2 ** -23);
    if (!possibleDrift(training.slice(0, last), noise, training.slice(last)) ||
        possibleDrift(training, 2 * fit.maxErrorPx)) return;
  }
  const left = training.slice(0, first), right = training.slice(last + 1);
  // As in scanChord, require the entire residual spread to fit
  // inside the error limit before adding training observations.
  if (chordSpread(left) > fit.maxErrorPx || chordSpread(right) > fit.maxErrorPx ||
      !possibleDrift(left, fit.maxErrorPx, right)) return;
  const scan = { trainingTimesMs: [], holdoutTimesMs: [] };
  await followBends(fit, training, diagnostics, spare, read, scan, { wide: true, shared: true, adjacent });
  if (scan.trainingTimesMs.length) return scan;
}

function offChord(a, b, c, limit) {
  const fraction = (b.ms - a.ms) / (c.ms - a.ms);
  return Math.abs(b.px - (a.px + (c.px - a.px) * fraction)) > limit;
}

// Keep abrupt moves out of the smooth scan. Repeated levels may
// support diagnostic probes, but never establish a moving leg.
export function smoothRun(rows, limit, allowTurns = false, allowRepeats = false) {
  const direction = Math.sign(rows.at(-1).px - rows[0].px);
  for (let i = 1; i < rows.length; i++) {
    const a = rows[i - 1], b = rows[i], c = rows[i + 1];
    if (b.px === a.px) {
      if (!allowRepeats) return false;
    } else if (!allowTurns && (b.px - a.px) * direction <= 0) return false;
    if (c && offChord(a, b, c, limit)) return false;
  }
  return true;
}

// A delay can end before the second seed. Project the moving run
// backwards only to choose probes, never to supply a resting position.
export function hiddenDeparture(fit, training, diagnostics) {
  const { parts, ranges, jumpBrackets, entryBracket } = fit.segments;
  if (!jumpBrackets || entryBracket || parts[0].selected !== 'linear' ||
      parts[1]?.selected !== 'steps' || training.length + 3 > 512) return;
  const [a, b] = training;
  const end = ranges[0].endIndex;
  const join = estimateArrival(training, end, fit.maxErrorPx, 1);
  if (!join?.departureBracket) return;
  const { estimatedMs, reducedMs } = join.departureBracket;
  const until = Math.min(estimatedMs, reducedMs);
  const arrival = Math.max(join.entryBracket.estimatedMs, join.entryBracket.reducedMs);
  const last = training[end], prior = training[end - 1];
  // A flat start can have little displacement but still shift a
  // steep arrival. Only sample if an outer chord disagrees.
  const early = Math.abs(b.px - a.px) * ((until - a.ms) / (b.ms - a.ms));
  const late = Math.abs(last.px - prior.px) * ((last.ms - arrival) / (last.ms - prior.ms));
  if (Math.max(early, late) <= fit.maxErrorPx) return;
  const checks = diagnostics.filter((t) => a.ms < t && t < b.ms);
  const batch = splitBracket(a.ms, until, checks, true);
  if (batch) return checkedSplit([a.ms, ...batch.times, b.ms], checks, clockTolerance(b.ms));
}

// Restrict the search to a measured approach. A later step can
// otherwise dominate every local chord and exhaust the read budget.
export async function traceApproach(fit, training, diagnostics, spare, read) {
  const { parts, ranges, jumpBrackets } = fit.segments;
  if (!jumpBrackets || !ranges?.length || parts[0].selected !== 'linear' || parts[1]?.selected !== 'steps') return;
  const end = training[ranges[0].endIndex].ms;
  const scan = { trainingTimesMs: [], holdoutTimesMs: [] };
  await followBends(fit, training, diagnostics, spare, read, scan, { wide: true, end });
  if (scan.trainingTimesMs.length) return scan;
}

async function followBends(fit, training, diagnostics, spare, read, scan, options = {}) {
  const { wide, shared, adjacent, end = Infinity } = options;
  spare -= scan.trainingTimesMs.length + scan.holdoutTimesMs.length;
  // Jitter prevents exact hold detection. Where a point departs from
  // its adjacent chord, seek both sides of the bend in complete rounds.
  while (spare >= 6 && training.length < 512) {
    const indices = new Set(), between = new Set();
    // The nearest neighbors can straddle a corner. A wider chord
    // can still expose it when each local residual is below budget.
    for (const step of wide ? [1, 2] : [1]) {
      for (let i = step; i < training.length - step; i++) {
        const a = training[i - step], b = training[i], c = training[i + step];
        if (c.ms > end) break;
        if (!offChord(a, b, c, fit.maxErrorPx)) continue;
        if (indices.has(i - 1)) between.add(i - 1);
        indices.add(i - 1);
        indices.add(i);
      }
      if (indices.size) break;
    }
    // The first and last interior readings have only one neighbor
    // on the outside. Widen the chord on the inside only.
    if (!indices.size && end !== Infinity) {
      const last = training.findIndex((r) => r.ms === end);
      if (last >= 3) {
        if (offChord(training[0], training[1], training[3], fit.maxErrorPx)) indices.add(0).add(1);
        if (offChord(training[last - 3], training[last - 1], training[last], fit.maxErrorPx))
          indices.add(last - 2).add(last - 1);
      }
    }
    if (!indices.size) break;
    const capacity = Math.min(Math.floor(spare / 6), Math.floor((512 - training.length) / 3));
    if (options.compact && indices.size > capacity && new Set(training.map((r) => r.px)).size > 3) {
      // With intermediate positions beyond the three original levels,
      // prioritize the largest changes in a partial round. Leave pairs
      // of apparent jumps to the dedicated side checks.
      const height = (i) => Math.abs(training[i + 1].px - training[i].px);
      for (const i of [...indices].sort((a, b) => height(b) - height(a)).slice(capacity)) indices.delete(i);
      if (!indices.size) break;
    } else if (indices.size > capacity) {
      // Two neighboring residuals share one bracket. If there is no
      // room for both outer splits, the middle can still hide a peak.
      if ((!shared && !(wide && indices.size === 3)) || !between.size ||
          between.size * 6 > spare || training.length + 3 * between.size > 512) break;
      for (const i of indices) if (!between.has(i)) indices.delete(i);
    }
    const gaps = [...indices].map((i) => ({
      left: training[i], right: training[i + 1], dense: 3,
      tight: adjacent && between.has(i),
    }));
    const batch = await refinePending(fit, training, gaps, diagnostics, spare, read, true);
    if (!batch) break;
    scan.trainingTimesMs.push(...batch.trainingTimesMs);
    scan.holdoutTimesMs.push(...batch.holdoutTimesMs);
    spare -= batch.trainingTimesMs.length + batch.holdoutTimesMs.length;
  }
  return scan;
}

async function refinePending(fit, training, pending, diagnostics, spare, read, fine, share = false) {
  for (const gap of pending)
    gap.checks = diagnostics.filter((t) => gap.left.ms < t && t < gap.right.ms);
  const trainingTimesMs = [], holdoutTimesMs = [];
  const width = (g) => g.right.ms - g.left.ms;
  // Budget for the new right-edge check and both sides of the center.
  // A tight budget can still support a single complete split.
  const sideBudget = fit.segments.jumpBrackets ? Math.min(spare - 6, pending.length * 3) : 0;
  while (spare >= 6 + sideBudget && pending.length) {
    pending.sort((a, b) => Number(!!b.scan) - Number(!!a.scan) || width(b) - width(a));
    if (share && !pending[0].scan) {
      const count = [48, 24, 12, 6].find((n) =>
        spare >= 2 * n * pending.length && training.length + n * pending.length <= 512);
      if (!count) break;
      for (const gap of pending) gap.dense = count;
      share = false;
    }
    const gap = pending.shift();
    const { left, right, checks } = gap;
    const batch = splitBracket(left.ms, right.ms, checks, fine, gap.dense) ??
      (gap.tight && packedSplit(left.ms, right.ms, checks));
    if (!batch || batch.times.length + batch.extra.length > spare) continue;
    const rows = [left];
    for (const ms of batch.times) {
      const point = await read(ms);
      rows.push(point);
      training.push(point);
      trainingTimesMs.push(ms);
    }
    rows.push(right);
    holdoutTimesMs.push(...batch.extra);
    spare -= batch.times.length + batch.extra.length;
    if (gap.scan || gap.noisy) {
      const all = [...checks, ...batch.extra];
      const add = (i, dense) => {
        const a = rows[i], b = rows[i + 1];
        const inside = all.filter((t) => a.ms < t && t < b.ms);
        pending.push({ left: a, right: b, dense, checks: inside });
      };
      if (gap.scan) {
        for (let i = 1; i < rows.length; i++)
          if (Math.abs(rows[i - 1].px - rows[i].px) > fit.maxErrorPx) add(i - 1, 48);
      } else {
        // Check both corners without assigning either noisy level a
        // constant position. Keep all the original jitter in the fit.
        const first = rows.findIndex((r) => Math.abs(r.px - left.px) > fit.maxErrorPx);
        const last = rows.findLastIndex((r) => Math.abs(r.px - right.px) > fit.maxErrorPx);
        const sides = new Set([first - 1, last]);
        if (spare >= sides.size * 24) for (const i of sides) add(i, 12);
      }
      continue;
    }
    // If a complete scan still sees only two levels, keep looking
    // between them for a ramp. A narrow bracket alone cannot prove a jump.
    if (gap.dense && !gap.isolated) continue;
    if (gap.isolated) gap.dense = 0;
    const next = gap.edge === 'end'
      ? rows.findLastIndex((r) => r.px !== right.px) + 1
      : rows.findIndex((r) => r.px !== left.px);
    if (gap.edge) {
      // Two batches per side bound the work even on very long holds.
      if (gap.refined || rows.some((r, i) =>
        i && (r.px - rows[i - 1].px) * (right.px - left.px) < 0)) continue;
      gap.refined = true;
    } else if (rows.slice(next).some((r) => r.px !== right.px)) {
      // A ramp or reversal contradicts a single jump. Keep the samples.
      continue;
    }
    if (gap.isolated && rows[next].ms - rows[next - 1].ms <= jumpResolutionMs) continue;
    gap.left = rows[next - 1];
    gap.right = rows[next];
    gap.checks = [...checks, ...batch.extra].filter((t) => gap.left.ms < t && t < gap.right.ms);
    pending.push(gap);
  }
  if (!trainingTimesMs.length) return;
  training.sort((a, b) => a.ms - b.ms);
  // Recheck the new leading edges as well as the old ones.
  const prior = new Set(diagnostics);
  diagnostics.push(...holdoutTimesMs);
  if (!fine) checkUnlocatedSteps(training, diagnostics, [], spare);
  diagnostics.sort((a, b) => a - b);
  return { trainingTimesMs, holdoutTimesMs: diagnostics.filter((t) => !prior.has(t)) };
}

// A check just before the first new reading can now lie on the same
// side as that reading. Probe the actual prediction on both sides.
export function checkCentered(segments, diagnostics, spare) {
  const planned = [], unchecked = [];
  if (segments.reasons?.some((r) => r === 'centered-step-brackets' || r === 'refined-step-brackets')) {
    for (const { before, after, estimatedMs } of segments.jumpBrackets) {
      if (estimatedMs === after.ms) continue;
      const span = joinProbeSpan(estimatedMs);
      for (const ms of [estimatedMs - span, estimatedMs + span]) {
        if (diagnostics.includes(ms)) continue;
        const tolerance = clockTolerance(ms);
        if (
          planned.length >= spare ||
          ms - before.ms <= tolerance ||
          after.ms - ms <= tolerance ||
          diagnostics.some((t) => Math.abs(ms - t) <= tolerance)
        ) {
          unchecked.push(ms);
          continue;
        }
        diagnostics.push(ms);
        planned.push(ms);
      }
    }
    diagnostics.sort((a, b) => a - b);
  }
  return { planned, unchecked };
}

// A nearly resolved jump can lack room for the ordinary symmetric
// probes. Keep all their clocks, then search nearby quarter points for
// three insertions with a disjoint check in every resulting interval.
function compactSplit(a, b, checks) {
  const span = b - a, tolerance = clockTolerance(b);
  if (span <= 8 * tolerance) return;
  const margin = tolerance + 2 * Number.EPSILON * b;
  const times = [];
  for (let i = 1; i <= 3; i++) {
    const previous = times.at(-1) ?? a;
    let ms = Math.min(a + span * (i / 4), b - (4 - i) * 2 * margin);
    ms = Math.max(previous + 2 * margin, ms);
    for (const t of checks) {
      if (Math.abs(t - ms) > tolerance) continue;
      ms = t - margin >= previous + 2 * margin && t >= ms ? t - margin : t + margin;
    }
    if (ms - previous <= 2 * tolerance || b - ms <= (4 - i) * 2 * tolerance ||
        checks.some((t) => Math.abs(t - ms) <= tolerance)) return;
    times.push(ms);
  }
  const cuts = [a, ...times, b];
  return checkedSplit(cuts, checks, tolerance);
}

function checkedSplit(cuts, checks, tolerance) {
  // At a large origin even the midpoint itself can round too close
  // to one endpoint. Decline this optional batch before any reads.
  for (let i = 1; i < cuts.length; i++) {
    const left = cuts[i - 1], right = cuts[i];
    const mid = left + (right - left) / 2;
    if (mid - left <= tolerance || right - mid <= tolerance) return;
  }
  return completeSplit(cuts, checks);
}

// Work backwards first. A locally valid quarter point may leave
// no legal place for a later training read around the retained checks.
function packedSplit(a, b, checks) {
  const tolerance = clockTolerance(b);
  const margin = tolerance + 4 * Number.EPSILON * b;
  if (b - a <= 8 * margin) return;
  const cuts = [a, 0, 0, 0, b];
  for (let i = 3; i > 0; i--) {
    let latest = cuts[i + 1] - 2 * margin;
    for (let j = checks.length - 1; j >= 0; j--)
      if (Math.abs(latest - checks[j]) <= tolerance) latest = checks[j] - margin;
    cuts[i] = latest;
  }
  for (let i = 1; i <= 3; i++) {
    let ms = Math.max(cuts[i - 1] + 2 * margin, a + (b - a) * (i / 4));
    for (const t of checks)
      if (Math.abs(ms - t) <= tolerance) ms = t + margin;
    cuts[i] = Math.min(ms, cuts[i]);
    if (checks.some((t) => Math.abs(t - cuts[i]) <= tolerance)) return;
  }
  return checkedSplit(cuts, checks, tolerance);
}

export async function tightenJumps(segments, training, diagnostics, spare, read, packed = false) {
  if (!segments.reasons?.includes('refined-step-brackets')) return;
  return splitJumps(segments, training, diagnostics, spare, read, packed);
}

export async function splitJumps(segments, training, diagnostics, spare, read, packed) {
  const trainingTimesMs = [], holdoutTimesMs = [];
  const width = (g) => g.after.ms - g.before.ms;
  for (const { before, after } of [...segments.jumpBrackets].sort((a, b) => width(b) - width(a))) {
    if (spare < 6) break;
    const checks = diagnostics.filter((t) => before.ms < t && t < after.ms);
    const split = (packed ? packedSplit : compactSplit)(before.ms, after.ms, checks);
    if (!split || split.times.length + split.extra.length > spare) continue;
    for (const ms of split.times) training.push(await read(ms));
    trainingTimesMs.push(...split.times);
    holdoutTimesMs.push(...split.extra);
    spare -= split.times.length + split.extra.length;
  }
  if (!trainingTimesMs.length) return;
  training.sort((a, b) => a.ms - b.ms);
  diagnostics.push(...holdoutTimesMs);
  diagnostics.sort((a, b) => a - b);
  return { trainingTimesMs, holdoutTimesMs };
}

// A dense ramp scan can still leave just one large change between
// slowly varying levels. Subdivide only that gap, stopping as soon
// as an intermediate position contradicts a single abrupt change.
export async function narrowTransition(rows, checks, spare, limit, read) {
  if (spare < 6) return;
  const index = rows.findIndex((r, i) => i && Math.abs(r.px - rows[i - 1].px) > 2 * limit);
  if (index < 3 || index > rows.length - 3 ||
      rows.some((r, i) => i && i !== index && Math.abs(r.px - rows[i - 1].px) > limit)) return;
  let left = rows[index - 1], right = rows[index];
  const trainingTimesMs = [], holdoutTimesMs = [];
  while (spare >= 6) {
    const inside = checks.filter((t) => left.ms < t && t < right.ms);
    const split = splitBracket(left.ms, right.ms, inside, true) ?? compactSplit(left.ms, right.ms, inside);
    if (!split) break;
    const points = [left];
    for (const ms of split.times) {
      const point = await read(ms);
      rows.push(point);
      points.push(point);
    }
    points.push(right);
    checks.push(...split.extra);
    trainingTimesMs.push(...split.times);
    holdoutTimesMs.push(...split.extra);
    spare -= split.times.length + split.extra.length;
    const next = points.findIndex((r) => Math.abs(r.px - left.px) > limit);
    if (next < 1 || points.slice(next).some((r) => Math.abs(r.px - right.px) > limit)) break;
    left = points[next - 1];
    right = points[next];
    if (Math.abs(right.px - left.px) <= 2 * limit) break;
  }
  if (!trainingTimesMs.length) return;
  rows.sort((a, b) => a.ms - b.ms);
  checks.sort((a, b) => a - b);
  return { trainingTimesMs, holdoutTimesMs };
}

// Falsify a straight ramp between holds where a short return could
// escape the training reads. Rank gaps by the predicted travel, without
// looking at any diagnostic positions. A small gap cannot prove rest.
export function rampChecks(segments, requests, spare, limit) {
  if (!spare || !segments.reasons?.includes('estimated-keyframes')) return [];
  const clock = [...requests].sort((a, b) => a - b);
  const gaps = [], times = [];
  function consider(a, b, speed) {
    const ms = a + (b - a) / 2;
    const travel = (b - a) * speed;
    if (travel > 2 * limit && ms - a > clockTolerance(b) && b - ms > clockTolerance(b))
      gaps.push({ a, b, ms, speed, travel });
  }
  for (const [i, part] of segments.parts.entries()) {
    if (part.selected !== 'linear' || part.linear.stops.length !== 2 ||
        segments.parts[i - 1]?.selected !== 'hold' ||
        segments.parts[i + 1]?.selected !== 'hold') continue;
    const speed = Math.abs(part.toPx - part.fromPx) / part.durationMs;
    const end = part.startMs + part.durationMs;
    for (let j = 1; j < clock.length; j++) {
      const a = Math.max(clock[j - 1], part.startMs), b = Math.min(clock[j], end);
      if (b > a) consider(a, b, speed);
    }
  }
  while (gaps.length && times.length < spare) {
    let best = 0;
    for (let i = 1; i < gaps.length; i++)
      if (gaps[i].travel > gaps[best].travel) best = i;
    const [{ a, b, ms, speed }] = gaps.splice(best, 1);
    times.push(ms);
    consider(a, ms, speed);
    consider(ms, b, speed);
  }
  return times;
}
