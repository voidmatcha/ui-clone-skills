import { sampleRange, refuse } from './samples.js';
import { clockTolerance } from './schedule.js';

const minPlateauFraction = 0.3;
const maxGapFraction = 0.4;

// When a source clock is absent, a seconds-based staircase must
// also give the intended level at every nominal period boundary.
// Division by the period can round differently from normalization.
export function consistentPeriods(duration, count) {
  const period = duration / count;
  for (let i = 1; i < count; i++) {
    const ms = i * period;
    if (
      Math.floor(ms / period) !== i ||
      Math.floor((ms / 1000 / (duration / 1000)) * count) !== i
    )
      return false;
  }
  return true;
}

// Compare step clocks only when they assign identical levels to all
// retained observations. Search on elapsed time, the playback API clock.
// No observation, fitted boundary or validation threshold is changed.
export function stepClockAmbiguity(rows, fit) {
  const { durationMs: duration, startMs, steps } = fit;
  const { count } = steps;
  const jumps = steps.css.endsWith('jump-none)') ? count - 1 : count;
  const seconds = (ms) => (ms / 1000 / (duration / 1000)) * count;
  const millis = (ms) => (ms / duration) * count;
  const chosen = steps.clock === 'seconds' ? seconds : millis;
  const clocks = [millis, seconds];
  // Scaling elapsed time before division can change the first
  // representable crossing even when all sampled levels agree.
  if (Number.isFinite(duration * count)) clocks.push((ms) => (ms * count) / duration);
  // A duration that was computed as count * period may not divide
  // back to the same binary64 period. Include adjacent values only
  // when multiplication reproduces the duration exactly.
  const period = duration / count;
  const bits = new DataView(new ArrayBuffer(8));
  bits.setFloat64(0, period);
  const code = bits.getBigUint64(0);
  for (const delta of [-1n, 0n, 1n]) {
    bits.setBigUint64(0, code + delta);
    const p = bits.getFloat64(0);
    if (p > 0 && (delta === 0n || p * count === duration)) clocks.push((ms) => ms / p);
  }
  const level = (clock, ms) => Math.min(jumps, Math.floor(clock(ms)));
  const supported = clocks.filter((clock) =>
    rows.every(({ ms }) => level(clock, ms - startMs) === level(chosen, ms - startMs)),
  );
  const cuts = [];
  if (supported.length < 2) return cuts;
  const value = (i) => fit.fromPx + (fit.toPx - fit.fromPx) * (i / jumps);
  for (let i = 1; i < count; i++) {
    const crossings = supported.map((clock) => {
      let lo = 0,
        hi = duration;
      for (;;) {
        const mid = lo + (hi - lo) / 2;
        if (mid === lo || mid === hi) return hi;
        if (clock(mid) < i) lo = mid;
        else hi = mid;
      }
    });
    const earliestMs = Math.min(...crossings),
      latestMs = Math.max(...crossings);
    if (earliestMs < latestMs)
      cuts.push({ index: i, earliestMs, latestMs, spreadPx: Math.abs(value(i) - value(i - 1)) });
  }
  return cuts;
}

// Conservative detection of equally spaced CSS step displacements.
// Repeated observed plateaus constrain the choice. Unobserved motion is unknown.

/** Fit equal-height jump-end steps with known window and position endpoints. */
export function fitSteps(rows, { pixelStep = 0, maxErrorPx = 0.5 } = {}) {
  return detect(rows, pixelStep, maxErrorPx, false);
}

// A held final level changes the denominator. A start jump before the first
// observation is unknowable. Reproduce only the observed endpoints.
export function fitObservedPlateaus(rows, pixelStep, maxErrorPx) {
  return detect(rows, pixelStep, maxErrorPx, true);
}

