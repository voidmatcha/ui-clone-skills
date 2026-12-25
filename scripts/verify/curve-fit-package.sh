#!/usr/bin/env bash
# Check the private package as a consumer. No registry writes or project installs.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
pkg="$root/skills/visual-debug/scripts/motion-fit"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$root"
node scripts/verify/skill-modules.mjs
unit_tests=()
browser_tests=()
for test_file in tests/curve-*.test.mjs; do
  case "$test_file" in
    *.browser.test.mjs) browser_tests+=("$test_file") ;;
    *) unit_tests+=("$test_file") ;;
  esac
done
node --test --test-concurrency=2 "${unit_tests[@]}" tests/capture-ready.test.mjs
node --test --test-concurrency=1 "${browser_tests[@]}"
cd "$pkg"
node -e 'if (require("./package.json").private !== true) throw Error("Expected a private build")'
archive=$(npm pack --offline --ignore-scripts --silent --pack-destination "$work")
cd "$root/skills/ui-capture/scripts/capture-ready"
node -e 'if (require("./package.json").private !== true) throw Error("Expected a private build")'
capture=$(npm pack --offline --ignore-scripts --silent --pack-destination "$work")
cd "$work"
printf '%s\n' '{"name":"local-curve-check","private":true,"type":"module"}' > package.json
cp "$root/skills/ui-capture/scripts/capture-ready/examples/after-failure.mjs" .
cat > attachment.mjs <<'JS'
import assert from 'node:assert/strict';
import { attachAfterFailure } from './after-failure.mjs';
const seen = [];
let reads = 0;
const page = { evaluate: async () => { reads++; throw Error('closed'); } };
const info = { expectedStatus: 'passed', attach: async (name, { body }) => {
  assert.equal(name, 'after-failure-capture');
  seen.push(JSON.parse(body));
} };
for (const status of ['passed', 'skipped', 'interrupted'])
  await attachAfterFailure(page, { ...info, status }, '#card');
await attachAfterFailure(page, { ...info, status: 'failed', expectedStatus: 'failed' }, '#card');
assert.equal(seen.length, 0);
assert.equal(reads, 0);
for (const status of ['failed', 'timedOut'])
  await attachAfterFailure(page, { ...info, status }, '#card');
assert.equal(seen.length, 2);
const installed = process.argv[2] === 'installed';
assert.equal(reads, installed ? 2 : 0);
for (const result of seen) {
  assert.equal(result.acceptanceEligible, false);
  assert.equal(result.status, 'inconclusive');
  assert.equal(result.reasons.includes('optional-diagnostic-unavailable'), !installed);
}
await attachAfterFailure(page, { ...info, status: 'failed', attach: async () => { throw Error('closed'); } }, '#card');
JS
node attachment.mjs absent
npm install --ignore-scripts --offline --no-audit --no-fund "./$archive" "./$capture"
cmp after-failure.mjs node_modules/capture-ready/examples/after-failure.mjs
node attachment.mjs installed
cat > check.mjs <<'JS'
import { fitMotion, fitSeekableMotion, playback, samplePlayback, probeKeyframeClock, inspectPlaybackClocks } from 'motion-fit';
import { compareMotion } from 'motion-fit/compare';
import { assertMotion } from 'motion-fit/assert';
import { probeMotion, keyframeTimes } from 'motion-fit/probe';
import { inspectCapture, inspectCaptureTiming } from 'capture-ready';
import { readEffectClock, replayScrollDelivery } from 'motion-fit';
const delivery = replayScrollDelivery({
  inputMs: 32, timesMs: [16], offsetsPx: [0, 64], paired: true,
  marks: [{tick:0,ms:32,serial:0},{tick:1,ms:48,serial:0}],
  events: [{kind:'scroll',tick:1,ms:48,trusted:true,serial:1}],
  follow: [{frame:1,ms:48,endMs:48,serial:1}],
});
if (readEffectClock(null).status !== 'unmeasured' || delivery.callback?.[1] !== 0 ||
    delivery.follow?.[1] !== 64 || delivery.acceptanceEligible)
  throw Error('Missing clock or observed event ordering');
import { projectScrollTween, compareScrollLayers, compareScrollRepeats, fitScrollLeg, fitScrollInertia, projectScrollInertia, inspectScrollPhases } from 'motion-fit';
const single = fitScrollLeg('down',
  Array.from({length:16}, (_, i) => ({scrollPx: 2*i, box:[0, 40-2*i, 10, 10]})),
  Array.from({length:16}, (_, i) => ({scrollPx: i, box:[0, 40-i, 10, 10]})),
);
if (!single.model || single.calibration.status !== 'pass' || single.validation.status !== 'pass')
  throw Error('Missing single-direction validation');
if (inspectScrollPhases({
  plan: { roles: ['card'], timesMs: [16], deltaY: 120, clientX: 1, clientY: 1 },
  capture: null, holdMs: 56,
}).status !== 'unmeasured')
  throw Error('Missing second read should stay unmeasured');
