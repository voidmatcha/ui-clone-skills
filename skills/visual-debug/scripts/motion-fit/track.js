import { subjectGuard } from './subject.js';
import { excessPairs, recordedClock } from './readback.js';
import { ticks } from './schedule.js';

const record = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const finite = (value) => typeof value === 'number' && Number.isFinite(value);
const fail = (message) => {
  throw new Error(message);
};

// Preserve this internal import for seekable acquisition.
export { subjectGuard } from './subject.js';

function samplesFrom(rows) {
  if (!Array.isArray(rows) || rows.length < 2 || rows.length > 4096) {
    fail('Expected 2 to 4096 observed samples');
  }
  const checkSubject = subjectGuard();
  const samples = Array.from(rows, (row, index) => {
    if (!record(row) || !finite(row.ms) || row.ms < 0 || !finite(row.px)) {
      fail(`Sample ${index} needs finite elapsed ms and px`);
    }
    if (row.reason !== undefined && row.reason !== null) fail(`Sample ${index} has a tracking reason`);
    if (row.gapBefore !== undefined && row.gapBefore !== false) fail(`Sample ${index} has a gap`);
    if (index && row.ms <= rows[index - 1].ms) fail('Sample times must strictly increase');
    const { ms, px, readbackMs, resolutionMs, subjectKey } = row;
    checkSubject(subjectKey);
    const point = { ms, px };
    if (subjectKey !== undefined) point.subjectKey = subjectKey;
    if (readbackMs !== undefined) point.readbackMs = readbackMs;
    if (resolutionMs !== undefined) point.resolutionMs = resolutionMs;
    return point;
  });
  recordedClock(samples);
  return samples;
}

function clearIssues(value, label) {
  if (!Array.isArray(value) || value.length) fail(`${label} must contain no unresolved issues`);
}

const UNITS = {
  omegaNPerSecond: 'rad/s',
  dampedFrequencyPerSecond: 'rad/s',
  decayPerSecond: '1/s',
  stiffnessPerUnitMass: '1/s^2',
  dampingPerUnitMass: '1/s',
};
const close = (a, b) =>
  finite(a) && finite(b) && Math.abs(a - b) <= 1e-7 * Math.max(1, Math.abs(a), Math.abs(b));

function springFrom(source, samples, pixelStep) {
  if (source === null || source === undefined) return undefined;
  if (
    !record(source) ||
    source.model !== 'underdamped-zero-velocity-step' ||
    source.diagnosticOnly !== true ||
    source.acceptanceEligible !== false
  ) {
    fail('Source spring must be a diagnostic zero-velocity underdamped fit');
  }
  const positive = [
    'omegaNPerSecond',
    'dampedFrequencyPerSecond',
    'decayPerSecond',
    'stiffnessPerUnitMass',
    'dampingPerUnitMass',
  ];
  for (const key of positive) {
    if (!finite(source[key]) || source[key] <= 0) fail(`Invalid source spring ${key}`);
  }
  for (const key of [
    'initialPx',
    'equilibriumPx',
    'displacementPx',
    'dampingRatio',
    'rmsePx',
    'maxResidualPx',
    'pixelStepPx',
    'durationMs',
  ]) {
    if (!finite(source[key])) fail(`Invalid source spring ${key}`);
  }
  // The Python solver divides each timestamp by 1000 and reports
  // the final time in milliseconds. Preserve both original numbers.
  const end = samples.at(-1).ms;
  if (
    source.dampingRatio < 0.025 ||
    source.dampingRatio > 0.65 ||
    source.rmsePx < 0 ||
    source.maxResidualPx < source.rmsePx ||
    samples.length < 40 ||
    source.sampleCount !== samples.length ||
    samples[0].ms !== 0 ||
    source.durationMs < 500 ||
    source.durationMs > 30000 ||
    (source.durationMs !== end && source.durationMs !== (end / 1000) * 1000) ||
    samples.some((row, i) => i && row.ms / 1000 <= samples[i - 1].ms / 1000) ||
    !close(source.pixelStepPx, pixelStep)
  ) {
    fail('Source spring sample coverage, quantization or residuals are inconsistent');
  }
  if (
    !record(source.parameterUnits) ||
    Object.entries(UNITS).some(([key, unit]) => source.parameterUnits[key] !== unit)
  ) {
    fail('Source spring units do not match the Python fit');
  }
  const omega = source.omegaNPerSecond,
    decay = source.decayPerSecond;
  if (
    !close(source.dampingRatio, decay / omega) ||
    !close(source.stiffnessPerUnitMass, omega ** 2) ||
    !close(source.dampingPerUnitMass, 2 * decay) ||
    !close(source.dampedFrequencyPerSecond, Math.sqrt(omega ** 2 - decay ** 2)) ||
    !close(source.displacementPx, source.equilibriumPx - source.initialPx)
  ) {
    fail('Source spring parameters are internally inconsistent');
  }
  let sumSquares = 0,
    maximum = 0;
  for (const { ms, px } of samples) {
    const t = ms / 1000,
      beta = source.dampedFrequencyPerSecond;
    const response =
      1 - Math.exp(-decay * t) * (Math.cos(beta * t) + (decay / beta) * Math.sin(beta * t));
    const predicted = source.initialPx + source.displacementPx * response;
    const residual = Math.abs(px - predicted);
    if (!finite(residual)) fail('Source spring prediction is not finite');
    sumSquares += residual ** 2;
    maximum = Math.max(maximum, residual);
  }
  const rmse = Math.sqrt(sumSquares / samples.length);
  const sameError = (a, b) =>
    finite(a) && Math.abs(a - b) <= Math.max(1e-6, 1e-7 * Math.max(Math.abs(a), Math.abs(b)));
  if (!sameError(rmse, source.rmsePx) || !sameError(maximum, source.maxResidualPx)) {
    fail('Source spring residuals do not match the observed samples');
  }
  // Carry only the documented numeric model. Labels and arbitrary source fields
  // cannot turn a supplied diagnostic into a reconstruction certificate.
  return Object.fromEntries([
    ['model', source.model],
    ['diagnosticOnly', true],
    ['acceptanceEligible', false],
    ...[
      ...positive,
      'initialPx',
      'equilibriumPx',
      'displacementPx',
      'dampingRatio',
      'rmsePx',
      'maxResidualPx',
      'pixelStepPx',
      'durationMs',
      'sampleCount',
    ].map((key) => [key, source[key]]),
    ['parameterUnits', { ...UNITS }],
  ]);
}

