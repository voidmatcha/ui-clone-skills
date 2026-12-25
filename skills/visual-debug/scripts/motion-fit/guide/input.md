# Measure motion that follows input

[Back to the short guide](../README.md). `node cli.mjs` runs in the folder of `cli.mjs`,
`node bin/ui-clone` in the root of a ui-clone-skills checkout.

### Reconstruct input-driven decay

Keep the clock used by the controller. A fixed fraction per animation
callback and an elapsed-time decay can look identical at 60 Hz, yet
diverge when frames stall. Check the source update rule before replay.

Arm the probe in the page before sending one trusted wheel or pointer
action. The reader must find the same connected node for each key on
every callback. Keep the input observation separate from the numbered
frames. Check the action payload and its target against your test plan.
`targetKeys` lists exact node matches and can be empty for child targets.

```js
import { observeInputFrames, projectFrameDecay } from './index.js';

const node = document.querySelector('#scroller');
if (!node) throw Error('Missing scroller');
const pending = observeInputFrames('wheel', () => {
  return [{ key: 'scroll', node, value: node.scrollTop }];
}, 60);
// Send the planned wheel event from outside the page.
const run = await pending;
if (run.previousRafMs === null) throw Error('Missing pre-input display tick');
const predicted = projectFrameDecay(run.frames.map(r => r.rafMs), {
  startPx: run.input.px.scroll,
  targetPx: knownDestinationPx,
  fraction: 0.1,
  clock: { previousRafMs: run.previousRafMs, intervalMs: 16.667, maxDeltaMs: 50 },
  snapPx: 0.25,
});
```

Bind the intended node before arming. Inserting a sibling can change a
positional selector while the original node is still connected. On a new
visit, verify the target again using stable identity and visible content.
A detached node, timeout, invalid reading or second trusted input of the
armed type rejects the run. Save `error.partial` inside the page before
crossing the browser boundary. It contains the input when available,
the expected count and complete rows only. Keep this incomplete record
out of fitting and acceptance. Use a continuous recorder for gestures
that require multiple events.

Carry the unrounded position from one input to the next. Include every
tick in the gap between actions. If the initial state is unknown, repeat
with a documented setup action and verify that the initial pose settles.
Keep the original arbitrary-start result alongside that controlled test.
When several layers share a position and known scale factors, intersect
their rounding intervals before estimating an initial position. If the
intervals disagree, revisit the shared-state assumption.

The constants are examples. Establish the destination from the input,
bounds and prior state. Use `clock: 'per-frame'` only for an update rule
that advances once per observed callback. A pending target, a second
input or a missing update requires a separate investigation. Keep state
unrounded until the renderer writes it. Test the reconstructed element
on every recorded tick. Also measure input latency and wall-clock replay
independently. Display timestamps can precede the native input callback
within a tick. Never substitute the end of a layout read for a display tick.

For a single monotone decay with recorded update numbers, call
`fitFrameDecay(training)` on 8–256 observations with `frame`, `ms`, `px`
and one stable `subjectKey`. Preserve original frame numbers when splitting
the data. A candidate estimates retention and destination, and predicts
only integer updates inside the observed range with `sampleFrame(frame)`.
It requires six levels, at least 1 px displacement and at most 0.05 px
error on training and omitted interior observations. Confirm with withheld
frames. Report absent identity and clock evidence. No helper certifies
clone fidelity or creates measurements for missing frames.

### Check scroll position and layer geometry separately

`projectWheelScroll(timesMs, state, rule)` accepts the unrounded starting
position, previous destination, limit, pixel delta and previous clock reading.
Use the same clock for every tick. A repeated timestamp holds the position.
Supply a positive wheel multiplier, a target rounding flag and either the
elapsed-time decay coefficient (`lerp`, per 1/60 second) or a duration in
milliseconds and uniformly spaced easing samples. For duration curves, use
the one-sided limits at both ends. Dense exponential tables are evaluated
analytically only when every sample agrees. Other tables use linear
interpolation. Verify rounding by writing the result to a separate scroller.