const repeated = compareScrollRepeats({
  plan: { roles: ['card'], timesMs: [16], deltaY: 120, clientX: 1, clientY: 1 },
  captures: [null, null, null],
});
if (repeated.pairCount !== 3 || repeated.joint.unmeasured !== 1 ||
    repeated.rows[0].minimumWorstErrorPx !== null || repeated.acceptanceEligible)
  throw Error('Invalid wheel repeat diagnostic');
const refused = compareScrollLayers({
  plan: { roles: ['card'], timesMs: [16], deltaY: 120, clientX: 1, clientY: 1 },
  reference: null, candidate: null,
});
if (refused.coverage.unmeasured !== 1 || refused.status !== 'unmeasured' ||
    typeof fitScrollInertia !== 'function' || typeof projectScrollInertia !== 'function')
  throw Error('Missing scroll diagnostics or lost planned role');
const leg = projectScrollTween(
  [0, 11, 26, 26].map((scrollPx, i) => ({ ms: 25 * i, scrollPx })),
  { scrollPx: 0, startPx: 0 },
  { thresholdPx: 10, repeat: true, targetPx: 100, durationMs: 100, ease: 'linear' },
);
if (leg.positions[3] !== 62.5 || leg.acceptanceEligible !== false)
  throw Error('Incorrect overlapping scroll response');
const rows = Array.from({length:51}, (_,i)=>({ms:i*10,px:Math.min(i,20,50-i)*5}));
const sourceClock = await probeKeyframeClock({
  timing:{delay:0,duration:500,direction:'normal',iterations:1,iterationStart:0,easing:'linear'},
  keyframes:[0,0.4,0.6,1].map(computedOffset => ({computedOffset})),
}, ms => ms/500);
const calibrated = fitMotion(rows, {sourceClock});
if (calibrated.sourceTiming?.clock?.progress[1] !== 0.4 ||
    calibrated.sourceTiming.validation.status !== 'unstable' ||
    calibrated.sourceTiming.validation.prediction.status !== 'within-budget' ||
    !calibrated.sourceTiming.validation.reasons.includes('estimated-source-position')) throw Error('Invalid timing replay');
const hints = keyframeTimes([{
  timing:{delay:0,duration:100,direction:'normal',iterations:1,iterationStart:0,easing:'linear'},
  keyframes:[{computedOffset:0.07}],
}]);
const probe = await probeMotion({
  expectedTimesMs:[0,50,100], maxSamples:5, maxErrorPx:0.5, keyframeTimesMs:hints,
  measure:ms=>({ms,referencePx:0,candidatePx:Math.abs(ms-7)<0.01?1:0}),
});
if (probe.status !== 'over-budget' || probe.comparison.sampleCount !== 5 || probe.acceptanceEligible)
  throw Error('Expected the hidden pulse to be measured');
const sought = await fitSeekableMotion({
  expectedTimesMs: rows.map(r=>r.ms), maxSamples:101,
  measure: ms=>({ms,px:ms + (ms===55 ? 4 : 0)}),
});
const flat = await fitSeekableMotion({
  expectedTimesMs: [0, 20, 40], keyframeTimesMs: [20], maxSamples: 5,
  measure: ms => ({ms, px: 7}),
});
if (flat.status !== 'no-fit' || flat.stationary?.status !== 'constant-samples' ||
    samplePlayback(playback(flat.stationary), 20) !== 7 || flat.joinProbes.length !== 0 ||
    flat.plateauProbes.length !== 0 || flat.edgeProbes.length !== 0)
  throw Error('Expected a separate constant pose');
if (sought.status !== 'over-budget' || sought.fit.holdout.comparison?.worstMs !== 55 ||
    sought.fit.holdout.status !== 'over-budget' || sought.fit.holdout.misses.outsideJumpBrackets !== 1 ||
    sought.requestsMs.length !== 101 || sought.acceptanceEligible)
  throw Error('Expected an independent midpoint to contradict the stable line');
const fit = fitMotion(rows);
const blind = fitMotion([
  ...Array.from({length:20}, (_,i)=>({ms:10*i, px:2*i})),
  ...[241,272,291,351,371,426,440].map((ms,i)=>({ms,px:40-10*Math.floor(i/2)})),
]);
if (blind.segments.status !== 'segmented' || !blind.segments.entryBracket ||
    Math.abs(blind.segments.entryBracket.estimatedMs - 200) > 1e-6 ||
    blind.validation.status !== 'unstable' || !blind.validation.reasons.includes('unresolved-step-time'))
  throw Error('Missing uncertain step entrance');
const sparse = rows.filter(r=>r.ms!==200);
const partial = fitMotion(sparse, {sourceKeyframeTimesMs:[200]});
if (partial.sourceTiming?.unresolvedTimesMs[0] !== 200)
  throw Error('One marker does not describe both ends of the hold');
