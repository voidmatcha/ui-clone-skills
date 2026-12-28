# Exact scroll comparisons

Keep three results separate when checking whether a rebuilt scroll sequence matches the reference exactly.

1. Replay the same native inputs in both directions. Measure response onset,
   duration and the trajectory from the input timestamp. Record actual DOM read
   times and screenshot start/end times. Keep raw errors before any alignment.
   Inspect each leg's `receipts` and `scrollProgress` for signed travel and
   the sample intervals containing 50% and 90% of that travel. Compare the
   distances first. Equal intervals can describe different distances. A
   missing interval or a stationary window cannot establish subject motion.
   For virtual galleries inspect the active item, canvas and transition.
2. Compare scroll-linked poses at the same measured position and direction.
   If boxes agree but most pixels differ, check the root theme class,
   computed background and `prefers-color-scheme` on all three visits.
   Captured markup can retain a theme from a different session. Keep the
   original comparison and label any matched-theme rerun separately.
   For springs or inertia, also replay the preceding input history. Endpoint
   equality cannot establish the transient response.
   For WebGL, [follow one draw group through the wheel input](field-guide.md#rendering).
   Report the first moving interval and the whole recording separately.
   Inspect the first 600 ms in each direction. Compare the event time,
   listener delay, first moving draw and first recorded scroll offset.
   A swap timestamp alone cannot prove which draw reached the screen.
   Repeat the same build in both candidate slots to estimate run variation.
   Keep the raw input score even if another clock yields a closer match.
   If page positions match but screen motion differs, [isolate the WebGL
   frame order](field-guide.md#rendering).
   Compare the position at submission with the position after the tick.
   Read `repeatOrder` for both directions. If order varies across runs,
   alternate input sizes within one visit and repeat on fresh loads.
   If clocks disagree, [trace the callbacks](field-guide.md#rendering)
   in each mode. Report both orders and any missing comparisons.
   Keep unstable PNG pairs and recheck the repair with native input.
3. Predeclare viewports, positions and crops. Capture two independent references
   and a fresh build. Keep fixed-delay samples alongside settled samples. Require
   loaded assets, the intended scroll position, stable geometry and a repeat
   image before counting a settled match. Confirm the target enters and moves.
   Count empty crops, unstable captures and reference disagreement separately.

Report full viewport, visible target and individual crop counts with denominators.
Use original-resolution RGB pixels and unrounded SSIM. Exact matches require
zero changed pixels. Keep occluding controls in the crop. Check that a one-pixel
offset of a textured target fails the comparison. Never choose the better
reference, discard unstable rows or substitute these diagnostics for motion QA.

For a missed fixed window, read each visit's `captureTiming` alongside
`fixedTiming`. A late start points to scheduling. An on-time start with
a late finish means the screenshot crossed the deadline. Retain the raw
image, both timestamps and the original tolerance when testing a faster
recorder. Use the three `captureTiming.hostMs` durations to separate
browser reads from the screenshot request. Each includes transport and
can extend outside the page interval. Never subtract host time to rescue
a late capture. A timely capture still needs a repeatable reference.

## Separate browser delivery from wheel response

In wheel receipts with `priorFrameFromStartMs`, compare `priorFrameMs`,
`ms` and `eventMs` on the first listener's clock. A preceding frame can
have a negative time. Older recordings store `priorFrameMs` on the recorder
clock. Subtract `inputOriginMs` once for those recordings only. Preserve
missing frame times and keep the raw recordings unchanged.

For one trusted pixel-mode input, the recorder keeps 165 ms of preroll
in `eventClockSamples`. Each delivery has an optional `eventProgress`
diagnostic. Read its delay from the browser event timestamp to the passive
listener, then compare signed distance and 50% and 90% crossing intervals.
The original replay grid and scores stay on the listener clock.

A compositor can scroll before a listener runs. A crossing between a
pre-input sample and the first post-input frame goes under `censored`.
Keep both bounds, including a negative lower bound. Do not assign zero
latency, replace sample times, or select a nearby screenshot. A later
crossing with two post-input observations can still be measured. Missing
preroll, a moving baseline, sparse sampling, reversal and an unsettled
tail prevent timing claims. For nested and virtual scrollers watch the
owning container, active slide or scene separately.

## Check the path between matching hero poses

Read `trajectories` on numeric hero findings. Two gradual references and
a single observed jump can produce `missing-intermediate-motion` even
at matching endpoints. A single step requires adjacent observations at
most 34 ms apart. Three distinct intermediate changes must span at least
100 ms and a quarter of the travel to support a gradual classification.

Check `fontsLoadedAcrossStep` on each visit. A resize that coincides with
font readiness suggests a layout change. The observation alone cannot
establish its cause or waive a missing reveal. Inspect the rendered text,
media readiness, canvas initialization and intermediate pixels before
changing playback. Keep unresolved samples and both original visits.

## Audit a single reveal

For a script-driven fade, choose one stable selector and a scroll jump that
crosses its first trigger. Use the measured duration from the reference.

```bash
node bin/ui-clone motion "$REFERENCE" --against "$CANDIDATE" \
  --driver timing-audit --selector "$SELECTOR" --duration-ms 1200 \
  --start-px 400 --end-px 800 --out evidence/reveal
```

Open `motion.html`. Keep the onset and trajectory, native active screenshots,
settled frame and controlled poses separate. Compare the two references first.
Read `capture.json` for actual frame times, unavailable observations and gaps.
Use `--via-px` above the end position to test jumping past a trigger and
returning on a fresh visit. Record natural wheel behavior separately.
An unresolved observation stays open even if all measured poses match.

## Check every scheduled frame from input zero

Run the command above with `--driver input-audit --step-ms 16` in a new
directory. Include the trigger delay in the recording duration. Compare the
scroll event, callback order and first change on both reference visits and
the candidate at the same elapsed time. Count exact active frames separately.
Use `--control-css` for supported document-timeline effects. Never align
onsets to improve the result. Review the independent wheel trace for late
delivery, reversal and re-entry. Keep unstable and missing cases open.
For a changing label or background, check the visible target pixels as
well as the text hash or computed color. When the first text differs,
inspect when each timer starts relative to the render that produced the
previous letter. Keep the original input times and subject identity.
See [motion diagnostics](field-guide.md#timelines-and-recordings) for repair trials and limits.

## Repeat a transition

Use the [repeat audit](field-guide.md#repeated-inputs) for a
moving card, gallery or held interaction. Look at all three reference pairs,
three candidate pairs and nine cross pairs. A score of one applies only to
the measured pixels. Require zero changed pixels, a valid capture window and
the intended state before describing a particular sample as exact.

When a screenshot spans multiple states, add `--repeat-stream`. Check frame
timestamps, bracketing observations and recording overhead. A frame selected
by time can still be unresolved. Keep the unshifted trajectory and gaps;
bounded alignment is a clue about timing, never a replacement score.
For an isolated named animation, compare controlled poses in a separate visit.
WebGL motion still requires independent live evidence.

## Diagnose small differences

When the first scroll frames differ at identical positions, check
`scroll-entry-<side>-<first-index>.json` for each position sweep chunk.
The receipt records document age and large intro or loader candidates
before the first jump. A session hint describes markup only. Confirm
first and repeat visits separately. Missing candidates do not prove a
clear viewport. Retain startup failures and report the later settled
comparison separately.

If settled crops match but wheel trajectories differ, check the scroll
library version and frame order. Inspect when the driver writes the scroll
position, when the animation reads it and when the probe runs. Report any
frame offset without shifting the score.

If a few edge pixels differ, compare layout offsets with fractional visual
bounds, interpolation within adjacent keyframes, transform order and omitted
identity functions. A serialized transform can round a value that the renderer
keeps at higher precision. Preserve the measured calculation through the CSS
write. Check repeated reference captures for glyph and compositing variation
before changing fonts or masking pixels.
