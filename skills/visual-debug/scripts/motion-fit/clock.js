import { checkKeys, keyframeTimes } from './probe.js';
import { jumpResolutionMs } from './steps.js';
import { clockTolerance } from './schedule.js';

const fields = new Set(['delayMs', 'durationMs', 'offsets', 'progress', 'activation', 'completion']);
const intervalFields = new Set(['beforeMs', 'afterMs', 'progress']);
const unit = (value) => Number.isFinite(value) && value >= 0 && value <= 1;
function timesFor({ delayMs, durationMs, offsets }) {
  if (
    !Number.isFinite(delayMs) ||
    delayMs < 0 ||
    !Number.isFinite(durationMs) ||
    durationMs <= 0 ||
    !Array.isArray(offsets) ||
    offsets.length > 129 ||
    offsets[0] !== 0 ||
    offsets.at(-1) !== 1
  )
    throw new RangeError('Expected a complete source clock with 2 to 129 offsets');
  const times = Array.from(offsets, (x) => (unit(x) ? delayMs + durationMs * x : NaN));
  if (times.some((ms, i) => !Number.isFinite(ms) || (i && ms <= times[i - 1])))
    throw new RangeError('Expected ordered distinct source clock offsets');
  return times;
}

// Record only timing information from an isolated forward linear timebase.
// Never seek the position target or use the adaptive observation schedule.
export async function probeKeyframeClock(item, progressAt) {
  const t = item?.timing;
  if (
    t?.direction !== 'normal' ||
    typeof progressAt !== 'function' ||
    !Array.isArray(item.keyframes) ||
    item.keyframes.length > 129 ||
    keyframeTimes([item]).length !== item.keyframes.length
  )
    throw new TypeError('Expected one normal linear iteration and a progress reader');
  const clock = {
    delayMs: t.delay,
    durationMs: t.duration,
    offsets: Array.from(item.keyframes, (k) => k.computedOffset),
    progress: [],
  };
  const times = timesFor(clock);
  // Boundary searches can revisit a marker or cross an earlier probe.
  // Check all readings, including those omitted from the final bracket.
  const observed = new Map();
  async function read(ms) {
    const progress = await progressAt(ms);
    if (!unit(progress)) throw new RangeError('Invalid source clock progress');
    for (const [time, value] of observed) {
      if ((time <= ms && value > progress) || (time >= ms && value < progress))
        throw new RangeError('Inconsistent forward clock progress');
    }
    observed.set(ms, progress);
    return progress;
  }
  for (const ms of times) clock.progress.push(await read(ms));
  // Some clocks stay at zero briefly after the delay. Localize the
  // first positive progress independently of any observed movement.
  if (clock.delayMs > 0 && clock.progress[0] === 0) {
    let beforeMs = clock.delayMs,
      afterMs = Math.min(times[1], beforeMs + jumpResolutionMs);
    let progress = await read(afterMs);
    if (progress > 0) {
      while (afterMs - beforeMs > clockTolerance(afterMs)) {
        const ms = beforeMs + (afterMs - beforeMs) / 2;
        const p = await read(ms);
        if (p === 0) beforeMs = ms;
        else {
          afterMs = ms;
          progress = p;
        }
      }
      if (beforeMs > clock.delayMs) clock.activation = { beforeMs, afterMs, progress };
    }
  }
  if (clock.progress.at(-1) === 1) {
    const completion = await probeCompletion(times.at(-2), times.at(-1), read);
    if (completion) clock.completion = completion;
  }
  return readSourceClock(clock).clock;
}

// A renderer may complete an iteration before its nominal end. Seek
// the first representable completed time on the isolated clock. Avoid
// probing short legs whose two boundary windows can overlap.
async function probeCompletion(start, end, progressAt) {
  let beforeMs = end - jumpResolutionMs,
    afterMs = end - clockTolerance(end);
  if (beforeMs <= start || beforeMs >= afterMs) return;
  const near = await progressAt(afterMs);
  if (near !== 1) return;
  let progress = await progressAt(beforeMs);
  if (progress === 1) return;
  // Never infer an instant from an unresolved interval.
  for (let i = 0; i < 54; i++) {
    const mid = beforeMs + (afterMs - beforeMs) / 2;
    if (mid === beforeMs || mid === afterMs) return { beforeMs, afterMs, progress };
    const p = await progressAt(mid);
    if (p === 1) afterMs = mid;
    else {
      beforeMs = mid;
      progress = p;
    }
  }
}

// Recheck serialized evidence and snapshot it before any async position
// reads. A progress ratio cannot contribute a position to the fit.
export function readSourceClock(input, end, start) {
  checkKeys(input, fields, 'source clock');
  const times = timesFor(input);
  const { delayMs, durationMs, offsets, progress, activation } = input;
  if (
    !Array.isArray(progress) ||
    progress.length !== times.length ||
    times.some(
      (_, i) =>
        !unit(progress[i]) ||
        Math.abs(progress[i] - offsets[i]) > 16 * Number.EPSILON ||
        (i && progress[i] <= progress[i - 1]),
    )
  )
    throw new RangeError('Source progress must match its ordered keyframe offsets');
  const clock = { delayMs, durationMs, offsets: [...offsets], progress: [...progress] };
  if (activation !== undefined) {
    checkKeys(activation, intervalFields, 'activation');
    const { beforeMs, afterMs, progress: p } = activation;
    if (
      !(
        delayMs > 0 &&
        progress[0] === 0 &&
        Number.isFinite(beforeMs) &&
        Number.isFinite(afterMs) &&
        beforeMs > delayMs &&
        beforeMs < afterMs &&
        afterMs <= times[1] &&
        afterMs <= delayMs + jumpResolutionMs &&
        afterMs - beforeMs <= clockTolerance(afterMs) &&
        unit(p) &&
        p > 0 &&
        (afterMs === times[1] ? p === progress[1] : p <= progress[1]) &&
        Math.abs(delayMs + durationMs * p - afterMs) <= clockTolerance(afterMs)
      )
    )
      throw new RangeError('Invalid source activation interval');
    clock.activation = { beforeMs, afterMs, progress: p };
  }
  if (input.completion !== undefined) {
    checkKeys(input.completion, intervalFields, 'completion');
    const { beforeMs, afterMs, progress: p } = input.completion;
    const mid = beforeMs + (afterMs - beforeMs) / 2;
    const last = times.at(-1);
    if (
      !(
        progress.at(-1) === 1 &&
        Number.isFinite(beforeMs) &&
        Number.isFinite(afterMs) &&
        beforeMs > times.at(-2) &&
        (!clock.activation || beforeMs > clock.activation.afterMs) &&
        beforeMs >= last - jumpResolutionMs &&
        beforeMs < afterMs &&
        afterMs <= last - clockTolerance(last) &&
        (mid === beforeMs || mid === afterMs) &&
        unit(p) &&
        p > progress.at(-2) &&
        (!clock.activation || p > clock.activation.progress) &&
        p < 1 &&
        Math.abs(delayMs + durationMs * p - beforeMs) <= clockTolerance(beforeMs)
      )
    )
      throw new RangeError('Invalid source completion interval');
    clock.completion = { beforeMs, afterMs, progress: p };
  }
  // Match the aliases accepted at seek time. Preserve the raw source
  // clock and every interior marker for replay and fold validation.
  if (start !== undefined && times[0] === (start / 1000) * 1000) times[0] = start;
  if (end > delayMs && (times.at(-1) === (end / 1000) * 1000 ||
      times.at(-1) === delayMs + ((end - delayMs) / 1000) * 1000))
    times[times.length - 1] = end;
  return { clock, times };
}
