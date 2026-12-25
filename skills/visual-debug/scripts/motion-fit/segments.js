import { validSubjects } from './subject.js';
import { validClock } from './readback.js';

// Segment observed direction changes and sustained internal holds only.
// Shared boundary samples preserve every observed timestamp and idle interval.
const refuse = (reason) => ({ status: 'insufficient', reason });

function turns(rows, threshold) {
  const extrema = [];
  let direction = 0,
    extreme = 0;
  for (let i = 1; i < rows.length; i++) {
    const difference = rows[i].px - rows[extreme].px;
    if (direction === 0) {
      if (Math.abs(difference) >= threshold) {
        direction = Math.sign(difference);
        extreme = i;
      }
    } else if (direction * difference > 0) {
      extreme = i;
    } else if (direction * difference <= -threshold) {
      extrema.push(extreme);
      direction *= -1;
      extreme = i;
    }
  }
  return extrema;
}

// Declining alternating excursions at a roughly repeated cadence are already
// explained by a damped oscillator. Preserve that evidence for spring fitting.
function decays(rows, extrema) {
  if (extrema.length < 3) return false;
  const chain = [0, ...extrema];
  const excursions = extrema.map((index, i) => Math.abs(rows[index].px - rows[chain[i]].px));
  const gaps = extrema.slice(1).map((index, i) => rows[index].ms - rows[extrema[i]].ms);
  const shrinking = excursions.slice(1).filter((value, i) => value < excursions[i] * 0.95).length;
  return (
    shrinking >= 2 &&
    excursions.at(-1) < excursions[0] * 0.75 &&
    excursions.slice(1).every((value, i) => value <= excursions[i] * 1.1) &&
    Math.max(...gaps) <= Math.min(...gaps) * 1.8
  );
}

/** Find inclusive, overlapping-at-boundary ranges without fitting a time shift. */
export function splitMotion(rows, { pixelStep = 0 } = {}) {
  if (!Number.isFinite(pixelStep) || pixelStep < 0) return refuse('invalid-pixel-step');
  if (!Array.isArray(rows) || rows.length < 7 || rows.length > 4096) return refuse('sample-count');
  let minimum = Infinity,
    maximum = -Infinity;
  const gaps = [];
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    if (!row || !Number.isFinite(row.ms) || row.ms < 0 || !Number.isFinite(row.px))
      return refuse('invalid-sample');
    if (row.reason != null || (row.gapBefore !== undefined && row.gapBefore !== false))
      return refuse('observation-gap');
    if (i && row.ms <= rows[i - 1].ms) return refuse('unordered-time');
    if (i) gaps.push(row.ms - rows[i - 1].ms);
    minimum = Math.min(minimum, row.px);
    maximum = Math.max(maximum, row.px);
  }
  if (!validSubjects(rows)) return refuse('invalid-subject');
  if (!validClock(rows)) return refuse('invalid-clock');
  const duration = rows.at(-1).ms - rows[0].ms,
    travel = maximum - minimum;
  if (!Number.isFinite(duration) || !Number.isFinite(travel)) return refuse('invalid-range');
  const resolution = 32 * Number.EPSILON * Math.max(1, Math.abs(minimum), Math.abs(maximum));
  if (travel <= Math.max(1e-9, 8 * pixelStep, resolution)) return refuse('low-displacement');
  const noise = Math.max(pixelStep, travel * 1e-6, resolution);
  const fineTurns = turns(rows, Math.max(4 * noise, travel * 0.025));
  if (decays(rows, fineTurns)) return refuse('decaying-oscillation');

  const cuts = new Set([0, rows.length - 1]);
  const reasons = new Set();
  const reversal = turns(rows, Math.max(8 * noise, travel * 0.08));
  let prior = 0;
  for (const index of reversal) {
    if (index - prior >= 3 && rows.length - 1 - index >= 3) {
      cuts.add(index);
      reasons.add('directional-reversal');
      prior = index;
    }
  }

  const sortedGaps = [...gaps].sort((a, b) => a - b);
  const medianGap = sortedGaps[Math.floor(sortedGaps.length / 2)];
  const holdDuration = Math.max(60, duration * 0.08, medianGap * 3);
  const substantial = Math.max(travel * 0.08, 8 * noise);
  for (let start = 1; start < rows.length - 1;) {
    let end = start,
      low = rows[start].px,
      high = low;
    while (end + 1 < rows.length - 1) {
      const next = rows[end + 1].px;
      const newLow = Math.min(low, next),
        newHigh = Math.max(high, next);
      if (newHigh - newLow > noise) break;
      low = newLow;
      high = newHigh;
      end++;
    }
    if (
      end - start >= 3 &&
      start >= 3 &&
      rows.length - 1 - end >= 3 &&
      rows[end].ms - rows[start].ms >= holdDuration
    ) {
      const before = rows.slice(0, start).some((row) => Math.abs(row.px - rows[start].px) >= substantial);
      const after = rows.slice(end + 1).some((row) => Math.abs(row.px - rows[end].px) >= substantial);
      if (before && after) {
        // Replace a reversal inside this hold with its complete two boundaries.
        for (const cut of cuts) if (cut > start && cut < end) cuts.delete(cut);
        cuts.add(start);
        cuts.add(end);
        reasons.add('internal-hold');
      }
    }
    start = end > start ? end + 1 : start + 1;
  }
  const indices = [...cuts].sort((a, b) => a - b);
  if (indices.length < 3) return refuse('no-separate-motion');
  return {
    status: 'segmented',
    ranges: indices.slice(1).map((endIndex, i) => ({ startIndex: indices[i], endIndex })),
    reasons: [...reasons],
  };
}
