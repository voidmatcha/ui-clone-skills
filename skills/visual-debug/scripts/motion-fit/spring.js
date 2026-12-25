import { sampleRange, refuse } from './samples.js';
import { fitLinear, measureStops } from './linear.js';

// Unit response to a fixed equilibrium with zero initial velocity. Angular
// frequencies are in radians per second. No time offset or mass is fitted.
function response(t, decay, frequency) {
  const phase = frequency * t;
  return 1 - Math.exp(-decay * t) * (Math.cos(phase) + (decay / frequency) * Math.sin(phase));
}

// At each decay and frequency the best displacement is a scalar projection.
// Keep the measured origin fixed, including on integer pixel tracks.
function search(times, values, seed) {
  const basis = new Float64Array(times.length);
  // Each refinement probes nearby frequencies at the same decay and vice versa.
  // Cache four exact values per parameter for this track only (at most 384 KiB).
  const frequencies = Array.from({ length: 4 }, () => ({
    key: null,
    sin: new Float64Array(times.length),
    cos: new Float64Array(times.length),
  }));
  const decays = Array.from({ length: 4 }, () => ({
    key: null,
    exp: new Float64Array(times.length),
  }));
  let nextFrequency = 0,
    nextDecay = 0;
  function evaluate(a, b) {
    if (a < 0.02 || a > 40 || b < 0.2 || b > 100) return { loss: Infinity };
    let trig = frequencies.find((entry) => entry.key === b);
    if (!trig) {
      trig = frequencies[nextFrequency++ % frequencies.length];
      trig.key = b;
      for (let i = 0; i < times.length; i++) {
        const phase = b * times[i];
        trig.sin[i] = Math.sin(phase);
        trig.cos[i] = Math.cos(phase);
      }
    }
    let decay = decays.find((entry) => entry.key === a);
    if (!decay) {
      decay = decays[nextDecay++ % decays.length];
      decay.key = a;
      for (let i = 0; i < times.length; i++) decay.exp[i] = Math.exp(-a * times[i]);
    }
    let xx = 0,
      xy = 0;
    for (let i = 0; i < times.length; i++) {
      const x = 1 - decay.exp[i] * (trig.cos[i] + (a / b) * trig.sin[i]);
      basis[i] = x;
      xx += x * x;
      xy += values[i] * x;
    }
    const distance = xy / xx;
    let loss = 0;
    for (let i = 0; i < times.length; i++) loss += (values[i] - distance * basis[i]) ** 2;
    return { a, b, distance, loss: Math.sqrt(loss / times.length) };
  }
  const trials = [];
  for (const ratio of [0.04, 0.08, 0.15, 0.24, 0.4, 0.65]) {
    let best = { loss: Infinity };
    for (let i = -8; i <= 8; i++) {
      const trial = evaluate(seed * ratio, seed * (1 + i * 0.04));
      if (trial.loss < best.loss) best = trial;
    }
    if (!Number.isFinite(best.loss)) continue;
    let da = best.a * 0.35,
      db = seed * 0.04;
    for (let i = 0; i < 65 && Math.max(da, db) > 1e-8; i++) {
      const start = best;
      for (const [x, y] of [
        [da, 0],
        [-da, 0],
        [0, db],
        [0, -db],
      ]) {
        const next = evaluate(start.a + x, start.b + y);
        if (next.loss < best.loss) best = next;
      }
      if (best === start) {
        da *= 0.5;
        db *= 0.5;
      }
    }
    trials.push(best);
  }
  trials.sort((x, y) => x.loss - y.loss);
  if (!trials.length) return null;
  const best = trials[0];
  const { a, b, loss } = best;
  if (
    trials.some(
      (t) =>
        t.loss <= Math.max(0.02, loss * 1.12) &&
        (Math.abs(t.a / a - 1) > 0.05 || Math.abs(t.b / b - 1) > 0.05),
    )
  )
    return null;
  for (const k of [0.9, 1.1]) {
    if (Math.min(evaluate(a * k, b).loss, evaluate(a, b * k).loss) <= loss + 0.03) return null;
  }
  return best;
}

