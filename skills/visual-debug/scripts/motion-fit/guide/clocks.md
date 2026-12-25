# Work with source clocks and seekable pages

[Back to the short guide](../README.md). `node cli.mjs` runs in the folder of `cli.mjs`,
`node bin/ui-clone` in the root of a ui-clone-skills checkout.

### Fit a seekable reference

For a paused, deterministic reference, `fitSeekableMotion` measures the
original positions, optional runtime keyframes and additional positions
between them. Use the animation's own millisecond clock. The callback
must read the actual position at the requested time, including backward
seeks. Throw on an unavailable target or failed seek.

```js
import { fitSeekableMotion } from 'motion-fit';

const result = await fitSeekableMotion({
  expectedTimesMs: Array.from({ length: 51 }, (_, i) => i * 20),
  keyframeTimesMs: [0, 425, 1000],
  maxSamples: 401,
  measure(ms) {
    animation.currentTime = ms;
    return { ms, px: element.getBoundingClientRect().left, readbackMs: animation.currentTime, resolutionMs: null };
  },
});
console.log(result.status, result.reserved.comparison, result.fit.holdout.comparison);
```

For a trusted local fixture, load the module in the page once and run
the whole fit above in one browser evaluation. Keep the animation paused
and return the full result to the driver. This avoids a round trip per
sample while preserving adaptive seeks, readbacks and withheld checks.
Keep the fitter outside untrusted pages. A clock that continues to
advance during measurement is unsuitable for either approach. See the
offline comparison in `tests/curve-seek.browser.mjs` in the checkout.

- Supply at least three seed times and up to 129 in-range keyframe times.
  With N distinct times combined, reserve at least 2N − 1 requests, up to
  4096 total. Each initial bisection consumes two requests. `requestsMs` preserves
  the actual order. Measure one scalar CSS pixel axis throughout. A runtime
  endpoint equal to the planned endpoint divided by 1000 and multiplied
  back by 1000 uses the planned timestamp. Compare
  `sourceKeyframeTimesMs` with `keyframeTimesMs` to audit this conversion.
  For ordered keyframes starting at a positive delay on a zero-based
  clock, the last hint can also match the exact result of converting the
  duration through seconds before adding the delay.
  Distinct markers that would collapse onto one planned endpoint
  are rejected before measurement. Observations and holdout times
  still require exact matches. With an independent source clock,
  fitting also recognizes the exact seconds round trip of the first
  and last requested endpoints. The recorded source values stay intact.
- Keep `ms` equal to the request. Return the optional native
  `readbackMs` separately. Set `resolutionMs` to an independently
  established positive minimum spacing, or null when unknown.
  `acquisition.readings` keeps both clocks, signed drift and resolution
  in acquisition order. `missingMs` lists requests without a readback.
  The exact conversion through seconds is recorded as drift. Other
  deviations appear in `mismatchedMs`. Pairs of requested times in
  `collisions`, `reversed` and `unresolved` identify duplicate readbacks,
  reversed order and spacing below either declared resolution.
  Even if a readback is missing, the requested spacing can still
  contradict a declared minimum. A missing reading never establishes
  native separation.
  `acquisition.status` is `separated` only with complete, consistent
  evidence, conditional on the supplied resolutions. Missing evidence
  leaves it `unknown`. A `conflict` makes a passing holdout `partial`
  and suppresses the constant pose. Position errors remain visible.
  Save the acquisition report separately. Equal positions alone say
  nothing about clock precision. The returned training and holdout
  samples contain the requested clock. To recheck native times with
  `fitMotion`, attach `readbackMs` and `resolutionMs` to each corresponding
  sample. For requests without a readback, copy any `resolutionMs`
  from `acquisition.missingReadbackResolutions` by exact requested
  `ms`, leaving `readbackMs` absent. The schedule alone cannot recover
  native evidence. The resulting `acquisition` lists training then holdout readings.
  Conflicting recorded clocks are rejected, including conflicts that
  only appear when the two recordings are combined. Direct scalar
  fitters return `insufficient` for invalid clocks. A pair can satisfy
  a declared resolution yet fall inside the numeric holdout guard.
  `nearHoldoutMs` lists such pairs by requested training and holdout
  time. They make a passing comparison `partial`.
