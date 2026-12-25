# Diagnose a mismatch without a checkout

Use saved measurements when supplied. For live work use an available browser.
Optional paths below resolve from the full plugin or verified checkout root.
If a helper is absent, keep the measured result and identify the missing check.

## Timing

Pair by viewport, subject, direction and visit. Normalize clock origins and
units before subtracting timestamps. Split input delivery, handler latency,
declared delay, first visible change and duration. Bracket onset between the
last unchanged and first changed sample. If the intervals overlap, do not
claim a precise ordering. Compare position and opacity at the same elapsed
times. Keep the absolute error before any alignment. For the CLI procedure
see `docs/motion-element.md`.

Separate visits, bound changes and reproduce the earliest divergence.
For clock displays, procedural grain and randomized exits, [compare repeated
visits and fixed motion targets](variable-motion.md). Keep raw screenshots,
input latency and document time independent.

## State switches

For carousels and reels, distinguish a stable element ID from the selected
item. Record selection changes separately from the visible layer's rectangle
and transform. A stationary container can hide moving glyphs. Start drag
capture before pointer down, including movement, release and settling.

In an existing Playwright test, import the helper from this skill's
scripts directory. The caller supplies the page and the drag. Register
a separate recording for each visit and keep the complete report.

```js
import { observeStateEvents } from './observe-state-events.mjs';

const trace = await observeStateEvents(page, {
  selector: '#selection', attribute: 'data-active',
  layerSelector: '#moving-card', settleMs: 250,
}, async () => {
  await page.mouse.move(80, 100);
  await page.mouse.down();
  await page.mouse.move(320, 100, { steps: 24 });
  await page.mouse.up();
});
```

Use a unique stable element for each selector. Without `attribute`, the
state comes from trimmed text. Time zero is the start of the pointerdown
listener. Check `processingDelayMs` separately because earlier handlers can
run first. Each observation includes the moving layer rectangle, transform
and readback time. Sampling continues through release and settling.
A `ready` report provides `samples` for comparison. Keep `inconclusive`
reports and their observations separate. Never convert a gap, cancellation,
hidden layer, node replacement or missing drag frame into a matching trace.
The helper cannot rule out occlusion or changes between animation frames.

Run `node "$SCRIPTS_DIR/compare-state-events.mjs" events.json`. Supply three
arrays named `reference`, `repeat` and `candidate`, each containing only
`{ms, state}` records. Measure elapsed milliseconds from the same input in
each visit. Keep every observation and use comparable nonempty labels.
Never shift a delayed first sample to zero or drop a missing reading.

The last prior observation and first new observation bracket each switch.
Inspect individual events and differences even when partial windows make
the overall result inconclusive. Exit 0 means consistent observations,
1 invalid input, 2 observed difference and 3 inconclusive. No exit code
certifies motion between samples or approves a clone.

## Repeated inputs

Freeze an input plan and compare two independent reference visits before
blaming the build. Use the same viewport, state, time grid and input history.
Distinguish a missing pair from variable references. Score stable pairs
separately, list the denominator and retain every missing observation.
For command examples see `docs/motion-repeat.md` and `docs/motion-scroll.md`.

## Hero and visibility

Start before navigation. Mark first paint, font and image readiness, loader
exit, clipping, hidden ancestors and painted content. Compare the first and
return visits separately. A visible class can precede a painted frame. If a
card vanishes, compare its visible intersection, occlusion and pixel content.
Use `docs/motion-entry.md` for entry instrumentation.

## Rendering

Follow one canvas draw group from wheel delivery through the scroll write,
animation callback and submission. Compare the pose at submission with the end
of the tick. A fixed clock can diagnose a frame-order difference. Recheck
both directions under native timing. A live context alone cannot establish
correct content. Full probes are described in `docs/motion-gpu.md`,
`docs/motion-timing.md` and `skills/ui-reverse-engineering/references/gpu-track.md`.

## Timelines and recordings

