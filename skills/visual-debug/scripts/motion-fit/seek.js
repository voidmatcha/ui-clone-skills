import { auditReadbacks, readbackLog } from './readback.js';
import { playback, samplePlayback } from './playback.js';
import { compareMotion } from './compare.js';
import { fitForSampling, fitMotion, prepareHoldout, validateFolds } from './motion.js';
import { estimateArrival, legTolerance } from './legs.js';
import {
  consistentPeriods,
  stepGaps,
  sparseSides,
  movingToHold,
  jumpResolutionMs,
  joinProbeSpan,
} from './steps.js';
import { readTrack, subjectGuard } from './track.js';
import { checkGapLimit, clockTolerance, gapProbes, midpoint } from './schedule.js';
import {
  checkUnlocatedSteps,
  refineJumps,
  narrowTransition,
  rescanRest,
  scanChord,
  traceRamp,
  rampChecks,
  traceApproach,
  hiddenDeparture,
  traceReturn,
  tracePlateau,
  traceDrift,
  possibleDrift,
  smoothRun,
  supportRest,
  tightenJumps,
  splitJumps,
  checkCentered,
} from './refinement.js';
import { seedClock, checkKeys } from './probe.js';
import { readSourceClock } from './clock.js';

const fields = new Set([
  'expectedTimesMs',
  'keyframeTimesMs',
  'sourceKeyframeTimesMs',
  'sourceClock',
  'measure',
  'maxSamples',
  'maxErrorPx',
  'maxGapMs',
  'refineJumpTimes',
  'refineRamps',
]);
const sampleFields = new Set(['ms', 'px', 'gapBefore', 'reason', 'readbackMs', 'resolutionMs', 'subjectKey']);

const shortLegInteriorSamples = 12;

// Keep each earlier check in its interval after a split. Only the
// new interval without a scheduled observation needs a midpoint.
function validationTimes(training, previous) {
  let cursor = 0;
  return training
    .slice(1)
    .map((r, i) => (previous[cursor] < r.ms ? previous[cursor++] : midpoint(training[i].ms, r.ms)));
}

function followsChord(rows, maxErrorPx) {
  const first = rows[0], last = rows.at(-1);
  const span = last.px - first.px;
  return Number.isFinite(span) && rows.every(({ ms, px }) => {
    const progress = (ms - first.ms) / (last.ms - first.ms);
    return Math.abs(px - first.px - span * progress) <= maxErrorPx;
  });
}

// A periodic displacement can be zero at every seed and midpoint.
// Vary the phase across the recording, keeping the new checks entirely
// out of training. Retain the original midpoints even on a tight budget.
function checkCadence(rows, diagnostics, spare, maxErrorPx, nested = false) {
  const slots = Math.min(16, rows.length - 1);
  const count = nested ? slots : Math.min(slots, spare);
  if (spare <= 0 || !followsChord(rows, maxErrorPx)) return;
  // Visit the middle of each remaining range first. With a fixed
  // number of slots, increasing the budget preserves earlier checks.
  const ranges = [[0, count]];
  for (const [lo, hi] of ranges) {
    if (spare <= 0) break;
    const i = Math.floor((lo + hi) / 2);
    if (lo < i) ranges.push([lo, i]);
    if (i + 1 < hi) ranges.push([i + 1, hi]);
    const index = Math.floor(((i + 0.5) * (rows.length - 1)) / count);
    const a = rows[index].ms,
      b = rows[index + 1].ms;
    // The square roots of positive half-integers avoid the recurring
    // binary fractions already covered by midpoint subdivision.
    const phase = Math.sqrt(i + 1.5) % 1;
    const ms = a + (b - a) * phase;
    const tolerance = clockTolerance(b);
    if (ms - a > tolerance && b - ms > tolerance && Math.abs(ms - diagnostics[index]) > tolerance) {
      diagnostics.push(ms);
      spare--;
    }
  }
  diagnostics.sort((a, b) => a - b);
}

// A peak can fall between a seed and its midpoint. Cover both sides of
// one isolated turn without letting the new observations steer the fit.
function checkTurn(rows, diagnostics, spare) {
  let turn = -1,
    direction = 0;
  for (let i = 1; i < rows.length; i++) {
    const sign = Math.sign(rows[i].px - rows[i - 1].px);
    if (!sign) return;
    if (direction && sign !== direction) {
      if (turn !== -1) return;
      turn = i - 1;
    }
    direction = sign;
  }
  if (turn < 0) return;
  // Add thirds first. The two remaining sixths complement the reserved midpoint.
  // Finally bisect the inner gap on each side before the ordered holdout pass.
  for (const fraction of [1 / 3, 2 / 3, 1 / 6, 5 / 6, 1 / 4]) {
    if (spare < 2) break;
    const pair = [turn - 1, turn + 1].map((i) =>
      rows[turn].ms + fraction * (rows[i].ms - rows[turn].ms),
    );
    if (
      pair.some(
        (ms) =>
          rows.some((r) => Math.abs(ms - r.ms) <= clockTolerance(ms)) ||
          diagnostics.some((t) => Math.abs(ms - t) <= clockTolerance(ms)),
      )
    )
      continue;
    diagnostics.push(...pair);
    spare -= 2;
  }
  diagnostics.sort((a, b) => a - b);
  return rows[turn];
}

// Fit constant acceleration to three moving readings. The nearer
// crossing of the held value is a diagnostic time only. Use the
// conjugate form of the quadratic formula for nearly linear motion.
function curvedEdge(held, moving, next, third) {
  const first = (next.px - moving.px) / (next.ms - moving.ms);
  const second = (third.px - next.px) / (third.ms - next.ms);
  const a = (second - first) / (third.ms - moving.ms);
  const b = first - a * (next.ms - moving.ms);
  const c = moving.px - held.px;
  if (!a || !(b * first > 0)) return NaN;
  const discriminant = b * b - 4 * a * c;
  if (!(discriminant > 0)) return NaN;
  return moving.ms - (2 * c) / (b + Math.sign(b) * Math.sqrt(discriminant));
}

// Near a steep edge, the distance from rest can grow as K * t^p.
// Dividing two log ratios eliminates both K and p. The time ratio
// decreases with the distance from the edge to the first moving row.
// Use its root only to request a measurement inside the observed gap.
function powerEdge(rows, direction) {
  const index = direction > 0 ? 0 : rows.length - 1;
  const rest = rows[index];
  let i = index;
  while (rows[i]?.px === rest.px) i += direction;
  if (Math.abs(i - index) < 2) return;
  const a = rows[i],
    b = rows[i + direction],
    c = rows[i + 2 * direction];
  if (!c) return;
  const u = (b.px - rest.px) / (a.px - rest.px);
  const v = (c.px - rest.px) / (a.px - rest.px);
  if (!(v > u && u > 1)) return;
  const target = Math.log(u) / Math.log(v);
  const near = Math.abs(b.ms - a.ms),
    far = Math.abs(c.ms - a.ms);
  const ratio = (x) => Math.log1p(near / x) / Math.log1p(far / x);
  let lo = clockTolerance(a.ms),
    hi = Math.abs(rows[i - direction].ms - a.ms);
  if (!(ratio(lo) > target && target > ratio(hi))) return;
  for (let j = 0; j < 40; j++) {
    const mid = lo + (hi - lo) / 2;
    if (ratio(mid) > target) lo = mid;
    else hi = mid;
  }
  if (Math.log(u) < Math.log1p(near / hi)) return a.ms - direction * hi;
}

function checkRampEdges(rows, diagnostics, spare) {
  // A ramp can leave a hold between the midpoint and either quarter.
  // Project the adjacent secant back to the held value only to choose
  // an independent check. Keep the original midpoint and quarter reads.
  const curved = [];
  let remaining = Math.min(16, spare);
  for (let i = 1; i < rows.length; i++) {
    if (remaining < 1) break;
    const forward = rows[i - 2]?.px === rows[i - 1].px;
    const backward = rows[i + 1]?.px === rows[i].px;
    if (forward === backward) continue;
    const held = rows[forward ? i - 1 : i];
    const moving = rows[forward ? i : i - 1];
    const next = rows[forward ? i + 1 : i - 2];
    if (!next) continue;
    const delta = moving.px - held.px;
    if (!delta) continue;
    const ms = moving.ms - (delta / (next.px - moving.px)) * (next.ms - moving.ms);
    const tolerance = clockTolerance(rows[i].ms);
    const third = rows[forward ? i + 2 : i - 3];
    if (third && delta * (next.px - moving.px) > 0 && delta * (third.px - next.px) > 0) {
      const projected = curvedEdge(held, moving, next, third);
      if (
        projected - rows[i - 1].ms > tolerance &&
        rows[i].ms - projected > tolerance
      )
        curved.push(projected);
    }
    if (
      !Number.isFinite(ms) ||
      ms - rows[i - 1].ms <= tolerance ||
      rows[i].ms - ms <= tolerance ||
      diagnostics.some((t) => Math.abs(ms - t) <= tolerance)
    )
      continue;
    diagnostics.push(ms);
    remaining--;
  }
  // Keep all secant checks first, including on tight budgets.
  for (const ms of curved) {
    if (!remaining) break;
    if (diagnostics.some((t) => Math.abs(ms - t) <= clockTolerance(ms))) continue;
    diagnostics.push(ms);
    remaining--;
  }
  diagnostics.sort((a, b) => a - b);
}

