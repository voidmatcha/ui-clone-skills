#!/usr/bin/env node
import { readFileSync } from 'node:fs';

const usage =
  'compare-state-events [events.json|-]\nJSON: {reference, repeat, candidate}, each [{ms, state}, ...]. Times use the same input origin.';
const flags = { diagnosticOnly: true, acceptanceEligible: false };
const keys = (value, expected) =>
  value &&
  typeof value === 'object' &&
  !Array.isArray(value) &&
  Object.keys(value).length === expected.length &&
  expected.every((key) => Object.hasOwn(value, key));

function recording(rows, name) {
  if (!Array.isArray(rows) || !rows.length || rows.length > 100000)
    throw new Error(name + ' must have 1 to 100000 observations');
  const runs = [];
  let previous;
  for (const row of rows) {
    if (
      !keys(row, ['ms', 'state']) ||
      !Number.isFinite(row.ms) ||
      row.ms < 0 ||
      typeof row.state !== 'string' ||
      !row.state.trim()
    )
      throw new Error(name + ' requires finite nonnegative ms and a nonempty state, with no other fields');
    if (previous && row.ms <= previous.ms) throw new Error(name + ' timestamps must strictly increase');
    if (!previous || row.state !== previous.state)
      runs.push({ state: row.state, firstMs: row.ms, lastMs: row.ms, observations: 1 });
    else {
      runs.at(-1).lastMs = row.ms;
      runs.at(-1).observations++;
    }
    previous = row;
  }
  return {
    observations: rows.length,
    startMs: rows[0].ms,
    endMs: rows.at(-1).ms,
    runs,
    sequence: runs.map((run) => run.state),
    transitions: runs.slice(1).map((run, index) => ({
      from: runs[index].state,
      to: run.state,
      lowerMs: runs[index].lastMs,
      upperMs: run.firstMs,
      lowerInclusive: false,
      upperInclusive: true,
    })),
  };
}
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const overlaps = (a, b) => Math.max(a.lowerMs, b.lowerMs) < Math.min(a.upperMs, b.upperMs);

function compare(input) {
  if (!keys(input, ['reference', 'repeat', 'candidate']))
    throw new Error('Expected exactly reference, repeat and candidate');
  const recordings = Object.fromEntries(Object.entries(input).map(([k, v]) => [k, recording(v, k)]));
  const { reference, repeat, candidate } = recordings;
  const reasons = [];
  if (Object.values(recordings).some((r) => r.startMs !== 0)) reasons.push('unobserved-initial-interval');
  if (
    new Set(Object.values(recordings).map((r) => r.startMs)).size > 1 ||
    new Set(Object.values(recordings).map((r) => r.endMs)).size > 1
  )
    reasons.push('unequal-observation-window');
  if (Object.values(recordings).some((r) => r.observations < 2)) reasons.push('single-observation');
  const stableSequence = same(reference.sequence, repeat.sequence);
  const candidateSequence = same(reference.sequence, candidate.sequence);
  if (!stableSequence) reasons.push('reference-sequence-unstable');
  const events = [];
  if (stableSequence) {
    reference.transitions.forEach((a, index) => {
      const b = repeat.transitions[index];
      const stableTiming = overlaps(a, b);
      if (!stableTiming) reasons.push('reference-timing-unstable');
      const event = { index, from: a.from, to: a.to, reference: a, repeat: b, stableTiming };
      // Event indices are comparable only when all observed states agree in order.
      if (candidateSequence) {
        const c = candidate.transitions[index];
        event.candidate = c;
        event.offsetBoundsMs = {
          lower: c.lowerMs - Math.max(a.upperMs, b.upperMs),
          upper: c.upperMs - Math.min(a.lowerMs, b.lowerMs),
          lowerInclusive: false,
          upperInclusive: false,
        };
        if (!Number.isFinite(event.offsetBoundsMs.lower) || !Number.isFinite(event.offsetBoundsMs.upper))
          throw new Error('Transition offset exceeds finite numeric range');
        event.timing =
          c.upperMs <= Math.min(a.lowerMs, b.lowerMs)
            ? 'earlier'
            : c.lowerMs >= Math.max(a.upperMs, b.upperMs)
              ? 'later'
              : overlaps(c, a) && overlaps(c, b)
                ? 'overlapping-observations'
                : 'ambiguous';
        if (event.timing === 'ambiguous') reasons.push('candidate-timing-ambiguous');
      }
      events.push(event);
    });
  }
  const differences = [];
  if (stableSequence && !candidateSequence) differences.push('observed-state-sequence');
  if (events.some((e) => ['earlier', 'later'].includes(e.timing)))
    differences.push('observed-transition-timing');
  const status = reasons.length
    ? 'inconclusive'
    : differences.length
      ? 'observed-difference'
      : 'consistent-observations';
  return {
    ...flags,
    status,
    reasons: [...new Set(reasons)],
    differences,
    assumptions: ['same-input-time-origin', 'comparable-state-labels'],
    limitations: [
      'unobserved-switches-between-samples',
      'motion-between-states-unmeasured',
      'outside-observation-window-unmeasured',
    ],
    recordings,
    events,
  };
}

try {
  const args = process.argv.slice(2);
  if (args.length === 1 && ['--help', '-h'].includes(args[0])) console.log(usage);
  else {
    if (args.length > 1 || (args[0]?.startsWith('-') && args[0] !== '-')) throw new Error(usage);
    const path = args[0] ?? '-';
    const report = compare(JSON.parse(readFileSync(path === '-' ? 0 : path, 'utf8')));
    console.log(JSON.stringify(report));
    process.exitCode = { 'consistent-observations': 0, 'observed-difference': 2, inconclusive: 3 }[
      report.status
    ];
  }
} catch (error) {
  console.log(JSON.stringify({ ...flags, status: 'invalid', reason: error.message }));
  process.exitCode = 1;
}
