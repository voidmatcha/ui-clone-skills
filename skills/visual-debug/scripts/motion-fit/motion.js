import { recordedClock, auditReadbacks } from './readback.js';
import {
  fitObservedPlateaus,
  stepCuts,
  pulseCuts,
  stepTail,
  stepClockAmbiguity,
  sourceStepAmbiguity,
  plateauTurns,
  alignProgress,
  calibrateGrid,
  consistentPeriods,
  consistentHeldGrid,
  joinStaircases,
  jumpResolutionMs,
  fitSteps,
} from './steps.js';
import { readSourceClock } from './clock.js';
import { gapCoverage, matchSchedule, scanIntervals } from './schedule.js';
import { fitLinear, insertCorner, measureStops, refineArc } from './linear.js';
import { estimateKeyframes } from './keyframes.js';
import {
  approachHold,
  estimateArrival,
  estimateDepartureLeg,
  estimateLegs,
  legTolerance,
  nearLevelCubic,
  sourceLegs,
} from './legs.js';
import { fitShortLeg } from './cubic.js';
import { readTrack } from './track.js';
import { fitSpring } from './spring.js';
import { splitMotion } from './segments.js';
import { playback, samplePlayback, matchesStepLevels } from './playback.js';
import { compareMotion } from './compare.js';
import { analyzeTrack, analyzeFold } from './single.js';
import { refuse } from './samples.js';

// A pair of fitted curves can agree at the join but diverge on the
// approach. Compare the two plans without using any withheld positions.
function selectTurn(rows, base, split, checked) {
  if (split.ranges.length > 32) return checked;
  const observed = fitParts(rows, base, split);
  if (observed.status !== 'segmented') return checked;
  const values = rows.map((r) => r.px);
  const tolerance = legTolerance(Math.max(...values) - Math.min(...values), base.maxErrorPx);
  // Do not move a measured reversal on the strength of a sub-tolerance gain.
  if (observed.maxErrorPx - checked.maxErrorPx <= tolerance || observed.rmsePx < checked.rmsePx)
    return observed;
  const plan = (segments) => playback({ ...base, selected: 'segments', segments });
  const prior = plan(observed),
    proposed = plan(checked);
  for (let i = 1; i < rows.length; i++) {
    const left = rows[i - 1].ms,
      gap = rows[i].ms - left;
    for (const fraction of [0.25, 0.5, 0.75]) {
      const ms = left - base.startMs + gap * fraction;
      if (Math.abs(samplePlayback(prior, ms) - samplePlayback(proposed, ms)) > base.maxErrorPx)
        return checked;
    }
  }
  return observed;
}

function estimateStepTail(rows, base, timed) {
  const start = rows[1].px === rows[0].px ? rows.findIndex((r) => r.px !== rows[0].px) : 0;
  if (start < 0) return null;
  const index = rows.findIndex((r, i) => i >= start && r.px === rows[i + 1]?.px);
  if (index < 0 || rows.length - index < 7) return null;
  const heldEnd = rows.at(-2).px === rows.at(-1).px;
  if (heldEnd && timed?.parts?.at(-1)?.selected !== 'hold') return null;
  const join = estimateArrival(rows, index, base.maxErrorPx, start, heldEnd ? 'cubic' : undefined);
  if (!join) return null;
  const tail = !heldEnd && stepTail(rows.slice(index), join.entryBracket, base.maxErrorPx);
  const candidate = {
    status: 'segmented',
    reasons: ['estimated-keyframes', 'independent-leg-easing', 'bracketed-steps'],
    entryBracket: join.entryBracket,
    ranges: [{ startIndex: start, endIndex: index - 1 }],
    parts: [join.curve],
  };
  if (join.departureBracket) {
    candidate.departureBracket = join.departureBracket;
    candidate.ranges.unshift({ startIndex: 0, endIndex: start - 1 });
    candidate.parts.unshift({
      selected: 'hold', hold: { css: 'linear' },
      fromPx: rows[0].px, toPx: rows[0].px,
      startMs: rows[0].ms, durationMs: join.curve.startMs - rows[0].ms,
    });
  }
  if (tail) {
    candidate.reasons.push('estimated-step-grid');
    candidate.jumpBrackets = tail.jumpBrackets;
    candidate.ranges.push({ startIndex: index, endIndex: rows.length - 1 });
    candidate.parts.push(tail.part);
  } else {
    // Uneven or reversing jumps need their own narrow brackets. Extend
    // the first hold back to the arrival without moving any observed cut.
    const brackets = timed?.jumpBrackets;
    // A narrow jump can expose plateau boundaries on the approach.
    // Its observed leading hold then occupies a separate part. Replace
    // only the approach, retaining every measured staircase boundary.
    const leadingHold = join.departureBracket && timed?.parts?.[0]?.selected === 'hold' &&
      timed.ranges[0].endIndex === start - 1;
    const tailStart = leadingHold ? 2 : 1;
    if (
      !brackets ||
      brackets.length < 3 ||
      brackets.some(({ before, after }) => after.ms - before.ms > jumpResolutionMs) ||
      timed.parts.length !== brackets.length + tailStart + Number(heldEnd) ||
      timed.ranges[tailStart].startIndex !== index ||
      timed.parts.slice(tailStart, tailStart + brackets.length)
        .some((p) => p.selected !== 'steps' || p.steps.count !== 1)
    ) return null;
    const { estimatedMs: startMs, reducedMs } = join.entryBracket;
    const durationMs = brackets[0].estimatedMs - startMs;
    if (!(durationMs > 0) || Math.abs(startMs - reducedMs) > durationMs / 100) return null;
    for (const reason of ['centered-step-brackets', 'refined-step-brackets', 'estimated-step-period'])
      if (timed.reasons.includes(reason)) candidate.reasons.push(reason);
    candidate.jumpBrackets = brackets;
    candidate.ranges.push(...timed.ranges.slice(tailStart));
    candidate.parts.push({ ...timed.parts[tailStart], startMs, durationMs }, ...timed.parts.slice(tailStart + 1));
  }
  const checked = scoreSegments(rows, base, candidate, Math.min(0.03, base.maxErrorPx));
  return checked.status === 'segmented' ? checked : null;
}

// Later measured jumps need not mark the arrival at their first level.
// Keep every jump and any measured departure on the retained clock.
function markedArrival(rows, base, split, measured) {
  if (!measured.length) return null;
  const { parts, ranges, jumpBrackets } = split;
  const [hold, movement, step, next] = parts;
  if (
    !jumpBrackets || jumpBrackets.length < 3 ||
    jumpBrackets.some(({ before, after }) => after.ms - before.ms > jumpResolutionMs) ||
    hold.selected !== 'hold' || movement?.selected !== 'linear' || movement.linear.stops.length <= 2 ||
    step?.selected !== 'steps' || step.steps.count !== 1 || step.steps.css !== 'steps(1, end)' ||
    next?.startMs !== jumpBrackets[0].estimatedMs
  ) return null;
  const { startIndex: a, endIndex: b } = ranges[1];
  if (
    a < 1 || ranges[0].endIndex !== a || ranges[2].startIndex !== b ||
    rows[a].ms !== movement.startMs || rows[b].ms !== step.startMs ||
    rows[b].px !== rows[b + 1]?.px || measured.at(-1) <= step.startMs ||
    measured.some((ms) => ms <= step.startMs && ms !== movement.startMs)
  ) return null;
  const anchored = measured.includes(movement.startMs);
  const join = anchored
    ? estimateArrival(rows.slice(a, b + 1), b - a, base.maxErrorPx)
    : estimateArrival(rows, b, base.maxErrorPx, a + 1);
  if (join?.curve.selected !== 'cubic') return null;
  const { curve, entryBracket, departureBracket } = join;
  const { estimatedMs: startMs, reducedMs } = entryBracket;
  const durationMs = next.startMs - startMs;
  if (!(durationMs > 0) || Math.abs(startMs - reducedMs) > durationMs / 100) return null;
  const candidate = {
    ...split,
    entryBracket,
    ...(departureBracket ? { departureBracket } : {}),
    reasons: [...split.reasons, 'estimated-keyframes', 'independent-leg-easing', 'uncertain-hold-edge'],
    parts: [
      { ...hold, durationMs: curve.startMs - hold.startMs },
      curve,
      { ...step, startMs, durationMs },
      ...parts.slice(3),
    ],
    ranges: [ranges[0], { startIndex: anchored ? a : a + 1, endIndex: b - 1 }, ...ranges.slice(2)],
  };
  const checked = scoreSegments(rows, base, candidate, Math.min(0.03, base.maxErrorPx));
  return checked.status === 'segmented' ? checked : null;
}

