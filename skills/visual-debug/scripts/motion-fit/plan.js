import { readTrack } from './track.js';
import { fitMotion } from './motion.js';
import { checkKeys } from './probe.js';
import { clockTolerance, ticks } from './schedule.js';

const fields = new Set([
  'seekable',
  'reservedTimesMs',
  'sourceKeyframeTimesMs',
  'maxExtraSamples',
  'maxErrorPx',
]);

function clock(input, start, end, limit, label) {
  if (!Array.isArray(input) || input.length > limit) throw new TypeError('Invalid ' + label);
  const times = Array.from(input);
  if (times.some((t, i) => !Number.isFinite(t) || t < start || t > end || (i && times[i - 1] >= t)))
    throw new RangeError(label + ' requires ordered distinct times inside the recording');
  return times;
}

// Plan a single follow-up on a deterministic seekable clock. Never infer a position,
// read held-out values, or substitute the result for the original fit.
export function planMotionReads(samples, options = {}) {
  checkKeys(options, fields, 'planning option');
  const {
    seekable,
    reservedTimesMs = [],
    sourceKeyframeTimesMs = [],
    maxExtraSamples,
    maxErrorPx = 0.5,
  } = options;
  if (!Array.isArray(samples) || samples.length > 4096) throw new TypeError('Expected scalar samples');
  const { samples: rows } = readTrack(Array.from(samples, (row) => row && { ...row }));
  const times = rows.map((row) => row.ms),
    observed = new Set(times);
  const source = clock(sourceKeyframeTimesMs, times[0], times.at(-1), 129, 'sourceKeyframeTimesMs');
  const reserved = clock(reservedTimesMs, times[0], times.at(-1), 4096, 'reservedTimesMs');
  if (reserved.some((t) => observed.has(t)))
    throw new RangeError('Training and reserved times must be disjoint');
  const strategy = source.length ? 'source-keyframes' : 'midpoints';
  const budget = maxExtraSamples === undefined ? (source.length ? 8 : 127) : maxExtraSamples;
  if (!Number.isSafeInteger(budget) || budget < 0 || budget > 4096)
    throw new RangeError('Invalid maxExtraSamples');
  if (!Number.isFinite(maxErrorPx) || maxErrorPx <= 0) throw new RangeError('Invalid maxErrorPx');

  const result = (status, reason, needed = 0, additionalTimesMs = []) =>
    Object.freeze({
      diagnosticOnly: true,
      acceptanceEligible: false,
      strategy,
      status,
      reason,
      needed,
      maxExtraSamples: budget,
      additionalTimesMs: Object.freeze(additionalTimesMs),
      fitTimesMs: Object.freeze(
        status === 'requested' ? [...times, ...additionalTimesMs].sort((a, b) => a - b) : [],
      ),
    });
  if (seekable !== true) return result('blocked', 'independent-seek-required');
  if (rows[0].subjectKey === undefined) return result('blocked', 'subject-unknown');
  if (rows.some((row) => row.readbackMs === undefined)) return result('blocked', 'clock-unknown');

  let extra;
  if (source.length) {
    extra = source.filter((ms) => !observed.has(ms));
    if (!extra.length) return result('not-requested', 'source-already-observed');
  } else {
    if (rows.length < 8 || rows.length > 128) return result('blocked', 'sample-count');
    if (
      rows.some((row) => !Number.isSafeInteger(row.ms) || row.readbackMs !== row.ms || row.resolutionMs !== 1)
    )
      return result('blocked', 'integer-clock-required');
    if (fitMotion(rows, { maxErrorPx }).validation.status !== 'unstable')
      return result('not-requested', 'no-unstable-fit');
    extra = times.slice(1).map((ms, i) => times[i] + Math.round((ms - times[i]) / 2));
  }
  const n = extra.length;
  if (n > budget || times.length + n > 4096) return result('blocked', 'read-budget', n);
  const checks = new Set(reserved);
  if (extra.some((t) => checks.has(t))) return result('blocked', 'reserved-time', n);
  // A partial plan could miss one side of a pulse. Require every proposed
  // position to be distinguishable from the existing and reserved clocks.
  const all = [...times, ...reserved, ...extra].sort((a, b) => a - b);
  const resolution = Math.max(...rows.map((row) => row.resolutionMs ?? 0));
  for (let i = 1; i < all.length; i++) {
    const limit = Math.max(resolution, clockTolerance(all[i]));
    if (ticks(all[i]) - ticks(all[i - 1]) < ticks(limit)) return result('blocked', 'clock-resolution', n);
  }
  return result(
    'requested',
    source.length ? 'missing-source-positions' : 'unstable-fit',
    n,
    extra,
  );
}