const missing = fitMotion(sparse, {sourceKeyframeTimesMs:[200,300]});
if (missing.sampleCount !== rows.length - 1 || missing.sourceTiming?.estimates[0]?.ms !== 200 ||
    missing.sourceTiming.validation.status !== 'unstable' ||
    Math.abs(samplePlayback(playback(missing), 200) - 100) > 1e-8)
  throw Error('Expected an estimated position on the independent source clock');
const plan = playback(fit);
const clocks = inspectPlaybackClocks(plan, rows.map(({ms, px}) => ({ms:ms + 10, animationMs:ms, px})));
if (clocks.paired.count !== 50 || clocks.input.outside[0] !== 50 || clocks.acceptanceEligible ||
    clocks.animation.maxErrorPx === null || clocks.animation.maxErrorPx > 1e-9 ||
    clocks.input.maxErrorPx === null || Math.abs(clocks.input.maxErrorPx - 5) > 1e-9)
  throw Error('Input delay hidden by playhead agreement');
if (fit.selected !== 'segments' || fit.validation.status !== 'stable' || fit.validation.maxErrorPx > 1e-9)
  throw Error('Expected the withheld corners to be recovered');
for (let ms=0;ms<=500;ms++) {
  const expected = Math.min(ms,200,500-ms) * 0.5;
  if (Math.abs(samplePlayback(plan,ms)-expected) > 1e-9) throw Error('Wrong playback between frames');
}
const spike = rows.map((r,i)=>i===16?{...r,px:r.px+5}:r);
const bad = fitMotion(spike).validation;
if (bad.status !== 'unstable' || bad.maxErrorPx !== 5 || bad.worstMs !== 160 ||
    bad.prediction.status !== 'over-budget' || bad.prediction.overBudget === 0)
  throw Error('A withheld five-pixel spike must be visible');
const replay = rows.map(({ms})=>({ms,px:samplePlayback(plan, ms)}));
if (compareMotion(rows,replay).maxErrorPx > 1e-9) throw Error('Bad trace');
if (assertMotion(rows, replay, {maxErrorPx: 1e-9, expectedTimesMs: rows.map(r=>r.ms), maxGapMs:10}).acceptanceEligible) throw Error('Wrong scope');
const between = rows.slice(1).map((row,i)=>({ms:row.ms-5,px:(rows[i].px+row.px)/2}));
const schedule = {fit:rows.map(r=>r.ms),holdout:between.map(r=>r.ms)};
const checked = fitMotion(rows, {holdout:between, schedule});
const tagged = rows.map(row => ({ ...row, subjectKey: 'card' }));
const withheld = between.map(row => ({ ...row, subjectKey: 'card' }));
if (JSON.stringify(fitMotion(tagged, {holdout:withheld, schedule})) !== JSON.stringify(checked))
  throw Error('Stable subject changed the fitted curve');
withheld[1].subjectKey = 'recycled-card';
let rejected = false;
try { fitMotion(tagged, {holdout:withheld, schedule}); }
catch (error) { rejected = error instanceof Error && error.message.includes('subjectKey'); }
if (!rejected) throw Error('Recycled holdout subject was treated as motion');
if (!checked.holdout?.scheduleChecked) throw Error('Missing clock check');
if (checked.holdout?.status !== 'within-budget' || checked.holdout.comparison.maxErrorPx > 1e-9)
  throw Error('Unexpected independent sample error');
if (fit.validation.worst.previousMs >= fit.validation.worstMs || !fit.validation.nonEndpoint) throw Error('Missing diagnostics');
const closed = await inspectCapture({evaluate: async () => { throw Error('closed'); }}, {selector:'body'});
if (closed.status !== 'inconclusive' || closed.acceptanceEligible) throw Error('Bad page diagnostic');
const timing = inspectCaptureTiming({ requestedMs: 940, beforeMs: 961, afterMs: 1261, earlyMs: 5, lateMs: 100 });
if (timing.status !== 'outside-window' || timing.reasons[0] !== 'late-finish' ||
    timing.durationMs !== 300 || timing.acceptanceEligible) throw Error('Bad capture interval');
console.log(JSON.stringify(rows));
JS
cp check.mjs check.mts
tsc --noEmit --strict --target ES2022 --module NodeNext --moduleResolution NodeNext check.mts
printf '%s\n' '{"requestedMs":450,"beforeMs":450,"afterMs":480,"earlyMs":5,"lateMs":100}' |
  node_modules/.bin/capture-ready - > timing.json
node -e 'const r=require("./timing.json");if(r.status!=="within-window" || r.acceptanceEligible!==false)process.exit(1)'
node check.mjs | node_modules/.bin/motion-fit --motion - > result.json
node -e 'const r=require("./result.json");if (r.selected!=="segments" || r.acceptanceEligible!==false) process.exit(1)'
echo "Offline package check passed for $archive and $capture"
