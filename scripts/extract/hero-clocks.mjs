/** Diagnostic intervals only. Anchors describe observations, never causal triggers or displayed pixels. */
const arms = ['r1', 'c1', 'r2'];
const finite = value => typeof value === 'number' && Number.isFinite(value);
const interval = value => Array.isArray(value) && value.length === 2 && value.every(finite) && value[0] <= value[1];
const unavailable = reason => ({ windowAt: null, issue: reason });
const maxGapMs = 80;

function visitIssue(run) {
  if (!run?.done || !Array.isArray(run.issues) || run.issues.length) return 'interrupted-visit';
  return null;
}
function gpuIssue(run) {
  return visitIssue(run) || (!run.gpu?.done ? 'gpu-probe-incomplete' :
    run.gpu.schemaVersion !== 2 || run.gpu.valueSemantics !== 'unverified-uniform1f-submissions' ? 'gpu-submission-semantics-unverified' :
    run.gpu.status !== 'observed' || run.gpu.truncated || run.gpu.issues?.length ? 'gpu-probe-unresolved' : null);
}
function readiness(run, kind) {
  const data = run?.readiness;
  if (!data?.stoppedAt || data.truncated || data.issues?.length) return { issue: 'readiness-incomplete' };
  if (kind === 'font') {
    const events = data.fontEvents || [];
    const first = events.find(e => ['ready', 'loadingdone'].includes(e.type) && e.status === 'loaded' && finite(e.at));
    if (!first) return { issue: 'font-ready-unobserved' };
    if (events.some(e => ['loadingerror', 'ready-error'].includes(e.type))) return { issue: 'font-readiness-error' };
    return { at: first.at, laterLoading: events.filter(e => e.type === 'loading' && e.at > first.at).map(e => e.at) };
  }
  if (data.media?.length !== 1) return { issue: data.media?.length ? 'ambiguous-media' : 'media-unobserved' };
  const media = data.media[0];
  if (media.sourceChanges || media.errorAt !== null) return { issue: 'unstable-media' };
  if (!finite(media.readyAt)) return { issue: 'media-ready-unobserved' };
  return { at: media.readyAt, tag: media.tag, alreadyReady: media.firstObservedReady };
}
function anchors(run, signal) {
  const out = {};
  for (const [key, at] of [['dcl', run?.dclMs], ['fcp', run?.fcpMs]])
    out[key] = finite(at) && at > 0 ? { at } : { issue: key + '-unobserved' };
  out.fontReady = readiness(run, 'font');
  if (interval(signal.windowAt) && out.fontReady.laterLoading?.some(at => at <= signal.windowAt[1]))
    out.fontReady = { issue: 'font-loading-resumed' };
  out.mediaReady = readiness(run, 'media');
  return out;
}
function deltas(windows) {
  const [a, b, c] = windows;
  const referenceEnvelopeMs = [Math.min(a[0], c[0]), Math.max(a[1], c[1])];
  return {
    referenceEnvelopeMs,
    referenceVariationMs: [c[0] - a[1], c[1] - a[0]],
    candidateDeltaMs: [b[0] - referenceEnvelopeMs[1], b[1] - referenceEnvelopeMs[0]],
  };
}
function compare(row, runs) {
  const clocks = {};
  for (const clock of ['dcl', 'fcp', 'fontReady', 'mediaReady']) {
    const visits = {}, reasons = {};
    for (const arm of arms) {
      const signal = row.visits[arm];
      const anchor = anchors(runs[arm], signal)[clock];
      if (signal.issue || anchor.issue) reasons[arm] = signal.issue || anchor.issue;
      visits[arm] = !reasons[arm] && interval(signal.windowAt) ? signal.windowAt.map(t => t - anchor.at) : null;
    }
    if (clock === 'mediaReady' && !Object.keys(reasons).length) {
      const tags = arms.map(arm => readiness(runs[arm], 'media').tag);
      // Readiness records viewport media without a stable selector or source.
      // Preserve per-visit offsets but withhold cross-visit media alignment.
      reasons.all = new Set(tags).size !== 1 ? 'different-media-tags' : 'media-identity-unestablished';
    }
    clocks[clock] = Object.keys(reasons).length ? { visits, issue: 'unresolved', reasons,
      referenceEnvelopeMs: null, referenceVariationMs: null, candidateDeltaMs: null } :
      { visits, issue: null, reasons, ...deltas(arms.map(arm => visits[arm])) };
  }
  return { ...row, clocks };
}
function context(run, identity) {
  const failure = gpuIssue(run);
  if (failure) return { issue: failure };
  const all = run.gpu.contexts || [];
  const matches = all.filter(c => identity.kind === 'css-selector' ?
    c.canvasIdentity?.selectors?.some(s => s.selector === identity.id) : c.canvasId === identity.id);
  if (matches.length !== 1) return { issue: matches.length ? 'ambiguous-canvas' : 'missing-canvas' };
  const c = matches[0], info = c.canvasIdentity;
  if (!info || info.schemaVersion !== 1 || !info.complete) return { issue: 'canvas-identity-unobserved' };
  if (info.issue) return { issue: info.issue };
  if (identity.kind === 'css-selector') {
    const entries = info.selectors.filter(s => s.selector === identity.id);
    if (entries.length !== 1) return { issue: 'duplicate-selector-input' };
    if (entries[0].issue) return { issue: entries[0].issue };
  } else if (info.domId?.issue || info.domId?.value !== identity.id) return { issue: info.domId?.issue || 'canvas-id-unverified' };
  return { value: c };
}
function uniformOnset(run, identity, name) {
  const selected = context(run, identity);
  if (selected.issue) return unavailable(selected.issue);
  const c = selected.value;
  const entries = c.uniforms.filter(u => u.name === name);
  if (entries.length !== 1) return unavailable(entries.length ? 'ambiguous-uniform-name' : 'missing-uniform');
  if (entries[0].issue) return unavailable('uniform-submission-invalidated');
  const program = entries[0].program;
  const frames = c.frames || [];
  if (frames.some((frame, i) => !finite(frame.at) || (i && frame.at <= frames[i - 1].at)))
    return unavailable('invalid-gpu-timestamps');
  let previous = null;
  for (let i = 0; i < frames.length; i++) {
    const frame = frames[i];
    const entry = frame.uniforms?.find(u => u.program === program && u.name === name);
    if (!finite(frame.at) || !finite(entry?.value)) { previous = null; continue; }
    if (previous && entry.value !== previous.value) {
      // Values are last submitted within a frame bucket. The following
      // bucket bounds delivery of the changed value, including later draws.
      const next = frames[i + 1];
      if (!finite(next?.at)) return unavailable('last-frame-unbounded');
      if (next.at - previous.at > maxGapMs || frames.slice(0, i + 2).some((f, j, all) => j && f.at - all[j - 1].at > maxGapMs)) return unavailable('uniform-sampling-gap');
      return { windowAt: [previous.at, next.at], issue: null, observedValues: [previous.value, entry.value] };
    }
    previous = { at: frame.at, value: entry.value };
  }
  return unavailable('uniform-change-unobserved');
}