- To check for brief movements between readings, set `maxGapMs` to a
  positive finite spacing in milliseconds. After fitting, the sampler
  spends spare reads on the widest gaps, up to `maxSamples`. It leaves
  the original requests, training data and reserved comparison intact.
  Omitting the option costs no extra reads.
  `fit.holdout.gaps` reports the requested limit, `widestMs`,
  `widestIntervalMs` and the count `overLimit` on the combined clocks.
  With complete readbacks and no clock conflict, `acquisition.nativeGaps`
  reports the same statistics on the native times. Even a round trip
  through seconds can widen a gap. Unknown resolution remains unknown.
  With incomplete readbacks, `excessPairsMs` lists requested pairs
  with a known native excess. Missing readings break the sequence.
  `assertMotion` checks the supplied limit on both recordings.
  Excess gaps on either clock make a passing comparison `partial`.
  Pixel errors still give `over-budget`, and missing fits keep `no-fit`.
  A rest pose describes only the observed samples. A short excursion
  can still fit between reads even when the gap check passes.
- The midpoint of each original interval is reserved before reading any
  position. `reserved.comparison` scores this fixed subset. For 2–64 possible
  jumps of more than 2 px from a repeated level to another level, a
  keyframe or the endpoint, extra training samples narrow the widest
  bracket first. A third position stops bisection of
  that bracket. `unresolvedIntervalsMs` lists suspected jump brackets still
  wider than 0.01 ms.
- With no timing hints, `jumpRefinement` records extra training and holdout
  times after the ordinary checks. The sampler splits individual jump
  intervals in groups of three training reads to preserve existing validation
  folds. Each group requires room for six requests. Existing checks stay
  reserved and each new interval gets an independent check. A third level
  stops further batches on that jump. If all two to six suspected jumps
  instead showed intermediate positions during initial bisection, the
  sampler can check for short continuous ramps on both sides of each one.
- `centered-step-brackets` identifies individual jumps with two observations
  on each level inside a 0.01 ms window and no timing grid. The midpoint
  minimizes worst-case timing error assuming one switch in the interval.
  A position error can still span the entire jump. The sampler checks
  both sides of the prediction and reports unavailable checks in
  `uncheckedStepSidesMs`. The same field covers skipped grid checks below.
- For unmarked motion, the default sampler refines centered step
  brackets after the ordinary checks and any `maxGapMs` probes. It
  adds at most 20% more reads, rounded down, within `maxSamples`.
  It skips automatic refinement on conflicting clocks or declared
  resolution coarser than the time guard. Unknown resolution remains
  unknown. The ordinary requests and validation folds stay intact.
  For an unresolved approach to these jumps, two projections can
  suggest a rest inside the first seed interval. If either outer
  chord disagrees beyond the error budget, the default sampler can
  add a training triple within the predicted rest, retain separate
  checks and recheck accessible jump sides after refitting. The
  projections choose requests only. A repeated position alone
  cannot establish the true start or clock resolution.
  Set `refineJumpTimes: false` for the earlier sampling policy, or
  `true` to spend more of the remaining budget on centered jumps.
  With `refineRamps: true`, enable `refineJumpTimes` explicitly to
  combine both searches. Each split adds a training triple.
  When a quarter point would block the next insertion, a final
  pass works backwards from the far edge to find room for a triple.
  Each new interval still needs a disjoint holdout. Check the measured
  native spacing.
  The `refined-step-brackets` estimate keeps the earlier midpoint while
  consistent with the narrower bracket, moving it only when training
  contradicts it. Each fold reconstructs its own earlier brackets.
  After acquisition, a reversal followed by at least four equal steps
  can also constrain these estimates (`estimated-step-period`). The
  final bracket must begin within 0.01 ms of the recording end and
  extend to within one microsecond of it. This allows for observed
  browser completion rounding. An earlier measured final plateau
  cannot anchor a period to the end of the recording. Even a compatible
  bracket cannot prove exact periodicity. For a switch k periods before
  the end, its bracket bounds the period between (end - after) / k
  and (end - before) / k. Intersect the reversal and interior bounds,
  leaving the final switch alone because completion may occur early.
  If the outbound leg also has at least four equal, closely bracketed
  steps with uninterrupted plateaus, test a separate common period
  without assuming a start time. Each pair of outbound brackets bounds
  the other switches by interpolation or extrapolation. Intersect these
  bounds at the shared turn in both directions. If the periods cannot
  agree on a turn, keep the return-only refinement.
  Move an estimate only when it falls outside the supported range,
  and only to the nearest limit. This includes a local midpoint or
  the first reading on the new level when earlier observations were
  too sparse to refine that switch. Preserve independent step trains,
  the full observed bracket and unresolved timing. Side checks still
  describe the original sampling proposals.
  The constrained cuts have no additional side measurements.
  The returned schedule includes `fineTimesMs` when used. Save the
  schedule, training samples and holdout to reproduce the timing in
  `fitMotion` or with `--motion --holdout checks.json --schedule times.json`.
  Older recordings can pass the separate `fineTimesMs` option to
  `fitMotion`. Both copies must agree when supplied together.
  A tighter interval can leave too little room for
  the proposed side checks. Inspect `uncheckedStepSidesMs`. With
  `refineJumpTimes: true`, spare reads can also check accessible points just inside
  the final brackets, one numeric guard away from the estimated cut.
  These holdout readings cannot move the estimate.