/** Diagnose an observed underdamped step. Reject unresolved or aliased motion. */
export function fitSpring(rows, { pixelStep = 0, maxErrorPx = 0.5 + pixelStep / 2 } = {}) {
  if (!Number.isFinite(pixelStep) || pixelStep < 0 || pixelStep > 10) return refuse('invalid-pixel-step');
  if (!Number.isFinite(maxErrorPx) || maxErrorPx < 0) return refuse('invalid-error-limit');
  const range = sampleRange(rows, 40, pixelStep);
  if (range.status) return range;
  const { first, last, duration, span } = range;
  const seconds = duration / 1000;
  if (seconds < 0.5 || seconds > 30) return refuse('duration');
  const times = rows.map((row) => (row.ms - first.ms) / 1000);
  // The solver and its sampling density both use elapsed seconds.
  // Distinct requests may map to the same time on that clock.
  if (times.some((t, i) => i && t <= times[i - 1])) return refuse('clock-resolution');
  const values = rows.map((row) => row.px - first.px);
  const amplitude = Math.max(...values) - Math.min(...values);
  if (
    !Number.isFinite(amplitude) ||
    Math.max(...values.map(Math.abs)) > 1e9 ||
    amplitude < Math.max(8, 50 * pixelStep) ||
    Math.abs(span) < 0.55 * amplitude
  )
    return refuse('weak-step');
  if (pixelStep && values.some((v) => Math.abs(v / pixelStep - Math.round(v / pixelStep)) > 1e-5))
    return refuse('inconsistent-resolution');
  const tail = values.filter((_, i) => times[i] >= seconds * 0.85);
  if (
    tail.length < 6 ||
    Math.max(...tail) - Math.min(...tail) > Math.max(0.3, amplitude * 0.006, pixelStep + 1e-8)
  )
    return refuse('unsettled-tail');
  const center = tail.reduce((a, b) => a + b, 0) / tail.length;
  const threshold = Math.max(0.25, amplitude * 0.004, 1.1 * pixelStep);
  const crossings = [];
  let sign = 0,
    gap = 0;
  for (const [i, v] of values.entries()) {
    if (i) gap = Math.max(gap, times[i] - times[i - 1]);
    if (Math.abs(v - center) <= threshold) continue;
    const now = Math.sign(v - center);
    if (sign && now !== sign) crossings.push(times[i]);
    sign = now;
  }
  if (crossings.length < 4) return refuse('too-few-crossings');
  const intervals = crossings
    .slice(1)
    .map((v, i) => v - crossings[i])
    .sort((x, y) => x - y);
  const half = intervals[Math.floor(intervals.length / 2)];
  if (intervals.some((dt) => Math.abs(dt - half) > 0.3 * half)) return refuse('irregular-oscillation');
  // Require 16 observations per cycle on average and reject any gap
  // longer than one eighth of a cycle, including during cross-validation.
  const averageGap = seconds / (rows.length - 1);
  if (gap > Math.min(0.08, half / 4) + 1e-9 || averageGap > half / 8 + 1e-9) return refuse('undersampled');
  const model = search(times, values, Math.PI / half);
  if (!model) return refuse('ambiguous-spring');
  const { a, b, distance, loss } = model;
  const omega = Math.hypot(a, b),
    ratio = a / omega;
  if (
    gap * b > Math.PI / 4 + 1e-9 ||
    averageGap * b > Math.PI / 8 + 1e-9 ||
    Math.exp(-a * seconds) > 0.005 ||
    ratio < 0.025 ||
    ratio > 0.65
  )
    return refuse('unsupported-dynamics');
  const predict = (t) => distance * response(t, a, b);
  const errors = times.map((t, i) => values[i] - predict(t));
  const peak = Math.max(...errors.map(Math.abs));
  const limit = Math.min(maxErrorPx, 0.5 + pixelStep / 2);
  if (
    loss > Math.max(0.08, amplitude * 0.0015, pixelStep * 0.32) ||
    peak > Math.min(limit, Math.max(0.3, amplitude * 0.006, pixelStep * 0.65)) ||
    (pixelStep && (loss > 0.32 * pixelStep || peak > 0.65 * pixelStep))
  )
    return refuse('spring-residual');

  // Dense forward sampling adds no observations to the fit. Check the actual
  // serialized CSS at every input timestamp including the two endpoints.
  const count = Math.min(4095, Math.max(256, Math.ceil(seconds * b * 32)));
  const curve = Array.from({ length: count + 1 }, (_, i) => ({
    ms: (duration * i) / count,
    px: i === count ? span : predict((seconds * i) / count),
  }));
  const cssFit = fitLinear(curve, { maxErrorPx: Math.min(0.02, limit / 8) });
  if (cssFit.status === 'insufficient') return cssFit;
  const { stops, css } = cssFit;
  const { violations, rmsePx, maxErrorPx: cssPeak } = measureStops(rows, stops, limit);
  if (violations.length) return refuse('spring-css-residual');
  return {
    status: 'approximation',
    model: 'underdamped-zero-velocity-step',
    diagnosticOnly: true,
    acceptanceEligible: false,
    css,
    stops,
    rmsePx,
    maxErrorPx: cssPeak,
    durationMs: duration,
    modelRmsePx: loss,
    modelMaxErrorPx: peak,
    equilibriumPx: first.px + distance,
    dampingRatio: ratio,
    omegaNPerSecond: omega,
    dampedFrequencyPerSecond: b,
    decayPerSecond: a,
    stiffnessPerUnitMass: omega ** 2,
    dampingPerUnitMass: 2 * a,
  };
}