/** Read observed displacement without filling missing samples or changing time. */
export function readTrack(input, { axis } = {}) {
  if (axis !== undefined && axis !== 'x' && axis !== 'y') fail('Axis must be x or y');
  if (Array.isArray(input)) return { samples: samplesFrom(input), pixelStep: 0 };
  if (!record(input)) fail('Expected a sample array, sample object or video motion report');
  const isVideo = [
    'schemaVersion',
    'diagnosticOnly',
    'acceptanceEligible',
    'wholeCloneCertified',
    'axes',
    'videoSha256',
    'dpr',
  ].some((key) => Object.hasOwn(input, key));
  if (!isVideo) {
    if (input.axis !== undefined) fail('Axis metadata requires a video motion report');
    if (input.status !== undefined && input.status !== 'observed') fail('Expected an observed track');
    if (input.issues !== undefined) clearIssues(input.issues, 'Track');
    const { pixelStep = 0 } = input;
    if (!finite(pixelStep) || pixelStep < 0) fail('pixelStep must be finite and nonnegative');
    return { samples: samplesFrom(input.samples), pixelStep };
  }
  if (
    input.schemaVersion !== 1 ||
    input.diagnosticOnly !== true ||
    input.acceptanceEligible !== false ||
    input.wholeCloneCertified !== false ||
    input.status !== 'observed'
  )
    fail('Expected an observed diagnostic video motion report');
  if (!finite(input.dpr) || input.dpr < 0.1 || input.dpr > 10) fail('Video DPR must be within 0.1 to 10');
  clearIssues(input.issues, 'Video report');
  let selected = input;
  if (input.axis === 'xy') {
    if (axis === undefined) fail('Select x or y explicitly for an XY video track');
    selected = input.axes?.[axis];
    if (!record(selected) || selected.axis !== axis) fail('Requested XY axis is missing');
    clearIssues(selected.issues, 'Selected axis');
  } else if (input.axis !== 'x' && input.axis !== 'y') {
    fail('Video axis must be x, y or xy');
  } else if (axis !== undefined && input.axis !== axis) {
    fail('Requested axis differs from the one-dimensional video track');
  }
  const samples = samplesFrom(selected.samples),
    pixelStep = 1 / input.dpr;
  // A gap just above the cap can round down to 80 in subtraction.
  const limit = ticks(80);
  if (samples.some((row, index) => index && ticks(row.ms) - ticks(samples[index - 1].ms) > limit)) {
    fail('Video track contains a sampling gap above 80ms');
  }
  if (excessPairs(samples, 80).length) fail('Native video sampling gap above 80ms');
  const sourceSpring = springFrom(selected.spring, samples, pixelStep);
  return { samples, pixelStep, ...(sourceSpring === undefined ? {} : { sourceSpring }) };
}
