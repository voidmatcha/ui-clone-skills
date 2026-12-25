# Use the models and results in code

[Back to the short guide](../README.md). `node cli.mjs` runs in the folder of `cli.mjs`,
`node bin/ui-clone` in the root of a ui-clone-skills checkout.

For different frame cadences, import `compareTimedMotion`, `planTimingReads` and `inspectExit`
from `./timing.js`. See the visual-debug guide `references/variable-motion.md`
for input and wall clocks, interpolation limits and exit observations.

## Fit independent recordings in a batch

Run `node bin/ui-clone fit-motion --batch 4 jobs.json` or
`motion-fit --motion --batch 4 jobs.json`. Use `-` for stdin.
Choose 1 for serial execution or 2–4 workers for large batches. A single
job always runs on the calling thread. Worker startup and copying can
outweigh the savings on short recordings.

Supply a nonempty JSON array. Each job has its own `input` and optional
`options`, the same arguments as `fitMotion`. Put any holdout, schedule or
source clock inside that job's options. Set `motion` to false to use
`analyzeTrack` with only `axis` and `maxErrorPx`. The standalone CLI defaults
to scalar analysis when invoked without `--motion`.

```json
[
  {"input":[{"ms":0,"px":0},{"ms":20,"px":10},{"ms":40,"px":20}]},
  {"input":[{"ms":0,"px":7},{"ms":40,"px":7}],"motion":false}
]
```

The output array preserves input order. Each entry contains `exitCode`
and either `result` or `error`. A malformed job does not hide later results.
The process reports the first applicable category in priority order
of invalid input (1), no suggestion (2), unsuccessful holdout (3), and
success (0). A malformed batch or failed worker aborts with code 1.

## Replay a measured track

```js
import { fitMotion, playback, samplePlayback } from 'motion-fit';

const samples = Array.from({ length: 51 }, (_, i) => ({
  ms: i * 10, px: Math.min(i, 20, 50 - i) * 5,
}));
const fit = fitMotion(samples);
if (fit.selected) {
  const plan = playback(fit);
  console.log(fit.selected, fit.validation.status, samplePlayback(plan, 250));
  for (const { offsetMs, fromPx, toPx, css } of plan.parts) {
    console.log(offsetMs, fromPx, toPx, css);
  }
}
```

This produces two movements separated by a 100 ms hold. The adjoining
straight legs recover the withheld corners, so the example reports `stable`.
Changing the sample at 160 ms by 5 px makes it `unstable`. The plan starts at
the first observation. Each part has an offset in milliseconds, CSS easing
and callable `motion` and `gsap` tween options with durations in seconds.
Schedule each part at its offset once, including explicit holds. For a Motion
sequence use `[element, { x: [p.fromPx, p.toPx] }, { ...p.motion, at: p.offsetMs / 1000 }]`.
For GSAP use `timeline.fromTo(element, { x: p.fromPx }, { x: p.toPx, ...p.gsap, immediateRender: false }, p.offsetMs / 1000)`.
Each part owns its start up to the next offset, exclusive. For an interior
`steps(n, end)`, the plan plays the first n − 1 jumps with `jump-none`
over a shorter distance. A single step becomes a hold. At the next offset,
set the next part's explicit `fromPx`, equal to `jumpToPx`. This avoids
snapping early at the end of a standalone CSS animation. A terminal jump normally
remains part of the last easing. With a measured early completion,
`sourceCompletionMs` marks the jump. A final one-step tween becomes
two holds. Compact staircases keep native CSS timing to preserve their
interior steps. The JS callbacks use normalized progress, which can
merge adjacent timestamps. Use `samplePlayback` for the original elapsed
clock and check CSS separately in the target renderer.
Playback keeps the clip's elapsed duration through ramp padding and
step expansion. A large absolute origin can otherwise round away
part of the final interval. Playback rejects distinct part boundaries that
collapse when scheduled in seconds.