// A later jump can hide an earlier reversal. Project both ends of each
// moving leg twice, and preserve the measured hold and every later part.
function refineHeldApproach(rows, base, fit) {
  if (base.pixelStep || fit.status !== 'segmented' || !fit.reasons.includes('directional-reversal'))
    return fit;
  const { parts, ranges } = fit;
  const [first, second, hold] = parts;
  if (
    hold?.selected !== 'hold' || first.selected !== 'linear' || second.selected !== 'linear' ||
    first.linear.stops.length <= 2 || second.linear.stops.length <= 2
  )
    return fit;
  const peak = ranges[0].endIndex;
  const end = ranges[1].endIndex;
  const start = rows.findIndex((r) => r.px !== rows[0].px);
  if (start < 2 || end - peak < 6 || rows[end].px !== rows[end + 1]?.px) return fit;
  const returning = rows.slice(peak, end + 1);
  const offset = returning.findIndex((r) => r.px !== rows[peak].px);
  if (offset < 1 || (rows[peak].px - rows[0].px) * (rows[end].px - rows[peak].px) >= 0) return fit;
  const outward = estimateArrival(rows, peak, base.maxErrorPx, start);
  if (!outward?.departureBracket) return fit;
  const back = estimateArrival(returning, end - peak, base.maxErrorPx, offset, 'line');
  if (!back?.departureBracket) return fit;
  for (const leg of [outward, back]) {
    const { estimatedMs, reducedMs } = leg.entryBracket;
    if (Math.abs(estimatedMs - reducedMs) > leg.curve.durationMs / 100) return fit;
  }
  const candidate = {
    ...fit,
    reasons: [...new Set([...fit.reasons, 'estimated-keyframes', 'independent-leg-easing', 'uncertain-hold-edge'])],
    departureBrackets: [outward.departureBracket, back.departureBracket],
    entryBrackets: [outward.entryBracket, back.entryBracket],
    parts: [
      heldPart(first.startMs, outward.curve.startMs, first.fromPx),
      outward.curve,
      heldPart(outward.entryBracket.estimatedMs, back.curve.startMs, first.toPx),
      back.curve,
      heldPart(back.entryBracket.estimatedMs, rows[ranges[2].endIndex].ms, hold.toPx),
      ...parts.slice(3),
    ],
    ranges: [
      { startIndex: 0, endIndex: start - 1 },
      { startIndex: start, endIndex: peak - 1 },
      { startIndex: peak, endIndex: peak + offset - 1 },
      { startIndex: peak + offset, endIndex: end - 1 },
      ...ranges.slice(2),
    ],
  };
  const checked = scoreSegments(rows, base, candidate, base.maxErrorPx);
  return checked.status === 'segmented' && checked.rmsePx <= fit.rmsePx && checked.maxErrorPx <= fit.maxErrorPx
    ? checked
    : fit;
}

function segmentPlan(rows, base) {
  const { pixelStep, maxErrorPx } = base;
  const split = splitMotion(rows, { pixelStep });
  // A decaying shape alone cannot rule out a sequence of CSS movements.
  // Actual spring fits already won in solve. Try the simpler shared clock first.
  const nonlinear = base.selected === 'linear' && base.linear.stops.length > 2;
  if (
    split.status === 'segmented' ||
    split.reason === 'decaying-oscillation' ||
    (split.reason === 'no-separate-motion' && nonlinear)
  ) {
    const estimated = estimateKeyframes(rows, base) ?? estimateLegs(rows, base);
    const offGrid = estimated?.parts.slice(1).some((part) => !rows.some((row) => row.ms === part.startMs));
    if (estimated && (offGrid || split.status === 'insufficient')) {
      const checked = scoreSegments(rows, base, estimated, Math.min(0.03, maxErrorPx));
      if (checked.status === 'segmented')
        return estimated.reasons.includes('estimated-turn') && split.status === 'segmented'
          ? selectTurn(rows, base, split, checked)
          : checked;
    }
  }
  if (split.status === 'insufficient') return split;
  if (split.ranges.length > 32) return refuse('too-many-parts');
  const candidate = fitParts(rows, base, split);
  if (base.selected || pixelStep || candidate.reason !== 'unsupported-part') return candidate;

  // Equal endpoints cannot normalize a nonconstant range. Retry only
  // an otherwise unsupported track, splitting at the largest measured
  // excursion. Keep both sides, including small variations on a hold.
  const ranges = [];
  for (const { startIndex, endIndex } of split.ranges) {
    let peak = startIndex;
    const level = rows[startIndex].px;
    if (startIndex > 0 && endIndex < rows.length - 1 && rows[endIndex].px === level) {
      for (let i = startIndex + 1; i < endIndex; i++)
        if (Math.abs(rows[i].px - level) > Math.abs(rows[peak].px - level)) peak = i;
    }
    if (peak !== startIndex) ranges.push({ startIndex, endIndex: peak });
    ranges.push({ startIndex: peak, endIndex });
  }
  const returning = ranges.length !== split.ranges.length;
  if (ranges.length > 32 || (!returning && !split.reasons.includes('internal-hold'))) return candidate;
  const reason = returning ? 'internal-return' : 'uncertain-hold-edge';
  const retry = fitParts(rows, base, { ...split, ranges, reasons: [...split.reasons, reason] });
  return retry.status === 'segmented' ? retry : candidate;
}

// A delayed staircase has no observed start. Under a common period,
// any pair of jump brackets bounds every other cut by interpolation
// or extrapolation. The turn also has independent return-side bounds.
function outboundBounds(rows, jumps, count, turnLo, turnHi) {
  if (count < 4) return;
  const outward = jumps.slice(0, count);
  const height = outward[0].right.px - outward[0].left.px;
  for (const [i, { left, right, index }] of outward.entries()) {
    const next = jumps[i + 1];
    if (
      Math.abs(right.px - left.px - height) > Math.abs(height) * 1e-5 ||
      right.ms - left.ms > jumpResolutionMs ||
      next.left.ms - right.ms <= jumpResolutionMs ||
      rows.slice(index, next.index).some((r) => r.px !== right.px)
    )
      return;
  }
  const limits = outward.map(({ left, right }) => ({ lo: left.ms, hi: right.ms }));
  const turn = limits.at(-1);
  turn.lo = Math.max(turn.lo, turnLo);
  turn.hi = Math.min(turn.hi, turnHi);
  if (turn.lo >= turn.hi) return;
  const bounds = limits.map((b) => ({ ...b }));
  // stepCuts caps the entire recording at 64 jumps. Check feasibility
  // before changing any estimate, including the one at the turn.
  let lower = 0,
    upper = Infinity;
  for (let i = 0; i < count; i++) {
    for (let j = i + 1; j < count; j++) {
      const a = limits[i],
        b = limits[j];
      lower = Math.max(lower, (b.lo - a.hi) / (j - i));
      upper = Math.min(upper, (b.hi - a.lo) / (j - i));
      if (lower >= upper) return;
      for (let k = 0; k < count; k++) {
        if (k === i || k === j) continue;
        const u = (k - i) / (j - i);
        // A negative coefficient exchanges the two ends of a bracket.
        const lo = (1 - u) * (k > j ? a.hi : a.lo) + u * (k < i ? b.hi : b.lo);
        const hi = (1 - u) * (k > j ? a.lo : a.hi) + u * (k < i ? b.lo : b.hi);
        bounds[k].lo = Math.max(bounds[k].lo, lo);
        bounds[k].hi = Math.min(bounds[k].hi, hi);
      }
    }
  }
  if (lower > 100 * jumpResolutionMs && bounds.every(({ lo, hi }) => lo < hi)) return bounds;
}

// A reversal followed by equal steps can constrain the period without
// identifying the exact switch. Completion may precede the recording
// endpoint slightly. Leave that jump alone and intersect only the
// preceding measured brackets, counting periods back from the end.
function constrainReturn(rows, jumps, cuts) {
  const end = rows.at(-1).ms;
  const last = jumps.at(-1);
  if (jumps.length < 5 || end - last.left.ms > jumpResolutionMs) return;
  // A completed plateau can end before the recording does. Only use
  // the recording end if the final bracket still supports that time
  // or a browser completion up to one microsecond earlier.
  if (end - last.right.ms > 0.001 + 16 * Number.EPSILON * end) return;
  if (rows.slice(last.index).some((r) => r.px !== last.right.px)) return;
  const height = last.right.px - last.left.px;
  let start = jumps.length - 1;
  while (start > 0) {
    const { left, right } = jumps[start - 1];
    if (right.px !== jumps[start].left.px) return;
    if (Math.abs(right.px - left.px - height) > Math.abs(height) * 1e-5) break;
    start--;
  }
  if (!start || jumps.length - start < 4) return;
  const turn = jumps[start - 1];
  if ((turn.right.px - turn.left.px) * height >= 0) return;
  const train = jumps.slice(start - 1, -1);
  let lower = 0,
    upper = Infinity;
  for (const [i, { left, right, index }] of train.entries()) {
    const k = train.length - i;
    const next = jumps[start + i];
    if (
      right.ms - left.ms > jumpResolutionMs ||
      next.left.ms - right.ms <= jumpResolutionMs ||
      rows.slice(index, next.index).some((r) => r.px !== right.px)
    )
      return;
    lower = Math.max(lower, (end - right.ms) / k);
    upper = Math.min(upper, (end - left.ms) / k);
  }
  if (!(lower < upper) || lower <= 100 * jumpResolutionMs) return;
  // Project each independent estimate only as far as necessary. Keep
  // the full measured interval and allow for rounding at both limits.
  const slack = 16 * Number.EPSILON * end;
  // Propagate a tighter shared turn back into the return period.
  const count = train.length;
  const outbound = outboundBounds(rows, jumps, start, end - count * upper, end - count * lower);
  if (outbound) {
    lower = Math.max(lower, (end - outbound.at(-1).hi) / count);
    upper = Math.min(upper, (end - outbound.at(-1).lo) / count);
  }
  let changed = false;
  for (let i = outbound ? 0 : start - 1; i < jumps.length - 1; i++) {
    const { left, right, index } = jumps[i];
    // Preserve independently supported trains. A lone local estimate
    // or first new reading can still contradict the common period.
    if (!cuts.has(index) && (jumps[i].periodMs || jumps[i].estimatedPeriod)) continue;
    const k = jumps.length - 1 - i;
    const range = outbound?.[i];
    const lo = Math.max(left.ms, (range?.lo ?? end - k * upper) - slack);
    const hi = Math.min(right.ms, (range?.hi ?? end - k * lower) + slack);
    const previous = cuts.get(index) ?? jumps[i].atMs ?? right.ms;
    const estimate = Math.min(hi, Math.max(lo, previous));
    if (estimate > left.ms && estimate <= right.ms && estimate !== previous) {
      cuts.set(index, estimate);
      changed = true;
    }
  }
  return changed;
}

