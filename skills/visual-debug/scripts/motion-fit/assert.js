import { excessPairs } from './readback.js';
import { matchSchedule, checkGaps } from './schedule.js';
import { compareMotion } from './compare.js';
import { readTrack } from './track.js';

const finiteLimit = (value) => typeof value === 'number' && Number.isFinite(value) && value >= 0;
const optionKeys = new Set(['maxErrorPx', 'maxRmsePx', 'axis', 'minSamples', 'maxGapMs', 'expectedTimesMs']);

/** Assert sampled displacement on the supplied common clock without retiming. */
export function assertMotion(reference, candidate, options = {}) {
  if (options === null || typeof options !== 'object' || Array.isArray(options))
    throw new TypeError('Motion assertion options must be an object');
  for (const key of Reflect.ownKeys(options)) {
    if (!optionKeys.has(key)) throw new TypeError(`Unknown motion assertion option ${String(key)}`);
  }
  const { maxErrorPx, maxRmsePx, axis, minSamples = 3, maxGapMs, expectedTimesMs } = options;
  if (!finiteLimit(maxErrorPx))
    throw new RangeError('maxErrorPx must be an explicit finite nonnegative number');
  if (maxRmsePx !== undefined && !finiteLimit(maxRmsePx))
    throw new RangeError('maxRmsePx must be a finite nonnegative number');
  if (!Number.isSafeInteger(minSamples) || minSamples < 3)
    throw new RangeError('minSamples must be a safe integer of at least 3');
  if (maxGapMs !== undefined && (!finiteLimit(maxGapMs) || maxGapMs === 0))
    throw new RangeError('maxGapMs must be a finite positive number');
  // Track validity and exact timestamp matching remain compareMotion's contract.
  // These validation errors are distinct from a measured threshold failure.
  const comparison = compareMotion(reference, candidate, { axis });
  if (comparison.sampleCount < minSamples)
    throw new RangeError(
      `Motion assertion requires at least ${minSamples} samples; received ${comparison.sampleCount}`,
    );
  // The requested clocks agree, but the two native clocks can have
  // different gaps after a round trip through seconds.
  if (maxGapMs !== undefined || expectedTimesMs !== undefined) {
    const { samples } = readTrack(reference, { axis });
    if (expectedTimesMs !== undefined) matchSchedule(samples, expectedTimesMs, 'expectedTimesMs', 3);
    if (maxGapMs !== undefined) {
      checkGaps(samples, maxGapMs);
      for (const rows of [samples, readTrack(candidate, { axis }).samples]) {
        if (rows.every((r) => r.readbackMs !== undefined))
          checkGaps(rows.map((r) => ({ ms: r.readbackMs })), maxGapMs);
        else if (excessPairs(rows, maxGapMs).length)
          throw new RangeError('Observed native sampling gap exceeds maxGapMs');
      }
    }
  }
  const failed = [];
  if (comparison.maxErrorPx > maxErrorPx) failed.push('maxErrorPx');
  if (maxRmsePx !== undefined && comparison.rmsePx > maxRmsePx) failed.push('rmsePx');
  if (failed.length) {
    const rmsLimit = maxRmsePx === undefined ? 'not set' : String(maxRmsePx);
    const error = new Error(
      `Motion assertion failed (${failed.join(', ')}): maxErrorPx=${comparison.maxErrorPx} ` +
        `(limit ${maxErrorPx}), rmsePx=${comparison.rmsePx} (limit ${rmsLimit}); ` +
        `worstMs=${comparison.worstMs} ms`,
    );
    error.name = 'MotionAssertionError';
    error.comparison = comparison;
    throw error;
  }
  // Passing this assertion establishes only the supplied sample thresholds.
  return comparison;
}