- `refineRamps: true` checks short runs between repeated levels and
  the edges of longer runs in a series. One isolated change or return
  can start with up to 48 training reads per side plus checks. If only
  two levels appear, the sampler can narrow the remaining bracket.
  A single large change between two slowly drifting runs can trigger
  corner probes. If a scan still shows one abrupt change, additional
  triples can narrow that gap. An intermediate position can stop this
  search. A monotone run through intermediate levels can trigger
  additional probes around both corners. A two-sample rest near
  either end can receive extra support before subdivision.
  For unmarked motion with an estimated straight ramp between
  holds, the sampler can use the remaining budget to test the
  fitted line for hidden excursions. It bisects gaps in descending
  order of predicted travel while that travel exceeds twice the
  error limit. These additional holdout readings never affect the
  model or its validation folds. This check can still miss short
  excursions. It skips conflicting clocks and declared resolutions
  coarser than the time guard.
  When all training positions agree exactly, a scan can start with
  six spare reads per interval and room for the resulting training
  clock (up to 512 points). It seeks three interior training positions
  per interval and checks for an excursion. A second pass can revisit
  the widest training gaps. A small range of distinct, noisy positions
  can also trigger a scan. The sampler shares spare reads across the
  moving intervals and checks bends on both sides. Only training
  positions guide subdivision. All noisy readings stay in the record.
  On a straight track with distinct positions and motion above the
  error limit, up to two further passes can split wide intervals in
  triples. These passes reserve capacity for both sides of a bend.
  They can consume much of the remaining budget even on a clean line.
  A short excursion between two drifting runs can trigger additional
  triples when both sides support a common slope. A linear approach
  before steps can also receive probes near a delayed start or turn.
  For one abrupt change between drifting levels, the sampler checks
  whether both sides support parallel lines within single-precision
  roundoff before following the change. This guides acquisition only.
  For an isolated reversal between two rests, three or four consecutive
  moving intervals can trigger twelve training reads per interval and
  further probes around bends. A single moving sample between different
  rests can trigger the same search if the budget also covers a round
  of triples across all 26 subintervals. A smaller budget can support
  six reads per side plus triples across all 14 subintervals. With
  additional intermediate positions, a partial final round prioritizes
  the largest changes.
  When a repeated middle level separates opposite changes, the
  sampler can follow the two edges until an intermediate position
  appears. If two jumps emerge, the sampler
  checks their predicted sides and reports skipped checks in
  `uncheckedStepSidesMs`. A centered pair can receive further rounds
  while the levels remain consistent and each split has room for checks.
  With both options enabled, two unmarked opposite jumps estimated at
  their upper endpoints can also receive triples. If neither center was
  supported on the earlier clock, keep the first new-level reading in
  each narrower bracket. Each fold checks its own support.
  Preserve the returned schedule for replay even when only
  `refineRamps` was enabled.
  A single reversal can trigger gap checks along both legs. If each
  leg looks straight away from the peak, spare capacity can support
  two more passes of training reads, even on a clean reversal.
  Inspect `jumpRefinement` for extra training and validation times.
  On a nearly straight or quiet track without a refinement, the sampler
  can add diagnostic checks alone, targeting one eighth of the mean seed
  interval. This also applies if a line fits the training error bands
  but noisy endpoints tilt the chord. An untouched monotone track can
  receive the same checks when each interior reading agrees with its
  two neighbors' chord within the error budget. This includes smooth
  segmented reversals. Spare reads can also check the interior of
  a single hold between two linear or cubic movements. These checks
  can reveal a return without fitting it. Rounded positions may repeat
  on either track.
  A small reversal within the error budget on both sides can trigger
  the same gap checks after fitting. If positions repeat, the sampler
  looks for the reversal across nonzero changes in the original seeds.
  After these checks, spare reads can probe one more midpoint per
  interval, widest first. These readings only test the existing model.
  Repeats alone establish neither a clock resolution nor a moving leg.
  These diagnostic reads appear in `schedule.holdout` and never affect
  the fit. A monotone cubic within the leg fitting tolerance can also
  receive one pass of separate training triples followed by local bend
  probes. This can reveal a previously hidden excursion and change the
  model or its fold stability. The option can spend
  the entire budget. Set `maxGapMs` for an explicit coverage check.
  An excursion seen only on the holdout can invalidate a stationary
  replay without supplying enough evidence for a new model. A pulse
  entirely between readings remains invisible.