// Subpixel staircases can pass all midpoint checks as a smooth ramp.
// Sample both quarters of changes beside repeated levels. Prefer gaps
// with measured plateaus on both sides. Never infer a jump from these.
function checkLevels(rows, diagnostics, spare) {
  const both = [],
    one = [];
  for (let i = 1; i < rows.length; i++) {
    const a = rows[i - 1],
      b = rows[i];
    if (a.px === b.px || Math.abs(a.px - b.px) > 2) continue;
    const left = rows[i - 2]?.px === a.px,
      right = rows[i + 1]?.px === b.px;
    if (left || right) (left && right ? both : one).push(i);
  }
  if (both.length + one.length < 2) return;
  let remaining = Math.min(16, spare);
  for (const i of both.concat(one)) {
    if (remaining < 2) break;
    const a = rows[i - 1].ms,
      b = rows[i].ms;
    const quarter = (b - a) / 4;
    const x = a + quarter,
      y = b - quarter;
    const mid = diagnostics[i - 1];
    if (Math.min(x - a, mid - x, y - mid, b - y) <= clockTolerance(b)) continue;
    diagnostics.push(x, y);
    remaining -= 2;
  }
  diagnostics.sort((a, b) => a - b);
}

// Short staircases can match a nominal grid at every midpoint while
// changing slightly early or late. Check the two sides independently
// of the value exactly at the discontinuity.
function checkJumpSides(training, diagnostics, hints, spare, seedIntervals = Infinity) {
  const gaps = stepGaps(training, hints);
  if (gaps.length < 2) return;
  // A sustained final level contributes a full period without a
  // jump at the endpoint. Check its entry along with the earlier cuts.
  const held = gaps.at(-1).right.ms !== hints[1];
  const count = gaps.length + Number(held);
  // A sparse single-leg recording has dedicated grid and tail checks.
  // Extend it only when seed intervals outnumber the proposed steps.
  if (count >= seedIntervals || count > 64 || (held && gaps.at(-1).right.px !== training.at(-1).px)) return;
  const period = (hints[1] - hints[0]) / count;
  if (period <= 2 * jumpResolutionMs) return;
  const checks = [];
  // Even a partial set of side checks can disprove the grid. A wide
  // bracket suggests a diagnostic only, never a new fit position.
  const wide = gaps.some(({ left, right }) => right.ms - left.ms > jumpResolutionMs);
  if (wide || held) {
    const height = gaps[0].right.px - gaps[0].left.px;
    if (gaps.some(({ left, right }) => Math.abs(right.px - left.px - height) > Math.abs(height) * 1e-5))
      return;
  }
  for (const [i, { left, right }] of gaps.slice(0, count - 1).entries()) {
    const ms = hints[0] + (i + 1) * period;
    // A different order of operations can place the proposed cut
    // just outside a reading. Keep the side checks in that case.
    // Neither the bracket nor the fitted time is adjusted.
    const slack = 16 * Number.EPSILON * ms;
    if (left.ms - ms > slack || ms - right.ms > slack) return;
    const span = joinProbeSpan(ms);
    for (const t of [ms - span, ms + span]) {
      const near = (time) => Math.abs(time - t) <= clockTolerance(t);
      if (!training.some((r) => near(r.ms)) && !diagnostics.some(near))
        checks.push({ t, width: t < ms ? ms - left.ms : right.ms - ms });
    }
  }
  checks.sort((a, b) => b.width - a.width);
  for (const { t } of checks.slice(0, spare)) diagnostics.push(t);
  diagnostics.sort((a, b) => a - b);
  return checks.slice(spare).map(({ t }) => t);
}

// Repeated plateaus can hide an isolated level with just one reading.
// Require a common displacement and measured support for the same
// period on either side. The grid suggests times only, never positions.
function shortStepSupport(rows, diagnostics) {
  if (rows[0].px !== rows[1].px) return;
  const changes = [];
  for (let i = 1; i < rows.length; i++) {
    if (rows[i - 1].px !== rows[i].px) changes.push(i);
  }
  const first = rows[0],
    end = rows.at(-1),
    count = changes.length;
  if (count < 3 || count > 64 || changes.at(-1) !== rows.length - 1) return;
  const height = (end.px - first.px) / count;
  const period = (end.ms - first.ms) / count;
  if (!Number.isFinite(height) || Math.abs(height) <= 2 || period <= 2 * jumpResolutionMs) return;
  const pending = [];
  const widths = changes.map((i) => rows[i].ms - rows[i - 1].ms);
  const narrow = (j) => j >= 0 && j < count && widths[j] <= jumpResolutionMs;
  for (const [j, i] of changes.entries()) {
    const left = rows[i - 1],
      right = rows[i];
    const cut = right === end ? end.ms : first.ms + (j + 1) * period;
    if (
      Math.abs(right.px - left.px - height) > Math.abs(height) * 1e-5 ||
      cut < left.ms ||
      cut > right.ms
    )
      return;
    if (narrow(j)) continue;
    // The singleton may be on either side of the wide gap.
    const single = changes[j + 1] === i + 1 ? j : j - 1;
    if (
      !narrow(single - 1) ||
      changes[single + 1] !== changes[single] + 1 ||
      !narrow(single + 2)
    )
      return;
    // Use the tighter neighboring bracket as a scale. Sample each
    // side in threes so existing folds retain their observations.
    const span = Math.min(widths[single - 1], widths[single + 2]);
    const tick = Math.sqrt(span * joinProbeSpan(cut));
    if (tick * 8 >= span || tick <= 4 * clockTolerance(cut)) return;
    for (const delta of [-span, -span / 2, -tick, 2 * tick, span / 2, span]) {
      const ms = cut + delta;
      const tolerance = 4 * clockTolerance(ms);
      if (
        ms - left.ms <= tolerance ||
        right.ms - ms <= tolerance ||
        diagnostics.some((t) => Math.abs(t - ms) <= tolerance)
      )
        return;
      pending.push(ms);
    }
  }
  // Preserve the approach if a fold omits the first plateau reading.
  if (pending.length && rows[1].ms - first.ms > jumpResolutionMs) {
    for (const n of [1, 2, 3]) {
      const ms = first.ms + n * joinProbeSpan(first.ms);
      const tolerance = 4 * clockTolerance(ms);
      if (
        rows[1].ms - ms <= tolerance ||
        ms - first.ms <= n * tolerance ||
        diagnostics.some((t) => Math.abs(t - ms) <= tolerance)
      )
        return;
      pending.push(ms);
    }
  }
  return pending;
}

// A singleton followed by a double displacement can hide a whole
// level before a terminal jump. Use the preceding measured staircase
// to target reads, never to supply positions or to declare a cut.
function missingTailPeriod(rows, start) {
  const end = rows.at(-1),
    last = rows.at(-2),
    prior = rows.at(-3);
  const height = last.px - prior.px;
  if (
    prior.px !== rows.at(-4)?.px ||
    Math.abs(height) <= 2 ||
    Math.abs(end.px - last.px - 2 * height) > Math.abs(height) * 1e-5
  )
    return;
  const first = rows.find((r) => r.ms === start);
  if (!first) return;
  const count = Math.round((end.px - first.px) / height);
  if (!Number.isFinite(count) || count < 5 || count > 64) return;
  const period = (end.ms - start) / count;
  if (period <= 2 * jumpResolutionMs) return;
  for (const { ms, px } of rows) {
    if (ms < start) continue;
    const level = ms === end.ms ? count : Math.floor((ms - start) / period);
    if (Math.abs(px - first.px - height * level) > Math.abs(height) * count * 1e-5) return;
  }
  return period;
}

