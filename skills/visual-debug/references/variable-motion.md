# Compare variable motion

Use two independent reference visits and a separate implementation visit.
First check viewport, locale, timezone, visibility, entry action, user
preferences and subject identity. Record the plan before collecting evidence.
Keep the full-screen AE, SSIM, input latency and any timing holds. These
diagnostics do not alter acceptance. A good match here covers only the
declared properties and observation window.

## Compare a moving property

Use an existing browser trace or collect one scalar per animation frame.
Record elapsed page time in `ms`. For an input-driven animation, record
`inputMs` from the trusted event on that same clock. For an actual clock
display, also record `wallMs` from the epoch at each sample. Separate
controlled dates from native time. If visits have no common wall-time
coverage, report the gap. Do not shift dates to make them overlap.

Run the following inside an ES module beside the skill's scripts. The numbers
are examples for a translation measured in CSS pixels. Declare limits in the
units of the subject and the acquisition budget.

```js
import {compareTimedMotion, inspectExit, planTimingReads} from './timed-motion.mjs'

// Each recording has its own id, inputMs and frames of {ms, value}.
const track = ({id, inputEvent, inputMs, frames, width, height}) => ({
  id, inputEvent, inputMs, frames, width, height, subjectKey: 'card-x', unit: 'px'
})
const visits = {ref: track(first), repeat: track(second), impl: track(candidate)}
const plan = {
  clock: 'input', inputEvent: 'pointerdown',
  targetsMs: [0, 100, 200, 300], maxGapMs: 40,
  limits: {position: 1, speed: 12, path: 2}
}
const motion = compareTimedMotion(visits, plan)
```

Use the actual event label and raw timestamp for each visit. Check the
signed `firstFrameOffsetMs`. Moving the origin to the first visible change
hides input latency. A declared event must match on every visit. Missing
or mislabeled clock evidence cannot be recovered from the trajectory.

Preserve missing or replaced subjects as `value: null`. Mark a failed visit
`incomplete: true`. Use `clock: 'wall'` with absolute epoch targets and an
explicit `wallDriftMs` allowance for clock precision. Set `period: 360` for
angles in degrees only when motion between samples is less than half a turn.
Half-turn steps have ambiguous direction. Faster aliasing can remain invisible.

The report shows the measured brackets around each target. It interpolates
only between adjacent observations within budget. Position is sampled at each
target. Speed is signed displacement per second over each interval. Path is
total observed travel including reversals inside the interval. Inspect the
three pairwise error lists, their planned and observed counts, and stationary
visits. Null errors are unknown. A variable reference cannot establish
equivalence. No nearest-frame search or reference-derived tolerance is used.

For every pair, check `interior` even when all scheduled errors are zero.
The bundled Matchakit comparator also checks the position limit at each
distinct frame time strictly inside valid intervals. Opposite excursions
can share endpoints, average speed and total travel. Use `worst.ms` and its
left and right brackets to locate the discrepancy. Equal bracket endpoints
identify a direct reading. Check `bothObserved`, `leftInterpolated`,
`rightInterpolated` and `skippedIntervals`. An empty interior has no measured
maximum. Mark a known break with `gapBefore: true` on the next frame.
Uneven sampling of curved or stepped motion can produce interpolation
error. Collect closer observations before attributing it to the implementation.

Check `positionEvidence.direct` and `positionEvidence.interpolated` separately
for each pair. Each group counts scheduled and intermediate positions once.
Compare their maxima, exceedances and earliest worst times. A null maximum
means that group has no evidence. Do not attribute an interpolated miss to
a confirmed implementation defect without closer readings.

## Plan another observation

When interpolation may explain a discrepancy, run the following on the
training visits. Reserve validation times before capture and keep their
measurements out of planning input. An overlap throws before values are read.

```js
const advice = planTimingReads(visits, plan, {
  maxExtraTimes: 8, reservedTimesMs: [175, 275], reservedMarginMs: 1
})
```

Keep `advice.report` unchanged. For each request, inspect `ms`, `excess` and
`evidence` to find which side needs a direct reading and its current bracket.
Priority goes to larger excesses. A zero excess indicates sparse coverage.
Under a tight budget the planner spreads these extra readings across the
window, using existing timestamps only.
A direct position breach suppresses advice for that pair and interval.
Check `truncated` and `sparseIntervals` even if the list is empty.

If the clock is reproducible, measure all three visits afresh at the
original targets plus the requested times. Preserve actual readbacks and
any missed requests. Compare with the original plan and report separately.
Never relabel a nearby frame or adjust the thresholds to clear the original
result. The frame-gap check uses the whole raw clock. Keep explicit breaks.

## Check a randomized exit

Confirm which objects should leave permanently during the window. Use stable
element IDs across the exit. A reused label can represent both an incoming
and an outgoing node. Track node identity separately and check that a
replacement has not recreated a retired logical object.

```js
const exit = inspectExit(frames, {
  ids: ['card-a', 'card-b'], fromMs: 500, toMs: 1200, maxGapMs: 40
})
```

Each frame supplies `{ms, present}` with the IDs observed at that instant.
Run this for every visit. Compare `reentered`, `remaining`, `missing` and
`issues`. The order may change freely. All declared members must be present
at the start and gone by the end. A sampled one-way exit cannot rule out
events between observations.

For a randomized stagger that spans a cycle boundary, preserve the outgoing
cycle's order until all of its elements have left. Test the rollover with
independent random draws.

## Check a grain layer

Use only for a confirmed opaque grayscale texture. In the full checkout,
`measureGrain(canvas)` in `scripts/extract/canvas2d-rebuild.mjs` reports
the backing size, colored and translucent counts, levels, mean, variance
and mean absolute differences between horizontal and vertical neighbors.
Collect these on a separate diagnostic visit because pixel reads can stall
rendering. Keep unreadable surfaces unresolved.

```js
import {compareGrain} from './grain-diagnostics.mjs'

const grain = compareGrain({ref, repeat, impl}, {
  mean: 1, variance: 100, levels: 0, horizontalDelta: 1, verticalDelta: 1
})
```

These are absolute tolerances on 8-bit statistics. Identical statistics
can hide a frozen, translated or reflected bitmap. Also check opacity,
blend mode, coverage and change cadence. For a stepped CSS translation,
track the cumulative number of observed transform changes as a separate
scalar. Compare the transform values too when the source defines a fixed
sequence. The statistics alone cannot establish randomness or pixel identity.