- A keyframe can show either side of a jump. At a transition between a
  plateau and a moving curve, `joinProbes` records the side, requested
  reading and status, or `budget` or `resolution` for a missing reading.
  Each read reserves a separate validation point. A requested time does
  not establish the effective precision of a browser clock.
- After refinement, the sampler spends spare capacity on observations
  beside localized keyframe jumps. `edgeProbes` records each attempt.
  Earlier validation times stay reserved. The extra readings can help
  when a fold withholds the keyframe and its timing hint together.
- For a first jump after a delay, the sampler approaches the boundary
  from rest. Chromium can show different positions at zero progress
  depending on the preceding seek. When the first reading still shows the
  old level, the sampler tries another reading one microsecond later
  if space and budget allow. An isolated final jump needs a measured
  plateau within 0.01 ms of the endpoint. Preserve the request order when
  reproducing a run and check reverse seeks separately.
- One seed between two equal displacements can suggest a short plateau
  beside a repeated level. `plateauProbes` records extra quarter-interval
  checks and any skipped reads. A confirmed repeat can trigger a check of
  the next short level on either side. A new position remains in the fit even
  when it contradicts the proposed plateau. Equal displacements alone
  cannot establish a staircase.
- With no markers, holds or refinements, a single turn can use up to
  ten spare reads to check the intervals on either side of the observed
  extremum. The last pair checks a quarter interval from the extremum
  without changing the order of the earlier checks. Without a calibrated
  source clock, two or more interior
  jumps lacking a grid can each receive a check just before the new
  level. Marker and delay probes remain separate. These extra checks
  never enter training or replace a reserved midpoint.
- Without markers, the sampler can spend up to 16 remaining reads where
  motion starts or stops beside a hold. It extends the neighboring slope
  to the held value and checks the projected time if it falls inside the
  gap. With spare reads, three consecutive moving samples can also
  project a curved approach under constant acceleration. Only measured
  positions enter the holdout. The projection
  neither locates a keyframe nor changes training.
- When a marked final staircase follows a smooth approach, the last
  reading just before the marker can already round to the held value.
  Spare reads can still check both sides of the proposed steps without
  shifting the marker or replacing earlier checks.
- A source marker can locate a staircase without fixing its step times.
  For a complete leg made of steps and holds, spare reads can check
  just before the first observation of a new level when multiple jumps
  lack grid positions. On a supported grid, they can also check both
  sides of interior cuts. Single-leg recordings with at most one seed
  interval per step keep their dedicated grid and tail checks.
  Additional reads follow the earlier measurements and stay out of
  training. The optional `uncheckedStepSidesMs` lists proposed grid
  checks omitted for lack of budget in this final pass. These times are
  absent from the score. An empty list or stable folds cannot establish
  accuracy between samples or agreement across separate acquisitions.
- On an unmarked track, up to two further reads can check a fitted
  window's edges or a steep departure from or return to rest in a
  segmented fit. For a steep edge, three moving positions suggest a
  possible power law. Its projected crossing only chooses a time to
  measure. These reads follow the earlier checks and never enter training.
  `holdBoundaryProbes` lists the proposed times outside the existing
  clock, with the method (`window` or `power`) and status (`measured`,
  `budget` or `resolution`). Only measured positions enter the schedule
  and score. Even stable folds can miss an unchecked boundary.
- `fit.holdout` also checks gaps created during refinement. This combined
  clock is adaptive. A miss anywhere, even inside a jump bracket, makes
  `status` equal to `over-budget`. `within-budget` applies only to the
  sampled positions. Internal `fit.validation` can disagree. Save both
  checks, the training and holdout rows and the schedule. For a benchmark
  use another frozen clock to check the rendered CSS.
- A constant training trace keeps `status: 'no-fit'` even with timing
  hints. If all independent readings also agree exactly, use
  `playback(result.stationary)` when `result.stationary?.status` is
  `constant-samples`. Report it as a rest pose. Any measured change
  yields `variation-observed` with the first different sample instead.
  Movement between observations remains unknown.