function detect(rows, pixelStep, maxErrorPx, heldEnd, proposedStart) {
  if (!Number.isFinite(pixelStep) || pixelStep < 0) return refuse('invalid-pixel-step');
  if (!Number.isFinite(maxErrorPx) || maxErrorPx < 0) return refuse('invalid-error-limit');
  const range = sampleRange(rows, 5);
  if (range.status) return range;
  const { first, last, span, resolution } = range;

  const origin = proposedStart ?? first.ms;
  const times = rows.map((row) => (row.ms - origin) / (last.ms - origin));
  if (times.some((t, i) => !Number.isFinite(t) || (i && t <= times[i - 1]))) return refuse('time-resolution');

  const fits = [];
  const tolerance = Math.min(maxErrorPx, 0.5 + pixelStep / 2);
  // Bound both work and the supported family. Every pre-endpoint plateau must
  // have repeated observations, which also bounds the possible step count.
  const limit = Math.min(64, Math.floor((rows.length - 1) / 2));
  for (let count = 2; count <= limit; count++) {
    const jumps = heldEnd ? count - 1 : count;
    if (heldEnd && count < 3) continue;
    const jump = Math.abs(span) / jumps;
    if (jump <= Math.max(4 * pixelStep, 4 * tolerance, resolution)) continue;
    const plateaus = Array.from({ length: count }, () => []);
    let peak = 0,
      rms = 0,
      accepted = true;
    for (let i = 0; i < rows.length; i++) {
      const level = Math.min(jumps, Math.floor(times[i] * count));
      const prediction = first.px + (level / jumps) * span;
      const error = Math.abs(prediction - rows[i].px);
      if (!Number.isFinite(error) || error > tolerance) {
        accepted = false;
        break;
      }
      peak = Math.max(peak, error);
      rms = Math.hypot(rms, error / Math.sqrt(rows.length));
      if (level < count) plateaus[level].push(i);
    }
    if (!accepted) continue;
    const interval = 1 / count;
    for (let level = 0; level < count; level++) {
      const observations = plateaus[level];
      if (observations.length < 2) {
        accepted = false;
        break;
      }
      const left = observations[0],
        right = observations.at(-1);
      // A few adjacent samples cannot establish a plateau covering the bin.
      if (
        times[right] - times[left] < interval * minPlateauFraction &&
        (level !== 0 || proposedStart === undefined)
      ) {
        accepted = false;
        break;
      }
      const after = level === count - 1 ? rows.length - 1 : plateaus[level + 1][0];
      // At most 40% of a plateau interval may remain unobserved around a jump.
      if (after === undefined || times[after] - times[right] > interval * maxGapFraction) {
        accepted = false;
        break;
      }
    }
    if (accepted)
      fits.push({
        status: 'approximation',
        css: `steps(${count}, ${heldEnd ? 'jump-none' : 'end'})`,
        count,
        rmsePx: rms,
        maxErrorPx: peak,
      });
  }
  if (fits.length !== 1) return refuse(fits.length ? 'ambiguous-step-count' : 'insufficient-step-evidence');
  return fits[0];
}

// Retain the measured endpoints around every jump, including the terminal
// one. A compact steps() replay does not identify the time inside each gap.
export function stepTail(rows, entry, maxErrorPx) {
  const first = rows[0],
    last = rows.at(-1);
  const startMs = entry.estimatedMs;
  const durationMs = last.ms - startMs;
  const tolerance = Math.min(maxErrorPx, Math.abs(last.px - first.px) * 1e-6);
  const steps = detect(rows, 0, tolerance, false, startMs);
  if (steps.status !== 'approximation' || steps.count < 3) return null;
  const period = durationMs / steps.count;
  if (Math.abs(startMs - entry.reducedMs) > period / 100) return null;
  const jumpBrackets = [];
  for (let i = 1; i < rows.length; i++) {
    const before = rows[i - 1],
      after = rows[i];
    if (before.px === after.px) continue;
    const j = jumpBrackets.length + 1;
    const estimatedMs = j === steps.count ? last.ms : startMs + j * period;
    if (!(before.ms < estimatedMs && estimatedMs <= after.ms)) return null;
    jumpBrackets.push({ before, after, estimatedMs });
  }
  if (jumpBrackets.length !== steps.count) return null;
  const part = { startMs, durationMs, fromPx: first.px, toPx: last.px, selected: 'steps', steps };
  return { part, jumpBrackets };
}

// Adjacent repeated levels identify possible jumps. They do not tell us
// where the jump occurred or distinguish a jump from a fast continuous ramp.
export function stepGaps(rows, times = []) {
  const gaps = [];
  const departure = rows.findIndex((r) => r.px !== rows[0].px);
  for (let i = 1; i + 1 < rows.length; i++) {
    const left = rows[i],
      right = rows[i + 1];
    if (Math.abs(right.px - left.px) <= 2) continue;
    // A jump-end can land on a measured keyframe and immediately
    // continue into a different movement, with no right plateau.
    const nearJoin = right.ms - left.ms <= Math.min(jumpResolutionMs, 3 * joinProbeSpan(right.ms));
    const afterJoin = times.includes(left.ms) && nearJoin;
    const beforeJoin = times.includes(right.ms) && nearJoin;
    const terminal = i + 2 === rows.length && right.ms - left.ms <= jumpResolutionMs;
    const delayedStart =
      i + 1 === departure && rows[i + 2]?.px === right.px
        ? times.findLast((ms) => ms < left.ms && right.ms - ms <= jumpResolutionMs)
        : undefined;
    const flatLeft = left.px === rows[i - 1].px,
      flatRight = right.px === rows[i + 2]?.px;
    // A very close pair next to a plateau can straddle a missing
    // boundary. Its true position in the interval remains unresolved.
    const inferredJoin =
      nearJoin &&
      !terminal &&
      !beforeJoin &&
      !afterJoin &&
      (flatLeft || flatRight) &&
      (!flatLeft ||
        !flatRight ||
        left.ms - rows[i - 1].ms <= jumpResolutionMs ||
        rows[i + 2].ms - right.ms <= jumpResolutionMs);
    if (!flatLeft && !((afterJoin || beforeJoin || inferredJoin) && flatRight)) continue;
    if (i + 2 < rows.length && !flatRight && !times.includes(right.ms) && !afterJoin && !inferredJoin)
      continue;
    gaps.push({ left, right, index: i + 1, afterJoin, beforeJoin, terminal, delayedStart, inferredJoin });
  }
  return gaps;
}

export const jumpResolutionMs = 0.01;

