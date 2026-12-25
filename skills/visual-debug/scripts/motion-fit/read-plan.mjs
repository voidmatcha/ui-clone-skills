import { ticks } from './frame-gap.js';
import { clockTolerance, gapCoverage } from './schedule.js';

// One time per gap: a tick near the middle that is clear of both training
// reads, rotated from gap to gap, so that a cycle hidden at one tick shows
// at another. Null when the clock has no such tick.
export function checkTimes(rows) {
  const golden = (Math.sqrt(5) - 1) / 2;
  return rows.slice(1).map((b, i) => {
    const a = rows[i], tick = Math.max(a.resolutionMs ?? 0, b.resolutionMs ?? 0), span = b.ms - a.ms;
    const ticks = Math.round((span / tick) * 1e6) / 1e6;
    const lo = Math.max(2, Math.floor(ticks * 0.375)), hi = Math.ceil(Math.min(ticks * 0.625, ticks - 2.5));
    const ms = a.ms + (tick ? (lo + Math.floor((((i + 1) * golden) % 1) * (hi - lo + 1))) * tick : span * golden);
    return Math.min(ms - a.ms, b.ms - ms) > clockTolerance(ms) + 1.5 * tick ? ms : null;
  });
}

// Print the reads for a stated width before any of them is taken. The
// check times come first. Fill reads only shorten the stretches
// around them, on whole ticks and more than a tick and a half apart, so
// reading them as printed is never refused. The declared maxGapMs is the
// width the printed reads meet on the requested clock and after a seconds
// round trip, by the comparison the check itself uses. It is never less
// than what was asked for and no read is chosen after the fact.
export function checkPlan(samples, widthMs) {
  const checkTimesMs = checkTimes(samples);
  const meets = (times, limit) =>
    [(ms) => ms, (ms) => (ms / 1000) * 1000].every(
      (read) => !gapCoverage(times.map((ms) => ({ ms: read(ms) })), [], limit).overLimit,
    );
  // Tick counts as the library takes them: rounded to a millionth.
  const whole = (x) => Math.round(x * 1e6) / 1e6;
  const holdout = [], checked = checkTimesMs.filter((ms) => ms !== null).length;
  let unfilled = 0, tooMany = false, noTick = false;
  samples.slice(1).forEach((b, i) => {
    const a = samples[i], check = checkTimesMs[i];
    const tick = Math.max(a.resolutionMs ?? 0, b.resolutionMs ?? 0);
    if (check === null) return void (meets([a.ms, b.ms], widthMs) || unfilled++);
    holdout.push(check);
    // Without a declared resolution there is no tick to put a further read on.
    if (!tick) return void (noTick ||= !meets([a.ms, check, b.ms], widthMs));
    const at = Math.round((check - a.ms) / tick), span = whole((b.ms - a.ms) / tick);
    const pitch = Math.floor(whole(widthMs / tick));
    // Reads fewer ticks apart than this are refused by the clock guard.
    const least = Math.floor(1.5 + clockTolerance(b.ms) / tick) + 1;
    let wide = false;
    // Each side of the check, in ticks after the left training time.
    for (const [from, to, lo, hi, away] of [[a.ms, check, 0, at, -1], [check, b.ms, at, span, 1]]) {
      if (tooMany || meets([from, to], widthMs)) continue;
      // The fewest parts that could meet the width, and the most the clock allows.
      const length = hi - lo, fewest = Math.max(2, Math.ceil((to - from) / widthMs)), most = Math.floor(length / least);
      // A schedule holds at most 4096 reads. Stop before building a side that must pass that:
      // it adds at least one read less than its parts, and the narrowest parts are tried three counts down.
      if (holdout.length + Math.min(fewest - 1, most - 3) > 4096) {
        tooMany = true;
        continue;
      }
      // Null unless the reads are far enough apart and inside the width.
      const usable = (ticks, limit = widthMs) => {
        const times = ticks.sort((x, y) => x - y).map((k) => a.ms + k * tick), all = [from, ...times, to];
        return all.every((ms, j) => !j || ms - all[j - 1] > clockTolerance(ms) + 1.5 * tick) &&
          (limit === null || meets(all, limit)) ? times : null;
      };
      let fill;
      // A grid of the stated width through the check time. The check
      // rotates over the middle quarter of the gap and the grid with it,
      // so the reads fall at different places in different gaps. A step
      // wider than that quarter could not rotate through itself and would
      // only spend reads beside the training times, so it gets equal parts
      // instead. A grid read too close to the training time moves to the
      // nearest tick that is clear of it. One tick less keeps a seconds
      // round trip inside the width.
      for (const step of [pitch, pitch - 1]) {
        if (fill || step < least || pitch * 4 > span) continue;
        const grid = [];
        for (let k = at + away * step; away < 0 ? k > 0 : k < span; k += away * step) grid.push(k);
        const clear = away < 0 ? least : Math.ceil(span - 1.5 - clockTolerance(b.ms) / tick) - 1;
        fill = usable([...grid]) ?? usable([...grid.slice(0, -1), clear]);
      }
      // Otherwise equal parts, as few as meet the width. A long side is
      // tried only near the counts where that can change: the fewest that
      // could meet it, the first without a part over the width in whole
      // ticks, and the first with every part a tick under it, which times
      // rounded on a fine clock can need.
      const split = (parts) => Array.from({ length: parts - 1 }, (_, j) => lo + Math.round(((j + 1) * length) / parts));
      const counts = new Set();
      for (const first of [fewest, Math.ceil(length / pitch), pitch > 1 ? Math.ceil(length / (pitch - 1)) : most])
        for (let parts = first; parts <= Math.min(most, first + 64); parts++) counts.add(parts);
      for (const parts of [...counts].sort((x, y) => x - y)) fill ??= usable(split(parts));
      // Otherwise the narrowest parts. The gap counts as wider when its printed reads are.
      for (const parts of [most, most - 1, most - 2]) if (parts >= 2) fill ??= usable(split(parts), null);
      wide ||= !meets([from, ...(fill ?? []), to], widthMs);
      if (fill) holdout.push(...fill);
    }
    if (wide) unfilled++;
  });
  holdout.sort((x, y) => x - y);
  const fit = samples.map((r) => r.ms), all = [...fit, ...holdout].sort((x, y) => x - y);
  let maxGapMs = widthMs;
  if (!tooMany && holdout.length <= 4096 && !meets(all, maxGapMs)) {
    // The smallest declared width the printed reads meet on both clocks.
    const next = new Float64Array(1), bits = new BigUint64Array(next.buffer);
    for (let i = 1; i < all.length; i++)
      for (const read of [(ms) => ms, (ms) => (ms / 1000) * 1000])
        maxGapMs = Math.max(maxGapMs, read(all[i]) - read(all[i - 1]));
    while (!meets(all, maxGapMs)) {
      next[0] = maxGapMs;
      bits[0]++;
      maxGapMs = next[0];
    }
  }
  // A schedule file holds 2 to 4096 holdout times. Counts of a plan that was not finished are not printed.
  const status = tooMany || holdout.length > 4096 ? 'too-many-reads' : noTick ? 'resolution-undeclared' :
    holdout.length < 2 ? 'too-few-reads' : maxGapMs > widthMs ? 'wider-than-requested' : 'meets-request';
  const printed = status === 'meets-request' || status === 'wider-than-requested';
  return {
    requestedMaxGapMs: widthMs,
    status,
    ...(status !== 'too-many-reads' && status !== 'resolution-undeclared' && {
      gapsWiderThanRequested: unfilled,
      gapsWithoutRead: checkTimesMs.length - checked,
      reads: holdout.length,
      readsBesideChecks: holdout.length - checked,
    }),
    ...(printed && { schedule: { fit, holdout, maxGapMs } }),
    diagnosticOnly: true,
  };
}

