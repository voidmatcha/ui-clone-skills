# Diagnose GPU motion

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Rebuild one single-pass WebGL surface

```bash
node scripts/extract/webgl-rebuild.mjs --url "$REFERENCE" --selector '.hero canvas' \
  --settle-ms 6000 --duration-ms 1500 --out hero-surface
```

Use one exact canvas at the observed 1440 × 900 viewport. The capture
contains native setup commands, shader sources, drawing buffer dimensions,
uniform samples and local texture files from original image responses.
Inspect `capture.json` and `analysis.issues` first. A rejected capture exits
with code 2. Multiple passes, changing geometry, animated typed buffers,
video textures and extension-dependent drawing need manual reconstruction.

Serve the generated directory over local HTTP. `index.html` uses only the
generated renderer and local resources. For controlled inspection, import
`mountWebgl` from `renderer.mjs`, call `await mountWebgl(canvas, {autoplay: false})`
and advance the returned renderer with `renderAt(ms)`. Zero denotes the first
sample. Inspect `status` and call `dispose()` at teardown. Verify the live module
again on the actual page, including both directions of a scroll.

Constant and fitted linear tracks can continue on the local clock.
Sampled tracks stop at the recorded horizon by default. An explicit
`allowAffineApproximation: {t: 8}` allows a linear fit on a named time
uniform only within the declared residual bound in milliseconds. Record
the residual and any changed time origin. The bound describes the fit
inside the observed window. It cannot establish future phase, interaction
response or motion fidelity. Inspect a repeated fixed phase and a changed
phase independently, including actual draw calls and rendered pixels.

## Check GPU surfaces individually

```bash
python -m ui_clone.fast.gpu_track --recon recon.json --qa fast-qa.json --out gpu-plan.json
node scripts/verify/gpu-surface-audit.mjs --recon recon.json \
  --reference "$REFERENCE" --implementation "$IMPLEMENTATION" \
  --surface-indices 0 --positions 0,240,480 --out gpu-visit
```

Choose zero-based indices and visible CSS pixel offsets from the plan.
The audit visits the positions in both directions. Inspect surface identity,
geometry, visibility, observed context requests, capture intervals and RGB
differences in `gpu-visit/gpu-audit.json`. A region includes composited
content. Matching pixels cannot prove that a renderer exists, receives input
or maintains animation phase. Preserve ambiguous visibility and missing
contexts as separate findings. A recorded context describes the observed
canvas and time window only. Read `drawCalls`, `firstDrawMs` and `lastDrawMs`
for nonempty main-thread WebGL draw submissions. Missing submissions or
a changed context type block surface attribution. Calls alone cannot prove
successful rendering or visibility.

For a before-and-after comparison add `--baseline "$PREVIOUS_BUILD"` and
choose the same `--scroll-settle-ms` for every visit. The first reference,
previous build, implementation and second reference run in that order.
Use the first reference clip for every comparison. Keep `regionPairs`
separate from renderer attribution when an overlay may affect the result.

## Inspect multi-draw WebGL motion

Trace a unique canvas on the reference, implementation and repeated reference.
Use the same selector, viewport, DPR, scroll offsets and timing. Each trace
records the initial wait, scroll settle interval and sampling duration.

```bash
trace_scene() {
  node scripts/extract/scene-trace.mjs --url "$1" --selector '#scene canvas' \
    --out "$2" --viewport 1440x900 --dpr 1 --scrolls 500,1000,1500 \
    --initial-wait-ms 6000 --settle-ms 1500 --sample-ms 450
}
trace_scene "$REFERENCE" trace-ref
trace_scene "$IMPLEMENTATION" trace-impl
trace_scene "$REFERENCE" trace-repeat
python -m ui_clone.fast.scene_compare trace-ref/scene-trace.json trace-impl/scene-trace.json \
  --repeat trace-repeat/scene-trace.json --out scene-comparison.json
```

Check the forward and reverse visits in order. Inspect projection, per-frame
draw counts and model-view orientation separately. Equal fields of view can
hide a large roll error. For each method, primitive mode and vertex or index
count, the angle needs a strict majority rotation on both sides. The checker
normalizes column lengths, groups orientations at five decimal places and
keeps ambiguous angles null. Mesh motion and camera motion both contribute.
Object handles are local to each visit. The first two observed draw frames
may correspond to different animation times. Missing matrix uniforms,
observer limits or mismatched viewports block the affected comparison.
Keep the screen audit and continuous interaction checks alongside these
diagnostics. None of these measurements certifies the whole clone.