// Keep the extra keyframe read close to the edge while leaving enough
// room for a distinct holdout. This is a requested time, not a guarantee
// about a browser's effective timer resolution.
export function joinProbeSpan(ms) {
  return Math.min(jumpResolutionMs, 8 * clockTolerance(ms));
}

// If a timing marker is unavailable, a retained flat run can still meet
// a continuous leg. Only use real endpoints with a consistent direction
// on the moving side. A nearby explicit marker always takes precedence.
export function plateauTurns(rows, times) {
  const turns = [];
  function moving(i, direction) {
    if (!rows[i + 3 * direction]) return false;
    const a = rows[i + direction].px - rows[i].px;
    const b = rows[i + 2 * direction].px - rows[i + direction].px;
    const c = rows[i + 3 * direction].px - rows[i + 2 * direction].px;
    return a * b > 0 && b * c > 0 && Math.abs(a) < 4 * Math.max(Math.abs(b), Math.abs(c));
  }
  for (let i = 1; i < rows.length - 1; i++) {
    const { ms, px } = rows[i];
    if ((rows[i - 1].px === px && moving(i, 1)) || (rows[i + 1].px === px && moving(i, -1))) {
      if (
        !times.some(
          (t) => Math.abs(t - ms) <= jumpResolutionMs || (rows[i - 1].ms <= t && t <= rows[i + 1].ms),
        )
      )
        turns.push(ms);
    }
  }
  return turns;
}

// The observed bracket is (left, right]. A computed grid point can land
// exactly on the old level, or a few rounding units outside the bracket.
// Constrain only the estimate. The original clock and readings stay intact.
const roundingSlack = (ms) => 16 * Number.EPSILON * ms;

function bracketTime({ left, right }, estimate) {
  const slack = roundingSlack(right.ms);
  if (estimate < left.ms - slack || estimate > right.ms + slack) return;
  if (estimate <= left.ms) return Math.min(right.ms, left.ms + slack);
  return Math.min(estimate, right.ms);
}

function clockRatios({ delayMs, durationMs }) {
  return [
    (ms) => (ms / 1000 - delayMs / 1000) / (durationMs / 1000),
    (ms) => (ms - delayMs) / durationMs,
  ];
}

// Only switch away from the default seconds calculation when every
// marker supports direct millisecond arithmetic and an interior reading
// distinguishes it from both seconds and the nominal keyframe offset.
function measuredTimebase({ times, clock }) {
  const { offsets, progress } = clock;
  const [seconds, millis] = clockRatios(clock);
  const distinguishes = (chosen, other) =>
    times.some(
      (ms, i) =>
        i > 0 &&
        i < times.length - 1 &&
        progress[i] !== offsets[i] &&
        progress[i] !== other(ms) &&
        progress[i] === chosen(ms),
    );
  if (
    !clock.activation &&
    distinguishes(millis, seconds) &&
    times.every((ms, i) => Math.min(1, millis(ms)) === progress[i])
  )
    return { progress: millis, measured: 'milliseconds' };
  // Activation is another independently measured ratio. Unlike a
  // declared keyframe it has no nominal offset to agree with.
  const { activation } = clock;
  const measuredActivation =
    activation &&
    activation.progress === seconds(activation.afterMs) &&
    activation.progress !== millis(activation.afterMs) &&
    times.slice(0, -1).every((ms, i) => seconds(ms) === progress[i]);
  const measured = distinguishes(seconds, millis) ? 'seconds' : measuredActivation ? 'activation' : null;
  return { progress: seconds, measured };
}

// Recover the first representable crossing only when the timebase
// agrees with both measured endpoints and every retained bracket.
export function calibrateGrid(jumps, source) {
  const { times, clock } = source;
  const { progress, measured } = measuredTimebase(source);
  for (let i = 1; i < times.length; i++) {
    const start = times[i - 1],
      end = times[i];
    // The runtime can report a completed iteration at its exact endpoint
    // even if subtracting the delay in seconds leaves the ratio below one.
    // Keep the measured progress and every interior bracket authoritative.
    const completed =
      i === times.length - 1 && end === clock.delayMs + clock.durationMs && clock.progress[i] === 1;
    if (
      progress(start) !== clock.progress[i - 1] ||
      (!completed && Math.min(1, progress(end)) !== clock.progress[i])
    )
      continue;
    const grid = jumps.filter(
      (g) =>
        g.atMs !== undefined &&
        !g.estimatedPeriod &&
        !g.inferredJoin &&
        g.left.ms > start &&
        g.right.ms < end,
    );
    if (!grid.length) continue;
    if (grid.length === 1) {
      // A lone discontinuity need not be a timed staircase. Require
      // a second, equal displacement observed at the exact endpoint.
      const [{ left, right }] = grid;
      const height = right.px - left.px;
      const terminal = jumps.find((g) => g.right.ms === end);
      if (
        !measured ||
        !terminal ||
        terminal.left.px !== right.px ||
        Math.abs(terminal.right.px - right.px - height) > Math.abs(height) * 1e-5 ||
        terminal.left.ms - right.ms < minPlateauFraction * ((end - start) / 2) ||
        right.ms - left.ms > (end - start) / 200
      )
        continue;
    }
    const from = clock.offsets[i - 1];
    const level = (ms) => ((progress(ms) - from) / (clock.offsets[i] - from)) * (grid.length + 1);
    if (!grid.every((g, j) => level(g.left.ms) < j + 1 && level(g.right.ms) >= j + 1)) continue;
    grid.forEach((g, j) => {
      g.atMs = firstCrossing(level, j + 1, g.left.ms, g.right.ms);
      g.clockCut = true;
    });
  }
  if (jumps.length && measured && clock.activation) calibrateStarts(jumps, source, progress);
  return measured;
}

