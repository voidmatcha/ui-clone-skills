/** Conservative diagnostics over unchanged entry traces. These are never acceptance evidence. */
const properties = { x: 4, y: 4, w: 4, h: 4, opacity: 0.08, vectorEpoch: 1, tiltX: 2, tiltY: 2 };
const finite = value => typeof value === 'number' && Number.isFinite(value);
const maxGapMs = 80;

function inspect(run, index, durationMs) {
  if (!run || !run.done || !Array.isArray(run.issues) || run.issues.length)
    return { issue: 'interrupted-visit' };
  if (run.preDclTruncated || run.cssEventsTruncated) return { issue: 'truncated' };
  if (!Array.isArray(run.samples) || !Array.isArray(run.preDclSamples) ||
      !Array.isArray(run.cssEvents)) return { issue: 'invalid-visit' };
  const rows = [...run.preDclSamples, ...run.samples];
  if (rows.length > 4096) return { issue: 'invalid-visit' };
  if (rows.length < 5 || !finite(run.maxGapMs) || run.maxGapMs > maxGapMs)
    return { issue: 'sampling-gap' };
  let previous;
  const samples = [];
  for (const row of rows) {
    if (!finite(row.ms) || !finite(row.elapsedMs) || row.elapsedMs < 0 || row.hidden)
      return { issue: 'invalid-sample' };
    if (previous && (row.ms <= previous.ms || row.ms + row.elapsedMs - previous.ms > maxGapMs))
      return { issue: 'sampling-gap' };
    const target = row.targets?.[index];
    if (!target || target.count !== 1 || !Number.isInteger(target.identity) || target.identity < 1)
      return { issue: target?.count > 1 ? 'ambiguous' : 'missing-target' };
    if (samples.length && target.identity !== samples[0].identity)
      return { issue: 'node-replaced' };
    samples.push({ ...target, fontStatus: row.fonts, ms: row.ms, elapsedMs: row.elapsedMs });
    previous = row;
  }
  if (samples[0].ms > maxGapMs || samples.at(-1).ms < durationMs)
    return { issue: 'incomplete-window' };
  if (!samples.some(s => s.visible)) return { issue: 'never-visible' };
  const css = run.cssEvents.filter(e => Array.isArray(e.indices) && e.indices.includes(index));
  if (css.some(e => typeof e.type !== 'string')) return { issue: 'invalid-css-event' };
  if (css.some(e => e.type.endsWith('cancel'))) return { issue: 'cancelled-motion' };
  return { samples, css };
}

function metric(samples, property, epsilon, durationMs) {
  if (samples.some(s => !finite(s[property]))) return null;
  const values = samples.map(s => s[property]);
  const first = values[0], last = values.at(-1);
  const low = Math.min(...values), high = Math.max(...values);
  const amplitude = high - low;
  let lastChangeMs = null;
  for (let i = 1; i < values.length; i++)
    if (Math.abs(values[i] - values[i - 1]) > epsilon / 100) lastChangeMs = samples[i].ms;
  return { first, last, low, high, amplitude, delta: last - first,
    ongoing: lastChangeMs !== null && lastChangeMs > durationMs - 200 };
}

