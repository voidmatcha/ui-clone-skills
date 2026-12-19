/** Pick frames by declared time alone. No pixel data is read during selection. */
const finite = Number.isFinite;
export function selectHeroFrames(runs, targets, clock, options = {}) {
  const { withinMs = 40, spreadMs = 34, maxGapMs = 100 } = options;
  if (!['dcl', 'fcp'].includes(clock) || !Array.isArray(targets) || !targets.length ||
      targets.some((t, i) => !finite(t) || t < 0 || (i && t <= targets[i - 1])) ||
      [withinMs, spreadMs, maxGapMs].some(v => !finite(v) || v <= 0))
    throw Error('Invalid declared film times or tolerance');
  const arms = ['r1', 'c1', 'r2'];
  const prepared = Object.fromEntries(arms.map(key => {
    const run = runs[key], issues = [...(run?.issues ?? ['Missing visit'])];
    const anchor = run?.start?.[clock], origin = run?.start?.origin;
    if (!finite(anchor) || anchor <= 0 || !finite(origin)) issues.push('Missing navigation anchor');
    const source = run?.frames ?? [];
    if (!source.length) issues.push('No retained frames');
    if (source.some((f, i) => !finite(f.metadata?.timestamp) ||
        f.index !== i + 1 || (i && f.metadata.timestamp <= source[i - 1].metadata.timestamp)))
      issues.push('Nonmonotonic or incomplete frame manifest');
    const rows = source.filter(f => finite(f.metadata?.timestamp)).map(f => ({
      index: f.index, file: f.file, sha256: f.sha256, bytes: f.bytes,
      width: f.width, height: f.height, ms: f.metadata.timestamp * 1000 - origin - anchor,
    }));
    const inside = rows.filter(f => f.ms >= 0 && f.ms <= targets.at(-1));
    const boundary = [0, ...inside.map(f => f.ms), targets.at(-1)];
    return [key, { rows, issues, frames: rows.length,
      maxGapMs: Math.max(0, ...boundary.slice(1).map((v, i) => v - boundary[i])) }];
  }));
  const slots = targets.map(targetMs => {
    const issues = [], frames = {};
    for (const key of arms) {
      const { rows, issues: visitIssues } = prepared[key];
      issues.push(...visitIssues.map(s => key + ': ' + s));
      const frame = rows.reduce((best, row) => !best || Math.abs(row.ms - targetMs) < Math.abs(best.ms - targetMs) ? row : best, null);
      if (!frame) { issues.push(key + ': Missing target frame'); continue; }
      const index = rows.indexOf(frame), previous = rows[index - 1], next = rows[index + 1];
      const support = previous && next ? [previous.ms, next.ms] : null;
      const offsetMs = frame.ms - targetMs;
      frames[key] = { ...frame, offsetMs, support };
      if (Math.abs(offsetMs) > withinMs) issues.push(key + ': Target outside time tolerance');
      if (!support || support[0] > targetMs || support[1] < targetMs || support[1] - support[0] > maxGapMs)
        issues.push(key + ': Missing dense temporal support');
      const fcp = runs[key]?.start?.fcp;
      if (!finite(fcp) || !finite(runs[key]?.start?.[clock]) || frame.ms + runs[key].start[clock] < fcp)
        issues.push(key + ': Frame predates first contentful paint or paint is unknown');
    }
    const times = Object.values(frames).map(f => f.ms);
    if (times.length !== 3 || Math.max(...times) - Math.min(...times) > spreadMs)
      issues.push('Visits exceed timestamp spread');
    return { targetMs, valid: !issues.length, issues, frames };
  });
  return { clock, withinMs, spreadMs, maxGapMs,
    visits: Object.fromEntries(arms.map(key => [key, { frames: prepared[key].frames, maxGapMs: prepared[key].maxGapMs, issues: prepared[key].issues }])),
    measured: slots.filter(s => s.valid).length, expected: slots.length, slots };
}