function firstCrossing(level, index, lo, hi) {
  for (;;) {
    const mid = lo + (hi - lo) / 2;
    if (mid === lo || mid === hi) return hi;
    if (level(mid) < index) lo = mid;
    else hi = mid;
  }
}

// A local steps() tween restarts its clock. Only replace a ramp
// when every clock agrees on the first representable crossing.
export function consistentHeldGrid({ times, clock }, count) {
  const start = times.at(-2),
    span = times.at(-1) - start,
    offset = clock.offsets.at(-2);
  const period = span / count;
  const clocks = [
    ...clockRatios(clock).map((read) => (ms) => ((read(ms) - offset) / (1 - offset)) * count),
    (ms) => ((ms - start) / span) * count,
    (ms) => ((ms - start) * count) / span,
    (ms) => ((ms - start) / 1000 / (span / 1000)) * count,
    (ms) => (ms - start) / period,
  ];
  for (let j = 1; j < count; j++) {
    const cut = firstCrossing(clocks[0], j, start, times.at(-1));
    for (let i = 1; i < clocks.length; i++)
      if (firstCrossing(clocks[i], j, start, times.at(-1)) !== cut) return false;
  }
  return true;
}

// Test only source clocks consistent with every marker. A compact
// tween can also restart its clock at the measured leg boundary.
// Report disagreements between readings without changing any score.
export function sourceStepAmbiguity(rows, segments, { times, clock }) {
  const { delayMs, durationMs, offsets, progress, activation } = clock;
  const clocks = clockRatios(clock).filter((read) => {
    if (activation && read(activation.afterMs) !== activation.progress) return false;
    return times.every((ms, i) =>
      i === times.length - 1 && progress[i] === 1 ? ms === delayMs + durationMs : read(ms) === progress[i],
    );
  });
  if (!clocks.length) return [];
  const cuts = [];
  for (const [partIndex, part] of segments.parts.entries()) {
    if (part.selected !== 'steps' || part.steps.count < 2) continue;
    const { startIndex, endIndex } = segments.ranges[partIndex];
    const k = times.indexOf(part.startMs);
    if (k < 0 || rows[startIndex].ms !== times[k] || rows[endIndex].ms !== times[k + 1]) continue;
    const { count } = part.steps;
    const scales = clocks.map(
      (read) => (ms) => ((read(ms) - offsets[k]) / (offsets[k + 1] - offsets[k])) * count,
    );
    if (!part.steps.sourceCutsMs)
      scales.push((ms) => ((ms - times[k]) / (times[k + 1] - times[k])) * count);
    if (scales.length < 2) continue;
    const levels = [];
    let supported = true;
    for (let j = startIndex; j < endIndex; j++) {
      const { ms, px } = rows[j];
      const index = Math.max(0, Math.floor(scales[0](ms)));
      if (
        index >= count ||
        index > levels.length ||
        (levels[index] !== undefined && levels[index] !== px) ||
        scales.some((scale) => Math.max(0, Math.floor(scale(ms))) !== index)
      ) {
        supported = false;
        break;
      }
      levels[index] = px;
    }
    if (!supported || levels.length !== count) continue;
    for (let index = 1; index < count; index++) {
      const crossings = scales.map((level) => firstCrossing(level, index, times[k], times[k + 1]));
      const earliestMs = Math.min(...crossings);
      const latestMs = Math.max(...crossings);
      const spreadPx = Math.abs(levels[index] - levels[index - 1]);
      if (earliestMs < latestMs && spreadPx)
        cuts.push({ partIndex, index, earliestMs, latestMs, spreadPx });
    }
  }
  return cuts;
}

// A change of step height or direction can leave a small net displacement
// at a shared keyframe. Require two calibrated trains, sustained levels
// on both sides and a measured join or a close retained bracket.
// A missing join stays unresolved even when the clock chooses a side.
export function joinStaircases(rows, jumps, { times, clock }) {
  for (let i = 1; i < times.length - 1 && jumps.length < 64; i++) {
    const ms = times[i];
    if (clock.progress[i] !== clock.offsets[i]) continue;
    const index = rows.findIndex((r) => r.ms >= ms);
    if (index < 2 || index + 1 >= rows.length) continue;
    const left = rows[index - 1],
      right = rows[index];
    if (left.px === right.px || Math.abs(left.px - right.px) > 2) continue;
    const next = jumps.findIndex((g) => g.index >= index);
    const before = jumps[next - 1],
      after = jumps[next];
    if (
      !before?.clockCut ||
      !after?.clockCut ||
      before.left.ms <= times[i - 1] ||
      after.right.ms >= times[i + 1] ||
      after.index <= index ||
      ms - left.ms > maxGapFraction * (ms - before.atMs) ||
      after.left.ms - ms < minPlateauFraction * (after.atMs - ms) ||
      rows.slice(before.index, index).some((r) => r.px !== left.px) ||
      rows.slice(index, after.index).some((r) => r.px !== right.px)
    )
      continue;
    if (right.ms === ms) {
      jumps.splice(next, 0, { left, right, index, atMs: ms, beforeJoin: true });
    } else if (
      ms - left.ms <= jumpResolutionMs &&
      right.ms - ms <= maxGapFraction * (after.atMs - ms) &&
      after.left.ms - right.ms >= minPlateauFraction * (after.atMs - ms) &&
      left.ms - before.right.ms >= minPlateauFraction * (ms - before.atMs)
    ) {
      jumps.splice(next, 0, { left, right, index, sourceMs: ms });
    }
  }
}