// Preserve the first estimate while it is consistent with all readings.
// Rebuild the earlier brackets from this fold's training data alone.
// Crossing the old estimate only moves it to the nearest supported side.
function refineCuts(rows, jumps, extra) {
  const earlier = rows.filter((r) => !extra.has(r.ms));
  const original = stepCuts(earlier, []);
  if (!original.length || original.some((g) => g.atMs !== undefined)) return;
  // Only a return with two unsupported centers can use endpoint
  // refinement. A fold may retain support on just one side.
  const endpoints = original.length === 2 &&
    (original[0].right.px - original[0].left.px) * (original[1].right.px - original[1].left.px) < 0 &&
    original.every(({ index: j, left, right }) => right.ms - left.ms <= jumpResolutionMs &&
      earlier[j - 2]?.px === left.px && earlier[j + 1]?.px === right.px &&
      earlier[j + 1].ms - earlier[j - 2].ms > jumpResolutionMs);
  const cuts = new Map();
  for (const { index, left, right, atMs, inferredJoin } of jumps) {
    if (atMs !== undefined && !inferredJoin) continue;
    // Omission can leave a different jump without two plateau samples.
    // Match each surviving bracket by containment, never by ordinal.
    const prior = original.find((g) => g.left.ms <= left.ms && right.ms <= g.right.ms);
    if (!prior || prior.left.px !== left.px || prior.right.px !== right.px) continue;
    const { index: j, left: a, right: b } = prior;
    if (earlier[j - 2]?.px !== a.px || earlier[j + 1]?.px !== b.px) continue;
    if (earlier[j + 1].ms - earlier[j - 2].ms > jumpResolutionMs) {
      // No midpoint was supported on this fold's earlier clock.
      // Keep the first observation on the new level as the estimate.
      if (endpoints) cuts.set(index, right.ms);
      continue;
    }
    const center = a.ms + (b.ms - a.ms) / 2;
    const lower = left.ms + 16 * Number.EPSILON * left.ms;
    if (a.ms < center && center < b.ms && lower > left.ms)
      cuts.set(index, Math.min(right.ms, center > left.ms ? center : lower));
  }
  return cuts.size ? cuts : undefined;
}

// Break only at observed positions. A supplied keyframe is a timing hint,
// never permission to invent its position or drop the surrounding samples.
function timedParts(rows, base, supplied, missing = [], source, leadingHold, approaches, track) {
  // A delay or timing marker cannot turn a static trace into motion.
  if (rows.every((r) => r.px === rows[0].px)) return null;
  const initial = base.pixelStep ? [] : stepCuts(rows, supplied, missing, approaches);
  const refined = track?.fineTimes && refineCuts(rows, initial, track.fineTimes);
  const anchors = [
    ...supplied,
    ...initial.filter((g) => g.inferredJoin && !refined?.has(g.index)).map((g) => g.atMs),
  ];
  const turns = initial.length && anchors.length ? plateauTurns(rows, anchors) : [];
  // Determine plateau turns before projecting any fallback estimates.
  const constrained = refined && !track.provisional && constrainReturn(rows, initial, refined);
  const times = [...supplied, ...turns].sort((a, b) => a - b);
  const markers = supplied.some((ms) => ms !== leadingHold) ? ['measured-keyframes'] : [];
  if (leadingHold !== undefined) markers.push('observed-leading-hold');
  if (turns.length) markers.push('observed-plateau-boundaries');
  // Keep a measured plateau turn as a partition, but do not let the
  // first retained sample reset a grid supported by a missing join.
  const gridAnchors = times.filter((ms) => {
    if (!turns.includes(ms)) return true;
    const i = rows.findIndex((r) => r.ms === ms);
    return !initial.some((g) => g.sourceGrid?.some((t) => rows[i - 1].ms < t && t < ms && ms <= g.left.ms));
  });
  let jumps = turns.length ? stepCuts(rows, gridAnchors, missing, approaches) : initial;
  if (source && !base.pixelStep && jumps.length < 2) jumps = pulseCuts(rows, source) ?? jumps;
  if (missing.length && !jumps.some((g) => g.sourceGrid || (source && g.sourceMs !== undefined))) return null;
  if (!times.length && !jumps.length) return null;
  const cuts = new Set([0, rows.length - 1]);
  const hints = new Set(times);
  for (let i = 0; i < rows.length; i++) if (hints.has(rows[i].ms)) cuts.add(i);
  const measured = source && calibrateGrid(jumps, source);
  if (source) joinStaircases(rows, jumps, source);
  const calibrated = jumps;
  // Give a complete staircase precedence over individual transitions.
  // Splitting the staircase can otherwise turn its last jump into a ramp
  // when the next movement starts directly at the endpoint.
  if (jumps.length) {
    const compact = times.length ? partition(cuts, markers) : splitMotion(rows);
    if (compact.status === 'segmented' && compact.ranges.length <= 128) {
      const candidate = fitParts(rows, base, compact);
      if (candidate.status === 'segmented') {
        // Keep each fully supported staircase intact even if another
        // movement needs its own individually bracketed transitions.
        // A calibrated range must retain all its cuts, including the
        // terminal one. Dropping just that cut can create a final ramp.
        const remaining = jumps.filter(
          ({ index, sourceMs }) =>
            (source && sourceMs !== undefined) ||
            !compact.ranges.some(
              ({ startIndex, endIndex }, i) =>
                startIndex < index &&
                index <= endIndex &&
                candidate.parts[i].selected === 'steps' &&
                !jumps.some((g) => g.clockCut && g.sourceGrid && startIndex < g.index && g.index <= endIndex),
            ),
        );
        if (!remaining.length)
          return source && base.startMs === 0
            ? timedStaircases(rows, base, candidate, jumps, source.times)
            : candidate;
        if (times.length) jumps = remaining;
      }
    }
  }
  for (const { index, left, delayedStart } of jumps) {
    cuts.add(index);
    let start = index - 1;
    while (start && rows[start - 1].px === left.px) start--;
    // A keyframe still on the previous plateau is covered by that
    // plateau. Do not emit a separate near-zero duration animation.
    if (start < index - 1 && hints.has(left.ms)) cuts.delete(index - 1);
    if (delayedStart !== undefined) {
      const marker = rows.findIndex((row) => row.ms === delayedStart);
      if (marker > start) cuts.delete(marker);
    }
    cuts.add(start);
  }
  if (cuts.size < 3 && !jumps.length) return null;
  const reasons = markers;
  if (jumps.length) reasons.push('bracketed-steps');
  if (jumps.some((g) => g.afterJoin)) reasons.push('estimated-after-keyframe');
  if (jumps.some((g) => g.beforeJoin)) reasons.push('measured-before-keyframe');
  if (jumps.some((g) => g.inferredJoin)) reasons.push('estimated-step-boundary');
  if (constrained || jumps.some((g) => g.estimatedPeriod)) reasons.push('estimated-step-period');
  if (jumps.some((g) => g.estimatedTerminal)) reasons.push('estimated-terminal-step');
  if (jumps.some((g) => !g.afterJoin && !g.inferredJoin && g.atMs !== undefined))
    reasons.push('estimated-step-grid');
  const split = partition(cuts, reasons);
  const progressCuts = alignProgress(jumps, source, rows);
  if (progressCuts.length) {
    split.progressCuts = progressCuts;
    reasons.push('source-progress');
  }
  const gridTimes = [...new Set(jumps.flatMap((g) => g.sourceGrid ?? []))];
  if (gridTimes.length) {
    split.gridTimesMs = gridTimes;
    reasons.push('source-timed-grid');
  }
  const jumpTimes = new Map();
  if (jumps.length) {
    // For one unknown switch in (a, b], the midpoint minimizes worst-case
    // timing error. Require repeated levels on both sides within the same
    // resolution window. A terminal cut or an anchored grid stays intact.
    const unmarked = !times.length && !source && !missing.length && jumps.every((g) => g.atMs === undefined);
    split.jumpBrackets = jumps.map(({ left, right, atMs, index }) => {
      let estimatedMs = atMs ?? right.ms;
      const a = rows[index - 2], b = rows[index + 1];
      if (unmarked && a?.px === left.px && b?.px === right.px && b.ms - a.ms <= jumpResolutionMs) {
        const center = left.ms + (right.ms - left.ms) / 2;
        if (left.ms < center && center < right.ms) estimatedMs = center;
      }
      estimatedMs = refined?.get(index) ?? estimatedMs;
      jumpTimes.set(index, estimatedMs);
      return { before: left, after: right, estimatedMs };
    });
    if (refined) reasons.push('refined-step-brackets');
    else if (unmarked && split.jumpBrackets.some((b) => b.estimatedMs !== b.after.ms))
      reasons.push('centered-step-brackets');
  }
  // Keep joins inferred from positions or jump brackets unchanged.
  // Only measured keyframes can anchor a leg for further reduction.
  const anchored = !jumps.length && !turns.length && leadingHold === undefined && supplied.length > 0;
  let candidate = fitParts(rows, base, split, jumpTimes, anchored);
  if (source && base.startMs === 0 && candidate.status === 'segmented' && missing.length) {
    const estimate = calibrated.find((g) => g.join)?.join;
    if (estimate) candidate = splitStepJoin(rows, base, candidate, estimate);
  }
  // A separate jump should not discard calibrated interior staircases.
  // Require a marker that distinguishes the timebase for interior
  // legs. Keep unsupported levels compact.
  if (source && base.startMs === 0 && candidate.status === 'segmented' && jumps !== calibrated) {
    const { times } = source;
    const exactEnd = candidate.parts.at(-1).steps?.maxErrorPx === 0;
    if (measured || exactEnd) {
      const anchors = measured ? times : times.slice(-2);
      return timedStaircases(rows, base, candidate, calibrated, anchors, measured ?? 'terminal');
    }
  }
  return candidate;
}

