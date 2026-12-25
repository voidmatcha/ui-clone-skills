import { checkKeys } from './probe.js';

const inputFields = new Set(['startPx', 'targetPx', 'limitPx', 'deltaY', 'previousMs']);
const decayFields = new Set(['wheelMultiplier', 'roundTarget', 'lerp']);
const durationFields = new Set(['wheelMultiplier', 'roundTarget', 'durationMs', 'samples']);

// Linear interpolation can put a subpixel value on the other side of
// a rounding boundary. Recover an exponential only when the entire dense
// pre-input table agrees, including its limit immediately before t = 1.
function exponentialCurve(samples) {
  const n = samples.length - 1;
  if (n < 64) return null;
  const offset = samples[0] < 32 * Number.EPSILON ? 0 : samples[0];
  if (offset >= 1) return null;
  // Estimate before saturation. A midpoint close to 1 magnifies the
  // floating-point error in the log even for an exact exponential.
  const early = Math.floor(n / 8);
  if (samples[early] >= 1) return null;
  const rate = -(n / early) * Math.log2(1 + offset - samples[early]);
  if (!(rate > 0 && Number.isFinite(rate))) return null;
  const sample = t => Math.min(1, 1 + offset - 2 ** (-rate * t));
  return samples.every((v, i) => Math.abs(v - sample(i / n)) <= 32 * Number.EPSILON)
    ? sample : null;
}

// An input extends the previous destination. The camera may still be moving
// toward it. Never substitute a future observation for either initial value.
export function projectWheelScroll(timesMs, input, rule) {
  checkKeys(input, inputFields, 'wheel state');
  const { startPx, targetPx: prior, limitPx, deltaY, previousMs } = input;
  if (![startPx, prior, limitPx, deltaY, previousMs].every(Number.isFinite) ||
      previousMs < 0 || limitPx <= 0 || prior < 0 || prior > limitPx || deltaY === 0)
    throw new RangeError('Invalid wheel state');
  if (!Array.isArray(timesMs) || timesMs.length < 1 || timesMs.length > 4096)
    throw new RangeError('Expected 1 to 4096 controller readings');
  const duration = rule?.durationMs !== undefined;
  checkKeys(rule, duration ? durationFields : decayFields, 'wheel rule');
  const { wheelMultiplier, roundTarget, durationMs, samples, lerp } = rule;
  const destination = prior + deltaY * wheelMultiplier;
  if (!Number.isFinite(wheelMultiplier) || wheelMultiplier <= 0 ||
      !Number.isFinite(destination) || typeof roundTarget !== 'boolean')
    throw new RangeError('Invalid wheel multiplier or rounding rule');
  const targetPx = Math.max(0, Math.min(limitPx, roundTarget ? Math.round(destination) : destination));
  if (prior === targetPx && prior !== startPx)
    throw new RangeError('Previous input is still active without a new destination');
  const ticks = [];
  let previous = previousMs;
  const slots = Array.from(timesMs, ms => {
    if (!Number.isFinite(ms) || ms < previous) throw new RangeError('Invalid controller clock');
    if (ms > previous) ticks.push(ms);
    previous = ms;
    return ticks.length - 1;
  });
  let values;
  if (duration) {
    if (!Number.isFinite(durationMs) || durationMs <= 0 || !Array.isArray(samples) ||
        samples.length < 2 || samples.length > 4097 || !Array.from(samples).every(Number.isFinite))
      throw new RangeError('Expected a positive duration and finite uniformly spaced easing samples');
    // Duration controllers accumulate seconds. Subtracting two timestamps
    // instead can cross a discontinuity at the last update one tick early.
    const exponential = exponentialCurve(samples);
    let seconds = 0;
    values = ticks.map((ms, index) => {
      seconds += (ms - (index ? ticks[index - 1] : previousMs)) * 0.001;
      const t = seconds / (durationMs / 1000);
      if (t >= 1) return targetPx;
      const x = t * (samples.length - 1);
      const i = Math.min(Math.floor(x), samples.length - 2);
      const eased = exponential === null
        ? samples[i] + (samples[i + 1] - samples[i]) * (x - i)
        : exponential(t);
      const px = startPx + (targetPx - startPx) * eased;
      if (!Number.isFinite(px)) throw new RangeError('Unsafe easing projection');
      return px;
    });
  } else {
    if (!Number.isFinite(lerp) || lerp <= 0) throw new RangeError('Expected a positive decay rate');
    // Use the rate directly. Converting it to a near-unit fraction and
    // taking log1p again loses precision for short clock intervals.
    let px = startPx;
    values = ticks.map((ms, i) => {
      const dt = ms - (i === 0 ? previousMs : ticks[i - 1]);
      const weight = -Math.expm1(-lerp * (dt / (1000 / 60)));
      px = weight === 1 ? targetPx : px + (targetPx - px) * weight;
      if (!Number.isFinite(px)) throw new RangeError('Unsafe decay projection');
      return px;
    });
  }
  return Object.freeze({
    diagnosticOnly: true, acceptanceEligible: false, targetPx,
    positions: Object.freeze(slots.map(i => i < 0 ? startPx : values[i])),
  });
}

