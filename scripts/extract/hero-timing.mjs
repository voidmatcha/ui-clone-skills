/** Describe sampled changes. Neither movement nor overlapping windows certify parity. */
const fields = ['x', 'y', 'w', 'h', 'opacity', 'clip', 'transform', 'vectorEpoch', 'tiltX', 'tiltY'];
const maxIntervalMs = 80;

function measure(run, index, durationMs) {
  const samples = [...run.preDclSamples, ...run.samples].map(s =>
    ({ ms: s.ms, end: s.ms + s.elapsedMs, ...s.targets[index] }));
  const valid = samples.filter(t => t.count === 1);
  const result = {
    samples: valid.length, duplicate: samples.some(t => t.count > 1),
    firstImageReadyMs: valid.find(t => t.imageReady)?.ms ?? null,
    firstPresentMs: valid[0]?.ms ?? null, firstVisibleMs: valid.find(t => t.visible)?.ms ?? null,
    lastPresentMs: valid.at(-1)?.ms ?? null, changes: 0, firstChangeMs: null, lastChangeMs: null,
    detached: false, interrupted: false, vectorChanges: 0, changedInFinal200Ms: null,
    firstChangeWindow: null, firstChangeFields: [], timingIssue: null,
    cssEvents: run.cssEvents?.filter(e => e.indices.includes(index)).length ?? 0,
  };
  let previous = null;
  for (const item of samples) {
    if (item.count !== 1) {
      if (previous) result.detached = true;
      previous = null;
      continue;
    }
    if (previous && previous.identity !== item.identity) result.interrupted = true;
    if (previous && previous.identity === item.identity && (previous.visible || item.visible)) {
      const changed = fields.filter(k => previous[k] !== item[k]);
      if (changed.length) {
        if (!result.changes) {
          result.firstChangeWindow = [previous.ms, item.end];
          result.firstChangeFields = changed;
          result.firstChangeMs = item.ms;
        }
        if (changed.includes('vectorEpoch')) result.vectorChanges++;
        result.changes++;
        result.lastChangeMs = item.ms;
      }
    }
    previous = item;
  }
  // A sparse visit can show motion without locating its first change.
  if (!run.done || run.issues.length) result.timingIssue = 'interrupted-visit';
  else if (run.preDclTruncated || run.cssEventsTruncated) result.timingIssue = 'truncated';
  else if (result.duplicate) result.timingIssue = 'ambiguous';
  else if (result.interrupted || result.detached) result.timingIssue = 'unstable-node';
  else if (!result.changes) result.timingIssue = 'no-sampled-change';
  else if (samples.some((s, i) => s.ms <= result.firstChangeMs &&
    s.end - (i ? samples[i - 1].ms : 0) > maxIntervalMs)) result.timingIssue = 'sampling-gap';
  // Silence in the tail cannot certify that a later reveal will not start.
  if (run.done && !run.issues.length && !result.duplicate && !result.interrupted &&
      !result.detached && valid.length > 1 && valid[0].ms <= durationMs - 200 &&
      valid.at(-1).ms >= durationMs && run.maxGapMs < 200) {
    result.changedInFinal200Ms = result.lastChangeMs !== null && result.lastChangeMs >= durationMs - 200;
  }
  return result;
}

function difference([r1, c1, r2]) {
  return [c1[0] - Math.max(r1[1], r2[1]), c1[1] - Math.min(r1[0], r2[0])];
}

function timing(visits, runs) {
  const out = { maxIntervalMs, issue: null, deltaMs: null, afterPaintDeltaMs: null };
  if (visits.some(v => v.timingIssue)) out.issue = 'unresolved-visit';
  else if (new Set(visits.map(v => v.firstChangeFields.join(','))).size !== 1)
    out.issue = 'different-properties';
  if (out.issue) return out;
  out.deltaMs = difference(visits.map(v => v.firstChangeWindow));
  if (runs.every(r => Number.isFinite(r.fcpMs) && Number.isFinite(r.dclMs))) {
    out.afterPaintDeltaMs = difference(visits.map((v, i) =>
      v.firstChangeWindow.map(t => t + runs[i].dclMs - runs[i].fcpMs)));
  }
  return out;
}

export function describeSubjects({ selectors, durationMs, runs: { r1, c1, r2 } }) {
  const runs = [r1, c1, r2];
  return selectors.map((selector, i) => {
    const all = runs.map(r => measure(r, i, durationMs));
    const [a, b, c] = all;
    let status = 'unresolved';
    if (runs.every(r => r.done && !r.issues.length)) {
      if (all.some(x => x.duplicate)) status = 'ambiguous';
      else if (all.some(x => !x.samples)) status = 'missing';
      else if (all.every(x => x.firstVisibleMs !== null && x.samples > 1 && !x.interrupted && !x.detached)) {
        // CSS can finish before the first readable geometry, or animate a
        // property outside the sample set. Do not describe that as stationary.
        const quiet = all.every((x, j) => x.changes || (!x.cssEvents && !runs[j].cssEventsTruncated &&
          !runs[j].preDclTruncated && runs[j].maxGapMs <= maxIntervalMs));
        if (a.changes && b.changes && c.changes) status = 'motion-observed';
        else if (quiet && a.changes && !b.changes && c.changes) status = 'candidate-static';
        else if (quiet && !a.changes && !b.changes && !c.changes) status = 'static';
      }
    }
    if (runs.some(r => {
      const targets = [...r.preDclSamples, ...r.samples].map(s => s.targets[i]);
      return targets.some(s => s?.tiltIssue) ||
        new Set(targets.map(s => s?.tiltOwner).filter(owner => owner != null)).size > 1;
    }))
      status = 'unresolved';
    return { selector, status, visits: { r1: a, c1: b, r2: c }, timing: timing(all, runs) };
  });
}