// Split the retained bracket without inserting an observation. The
// intermediate value is a prediction, never a measured source position.
function splitStepJoin(rows, base, candidate, { ms, enter, exit, index, px }) {
  const i = candidate.ranges.findIndex((r) => r.endIndex === index);
  const part = candidate.parts[i];
  const cut = candidate.progressCuts?.find((c) => c.ms === ms && c.side === 'before');
  if (
    !cut ||
    part?.steps?.count !== 1 ||
    !Number.isFinite(px) ||
    px === part.fromPx ||
    px === part.toPx ||
    candidate.ranges[i].startIndex >= index - 1 ||
    !(part.startMs < enter && enter <= ms && ms < exit && exit < rows[index].ms) ||
    candidate.parts[i + 1]?.startMs !== cut.estimatedMs
  )
    return candidate;
  const parts = candidate.parts.slice();
  const next = parts[i + 1];
  if (next.selected !== 'steps' || next.steps.count !== 1) return candidate;
  parts[i + 1] = { ...next, startMs: exit, durationMs: next.startMs + next.durationMs - exit };
  parts.splice(
    i,
    1,
    { ...part, durationMs: enter - part.startMs, toPx: px },
    { ...part, startMs: enter, durationMs: exit - enter, fromPx: px },
  );
  const ranges = candidate.ranges.slice();
  ranges.splice(
    i,
    1,
    { startIndex: ranges[i].startIndex, endIndex: index - 1 },
    { startIndex: index - 1, endIndex: index },
  );
  const progressCuts = candidate.progressCuts.map((c) =>
    c === cut ? { ...c, estimatedMs: exit, estimatedJoinMs: enter, estimatedJoinPx: px } : c,
  );
  const jumpBrackets = candidate.jumpBrackets.map((gap) =>
    gap.after.ms === rows[index].ms ? { ...gap, estimatedMs: exit } : gap,
  );
  const checked = scoreSegments(
    rows,
    base,
    { ...candidate, parts, ranges, progressCuts, jumpBrackets },
    base.maxErrorPx,
  );
  return checked.status === 'segmented' &&
    checked.maxErrorPx <= candidate.maxErrorPx &&
    checked.rmsePx <= candidate.rmsePx
    ? checked
    : candidate;
}

// Keep the compact model and its measured endpoints. The source clock
// can resolve local CSS rounding only on a complete, supported grid.
// Recheck all retained positions before using the transition times.
function timedStaircases(rows, base, candidate, jumps, times, evidence) {
  const parts = candidate.parts.map((part, i) => {
    if (part.selected !== 'steps' || part.steps.count < 2) return part;
    if (part.steps.css !== `steps(${part.steps.count}, end)`) return part;
    const { startIndex, endIndex } = candidate.ranges[i];
    const { count } = part.steps;
    let sourceLevelsPx;
    if (evidence && part.steps.maxErrorPx !== 0) {
      // Keep measured values verbatim. Require a single value throughout
      // each plateau and a complete sequence of supported levels.
      sourceLevelsPx = [];
      for (let j = startIndex + 1; j < endIndex; j++) {
        if (rows[j].px === rows[j - 1].px) continue;
        sourceLevelsPx.push(rows[j].px);
      }
      if (!matchesStepLevels(part, sourceLevelsPx)) return part;
    }
    // Standalone transforms can change small translations that were
    // computed by interpolation across zero.
    // Keep a wider margin when relying on an activation reading
    // instead of a keyframe or on separately recorded displacements.
    if (sourceLevelsPx || (evidence && i + 1 < candidate.parts.length)) {
      const minimum = sourceLevelsPx || evidence === 'activation' ? 2 : 1;
      for (let j = 1; j < count; j++) {
        const px = sourceLevelsPx?.[j - 1] ?? part.fromPx + (part.toPx - part.fromPx) * (j / count);
        if (px !== 0 && Math.abs(px) < minimum) return part;
      }
    }
    const at = times.indexOf(part.startMs);
    if (
      at < 0 ||
      times[at + 1] !== rows[endIndex].ms ||
      part.durationMs !== rows[endIndex].ms - part.startMs
    )
      return part;
    const cuts = jumps.filter((g) => g.clockCut && startIndex < g.index && g.index < endIndex);
    if (cuts.length !== part.steps.count - 1) return part;
    const steps = { ...part.steps, sourceCutsMs: cuts.map((g) => g.atMs) };
    if (sourceLevelsPx) steps.sourceLevelsPx = sourceLevelsPx;
    return { ...part, steps };
  });
  if (!parts.some((p) => p.steps?.sourceCutsMs)) return candidate;
  const checked = scoreSegments(rows, base, { ...candidate, parts }, base.maxErrorPx);
  return checked.status === 'segmented' &&
    checked.maxErrorPx <= candidate.maxErrorPx &&
    checked.rmsePx <= candidate.rmsePx
    ? checked
    : candidate;
}

function partition(cuts, reasons) {
  const indices = [...cuts].sort((a, b) => a - b);
  const ranges = indices.slice(1).map((endIndex, i) => ({ startIndex: indices[i], endIndex }));
  return { status: 'segmented', ranges, reasons };
}

// Require enough readings for the same three-way validation as a full
// track. A repeated level or a poorly sampled bend can hide another join.
const validationMinimum = 11;
function smoothLeg(samples, limit) {
  if (samples.length < validationMinimum) return false;
  let hasSmallChange = false;
  for (let i = 1; i < samples.length; i++) {
    const a = samples[i - 1],
      b = samples[i + 1],
      { ms, px } = samples[i];
    if (px === a.px) return false;
    if (Math.abs(px - a.px) < limit) hasSmallChange = true;
    if (b && Math.abs(px - a.px - (b.px - a.px) * ((ms - a.ms) / (b.ms - a.ms))) > limit)
      return false;
  }
  return hasSmallChange;
}

function fitParts(rows, base, split, jumps, anchored = false) {
  const { pixelStep, maxErrorPx } = base;
  const parts = [];
  for (const { startIndex, endIndex } of split.ranges) {
    const samples = rows.slice(startIndex, endIndex + 1);
    const first = samples[0],
      last = samples.at(-1);
    const startMs = jumps?.get(startIndex) ?? first.ms;
    const endMs = jumps?.get(endIndex) ?? last.ms;
    const span = { startMs, durationMs: endMs - startMs, fromPx: first.px, toPx: last.px };
    if (samples.every((r) => r.px === first.px)) {
      parts.push({ ...span, selected: 'hold', hold: { css: 'linear' } });
      continue;
    }
    if (jumps?.has(endIndex) && samples.slice(0, -1).every((r) => r.px === first.px)) {
      parts.push({
        ...span,
        selected: 'steps',
        steps: {
          css: 'steps(1, end)',
          count: 1,
          status: 'approximation',
          rmsePx: 0,
          maxErrorPx: 0,
        },
      });
      continue;
    }
    const part = analyzeTrack({ samples, pixelStep }, { maxErrorPx });
    // A tiny but nonzero join can precede a repeated level. No
    // normalization is needed to connect two measured endpoints.
    // Preserve both positions and score the complete plan as usual.
    if (
      !part.selected &&
      jumps?.size &&
      samples.length === 2 &&
      span.durationMs <= jumpResolutionMs &&
      first.ms === startMs &&
      last.ms === endMs &&
      rows[endIndex + 1]?.px === last.px &&
      part.linear.reason === 'low-displacement'
    ) {
      parts.push({
        ...span,
        selected: 'linear',
        linear: {
          status: 'approximation',
          css: 'linear',
          stops: [[0, 0], [1, 1]],
          rmsePx: 0,
          maxErrorPx: 0,
        },
      });
      continue;
    }
    // A tiny nonzero endpoint can border a repeated level. Its
    // normalized ordinates are exactly zero and one. Keep the
    // measured boundary and check the serialized stop against all rows.
    if (
      !part.selected && split.reasons.includes('internal-hold') &&
      (split.reasons.includes('internal-return') || split.reasons.includes('uncertain-hold-edge')) &&
      part.linear.reason === 'low-displacement' && first.px !== last.px &&
      startIndex > 0 && endIndex < rows.length - 1 && samples.length >= 4 &&
      samples.slice(1, -1).every((r) => r.px === samples[1].px) &&
      (samples[1].px === first.px || samples[1].px === last.px)
    ) {
      const value = samples[1].px === first.px ? 0 : 1;
      const at = samples[value ? 1 : samples.length - 2].ms;
      const percent = 100 * ((at - startMs) / span.durationMs);
      if (!(percent / 100 > 0 && percent / 100 < 1)) return refuse('unsupported-part');
      const stops = [[0, 0], [percent / 100, value], [1, 1]];
      const score = measureStops(samples, stops, maxErrorPx);
      if (score.violations.length) return refuse('segment-residual');
      const linear = {
        status: 'approximation', css: 'linear(0 0%, ' + value + ' ' + percent + '%, 1 100%)',
        stops, rmsePx: score.rmsePx, maxErrorPx: score.maxErrorPx,
      };
      parts.push({ ...span, selected: 'linear', linear });
      continue;
    }
    if (!part.selected) return refuse('unsupported-part');
    if (!pixelStep && part.selected === 'linear' && part.linear.stops.length > 2) {
      const cubic = fitShortLeg(samples, maxErrorPx);
      if (cubic) {
        parts.push({ ...span, selected: 'cubic', cubic });
        continue;
      }
      const limit = Math.min(0.5, maxErrorPx);
      // A leg between measured reversals can cross its chord. Check
      // local residual peaks without assuming a common curvature sign.
      const reversal = !anchored && split.reasons.includes('directional-reversal');
      if ((anchored || reversal) && smoothLeg(samples, limit))
        part.linear = refineArc(samples, part.linear, limit, reversal);
    }
    parts.push({ ...span, selected: part.selected, [part.selected]: part[part.selected] });
  }
  return scoreSegments(rows, base, { ...split, parts }, maxErrorPx);
}