// Readbacks that differ from a request are exact seconds round trips, or
// the fit refuses the clock. So a native excess between two requests that
// are inside the limit is representation, never a delayed read. Compare
// exact binary ticks. No tolerance is applied and no verdict changes.
function roundTripExcess(acquisition, maxGapMs) {
  const limit = ticks(maxGapMs);
  const inside = (a, b) => ticks(b) - ticks(a) <= limit;
  if (acquisition.excessPairsMs) return acquisition.excessPairsMs.filter(([a, b]) => inside(a, b)).length;
  const read = [...acquisition.readings].sort((a, b) => a.ms - b.ms);
  return read.filter((b, i) => i && inside(read[i - 1].ms, b.ms) && !inside(read[i - 1].readbackMs, b.readbackMs))
    .length;
}

// Say how much of the time between the reads a match covers. Beside the
// verdict, never part of it.
export function readCoverage(rows, holdout, main) {
  const { acquisition } = main, gaps = main.holdout.gaps;
  const over = acquisition?.nativeGaps?.overLimit ?? acquisition?.excessPairsMs?.length ?? 0;
  const roundTrip = gaps && over ? roundTripExcess(acquisition, gaps.maxGapMs) : 0;
  const times = [...rows, ...holdout].map((r) => r.ms).sort((x, y) => x - y);
  let widest = 0;
  for (let i = 1; i < times.length - 1; i++) if (times[i + 1] - times[i] > times[widest + 1] - times[widest]) widest = i;
  const reasons = [
    !gaps && 'max-gap-undeclared',
    (gaps?.overLimit || over > roundTrip) && 'gap-over-declared-limit',
    roundTrip && 'native-round-trip-excess',
  ].filter(Boolean);
  return {
    status: reasons.length ? 'unmeasured' : 'read-to-declared-gap',
    reasons,
    declaredMaxGapMs: gaps?.maxGapMs ?? null,
    widestUnobservedMs: times[widest + 1] - times[widest],
    widestUnobservedIntervalMs: [times[widest], times[widest + 1]],
    nativeOverLimit: over,
    nativeRoundTripOnly: roundTrip,
    diagnosticOnly: true,
  };
}