A terminal CSS step can still snap early. For a known end jump, use
`playback(report, { terminalSet: true })` to emit the final value as a
zero-duration set at the exact clip end. Apply it at that offset even
if the preceding part is a hold. This option leaves measured early
completion and non-end steps alone. Do not infer an exact end from a
sparse recording or a renderer that already completes early.

A brief linear overshoot between holds can use one padded easing with
the peak at an interior stop. For a return to the same position, the
middle part's `toPx` is the interpolation target at the peak. Its easing
ends at zero, so the next hold starts back at `fromPx`. Use the emitted
easing and both endpoints together.

When a measured staircase has a calibrated source clock, its compact
fit can include `steps.sourceCutsMs`. These are estimated interior
transition times on the original clock. To avoid restarting progress at
a different rounding boundary, `playback` emits one part per step.
A separate jump elsewhere can leave an interior staircase on its local
clock. To restore those cuts, a measured keyframe ratio must distinguish
seconds from milliseconds and differ from the nominal offset. A measured
activation ratio can also identify seconds when all interior markers agree.
Direct millisecond timing requires agreement at every marker and no
delayed activation. Every cut must fit its measured bracket. A single
interior cut also needs a matching jump at the endpoint.

For mixed legs, playback can retain the observed intermediate values in
`steps.sourceLevelsPx` when multiplying by a normalized fraction misses
them. Each plateau must stay constant and the complete sequence must
support one step height, either exactly or within the representation
intervals of single-precision readings. Playback uses the original values.
The compact fit keeps its original residuals. Small translations can render
differently as standalone transforms. Interior legs keep interpolation
for nonzero intermediate magnitudes below one CSS pixel, or two when
relying on activation. Recorded levels also require this two-pixel margin.
Schedule the returned plan, whose part count can exceed the fitted count.
Store the JSON fit and call `playback` again after parsing it. Functions do not
survive JSON serialization. The tween replays the measured curve, including
any final correction to its measured endpoint.

### Can I trust the replay?

- By default, `fitMotion` holds out every third interior observation in turn.
  Each of the three fits keeps the original endpoints. Pooled RMSE and peak
  cover each interior timestamp exactly once. No fold replaces the full fit.
- `validation.worst` gives the observed and predicted position, the fold
  and the neighboring measured timestamps. `validation.nonEndpoint` reports
  errors on held-out positions unequal to both endpoint values. It is
  `null` when none qualify. Interior holds can still be present. The pooled
  peak and model selection always retain every relevant observation.
- When a fold cannot fit, validation stays `insufficient`. Inspect
  `validation.partial.missing` for each phase, its withheld count and the
  segment fitter's reason. `completed` includes any other folds, even
  those after a failure. `scoredCount` plus `unscoredCount` accounts for
  every interior sample. `overBudget` counts misses among scored points
  only. Zero misses with zero scored points provides no accuracy evidence.
  A partial result has no pooled prediction or stability verdict.
- For a completed check, `validation.prediction` counts all held-out
  positions beyond the pixel budget (`overBudget`). `insideBracket` and
  `overBudgetInsideBracket` count positions and misses strictly inside
  the jump intervals inferred by each fold. `widestBracketMs` is the
  largest such interval across the three fits, or zero without jumps.
  Every miss counts. Predictions can stay within budget while the fitted
  model changes between folds.
- `stable` requires matching model signatures, a held-out peak within the
  configured budget and, for springs, decay and frequency within 5% of the
  full estimate. `unstable` reports model changes, parameter drift or a missed
  position. Inspect `validation.worstMs` and capture that interval more densely.
  `insufficient` indicates too little evidence or an unavailable fit.
  `{ validate: false }` skips this diagnostic and returns `unchecked`.
- Validation measures interpolation on this recording. Sparse frames can
  conceal a delay or reversal even if every check passes. Playback and
  validation remain diagnostic. Exit 0 means a suggestion exists.