For a stable subject, train `fitScrollLayer(down, up)` on two ordered arrays
of `{ scrollPx, box: [x, y, width, height] }` including the pre-input row.
Test on a separate visit. Call `projectScrollLayer(model, 'down', offsetsPx)`
with the initial offset first. A missing prediction (`null`) stays a gap.
The model checks fixed and ordinary document movement across both directions.
Other responses use directional curves, with a one-tick delay only when
supported by calibration folds. Keep scrolling, timing and geometry errors
separate. Measured offsets test the layer alone. Predicted offsets test both
steps. Neither establishes complete visual equivalence.

The browser probe also accepts an optional fifth argument, an abort signal.
Aborting rejects the capture and preserves completed reads in `error.partial`.

### Compare a controlled wheel trial

Run `node cli.mjs --scroll-layers trial.json` or call
`compareScrollLayers({ plan, reference, candidate })`. Declare one
vertical wheel input and all intended roles before opening either page.

```js
const plan = {
  roles: ['card', 'nav'], clientX: 400, clientY: 300, deltaY: 600,
  timesMs: Array.from({ length: 60 }, (_, i) => (i + 1) * 16),
};
const report = compareScrollLayers({ plan, reference, candidate });
```

- Each capture supplies `{ trace, subjects }`. On a new leg use a fresh
  binding from the skill's `scroll-subjects.mjs`. Include `documentPx`
  in the wheel reader and `role.x`, `role.y`, `role.width`, `role.height`
  for each bound subject. Preserve refused roles. Two recordings need
  matching unique, initially visible selectors and identity fields.
  A missing recording can be supplied as `null`. The controller records the
  first lost frame when a node is replaced or its identity changes. The
  lost role stays unmeasured even if the node returns. Other roles continue.
  When building a reader directly, use `binding.readAvailable()` with the
  document scroll reading to isolate losses. The default `binding.read()`
  aborts on loss. Text changes, including live counters, require a stable
  target to track. Select it before recording. Text over 4096 characters
  cannot establish identity.
- For an independent forecast, set `candidate` to
  `{ kind: 'projection', timesMs, offsetsPx, boxes: { card, nav } }`.
  Each track and the offsets contain **61 entries** for this example.
  Index zero is the initial value. Keep unavailable values as `null`.
  Never copy a missing starting position from the reference. The
  projection tests geometry at scheduled ticks and has no live input clock.
- The elapsed grid excludes the input. Controlled captures require the
  previous display tick, event, input and initial read to coincide. Each
  one-based display tick and read must match its scheduled elapsed time.
  Pin an optional `plan.inputMs` to require a specific input time. A read
  ending outside its tick or a gap in the clock remains unmeasured.
- Report `coverage` over all roles. `absolute` counts measured passes,
  measured failures and gaps. `groups` uses the reference alone. A moving
  box with a constant document position is `scroll-only`. Other moving
  boxes are `additional`. Static viewport boxes count separately.
- Use `joint`, `jointGroups` and each row's `jointStatus` for agreement on
  both geometry and document scroll. A matching stationary heading can
  still fail the joint test when the document scrolls the wrong distance.
  A stationary reference document leaves the joint result unmeasured.
- Each row keeps the initial error, all failed and missing indices,
  post-input comparison, change from the initial box (`relative`) and that
  change with each side's own vertical scroll added back (`residual`).
  Onsets are first threshold crossings in elapsed milliseconds. A null
  onset means no crossing or a missing track. Absolute scoring keeps all
  four axes and every frame, including the initial box, within 0.5 CSS px.
- Exit 0 means measured geometry and scroll agree. Exit 1 denotes invalid
  input, 2 incomplete evidence or an unexercised scroller, 3 a measured
  mismatch. Check failed frames even on exit 2. Visual evidence still needs
  a separate image comparison. All results have `acceptanceEligible: false`.

### Check repeatability before tuning

Pass `{ plan, captures: [first, second, third] }` to the same CLI or call
`compareScrollRepeats({ plan, captures })`. Keep two to eight separate
visits on the same controlled clock. Keep failed visits as `null`. The
check compares every pair at the original timestamps. Record visit origins
separately because identical input files cannot prove independent visits.