// Replay an independent scroll forecast against an observed delivery log.
// No geometry or measured offsets are inputs to this conditional replay.
export function replayScrollDelivery({ inputMs, timesMs, offsetsPx, marks, events, paired, follow }) {
  const n = timesMs?.length;
  if (
    !Number.isFinite(inputMs) || inputMs < 0 || !Array.isArray(timesMs) || !n || n > 256 ||
    !Array.from(timesMs).every((t, i) => Number.isFinite(t) && t > (timesMs[i - 1] ?? 0)) ||
    !Array.isArray(offsetsPx) || offsetsPx.length !== n + 1 || !Array.from(offsetsPx).every(Number.isFinite)
  ) throw new TypeError('Expected an independent scroll path including the initial offset');
  const result = { diagnosticOnly: true, acceptanceEligible: false, kind: 'delivery-replay' };
  const missing = (reason) => ({ ...result, status: 'unmeasured', reason, callback: null, follow: null });
  if (
    typeof paired !== 'boolean' || !Array.isArray(follow) || follow.length !== (paired ? n : 0) ||
    !Array.isArray(marks) || marks.length !== n + 1 || !Array.isArray(events) || events.length >= 1000
  ) return missing('incomplete event log');
  const grid = [inputMs, ...timesMs.map((t) => inputMs + t)];
  const index = new Map(grid.map((ms, i) => [ms, i]));
  if (!grid.every(Number.isFinite) || index.size !== n + 1) return missing('ambiguous clock');
  const ticks = [0];
  const scrolls = events.filter((e) => e?.kind === 'scroll');
  for (const event of scrolls) {
    const tick = index.get(event.ms);
    if (
      event.trusted !== true || event.serial !== ticks.length ||
      !tick || tick < ticks.at(-1) || (event.tick !== tick && event.tick !== tick - 1)
    ) return missing('invalid event order');
    ticks.push(tick);
  }
  let previous = 0;
  const callback = [], late = paired ? [offsetsPx[0]] : null;
  for (let i = 0; i <= n; i++) {
    const a = marks[i], b = paired && i ? follow[i - 1] : null;
    if (
      a?.tick !== i || a.ms !== grid[i] || !Number.isInteger(a.serial) ||
      a.serial < previous || a.serial >= ticks.length ||
      (paired && i && (b?.frame !== i || b.ms !== grid[i] || b.endMs !== b.ms ||
        !Number.isInteger(b.serial) || b.serial < a.serial || b.serial >= ticks.length))
    ) return missing('invalid read order');
    const before = scrolls[a.serial - 1], after = scrolls[a.serial];
    if ((before && before.tick >= i) || (after && after.tick < i))
      return missing('callback serial mismatch');
    callback.push(offsetsPx[ticks[a.serial]]);
    if (b) {
      if (ticks[b.serial] > i) return missing('future event');
      late.push(offsetsPx[ticks[b.serial]]);
    }
    previous = b ? b.serial : a.serial;
  }
  if (paired && previous !== scrolls.length) return missing('unconsumed event');
  if (!scrolls.length) return missing('no scroll events');
  return { ...result, status: 'replayed', callback, follow: late };
}