- To compare two independently measured series, import `compareMotion` from
  `motion-fit/compare` and pass two arrays of `{ ms, px }` on the same
  clock. It returns endpoint and peak errors, the worst timestamp and RMSE.
  Unequal timestamps, missing observations and gaps are rejected. This
  entry point loads no curve solver. If either track supplies clock
  evidence, the comparison and a passing `assertMotion` also return
  `acquisition.reference` and `acquisition.candidate` (null for a track
  with no evidence). `acquisition.skewMs` lists requests with two unequal
  readbacks. An empty list cannot establish alignment for missing readings.
  Position errors still use the exact requested clock.

### Separate input latency from playback error

Keep a fixed playback plan from a separate recording. On each live frame,
record the position, elapsed time from the input and the animation's own
elapsed time together. Use one forward animation and the same element.
Both clocks must use milliseconds from their respective start. If the
recorded clip starts mid-animation, first establish its origin independently.

```js
import { inspectPlaybackClocks, playback } from 'motion-fit';

const result = inspectPlaybackClocks(playback(savedFit), frames.map(frame => ({
  ms: frame.elapsedSinceClick,
  px: frame.width,
  animationMs: frame.currentTime ?? null,
  subjectKey: frame.itemId,
})));
console.log(result.input, result.animation, result.paired);
```

`input` checks the response seen after the action. `animation` compares the
same measured positions with the recorded playhead. Each reports the number
of usable samples, peak error and zero-based indices of missing and
out-of-range times. `paired` compares only frames covered by both clocks.
An empty comparison has null errors. A repeated playhead is retained.
Reversals of the clock and subject changes are rejected.

A small playhead error with a large input error warrants checking startup
latency and frame scheduling. Neither clock replaces the other. Keep the
full trace and its original assertion. This diagnostic never estimates an
offset, changes a timestamp or chooses a passing frame.

### Check frames that the fitter never saw

Reserve measured positions between successive fit observations. Keep the
original timestamps, origin, direction and units. Pass at least two reserved
samples on the same clock. Do not generate the answers by interpolation.

```bash
node bin/ui-clone fit-motion train.json --holdout between.json --max-error-px 0.5
```

The API equivalent is `fitMotion(train, { holdout: between, maxErrorPx: 0.5 })`.
The separate `holdout` result never changes the chosen curve or the internal
`validation` result. Timestamps outside the fit window or shared with the fit
are invalid. Every interval needs a reserved point for `within-budget`.
Inspect `firstUncoveredMs` for a missing interval. Any measured miss takes
precedence over partial coverage. `comparison.worstMs` locates the largest
miss. For an over-budget result, `holdout.misses` counts the total and
splits it into `insideJumpBrackets` and `outsideJumpBrackets`. A miss
strictly inside a measured jump interval still fails the check. A count
of zero inside can also mean that no jump bracket was available.
The check evaluates mathematical playback at supplied times. It cannot
verify how those samples were collected or certify browser rendering.