## Follow WebGL through wheel motion

Choose a group from `orientationDeltas` in the fixed comparison. Its key
is the WebGL method, primitive mode and vertex or index count. Pick a
group with one consistent orientation and projection per animation frame.
Observe the same continuous input in both directions on all visits.

```bash
mkdir wheel-run
wheel_visit() {
  node scripts/extract/scene-wheel.mjs --url "$1" --out "wheel-run/$2" \
    --selector '#scene canvas' --group drawElements:4:36 \
    --start-px 500 --delta 1600 --duration-ms 2400 --initial-wait-ms 6000
}
wheel_visit "$REFERENCE" reference
wheel_visit "$PREVIOUS_BUILD" baseline
wheel_visit "$IMPLEMENTATION" implementation
wheel_visit "$REFERENCE" repeat
python -m ui_clone.fast.scene_wheel wheel-run/reference/visit.json \
  wheel-run/implementation/visit.json wheel-run/repeat/visit.json \
  --baseline wheel-run/baseline/visit.json --positions 600,800,1000,1200 \
  --out wheel-run/comparison.json
```

The desktop probe starts at a declared offset. It sends a single native
vertical wheel pulse and its opposite without resetting the scroll position.
Check the exact signed input, pre-input draw positions, distance, first
moving draw and delivery latency. Native scrolling can start before the
passive listener observes the event. Compare the same driver and browser
versions. Failed input history blocks subsequent comparisons.

The default `--dispatch timer` keeps the original wait. For a separate
experiment use `--dispatch raf` on all four visits to send the input after
the next animation frame callback. Inspect `callbackToEventMs`. The browser
round trip still varies and the callback does not define the input time.
Run the same build as both candidates in a separate control to see how
much apparent improvement occurs without a code change. Retain failed
visits and repeat the full cohort under a fresh path.

Use the event timestamp as the primary clock. Each leg has a 50 ms grid
with at most 25 ms deviation. The grid shifted by 25 ms and the listener
clock show sensitivity to timing. Retain every view. A position sample
requires the first directed crossing within 20 CSS px. Gaps are expected
when a frame skips a target. Review pair coverage alongside `sharedMeans`,
which uses only slots available for every comparison. Group rotations
describe WebGL submissions and cannot identify displayed pixels.

For a separate recording, use a new run directory and add `--stream png`
to **every** visit. Recording can change cadence. Keep the original run.

```bash
python -m ui_clone.fast.scene_pixels wheel-film --out wheel-screen
```

The recording requires all four visits with the directory names above.
Keep the raw PNG inventory and hashes. Review the event-clock summary,
the listener-clock summary and the conservative result. The conservative
view charges the entire observed listener delay against the 25 ms budget.
Zero coverage here can occur even with stable clocks. The optional CDP
monotonic clock must increase throughout a recording when present. An
epoch-to-monotonic offset spread over 2 ms invalidates the recording.

The `first-scroll` view starts at the first recorded swap showing more
than one CSS pixel of directed page travel. Check the preceding swap
and the reported interval. Missing scroll metadata, movement before
input, or a gap over 50 ms across onset leaves this view unresolved.
This measures the page offset at the swap. It cannot identify a particular
WebGL draw, establish hardware presentation time or measure a transform-only
scroller. Keep all four clocks separate. Never choose a clock by its score.

Review `first600ms` for each direction, including time zero. The
`within8msCount` subset bounds all six pairwise time differences across
the four visits, including clock uncertainty, on the declared clock.
Report its denominator with the full unshifted result. Inspect `scrollY`
at each selected swap alongside the target offset. High scroll velocity
can amplify small differences in frame timing. Use a separate fixed-position
replay to isolate rendering errors.
Read `staticWhileReferencesChanged` for intervals where both reference
screens changed and a build repeated exactly the same RGB pixels. This
can expose a skipped transition even when a dark frame scores well. A
changed pixel alone does not prove that the intended element moved.

## Isolate WebGL frame order with a controlled clock

When the same build produces different early frames, keep the native
recording above. Use a separate directory for a controlled experiment.
Choose a continuously drawn group with one orientation per tick. Use
the same input, browser, viewport and group on all six fresh visits.