When every visit has the exact same scroll trajectory and the role is
measured throughout, `minimumWorstErrorPx` is half the widest range at a
single tick and axis. No common prediction can do better on all visits.
`incompatibleFrames` lists ticks where that bound exceeds 0.5 CSS px. A
pair can disagree by 0.8 px and still admit one prediction within 0.4 px
of both. A null bound means the evidence cannot support that calculation.
Keep all failures in the original comparison.

### Inspect movement within a tick

`inspectScrollPhases({ plan, capture, holdMs })` accepts an observed
`ScrollPhaseCapture` from a controlled clock. Record each callback and
one follow-up read after a fixed host wait, before advancing the clock.
Keep the actual host waits in `capture.wall`. A shortfall greater than
2 ms or half the planned wait (whichever is smaller) invalidates the
schedule. Report overruns separately. The document scroll and virtual
timestamp must match exactly at each pair.

`changedFrames` lists shifts over 0.5 CSS px on any box axis.
`changedWithScroll` is the subset with a trusted scroll event between
reads. This establishes order only. A missing subject, incomplete pair
or inconsistent event sequence leaves the diagnostic unmeasured. Score
the original callback with `compareScrollLayers` independently. Never
choose a reading, wait duration or frame based on its error.

### Replay a known driver

If source evidence shows a scroll event handler updates a transform,
distinguish the current document position from the last position that
the handler received. Use the input clock and log from one controlled
visit with an **independently projected** offset path including its
initial value. Check identity, the scroll path and clock alignment first.

```js
const { marks, events, follow, paired } = capture;
const delivery = replayScrollDelivery({
  inputMs: capture.trace.inputMs, timesMs: plan.timesMs, offsetsPx,
  paired, marks, events, follow,
});
```

`callback` and `follow` contain the forecast offset at the last delivered
event for every read, starting with the initial offset. Before any event,
this assumes the handler was settled at that offset. A missing log, no
events, or a record off the grid leaves the replay unmeasured. Check a
stale or shuffled event schedule as a negative control. An event order
observed during evaluation makes this a conditional replay. It cannot
replace a prospective prediction or repair a failed callback.

For a normal single-iteration effect, `readEffectClock(animation)`
returns the local time, delay and duration in the same unit. The returned
`fraction` is the clamped fraction of that duration before easing. For
example, 20% local time over a 25% active duration with zero delay gives
0.8. Keep the raw unit. Do not treat a percentage as milliseconds or
assume the active range spans the full timeline. A missing clock, mixed
units, nonzero end delay or inactive unfilled interval is unmeasured.
The optional phase recorder exposes `effects` at each read and observed
`transitionEnds`. An absent effect alone cannot confirm a transition end.

### Diagnose a direction change

If the target is visible in only one direction, use
`fitScrollLeg('down', training, confirmation)` or the corresponding
`'up'` call. Supply two independent visits in the same direction with
matching identities. Both must cover at least 16 samples and eight distinct
monotone offsets. Inspect `calibration` for the fit to every training
frame and `validation` for the confirmation visit. If either is incomplete
or exceeds 0.5 CSS px on any coordinate, the model is null.
Project the verified model on a third visit in the same direction only.
Keep the reverse leg unmeasured and any out-of-range boxes as gaps.

Use `fitScrollLayer(down, up, { validation: { down: checkDown, up: checkUp } })`
with a separate round trip on the same subject. The default stays
directional. Shared knots require conflict-free calibration and complete
coverage of a monotone validation visit in both directions. The shared
curve must fix a directional failure and pass every validation sample.
`model.reversible` records that comparison. Score on a third visit.
Check `sensitivity.maxCalibrationSpreadPx` on both directions for
conflicting training positions. A validation pass alone can hide
observations that fall on opposite sides of their mean.
When a validation visit is supplied, inspect `model.validation` for every
model, including fixed and document-relative layers. Compare initial
layout error with relative error on each direction. A constant return
offset warrants observing the settling interval. A passing check requires
full coverage, at least 16 observations and eight distinct monotone offsets
per direction. A measured contradiction remains a failure.