function scoreSegments(rows, base, segments, maxErrorPx) {
  const plan = playback({ ...base, selected: 'segments', segments });
  const replay = rows.map(({ ms }) => ({ ms, px: samplePlayback(plan, ms - base.startMs) }));
  const score = compareMotion(rows, replay);
  if (score.maxErrorPx > maxErrorPx) return refuse('segment-residual');
  return { ...segments, rmsePx: score.rmsePx, maxErrorPx: score.maxErrorPx };
}

// Consider a partial first level only if the preceding movement
// independently predicts its position. Preserve the original brackets
// and report the inferred position separately from retained samples.
function refineStepEntry(rows, base, measured, missing, source, leadingHold) {
  const joins = new Set();
  const split = timedParts(rows, base, measured, missing, source, leadingHold, joins);
  if (split?.status !== 'segmented' || joins.size !== 1 || split.parts.length >= 128) return null;
  const [ms] = joins;
  if (!split.gridTimesMs?.includes(ms)) return null;
  const i = split.parts.findIndex((p) => p.startMs < ms && ms < p.startMs + p.durationMs);
  const part = split.parts[i],
    range = split.ranges[i];
  if (!['linear', 'cubic'].includes(part?.selected) || split.parts[i + 1]?.selected !== 'steps') return null;
  const joined = approachHold(rows, part, range, base.maxErrorPx, { trailing: ms });
  if (!joined) return null;
  const end = range.endIndex;
  const hold = heldPart(ms, part.startMs + part.durationMs, joined.estimates[0].px);
  split.parts.splice(i, 1, joined.curve, hold);
  split.ranges.splice(
    i,
    1,
    { startIndex: range.startIndex, endIndex: end - 1 },
    { startIndex: end, endIndex: end },
  );
  split.estimates = [...(split.estimates ?? []), ...joined.estimates];
  split.reasons.push('estimated-keyframes', 'source-timed-joins');
  const fit = scoreSegments(rows, base, split, base.maxErrorPx);
  return fit.status === 'segmented' && fit.maxErrorPx <= split.maxErrorPx && fit.rmsePx <= split.rmsePx
    ? fit
    : null;
}

function heldPart(startMs, endMs, px) {
  return { startMs, durationMs: endMs - startMs, fromPx: px, toPx: px, selected: 'hold', hold: { css: 'linear' } };
}

// A split can leave just one observation on the flat side of a
// missing marker. Require a second equal reading across the split
// and an independent prediction from the moving side.
function plateauJoin(rows, part, range, times, maxErrorPx) {
  const { startIndex, endIndex } = range;
  const leading = times[0] < rows[startIndex + 1].ms ? times[0] : undefined;
  const trailing = times.at(-1) > rows[endIndex - 1].ms ? times.at(-1) : undefined;
  if ([leading, trailing].filter((ms) => ms !== undefined).length !== times.length) return null;
  const joined = approachHold(rows, part, range, maxErrorPx, { leading, trailing });
  if (!joined) return null;
  const last = endIndex - startIndex;
  const parts = [joined.curve];
  const ranges = [{ startIndex: 0, endIndex: last }];
  if (leading !== undefined) {
    parts.unshift(heldPart(rows[startIndex].ms, leading, rows[startIndex].px));
    ranges[0].startIndex++;
    ranges.unshift({ startIndex: 0, endIndex: 0 });
  }
  if (trailing !== undefined) {
    parts.push(heldPart(trailing, rows[endIndex].ms, rows[endIndex].px));
    ranges.at(-1).endIndex--;
    ranges.push({ startIndex: last, endIndex: last });
  }
  return { parts, ranges, estimates: joined.estimates };
}

// A measured marker need not describe every change of easing. On
// continuous tracks, look for additional joins inside each fallback.
// For mixed staircases require an independent time for the missing
// join. Preserve the other parts and their original jump brackets.
function refineParts(rows, base, split, missing) {
  const reasons = new Set(split.reasons);
  const corners = [];
  const parts = [],
    ranges = [],
    estimates = [];
  for (const [i, part] of split.parts.entries()) {
    const range = split.ranges[i];
    const { startIndex: start, endIndex: end } = range;
    let joined;
    if (
      part.selected === 'linear' &&
      part.linear.stops.length > 2 &&
      Math.abs(part.startMs - rows[start].ms) <= jumpResolutionMs &&
      part.durationMs === rows[end].ms - part.startMs
    ) {
      const times = missing?.filter((ms) => rows[start].ms < ms && ms < rows[end].ms);
      if (!missing && part.startMs === rows[start].ms) {
        const samples = rows.slice(start, end + 1);
        const local = { ...part, maxErrorPx: base.maxErrorPx, pixelStep: base.pixelStep };
        joined = estimateKeyframes(samples, local) ?? estimateLegs(samples, local);
        if (joined) {
          for (const reason of joined.reasons) reasons.add(reason);
          if (joined.parts.length === 2 && joined.reasons.includes('estimated-clock-linear'))
            corners.push({ i, samples, part, joined });
        }
      } else if (times?.length) {
        joined = sourceLegs(rows.slice(start, end + 1), base, times);
        if (!joined && times.length <= 2 && part.startMs === rows[start].ms) {
          joined = plateauJoin(rows, part, range, times, base.maxErrorPx);
          if (joined && times.length === 2) reasons.add('estimated-keyframes');
        }
        // The preceding cut may lie just before the first reading. Preserve
        // that cut and check the resulting duration on every observation.
        if (joined && part.startMs !== rows[start].ms) {
          const first = joined.parts[0];
          first.durationMs = joined.parts[1].startMs - part.startMs;
          first.startMs = part.startMs;
        }
      }
    }
    if (!joined) {
      parts.push(part);
      ranges.push(range);
      continue;
    }
    if (missing) estimates.push(...joined.estimates);
    parts.push(...joined.parts);
    for (const r of joined.ranges)
      ranges.push({ startIndex: r.startIndex + start, endIndex: r.endIndex + start });
  }
  if (parts.length === split.parts.length || parts.length > 128) return split;
  if (missing) reasons.add('source-timed-joins');
  const refined = scoreSegments(
    rows,
    base,
    { ...split, parts, ranges, ...(missing ? { estimates } : {}), reasons: [...reasons] },
    missing ? base.maxErrorPx : Math.min(0.03, base.maxErrorPx),
  );
  if (refined.status !== 'segmented') return split;
  const improves = (fit) => fit.maxErrorPx <= split.maxErrorPx && fit.rmsePx <= split.rmsePx;
  if (missing || improves(refined)) return refined;
  if (!corners.length) return split;
  const preserved = split.parts.slice();
  let changed = false;
  for (const { i, samples, part, joined } of corners) {
    const corner = insertCorner(samples, part, joined, base.maxErrorPx);
    if (!corner) continue;
    preserved[i] = corner;
    changed = true;
  }
  if (!changed) return split;
  const checked = scoreSegments(
    rows,
    base,
    { ...split, parts: preserved, reasons: [...split.reasons, 'estimated-linear-corner'] },
    Math.min(0.03, base.maxErrorPx),
  );
  return checked.status === 'segmented' && improves(checked) ? checked : split;
}

// A tiny nonzero displacement beside a plateau can bend the entire
// approach. Fit only between measured moving endpoints and keep each
// short connector explicit. This does not locate a missing keyframe.
function nearLevelApproach(rows, base, split, measured) {
  const { parts, ranges } = split;
  const i = parts[0].selected === 'hold' ? 1 : 0;
  const part = parts[i], step = parts[i + 1];
  if (!measured.length || !split.jumpBrackets?.length || parts.length > 126 ||
      part?.selected !== 'linear' || part.linear.stops.length <= 2 ||
      step?.selected !== 'steps' || step.steps.css !== 'steps(1, end)') return null;
  const { startIndex: a, endIndex: b } = ranges[i];
  const first = rows[a], last = rows[b], dy = last.px - first.px;
  if (b - a < 9 || b - a > 193 || part.startMs !== first.ms || step.startMs !== last.ms ||
      rows[b + 1]?.px !== last.px || measured.at(-1) <= last.ms ||
      measured.some(ms => first.ms < ms && ms < last.ms)) return null;
  const tolerance = legTolerance(Math.abs(dy), base.maxErrorPx);
  const leading = i === 1 && rows[a - 1]?.px === first.px && !measured.includes(first.ms) &&
    Math.abs(rows[a + 1].px - first.px) <= tolerance;
  const trailing = !measured.includes(last.ms) && Math.abs(last.px - rows[b - 1].px) <= tolerance;
  if (!leading && !trailing) return null;
  for (let j = a + 1; j <= b; j++)
    if ((rows[j].px - rows[j - 1].px) * dy <= 0) return null;
  const start = a + Number(leading), end = b - Number(trailing);
  const cubic = nearLevelCubic(rows, start, end, tolerance, leading, trailing);
  if (!cubic) return null;
  const replacement = [], spans = [];
  for (const [left, right] of [[a, start], [start, end], [end, b]]) {
    if (left === right) continue;
    const { ms: startMs, px: fromPx } = rows[left];
    const span = { startMs, fromPx, durationMs: rows[right].ms - startMs, toPx: rows[right].px };
    if (left === start) replacement.push({ ...span, selected: 'cubic', cubic });
    else {
      const linear = fitLinear([rows[left], rows[right]]);
      if (linear.status !== 'approximation') return null;
      replacement.push({ ...span, selected: 'linear', linear });
    }
    spans.push({ startIndex: left, endIndex: right });
  }
  const candidate = {
    ...split,
    parts: [...parts.slice(0, i), ...replacement, ...parts.slice(i + 1)],
    ranges: [...ranges.slice(0, i), ...spans, ...ranges.slice(i + 1)],
    reasons: [...split.reasons, 'independent-leg-easing', 'uncertain-hold-edge'],
  };
  const checked = scoreSegments(rows, base, candidate, Math.min(0.03, base.maxErrorPx));
  return checked.status === 'segmented' && checked.maxErrorPx <= split.maxErrorPx && checked.rmsePx <= split.rmsePx
    ? checked
    : null;
}