// A shifted step clock is admissible only when the initial jump is
// independently bracketed and every transition follows the same train.
function trainLevels(grid) {
  if (!grid.length) return;
  const levels = [grid[0].left.px];
  for (const g of grid) {
    if (levels.at(-1) !== g.left.px) return;
    levels.push(g.right.px);
  }
  const height = (levels.at(-1) - levels[0]) / grid.length;
  if (
    !Number.isFinite(height) ||
    !height ||
    levels.some((px, i) => Math.abs(px - levels[0] - i * height) > Math.abs(height) * 1e-5)
  )
    return;
  return { height, first: levels[0], last: levels.at(-1) };
}

// Add the initial step before flooring. Near an integer, this addition
// itself can change the represented level. Retain every measured bracket.
function shiftGrid(grid, read, from, to) {
  const level = (t) => ((read(t) - from) / (to - from)) * (grid.length + 1) + 1;
  if (!grid.every((g, j) => level(g.left.ms) < j + 2 && level(g.right.ms) >= j + 2)) return;
  grid.forEach((g, j) => {
    g.atMs = firstCrossing(level, j + 2, g.left.ms, g.right.ms);
  });
  return level;
}

function calibrateStarts(jumps, { times, clock }, read) {
  const { activation, offsets, progress } = clock;
  const [first] = jumps;
  if (
    read(times[1]) !== progress[1] ||
    first.delayedStart !== clock.delayMs ||
    first.left.ms > activation.beforeMs ||
    first.right.ms < activation.afterMs ||
    read(activation.afterMs) !== activation.progress
  )
    return;
  const inside = jumps.slice(1).filter((g) => g.right.ms < times[1]);
  if (!inside.every((g) => g.clockCut)) return;
  const left = trainLevels([first, ...inside]);
  if (!left) return;
  const ms = times[1];
  const level = shiftGrid(inside, read, 0, offsets[1]);
  if (!level || times.length < 3) return;

  // A second train may jump immediately too. Require both sides to
  // predict the same keyframe and rule out a single terminal jump.
  const following = jumps.filter((g) => g.left.ms > ms && g.right.ms < times[2]);
  if (following.length < 2 || !following.every((g) => g.clockCut)) return;
  const right = trainLevels(following);
  if (!right) return;
  const fromLeft = left.last + left.height;
  const fromRight = right.first - right.height;
  const tolerance = Math.min(Math.abs(left.height), Math.abs(right.height)) * 1e-5;
  if (
    !Number.isFinite(fromLeft) ||
    !Number.isFinite(fromRight) ||
    Math.abs(fromLeft - fromRight) > tolerance ||
    Math.abs(left.last - right.first) <= tolerance
  )
    return;
  const gap = jumps.find((g) => g.sourceMs === ms || g.left.ms === ms || g.right.ms === ms);
  if (!gap) return;
  const marker = gap.left.ms === ms ? gap.left : gap.right.ms === ms ? gap.right : null;
  if (
    marker &&
    marker.px !== left.last &&
    marker.px !== right.first &&
    Math.abs(marker.px - fromLeft) > tolerance
  )
    return;
  if (!shiftGrid(following, read, offsets[1], offsets[2])) return;

  // Rounding can reach the terminal level just below unit progress.
  // The missing position remains unresolved, even with two estimates.
  const target = inside.length + 2;
  if (
    gap.sourceMs !== ms ||
    gap.left.px !== left.last ||
    gap.right.px !== right.first ||
    progress[1] >= offsets[1] ||
    level(ms) < target ||
    level(gap.left.ms) >= target ||
    read(gap.right.ms) < offsets[1]
  )
    return;
  const enter = firstCrossing(level, target, gap.left.ms, ms);
  const exit = firstCrossing(read, offsets[1], ms, gap.right.ms);
  gap.join = { ms, enter, exit, index: gap.index, px: fromLeft + (fromRight - fromLeft) / 2 };
}

