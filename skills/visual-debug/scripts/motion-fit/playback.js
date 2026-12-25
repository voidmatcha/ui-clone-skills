import { jumpResolutionMs } from './steps.js';
import { sampleCubic } from './cubic.js';

const plans = new WeakMap();
// Only generated excursions may end at easing output zero. Keep
// their interpolation target separate from the reported endpoint.
const returnTargets = new WeakMap();
const numeric = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;
const fail = (reason) => {
  throw new RangeError(`Invalid playback: ${reason}`);
};
const finite = (n) => typeof n === 'number' && Number.isFinite(n);
const near = (a, b) => Math.abs(a - b) <= 16 * Number.EPSILON * Math.max(1, Math.abs(a), Math.abs(b));
function number(text) {
  if (!numeric.test(text) || !finite(Number(text))) fail('CSS number');
  return Number(text);
}
function linearStops(css, last = 1) {
  if (css.length > 524288) fail('CSS easing');
  const match = /^linear\(([^()]*)\)$/.exec(css);
  if (!match) fail('linear syntax');
  const fields = match[1].split(',');
  if (fields.length < 2 || fields.length > 4096) fail('linear stop count');
  const stops = fields.map((field) => {
    const tokens = field.trim().split(/\s+/);
    if (tokens.length !== 2 || !tokens[1].endsWith('%')) fail('explicit linear stops required');
    return [number(tokens[1].slice(0, -1)) / 100, number(tokens[0])];
  });
  if (stops[0][0] !== 0 || stops[0][1] !== 0 || stops.at(-1)[0] !== 1 || stops.at(-1)[1] !== last)
    fail('linear endpoints');
  if (stops.some(([t], i) => t < 0 || t > 1 || (i && t <= stops[i - 1][0]))) fail('linear stop order');
  return stops;
}