// A staircase can hide the departure of a preceding smooth leg.
// Preserve the measured jumps and rescore the entire retained track.
function refineDepartures(rows, base, split) {
  const parts = [], ranges = [], departureBrackets = [];
  for (const [i, part] of split.parts.entries()) {
    const range = split.ranges[i];
    const joined = part.selected === 'linear' && part.linear.stops.length > 2
      ? estimateDepartureLeg(rows, part, range, base.maxErrorPx)
      : null;
    if (!joined) {
      parts.push(part);
      ranges.push(range);
      continue;
    }
    const { startIndex, endIndex } = range;
    const { curve, bracket } = joined;
    const cut = rows[startIndex + 1].ms < curve.startMs ? startIndex + 1 : startIndex;
    parts.push(heldPart(part.startMs, curve.startMs, part.fromPx), curve);
    ranges.push({ startIndex, endIndex: cut }, { startIndex: cut + 1, endIndex });
    departureBrackets.push(bracket);
  }
  if (!departureBrackets.length || parts.length > 128) return split;
  const reasons = [...new Set([...split.reasons, 'estimated-keyframes', 'independent-leg-easing', 'uncertain-hold-edge'])];
  const candidate = { ...split, parts, ranges, reasons, departureBrackets };
  const checked = scoreSegments(rows, base, candidate, base.maxErrorPx);
  return checked.status === 'segmented' && checked.maxErrorPx <= split.maxErrorPx && checked.rmsePx <= split.rmsePx
    ? checked
    : split;
}

// A measured delay or a preceding smooth movement can leave a whole
// staircase in the final linear fallback. Require the same plateau
// coverage as a standalone held-end fit and retain every measured level.
function heldTerminal(rows, base, segments, clock) {
  const last = segments.parts.at(-1);
  const { startIndex, endIndex } = segments.ranges.at(-1);
  if (
    last.selected !== 'linear' ||
    last.startMs !== clock.times.at(-2) ||
    rows[startIndex].ms !== last.startMs ||
    rows[endIndex].ms !== clock.times.at(-1) ||
    endIndex !== rows.length - 1 ||
    rows[startIndex + 1].px !== rows[startIndex].px ||
    rows[endIndex - 1].px !== rows[endIndex].px
  )
    return segments;
  const samples = rows.slice(startIndex);
  const steps = fitObservedPlateaus(samples, 0, base.maxErrorPx);
  if (steps.status !== 'approximation' || steps.maxErrorPx !== 0) return segments;
  if (!consistentHeldGrid(clock, steps.count)) return segments;
  const { startMs, durationMs, fromPx, toPx } = last;
  const parts = segments.parts.slice();
  parts[parts.length - 1] = { startMs, durationMs, fromPx, toPx, selected: 'steps', steps };
  const checked = scoreSegments(rows, base, { ...segments, parts }, base.maxErrorPx);
  return checked.status === 'segmented' &&
    checked.maxErrorPx <= segments.maxErrorPx &&
    checked.rmsePx <= segments.rmsePx
    ? checked
    : segments;
}

function solve(track, maxErrorPx, validationOnly = false) {
  const { samples, pixelStep } = track;
  const spring = fitSpring(samples, { pixelStep, maxErrorPx });
  // A validated spring takes precedence over every scalar alternative. For
  // held-out predictions only, skip candidates the fold would discard.
  if (validationOnly && spring.status === 'approximation') {
    return {
      selected: 'spring',
      spring,
      startMs: samples[0].ms,
      durationMs: spring.durationMs,
      fromPx: samples[0].px,
      toPx: samples.at(-1).px,
    };
  }
  const base = (validationOnly ? analyzeFold : analyzeTrack)({ samples, pixelStep }, { maxErrorPx });
  if (track.sourceSpring) base.sourceSpring = track.sourceSpring;
  let selected = base.selected,
    selectionReason = base.selectionReason;
  let segments = refuse('single-model');
  if (spring.status === 'approximation') {
    selected = 'spring';
    selectionReason = 'observed-damped-oscillation';
  } else if (
    selected === 'linear' &&
    samples[0].px === samples[1].px &&
    samples.at(-1).px === samples.at(-2).px
  ) {
    const steps = fitObservedPlateaus(samples, pixelStep, base.maxErrorPx);
    if (steps.status === 'approximation') {
      base.steps = steps;
      selected = 'steps';
      selectionReason = 'observed-step-plateaus';
    }
  }
  // Chromium can compute step progress using seconds internally. At
  // exact jumps a millisecond ratio may round to the opposite level.
  // Require a complete fit on this clock, including the boundary readings.
  const clock = track.sourceClock;
  const wholeClock =
    clock &&
    (selected === 'linear' || selected === 'steps') &&
    clock.times.length === 2 &&
    clock.times[0] === base.startMs &&
    clock.times[1] === samples.at(-1).ms;
  const observed =
    !clock &&
    !track.keyframeTimesMs?.length &&
    base.startMs === 0 &&
    selected === 'linear' &&
    samples[1].px === samples[0].px &&
    samples.at(-1).px !== samples.at(-2).px;
  if (!pixelStep && (wholeClock || observed)) {
    const seconds = samples.map(({ ms, px }) => ({ ms: (ms - base.startMs) / 1000, px }));
    let steps = fitSteps(seconds, { maxErrorPx: base.maxErrorPx });
    if (steps.status === 'insufficient' && samples.at(-1).px === samples.at(-2).px)
      steps = fitObservedPlateaus(seconds, 0, base.maxErrorPx);
    if (
      steps.status === 'approximation' &&
      (wholeClock || (steps.maxErrorPx === 0 && consistentPeriods(base.durationMs, steps.count)))
    ) {
      base.steps = { ...steps, clock: 'seconds' };
      selected = 'steps';
      selectionReason = 'observed-step-plateaus';
    }
  }
  if (!selected || selected === 'linear') {
    let measured = track.keyframeTimesMs ?? [];
    const missing = track.sourceTimes?.filter((ms) => !measured.includes(ms));
    let timed, leadingHold;
    if (missing?.length && !pixelStep) {
      // A retained observation can bound a leading hold even if the
      // exact delay marker was omitted. Do not synthesize a sample.
      const departure = samples.findIndex((r) => r.px !== samples[0].px);
      if (departure >= 2) {
        const last = samples[departure - 1].ms;
        // A retained zero-progress sample can be slightly after the
        // delay. When the departure brackets an independent activation,
        // keep the source delay as the origin of the staircase grid.
        const activation = track.sourceClock?.clock.activation;
        const bracketed =
          activation &&
          last <= activation.beforeMs &&
          activation.afterMs <= samples[departure].ms &&
          samples[departure].ms - last <= jumpResolutionMs;
        if (
          !bracketed &&
          !measured.includes(last) &&
          missing.some((ms) => ms < last && last - ms <= jumpResolutionMs)
        ) {
          leadingHold = last;
          measured = [...measured, last].sort((a, b) => a - b);
        }
      }
      const joined = sourceLegs(samples, base, track.sourceTimes);
      if (joined) timed = scoreSegments(samples, base, joined, base.maxErrorPx);
      if (timed?.status !== 'segmented')
        timed = timedParts(samples, base, measured, missing, track.sourceClock, leadingHold);
    }
    if (missing?.length && !pixelStep && !timed?.estimates && !timed?.gridTimesMs && !timed?.progressCuts)
      timed = refineStepEntry(samples, base, measured, missing, track.sourceClock, leadingHold) ?? timed;
    if (!timed?.estimates && !timed?.gridTimesMs && !timed?.progressCuts)
      timed = timedParts(samples, base, measured, [], track.sourceClock, leadingHold, undefined, track);
    if (timed?.status === 'segmented' && !timed.estimates && !pixelStep) {
      if (missing?.length) timed = refineParts(samples, base, timed, missing);
      else if (
        measured.length &&
        !timed.jumpBrackets &&
        !timed.parts.some((part) => part.selected === 'steps')
      )
        timed = refineParts(samples, base, timed);
    }
    // Additional observations can localize the jumps without locating the
    // entrance. The compact alternative must still respect every bracket.
    if (!clock && !track.sourceTimes && !measured.length && !pixelStep)
      timed = estimateStepTail(samples, base, timed) ?? timed;
    if (!clock && !track.sourceTimes && !pixelStep && timed?.status === 'segmented') {
      const refined = markedArrival(samples, base, timed, measured) ?? refineDepartures(samples, base, timed);
      timed = refined === timed ? nearLevelApproach(samples, base, timed, measured) ?? timed : refined;
    }
    segments = timed?.status === 'segmented' ? timed : segmentPlan(samples, base);
    if (!clock && !track.sourceTimes && !measured.length && timed?.status !== 'segmented')
      segments = refineHeldApproach(samples, base, segments);
    // A retained marker can leave too few measurements to fit one
    // smooth leg locally. Check a joint fit against every retained point.
    if (
      !clock &&
      !missing?.length &&
      !pixelStep &&
      !timed?.jumpBrackets &&
      timed?.status === 'segmented' &&
      !timed.parts.some((p) => p.selected === 'steps') &&
      timed.parts.some((p) => p.selected === 'linear' && p.linear.stops.length > 2)
    ) {
      const joint = estimateLegs(samples, base);
      if (joint) {
        const checked = scoreSegments(samples, base, joint, Math.min(0.03, base.maxErrorPx));
        if (checked.status === 'segmented' && checked.maxErrorPx <= timed.maxErrorPx) segments = checked;
      }
    }
    if (segments.status === 'segmented') {
      if (clock && !pixelStep) segments = heldTerminal(samples, base, segments, clock);
      selected = 'segments';
      selectionReason = segments.reasons.includes('estimated-keyframes')
        ? 'estimated-keyframes'
        : 'observed-motion-boundaries';
    }
  }
  if (selected === 'linear' && !pixelStep)
    base.linear = refineArc(samples, base.linear, Math.min(0.5, base.maxErrorPx));
  const fit = { ...base, selected, selectionReason, spring, segments };
  const completion = clock?.clock.completion;
  if (completion && !pixelStep && (selected === 'segments' || selected === 'steps') && base.startMs === 0) {
    const last = selected === 'segments' ? segments.parts.at(-1) : fit;
    const at = completion.afterMs;
    if (
      last.selected === 'steps' &&
      last.steps.css === 'steps(' + last.steps.count + ', end)' &&
      last.durationMs / last.steps.count > jumpResolutionMs &&
      samples.at(-1).ms - samples.at(-2).ms <= jumpResolutionMs &&
      samples.at(-2).px === samples.at(-3).px &&
      samples.at(-2).ms < at &&
      // Use the validated endpoint projection, including exact seconds round trips.
      at < samples.at(-1).ms &&
      samples.at(-1).ms === clock.times.at(-1) &&
      last.startMs + last.durationMs === samples.at(-1).ms
    )
      fit.sourceCompletionMs = at;
  }
  return fit;
}