export function compareHeroClocks(report) {
  const runs = Object.fromEntries(arms.map(arm => [arm, report?.runs?.[arm]]));
  const rows = [];
  const subjects = report?.subjects || [];
  for (const subject of subjects) {
    const visits = {};
    for (const arm of arms) {
      const run = runs[arm], item = subject.visits?.[arm];
      const issue = visitIssue(run) || item?.timingIssue || (!interval(item?.firstChangeWindow) ? 'dom-onset-unobserved' : null);
      visits[arm] = issue || !finite(run?.dclMs) ? unavailable(issue || 'dcl-unobserved') :
        { windowAt: item.firstChangeWindow.map(t => t + run.dclMs), issue: null, properties: item.firstChangeFields };
    }
    const properties = arms.map(arm => visits[arm].properties?.join(','));
    if (properties.every(Boolean) && new Set(properties).size !== 1)
      for (const arm of arms) visits[arm] = unavailable('different-dom-properties');
    rows.push(compare({ kind: 'dom-first-change', id: subject.selector, visits }, runs));
  }
  const allContexts = arms.flatMap(arm => runs[arm]?.gpu?.contexts || []);
  // Use explicit selector identities before DOM ids. Numeric context ids and
  // document order never establish cross-visit correspondence. Failed selector
  // mappings stay unresolved rather than falling back to a convenient DOM id.
  const selectors = new Set(allContexts.flatMap(c => c.canvasIdentity?.selectors || []).map(s => s.selector));
  const identities = [...selectors].map(id => ({ id, kind: 'css-selector' }));
  const ids = new Set(allContexts.filter(c => !c.canvasIdentity?.selectors?.length).map(c => c.canvasId).filter(Boolean));
  for (const id of ids) {
    if (!allContexts.some(c => c.canvasId === id && c.canvasIdentity?.selectors?.length)) identities.push({ id, kind: 'dom-id' });
  }
  for (const identity of identities) {
    const { id } = identity, visits = {}, selected = {}, canvasIds = {};
    for (const arm of arms) {
      selected[arm] = context(runs[arm], identity);
      const item = selected[arm], c = item.value;
      canvasIds[arm] = c?.canvasId ?? null;
      visits[arm] = item.issue ? unavailable(item.issue) :
        finite(c.firstDrawAt) && c.drawCalls > 0 ? { windowAt: [c.firstDrawAt, c.firstDrawAt], issue: null } : unavailable('draw-unobserved');
    }
    const meta = { id, identityKind: identity.kind, canvasIds };
    rows.push(compare({ kind: 'gpu-first-draw-submission', ...meta, visits }, runs));
    const names = new Set(arms.flatMap(arm => selected[arm].value?.uniforms || []).map(u => u.name));
    for (const name of names) rows.push(compare({ kind: 'gpu-first-scalar-submission-change', ...meta, uniform: name,
      visits: Object.fromEntries(arms.map(arm => [arm, uniformOnset(runs[arm], identity, name)])) }, runs));
  }
  return {
    schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false, retimed: false, maxGapMs,
    semantics: 'Observed DOM changes and unverified WebGL call arguments; readiness anchors do not establish causality, decoded pixels or presentation',
    rows,
    unmatched: Object.fromEntries(arms.map(arm => [arm, {
      issue: gpuIssue(runs[arm]), anonymousGpuContexts: (runs[arm]?.gpu?.contexts || []).filter(c => !c.canvasId).length,
      unresolvedGpuContexts: (runs[arm]?.gpu?.contexts || []).filter(c => !identities.some(identity => context(runs[arm], identity).value === c)).length,
    }])),
  };
}
