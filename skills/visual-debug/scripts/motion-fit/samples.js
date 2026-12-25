import { validSubjects } from './subject.js';
import { validClock } from './readback.js';

// Validation shared by all public scalar fitters. Direct API calls can
// bypass readTrack, so invalid rows must fail without dropping observations.
export const refuse = (reason) => ({ status: 'insufficient', reason });
export function sampleRange(rows, minimum, pixelStep = 0) {
  if (!Array.isArray(rows) || rows.length < minimum || rows.length > 4096) return refuse('sample-count');
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    if (!row || !Number.isFinite(row.ms) || row.ms < 0 || !Number.isFinite(row.px))
      return refuse('invalid-sample');
    if (row.reason != null || (row.gapBefore !== undefined && row.gapBefore !== false))
      return refuse('observation-gap');
    if (i && row.ms <= rows[i - 1].ms) return refuse('unordered-time');
  }
  if (!validSubjects(rows)) return refuse('invalid-subject');
  if (!validClock(rows)) return refuse('invalid-clock');
  const first = rows[0],
    last = rows.at(-1);
  const duration = last.ms - first.ms,
    span = last.px - first.px;
  if (!Number.isFinite(duration) || !Number.isFinite(span)) return refuse('invalid-range');
  const resolution = 32 * Number.EPSILON * Math.max(1, Math.abs(first.px), Math.abs(last.px));
  if (Math.abs(span) <= Math.max(1e-9, resolution, 4 * pixelStep)) return refuse('low-displacement');

  return { first, last, duration, span, resolution };
}