const signature = (r) =>
  r.selected === 'segments'
    ? 'segments/' + r.segments.parts.map((p) => p.selected).join('/')
    : r.selected === 'steps'
      ? 'steps/' + r.steps.css
      : r.selected;

// Endpoint plateaus can dominate the pooled RMSE. This subset is descriptive
// only. Interior holds and reversals can also have non-endpoint positions.
function nonEndpointScore(held, predicted, full) {
  const observed = [],
    replayed = [];
  for (const [i, point] of held.entries()) {
    if (point.px === full.fromPx || point.px === full.toPx) continue;
    observed.push(point);
    replayed.push(predicted[i]);
  }
  if (!observed.length) return null;
  if (observed.length === 1) {
    const error = Math.abs(observed[0].px - replayed[0].px);
    return { sampleCount: 1, rmsePx: error, maxErrorPx: error, worstMs: observed[0].ms };
  }
  const { sampleCount, rmsePx, maxErrorPx, worstMs } = compareMotion(observed, replayed);
  return { sampleCount, rmsePx, maxErrorPx, worstMs };
}

// Two fits can have the same part types but put the join at very different
// times. Use the original observation gap as a scale, never a tunable offset.
function boundariesVary(rows, full, fold) {
  const estimated = (fit) =>
    fit.selected === 'segments' && fit.segments.reasons.includes('independent-leg-easing');
  if (full.selected !== 'segments') return false;
  // An omitted measured join may be re-estimated at effectively the
  // same time. Compare the actual displacement on the original clock.
  if (!estimated(fold)) return estimated(full);
  if (full.segments.parts.length !== fold.segments.parts.length) return true;
  return full.segments.parts.some((part, i) => {
    if (!i) return false;
    const right = full.segments.ranges[i].startIndex;
    const gap = rows[right].ms - rows[right - 1].ms;
    return Math.abs(part.startMs - fold.segments.parts[i].startMs) > gap / 10;
  });
}

// A source grid constrains periods. It cannot identify which side of
// a discontinuity the runtime displayed at the missing timestamp.
function timingReport(fit, times, measured) {
  const missingTimesMs = times.filter((ms) => !measured?.includes(ms));
  const estimates = fit.segments?.estimates ?? [];
  const gridTimesMs = fit.segments?.gridTimesMs ?? [];
  const unresolvedTimesMs = missingTimesMs.filter((ms) => !estimates.some((e) => e.ms === ms));
  const progressCuts = fit.segments?.progressCuts;
  return {
    missingTimesMs,
    estimates,
    gridTimesMs,
    unresolvedTimesMs,
    ...(progressCuts ? { progressCuts } : {}),
  };
}

// Run the original folds first. Reuse their models only when the second
// pass has exactly the same timestamps and training positions.
export function validateFolds(track, full, sourceTimes, shared) {
  const { samples, pixelStep } = track;
  const insufficient = (reason) => ({ status: 'insufficient', reasons: [reason] });
  if (!full.selected) return insufficient('no-fit');
  if (samples.length < validationMinimum) return insufficient('too-few-validation-points');
  const folds = [],
    missing = [],
    held = [],
    predicted = [];
  const sparse = (fit) => fit.segments?.parts?.some((p) => p.cubic?.reasons?.includes('sparse-leg'));
  const competing = (fit) => fit.segments?.reasons?.includes('multiple-join-candidates');
  const returning = (fit) => fit.segments?.reasons?.includes('internal-return');
  const uncertain = (fit) => fit.segments?.reasons?.includes('uncertain-hold-edge');
  let internalReturn = returning(full);
  let uncertainEdge = uncertain(full);
  let ambiguousJoin = competing(full);
  let sparseLeg = sparse(full);
  let springDrift = false,
    boundaryDrift = false;
  let overBudget = 0,
    insideBracket = 0,
    overBudgetInsideBracket = 0,
    widestBracketMs = 0;
  for (let phase = 0; phase < 3; phase++) {
    const train = [],
      test = [];
    for (const [i, r] of samples.entries()) {
      (i && i < samples.length - 1 && i % 3 === phase ? test : train).push(r);
    }
    // Never pass an omitted position or the full fit to a fold solver.
    const keyframeTimesMs = track.keyframeTimesMs?.filter((ms) => train.some((r) => r.ms === ms));
    const fit =
      shared?.[phase] ??
      solve(
        {
          samples: train,
          fineTimes: track.fineTimes && new Set(train.filter((r) => track.fineTimes.has(r.ms)).map((r) => r.ms)),
          pixelStep,
          keyframeTimesMs,
          sourceTimes,
          sourceClock: sourceTimes ? track.sourceClock : undefined,
        },
        full.maxErrorPx,
        true,
      );
    if (shared && !sourceTimes && track.sourceTimes.length === keyframeTimesMs.length) shared[phase] = fit;
    if (!fit.selected) {
      missing.push({ phase, sampleCount: test.length, segmentReason: fit.segments.reason });
      continue;
    }
    if (returning(fit)) internalReturn = true;
    if (uncertain(fit)) uncertainEdge = true;
    if (sparse(fit)) sparseLeg = true;
    if (competing(fit)) ambiguousJoin = true;
    if (boundariesVary(samples, full, fit)) boundaryDrift = true;
    if (
      fit.selected === 'spring' &&
      full.selected === 'spring' &&
      ['decayPerSecond', 'dampedFrequencyPerSecond'].some(
        (key) => Math.abs(fit.spring[key] / full.spring[key] - 1) > 0.05,
      )
    )
      springDrift = true;
    const plan = playback(fit);
    const prediction = test.map(({ ms }) => ({ ms, px: samplePlayback(plan, ms - fit.startMs) }));
    const score = compareMotion(test, prediction);
    // Use only the fold's own brackets. Both endpoint values are known,
    // but a withheld position strictly between them can be ambiguous.
    // Count it in the same error budget as every other observation.
    const brackets = fit.segments?.jumpBrackets ?? [];
    for (const { before, after } of brackets)
      widestBracketMs = Math.max(widestBracketMs, after.ms - before.ms);
    for (const [i, { ms, px }] of test.entries()) {
      const miss = Math.abs(px - prediction[i].px) > full.maxErrorPx;
      if (miss) overBudget++;
      if (brackets.some(({ before, after }) => before.ms < ms && ms < after.ms)) {
        insideBracket++;
        if (miss) overBudgetInsideBracket++;
      }
    }
    held.push(...test);
    predicted.push(...prediction);
    folds.push({
      phase,
      ...(sourceTimes ? { timing: timingReport(fit, sourceTimes, keyframeTimesMs) } : {}),
      model: signature(fit),
      sampleCount: test.length,
      rmsePx: score.rmsePx,
      maxErrorPx: score.maxErrorPx,
    });
  }
  // Report each missing phase without promoting a partial score to a
  // pooled prediction. Successful folds after a failure still count.
  if (missing.length) {
    return {
      ...insufficient('missing-fold-fit'),
      partial: {
        missing,
        completed: folds,
        scoredCount: held.length,
        unscoredCount: samples.length - 2 - held.length,
        overBudget,
      },
    };
  }
  const byTime = (a, b) => a.ms - b.ms;
  const score = compareMotion(held.sort(byTime), predicted.sort(byTime));
  // Every third interior sample is withheld. Its two neighbors are retained
  // by that fold, even on an irregular clock.
  const worstIndex = samples.findIndex(({ ms }) => ms === score.worstMs);
  const reasons = [];
  if (full.segments.estimates?.length || folds.some((f) => f.timing?.estimates.length))
    reasons.push('estimated-source-position');
  if (
    widestBracketMs > 0 ||
    full.segments.reasons?.includes('bracketed-steps') ||
    folds.some((f) => f.timing?.gridTimesMs.length || f.timing?.progressCuts?.length)
  )
    reasons.push('unresolved-step-time');
  if (internalReturn) reasons.push('internal-return');
  if (uncertainEdge) reasons.push('uncertain-hold-edge');
  if (ambiguousJoin) reasons.push('multiple-join-candidates');
  if (sparseLeg) reasons.push('sparse-leg');
  if (springDrift) reasons.push('spring-parameters-vary');
  if (boundaryDrift) reasons.push('estimated-boundaries-vary');
  if (folds.some((f) => f.model !== signature(full))) reasons.push('model-changes-across-folds');
  if (score.maxErrorPx > full.maxErrorPx) reasons.push('held-out-peak-exceeds-limit');
  return {
    status: reasons.length ? 'unstable' : 'stable',
    reasons,
    folds,
    prediction: {
      status: overBudget ? 'over-budget' : 'within-budget',
      overBudget,
      insideBracket,
      overBudgetInsideBracket,
      widestBracketMs,
    },
    sampleCount: score.sampleCount,
    rmsePx: score.rmsePx,
    maxErrorPx: score.maxErrorPx,
    worstMs: score.worstMs,
    worst: {
      previousMs: samples[worstIndex - 1].ms,
      nextMs: samples[worstIndex + 1].ms,
      observedPx: score.atWorst.referencePx,
      predictedPx: score.atWorst.candidatePx,
      phase: worstIndex % 3,
    },
    nonEndpoint: nonEndpointScore(held, predicted, full),
  };
}