// One seed per plateau can hide every step. A clock conversion can
// also put consecutive seeds on the same level and skip the next one.
// Use this hypothesis only to request readings, never to assign positions.
function staircaseSupport(rows, count, repeated, diagnostics, maxErrorPx) {
  const first = rows[0],
    end = rows.at(-1);
  const duration = end.ms - first.ms;
  const period = duration / count;
  const height = (end.px - first.px) / count;
  if (
    count > 64 ||
    period <= 2 * jumpResolutionMs ||
    !Number.isFinite(height) ||
    Math.abs(height) <= 2
  )
    return;
  let lastConflict = -1,
    supportedInterval = false;
  const coverage = Array.from({ length: count + 1 }, () => [0, 0]);
  for (const [i, { ms, px }] of rows.entries()) {
    const elapsed = ms - first.ms;
    const t = elapsed / period;
    const level = Math.round((px - first.px) / height);
    if (
      !Number.isFinite(level) ||
      level < 0 ||
      level > count ||
      Math.abs((px - first.px) / height - level) > 1e-5 ||
      t < level - clockTolerance(ms) / period ||
      t > level + 1 + clockTolerance(ms) / period
    )
      return;
    // Without a repeat, require exact displacements on a regular
    // cadence. The seconds clock must explain every measured level.
    if (
      !repeated &&
      (px !== first.px + height * i ||
        Math.abs(elapsed - (i / count) * duration) > clockTolerance(ms) ||
        Math.floor((elapsed / 1000 / (duration / 1000)) * count) !== i)
    )
      return;
    if (!repeated && Math.floor((elapsed / duration) * count) !== i) {
      // Require both ends of a full interval to disagree. An
      // isolated cut is too little evidence to prefer one clock.
      if (lastConflict === i - 1) supportedInterval = true;
      lastConflict = i;
    }
    if (t - level <= 0.25) coverage[level][1]++;
    if (level < count && level + 1 - t <= 0.25) coverage[level + 1][0]++;
  }
  // A fallback without the independent source clock needs exactly
  // reproducible positions, including the normalized CSS round trip.
  if (
    lastConflict >= 0 &&
    (!supportedInterval ||
      !consistentPeriods(duration, count) ||
      rows.some(({ px }, i) => first.px + (end.px - first.px) * (i / count) !== px))
  )
    return;
  // Seek twice on each side so a single omission retains a neighboring
  // value. Reuse prior reads in the adjoining quarter of each plateau.
  const protectedClock = [...diagnostics, ...rows.map((r) => r.ms)];
  const pending = [];
  const checks = [];
  const tick = Math.min(period / 24, jumpResolutionMs / 4);
  for (let i = 1; i <= count; i++) {
    const cut = first.ms + i * period;
    // Near a jump, both neighbors can agree with competing clocks.
    // Preserve any existing cut observation or check it independently.
    if (i < count && !protectedClock.includes(cut)) {
      if (protectedClock.some((ms) => Math.abs(ms - cut) <= 4 * clockTolerance(cut))) return;
      checks.push(cut);
      protectedClock.push(cut);
    }
    for (const direction of [-1, 1]) {
      if (i === count && direction === 1) continue;
      let needed = 2 - coverage[i][direction === 1 ? 1 : 0];
      for (let shift = 1; needed > 0 && shift <= 4; shift++) {
        const span = !repeated && !pending.length ? joinProbeSpan(cut) : shift * tick;
        const ms = cut + direction * span;
        if (protectedClock.some((t) => Math.abs(t - ms) <= 4 * clockTolerance(ms))) continue;
        pending.push(ms);
        protectedClock.push(ms);
        needed--;
      }
      if (needed > 0) return;
    }
  }
  if (supportedInterval) {
    // Keep every independent check the unrefined clock would request.
    const prior = diagnostics.slice();
    checkCadence(rows, prior, 16, maxErrorPx);
    for (const t of prior) {
      if (diagnostics.includes(t)) continue;
      if (protectedClock.some((ms) => Math.abs(ms - t) <= 4 * clockTolerance(t))) return;
      checks.push(t);
      protectedClock.push(t);
    }
  }
  return { pending, checks };
}