// A short return can lose the closest reading on either edge. Require
// three measured constant runs and two consecutive source markers whose
// recorded progress agrees with the observed side of each boundary.
// Preserve the original gaps even when the markers select playback times.
export function pulseCuts(rows, source) {
  if (rows[0].px !== rows.at(-1).px) return;
  const gaps = stepGaps(rows);
  if (gaps.length !== 2) return;
  const [a, b] = gaps;
  if (
    a.index < 2 || b.index - a.index < 3 || b.index + 1 >= rows.length ||
    rows.some((r, i) => r.px !== (i < a.index || i >= b.index ? rows[0].px : a.right.px))
  )
    return;
  const { times, clock } = source;
  const first = times.findIndex((ms) => ms >= a.left.ms);
  if (first < 1 || !(times[first + 2] > b.right.ms)) return;
  const width = times[first + 1] - times[first];
  if (width >= 1 || b.left.ms - a.right.ms < minPlateauFraction * width) return;
  for (const [j, gap] of gaps.entries()) {
    const i = first + j;
    const ms = times[i];
    const { left, right } = gap;
    const before = clock.progress[i] < clock.offsets[i];
    if (
      ms < left.ms || ms > right.ms || (ms === left.ms && !before) || (ms === right.ms && before) ||
      right.ms - left.ms > maxGapFraction * width ||
      Math.min(ms - left.ms, right.ms - ms) > 3 * joinProbeSpan(ms)
    )
      return;
    gap.sourceMs = ms;
  }
  return gaps;
}

// The same millisecond value can round to either side of an offset on
// the source clock. Only refine a jump already seen in the retained data.
export function alignProgress(jumps, source, rows) {
  const applied = [];
  if (!source) return applied;
  const { times, clock } = source;
  const { measured, progress } = measuredTimebase(source);
  const calibrated = measured && times.every((t, i) =>
    i === times.length - 1 || progress(t) === clock.progress[i],
  );
  for (const gap of jumps) {
    const { left, right, index, delayedStart } = gap;
    let { sourceMs } = gap;
    // A nearby side probe may be absent. Only use a single marker
    // when both levels still repeat and the gap remains localized.
    if (
      sourceMs === undefined && !gap.clockCut && right.ms - left.ms <= jumpResolutionMs &&
      rows?.[index - 2]?.px === left.px && rows[index + 1]?.px === right.px
    ) {
      const i = times.findIndex((t) => t >= left.ms);
      if (
        i > 0 && times[i] < right.ms && times[i + 1] > right.ms &&
        Math.min(times[i] - left.ms, right.ms - times[i]) <= 3 * joinProbeSpan(right.ms) &&
        (times[i] > left.ms || clock.progress[i] < clock.offsets[i])
      )
        sourceMs = times[i];
    }
    const start = clock.activation;
    if (start && delayedStart === clock.delayMs && left.ms <= start.beforeMs && start.afterMs <= right.ms) {
      gap.atMs = start.afterMs;
      applied.push({ ms: delayedStart, side: 'activation', estimatedMs: gap.atMs });
    } else if (sourceMs !== undefined && left.ms <= sourceMs && sourceMs <= right.ms) {
      const i = times.indexOf(sourceMs);
      if (i < 1 || i >= times.length - 1) continue;
      const before = clock.progress[i] < clock.offsets[i];
      gap.atMs = before ? Math.min(right.ms, sourceMs + 16 * Number.EPSILON * right.ms) : sourceMs;
      // A fixed epsilon can skip the first representable crossing.
      // Use the calibrated timebase only inside the retained bracket.
      if (before && calibrated && progress(right.ms) >= clock.offsets[i])
        gap.atMs = firstCrossing(progress, clock.offsets[i], sourceMs, right.ms);
      if (before && gap.atMs === sourceMs) gap.atMs = right.ms;
      applied.push({ ms: sourceMs, side: before ? 'before' : 'after', estimatedMs: gap.atMs });
    }
  }
  return applied;
}

// A train may have a delay or a held tail. Infer the period from one
// supported end only when all the other brackets constrain the same
// interval. The midpoint is an estimate, never a new measurement.
function oneSidedGrid(inside, start, end, fromStart) {
  if (inside.length < 3) return;
  let lo = 0,
    hi = (end - start) / (inside.length + 1);
  for (const [j, { left, right }] of inside.entries()) {
    const k = fromStart ? j + 1 : inside.length - j;
    lo = Math.max(lo, (fromStart ? left.ms - start : end - right.ms) / k);
    hi = Math.min(hi, (fromStart ? right.ms - start : end - left.ms) / k);
  }
  if (hi <= lo || end - start - hi * (inside.length + 1) <= jumpResolutionMs) return;
  const period = lo + (hi - lo) / 2;
  const grid = inside.map((g, j) =>
    fromStart ? start + (j + 1) * period : end - (inside.length - j) * period,
  );
  if (
    inside.every(
      ({ left, right }, j) => right.ms - left.ms <= period / 100 && left.ms < grid[j] && grid[j] <= right.ms,
    )
  )
    return grid;
}

// For jump i the observed interval bounds the common period by
// (left - start) / i < period <= (right - start) / i. Intersect
// only narrow brackets, so a wide jump cannot justify itself.
function periodSupport(inside, start, period) {
  let lower = 0,
    upper = Infinity,
    count = 0;
  for (const [i, { left, right }] of inside.entries()) {
    if (right.ms - left.ms > period / 100) continue;
    // Apply the same clock tolerance as bracketTime before intersecting.
    // The final grid must still place each cut inside its observed bracket.
    const slack = roundingSlack(right.ms);
    lower = Math.max(lower, (left.ms - start - slack) / (i + 1));
    upper = Math.min(upper, (right.ms - start + slack) / (i + 1));
    count++;
  }
  if (count < 2 || period <= lower || period > upper) return Infinity;
  return (upper - lower) * (inside.length + 1);
}