Inspect `projectScrollLayer(...).sensitivity`. A large `maxLagEffectPx`
means callback order can affect geometry. A null value means the lag
comparison was unavailable. Do not choose the better lag per frame. If
`maxCalibrationSpreadPx` exceeds 1 CSS px, a single prediction for that
offset cannot match every recorded box within 0.5 CSS px.

For an experimental time-dependent fit, use `fitScrollInertia(trials)`.
Supply 3–16 round trips covering at least three distinct distances, with
one stable subject, identical cadence and monotone legs. Each trial has
`down` and `up` arrays of 16–257 rows `{ ms, scrollPx, box }` from ms 0.
Supply `returnHistory` on every trial to carry inertia through the pause.
It contains timed offsets from the first input through the return input,
including the exact downward prefix. Keep predicted and measured histories
separate. Without history the model assumes a settled start on each leg.

Call `projectScrollInertia(model, rows)` on a fresh downward input using
only timed offsets. With history enabled use
`projectScrollInertia(model, upRows, { history })` for the return. Keep
unsupported boxes as gaps. The fit searches decay and delay while holding
out complete distance groups. Repeated distances stay together. The
validation counts describe model selection, including unavailable samples.
`validation.folds` lists each held distance and the training range. Use
`unsupportedRanges` to plan more calibration coverage and `peakMiss` to
inspect a measured error. These folds are development evidence.
An insufficient result needs more evidence. Never replace a failed
directional forecast with a better-looking fit after seeing the test run.

### Replay a retriggered transition

Use `projectScrollTween` when the source compares absolute distance to a
strict threshold and delivers a scroll write before the next display tick.
Start from rest. Supply one monotone leg of consecutive post-input updates.
Use measured offsets for diagnosis and independently projected offsets
for a combined check. Preserve the first sample, including a stationary one.

```js
const leg = projectScrollTween(
  frames.map(({ ms, scrollPx }) => ({ ms, scrollPx })),
  { scrollPx: 0, startPx: 0 },
  { thresholdPx: 24, repeat: true, targetPx: -80, durationMs: 450, ease: 'power3.out' }
);
```

The previous tween advances to the delivery tick before a replacement
reads its origin. The replacement starts at the triggering write's time.
`triggerIndices` counts writes from zero. With `repeat: true`, carry
`lastTriggerPx` across settled legs, even after reversal. With `repeat: false`,
the first crossing starts the tween. Supply `restartAtPx` only for an observed
second trigger on descent to or below a boundary. Use `linear`, a power
easing or four CSS cubic coordinates. Verify the event ordering, timing,
endpoints and resulting geometry on a new visit. Unknown previous motion,
incomplete schedules and an unsettled return need separate evidence.

### Project a scrubbed layer

For a numeric scrub that chases scroll progress, use a separate projection
for each ancestor transform. Start with the settled pre-input scroll offset.

```js
const scale = projectScrollScrub(frames, initialScrollPx, {
  startPx: 320, endPx: 800, durationMs: 150, ease: 'expo.out'
});
```

Each frame contains only `ms` and `scrollPx`. Evaluate the existing timeline
first, then retarget it if the clamped goal changed. Preserve reversals and
the settling tail beyond the trigger range. This Expo variant evaluates
`1 - 2 ** (-10 * t) * (1 - t) - (1 - t) ** 6 * t`. Verify the actual
function in the bundle before selecting it. Apply each normalized result
to its declared property range and transform origin in the correct order.
An initially moving timeline or a different update order needs its own model.

### Keep subject changes separate

A carousel can replace its title and move the text box in a single frame.
When the recording identifies the item, pass the same nonempty string
`subjectKey` on every sample of that item, including the holdout. The track
reader and seekable sampler reject changes and gaps in these keys, even if
the positions coincide. Retain each switch as an event and fit only
contiguous observations of one subject. Use an opaque item ID or state ID
that stays constant during its movement.

```js
const samples = frames.map(({ elapsedMs, left, itemId }) => ({
  ms: elapsedMs, px: left, subjectKey: itemId,
}));
```

If all keys are omitted, positions alone cannot verify subject continuity.
Separate recordings may use different IDs. The key does not select a curve.