// Describe sampled changes without inferring the cause of a layout shift.
// The same endpoints can conceal a missing transition between them.
function trajectory(samples, metric, property, epsilon) {
  const noise = epsilon / 100;
  const changes = [];
  let anchor = samples[0];
  for (let i = 1; i < samples.length; i++) {
    if (Math.abs(samples[i][property] - anchor[property]) > noise) {
      changes.push(i);
      anchor = samples[i];
    }
  }
  const base = { changes: changes.length, intervalMs: null, fontsLoadedAcrossStep: false };
  if (metric.amplitude < epsilon / 4) return { ...base, shape: 'stationary' };
  if (!changes.length || metric.ongoing || Math.abs(metric.delta) < epsilon)
    return { ...base, shape: 'unresolved' };
  const a = samples[changes[0] - 1], b = samples[changes.at(-1)];
  const intervalMs = [a.ms, b.ms + b.elapsedMs];
  const direction = Math.sign(metric.delta);
  if (samples.some((s, i) => i && (s[property] - samples[i - 1][property]) * direction < -noise))
    return { ...base, intervalMs, shape: 'nonmonotonic' };
  if (changes.length === 1 && intervalMs[1] - intervalMs[0] <= 34)
    return { ...base, intervalMs, shape: 'single-step',
      fontsLoadedAcrossStep: a.fontStatus === 'loading' && b.fontStatus === 'loaded' };
  const middle = changes.map(i => samples[i]).filter(s =>
    (s[property] - metric.first) * direction > noise && (metric.last - s[property]) * direction > noise);
  const ramp = middle.length >= 3 && middle.at(-1).ms - middle[0].ms >= 100 &&
    (middle.at(-1)[property] - middle[0][property]) * direction >= Math.abs(metric.delta) * 0.25;
  return { ...base, intervalMs, shape: ramp ? 'gradual' : 'unresolved' };
}

function halfWindow(samples, summary, property, epsilon) {
  const out = { intervalMs: null, issue: null };
  if (summary.amplitude < epsilon || Math.abs(summary.delta) < epsilon) out.issue = 'inactive-or-returning';
  else if (summary.ongoing) out.issue = 'motion-near-trace-end';
  const direction = Math.sign(summary.delta);
  const noise = epsilon / 100;
  if (!out.issue && samples.some((s, i) => i &&
      direction * (s[property] - samples[i - 1][property]) < -noise)) out.issue = 'nonmonotonic';
  if (!out.issue && Math.abs(samples[1][property] - samples[0][property]) > noise)
    out.issue = 'initial-motion-censored';
  if (out.issue) return out;
  const middle = summary.first + summary.delta / 2;
  const index = samples.findIndex(s => direction * (s[property] - middle) >= 0);
  if (index <= 0) out.issue = 'missing-crossing';
  else out.intervalMs = [samples[index - 1].ms, samples[index].ms + samples[index].elapsedMs];
  return out;
}

function halfProgress(observations, metrics, selector, property, epsilon) {
  const visits = observations.map((r, i) => halfWindow(r.samples, metrics[i], property, epsilon));
  const out = { selector, property, clock: 'domContentLoadedEventStart',
    visits: Object.fromEntries(['r1', 'c1', 'r2'].map((key, i) => [key, visits[i]])),
    issue: null, reference: null, candidateDeltaMs: null, candidateVsReferenceEnvelopeMs: null };
  if (visits.some(v => v.issue)) out.issue = 'unresolved-visit';
  else if (Math.sign(metrics[0].delta) !== Math.sign(metrics[2].delta)) out.issue = 'reference-direction-varies';
  else if (Math.sign(metrics[0].delta) !== Math.sign(metrics[1].delta)) out.issue = 'candidate-direction-differs';
  if (out.issue) return out;
  const [a, b, c] = visits.map(v => v.intervalMs);
  const envelope = [Math.min(a[0], c[0]), Math.max(a[1], c[1])];
  const difference = (left, right) => [left[0] - right[1], left[1] - right[0]];
  out.reference = { envelopeMs: envelope, intervalSpreadMs: envelope[1] - envelope[0],
    separationMs: Math.max(0, Math.max(a[0], c[0]) - Math.min(a[1], c[1])),
    r2MinusR1Ms: difference(c, a) };
  out.candidateDeltaMs = { r1: difference(b, a), r2: difference(b, c) };
  out.candidateVsReferenceEnvelopeMs = difference(b, envelope);
  return out;
}