- Prefer one complete `steps()` curve when it covers every measured jump
  in a movement. For individually modeled jumps, `segments.jumpBrackets`
  records both observations and an estimate in `(before.ms, after.ms]`.
  A regular grid requires matching displacements and bracket support.
  A single interior jump needs another matching displacement or two
  uninterrupted plateaus bracketing the midpoint of an anchored leg.
  For the midpoint case, each level must span 30% of its half and the
  gap must fit within 1% of a half. A wider interior gap (up to 40% of
  one period) needs at least two other narrow brackets whose period
  constraints predict the last jump within 1% of a period. All jumps
  must fit the same grid. For a delay or held tail, `estimated-step-period`
  requires a matching jump at one end and at least three interior jumps
  supporting the same period. `estimated-step-boundary` marks a midpoint
  inferred from very close readings beside a plateau.
  A matching final jump after three or more supported interior jumps
  can use the endpoint estimate (`estimated-terminal-step`). The last
  plateau must cover at least 30% of a period without a contrary reading.
  The full last gap stays visible. A gap up to 40% of a period can
  extend to 50% when two or more independent brackets constrain the
  final estimate to 0.01 ms. A shorter train can support an endpoint
  when the final level covers 90% of a period with a gap of at most 10%.
  Estimates can move inside a bracket by the clock rounding tolerance
  (16 times machine epsilon times the right timestamp). An
  `estimated-after-keyframe` jump starts just inside the bracket when a
  post-keyframe probe observes a jump. Other unaligned jumps use the first
  new reading. `unresolved-step-time` warns that the exact instant remains
  unknown, including when only a validation fold needs a bracket.
  Preserve validation failures even inside these brackets.

For previously measured tracks pass `keyframeTimesMs` to `fitMotion`, or
use `node bin/ui-clone fit-motion track.json --keyframes frames.json`.
Supply an increasing JSON array of measured training times. An absent
timestamp is an error. `measured-keyframes` identifies segments that used
the hints. A simple single curve can still take precedence.

For continuous motion, a measured interval can contain more than one
leg. When replacing a linear fallback with estimated joins, the fitter
preserves the marked endpoints and checks both peak and RMS error on
the retained samples. Inspect the estimated boundaries and fold results
before relying on an inferred reversal.

At a measured keyframe shared by two calibrated staircases, the net
jump can be smaller than either step. With sustained plateaus and
matching progress, playback can change levels at the marker. A fold
missing that position can use the same estimate when the last old level
is within 0.01 ms of the marker and the first new level is within 40%
of the next period. Each observed plateau must span at least 30% of
its period. The bracket remains unresolved for stability checks.

### A moving object switches to steps with no timing metadata

For an unquantized recording, `fitMotion(samples)` can estimate when a
single straight or cubic movement reached the first plateau. It normally
needs at least nine moving samples and at least three jumps. A repeated final
level may continue to the last reading. Every earlier plateau needs
repeated positions.
Equal jumps can share a regular grid. If jumps vary in size or spacing,
each needs its own measured interval at most 0.01 ms wide. In that case,
the estimated arrival extends the first hold while keeping later cuts
inside their measured intervals.

A cubic with eight moving readings can also qualify between repeated
levels when at least three jumps have individual narrow brackets and
the final level repeats. Each seven-reading refit must predict every
interior reading in turn and the excluded moving endpoint. The fit
retains `sparse-leg` uncertainty. This exception does not apply to
standalone cubics or to probe selection.

If the recording starts at rest, `departureBracket` bounds the estimated
end of the initial hold. The fitter projects the moving section backwards
twice, dropping its first moving observation on the second pass. Both
times must fall between the last resting and first moving observations
and agree within 1% of the estimated movement duration.

Inspect `fit.segments.entryBracket` on a segmented result. `before` and
`after` are real observations. `estimatedMs` projects the movement to the
first plateau. `reducedMs` repeats the projection without the last moving
sample. Both must land inside that gap and agree within 1% of a step period
or, for individual jumps, 1% of the estimated first hold.
Near a flat arrival, the fitter tests the adjacent extremum and rechecks
the fitted curve against the retained samples. Every proposed jump must
also fit its own observed interval in `jumpBrackets`.

The inferred times remain uncertain. Validation retains
`unresolved-step-time` even when the predicted positions are accurate.
For a seekable reference with only one reading on the first level,
`fitSeekableMotion` can use spare capacity to check for another reading
on that level. See `plateauProbes` for the reading or a budget limit.
The original midpoint checks stay reserved for validation.