Separate pinned movement from native page displacement. Record timeline
progress, nested child offsets, repeats, reversal and scrub lag after input
stops. For recordings retain frame timestamps, scale and tracking gaps.
Compare positions and velocities on each leg. Mark inferred curves as estimates.
Run `node "$SCRIPTS_DIR/motion-fit/cli.mjs" --motion video.json` on a
tracked report or an array of measured `{ms, px}` positions. The checkout
equivalent is `node bin/ui-clone fit-motion video.json`. Select `--axis x` or `--axis y` for XY. Inspect `validation`
and report unstable estimates with their worst timestamp. Use the neighboring
times in `validation.worst` to target a denser recording. A low pooled
error can conceal a miss when most samples sit at the endpoints. Keep motion
diagnostics separate from acceptance. If reserved in-between frames are
available on the same clock, use `--holdout between.json` to check them.
When a sampling plan exists, add `--schedule times.json` and confirm
`holdout.scheduleChecked`. An interval can contain several planned frames.
Never substitute interpolated answers. See `docs/compare-website-animations.md`
and `docs/motion.md` for full examples.

For `independent-leg-easing`, inspect the estimated joins in
`segments.parts`. If validation flags `estimated-boundaries-vary`, recapture
the gap on both sides of each suspect join. An overshoot can occur before
the next keyframe.

For a seekable reference, use `fitSeekableMotion` to reserve midpoints and
measure possible jumps. Report fixed and adaptive errors separately.
Inspect `joinProbes`, `plateauProbes` and `edgeProbes` for missing observations. Keep
the seek order when reproducing delayed steps. Apply `jumpToPx` at the
next part's start. Check rendered positions before, at and after each
suspect offset. Report `constant-samples` separately from motion fits.
Check `fit.validation.prediction` separately from model stability. Report
`overBudgetInsideBracket` as part of the total misses. A jump can fit all
observed positions while its exact time remains unresolved.
When `segments.entryBracket` is present, compare the two arrival estimates
with the original gap. For an over-budget holdout, report both counts in
`holdout.misses`. Probe inside the jump intervals for timing errors and
check the rest of the path separately. Every miss still counts.

### Input-driven motion

