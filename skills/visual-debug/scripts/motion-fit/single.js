import { fitCubic } from './cubic.js';
import { fitLinear } from './linear.js';
import { fitSteps } from './steps.js';
import { fitWindow, rejectFoldCubic } from './window.js';
import { readTrack } from './track.js';

// A compact playback curve may have several interchangeable controls.
// Keep all candidates, their caveats and the original measurement window.
export function analyzeTrack(input, options = {}) {
  return analyze(input, options, false);
}

export function analyzeFold(input, options) {
  return analyze(input, options, true);
}

function analyze(input, { axis, maxErrorPx } = {}, fold) {
  const { samples, pixelStep, sourceSpring } = readTrack(input, { axis });
  // Allow half a quantization step in addition to half a CSS pixel only
  // when no explicit sample-error budget was supplied.
  if (maxErrorPx === undefined) maxErrorPx = 0.5 + pixelStep / 2;
  if (!Number.isFinite(maxErrorPx) || maxErrorPx < 0) throw new RangeError('Invalid error limit');
  const cubic = fold && !pixelStep && rejectFoldCubic(samples, maxErrorPx)
    ? { status: 'insufficient', reason: 'incompatible-interior' }
    : fitCubic(samples, { pixelStep });
  const linear = fitLinear(samples, { maxErrorPx: Math.min(0.5, maxErrorPx) });
  const first = samples[0],
    last = samples.at(-1);
  if (!Number.isFinite(last.ms - first.ms) || !Number.isFinite(last.px - first.px))
    throw new RangeError('Invalid sample range');
  const straight =
    linear.status === 'approximation' &&
    linear.stops.length === 2 &&
    cubic.status !== 'insufficient' &&
    cubic.reasons.includes('linear-equivalent');
  const usable =
    cubic.status !== 'insufficient' &&
    cubic.maxErrorPx <= maxErrorPx &&
    !cubic.reasons.includes('large-residual');
  const steps = fitSteps(samples, { pixelStep, maxErrorPx });
  const windowed =
    steps.status === 'insufficient'
      ? fitWindow(samples, cubic, pixelStep, maxErrorPx)
      : { status: 'insufficient', reason: 'step-evidence' };
  let selected = null,
    selectionReason = 'no-eligible-curve';
  if (straight) {
    selected = 'linear';
    selectionReason = 'straight-line-within-resolution';
  } else if (usable) {
    selected = 'cubic';
    selectionReason = 'cubic-within-sample-limit';
  } else if (steps.status === 'approximation') {
    selected = 'steps';
    selectionReason = 'observed-step-plateaus';
  } else if (windowed.status === 'ambiguous') {
    selected = 'windowed';
    selectionReason = 'estimated-active-window';
  } else if (linear.status === 'approximation') {
    selected = 'linear';
    selectionReason = cubic.status === 'insufficient' ? 'insufficient-cubic-evidence' : 'cubic-residual';
  }
  return {
    diagnosticOnly: true,
    acceptanceEligible: false,
    startMs: first.ms,
    durationMs: last.ms - first.ms,
    fromPx: first.px,
    toPx: last.px,
    sampleCount: samples.length,
    pixelStep,
    maxErrorPx,
    selected,
    selectionReason,
    cubic,
    linear,
    steps,
    windowed,
    ...(sourceSpring ? { sourceSpring } : {}),
  };
}