### Later markers survive but the first plateau has no marker

A delayed cubic can still use the arrival check above when a later
keyframe is measured. The approach must have repeated levels on both
sides, a single end step at the first plateau and at least three jumps
with individual brackets at most 0.01 ms wide. A measured departure
fixes the start of the cubic. Otherwise both backward projections must
agree. A marker inside the movement or at the first plateau prevents
this replacement.

The fitter keeps the jump brackets and step boundaries, rescoring the
whole recording within 0.03 px or the requested budget, whichever is
smaller. A cubic can have a small residual where a linear stop matched
a sample exactly. The fit reports `uncertain-hold-edge` and retains
`entryBracket` and any inferred `departureBracket`. This check uses
only markers retained in the current fit and skips source clocks.

A moving endpoint can differ from the repeated level by a small
nonzero amount. When the projections above fail and a later marker
remains, the fitter can keep a straight connection across that gap
and fit a cubic between measured moving endpoints. This also works
at departure or at both ends. Each connection must be within the leg
tolerance. The movement must be strictly monotone with at least nine
moving readings, an unambiguous cubic fit and controls in the unit
square. A separate refit without each connected moving endpoint must
predict that endpoint within tolerance.

This fallback leaves all jump brackets intact and requires the retained
peak and RMS errors to stay the same or decrease. It adds no inferred
times or positions. The fit keeps `uncertain-hold-edge` because the
actual transition inside a connection remains unknown.

### Plan fresh position readings

Call `planMotionReads(training, { seekable: true, sourceKeyframeTimesMs, reservedTimesMs })`
only on a deterministic source you can seek back and forth. Keep a single
nonempty `subjectKey` and an actual clock `readbackMs` on every training row.
Pass the independent check timestamps in `reservedTimesMs`. Preserve every
original observation and the original fit. Never infer positions from the
check set or shift a recording to make the times align.

- With source markers, request **all** missing positions, even for a flat
  track. Supply up to 129 ordered times within the track, obtained from
  the source independently of the error plot. The default extra read limit
  is eight. Set `maxExtraSamples` before recording to change the limit.
- Without markers, an unstable fit can
  request one midpoint per interval. This path uses 8 to 128 observations
  on an integer millisecond clock with a measured 1 ms resolution. Ties
  round up. The default extra read limit is 127.
- A `blocked` plan emits no reads. Inspect `reason` for a clock collision,
  reserved time, missing identity or insufficient budget. A
  `not-requested` plan cannot rule out an unseen pulse.
- For `requested`, seek and measure each `additionalTimesMs` entry,
  recheck time, identity and gaps, and merge with training in the exact
  order of `fitTimesMs`. Refit with the original source markers and unchanged
  independent checks. Record the additional cost and both outcomes. If any
  position cannot be read, leave the follow-up incomplete. Do not request
  another round automatically.

`explainFit` keeps missing source positions unverified even when the observed
samples agree. A measured contradiction still takes precedence.

From this directory, run the following command on saved sample arrays.

```bash
node cli.mjs --motion --explain --plan-reads train.json --source-keyframes times.json --holdout checks.json
```

The CLI treats `--plan-reads` as confirmation that the clock is seekable.
It returns `readPlan` without controlling the browser or changing the base
exit code. Omit `--source-keyframes` to use the midpoint rule. Keep live
drags and recordings with uncertain clocks out of this workflow.

### When the time is known but the position is missing

Use `--source-keyframes times.json` instead of `--keyframes` when the
animation runtime supplied its clock independently of measured positions.
Keep the original recording and its holdout schedule unchanged.

```bash
node bin/ui-clone fit-motion track.json --source-keyframes times.json
```

In JavaScript, pass `sourceKeyframeTimesMs` to `fitMotion` or
`fitSeekableMotion`. Use up to 129 increasing, distinct millisecond times
inside the recording. Include both ends of a hold. Never derive these
times from withheld positions or an error plot.

- `validation` withholds each position and its marker together as before.
  `sourceTiming.validation` holds out the same positions and keeps the
  independent clock. Report both scores separately. Each compares its
  folds with the selected full model. Neither changes the holdout verdict.
- `sourceTiming.estimates` records the two one-sided predictions and
  their neighboring observations. An estimated join requires agreement
  from both sides and replay within budget. It adds no observation.
  Multiple missing markers in one gap cannot establish a join.
  At either end of a smooth movement, two adjacent readings at the
  same level can support a hold, even across a segment split. The
  moving side must independently predict that level at the missing
  source time. If both positions are missing, a cubic fitted to at
  least eight interior readings must predict both levels before the
  refit uses either one. A partial first step also needs a supported
  step grid.
  The estimate keeps the original jump brackets and prevents a strict
  stability claim.