Arm [observeInputFrames](../scripts/motion-fit/guide/input.md#reconstruct-input-driven-decay)
before the gesture. Record the last display tick before dispatch, the
native event, its input position and consecutive display ticks. Check the
target and input parameters. Bind a connected element before dispatch.
Recheck its identity and visibility on a new visit. Save `error.partial`
in the page on interruption. A missing clock, replaced node or second
input leaves an incomplete run. Never score its prefix as a full track.
For nested scrolling record each ancestor from the hit target outward
and the document. Report which offsets changed. Score controller timing
separately from how layers respond at measured offsets.

For fixed per-frame updates, use recorded update numbers. For elapsed
decay, extract the interval and delta cap from the source. Carry full
precision through successive inputs. Use `projectFrameDecay` to predict
from input state alone. Rebuild on an independent element, compare every
tick and report live delivery latency separately. A replay on the original
clock leaves independent runtime timing unverified.

### Controlled wheel trials

Declare roles, pointer, delta and elapsed frame times before capture. On
each leg bind again with [bindScrollSubjects](../scripts/scroll-subjects.mjs)
or pass `subjects: [{role, selector, identity}]` to `recordWheel` below.
Learn the identity on a separate visit. Keep changed fields, hidden
subjects and partial reads. A changed blob URL needs independent media
evidence. Never substitute a nearby element. Keep identity snapshots
local as they may contain full asset URLs. A recycled card can retain its
node while changing its label or selected image. Report the first lost
frame and keep unaffected subjects. If a target is visible only on the
way down, verify that direction with `fitScrollLeg` on two separate visits
before forecasting a third. Keep the missing return in the plan.

Use [the controlled scorer](../scripts/motion-fit/guide/input.md#compare-a-controlled-wheel-trial)
only when event, input and previous display clocks coincide. Pass
`{ plan, captures }` with two to eight original visits to
[check repeatability](../scripts/motion-fit/guide/input.md#check-repeatability-before-tuning).
Keep incompatible frames in the score. Compare the implementation on the
same schedule. Use `joint` for agreement on geometry and document scroll.
Inspect frame zero, scroll drift and the onset
after subtracting document travel. A matching residual with a wrong
start still fails layout. If the browser delivers native asynchronous
events, use the input-driven procedure above and preserve the actual clocks.

When the same offset produces alternating positions, check whether a
scroll event arrives **after** the frame callback. On a fresh isolated
Playwright page with its clock paused and pointer already positioned,
use [recordScrollPhases](../scripts/scroll-phases.mjs). Set the lead-in,
elapsed grid, identities and host wait before testing.

```js
const options = { plan, subjects, leadMs: 352, holdMs: 56 };
const capture = await recordScrollPhases(page, options);
const phases = inspectScrollPhases({ plan, capture, holdMs: options.holdMs });
```

Import `inspectScrollPhases` from [motion-fit](../scripts/motion-fit/index.js).
Run a separate control with `paired: false` and a second fixed wait
on another visit. Native CSS transitions can advance while JavaScript
time is paused. Inspect the [ordering evidence](../scripts/motion-fit/guide/input.md#inspect-movement-within-a-tick)
and keep the callback score even when the second observation looks better.

To test an event-driven response, [replay the delivery order](../scripts/motion-fit/guide/input.md#replay-a-known-driver)
with a separately forecast scroll path. For a CSS transition or scroll
timeline, run another probe with `effectClocks: true`. This opt-in read
can flush style. Check the effect identity, clock unit and active duration
before using any fraction. Report a conditional replay separately from a
forecast, a clone comparison and an image diff.

If a CSS transition differs across visits, first compare two independent
loads of the reference. On a disposable page, isolate the transition and
advance its local time from the same input timestamp on both sides.
Preserve each side's own duration, delay and easing. In the repository CLI,
`--driver input-audit --control-css` does this for supported document
animations. Use a separate output directory. A scroll timeline needs its
own position driver. Check that a deliberately wrong duration still fails
and keep all native observations. Matching under a controlled clock only
narrows the source of variation.

### Inspect an isolated document scroller

For a supported vertical Lenis scroller on a fresh Chromium page, use
[the optional controller probe](../scripts/scroll-controller.mjs) from the
skill root. It requires a unique matching native listener. By default only
an exposed instance is eligible. Enable `inspectModule: true` only on an
isolated public test page where inspecting the scroll listener's class is
appropriate. It can query instances and invoke the configured easing.
Keep module inspection off on authenticated or sensitive pages.

```js
import { connectScrollController } from './scripts/scroll-controller.mjs';
import { installFrameClock, projectFrameClock } from './scripts/scroll-clock.mjs';
import { projectWheelScroll } from './scripts/motion-fit/index.js';

await installFrameClock(page);
await page.goto(url);
const probe = await connectScrollController(page);
try {
  const ready = await probe.waitForReady(5000);
  // Record ready.waitMs separately. Bind subjects before the input.
  const capture = await probe.recordWheel(720, { frameClock: true });
  const { trace, initial } = capture;
  const conditional = projectWheelScroll(trace.frames.map(f => f.px.controllerMs), {
    ...initial, previousMs: trace.input.px.controllerMs, deltaY: trace.action.deltaY,
  }, probe.rule);
  // Save capture even if the independent projection refuses the clock.
  const independent = projectFrameClock(capture, probe.rule);
  // Render each set of positions separately before comparing with documentPx.
} finally {
  await probe.close();
  await page.close();
}
```

This optional observer runs for the life of the isolated document. It leaves
browser APIs intact. It adds three readings per frame to the 64-reading
limit, leaving 59 for custom subjects. It identifies display time or integer
wall time from 24 pre-input ticks. Keep both display updates when two
consecutive post-input reads share one integer millisecond and their
monotonic read times independently confirm a gap below 1 ms. Report
`independent.repeatedWallFrames` (one-based). A repeated anchor, a run of
three equal ticks or missing corroboration still fails. Keep unresolved
clocks, timestamp gaps and incomplete schedules as failures. Never switch to
the engine clock to rescue a score. Record fixed-delay controls separately.
The independent projection still uses the reference browser's schedule,
pre-input state and rule. Check delivery on the rebuilt page separately.

Use the optional preflight before selecting visible subjects on pages with
intro locks. It checks the controller clock, available range and stopped
state without sending input. A timed-out preflight is a coverage gap. Keep
the fixed-delay run separate. Preflight does not certify visibility.

Check the rule again on the repeat visit. Save failed captures. For unsupported
controllers, retain the ordinary input observation and report the missing clock.
Always compare the display clock separately. A replay supplied with the live
engine clock is conditional. Use [layer calibration](../scripts/motion-fit/guide/input.md#check-scroll-position-and-layer-geometry-separately)
to isolate changes in cards, pinned headers and other moving subjects.

For abrupt starts or reversals, inspect the native event handler. Record
the distance from its last trigger, strict vs inclusive comparisons and
whether another event overwrites a running tween. For verified strict
thresholds, [replay the event history](../scripts/motion-fit/guide/input.md#replay-a-retriggered-transition).
Keep the original first tick even when the transition starts late.
For numeric scrub, [project each ancestor timeline](../scripts/motion-fit/guide/input.md#project-a-scrubbed-layer)
and keep the animation running to its endpoint after the scroll target stops changing.

### Bounded replay

For a paused source, repeat seeks to check that time, subject and position
agree. Use [`check-motion.mjs`](../scripts/motion-fit/README.md)
to investigate short excursions or jumps. Reserve independent checks and
set the read budget before measuring. Keep the original fit, all missed
positions, the largest unsampled interval and any unobserved source times.
Check fractional display times as well as whole milliseconds. Recheck the
implementation at the same times. Replay is diagnostic only.

If runtime keyframe times were recorded independently of position, use
`fit-motion --source-keyframes times.json`. Keep `sourceTiming.validation`
separate from `validation`. Inspect `unresolvedTimesMs` before attributing
a miss to the implementation. Never infer the clock from withheld positions.
When an isolated forward animation has an independent progress recording,
use `fit-motion --source-clock clock.json`. Keep the time-only result,
inspect each fold's `timing.progressCuts`, and count misses at exact jumps.

When a jump hides between frames and both targets can be paused and sought
on a shared clock, use the checkout's `probeMotion` example in
`docs/compare-website-animations.md`. Include relevant ancestor keyframe
times. Preserve every planned observation. Report extra probes separately
and keep `no-miss-observed` scoped to the sampled positions.

For an unmeasurable input audit, check `afterFailure` on the failed arm in
`capture.json`. It records one later observation. Confirm any suspected
blocker against the trace before changing timing or application behavior.

## Layout and repairs

Compare the first differing ancestor before changing its descendants. For
captured markup inspect hidden sibling counts and structural selectors on
two visits. Only a verified checkout provides the automated repair in
`scripts/extract/captured-layout.mjs`. Preserve the original, change one
constraint, then check the failing width and previously matching controls.
Keep predictions separate from reruns. See `docs/motion-repair.md`.

## Scope and handoff

For missing evidence, request the affected state with its viewport, input,
selector and clock. Hand off fixes with the first measured divergence, saved
reproduction and a control. Optional peer skills are `skills/ui-capture/SKILL.md`
and `skills/ui-reverse-engineering/SKILL.md`. For whole-page acceptance use
`skills/ui-reverse-engineering/references/final-qa.md` in the full installation.
A bounded diagnosis leaves untested states open.