```bash
mkdir wheel-clock
clock_visit() {
  node scripts/extract/scene-clock.mjs --url "$1" --out "wheel-clock/$2" \
    --selector '#scene canvas' --group drawElements:4:36 \
    --start-px 500 --delta 1600 --duration-ms 2400 --initial-wait-ms 6000
}
clock_visit "$REFERENCE" reference
clock_visit "$PREVIOUS_BUILD" baseline
clock_visit "$IMPLEMENTATION" implementation
clock_visit "$REFERENCE" repeat
clock_visit "$IMPLEMENTATION" implementation-repeat
clock_visit "$PREVIOUS_BUILD" baseline-repeat
python -m ui_clone.fast.scene_clock wheel-clock --out wheel-clock/comparison.json
```

Playwright installs the JS clock before page scripts. After the load wait,
the clock pauses at a common anchor and advances in 16 ms steps. The
driver sends a trusted wheel input while paused and reverses it on the
same page. Choose a duration from 800 to 4800 ms in multiples of 400.
Capture every tick from 0 through 592 ms, then every 400 ms from 800 ms
through the requested duration. The whole-run mean weights sampled points
equally, so it emphasizes the early transition. It is not a time average.

Each point retains two PNGs taken at least 100 real milliseconds apart.
The comparison checks pixel hashes, clock readings, scroll position,
canvas geometry and draw counts. Drift leaves a gap. The report preserves
the first visit and the repeat separately. Missing shared points produce
exit code 2. Exit code 0 means complete pixel sampling only.

- Read `first600ms` for each direction. Compare each build with itself
  before interpreting cross-build differences. Check `shared` for pixels
  and `matrixShared` for comparable WebGL matrices.
- Compare `drawY` at the selected submission with `y` after that JS tick.
  `drawPosition` counts previous, current and other positions only for
  consecutive moving ticks. Confirm camera phase with rotation and
  rendered pixels. Replay the original input without shifting frames.
- Check `repeatOrder` for each build and direction. Read `differentTicks`
  over `comparableTicks`. Both visits must move on the same tick and
  each draw must match either the previous or current position.
  `sharedMovingTicks` includes ambiguous positions. `unmatchedTicks`
  counts ticks classified as moving on just one visit. Zero comparable
  ticks leave order unresolved.
- An order that repeats twice can still change on reload. Alternate
  small and large inputs in one visit, then reverse that sequence on
  fresh visits. If order follows the visit, report both cases. Avoid
  switching callbacks by wheel magnitude or promoting the better run.
- Return to the native wheel audit for real delivery. Network activity,
  video, workers, CSS and compositing can advance outside the JS clock.
  Two stable PNGs cannot establish hardware presentation time. This
  controlled replay does not certify a clone or replace final QA.

## Trace scroll writes and WebGL submissions

When a controlled replay disagrees with a real visit, instrument a fresh
visit in each clock mode. Select the canvas and draw group from a prior
trace. Use a new output path for each visit. Repeat the pair for each build.

```bash
for clock in native controlled; do
  node scripts/extract/scene-order.mjs --clock "$clock" \
    --url "$URL" --selector "$SELECTOR" --group "$GROUP" \
    --start-px 400 --delta 600 --duration-ms 2400 --out "order-$clock"
done
python -m ui_clone.fast.scene_order order-native/order.json \
  order-controlled/order.json --out callback-order.json
```

Read each visit and direction independently. A `scroll-first` tick updates
the scroll position in one callback before a second submits the draw.
`draw-first` reverses that order. The `combined-` prefix means a single
callback submitted the draw and changed the position. Callback IDs are
local to one visit. Only moving ticks following the trusted input count.
Multiple writers or renderers, missing submissions and mixed positions
can leave a tick unresolved. Exit 2 indicates incomplete evidence.

The summary groups visits by final URL, capture plan, browser and Playwright
versions, and instrument hashes. For each clock and direction, each visit
contributes one observation. Run at least two visits per clock for a
cross-clock comparison. A single visit, mixed orders or incomplete evidence
leave that comparison open. Check `issues` for rejected inputs before using
the groups. A shortened window after wheel delivery retains the observed
order and reports a shortfall. `lastCallbackToEndMs` measures the time from
the last frame timestamp to the end of observation. It cannot establish
that the scene settled.

The trace records scroll position at submission. It cannot establish the
matrix used by a shader or the time a pixel appeared. Instrumentation and
the virtual clock can change scheduling. Keep each clock separate and
confirm any repair with uninstrumented native recordings and pixel checks.