// A fromTo entrance can expose its neutral pose before the first GSAP tick,
// hold the initial rotation, then return to neutral. Keep the whole trace and
// separately bracket the return from a sustained, single-sided plateau.
function heldTilt(samples, property, epsilon) {
  const neutral = samples.at(-1)[property], noise = epsilon / 100;
  const start = samples.findIndex(s => Math.abs(s[property] - neutral) >= epsilon);
  if (start < 0 || samples.slice(0, start).some(s => Math.abs(s[property] - neutral) > noise))
    return null;
  const leg = samples.slice(start), peak = leg[0][property];
  const release = leg.findIndex(s => Math.abs(s[property] - peak) > noise);
  if (release < 3 || leg[release - 1].ms - leg[0].ms < maxGapMs) return null;
  const sign = Math.sign(peak - neutral);
  if (leg.some((s, i) => i && (s[property] - leg[i - 1][property]) * sign > noise)) return null;
  return { samples: leg, sign, heldMs: [leg[0].ms, leg[release - 1].ms] };
}

export function detectHeroOmissions(report) {
  const output = { schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
    status: 'unresolved', findings: [], unresolved: [], halfProgress: [], returnHalfProgress: [] };
  if (report?.schemaVersion !== 2 || !Array.isArray(report.selectors) || !report.selectors.length || report.selectors.length > 12 ||
      report.selectors.some(s => typeof s !== 'string' || !s.trim()) ||
      new Set(report.selectors).size !== report.selectors.length ||
      !finite(report.durationMs) || report.durationMs < 500 || report.durationMs > 15000) {
    output.unresolved.push({ reason: 'invalid-report' });
    return output;
  }
  for (const [index, selector] of report.selectors.entries()) {
    const observations = ['r1', 'c1', 'r2'].map(key => inspect(report.runs?.[key], index, report.durationMs));
    if (observations.some(r => r.issue)) {
      output.unresolved.push({ selector, reason: 'unreliable-visit', visits:
        Object.fromEntries(['r1', 'c1', 'r2'].map((key, i) => [key, observations[i].issue ?? null])) });
      continue;
    }
    const hasTilt = observations.some(r => r.samples.some(s => 'tiltX' in s));
    const unreliableTilt = hasTilt && observations.some(r =>
      r.samples.some((s, i, rows) => s.tiltIssue || !finite(s.tiltX) || !finite(s.tiltY) ||
        (i > 0 && (Math.abs(s.tiltX - rows[i - 1].tiltX) >= 180 ||
          Math.abs(s.tiltY - rows[i - 1].tiltY) >= 180))) ||
      new Set(r.samples.map(s => s.tiltOwner).filter(owner => owner != null)).size > 1);
    if (unreliableTilt) output.unresolved.push({ selector, reason: 'unresolved-tilt' });
    let measurable = 0;
    for (const [property, epsilon] of Object.entries(properties)) {
      if (unreliableTilt && property.startsWith('tilt')) continue;
      const [a, b, c] = observations.map(r => metric(r.samples, property, epsilon, report.durationMs));
      if (!a || !b || !c) continue;
      measurable++;
      if (property !== 'vectorEpoch' && [a, b, c].some(m => m.amplitude >= epsilon))
        output.halfProgress.push(halfProgress(observations, [a, b, c], selector, property, epsilon));
      const reference = [a, c];
      const result = { selector, property, reference, candidate: b };
      if (reference.some(m => m.ongoing) || b.ongoing) {
        output.unresolved.push({ selector, property, reason: 'motion-near-trace-end' });
        continue;
      }
      const active = reference.map(m => m.amplitude >= epsilon);
      if (active[0] !== active[1] || Math.abs(a.amplitude - c.amplitude) >
          Math.max(epsilon, Math.max(a.amplitude, c.amplitude) * 0.25)) {
        output.unresolved.push({ selector, property, reason: 'reference-varies' });
        continue;
      }
      if (!active[0]) continue;
      // Equal amplitudes can hide reversed travel or a return to the start.
      // Compare signed excursions relative to each visit's initial position.
      const referenceTolerance = Math.max(epsilon, Math.max(a.amplitude, c.amplitude) * 0.25);
      if (Math.abs(a.delta - c.delta) > referenceTolerance ||
          Math.abs((a.low - a.first) - (c.low - c.first)) > referenceTolerance ||
          Math.abs((a.high - a.first) - (c.high - c.first)) > referenceTolerance) {
        output.unresolved.push({ selector, property, reason: 'reference-varies' });
        continue;
      }
      if (property.startsWith('tilt')) {
        const legs = observations.map(r => heldTilt(r.samples, property, epsilon));
        if (legs.every(Boolean)) {
          const metrics = legs.map(l => metric(l.samples, property, epsilon, report.durationMs));
          const half = halfProgress(legs, metrics, selector, property, epsilon);
          half.heldMs = legs.map(l => l.heldMs);
          output.returnHalfProgress.push(half);
          if (legs[0].sign !== legs[2].sign) {
            output.unresolved.push({ selector, property, reason: 'reference-tilt-direction-varies' });
            continue;
          }
          if (legs[0].sign !== legs[1].sign) {
            output.findings.push({ ...result, kind: 'opposite-direction', phase: 'held-tilt-return' });
            continue;
          }
          if (!half.issue && half.reference.intervalSpreadMs <= maxGapMs) {
            const [low, high] = half.candidateVsReferenceEnvelopeMs;
            if (low > maxGapMs || high < -maxGapMs)
              output.findings.push({ ...result, kind: 'return-timing-difference',
                phase: 'held-tilt-return', deltaMs: [low, high] });
          }
        } else if (legs.some(Boolean) && b.amplitude >= epsilon) {
          output.unresolved.push({ selector, property, reason: 'inconsistent-tilt-hold' });
        }
      }
      if (property !== 'vectorEpoch') {
        const [r1, c1, r2] = observations.map((o, i) =>
          trajectory(o.samples, [a, b, c][i], property, epsilon));
        result.trajectories = { r1, c1, r2 };
        if ((r1.shape === 'gradual' && r2.shape === 'single-step') ||
            (r2.shape === 'gradual' && r1.shape === 'single-step'))
          output.unresolved.push({ selector, property, reason: 'reference-path-varies' });
        if (r1.shape === 'gradual' && r2.shape === 'gradual' && c1.shape === 'single-step' &&
            Math.sign(b.delta) === Math.sign(a.delta) && b.amplitude >= Math.min(a.amplitude, c.amplitude) * 0.5 &&
            b.amplitude <= Math.max(a.amplitude, c.amplitude) * 2) {
          output.findings.push({ ...result, kind: 'missing-intermediate-motion' });
          continue;
        }
      }
      const lo = Math.min(a.amplitude, c.amplitude), hi = Math.max(a.amplitude, c.amplitude);
      if (b.amplitude < epsilon / 4) {
        output.findings.push({ ...result, kind: 'stationary-property' });
        continue;
      }
      // End-to-end direction is meaningful only when all three excursions
      // are dominated by one direction. Loops and overshoot remain unclassified.
      const directional = [a, b, c].every(m => Math.abs(m.delta) >= 0.8 * m.amplitude);
      if (directional && Math.sign(a.delta) === Math.sign(c.delta) && Math.sign(b.delta) !== Math.sign(a.delta))
        output.findings.push({ ...result, kind: 'opposite-direction' });
      else if (property !== 'vectorEpoch' && (b.amplitude < lo * 0.5 || b.amplitude > hi * 2))
        output.findings.push({ ...result, kind: 'different-amplitude' });
    }
    if (!measurable) output.unresolved.push({ selector, reason: 'no-numeric-properties' });
    const quiet = observations.every(r => !r.css.length && r.samples.every(s =>
      s.clip === r.samples[0].clip && s.transform === r.samples[0].transform));
    if (!quiet && !output.findings.some(f => f.selector === selector))
      output.unresolved.push({ selector, reason: 'css-or-transform-requires-pixel-verification' });
  }
  output.status = output.findings.length ? 'suspected-omission' :
    output.unresolved.length ? 'unresolved' : 'no-omission-observed';
  return output;
}