// Reserve a single end jump for a well localized transition. A mixed
// staircase can change direction and have unequal spacing and heights.
export function stepCuts(rows, times, sourceTimes = [], approaches) {
  const gaps = stepGaps(rows, times);
  if (gaps.length > 64) return [];
  const localized = ({ left, right }) => right.ms - left.ms <= jumpResolutionMs;
  for (const gap of gaps) {
    if (gap.afterJoin) gap.atMs = bracketTime(gap, gap.left.ms);
    if (gap.inferredJoin) gap.atMs = bracketTime(gap, gap.left.ms + (gap.right.ms - gap.left.ms) / 2);
  }
  if (!gaps.length) return [];
  // A missing source position is never a plateau sample. Its time can
  // constrain a grid in the same gap without choosing a side of a jump.
  const turns = sourceTimes.length ? plateauTurns(rows, times) : [];
  const extra = sourceTimes.filter((ms, j) => {
    const i = rows.findIndex((r) => r.ms > ms);
    if (i < 1 || sourceTimes[j - 1] > rows[i - 1].ms || sourceTimes[j + 1] < rows[i].ms) return false;
    const edge = gaps.find((g) => g.inferredJoin && g.index === i);
    if (edge) edge.sourceMs = ms;
    // A moving leg can meet a staircase between observations. Its
    // missing time may constrain the next grid only on a retained hold.
    const enteringHold = rows[i].px === rows[i + 1]?.px && turns.includes(rows[i].ms);
    // A small shift between two repeated levels is below the jump
    // detector's floor. A close keyframe can still anchor the periods
    // on either side. Never infer a jump or a position from that time.
    const left = rows[i - 1],
      right = rows[i];
    const betweenHolds =
      left.px === rows[i - 2]?.px &&
      right.px === rows[i + 1]?.px &&
      Math.abs(right.px - left.px) <= 2 &&
      Math.min(ms - left.ms, right.ms - ms) <= jumpResolutionMs;
    return !!edge || left.px === right.px || enteringHold || betweenHolds;
  });
  // An observed departure just after a source delay can anchor the
  // following period. Keep the observed gap and its playback estimate.
  const first = gaps[0];
  if (
    extra.length &&
    first.delayedStart === undefined &&
    first.index === rows.findIndex((r) => r.px !== rows[0].px) &&
    rows[first.index + 1]?.px === first.right.px
  ) {
    first.delayedStart = extra.findLast(
      (ms) => ms < first.left.ms && first.right.ms - ms <= jumpResolutionMs,
    );
  }
  const isolated =
    gaps.length === 1 &&
    !first.afterJoin &&
    !first.beforeJoin &&
    !first.inferredJoin &&
    !first.terminal &&
    first.delayedStart === undefined;
  const anchors = [
    rows[0].ms,
    ...times,
    ...extra,
    ...gaps.filter((g) => g.inferredJoin && g.sourceMs === undefined).map((g) => g.atMs),
    rows.at(-1).ms,
  ].sort((a, b) => a - b);
  for (let i = 1; i < anchors.length; i++) {
    const start = anchors[i - 1],
      end = anchors[i];
    const inside = gaps.filter((g) => g.left.ms > start && g.right.ms < end && g.delayedStart !== start);
    if (!inside.length) continue;
    // Removing one observation can widen a bracket past the acquisition
    // target. Only a complete, supported grid can recover these jumps.
    // Never apply the first-new-reading fallback to a wider gap.
    const period = (end - start) / (inside.length + 1);
    const wide = inside.some((g) => !localized(g) && g.right.ms - g.left.ms > period / 100);
    const uncertainty = periodSupport(inside, start, period);
    let proposed = false;
    if (
      wide &&
      (uncertainty > period / 100 || inside.some((g) => g.right.ms - g.left.ms > period * maxGapFraction))
    ) {
      // A partial first plateau is a hypothesis only. Require at least
      // two real readings on every level. The caller must independently
      // recover its position from the preceding continuous movement.
      if (!approaches || !extra.includes(start) || inside.length < 2) continue;
      const recorded = rows.filter((r) => r.ms > start && r.ms <= end);
      if (
        recorded.at(-1)?.ms !== end ||
        !turns.includes(recorded[0].ms) ||
        recorded[0].px !== recorded[1]?.px
      )
        continue;
      const tolerance = Math.abs(recorded[0].px - recorded.at(-1).px) * 1e-6;
      const model = detect(recorded, 0, tolerance, false, start);
      if (model.status !== 'approximation' || model.count !== inside.length + 1) continue;
      proposed = true;
    }
    // A shared period is admissible only when every predicted jump is
    // bracketed by actual readings and successive displacements agree.
    const height = inside[0].right.px - inside[0].left.px;
    if (!Number.isFinite(height)) continue;
    const matches = ({ left, right }) => Math.abs(right.px - left.px - height) <= Math.abs(height) * 1e-5;
    if (!inside.every((g, j) => matches(g) && (!j || inside[j - 1].right.px === g.left.px))) continue;
    const leading = gaps.some(
      (g) =>
        matches(g) &&
        g.right.px === inside[0].left.px &&
        [g.left.ms, g.right.ms, g.delayedStart, g.atMs, g.sourceMs].includes(start),
    );
    const trailing = gaps.some(
      (g) =>
        matches(g) &&
        g.left.px === inside.at(-1).right.px &&
        [g.left.ms, g.right.ms, g.atMs, g.sourceMs].includes(end),
    );
    if (inside.length === 1 && !leading && !trailing) {
      // steps(2, jump-none) has no matching terminal displacement.
      // Require two sustained, uninterrupted levels and an independently
      // anchored midpoint inside the measured transition interval.
      const { left, right } = inside[0];
      const levels = rows.filter((r) => r.ms > start && r.ms < end);
      if (
        anchors.length < 3 ||
        right.ms - left.ms > period / 100 ||
        left.ms - levels[0].ms < minPlateauFraction * period ||
        levels.at(-1).ms - right.ms < minPlateauFraction * period ||
        levels.some((r) => r.px !== (r.ms <= left.ms ? left.px : right.px))
      )
        continue;
    }
    let grid = inside.map((g, j) => bracketTime(g, start + (end - start) * ((j + 1) / (inside.length + 1))));
    if (grid.includes(undefined)) {
      if (wide || leading === trailing) continue;
      grid = oneSidedGrid(inside, start, end, leading);
      if (!grid) continue;
      for (const gap of inside) gap.estimatedPeriod = true;
    }
    if (proposed) {
      approaches.add(start);
      for (const gap of inside) gap.estimatedPeriod = true;
    }
    inside.forEach((g, j) => {
      g.atMs = grid[j];
      if (!g.estimatedPeriod && inside.length >= 2) g.periodMs = period;
      if (extra.includes(start) || extra.includes(end))
        g.sourceGrid = [start, end].filter((ms) => extra.includes(ms));
    });
    // A withheld endpoint probe can leave a long final interval. Only
    // extend a supported train across a measured, uninterrupted plateau.
    // Keep the entire gap as uncertainty, including the inferred endpoint.
    const last = gaps.at(-1);
    if (trailing && last.right === rows.at(-1) && last.right.ms === end && !localized(last)) {
      const previous = inside.at(-1);
      const interval = end - grid.at(-1);
      const measured = last.left.ms - previous.right.ms;
      const gap = end - last.left.ms;
      // A tight extrapolation still requires a measured majority of
      // the final plateau. With fewer constraints require a longer hold.
      const supported =
        (uncertainty <= jumpResolutionMs && gap <= interval / 2) ||
        (inside.length >= 3 && gap <= maxGapFraction * interval) ||
        (!wide && !previous.estimatedPeriod && measured >= 0.9 * interval && gap <= interval / 10);
      if (
        supported &&
        measured >= minPlateauFraction * interval &&
        rows.slice(previous.index, last.index).every((r) => r.px === last.left.px)
      ) {
        last.atMs = end;
        last.estimatedTerminal = true;
      }
    }
  }
  return gaps.filter((g) => (!isolated && localized(g)) || g.atMs !== undefined);
}