One reserved point per interval is enough for `within-budget`, however
long the interval is. Where frames were lost, a whole movement can hide.
Add `--max-gap-ms 34` with the longest stretch without any row that you
accept. A longer one gives `partial`, and `holdout.gaps` says where it is.
[Check a recording of a running animation](checking.md#check-a-recording-of-a-running-animation)
shows the steps.

For a planned recording, add `--schedule times.json` alongside `--holdout`.
The file contains both arrays in milliseconds, for example
`{"fit":[0,12,24,36],"holdout":[4,8,16,20,28,32]}`. The JS option is
`schedule` with the same object. Save it **before** recording. A missing,
extra or shifted timestamp then invalidates the input even when another
sample still covers that interval. Check `holdout.scheduleChecked` to tell
whether the times were compared with the file. The tool cannot tell when
the file was written. Unknown `fitMotion` options throw.

### Assert an animation in a test

Use this optional import when the specification requires motion along a
particular path. Record both series on the same clock and in the same units.

```js
import { assertMotion } from 'motion-fit/assert';

const expected = [0, 24, 40].map((px, i) => ({ ms: i * 20, px }));
const actual = [0, 24.25, 40].map((px, i) => ({ ms: i * 20, px }));
const measured = assertMotion(expected, actual, {
  maxErrorPx: 0.5, maxRmsePx: 0.25,
  expectedTimesMs: [0, 20, 40], maxGapMs: 20,
});
```

Choose the peak budget explicitly. RMS is optional. `minSamples` defaults to
three. Use `expectedTimesMs` from the original test plan to catch matching
omissions on both sides. `maxGapMs` alone bounds adjacent gaps and cannot
detect missing ends. Fractional intervals allow subtraction roundoff only on a
complete regular clock computed from the period or integer frame rate.
Unknown option names throw. Mismatched clocks, conflicting
axes, flagged gaps and invalid samples fail input validation. A threshold
failure throws `MotionAssertionError` with the comparison on
`error.comparison`. No frame search, clock shift or retry occurs. Two sparse
series can still miss the same event. This check covers the supplied samples.

The source spring clock must preserve the order of the observations
when expressed in seconds. Its duration must equal the last timestamp
or that timestamp converted to seconds and back. The JS spring solver
also rejects distinct observations that project to the same elapsed
second value. Repeated positions alone do not indicate a clock collision.

Python retains the original video tracking and spring inference. The JS
solver works directly on positions and can run independently in a browser
or Node. With a video report, `sourceSpring` preserves the validated Python
estimate and `spring` contains the JS result. The JS solver fixes the measured
origin while Python estimates the initial position. Their estimates can differ.

### Scope of the models

`fitSpring` requires 40 or more observations spanning 0.5–30 seconds, a
settled tail and at least four clear equilibrium crossings. It estimates a
linear underdamped step with zero initial velocity and no delay. Stiffness
and damping are per unit mass. Physical-model residuals are separate from
the measured errors of the exported CSS. Highly damped, interrupted and
sparsely sampled springs can be unidentifiable.

`splitMotion` proposes inclusive ranges with shared boundaries for sustained
internal holds and reversals. `fitMotion` tries them when a single curve is
unavailable or falls back to direct interpolation. The entire playback must
fit the observed peak budget. A reversal can also be overshoot. Check split
points against new observations before inferring multiple actions.

If a nonconstant internal range returns to its starting position,
normalizing by endpoint displacement fails. For an unsupported track
without a declared pixel step, the fitter can split at the largest
observed departure and retry both sides. This preserves small variations
on a hold. An `internal-return` in the full model or any validation fold
precludes a stable verdict. A very small displacement at just one end
of a repeated internal level can also prevent normalization. The retry
can retain that measured edge as an explicit stop and check its residual
at every sample. This also prevents a stable verdict (`uncertain-hold-edge`
when no internal return was split).

When the supported clocks fail, two or three equal positions can
constrain a brief hold between straight legs. A single measured turning
point can also suggest a pause if both lines have at least four readings
and intersect its level in the adjoining gaps. A sharp reversal can
produce the same samples. Check the proposed edges with new readings.

For a delayed cubic with repeated levels outside the moving segment,
`segments.departureBrackets` records the support interval and two
departure estimates. The second fit drops the first moving reading.
Both estimates must fall inside the interval and agree within 1% of
the movement duration. The entire playback must preserve or improve
the measured peak and RMSE. Both kinds of sparse boundary retain
`uncertain-hold-edge`, including when they occur in a validation fold.
They add no observations.

An unmarked reversal before a later jump can hide two separate moving
legs. When both can be fitted, `segments.departureBrackets` and
`segments.entryBrackets` list the estimated ends of each hold and the
arrivals at the next level, in travel order. Each entry keeps the two
observations that bound it and estimates with and without the nearest
moving sample. Even a single reading at the turn can suggest a pause.
Check it independently. Later jumps can still be wrong.

For single `linear()` playback with no declared pixel step, `fitMotion`
can retain more stops than `fitLinear`. On monotone motion to one side of
the endpoint chord, the reducer adds the mean residual in that direction
to the peak when deciding where to split. Between two holds, slower
motion at both ends and extra stops on both halves can indicate an
ease-in-out. If every interior reading agrees with interpolation from
its neighbors within budget, the reducer can account for bias in either
direction inside that movement. For reversals between holds, three
adjacent residuals of one sign can indicate a peak between readings.
If their quadratic interpolant exceeds the budget at an interior
extremum, the reducer can keep the largest measured residual as a stop.

For monotone motion crossing the endpoint chord and smooth legs next
to a measured reversal, the local peak check requires all nonzero
residuals on the proposed chord to agree in sign. If only two interior
observations straddle the time midpoint, a cubic through those readings
and both chord endpoints can estimate the midpoint error. This estimate
only selects a measured stop.
The reducer keeps extra stops only if measured peak error and RMSE
are no worse after serialization.
The reported errors still use the original samples and budget. A closer
fit at those samples does not bound the error between them.

The same correction can apply inside a continuous leg bounded by
measured keyframes or clip endpoints. This requires a measured interior
marker, at least 11 readings on the leg, no repeated position, a change
smaller than the error budget and agreement with local interpolation.
On a smooth leg next to a measured reversal, the same sampling conditions
allow the local peak check without requiring a keyframe. Inferred joins
and jumps keep their original treatment.

`estimated-keyframes` identifies a fallback for clean position traces.
Check `segments.reasons` to see which timing model supplied the estimate.

- `estimated-clock-*` uses a shared timing function and requires at least
  four observations per straight leg, including exact holds. When fitting
  both lines would raise the measured error, `estimated-linear-corner`
  can add their intersection between two consecutive measured stops of
  a fallback `linear()` part. The original stops and samples stay in place.
- `independent-leg-easing` estimates up to six movements and twelve parts including holds on a
  nonquantized trace of 16–192 samples. Each cubic needs eight observed
  points, each straight movement needs four and an exact hold needs two.
  The solver tries progressively longer portions and estimates a join
  between the last observation on one leg and the first on the next.
  It refits the adjoining curves with a shared time and position. A local
  secant near a vertical tangent is an estimate. Short or noisy legs can
  prevent recovery. A sampled extremum can be an overshoot within one leg.
  Near a tangency, two nearby intersections can yield nearly identical
  paths. `multiple-join-candidates` preserves the ambiguity even when the
  estimated replay fits the measured points. At a reversal, an
  `estimated-turn` requires strictly monotone readings on each leg and
  only one continuation without backtracking. The solver samples the
  separation of the competing paths against the pixel budget and checks
  monotonicity of the refitted curves. These checks cannot exclude a
  hidden overshoot. Competing joins in any fold also block stability.

The ranges identify supporting observations. Estimated endpoints never
count as new measurements. Use the emitted parts for playback and
`segments.maxErrorPx` for the error across the full measured trace.
For independent legs, `estimated-boundaries-vary` flags a missing or
changed partition in validation, or a join moving by more than a tenth of
its original sampling gap. The timing check also applies when a fold
estimates a join that the full fit placed at a measured sample. That threshold is a stability heuristic.
Verify the replay on withheld positions, especially around each join.

## Use observations directly

```js
import { analyzeTrack } from './skills/visual-debug/scripts/motion-fit/index.js';

const samples = [0, 7, 13, 16, 19, 21, 22, 22, 23, 23, 24, 24, 24, 24, 24, 24, 24, 24, 24]
  .map((px, i) => ({ ms: 100 + i * 1000 / 60, px }));
const report = analyzeTrack({ samples, pixelStep: 1 });
if (report.selected) {
  const curve = report[report.selected];
  console.log(curve.css, report.durationMs, curve.maxErrorPx);
}
console.log(report.cubic);
```

Use the returned easing on a transition from `fromPx` to `toPx` over `durationMs`. The first observation is at `startMs`. The measurement window stays intact, including any idle time. Compare at new timestamps before trusting the replay.

- Supply 2–4096 finite observations with nonnegative, strictly increasing millisecond timestamps and CSS pixel positions. Arrays default to `pixelStep: 0`. For rounded positions, supply the actual measurement increment. A complete video report uses `1 / dpr`.
- Mark missing observations with `reason` or `gapBefore: true`. Unresolved reports, marked gaps and video gaps over 80 ms are rejected. The video limit compares represented times exactly, even if subtraction rounds down to 80 ms. Generic arrays can have irregular timestamps. Hidden gaps cannot be inferred from a bare array.
- A single easing requires different endpoints. Use `fitMotion` to try splitting a round trip at measured turning points. Fit each axis separately.
- Set `maxErrorPx` or `--max-error-px` to override the default observed peak error budget of `0.5 + pixelStep / 2` CSS pixels. The direct linear fallback uses at most 0.5 px. Increasing the limit above its default does not relax the evidence checks for holds or jumps. These limits apply to the serialized curve evaluated at the supplied times. A browser can round coordinates differently. No error limit is guaranteed between samples.

## Interpret the result

| Field | Meaning |
| --- | --- |
| `selected`, `selectionReason` | Playback suggestion and the reason for it. A straight line takes two stops. A compact cubic can be selected even when its original control points are ambiguous. |
| `cubic` | Requires at least eight observations and net travel greater than four measurement increments. The solver searches the time controls and solves for position controls by least squares. Position controls may exceed the endpoint range. |
| `steps` | With enough observations on every plateau, `fitSteps` fits 2–64 equal jumps over the full clip. The final jump must occur at the endpoint. |
| `windowed` | A cubic for the moving interval, with one full-duration `linear()` for playback. The original timestamps, including both holds, determine the reported error. |
| `linear` | CSS `linear()` stops reduced by vertical pixel distance at each measured time. The reduction is rechecked after serialization. |
| `rmsePx`, `maxErrorPx` on each playback candidate | Root mean square and largest absolute observed residual, in CSS pixels. Samples are equally weighted. |
| `sourceSpring` | Optional diagnostic supplied by Python. The bridge checks units, parameters, coverage and residuals against the observations. The independent JS estimate is under `fitMotion(...).spring`. |

A cubic with status `ambiguous` includes reasons. `possible-edge-hold` can also mean a slow rounded tail. `competing-controls` and `linear-equivalent` indicate alternative explanations. `ill-conditioned` or `rounding-sensitive` indicates unstable estimation. `roundingSensitivityPx` is a local linear estimate with fixed endpoints. It has no statistical coverage guarantee. `large-residual` blocks the cubic suggestion.

An `approximation` passed the heuristic checks. An `insufficient` result has a reason and no CSS. Neither successful playback nor an excellent fit proves the source settings. Every report remains diagnostic and ineligible for whole-page acceptance.

## How do I replay a clip with idle frames?

A submillisecond ramp can snap to its endpoints in Chromium. For an
estimated piecewise linear ramp between straight runs or holds,
`playback` can extend the short tween into its neighbors and retain
the original joins as interior CSS stops. Several short ramps can
be padded separately across a longer hold. Short edges between holds
or on compound linear reversals can borrow time from the adjacent
straight portion up to the next bend. The original and adjusted
timelines must both have distinct elapsed cuts.
Use the emitted offsets and durations together. The fitted observation
times remain unchanged. The first segment must start at the clip origin.
Playback checks coverage on both the absolute and elapsed clocks so a
large origin cannot conceal a gap or overlap.

For a single curve, use `report[report.selected].css` over the original `report.durationMs`. For a segmented report use `playback(report).parts`. A `windowed` suggestion already includes the holds. Applying a second delay would shift the motion.

To edit the moving part separately, inspect `windowed.active.css` and `windowed.active.durationMs`. The model starts at `windowed.startMs` and ends at `windowed.endMs` on the original clock. Use `delayMs` before it and `endDelayMs` after it, relative to this clip. Hold the initial and final positions outside the active interval.

Three repeated positions at an edge can indicate idle time. A slow rounded tail can look the same. The window search runs only after a full cubic has a large residual. It tries measured boundaries first. For short segments it can then try quarter-interval boundaries adjacent to the first and last visible change. With 18–129 unquantized observations and a hold at only one end, it can refine the boundary using the training residual inside that interval. `subframe` marks that estimate. The solver requires at least a 25% drop in observed RMSE relative to the full cubic and checks the peak limit on the serialized whole clip. Timing estimates always carry `estimated-window` and remain ambiguous.

`analyzeTrack` limits step suggestions to [CSS jump-end](https://www.w3.org/TR/css-easing-2/#valdef-steps-jump-end). It requires repeated samples spanning each plateau and close observations on either side of the jumps. A fast continuous change between frames can still resemble a jump. `fitMotion` also tests `steps(n, jump-none)` for three or more observed levels with a held final position. A jump before the first observation remains unknown. Irregular steps and unknown cut points need separate evidence. Validate at additional timestamps, especially around discontinuities.

## Test a local package

Run `node --test tests/curve-*.test.mjs` from the checkout. To check a clean offline install and all package imports, run `bash scripts/verify/curve-fit-package.sh`. For the interactive editor serve this directory with `python3 -m http.server 8765 --bind 127.0.0.1` and open `/demo/` on that server. The demo reads your JSON in the browser and makes no upload. To try the private ESM package in a separate project, run `npm pack --ignore-scripts` in this directory, install the resulting local tarball in that project, and import from `motion-fit`. The installed command is `motion-fit`. TypeScript declarations are included.

## Related approaches

- [Replica](https://github.com/albertirgi/replica/blob/5842b8d1768b28c8c946722328dfe09e42ef0b1d/skills/replica/scripts/lib/motion.mjs) starts from named curves and refines a cubic. Re-evaluating exported coordinates matters when controls are rounded.
- [framelens](https://github.com/Makkov-design/framelens/blob/5d9040e4b9bc9b8844cb8eb7630e411e7000dd2c/src/track/fit.ts) explores timing and multiple motion models. This experiment preserves the full playback clock while estimating an active interval inside it.
- [kurvenlineal](https://github.com/meodai/kurvenlineal/blob/5b6512d605c0f3ad19ff20700fa15db3b8ac5bea/README.md#low-level) exposes low-level curve fitting for bounded design scales. Motion can travel outside that range.

The comparison adapters and upstream implementations are excluded from this package.
## Try a recording

With a standalone visual-debug skill, use Node 20+ and run
`node cli.mjs --motion track.json`.
A track can be an array of measured `{ms, px}` pairs. Preserve the sample
order, target identity and gaps. The command uses local files only.

From a configured UI Clone Skills checkout, track a textured 8 × 8 patch that starts at (10, 0) in the first frame of a horizontal translation. Use a fresh output directory and the actual number of encoded pixels per CSS pixel.

```bash
uv run python -m ui_clone.fast.video_motion clip.mov \
  --axis x --box 10,0,8,8 --dpr 1 --out evidence/move
node bin/ui-clone fit-motion evidence/move/video.json
```

Use `--axis x` or `--axis y` to project an XY report. The CLI accepts a file or stdin. It writes one JSON result and returns 0 with a playback suggestion and any requested holdout check satisfied, 2 when no supported curve fits, 3 when a requested holdout check is partial or over budget, or 1 for invalid input.

The checkout command enables multi-part analysis and three-way validation. The
standalone equivalent is `motion-fit --motion track.json`. Without `--motion`,
`motion-fit` retains the single-curve behavior of `analyzeTrack`.
