import { clockTolerance, gapCoverage, ticks } from './schedule.js';

// Keep acquisition order separate from the chronological separation check.
// A repeated position says nothing about the precision of a seek.
export function readbackLog() {
  const readings = [], missing = [], mismatchedMs = [];
  function record(ms, readbackMs, resolutionMs = null) {
    if (resolutionMs !== null && (!Number.isFinite(resolutionMs) || resolutionMs <= 0))
      throw new RangeError('Expected a positive resolutionMs or null at ' + ms + ' ms');
    if (readbackMs === undefined) {
      missing.push({ ms, resolutionMs });
      return;
    }
    if (!Number.isFinite(readbackMs) || readbackMs < 0)
      throw new RangeError('Invalid clock readback at ' + ms + ' ms');
    readings.push({ ms, readbackMs, resolutionMs, driftMs: readbackMs - ms });
    // Recognize only the exact numeric round trip through seconds. Never
    // substitute the returned time for the request or widen clockTolerance.
    if (readbackMs !== ms && readbackMs !== (ms / 1000) * 1000) mismatchedMs.push(ms);
  }
  function report() {
    const collisions = [], reversed = [], unresolved = [];
    const seen = new Map();
    const missingMs = missing.map((row) => row.ms);
    let previous, requested;
    for (const row of readings.concat(missing).sort((a, b) => a.ms - b.ms)) {
      const { ms, readbackMs, resolutionMs } = row;
      // A missing readback cannot establish separation, but either
      // endpoint may still rule it out on the exact requested clock.
      if (requested && (requested.readbackMs === undefined || readbackMs === undefined)) {
        const limit = Math.max(requested.resolutionMs ?? 0, resolutionMs ?? 0);
        if (limit && ticks(ms) - ticks(requested.ms) < ticks(limit))
          unresolved.push([requested.ms, ms]);
      }
      requested = row;
      if (readbackMs === undefined) continue;
      if (seen.has(readbackMs)) collisions.push([seen.get(readbackMs), ms]);
      seen.set(readbackMs, ms);
      if (previous) {
        const limit = Math.max(previous.resolutionMs ?? 0, resolutionMs ?? 0);
        if (readbackMs < previous.readbackMs) reversed.push([previous.ms, ms]);
        else if (readbackMs > previous.readbackMs && limit &&
          (ticks(readbackMs) - ticks(previous.readbackMs) < ticks(limit) ||
           ticks(ms) - ticks(previous.ms) < ticks(limit)))
          unresolved.push([previous.ms, ms]);
      }
      previous = row;
    }
    const status = mismatchedMs.length || collisions.length || reversed.length || unresolved.length
      ? 'conflict'
      : missingMs.length || readings.some((r) => r.resolutionMs === null)
        ? 'unknown'
        : 'separated';
    // A missing native timestamp can still carry the only declaration
    // that rules out the requested spacing. Keep it separate from reads.
    const missingReadbackResolutions = missing.filter((r) => r.resolutionMs !== null);
    return {
      status, readings, missingMs, mismatchedMs, collisions, reversed, unresolved,
      ...(missingReadbackResolutions.length ? { missingReadbackResolutions } : {}),
    };
  }
  return { record, report };
}

// Static samples can carry the same evidence as seek callbacks. Validate
// it before normalization can discard a collision or a mismatched clock.
export function recordedClock(rows) {
  if (!rows.some((r) => r.readbackMs !== undefined || r.resolutionMs !== undefined)) return;
  const log = readbackLog();
  for (const { ms, readbackMs, resolutionMs } of rows) log.record(ms, readbackMs, resolutionMs);
  const report = log.report();
  if (report.status === 'conflict') throw new RangeError('Conflicting recorded clock evidence');
  return report;
}

// Low-level fitters report invalid inputs through an insufficient result.
export function validClock(rows) {
  try {
    recordedClock(rows);
    return true;
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    return false;
  }
}

// A missing readback breaks a run. Never bridge it or discard other
// pairs with two observed endpoints. Report the original requested times.
export function excessPairs(rows, limit) {
  const excess = [];
  const budget = ticks(limit);
  for (let i = 1; i < rows.length; i++) {
    const a = rows[i - 1], b = rows[i];
    if (a.readbackMs !== undefined && b.readbackMs !== undefined &&
        ticks(b.readbackMs) - ticks(a.readbackMs) > budget)
      excess.push([a.ms, b.ms]);
  }
  return excess;
}

// Native resolution and separation from a training timestamp are
// different questions. Repeat the holdout guard on known native pairs.
export function auditReadbacks(acquisition, training, observed, maxGapMs, holdout) {
  if (acquisition.status !== 'conflict' && acquisition.readings.length) {
    const native = new Map(acquisition.readings.map((r) => [r.ms, r.readbackMs]));
    const near = [];
    let i = 1;
    for (const { ms } of observed) {
      while (training[i].ms < ms) i++;
      const actual = native.get(ms);
      if (actual === undefined) continue;
      for (const row of [training[i - 1], training[i]]) {
        const other = native.get(row.ms);
        if (other !== undefined && Math.abs(actual - other) <= clockTolerance(actual))
          near.push([row.ms, ms]);
      }
    }
    if (near.length) acquisition.nearHoldoutMs = near;
    if (maxGapMs !== undefined) {
      if (!acquisition.missingMs.length) {
        const times = acquisition.readings.map(({ readbackMs }) => ({ ms: readbackMs }));
        acquisition.nativeGaps = gapCoverage(times, [], maxGapMs);
      } else {
        const rows = training.concat(observed).sort((a, b) => a.ms - b.ms);
        acquisition.excessPairsMs = excessPairs(rows.map(({ ms }) => ({ ms, readbackMs: native.get(ms) })), maxGapMs);
      }
    }
  }
  if ((acquisition.status === 'conflict' || acquisition.nativeGaps?.overLimit ||
       acquisition.excessPairsMs?.length || acquisition.nearHoldoutMs?.length) &&
      holdout.status === 'within-budget')
    holdout.status = 'partial';
}
