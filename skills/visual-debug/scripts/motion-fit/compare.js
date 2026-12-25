import { recordedClock } from './readback.js';
import { readTrack } from './track.js';

// Trace comparisons require a common clock. Neither trajectory is re-timed,
// normalized, interpolated, or matched against its closest passing frame.
export function compareMotion(reference, candidate, { axis } = {}) {
  const a = readTrack(reference, { axis }).samples,
    b = readTrack(candidate, { axis }).samples;
  if (!axis && reference.axis && candidate.axis && reference.axis !== candidate.axis)
    throw new RangeError('Different observed axes');
  if (a.length !== b.length) throw new RangeError('Different sample counts');
  const skewMs = [];
  let peak = -1,
    minimum = Infinity,
    index = 0,
    rms = 0;
  for (const [i, row] of a.entries()) {
    if (row.ms !== b[i].ms) throw new RangeError('Different timestamps at index ' + i);
    if (row.readbackMs !== undefined && b[i].readbackMs !== undefined && row.readbackMs !== b[i].readbackMs)
      skewMs.push(row.ms);
    const error = Math.abs(row.px - b[i].px);
    if (!Number.isFinite(error)) throw new RangeError('Nonfinite position difference');
    minimum = Math.min(minimum, error);
    if (error > peak) {
      index = i;
      peak = error;
    }
    rms = Math.hypot(rms, error / Math.sqrt(a.length));
  }
  // A shared request does not imply equal native clocks. Keep the
  // position comparison on the requested times, even for missing reads.
  const left = recordedClock(a), right = recordedClock(b);
  return {
    ...(left || right ? { acquisition: { reference: left ?? null, candidate: right ?? null, skewMs } } : {}),
    diagnosticOnly: true,
    acceptanceEligible: false,
    sampleCount: a.length,
    // RMS lies between the smallest and largest absolute error. Roundoff in
    // repeated hypot calls must not fail an inclusive constant-error limit.
    rmsePx: Math.max(minimum, Math.min(peak, rms)),
    maxErrorPx: peak,
    worstMs: a[index].ms,
    atWorst: { referencePx: a[index].px, candidatePx: b[index].px },
    startErrorPx: Math.abs(a[0].px - b[0].px),
    endErrorPx: Math.abs(a.at(-1).px - b.at(-1).px),
  };
}