// Check the planned clocks before scoring either a supplied recording
// or the independent observations from a seekable reference.
export function prepareHoldout(training, observed, schedule) {
  if (schedule !== undefined) {
    if (
      !observed ||
      !schedule ||
      typeof schedule !== 'object' ||
      Array.isArray(schedule) ||
      Reflect.ownKeys(schedule).some((key) => key !== 'fit' && key !== 'holdout' && key !== 'maxGapMs' && key !== 'fineTimesMs')
    )
      throw new TypeError('A schedule requires fit and holdout clocks and observed holdout samples');
    matchSchedule(training, schedule.fit, 'schedule.fit');
    matchSchedule(observed, schedule.holdout, 'schedule.holdout');
  }
  if (!observed) return;
  const limit = schedule?.maxGapMs;
  const gaps = limit === undefined ? null : gapCoverage(training, observed, limit);
  return (fit) => ({
    ...scoreHoldout(fit, training, observed, gaps),
    ...(gaps ? { gaps } : {}),
    scheduleChecked: schedule !== undefined,
  });
}

// Score only after selection. The extra observations can expose a miss, but
// cannot move the clock, tune a parameter, or replace the chosen model.
function scoreHoldout(fit, training, observed, gaps) {
  const coverage = scanIntervals(training, observed);
  if (!fit.selected) return { status: 'no-fit', ...coverage, comparison: null };
  const plan = playback(fit);
  const predicted = observed.map(({ ms }) => ({ ms, px: samplePlayback(plan, ms - fit.startMs) }));
  const comparison = compareMotion(observed, predicted);
  const status =
    comparison.maxErrorPx > fit.maxErrorPx
      ? 'over-budget'
      : gaps?.overLimit || coverage.coveredIntervals < coverage.intervalCount
        ? 'partial'
        : 'within-budget';
  const result = { status, ...coverage, comparison };
  if (status === 'over-budget') {
    const brackets = fit.segments.jumpBrackets ?? [];
    let total = 0,
      insideJumpBrackets = 0;
    for (const [i, { ms, px }] of observed.entries()) {
      if (Math.abs(px - predicted[i].px) <= fit.maxErrorPx) continue;
      total++;
      if (brackets.some(({ before, after }) => before.ms < ms && ms < after.ms)) insideJumpBrackets++;
    }
    result.misses = { total, insideJumpBrackets, outsideJumpBrackets: total - insideJumpBrackets };
  }
  return result;
}

const optionsAllowed = new Set([
  'keyframeTimesMs',
  'sourceKeyframeTimesMs',
  'sourceClock',
  'axis',
  'maxErrorPx',
  'validate',
  'holdout',
  'schedule',
  'fineTimesMs',
]);

/** Fit a full recording and retain the uncertainty of the measured clock. */
export function fitMotion(input, options = {}) {
  return fitRecording(input, options, false);
}

// Acquisition uses independent bracket estimates until all reads are fixed.
export function fitForSampling(input, options) {
  return fitRecording(input, options, true);
}

function fitRecording(input, options, provisional) {
  if (!options || typeof options !== 'object' || Array.isArray(options))
    throw new TypeError('Motion options must be an object');
  for (const key of Reflect.ownKeys(options))
    if (!optionsAllowed.has(key)) throw new TypeError('Unknown motion option ' + String(key));
  const { axis, maxErrorPx, validate: check = true, holdout, schedule } = options;
  if (typeof check !== 'boolean') throw new TypeError('validate must be a boolean');
  const track = readTrack(input, { axis });
  if (options.sourceClock !== undefined) {
    if (options.sourceKeyframeTimesMs !== undefined || options.keyframeTimesMs !== undefined)
      throw new TypeError('Use sourceClock without other keyframe options');
    track.sourceClock = readSourceClock(options.sourceClock, track.samples.at(-1).ms, track.samples[0].ms);
  }
  const source = options.sourceKeyframeTimesMs !== undefined || !!track.sourceClock;
  if (source && options.keyframeTimesMs !== undefined)
    throw new TypeError('Use either keyframeTimesMs or sourceKeyframeTimesMs');
  if (options.keyframeTimesMs !== undefined || source) {
    const inputTimes =
      track.sourceClock?.times ?? (source ? options.sourceKeyframeTimesMs : options.keyframeTimesMs);
    const times = Array.isArray(inputTimes) && inputTimes.length <= 129 ? Array.from(inputTimes) : null;
    const clock = new Set(track.samples.map((r) => r.ms));
    const start = track.samples[0].ms,
      end = track.samples.at(-1).ms;
    if (
      !times ||
      times.length > 129 ||
      times.some(
        (ms, i) =>
          !Number.isFinite(ms) ||
          ms < start ||
          ms > end ||
          (!source && !clock.has(ms)) ||
          (i && times[i - 1] >= ms),
      )
    )
      throw new RangeError(
        source
          ? 'sourceKeyframeTimesMs requires at most 129 ordered distinct in-range times'
          : 'keyframeTimesMs requires at most 129 ordered distinct measured times',
      );
    const interior = times.filter((ms) => ms > start && ms < end);
    track.keyframeTimesMs = interior.filter((ms) => clock.has(ms));
    if (source) track.sourceTimes = interior;
  }
  const recorded = schedule?.fineTimesMs;
  const supplied = recorded === undefined ? options.fineTimesMs : recorded;
  if (supplied !== undefined) {
    const explicit = options.fineTimesMs;
    if (recorded !== undefined && explicit !== undefined &&
        (!Array.isArray(recorded) || !Array.isArray(explicit) || explicit.length !== recorded.length ||
          !recorded.every((ms, i) => explicit[i] === ms)))
      throw new RangeError('Conflicting fineTimesMs in options and schedule');
    const times = Array.isArray(supplied) && supplied.length <= track.samples.length ? Array.from(supplied) : null;
    const interior = new Set(track.samples.slice(1, -1).map((r) => r.ms));
    if (source || track.keyframeTimesMs?.length || !times || !times.every((ms) => interior.delete(ms)))
      throw new RangeError('Expected distinct interior fineTimesMs without timing hints');
    if (times.length) track.fineTimes = new Set(times);
  }
  const observed = holdout === undefined ? null : readTrack(holdout, { axis });
  if (observed && !axis && input.axis && holdout.axis && input.axis !== holdout.axis)
    throw new RangeError('Different observed axes');
  if (observed && track.samples[0].subjectKey !== observed.samples[0].subjectKey)
    throw new RangeError('Fit and holdout must have the same subjectKey');
  if (track.samples[0].subjectKey !== undefined) {
    for (const row of track.samples) delete row.subjectKey;
    if (observed) for (const row of observed.samples) delete row.subjectKey;
  }
  const score = prepareHoldout(track.samples, observed?.samples, schedule);
  // A declared resolution may separate each recording on its own but
  // fail on the combined fit and holdout clock. Keep input order.
  const acquisition = recordedClock(observed ? track.samples.concat(observed.samples) : track.samples);
  // Keep acquisition metadata out of model selection and fold inputs.
  if (acquisition) track.samples = track.samples.map(({ ms, px }) => ({ ms, px }));
  if (provisional) track.provisional = true;
  const fit = solve(track, maxErrorPx);
  const shared = source && !track.sourceClock ? [] : undefined;
  const result = {
    ...fit,
    validation: check ? validateFolds(track, fit, undefined, shared) : { status: 'unchecked', reasons: [] },
  };
  if (fit.selected === 'steps') {
    const cuts = stepClockAmbiguity(track.samples, fit);
    if (cuts.length) result.stepClockAmbiguity = cuts;
  }
  if (source)
    result.sourceTiming = {
      ...(track.sourceClock ? { clock: track.sourceClock.clock } : {}),
      ...timingReport(fit, track.sourceTimes, track.keyframeTimesMs),
      validation: check
        ? validateFolds(track, fit, track.sourceTimes, shared)
        : { status: 'unchecked', reasons: [] },
    };
  if (track.sourceClock && fit.selected === 'segments' && fit.startMs === 0) {
    const cuts = sourceStepAmbiguity(track.samples, fit.segments, track.sourceClock);
    if (cuts.length) result.sourceTiming.stepClockAmbiguity = cuts;
  }
  if (score) result.holdout = score(fit);
  if (acquisition) {
    result.acquisition = acquisition;
    if (score) auditReadbacks(acquisition, track.samples, observed.samples, schedule?.maxGapMs, result.holdout);
  }
  return result;
}