- `gridTimesMs` lists times used to constrain a supported step period.
  These can also appear in `unresolvedTimesMs`. The clock alone cannot
  say which side of a jump was visible. Inspect each fold's `timing`
  and keep all misses, including ambiguous ones. Quantized recordings
  keep the observed fit without estimating missing positions.

For a staircase with a measured jump at activation, adding the initial
step before flooring progress can change which level is visible. If two
calibrated trains predict the same missing keyframe, a brief intermediate
level may be visible just before the second train starts. A progress cut
can report this estimate as `estimatedJoinPx` on
`[estimatedJoinMs, estimatedMs)`. Its original bracket stays in the report
and the marker stays in `unresolvedTimesMs`. Other easings can agree at
all measured positions and still disagree inside that interval.

### Inspect the clock at an exact jump

For a return shorter than one millisecond, the fitter can recover a
missing edge probe when three measured plateaus agree with two consecutive
source markers. It retains both observed jump brackets. If the measured
clock reproduces the interior marker readings, the fitter can locate the
first representable crossing inside a bracket. These timing estimates
do not establish stability between samples.

When a paused animation lands just below a keyframe offset, the browser
can still be showing the previous level. To check this, use a separate
animation with the **same timing** as the one driving the measured axis.
Use one normal, linear iteration with a nonnegative delay, a positive
duration and distinct offsets including 0 and 1. Individual keyframes
can have different easings. Skip this mode for blended effects, reversed
playback, scroll timelines or clocks that depend on seek order.

```js
import { probeKeyframeClock, fitMotion } from 'motion-fit';

// In the browser, effect is the original KeyframeEffect. Read only timing.
const timing = effect.getTiming();
const keyframes = effect.getKeyframes().map(({ computedOffset }) => ({ computedOffset }));
const timer = document.createElement('div').animate([{ opacity: 0 }, { opacity: 1 }], {
  ...timing, fill: 'both',
});
timer.pause();
try {
  const sourceClock = await probeKeyframeClock({ timing, keyframes }, ms => {
    timer.currentTime = ms;
    return timer.effect.getComputedTiming().progress;
  });
  const fit = fitMotion(samples, { sourceClock });
  console.log(fit.sourceTiming.validation, fit.validation);
} finally {
  timer.cancel();
}
```

Pass the same option to `fitSeekableMotion` or save just the returned
clock as JSON and run `node bin/ui-clone fit-motion track.json --source-clock clock.json`.
Use only one clock option at a time. Progress probes can seek backward
and are additional to the position budget. They never read the target
position. A delayed staircase with one seed per level may also need
an extra approach from rest and a matching diagnostic within `maxSamples`.

For an isolated forward clock, progress must be nondecreasing in
timestamp order. Repeat probes of one timestamp must agree, including
boundary probes that do not appear in the final interval.

For an isolated linear clock, `probeKeyframeClock` also checks whether
progress reaches one before the nominal end. This takes at most 56
extra progress reads, usually one when the clock does not snap early.
An optional `completion` records the last incomplete `beforeMs`, its
`progress` and the adjacent completed `afterMs`. Only an end step with
a measured plateau inside 0.01 ms of the endpoint and no conflicting
training readings can use that instant. A late finish, missing bracket
or older clock leaves the original timing in place. Completion timing
does not prove a jump or exclude an impulse between position readings.
When the endpoint follows a measured plateau, the sampler can spend
up to two spare position reads checking these exact instants. Both
are diagnostics. If only one fits, it checks the completed side first.

With `sourceClock`, the seekable sampler uses spare capacity to measure
short intervals with fewer than 12 interior seeds. It tries 18 evenly
spaced positions per such interval and can check the adjacent side
of a join or endpoint. `supportTimesMs` lists the added positions.
Each extra reading reserves room for a diagnostic. Existing midpoints
stay withheld. Compare on a second fixed clock when changing the sampling
budget, since the adaptive folds may now cover different times.

On the last leg of a calibrated track, an isolated level between
repeated plateaus may lack a second observation. When the neighboring
jumps constrain the same uniform grid, the sampler can check both
sides of the missing boundaries. It uses groups of three to keep the
existing fold assignments. Contradictory readings stay in training.
The whole group must fit alongside all earlier checks.