// Acquire the reference directly. Extra training points narrow a discontinuity
// only when the measured value confirms one of its two neighboring levels.
// Each additional training point reserves one more diagnostic measurement.
export async function fitSeekableMotion(options) {
  checkKeys(options, fields, 'seekable motion');
  const { expectedTimesMs, maxSamples, maxGapMs, maxErrorPx = 0.5, measure } = options;
  const { refineJumpTimes, refineRamps = false } = options;
  if (typeof refineRamps !== 'boolean') throw new TypeError('Expected boolean refineRamps');
  if (refineJumpTimes !== undefined && typeof refineJumpTimes !== 'boolean') throw new TypeError('Expected boolean refineJumpTimes');
  if (maxGapMs !== undefined) checkGapLimit(maxGapMs);
  const independent = options.sourceClock === undefined ? null : readSourceClock(options.sourceClock);
  if (independent && (options.sourceKeyframeTimesMs !== undefined || options.keyframeTimesMs !== undefined))
    throw new TypeError('Use sourceClock without other keyframe options');
  const source = options.sourceKeyframeTimesMs !== undefined || !!independent;
  if (source && options.keyframeTimesMs !== undefined)
    throw new TypeError('Use either keyframeTimesMs or sourceKeyframeTimesMs');
  const keyframeTimesMs = independent
    ? independent.times
    : source
      ? options.sourceKeyframeTimesMs
      : options.keyframeTimesMs === undefined
        ? []
        : options.keyframeTimesMs;
  const seeds = seedClock(expectedTimesMs, maxSamples);
  if (seeds.length < 3) throw new RangeError('At least three seed times required');
  if (typeof measure !== 'function') throw new TypeError('Expected a measure function');
  if (!Number.isFinite(maxErrorPx) || maxErrorPx < 0) throw new RangeError('Invalid error limit');
  if (!Array.isArray(keyframeTimesMs) || keyframeTimesMs.length > 129)
    throw new RangeError('Expected at most 129 keyframeTimesMs');
  // Some runtime endpoints make a round trip through seconds. Resolve
  // only that exact representation of a planned endpoint. Never shift
  // seed observations, interior hints, measured times or holdout clocks.
  const endpoints = new Map([seeds[0], seeds.at(-1)].map((ms) => [(ms / 1000) * 1000, ms]));
  const sourceKeyframeTimesMs = Array.from(keyframeTimesMs);
  const normalized = sourceKeyframeTimesMs.map((ms) => endpoints.get(ms) ?? ms);
  // On a delayed animation the runtime can convert duration alone to
  // seconds and back before adding the delay. Recognize only the exact
  // terminal value of an ordered, delay-first clock starting at zero.
  const delay = sourceKeyframeTimesMs[0],
    plannedEnd = seeds.at(-1);
  if (
    seeds[0] === 0 &&
    sourceKeyframeTimesMs.length > 1 &&
    Number.isFinite(delay) &&
    delay > 0 &&
    delay < plannedEnd &&
    sourceKeyframeTimesMs.every(
      (ms, i) => Number.isFinite(ms) && (!i || ms > sourceKeyframeTimesMs[i - 1]),
    ) &&
    !sourceKeyframeTimesMs.includes(plannedEnd) &&
    sourceKeyframeTimesMs.at(-1) === delay + ((plannedEnd - delay) / 1000) * 1000
  ) {
    normalized[normalized.length - 1] = plannedEnd;
  }
  if (source && normalized.some((ms, i) => i && normalized[i - 1] >= ms))
    throw new RangeError('sourceKeyframeTimesMs requires ordered distinct times');
  const hints = [...new Set(normalized)];
  // One runtime alias can stand for a seed endpoint. Two distinct
  // supplied markers cannot both stand for that same instant.
  if (hints.length < new Set(sourceKeyframeTimesMs).size)
    throw new RangeError('Insufficient resolution for distinct keyframe times');
  if (hints.some((ms) => !Number.isFinite(ms) || ms < seeds[0] || ms > seeds.at(-1)))
    throw new RangeError('Keyframe times must be finite and inside the seed clock');
  hints.sort((a, b) => a - b);
  const times = [...new Set([...seeds, ...hints])].sort((a, b) => a - b);
  const capacity = Math.floor((maxSamples + 1) / 2);
  if (times.length > capacity)
    throw new RangeError('maxSamples must cover seeds, keyframes and every midpoint');
  // Fix the primary evaluation clock before measuring any positions.
  const reserved = times.slice(1).map((ms, i) => midpoint(times[i], ms));

  const requestsMs = [];
  const native = readbackLog();
  const checkSubject = subjectGuard();
  let coarseClock = false;
  async function read(ms) {
    const row = await measure(ms);
    checkKeys(row, sampleFields, 'measurement');
    checkSubject(row.subjectKey);
    const { ms: actual, px, gapBefore, reason } = row;
    if (
      actual !== ms ||
      !Number.isFinite(px) ||
      (gapBefore !== undefined && gapBefore !== false) ||
      reason != null
    )
      throw new RangeError('Invalid position or mismatched clock at ' + ms + ' ms');
    const resolution = row.resolutionMs;
    native.record(ms, row.readbackMs, resolution);
    if (resolution > clockTolerance(ms)) coarseClock = true;
    requestsMs.push(ms);
    return { ms, px };
  }

  const training = [];
  for (const ms of times) training.push(await read(ms));
  // The keyframe itself reveals only one side of a jump. Read toward
  // the adjoining movement, preserving any plateau at the keyframe.
  // Leave room for an independent sample on both sides of every new read.
  const extra = [],
    joinProbes = [],
    edgeProbes = [],
    plateauProbes = [];
  async function probeSide(ms, neighbor, span = joinProbeSpan(ms), log = joinProbes) {
    const side = neighbor < ms ? 'before' : 'after';
    const delta = Math.min(span, Math.abs(neighbor - ms) / 4);
    if (training.length + extra.length >= capacity) {
      log.push({ ms, side, status: 'budget' });
    } else if (delta <= 3 * clockTolerance(ms + delta)) {
      log.push({ ms, side, status: 'resolution' });
    } else {
      const reading = await read(neighbor < ms ? ms - delta : ms + delta);
      extra.push(reading);
      log.push({ ms, side, status: 'measured', reading });
      return reading;
    }
  }
  for (let i = 1; i + 1 < training.length; i++) {
    const { ms, px } = training[i];
    if (!hints.includes(ms)) continue;
    const prev = training[i - 1],
      next = training[i + 1];
    // Either the keyframe or the two adjacent measurements can establish
    // a plateau. A single end jump may continue into a curve immediately.
    if (prev.px !== px && (next.px === px || prev.px === training[i - 2]?.px)) await probeSide(ms, prev.ms);
    if (next.px === px || (prev.px !== px && next.px !== training[i + 2]?.px)) continue;
    // A seek back from the end to progress zero can retain the active
    // step in Chromium. Approach a suspected delayed start from rest,
    // just as the increasing validation clock will. Keep both readings.
    // When one seed lands on each level, a repeat is unavailable.
    // Two equal displacements are enough to request an approach from
    // rest, but still give no license to assume a jump.
    const height = next.px - px;
    const following = training[i + 2];
    // Reserve the post-marker reading and the wider follow-up first.
    // Equal displacements at equal times are also consistent with a ramp.
    const shortPlateau =
      following &&
      capacity - training.length - extra.length >= 3 &&
      Math.abs(following.px - next.px - height) <= Math.abs(height) * 1e-5 &&
      Math.abs(following.ms - next.ms - (next.ms - ms)) > clockTolerance(ms);
    const fromRest =
      Math.abs(height) > 2 &&
      (next.px === following?.px || shortPlateau) &&
      training.slice(0, i).every((r) => r.px === px);
    const tick = joinProbeSpan(ms);
    const keepSides =
      fromRest &&
      shortPlateau &&
      capacity - training.length - extra.length >= 5 &&
      Math.min(ms - prev.ms, next.ms - ms) >= 16 * tick &&
      tick * 2 < jumpResolutionMs / 2;
    if (fromRest) await probeSide(ms, prev.ms, jumpResolutionMs / 2);
    // Keep both close neighbors of the original edge. Read in ascending
    // order after the reset so that zero progress has one consistent side.
    if (keepSides) await probeSide(ms, prev.ms);
    const post = await probeSide(ms, next.ms);
    if (keepSides && post?.px === px) await probeSide(ms, next.ms, 2 * tick);
    // Probe beyond one microsecond of progress rounding if the first
    // reading still shows the old level. Never consume the fixed midpoint.
    const wider = 0.001 + joinProbeSpan(ms);
    if (
      fromRest &&
      post?.px === px &&
      wider <= (next.ms - ms) / 4 &&
      ms + wider - post.ms > 3 * clockTolerance(ms + wider)
    )
      await probeSide(ms, next.ms, wider);
  }
  const end = training.at(-1),
    prev = training.at(-2);
  if (hints.includes(end.ms) && prev.px === training.at(-3).px && Math.abs(end.px - prev.px) > 2)
    await probeSide(end.ms, prev.ms, jumpResolutionMs / 2);
  // A short plateau may have just one seed. Only investigate it beside
  // an observed plateau and between two matching displacements. Check
  // one quarter of a gap away, leaving the original midpoint untouched.
  const repeated = new Set();
  for (let i = 1; i < training.length; i++) {
    if (training[i - 1].px === training[i].px) repeated.add(i - 1).add(i);
  }
  // A confirmed repeat can support the next short level in either
  // direction. Each seed is considered once, even when both sides agree.
  const pending = new Set();
  function enqueueNeighbors(i) {
    if (i > 1) pending.add(i - 1);
    if (i + 2 < training.length) pending.add(i + 1);
  }
  for (const i of repeated) enqueueNeighbors(i);
  const firstRepeat = repeated.values().next().value;
  for (const i of pending) {
    const { ms, px } = training[i];
    const left = training[i - 1],
      right = training[i + 1];
    if (hints.includes(ms) || repeated.has(i)) continue;
    const height = px - left.px;
    if (Math.abs(height) <= 2 || Math.abs(right.px - px - height) > Math.abs(height) * 1e-5) {
      // A smooth approach can leave just one sample on the first level.
      // Two subsequent equal displacements justify a read, never a level.
      if (hints.length || i + 1 !== firstRepeat) continue;
      const next = training.findIndex((r, j) => j > i + 1 && r.px !== right.px);
      const jump = right.px - px;
      if (
        !repeated.has(next) ||
        Math.abs(jump) <= 2 ||
        Math.abs(training[next].px - right.px - jump) > Math.abs(jump) * 1e-5
      ) continue;
      const entry = estimateArrival(training, i, maxErrorPx)?.entryBracket;
      if (entry) await probeSide(ms, left.ms, (ms - entry.estimatedMs) / 2, plateauProbes);
      continue;
    }
    let near = await probeSide(ms, left.ms, (ms - left.ms) / 4, plateauProbes);
    if (near?.px === left.px) near = await probeSide(ms, right.ms, (right.ms - ms) / 4, plateauProbes);
    if (near?.px === px) enqueueNeighbors(i);
  }
  training.push(...extra);
  training.sort((a, b) => a.ms - b.ms);
  async function refine(protectedClock) {
    const gaps = stepGaps(training, hints);
    if (gaps.length >= 2 && gaps.length <= 64) {
      for (const gap of gaps) gap.fixed = protectedClock.find((t) => gap.left.ms < t && t < gap.right.ms);
      while (training.length < capacity) {
        let best;
        for (const gap of gaps) {
          const span = gap.right.ms - gap.left.ms;
          if (!gap.ramp && span > jumpResolutionMs && (!best || span > best.right.ms - best.left.ms))
            best = gap;
        }
        if (!best) break;
        // A refinement must never consume an original test timestamp.
        const mid = midpoint(best.left.ms, best.right.ms);
        const fixed = best.fixed;
        const ms =
          fixed !== undefined && Math.abs(mid - fixed) <= clockTolerance(fixed)
            ? best.left.ms + (best.right.ms - best.left.ms) / 3
            : mid;
        midpoint(best.left.ms, ms);
        midpoint(ms, best.right.ms);
        const point = await read(ms);
        training.push(point);
        if (point.px === best.left.px) best.left = point;
        else if (point.px === best.right.px) best.right = point;
        else best.ramp = true;
      }
    }
    training.sort((a, b) => a.ms - b.ms);
    return gaps;
  }
  let gaps = await refine(reserved);
  // Only spend remaining capacity on independent support around a
  // measured jump. Preserve every original clock and bisection point.
  const previous = validationTimes(training, reserved);
  const protectedTimes = [...previous, ...training.map((r) => r.ms)];
  for (const { left, right, delayedStart } of stepGaps(training, hints)) {
    if (right.ms - left.ms > jumpResolutionMs) continue;
    const ms = delayedStart ?? (hints.includes(right.ms) ? right.ms : left.ms);
    if (!hints.includes(ms) || ms === times[0] || ms === times.at(-1)) continue;
    const i = times.indexOf(ms);
    const tick = joinProbeSpan(ms);
    for (const direction of [-1, 1]) {
      // Do not rewind into the zero-progress interval after a delayed
      // start. The original approach from rest already covers that side.
      if (delayedStart !== undefined && direction < 0) continue;
      const neighbor = times[i + direction];
      const edge = direction < 0 ? ms - left.ms : right.ms - ms;
      const span = delayedStart !== undefined || (edge > 0 && edge <= 2 * tick) ? edge + tick : tick;
      const at = ms + direction * span;
      const side = direction < 0 ? 'before' : 'after';
      if (training.length >= capacity) edgeProbes.push({ ms, side, status: 'budget' });
      else if (
        span > Math.abs(neighbor - ms) / 4 ||
        protectedTimes.some((t) => Math.abs(t - at) <= 3 * clockTolerance(at))
      ) {
        edgeProbes.push({ ms, side, status: 'resolution' });
      } else {
        const reading = await read(at);
        edgeProbes.push({ ms, side, status: 'measured', reading });
        training.push(reading);
        protectedTimes.push(at);
      }
    }
  }
  training.sort((a, b) => a.ms - b.ms);
  let diagnostics = validationTimes(training, previous);
  const supportTimesMs = [];
  if (independent && training.length < capacity) {
    // Use the source clock to identify legs too short for the seed cadence.
    // Retain all earlier training and diagnostic times. New positions do
    // not depend on the withheld observations or on a previous score.
    const protectedClock = [...diagnostics, ...training.map((r) => r.ms)];
    const support = async (ms) => {
      if (
        training.length >= capacity ||
        protectedClock.some((t) => Math.abs(t - ms) <= 4 * clockTolerance(ms))
      )
        return;
      training.push(await read(ms));
      protectedClock.push(ms);
      supportTimesMs.push(ms);
    };
    // Keep the endpoint supported if the closest observation is omitted.
    if (
      hints.at(-1) === end.ms &&
      end.ms - training.at(-2).ms <= jumpResolutionMs &&
      end.ms - jumpResolutionMs > times[0]
    )
      await support(end.ms - (3 * jumpResolutionMs) / 4);
    for (let i = 1; i < hints.length && training.length < capacity; i++) {
      const start = hints[i - 1],
        stop = hints[i];
      if (times.filter((t) => start < t && t < stop).length >= shortLegInteriorSamples) continue;
      // An odd denominator leaves the original midpoint untouched.
      for (let j = 1; j < 19; j++) await support(start + (stop - start) * (j / 19));
      // Sample the next leg too, so its first hold cannot stretch a
      // short curve when the shared boundary position is withheld.
      if (stop + joinProbeSpan(stop) < hints[i + 1]) await support(stop + joinProbeSpan(stop));
    }
    if (!supportTimesMs.length && hints.at(-1) === end.ms && capacity - training.length >= 10) {
      const period = missingTailPeriod(training, hints.at(-2));
      if (period) {
        // Two readings on each side retain support across omissions.
        // Asymmetric spans keep new midpoints off the predicted cuts.
        const tick = jumpResolutionMs / 4;
        for (const cut of [end.ms - 2 * period, end.ms - period])
          for (const offset of [-2, -1, 0.5, 1.5]) await support(cut + offset * tick);
        await support(end.ms - 2 * tick);
        await support(end.ms - 3 * tick);
      }
    }
    if (supportTimesMs.length) {
      training.sort((a, b) => a.ms - b.ms);
      // Short-leg reads can reveal a single sample of the last plateau.
      // Check the endpoint again when equal displacements follow a hold.
      // Only a measured repeat can turn this gap into a step candidate.
      const last = training.at(-2),
        prior = training.at(-3);
      const height = last.px - prior.px;
      if (
        hints.at(-1) === end.ms &&
        prior.px === training.at(-4)?.px &&
        Math.abs(height) > 2 &&
        Math.abs(end.px - last.px - height) <= Math.abs(height) * 1e-5 &&
        end.ms - last.ms > jumpResolutionMs
      ) {
        await support(end.ms - jumpResolutionMs / 2);
        // Retain endpoint support when either close observation is omitted.
        await support(end.ms - (3 * jumpResolutionMs) / 4);
        training.sort((a, b) => a.ms - b.ms);
      }
      gaps = await refine(diagnostics);
      diagnostics = validationTimes(training, diagnostics);
    }
    if (hints.length > 2 && gaps.length && capacity - training.length >= 3) {
      const sides = sparseSides(training, hints);
      if (sides.length) {
        protectedClock.push(...diagnostics);
        // Keep each existing observation in its original fold. A full
        // group of three gives each fold two near-edge observations.
        const checks = [];
        for (const [at, neighbor, span = jumpResolutionMs] of sides) {
          if (capacity - training.length < 3) break;
          const tick = Math.min(span, Math.abs(neighbor - at) / 8);
          const points = [1, 2, 3].map((i) => at + Math.sign(neighbor - at) * tick * i);
          const distinct = (ms) =>
            tick > 4 * clockTolerance(ms) &&
            !protectedClock.some((t) => Math.abs(t - ms) <= 4 * clockTolerance(ms));
          if (!points.every(distinct)) continue;
          for (const ms of points) await support(ms);
          // Matching near-edge positions cannot rule out an excursion
          // farther along the plateau. Check those positions separately.
          for (let i = 1; i <= 3; i++) checks.push(at + ((neighbor - at) * i) / 8);
        }
        training.sort((a, b) => a.ms - b.ms);
        gaps = stepGaps(training, hints);
        diagnostics = validationTimes(training, diagnostics);
        for (const ms of checks) {
          if (training.length + diagnostics.length >= maxSamples) break;
          const near = (t) => Math.abs(t - ms) <= clockTolerance(ms);
          if (!protectedClock.some(near) && !diagnostics.some(near)) diagnostics.push(ms);
        }
        diagnostics.sort((a, b) => a - b);
      }
    }
    // Short legs already received their own support above.
    if (
      times.length - 2 >= shortLegInteriorSamples &&
      hints.length === 2 &&
      hints[0] === times[0] &&
      hints[1] === end.ms &&
      training.length < capacity
    ) {
      const grid = staircaseSupport(training, times.length - 1, repeated.size > 0, diagnostics, maxErrorPx);
      if (
        grid?.pending.length &&
        training.length + diagnostics.length + grid.pending.length * 2 + grid.checks.length <= maxSamples
      ) {
        const { pending, checks } = grid;
        for (const ms of pending) {
          training.push(await read(ms));
          supportTimesMs.push(ms);
          // A ramp can agree at every seed. Keep the first read even
          // if it contradicts the plateau and stop probing the grid.
          if (!repeated.size && ms === pending[0] && training.at(-1).px !== training[0].px) break;
        }
        training.sort((a, b) => a.ms - b.ms);
        gaps = stepGaps(training, hints);
        diagnostics = validationTimes(training, diagnostics);
        for (const ms of checks) if (!diagnostics.includes(ms)) diagnostics.push(ms);
        diagnostics.sort((a, b) => a - b);
      }
    }
  }
  // Only check for aliases on an unrefined cadence or after one
  // inconclusive probe. Keep the diagnostic clock separate from fitting.
  if (
    independent &&
    training.length <= times.length + 1 &&
    diagnostics.length === training.length - 1
  )
    checkCadence(training, diagnostics, maxSamples - training.length - diagnostics.length, maxErrorPx);
  if (
    independent &&
    hints.length === 2 &&
    hints[0] === times[0] &&
    hints[1] === end.ms &&
    times.length - 2 < shortLegInteriorSamples &&
    training.length + diagnostics.length < maxSamples
  )
    checkJumpSides(training, diagnostics, hints, maxSamples - training.length - diagnostics.length);
  const spare = maxSamples - training.length - diagnostics.length;
  // A smooth approach can end in a short staircase. A complete grid
  // may still conceal a late jump or an excursion between readings.
  if (independent && hints.length > 2 && hints.at(-1) === end.ms) {
    const start = training.findIndex((r) => r.ms === hints.at(-2));
    if (spare > 0 && movingToHold(training, start))
      checkJumpSides(training.slice(start), diagnostics, hints.slice(-2), spare);
  }
  const singleTurn = spare >= 2 && !hints.length && training.length === times.length && !gaps.length &&
    checkTurn(training, diagnostics, spare);
  if (spare > 0 && !independent && gaps.length)
    checkUnlocatedSteps(training, diagnostics, hints, spare);
  // A periodic excursion can alias an ordinary seed clock too. Preserve
  // any turn or step checks and leave refined timelines alone.
  if (
    !independent &&
    training.length === times.length &&
    !gaps.length &&
    diagnostics.length === training.length - 1
  )
    checkCadence(training, diagnostics, spare, maxErrorPx, true);
  if (
    spare >= 2 &&
    !hints.length &&
    training.length === times.length &&
    !gaps.length &&
    diagnostics.length === training.length - 1
  )
    checkLevels(training, diagnostics, spare);
  if (!hints.length && training.length + diagnostics.length < maxSamples)
    checkRampEdges(training, diagnostics, maxSamples - training.length - diagnostics.length);
  // Check the isolated completion clock against the actual target.
  // The adjacent instants are deliberately distinct. Keep both outside
  // training and never displace a previously scheduled observation.
  const completion = independent?.clock.completion;
  const penultimate = training.at(-2);
  if (
    completion &&
    end.ms === hints.at(-1) &&
    end.px !== penultimate.px &&
    penultimate.px === training.at(-3)?.px &&
    end.ms - penultimate.ms <= jumpResolutionMs
  ) {
    for (const ms of [completion.afterMs, completion.beforeMs]) {
      if (training.length + diagnostics.length >= maxSamples) break;
      const tolerance = clockTolerance(ms);
      if (diagnostics.includes(ms) || ms - penultimate.ms <= tolerance || end.ms - ms <= tolerance) continue;
      diagnostics.push(ms);
    }
    diagnostics.sort((a, b) => a - b);
  }
  // Refine only after scheduling the existing checks. With one diagnostic
  // in each interval we can retain every timestamp when splitting it.
  if (
    independent &&
    hints.length > 2 &&
    hints.at(-1) === end.ms &&
    diagnostics.length === training.length - 1 &&
    capacity - training.length >= 6
  ) {
    const start = training.findIndex((r) => r.ms === hints.at(-2));
    const pending = shortStepSupport(training.slice(start), diagnostics);
    if (pending?.length && training.length + pending.length <= capacity) {
      for (const ms of pending) {
        training.push(await read(ms));
        supportTimesMs.push(ms);
      }
      training.sort((a, b) => a.ms - b.ms);
      gaps = stepGaps(training, hints);
      diagnostics = validationTimes(training, diagnostics);
      const remaining = maxSamples - training.length - diagnostics.length;
      if (remaining && movingToHold(training, start))
        checkJumpSides(training.slice(start), diagnostics, hints.slice(-2), remaining);
    }
  }
  // A close approach can already have rounded to the held position.
  // Look across that single repeat for evidence of motion, without
  // moving the source marker or displacing earlier support reads.
  if (independent && hints.length > 2 && hints.at(-1) === end.ms) {
    const start = training.findIndex((r) => r.ms === hints.at(-2));
    const remaining = maxSamples - training.length - diagnostics.length;
    if (
      remaining > 0 &&
      start > 0 &&
      training[start].ms - training[start - 1].ms <= jumpResolutionMs &&
      movingToHold(training, start - 1)
    )
      checkJumpSides(training.slice(start), diagnostics, hints.slice(-2), remaining);
  }
  // Add diagnostics for each gap created by refinement. Scores from
  // this adaptive clock remain separate from the predeclared subset.
  const schedule = {
    fit: training.map((r) => r.ms),
    holdout: diagnostics,
  };
  const holdout = [];
  for (const ms of schedule.holdout) holdout.push(await read(ms));
  const clock = independent
    ? { sourceClock: independent.clock }
    : source
      ? { sourceKeyframeTimesMs: hints }
      : { keyframeTimesMs: hints };
  // Unmarked scans can refit several times. Only the final training
  // clock enters validation. Neither the folds nor the holdout select probes.
  let fineTimesMs;
  const unmarked = !source && !hints.length;
  const refit = () => fitForSampling(training, { maxErrorPx, ...clock, fineTimesMs, validate: !unmarked });
  let fit = refit();
  const uncheckedStepSidesMs = [];
  if (independent && (fit.selected === 'steps' || fit.selected === 'segments')) {
    const parts = fit.selected === 'steps' ? [fit] : fit.segments.parts;
    const previousTimes = new Set(diagnostics);
    const available = () => maxSamples - training.length - diagnostics.length;
    // A marker can bound a leg with unlocated steps. Check only
    // complete staircases. A ramp between jumps may need more support
    // before the individual levels can be distinguished.
    for (let i = 1; i < hints.length; i++) {
      const start = hints[i - 1],
        stop = hints[i];
      const leg = parts.filter((p) => start <= p.startMs && p.startMs < stop);
      if (
        leg[0]?.startMs !== start ||
        leg.some((p) => p.selected !== 'steps' && p.selected !== 'hold') ||
        leg.at(-1).durationMs !== stop - leg.at(-1).startMs
      )
        continue;
      const rows = training.filter((r) => r.ms >= start && r.ms <= stop);
      if (rows.length < 4) continue;
      if (leg.length > 1 && available()) checkUnlocatedSteps(rows, diagnostics, [start, stop], available());
      const intervals = hints.length === 2 ? times.length - 1 : Infinity;
      const skipped = checkJumpSides(rows, diagnostics, [start, stop], available(), intervals);
      if (skipped) uncheckedStepSidesMs.push(...skipped);
    }
    // Keep the original acquisition order. Only actual measurements
    // enter the holdout. A missed side is never counted as agreement.
    for (const ms of diagnostics) if (!previousTimes.has(ms)) holdout.push(await read(ms));
    holdout.sort((a, b) => a.ms - b.ms);
    uncheckedStepSidesMs.sort((a, b) => a - b);
  }
  // A fitted window can flatten before the target stops. A steep
  // approach can also hide between a segmented fit and its first
  // stationary reading. Probe only after selection and all prior reads.
  const holdBoundaryProbes = [];
  if (!hints.length && (fit.selected === 'windowed' || fit.selected === 'segments')) {
    const windowed = fit.selected === 'windowed';
    const edges = windowed
      ? [fit.windowed.startMs, fit.windowed.endMs]
      : [powerEdge(training, 1), powerEdge(training, -1)];
    for (const [i, ms] of edges.entries()) {
      if (!(ms > training[0].ms && ms < end.ms) || requestsMs.includes(ms)) continue;
      const probe = { ms, edge: i ? 'end' : 'start', method: windowed ? 'window' : 'power' };
      if (requestsMs.some((t) => Math.abs(t - ms) <= clockTolerance(ms)))
        holdBoundaryProbes.push({ ...probe, status: 'resolution' });
      else if (requestsMs.length >= maxSamples)
        holdBoundaryProbes.push({ ...probe, status: 'budget' });
      else {
        schedule.holdout.push(ms);
        holdout.push(await read(ms));
        holdBoundaryProbes.push({ ...probe, status: 'measured' });
      }
    }
    schedule.holdout.sort((a, b) => a - b);
    holdout.sort((a, b) => a.ms - b.ms);
  }
  let jumpRefinement;
  // Monotone ramps separated by holds can initially fit one linear().
  // An absence of reversals does not rule out a short continuous leg.
  const rampSeries = fit.selected === 'linear' && gaps.some((g) => g.ramp);
  if (!source && !hints.length && (fit.selected === 'segments' || rampSeries)) {
    jumpRefinement = await refineJumps(fit, training, gaps, diagnostics, maxSamples - requestsMs.length, read);
    if (jumpRefinement) {
      schedule.fit = training.map((r) => r.ms);
      for (const ms of jumpRefinement.holdoutTimesMs) holdout.push(await read(ms));
      holdout.sort((a, b) => a.ms - b.ms);
      fit = refit();
    }
    const sides = checkCentered(fit.segments, diagnostics, maxSamples - requestsMs.length);
    uncheckedStepSidesMs.push(...sides.unchecked);
    for (const ms of sides.planned) {
      holdout.push(await read(ms));
      jumpRefinement?.holdoutTimesMs.push(ms);
    }
    if (sides.planned.length) holdout.sort((a, b) => a.ms - b.ms);
  }
  async function checkTimes(times) {
    for (const ms of times) {
      holdout.push(await read(ms));
      diagnostics.push(ms);
    }
    diagnostics.sort((a, b) => a - b);
    holdout.sort((a, b) => a.ms - b.ms);
  }
  function checkGaps(times, gap = (end.ms - training[0].ms) / (8 * (seeds.length - 1))) {
    return checkTimes(gapProbes(times, gap, maxSamples - requestsMs.length));
  }
  // Extra coverage can expose a missed pulse but never change the fit.
  if (maxGapMs !== undefined) {
    schedule.maxGapMs = maxGapMs;
    await checkGaps(requestsMs, maxGapMs);
  }
  // Only subdivide unanchored jumps after all existing reads, including
  // coverage probes. Never consult the positions on the diagnostic clock.
  const centered = unmarked && fit.selected === 'segments' &&
    fit.segments.reasons.includes('centered-step-brackets');
  // A complete split needs a training triple and independent checks.
  // Keep the ordinary request prefix and cap automatic work at 20% extra.
  const autoJump = centered && refineJumpTimes === undefined && !refineRamps &&
    !coarseClock && maxSamples - requestsMs.length >= 6 && native.report().status !== 'conflict';
  const jumpLimit = autoJump
    ? Math.min(maxSamples, requestsMs.length + Math.floor(requestsMs.length / 5))
    : maxSamples;
  const refineSteps = centered && (refineJumpTimes || autoJump);
  const refineSparse = refineRamps && !jumpRefinement && !fit.segments.jumpBrackets &&
    (fit.selected === 'segments' || fit.selected === 'linear' ||
      (!fit.selected && training.every((r) => r.px === training[0].px)));
  if (unmarked && (refineSteps || refineSparse)) {
    const fine = await refineJumps(fit, training, gaps, diagnostics, jumpLimit - requestsMs.length, read, true);
    if (fine) {
      schedule.fit = training.map((r) => r.ms);
      for (const ms of fine.holdoutTimesMs) holdout.push(await read(ms));
      if (refineSteps) fineTimesMs = fine.trainingTimesMs;
      fit = refit();
      const sides = checkCentered(fit.segments, diagnostics, jumpLimit - requestsMs.length);
      uncheckedStepSidesMs.push(...sides.unchecked);
      for (const ms of sides.planned) holdout.push(await read(ms));
      holdout.sort((a, b) => a.ms - b.ms);
      jumpRefinement ??= { trainingTimesMs: [], holdoutTimesMs: [] };
      jumpRefinement.trainingTimesMs.push(...fine.trainingTimesMs);
      jumpRefinement.holdoutTimesMs.push(...fine.holdoutTimesMs, ...sides.planned);
    }
  }
  async function record(batch) {
    jumpRefinement ??= { trainingTimesMs: [], holdoutTimesMs: [] };
    jumpRefinement.trainingTimesMs.push(...batch.trainingTimesMs);
    jumpRefinement.holdoutTimesMs.push(...batch.holdoutTimesMs);
    for (const ms of batch.holdoutTimesMs) holdout.push(await read(ms));
  }
  if (refineRamps && !source && !hints.length && !fineTimesMs) {
    const values = training.map((r) => r.px);
    const range = Math.max(...values) - Math.min(...values);
    const quiet = range <= maxErrorPx || followsChord(training, maxErrorPx);
    let support;
    if (refineSparse && !jumpRefinement && fit.selected === 'linear' && !quiet) {
      support = await supportRest(fit, training, diagnostics, maxSamples - requestsMs.length, read);
      if (support) await record(support);
    }
    const spare = maxSamples - requestsMs.length;
    const isolated = refineSparse && jumpRefinement && fit.selected === 'linear';
    let extra;
    if (isolated) {
      extra = await narrowTransition(training, diagnostics, spare, maxErrorPx, read);
    } else if (range === 0 && jumpRefinement && !fit.selected) {
      extra = await rescanRest(fit, training, diagnostics, spare, read);
    } else if (
      range <= maxErrorPx && !jumpRefinement && !fit.segments.jumpBrackets &&
      new Set(values).size === training.length
    ) {
      extra = await rescanRest(fit, training, diagnostics, spare, read, true);
    }
    if (!extra && !jumpRefinement && !quiet && refineSparse &&
        (fit.selected === 'linear' || fit.segments.reasons?.includes('directional-reversal')))
      extra = await traceDrift(fit, training, diagnostics, spare, read);
    // Keep every existing check. A smooth cubic can conceal a return
    // between its samples. Additional training must use separate times.
    const reversals = !singleTurn && fit.selected === 'segments' &&
      fit.segments.reasons.includes('directional-reversal');
    const untouched = !gaps.length && training.length === times.length;
    const smooth = untouched && smoothRun(training, maxErrorPx, reversals);
    // Rounded positions can recur on a smooth track. Check the gaps
    // without qualifying the repeated levels for a training scan.
    const rounded = untouched && !smooth && smoothRun(training, maxErrorPx, reversals, true);
    if (!extra && spare > 0 && !jumpRefinement &&
        (quiet || (!fit.segments.jumpBrackets && (singleTurn || smooth || rounded || possibleDrift(training, 2 * maxErrorPx))))) {
      await checkGaps(requestsMs);
      if (quiet && fit.selected === 'linear' && range > maxErrorPx && new Set(values).size === training.length) {
        extra = await scanChord(fit, training, diagnostics, maxSamples - requestsMs.length, read);
      } else if (!quiet && (singleTurn || (smooth && fit.selected === 'cubic' &&
          fit.cubic.maxErrorPx <= legTolerance(range, maxErrorPx)))) {
        extra = await scanChord(fit, training, diagnostics, maxSamples - requestsMs.length, read, singleTurn, smooth);
      }
    }
    if (extra) await record(extra);
    // Keep every earlier diagnostic in acquisition order before looking
    // for the edges of a short ramp exposed by jump subdivision.
    const ramp = isolated && await traceRamp(fit, training, diagnostics, maxSamples - requestsMs.length, read);
    if (ramp) await record(ramp);
    if (support || extra || ramp) {
      schedule.fit = training.map((r) => r.ms);
      holdout.sort((a, b) => a.ms - b.ms);
      fit = refit();
    }
  }
  async function tighten(packed) {
    const tight = await tightenJumps(fit.segments, training, diagnostics, jumpLimit - requestsMs.length, read, packed);
    if (!tight && packed) return;
    if (tight) {
      schedule.fit = training.map((r) => r.ms);
      fineTimesMs.push(...tight.trainingTimesMs);
      jumpRefinement.trainingTimesMs.push(...tight.trainingTimesMs);
      jumpRefinement.holdoutTimesMs.push(...tight.holdoutTimesMs);
      for (const ms of tight.holdoutTimesMs) holdout.push(await read(ms));
      const previous = new Set(fit.segments.jumpBrackets.map((g) => g.estimatedMs));
      fit = refit();
      const moved = fit.segments.jumpBrackets?.filter((g) => !previous.has(g.estimatedMs));
      if (moved?.length) {
        const sides = checkCentered(
          { ...fit.segments, jumpBrackets: moved }, diagnostics, jumpLimit - requestsMs.length,
        );
        uncheckedStepSidesMs.push(...sides.unchecked);
        for (const ms of sides.planned) holdout.push(await read(ms));
        jumpRefinement.holdoutTimesMs.push(...sides.planned);
      }
    }
    // A proposal outside a tighter bracket can still be disjoint from
    // every measurement. Check it at its original time after all fitting.
    const proposals = uncheckedStepSidesMs.splice(0);
    for (const ms of proposals) {
      if (diagnostics.includes(ms)) continue;
      if (ms <= training[0].ms || ms >= end.ms || requestsMs.length >= jumpLimit ||
          requestsMs.some((t) => Math.abs(t - ms) <= clockTolerance(Math.max(t, ms)))) {
        uncheckedStepSidesMs.push(ms);
        continue;
      }
      holdout.push(await read(ms));
      diagnostics.push(ms);
      jumpRefinement.holdoutTimesMs.push(ms);
    }
    diagnostics.sort((a, b) => a - b);
    holdout.sort((a, b) => a.ms - b.ms);
  }
  // A reversal scan can uncover two jumps after the usual side
  // checks. Probe just beyond the numeric guard on each unresolved
  // side. At the upper endpoint training already covers the new level.
  async function checkReturnSides(brackets) {
    for (const { before, after, estimatedMs } of brackets) {
      const margin = clockTolerance(after.ms) + 4 * Number.EPSILON * after.ms;
      const sides = [estimatedMs - margin];
      if (estimatedMs < after.ms) sides.push(estimatedMs + margin);
      for (const ms of sides) {
        if (diagnostics.includes(ms)) continue;
        if (requestsMs.length >= maxSamples || ms <= before.ms || ms >= after.ms ||
            requestsMs.some((t) => Math.abs(ms - t) <= clockTolerance(Math.max(t, ms)))) {
          uncheckedStepSidesMs.push(ms);
          continue;
        }
        holdout.push(await read(ms));
        diagnostics.push(ms);
        jumpRefinement.holdoutTimesMs.push(ms);
      }
    }
    diagnostics.sort((a, b) => a - b);
    holdout.sort((a, b) => a.ms - b.ms);
  }
  let returnBrackets;
  if (fineTimesMs) await tighten(false);
  if (refineRamps && !source && !hints.length && fit.selected === 'segments') {
    const remaining = maxSamples - requestsMs.length;
    const hadJumps = !!fit.segments.jumpBrackets;
    const batch = hadJumps
      ? await traceApproach(fit, training, diagnostics, remaining, read)
      : !jumpRefinement && await traceReturn(fit, training, diagnostics, remaining, read);
    if (batch) {
      schedule.fit = training.map((r) => r.ms);
      await record(batch);
      holdout.sort((a, b) => a.ms - b.ms);
      fit = refit();
      if (!hadJumps) returnBrackets = fit.segments.jumpBrackets;
    } else if (!jumpRefinement && remaining > 0 && !fit.segments.jumpBrackets) {
      // A single rest between two movements can hide a complete
      // excursion. Check its observed interior after fitting. Leave
      // a series of ramps to the dedicated edge search.
      const parts = fit.segments.parts;
      const rest = parts[1];
      if (parts.length === 3 && rest.selected === 'hold' &&
          [parts[0], parts[2]].every((p) => p.selected === 'linear' || p.selected === 'cubic')) {
        const times = requestsMs.filter((ms) => rest.startMs <= ms && ms <= rest.startMs + rest.durationMs);
        await checkGaps(times);
      }
    }
  }
  if (fineTimesMs) await tighten(true);
  if (refineRamps && !source && !hints.length && !fineTimesMs &&
      fit.selected === 'segments' && !fit.segments.jumpBrackets) {
    const batch = await tracePlateau(fit, training, diagnostics, maxSamples - requestsMs.length, read);
    if (batch) {
      schedule.fit = training.map((r) => r.ms);
      await record(batch);
      holdout.sort((a, b) => a.ms - b.ms);
      fit = refit();
      returnBrackets = fit.segments.jumpBrackets;
    }
  }
  if (returnBrackets) {
    await checkReturnSides(returnBrackets);
    // Subdivide unmarked endpoint estimates only on explicit request.
    // Inferred joins and mixed estimates keep their existing clocks.
    const centered = fit.segments.reasons.includes('centered-step-brackets') &&
      returnBrackets.every((g) => g.estimatedMs !== g.after.ms);
    const endpoints = refineJumpTimes && returnBrackets.length === 2 &&
      fit.segments.reasons.every((r) => r === 'bracketed-steps') &&
      (returnBrackets[0].after.px - returnBrackets[0].before.px) *
        (returnBrackets[1].after.px - returnBrackets[1].before.px) < 0 &&
      returnBrackets.every((g) => g.estimatedMs === g.after.ms && g.after.ms - g.before.ms <= jumpResolutionMs);
    while ((centered || endpoints) && training.length + 3 * returnBrackets.length <= 512) {
      // Continue only while each jump still connects the same two
      // levels and there is room for a full round on all brackets.
      if (fineTimesMs && (!fit.segments.reasons?.includes('refined-step-brackets') ||
          maxSamples - requestsMs.length < 6 * returnBrackets.length ||
          fit.segments.jumpBrackets.length !== returnBrackets.length ||
          fit.segments.jumpBrackets.some(({ before, after }, i) =>
            before.px !== returnBrackets[i].before.px || after.px !== returnBrackets[i].after.px))) break;
      const tight = await splitJumps(fit.segments, training, diagnostics, maxSamples - requestsMs.length, read, true);
      if (!tight) break;
      schedule.fit = training.map((r) => r.ms);
      await record(tight);
      (fineTimesMs ??= []).push(...tight.trainingTimesMs);
      const old = new Set(fit.segments.jumpBrackets.map((g) => g.estimatedMs));
      fit = refit();
      await checkReturnSides(fit.segments.jumpBrackets?.filter((g) => !old.has(g.estimatedMs)) ?? []);
    }
  }
  let probedDeparture = false;
  // Check only after all ordinary jump reads. A triple keeps the
  // previous training folds intact, including the first moving point.
  if (autoJump && fineTimesMs && jumpLimit - requestsMs.length >= 6 &&
      !coarseClock && native.report().status !== 'conflict') {
    const batch = hiddenDeparture(fit, training, diagnostics);
    if (batch) {
      for (const ms of batch.times) training.push(await read(ms));
      training.sort((a, b) => a.ms - b.ms);
      schedule.fit = training.map((r) => r.ms);
      await checkTimes(batch.extra);
      jumpRefinement.trainingTimesMs.push(...batch.times);
      jumpRefinement.holdoutTimesMs.push(...batch.extra);
      fineTimesMs.push(...batch.times);
      probedDeparture = true;
      fit = refit();
    }
  }
  // After refitting the approach, recheck accessible jump sides so
  // correcting the approach cannot mask an error in the staircase.
  // Keep the explicit policy for tracks without a new approach.
  if ((refineJumpTimes || probedDeparture) && fineTimesMs && fit.segments.jumpBrackets) {
    const planned = [];
    for (const { before, after, estimatedMs } of fit.segments.jumpBrackets) {
      const edge = clockTolerance(after.ms) + 4 * Number.EPSILON * after.ms;
      for (const ms of [estimatedMs - edge, estimatedMs + edge]) {
        if (requestsMs.length + planned.length >= jumpLimit) break;
        if (ms <= before.ms || ms >= after.ms ||
            requestsMs.some((t) => Math.abs(t - ms) <= clockTolerance(Math.max(t, ms)))) continue;
        planned.push(ms);
      }
    }
    await checkTimes(planned);
    jumpRefinement.holdoutTimesMs.push(...planned);
  }
  // Small reversals can be jitter around a rest. Preserve every raw
  // observation and use only the training positions to request checks.
  if (refineRamps && !source && !hints.length && !fit.segments.jumpBrackets &&
      requestsMs.length < maxSamples) {
    // Repeated positions at a turn can be quantized jitter. Use the
    // original seeds in that case so probes near a smooth peak don't
    // create a new noise signal. Keep every observation in the fit.
    const repeated = training.some((r, i) => i && r.px === training[i - 1].px);
    let rows = training;
    if (repeated) {
      const seedSet = new Set(times);
      rows = training.filter((r) => seedSet.has(r.ms));
    }
    let previous = 0;
    const noisy = rows.some(({ px }, i) => {
      if (!i) return false;
      const change = px - rows[i - 1].px;
      if (change === 0) return false;
      const turn = change * previous < 0 && Math.max(Math.abs(change), Math.abs(previous)) <= maxErrorPx;
      previous = change;
      return turn;
    });
    if (noisy) {
      await checkGaps(requestsMs);
      // Interleave one more pass after the original probes. Select
      // by gap width alone, without inspecting diagnostic positions.
      const spare = maxSamples - requestsMs.length;
      if (spare > 0) {
        const clock = [...requestsMs].sort((a, b) => a - b);
        const candidates = [];
        for (let i = 1; i < clock.length; i++) {
          const a = clock[i - 1], b = clock[i], ms = a + (b - a) / 2;
          if (ms - a > clockTolerance(b) && b - ms > clockTolerance(b))
            candidates.push({ ms, width: b - a });
        }
        candidates.sort((a, b) => b.width - a.width);
        await checkTimes(candidates.slice(0, spare).map((r) => r.ms));
      }
    }
  }
  // Keep ramp diagnostics last, after the final training decision.
  if (refineRamps && unmarked && fit.selected === 'segments' && !coarseClock &&
      native.report().status !== 'conflict') {
    await checkTimes(rampChecks(fit.segments, requestsMs, maxSamples - requestsMs.length, maxErrorPx));
  }
  if (fineTimesMs) schedule.fineTimesMs = [...fineTimesMs];
  // The final model may constrain a return using multiple independent
  // brackets. Keep every acquisition decision on the original estimates.
  if (fineTimesMs && fit.segments.reasons?.includes('refined-step-brackets'))
    fit = fitMotion(training, { maxErrorPx, ...clock, fineTimesMs, validate: false });
  if (unmarked) {
    const fineTimes = fineTimesMs && new Set(fineTimesMs);
    fit.validation = validateFolds({ ...readTrack(training), keyframeTimesMs: [], fineTimes }, fit);
  }
  const score = prepareHoldout(training, readTrack(holdout).samples, schedule);
  fit.holdout = score(fit);
  const acquisition = native.report();
  auditReadbacks(acquisition, training, holdout, maxGapMs, fit.holdout);
  const fixedTimes = new Set(reserved);
  const fixed = holdout.filter((r) => fixedTimes.has(r.ms));
  if (fixed.length !== reserved.length) throw new RangeError('Missing reserved observation');
  const plan = fit.selected && playback(fit);
  const comparison = plan
    ? compareMotion(
        fixed,
        fixed.map(({ ms }) => ({ ms, px: samplePlayback(plan, ms - fit.startMs) })),
      )
    : null;
  // A constant record cannot identify an easing. Offer a separate rest
  // pose only if every independent observation agrees exactly. A change
  // between equal seeds remains visible even under a generous fit budget.
  const first = training[0];
  let stationary = null;
  if (!fit.selected && training.every((r) => r.px === first.px)) {
    const changed = holdout.find((r) => r.px !== first.px);
    stationary = changed
      ? { status: 'variation-observed', firstChange: changed }
      : {
          status: 'constant-samples',
          selected: 'hold',
          startMs: first.ms,
          durationMs: training.at(-1).ms - first.ms,
          fromPx: first.px,
          toPx: first.px,
          hold: { css: 'linear' },
          diagnosticOnly: true,
          acceptanceEligible: false,
        };
  }
  return {
    diagnosticOnly: true,
    acceptanceEligible: false,
    acquisition,
    reserved: { timesMs: reserved, comparison },
    status: fit.holdout.status,
    fit,
    training,
    holdout,
    schedule,
    requestsMs,
    seedTimesMs: seeds,
    keyframeTimesMs: hints,
    sourceKeyframeTimesMs,
    joinProbes,
    edgeProbes,
    plateauProbes,
    ...(fineTimesMs ? { fineTimesMs } : {}),
    ...(jumpRefinement ? { jumpRefinement } : {}),
    ...(holdBoundaryProbes.length ? { holdBoundaryProbes } : {}),
    ...(uncheckedStepSidesMs.length ? { uncheckedStepSidesMs } : {}),
    stationary: acquisition.status === 'conflict' && stationary?.status === 'constant-samples' ? null : stationary,
    ...(independent ? { supportTimesMs } : {}),
    refinements: training.length - times.length,
    unresolvedIntervalsMs: gaps
      .filter((g) => !g.ramp && g.right.ms - g.left.ms > jumpResolutionMs)
      .map((g) => [g.left.ms, g.right.ms]),
  };
}