function easing(css, last = 1) {
  if (typeof css !== 'string' || css.length > 524288) fail('CSS easing');
  css = css.trim();
  let evaluate;
  if (css === 'linear') evaluate = (t) => t;
  else if (/^cubic-bezier\(/.test(css)) {
    const match = /^cubic-bezier\(([^()]*)\)$/.exec(css);
    if (!match) fail('cubic syntax');
    const points = match[1].split(',').map((s) => number(s.trim()));
    if (points.length !== 4) fail('cubic coordinates');
    // Validate the control range using the same evaluator as the fitter.
    sampleCubic(0, points);
    evaluate = (t) => sampleCubic(t, points);
  } else if (/^steps\(/.test(css)) {
    const match = /^steps\(\s*([1-9]\d*)\s*,\s*(end|jump-none)\s*\)$/.exec(css);
    if (!match) fail('steps syntax');
    const count = Number(match[1]);
    if (!Number.isSafeInteger(count) || count > 1000000) fail('step count');
    const jumps = match[2] === 'jump-none' ? count - 1 : count;
    if (!jumps) fail('jump-none requires two or more steps');
    evaluate = (t) => Math.min(jumps, Math.floor(t * count)) / jumps;
  } else if (/^linear\(/.test(css)) {
    const stops = linearStops(css, last);
    evaluate = (t) => {
      let lo = 0,
        hi = stops.length - 1;
      while (hi - lo > 1) {
        const mid = (lo + hi) >> 1;
        if (stops[mid][0] <= t) lo = mid;
        else hi = mid;
      }
      const [a, x] = stops[lo],
        [b, y] = stops[hi];
      const u = (t - a) / (b - a);
      return x * (1 - u) + y * u;
    };
  } else fail('unsupported easing');
  return (t) => {
    if (!finite(t) || t < 0 || t > 1) fail('progress outside 0..1');
    const value = evaluate(t);
    if (!finite(value)) fail('nonfinite easing result');
    return value;
  };
}
function range(report) {
  if (
    !report ||
    typeof report !== 'object' ||
    !finite(report.startMs) ||
    report.startMs < 0 ||
    !finite(report.durationMs) ||
    report.durationMs <= 0 ||
    report.durationMs / 1000 === 0 ||
    !finite(report.startMs + report.durationMs) ||
    report.startMs + report.durationMs <= report.startMs ||
    !finite(report.fromPx) ||
    !finite(report.toPx) ||
    !finite(report.toPx - report.fromPx)
  )
    fail('time or displacement range');
}

// Preserve recorded levels only if they can all come from one staircase.
// A renderer can store the two endpoints and each intermediate translation
// at single precision. Test the entire sequence, without changing the values.
export function matchesStepLevels(part, levels) {
  const { count } = part.steps;
  if (!Array.isArray(levels) || levels.length !== count - 1) return false;
  const values = [part.fromPx, ...levels, part.toPx];
  const span = part.toPx - part.fromPx;
  if (values.some((px, j) => !finite(px) || (j && (span > 0 ? px <= values[j - 1] : px >= values[j - 1]))))
    return false;
  if (values.every((px, j) => px === part.fromPx + (span / count) * j)) return true;

  // A common step height must lie inside every pair's slope interval.
  // Use open midpoint bounds to exclude ties at a rounding boundary.
  const floats = new Float32Array(1);
  const bits = new Uint32Array(floats.buffer);
  const ranges = [];
  let low = -Infinity,
    high = Infinity;
  for (let j = 0; j < values.length; j++) {
    const px = values[j];
    floats[0] = px;
    if (floats[0] !== px) return false;
    const code = bits[0];
    const direction = px < 0 ? -1 : 1;
    bits[0] = code + direction;
    const hi = px === 0 ? 2 ** -150 : (px + floats[0]) / 2;
    bits[0] = code - direction;
    const lo = px === 0 ? -(2 ** -150) : (px + floats[0]) / 2;
    if (!finite(lo) || !finite(hi)) return false;
    for (let i = 0; i < j; i++) {
      const earlier = ranges[i];
      low = Math.max(low, (lo - earlier.hi) / (j - i));
      high = Math.min(high, (hi - earlier.lo) / (j - i));
      if (low >= high) return false;
    }
    ranges.push({ lo, hi });
  }
  return true;
}

// Keep the fitted step count and distances. A standalone CSS tween
// resets progress at its local origin, so emit independently timed
// one-step tweens when that origin would shift an exact crossing.
function timedSteps(part) {
  const cuts = part?.steps?.sourceCutsMs;
  if (cuts === undefined) {
    if (part?.steps?.sourceLevelsPx !== undefined) fail('source step levels without cuts');
    return [part];
  }
  range(part);
  const { count, css, status } = part.steps;
  if (
    part.selected !== 'steps' ||
    status !== 'approximation' ||
    !Number.isInteger(count) ||
    count < 2 ||
    count > 64 ||
    css !== 'steps(' + count + ', end)' ||
    !Array.isArray(cuts) ||
    cuts.length !== count - 1
  )
    fail('source step count');
  const times = [part.startMs, ...cuts, part.startMs + part.durationMs];
  const levels = part.steps.sourceLevelsPx;
  if (levels !== undefined && !matchesStepLevels(part, levels)) fail('source step levels');
  const value = (j) => {
    if (j === 0) return part.fromPx;
    if (j === count) return part.toPx;
    return levels?.[j - 1] ?? part.fromPx + (part.toPx - part.fromPx) * (j / count);
  };
  return times.slice(1).map((end, i) => {
    const startMs = times[i];
    if (!finite(end) || end <= startMs) fail('source step order');
    if (!near(end, part.startMs + part.durationMs * ((i + 1) / count))) fail('source step grid');
    // Keep the remaining elapsed time when the absolute end rounds.
    return {
      startMs,
      durationMs: i + 1 === count ? part.durationMs - (startMs - part.startMs) : end - startMs,
      fromPx: value(i),
      toPx: value(i + 1),
      selected: 'steps',
      steps: { css: 'steps(1, end)' },
    };
  });
}

// Chromium can snap to either endpoint of a submillisecond tween.
// Extend it into the neighboring straight segments and encode the
// original joins as interior stops. Preserve any drift on both sides.
function padRamp(parts) {
  const a = parts[0], b = parts[1], c = parts.at(-1);
  const pad = jumpResolutionMs;
  const straight = (p) => p.selected === 'linear' && p.linear?.status === 'approximation' &&
    p.linear.css === 'linear(0 0%, 1 100%)' && p.fromPx !== p.toPx;
  if (parts.length < 3 || parts.length > 4095 || !(a.durationMs > pad && c.durationMs > pad) ||
      !(c.startMs - b.startMs < 1) || ![a, c].every((p) => p.selected === 'hold' || straight(p)))
    return parts;
  parts.forEach(range);
  const start = b.startMs - pad, end = c.startMs + pad;
  if (!(start > a.startMs && start < b.startMs && end > c.startMs &&
        end < c.startMs + c.durationMs)) return parts;
  const durationMs = end - start;
  const fromPx = a.toPx + (a.fromPx - a.toPx) * ((b.startMs - start) / a.durationMs);
  const toPx = c.fromPx + (c.toPx - c.fromPx) * ((end - c.startMs) / c.durationMs);
  const returning = fromPx === toPx && a.selected === 'hold' && c.selected === 'hold' &&
    parts.length === 4 && a.fromPx === a.toPx && c.fromPx === c.toPx;
  const span = (returning ? b.toPx : toPx) - fromPx;
  if (!Number.isFinite(span) || !span || (straight(a) && a.fromPx === fromPx) ||
      (straight(c) && c.toPx === toPx)) return parts;
  const stops = ['0 0%'];
  let previous = 0;
  for (let i = 1; i < parts.length; i++) {
    const part = parts[i], prior = parts[i - 1];
    if (prior.startMs + prior.durationMs !== part.startMs || prior.toPx !== part.fromPx) return parts;
    if (i < parts.length - 1) {
      if (!straight(part)) return parts;
      // An overshoot can also use interior stops. Avoid amplifying
      // endpoint rounding when extrapolating beyond the two rests.
      if ((part.toPx - part.fromPx) * span <= 0 &&
          (a.selected !== 'hold' || c.selected !== 'hold' ||
           Math.fround(fromPx) !== fromPx || Math.fround(toPx) !== toPx)) return parts;
    }
    const percent = (part.startMs - start) / durationMs * 100;
    const value = (part.fromPx - fromPx) / span;
    if (!Number.isFinite(value) || !(previous < percent / 100 && percent / 100 < 1)) return parts;
    previous = percent / 100;
    stops.push(String(value) + ' ' + percent + '%');
  }
  const css = 'linear(' + stops.join(', ') + (returning ? ', 0 100%)' : ', 1 100%)');
  const middle = { ...b, fromPx, toPx, startMs: start, durationMs, linear: { css } };
  if (returning) returnTargets.set(middle, b.toPx);
  return [
    { ...a, toPx: fromPx, durationMs: start - a.startMs },
    middle,
    { ...c, fromPx: toPx, startMs: end, durationMs: c.durationMs - (end - c.startMs) },
  ];
}

// Borrow time from the adjoining straight portion, not across another
// bend. The old join becomes an interior CSS stop. Use local times so
// an absolute origin cannot round away a short leg.
function edgeStops(part) {
  if (part.selected === 'hold' && part.fromPx === part.toPx) return [[0, 0], [1, 1]];
  if (part.selected !== 'linear' || part.linear?.status !== 'approximation' ||
      part.fromPx === part.toPx || typeof part.linear.css !== 'string' ||
      !part.linear.css.trim().startsWith('linear(')) return;
  return linearStops(part.linear.css.trim());
}

function rebase(part, stops, shift, startMs, durationMs, fromPx, toPx) {
  const updated = { ...part, startMs, durationMs, fromPx, toPx };
  if (part.selected === 'hold') return updated;
  const span = toPx - fromPx;
  if (!span || !finite(span) || stops.length > 4094 || durationMs / 1000 === 0) return;
  const fields = ['0 0%'];
  let previous = 0;
  for (const [t, value] of stops) {
    const percent = ((shift + t * part.durationMs) / durationMs) * 100;
    const y = (part.fromPx - fromPx + value * (part.toPx - part.fromPx)) / span;
    if (!finite(y) || !(previous < percent / 100 && percent / 100 < 1)) return;
    fields.push(y + ' ' + percent + '%');
    previous = percent / 100;
  }
  return { ...updated, linear: { status: 'approximation', css: 'linear(' + fields.join(', ') + ', 1 100%)' } };
}

// A compact reversal can encode its two rests as flat portions of
// linear() curves. Recover their local edges before padding the turn.
function padTurn(parts) {
  if (parts.length !== 2) return parts;
  const [left, right] = parts;
  const stops = (part) => part.selected === 'windowed' && part.windowed?.status === 'ambiguous' &&
    typeof part.windowed.css === 'string' && part.windowed.css.startsWith('linear(')
    ? linearStops(part.windowed.css) : edgeStops(part);
  const a = stops(left), b = stops(right);
  if (a?.length !== 3 || b?.length !== 3 || a[1][1] !== 0 || b[1][1] !== 1 ||
      left.durationMs !== right.startMs - left.startMs) return parts;
  const offset = a[1][0] * left.durationMs;
  const begin = left.startMs + offset;
  const end = right.startMs + b[1][0] * right.durationMs;
  if (begin - left.startMs !== offset ||
      end - left.startMs !== left.durationMs + b[1][0] * right.durationMs) return parts;
  if (!(left.startMs < begin && begin < right.startMs && right.startMs < end &&
        end < right.startMs + right.durationMs && end - begin < 1)) return parts;
  const line = { status: 'approximation', css: 'linear(0 0%, 1 100%)' };
  const hold = (startMs, durationMs, px) => ({
    startMs, durationMs, fromPx: px, toPx: px, selected: 'hold', hold: { css: 'linear' },
  });
  const padded = padRamp([
    hold(left.startMs, begin - left.startMs, left.fromPx),
    { ...left, selected: 'linear', startMs: begin, durationMs: right.startMs - begin, linear: line },
    { ...right, selected: 'linear', durationMs: end - right.startMs, linear: line },
    hold(end, right.durationMs - (end - right.startMs), right.toPx),
  ]);
  return padded.length === 3 ? padded : parts;
}

function padLinearJoins(parts) {
  const pad = jumpResolutionMs;
  for (let i = 1; i < parts.length; i++) {
    const left = parts[i - 1], right = parts[i];
    if (left.durationMs !== right.startMs - left.startMs || left.toPx !== right.fromPx) continue;
    const a = edgeStops(left), b = edgeStops(right);
    if (!a || !b) continue;
    const tail = (1 - a.at(-2)[0]) * left.durationMs;
    const head = b[1][0] * right.durationMs;
    const extendLeft = left.selected === 'linear' && tail < 1 && head > 2 * pad &&
      (head >= 1 || tail <= pad);
    const extendRight = right.selected === 'linear' && head < 1 && tail > 2 * pad &&
      (tail >= 1 || head <= pad);
    if (!extendLeft && !extendRight) continue;
    range(left);
    range(right);
    const start = right.startMs + (extendLeft ? pad : -pad);
    const delta = start - right.startMs;
    if (!delta || !(start > left.startMs && start < right.startMs + right.durationMs) ||
        !(delta > -tail && delta < head)) continue;
    const px = extendLeft
      ? right.fromPx + (delta / head) * b[1][1] * (right.toPx - right.fromPx)
      : left.toPx + (delta / tail) * (1 - a.at(-2)[1]) * (left.toPx - left.fromPx);
    const before = rebase(left, a.slice(1, extendLeft ? undefined : -1),
      0, left.startMs, start - left.startMs, left.fromPx, px);
    // Reuse an exact next boundary. Subtracting delta from the old
    // duration can leave a one-ULP discrepancy at the next join.
    const next = parts[i + 1];
    const duration = next && right.durationMs === next.startMs - right.startMs
      ? next.startMs - start : right.durationMs - delta;
    const after = rebase(right, b.slice(extendRight ? 0 : 1, -1),
      -delta, start, duration, px, right.toPx);
    if (!before || !after) continue;
    parts[i - 1] = before;
    parts[i] = after;
  }
}

// Check both clocks before moving any join and again on the emitted
// timeline. Padding must not turn two coincident cuts into a valid ramp.
function segmentEnds(report, source) {
  const ends = [];
  let previousEnd = report.startMs,
    previousValue = report.fromPx,
    previousOffset = -1;
  let elapsedEnd = 0;
  for (const [index, part] of source.entries()) {
    range(part);
    if (!near(part.startMs, previousEnd) || part.fromPx !== previousValue)
      fail('segment gap or discontinuity');
    const end = part.startMs + part.durationMs;
    if (end > report.startMs + report.durationMs && !near(end, report.startMs + report.durationMs))
      fail('segment past clip');
    const offsetMs = partsOffset(part.startMs, report.startMs);
    if (offsetMs <= previousOffset || offsetMs >= report.durationMs) fail('collapsed segment offset');
    // A large absolute origin can make a real gap look like roundoff.
    // Verify continuity again on the elapsed clock used by consumers.
    if (index ? !near(offsetMs, elapsedEnd) : offsetMs !== 0)
      fail('segment gap or discontinuity');
    elapsedEnd = offsetMs + part.durationMs;
    previousOffset = offsetMs;
    previousEnd = end;
    previousValue = part.toPx;
    if (index) ends.push(offsetMs);
  }
  if (!near(previousEnd, report.startMs + report.durationMs) ||
      !near(elapsedEnd, report.durationMs) || previousValue !== report.toPx)
    fail('segments must cover the full clip');
  // The final duration is already elapsed. Adding a large origin
  // and subtracting it again can discard its low bits.
  ends.push(report.durationMs);
  // Motion and GSAP schedule offsets in seconds. A positive duration
  // does not guarantee two distinct start times after conversion.
  for (let i = 0; i < ends.length; i++) {
    if (ends[i] / 1000 <= (i ? ends[i - 1] / 1000 : 0)) fail('collapsed segment offset in seconds');
  }
  return ends;
}

// Motion's tween type and GSAP both accept an easing callback and duration in
// seconds. A baked full-duration easing includes its holds, so no delay is added.
export function playback(report, options = {}) {
  if (!options || typeof options !== 'object' || Array.isArray(options) ||
      Reflect.ownKeys(options).some((key) => key !== 'terminalSet'))
    fail('playback options');
  const { terminalSet = false } = options;
  if (typeof terminalSet !== 'boolean') fail('terminalSet');
  range(report);
  let source = [report];
  if (report.selected === 'segments') {
    if (
      !report.segments ||
      report.segments.status === 'insufficient' ||
      !Array.isArray(report.segments.parts) ||
      !report.segments.parts.length ||
      report.segments.parts.length > 4096
    )
      fail('segment parts');
    source = [];
    for (const part of report.segments.parts) {
      if (!part) fail('segment parts');
      source.push(...timedSteps(part));
      if (source.length > 4096) fail('expanded segment parts');
    }
  }
  if (report.selected === 'segments' && Array.isArray(report.segments.reasons)) {
    const reasons = report.segments.reasons;
    const ramp = reasons.includes('estimated-clock-linear');
    const edges = reasons.includes('internal-hold') || reasons.includes('directional-reversal');
    if (ramp || edges) segmentEnds(report, source);
    if (ramp) {
      const padded = padRamp(source);
      // A long plateau can separate multiple submillisecond ramps.
      // They need their own interior stops on both sides of the hold.
      if (padded === source && !edges && source.some((p) => p.selected === 'hold'))
        padLinearJoins(source);
      source = padded;
    }
    if (edges) {
      source = padTurn(source);
      padLinearJoins(source);
    }
  }
  const completion = report.sourceCompletionMs;
  let originalEase;
  if (completion !== undefined) {
    const last = source.at(-1);
    const end = report.startMs + report.durationMs;
    range(last);
    if (
      !finite(completion) ||
      report.startMs !== 0 ||
      last.selected !== 'steps' ||
      !/^steps\([1-9]\d*, end\)$/.test(last.steps?.css) ||
      completion <= last.startMs ||
      completion >= end ||
      completion < end - jumpResolutionMs ||
      last.startMs + last.durationMs !== end
    )
      fail('source completion');
    // A single final step can become two holds without moving any
    // interior crossings. This also avoids a second CSS completion snap.
    if (last.steps.css === 'steps(1, end)') {
      if (source.length >= 4096) fail('expanded segment parts');
      source[source.length - 1] = { ...last, durationMs: completion - last.startMs };
      source.push({
        startMs: completion,
        durationMs: end - completion,
        fromPx: last.toPx,
        toPx: last.toPx,
        selected: 'hold',
        hold: { css: 'linear' },
      });
    }
  }
  const ends = segmentEnds(report, source);
  // When the last jump belongs exactly to the clip end, keep the
  // staircase on its original clock and set the final value at that
  // offset. Only this generated endpoint may have zero duration.
  const tail = source.at(-1);
  if (terminalSet && completion === undefined && tail.selected === 'steps' &&
      typeof tail.steps?.css === 'string' && /^steps\(\s*[1-9]\d*\s*,\s*end\s*\)$/.test(tail.steps.css.trim())) {
    if (source.length >= 4096) fail('expanded segment parts');
    source.push({
      durationMs: 0, fromPx: tail.toPx, toPx: tail.toPx,
      selected: 'hold', hold: { css: 'linear' },
    });
  }
  const parts = source.map((part, index) => {
    const offsetMs = index ? ends[index - 1] : 0;
    const name = part.selected;
    if (!['linear', 'cubic', 'steps', 'windowed', 'spring', 'hold'].includes(name)) fail('selected model');
    const fit = part[name];
    if (!fit || fit.status === 'insufficient') fail('unavailable fit');
    const css = typeof fit.css === 'string' ? fit.css.trim() : fit.css;
    if (name === 'hold' && (part.fromPx !== part.toPx || css !== 'linear')) fail('hold must be constant');
    const returning = returnTargets.has(part);
    if (!returning && name !== 'hold' && part.fromPx === part.toPx) fail('zero-displacement model');
    // Each interior part owns [offset, nextOffset). A browser may snap a
    // standalone end-step animation to its final level slightly early.
    // Preserve every internal step and let the next part own the last jump.
    const interior = index + 1 < source.length && name === 'steps';
    // A calibrated one-step tween emits a hold. Only this exact literal
    // can skip parsing an easing that the hold would immediately replace.
    const single = interior && css === 'steps(1, end)';
    let emitted = single ? 'linear' : css;
    let ease = easing(emitted, returning ? 0 : 1);
    const cut = interior && (single || /^steps\(\s*(\d+)\s*,\s*end\s*\)$/.exec(css));
    let toPx = returnTargets.get(part) ?? part.toPx;
    if (cut) {
      const count = single ? 1 : Number(cut[1]);
      toPx = part.fromPx + ((count - 1) / count) * (part.toPx - part.fromPx);
      if (!single) {
        emitted = count === 1 ? 'linear' : 'steps(' + count + ', jump-none)';
        ease = easing(emitted);
      }
    }
    // Preserve native CSS timing for a compact staircase. Restarting
    // it at each JS cut can change which side owns an exact timestamp.
    if (completion !== undefined && !interior && name === 'steps') {
      originalEase = ease;
      const threshold = (completion - part.startMs) / part.durationMs;
      ease = (t) => {
        const value = originalEase(t);
        return t >= threshold ? 1 : value;
      };
    }
    return Object.freeze({
      offsetMs,
      fromPx: part.fromPx,
      toPx,
      ...(cut ? { jumpToPx: part.toPx } : {}),
      css: emitted,
      motion: Object.freeze({ type: 'tween', duration: part.durationMs / 1000, ease }),
      gsap: Object.freeze({ duration: part.durationMs / 1000, ease }),
    });
  });
  const plan = Object.freeze({ durationMs: report.durationMs, parts: Object.freeze(parts) });
  plans.set(plan, {
    ends,
    completion,
    originalEase,
    seconds: report.selected === 'steps' && report.steps.clock === 'seconds',
  });
  return plan;
}
function partsOffset(start, origin) {
  const value = start - origin;
  if (!finite(value) || value < 0) fail('negative segment offset');
  return value;
}

// Plans contain closures and are immutable. Only a plan returned by playback
// can be sampled. Elapsed time is relative to the original clip's startMs.
export function samplePlayback(plan, elapsedMs) {
  const state = plans.get(plan);
  if (!state || !finite(elapsedMs) || elapsedMs < 0 || elapsedMs > plan.durationMs)
    fail('sample time or plan');
  const { ends, seconds } = state;
  const parts = plan.parts;
  if (elapsedMs === plan.durationMs || (state.completion !== undefined && elapsedMs >= state.completion))
    return parts.at(-1).toPx;
  let lo = 0,
    hi = parts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (elapsedMs >= ends[mid]) lo = mid + 1;
    else hi = mid;
  }
  const part = parts[lo];
  const span = ends[lo] - part.offsetMs;
  const ratio = seconds ? elapsedMs / 1000 / part.motion.duration : (elapsedMs - part.offsetMs) / span;
  const progress = Math.max(0, Math.min(1, ratio));
  // Normalized ratios may coincide at adjacent binary64 timestamps.
  // On the original elapsed clock, use the measured instant directly.
  const ease = lo === parts.length - 1 && state.originalEase ? state.originalEase : part.motion.ease;
  const value = part.fromPx + (part.toPx - part.fromPx) * ease(progress);
  if (!finite(value)) fail('nonfinite sampled position');
  return value;
}