On a calibrated multi-leg track, a seed close to a jump can be the only
nearby reading on its side. If losing that reading would open a gap
wider than 40% of the measured period, the sampler can use three more
training readings on the sparse plateau and reserve their diagnostics.
Complete groups of three keep existing observations in their original
folds. With remaining capacity, up to three additional checks cover
the near half of the plateau gap independently of fitting.

A continuous approach to the first level of a staircase can also receive
three readings just after the marker, plus independent checks. For a
terminal staircase following such a movement, spare capacity can check
both sides of a complete grid of narrow jump brackets. These checks
stay out of training and leave all existing diagnostics in place.
When there is room for only some checks, the sampler prioritizes
the widest sides of the observed brackets. A wider grid also needs
consistent jump heights. A last level that holds through the endpoint
can also receive checks at its entry. Arithmetic roundoff beside a
bracket need not cancel these checks. No reading or cut moves.
Inspect `unresolvedIntervalsMs` and the actual
diagnostic times even when all folds pass. A single check cannot cover
both sides of every transition.

For a short single interval with a measured staircase ending in a
terminal jump, spare reads can check both sides of each interior
crossing on a consistent grid. These checks can expose early or late
transitions. They neither resolve the value exactly at a discontinuity
nor affect training, the reserved midpoints or fold assignment.

For one source-clock interval with at least 12 interior seeds, equal
displacements can hide a staircase. The sampler checks whether measured
levels support one step per seed interval, up to 64 steps. Without a
repeated level, it requires exact displacements on a regular clock.
When millisecond division misses a level, both ends of a full interval
must support seconds over milliseconds. The normalized positions must
replay exactly, and seconds and period division must agree on the new
level at every nominal cut. This only authorizes a probe. The sampler
keeps that reading even if the position contradicts a plateau. With
room for the full set of probes, it supplements sparse plateaus on both
sides of a cut and independently checks unobserved cut times. Existing
training and diagnostic times stay on their original clocks.

A periodic excursion can also vanish at every midpoint. On apparently
straight or constant tracks, up to 16 spare requests check different
phases between samples. With a calibrated source clock this can happen
after at most one extra training read. Without one, these checks use an
unrefined clock with no pending steps or extra turn checks. If the unrefined track instead has repeated levels
beside at least two changes of at most 2 px, up to 16 unused requests
check quarter points around those changes, prioritizing flat neighbors
on both sides. Extra holdout readings can expose a miss or rule out a
constant pose. They never tune the fit or replace the reserved score.
An unobserved excursion is still possible.

Inspect `sourceTiming.clock` and each fold's `timing.progressCuts` for
the evidence used. A cut can choose the previous level, the next level,
or the onset of positive progress only inside an observed jump bracket.
Keep that bracket unresolved and count any miss. Whole-clip steps can
use a seconds ratio for both fitting and replay (`steps.clock`). Without
a source clock this fallback needs an exact fit to observed plateaus
starting at zero time, an endpoint change and consistent nominal cuts.
Unobserved boundaries may still differ under other clocks. Report
the time-only comparison separately. A progress probe cannot recover
the height of an unseen pulse.

A complete final source interval after a delay or smooth leg can also
end on a held plateau. The segmented fit can replace a linear fallback
with `steps(n, jump-none)` only with full plateau support, exact observed
levels and agreement on each crossing across source and local clocks.
A disagreement even at adjacent representable times retains the fallback.

For a whole-clip step fit, optional `stepClockAmbiguity` lists internal
jumps where clocks agree on every retained level but switch at different
representable times. Each entry gives the one-based jump `index`, the
elapsed interval `[earliestMs, latestMs)` relative to `startMs`, and the
possible position difference `spreadPx`. The comparison covers scaling
elapsed milliseconds before and after division, normalization in seconds
and division by step periods, including adjacent binary64
periods that multiply back to the duration. This is a sensitivity check,
not a measured error. It leaves validation unchanged. An absent entry
cannot rule out other clocks or unobserved movement.

For segmented tracks starting at zero, `sourceTiming.stepClockAmbiguity`
compares source ratios that match every measured marker and the local
ratio of any compact step tween. It requires agreement on the observed
levels throughout the leg. Entries use the same interval convention and
include the zero-based fitted `partIndex`. The spread is the distance
between adjacent observed levels. These warnings leave the playback,
fold scores and strict verdict unchanged.

For an unquantized seven-point leg, a cubic candidate must predict each
of its five interior positions when refitted without that position.
The result remains ambiguous (`sparse-leg`). Standalone `fitCubic`
still requires eight samples.