// A single near-edge observation can hide a wide gap to the next
// sample on the same plateau. Seek extra readings on the sparse side
// before trusting that the bracket can survive an omission.
export function sparseSides(rows, hints) {
  const times = [];
  const cuts = stepCuts(rows, hints);
  for (const { left, right, index, periodMs } of cuts) {
    if (!periodMs || right.ms - left.ms > jumpResolutionMs) continue;
    const before = rows[index - 2],
      after = rows[index + 1];
    const maxGap = periodMs * maxGapFraction;
    if (before?.px === left.px && right.ms - before.ms > maxGap)
      times.push([left.ms, before.ms]);
    if (after?.px === right.px && after.ms - left.ms > maxGap)
      times.push([right.ms, after.ms]);
  }
  // At the end of a continuous movement, a distant first repeat
  // can stretch the curve into the hold when the join is omitted.
  for (let j = 1; j + 1 < hints.length; j++) {
    const ms = hints[j];
    const i = rows.findIndex((r) => r.ms === ms);
    if (!movingToHold(rows, i) || rows[i + 1].ms - ms <= jumpResolutionMs) continue;
    const next = rows[i + 1];
    const gap = cuts.find((g) => g.left.ms > ms);
    if (gap?.periodMs && gap.right.ms < hints[j + 1] && gap.left.px === next.px)
      times.push([ms, next.ms, joinProbeSpan(ms)]);
  }
  return times;
}

// Limit extra support to observed turns into a hold. A discontinuity
// right at the marker can otherwise masquerade as a new staircase.
export function movingToHold(rows, i) {
  if (i < 3 || !rows[i + 1] || rows[i].px !== rows[i + 1].px) return false;
  const a = rows[i].px - rows[i - 1].px;
  const b = rows[i - 1].px - rows[i - 2].px;
  const c = rows[i - 2].px - rows[i - 3].px;
  return a * b > 0 && b * c > 0;
}
