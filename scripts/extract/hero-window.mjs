/** Sampled ranges within shared DCL windows. Never entry coverage or acceptance evidence. */
const arms = ['r1', 'c1', 'r2'];
const finite = value => typeof value === 'number' && Number.isFinite(value);
const limits = { x: 4, y: 4, w: 4, h: 4, opacity: 0.08, tiltX: 2, tiltY: 2 };
const maxGapMs = 80, minSamples = 5, minWindowMs = 200;

function partition(run, index) {
  const out = { issue: null, segments: [], excluded: [] };
  if (run?.done !== true || !Array.isArray(run.issues) || run.issues.length) out.issue = 'interrupted-visit';
  else if (run.preDclTruncated || run.cssEventsTruncated) out.issue = 'truncated';
  else if (!Array.isArray(run.preDclSamples) || !Array.isArray(run.samples)) out.issue = 'invalid-visit';
  if (out.issue) return out;
  const rows = [...run.preDclSamples, ...run.samples];
  if (rows.length > 4096 || rows.some((row, i) => !finite(row?.ms) ||
      typeof row.hidden !== 'boolean' || !Array.isArray(row.targets) ||
      !finite(row.elapsedMs) || row.elapsedMs < 0 || !finite(row.ms + row.elapsedMs) ||
      (i && row.ms <= rows[i - 1].ms))) {
    out.issue = 'invalid-sample-order';
    return out;
  }
  let segment = null, previous = null, blockedUntil = -Infinity;
  for (const row of rows) {
    const target = row.targets?.[index];
    const reason = row.hidden ? 'hidden' : row.elapsedMs > maxGapMs || row.ms < blockedUntil ? 'sampling-gap' :
      !target || target.count !== 1 ? (target?.count > 1 ? 'ambiguous' : 'missing-target') :
      typeof target.visible !== 'boolean' ? 'unknown-visibility' :
      !Number.isSafeInteger(target.identity) || target.identity < 1 ? 'invalid-identity' : null;
    if (reason) {
      out.excluded.push({ intervalMs: [row.ms, row.ms + row.elapsedMs], reason });
      blockedUntil = Math.max(blockedUntil, row.ms + row.elapsedMs);
      segment = null;
      previous = row;
      continue;
    }
    const gap = previous && row.ms + row.elapsedMs - previous.ms > maxGapMs;
    const replaced = segment && segment.identity !== target.identity;
    if (gap || replaced) {
      out.excluded.push({ intervalMs: [previous.ms, row.ms + row.elapsedMs],
        reason: replaced ? 'node-replaced' : 'sampling-gap' });
      segment = null;
    }
    if (!segment) {
      segment = { identity: target.identity, rows: [] };
      out.segments.push(segment);
    }
    segment.rows.push({ ...target, ms: row.ms, end: row.ms + row.elapsedMs });
    previous = row;
  }
  return out;
}

function summarize(rows, property) {
  if (rows.some(row => !finite(row[property]))) return null;
  if (property.startsWith('tilt') && (rows.some(row => row.tiltIssue) ||
      new Set(rows.map(row => row.tiltOwner).filter(owner => owner != null)).size > 1 ||
      rows.some((row, i) => i && Math.abs(row[property] - rows[i - 1][property]) >= 180))) return null;
  const values = rows.map(row => row[property]);
  const low = Math.min(...values), high = Math.max(...values);
  return { first: values[0], last: values.at(-1), low, high, range: high - low };
}

export function compareHeroWindows(report) {
  const output = { schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false, retimed: false,
    clock: 'domContentLoadedEventStart', maxGapMs, minSamples, minWindowMs,
    semantics: 'Sampled property ranges only. Uncovered intervals and entry onset remain unknown. No interpolation or causal/pixel inference.',
    issue: null, subjects: [] };
  if (report?.schemaVersion !== 2 || !Array.isArray(report.selectors) ||
      !report.selectors.length || report.selectors.length > 12 ||
      report.selectors.some(s => typeof s !== 'string' || !s.trim()) ||
      new Set(report.selectors).size !== report.selectors.length ||
      !finite(report.durationMs) || report.durationMs < 500 || report.durationMs > 15000) {
    output.issue = 'invalid-report';
    return output;
  }
  for (const [index, selector] of report.selectors.entries()) {
    const data = arms.map(arm => partition(report.runs?.[arm], index));
    const subject = { selector, issue: null, visits: Object.fromEntries(arms.map((arm, i) => [arm, {
      issue: data[i].issue, excluded: data[i].excluded,
      segments: data[i].segments.map(s => ({ identity: s.identity, sampleCount: s.rows.length,
        intervalMs: [s.rows[0].ms, s.rows.at(-1).end] })),
    }])), windows: [] };
    output.subjects.push(subject);
    if (data.some(d => d.issue)) { subject.issue = 'unresolved-visit'; continue; }
    const positions = [0, 0, 0];
    while (data.every((d, i) => positions[i] < d.segments.length)) {
      const segments = data.map((d, i) => d.segments[positions[i]]);
      const low = Math.max(0, ...segments.map(s => s.rows[0].ms));
      const ends = segments.map(s => s.rows.at(-1).end);
      const high = Math.min(report.durationMs, ...ends);
      if (high > low) {
        const samples = segments.map(s => s.rows.filter(row => row.ms >= low && row.end <= high));
        const issue = high - low < minWindowMs ? 'short-window' :
          samples.some(rows => rows.length < minSamples) ? 'insufficient-samples' :
          samples.some(rows => !rows.some(row => row.visible)) ? 'never-visible' : null;
        const window = { intervalMs: [low, high], issue, visits: Object.fromEntries(arms.map((arm, i) => [arm, {
          identity: segments[i].identity, sampleCount: samples[i].length,
          sampledIntervalMs: samples[i].length ? [samples[i][0].ms, samples[i].at(-1).end] : null,
        }])), properties: [] };
        subject.windows.push(window);
        if (!issue) for (const [property, epsilon] of Object.entries(limits)) {
          const metrics = samples.map(rows => summarize(rows, property));
          if (metrics.some(m => !m)) continue;
          const [a, b, c] = metrics;
          const lo = Math.min(a.range, c.range), hi = Math.max(a.range, c.range);
          const stable = Math.abs(a.range - c.range) <= Math.max(epsilon, hi * 0.25);
          const difference = stable && lo >= epsilon && b.range < lo * 0.5 ? 'smaller-observed-range' :
            stable && hi >= epsilon && b.range > hi * 2 ? 'larger-observed-range' : null;
          window.properties.push({ property, visits: Object.fromEntries(arms.map((arm, i) => [arm, metrics[i]])),
            referenceRangeStable: stable, difference });
        }
      }
      const end = Math.min(...ends);
      for (let i = 0; i < positions.length; i++) if (ends[i] === end) positions[i]++;
    }
    if (!subject.windows.length) subject.issue = 'no-common-window';
  }
  return output;
}
