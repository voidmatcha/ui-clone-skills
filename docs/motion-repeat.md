# Repeat a motion experiment

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Repeat an input experiment

Use `repeat-audit` when a transition changes across runs or a gallery responds
while `scrollY` stays zero. Declare native inputs and observation targets before
recording. For a gallery whose counter starts at 1, save this as `repeat-plan.json`
and adapt its selectors, coordinates and reachable phases to the observed site.

```json
{
  "schemaVersion": 1,
  "readySelector": ".gallery.ready",
  "stateSelector": "#active-index",
  "actions": [
    {
      "id": "forward", "type": "wheel", "x": 720, "y": 450,
      "deltaY": 720, "durationMs": 2000, "metric": "stateNumber",
      "timesMs": [180], "settled": true,
      "phases": [{"direction": "up", "value": 2, "tolerance": 0}]
    },
    {
      "id": "back", "type": "wheel", "x": 720, "y": 450,
      "deltaY": -720, "durationMs": 2000, "metric": "stateNumber",
      "timesMs": [180], "settled": true,
      "phases": [{"direction": "down", "value": 1, "tolerance": 0}]
    }
  ]
}
```

```bash
node bin/ui-clone motion "$REFERENCE" --against "$CANDIDATE" \
  --selector '.gallery' --driver repeat-audit --repeat-plan repeat-plan.json \
  --width 1440 --height 900 --ready-wait-ms 1200 --out evidence/gallery-repeat
```

The command opens three independent reference visits and three candidate visits
for each experiment. Input-only visits retain trusted event receipts and native
animation-frame observations without taking screenshots. Separate photographic
visits retain initial and declared settled captures, fixed input-time captures,
and the first directed crossing of each phase. A press must be followed directly
by a release at the same coordinates. Each action has its own duration.

Choose the input axis and the measured property independently. A wheel action
takes exactly one nonzero pixel delta. For a pinned strip driven by vertical
scroll, enter the active section first and send `"deltaY": 640` while tracking
`"metric": "left"` on the moving track. For a native horizontal carousel, put
the pointer over the row and send `"deltaX": 320` with `"metric": "scrollLeft"`
and `"metricSelector": ".cards"`. Reverse the sign in a second action. Use
`stateSelector` for the visible card counter. Verify keyboard focus separately.
A fixed page offset does not tell you which card is visible.

For an inner vertical scrolling element, set `"metric": "scrollTop"` and
`"metricSelector": "#home"` on each action, using its actual unique selector.
Reserve `scrollY` for the window and omit `metricSelector` in that case. A wheel
visit with a stationary scroll metric remains unresolved even if a label changes.
The recorder also saves the scroll value before input dispatch. If compositor
scrolling has already moved the page when the wheel event arrives, the report
keeps both observations and leaves onset timing unresolved.
For a virtual gallery that only transforms its cards, track their position or
an explicit state instead. Check that a deliberately different position produces
a visible difference before interpreting a high score.

Read these measurements separately in `motion.html` and `motion.json`.

- For a discrete state, read `state.sameSequence` and `state.sameTime` together.
  Two cards can open in the same order at different times. Counts use a
  16 ms grid that includes the end of the action. Duration uses the last
  observed label between raw observations. Missing labels and gaps over
  100 ms leave that interval unmeasured. Check the original transition
  brackets before interpreting a short mismatch. For matching sequences,
  `state.transitionTiming` pairs changes in order. A positive lower lag
  bound means the second observation came later. Overlapping brackets
  leave the order uncertain. Each action summarizes the three reference,
  three candidate and nine cross pairs separately in `stateTiming`.
  These pairs reuse six visits.
- Static captures need identical pixels and state across two images separated
  by at least 120 ms. A moving canvas leaves stability unresolved.
- Fixed-time captures retain actual before/after times. Both must be within
  50 ms of the requested time, with a stable discrete state. Compared capture
  windows must intersect. A late screenshot keeps its score and an unresolved
  timing result.
- Phase captures use the first crossing in the declared direction. Read elapsed
  time alongside the image. A skipped phase or drift during exposure stays open.
- Every slot retains all three reference pairs, three candidate pairs and nine
  cross pairs. Inspect their distributions and eligible counts. Frame selection
  never uses SSIM, and a favorable pair cannot establish repeatability.

For a supported finite animation, optionally add a top-level `controlled` object
such as `{"kind":"waapi","selector":".card","name":"reveal","fractions":[0,0.5,1]}`.
Use `"kind":"gsap"` for an exposed, uniquely named GSAP tween or timeline that
controls the selected element. Controlled visits seek the authored animation and
verify that its local time, style and geometry stay unchanged across capture.
This measures the selected animation's pose. WebGL simulation state and other
page animations require their own evidence.

Add `--repeat-stream` to record six additional fresh visits as lossless PNG
compositor streams. This retains received frames and their timestamps, calibrates
the frame clock against the input clock, and selects by declared time or first
phase crossing. The reported interval brackets state observations around a frame;
it does not measure shutter exposure. Missing timestamps, observation gaps,
phase drift and recording-induced timing changes remain unresolved. Compare
recorded trajectories with the same side's input-only runs before interpreting
these images. Browser delivery can omit frames. Each visit has a 512 MiB ceiling
and requires at least 1 GiB free space, so allow additional disk capacity for six
streams and the photographic evidence.

Raw input-relative timing and trajectory errors remain visible beside bounded
DTW diagnostics. Alignment cannot remove the measured lag or establish fidelity.
The fixed-shift diagnostic compares the numeric trajectories at one constant
delay on a 16 ms grid, bounded by the configured window and 96 ms. Positive
values mean the second visit responded later. Raw and residual RMS use the
same interior samples for every offset. Compare both with reference repeats.
A boundary hit may indicate a larger delay. Gaps, differing state sequences,
flat signals and ambiguous minima can leave the fit unavailable. The fit never
changes an image pair, its score or the acceptance decision.
Exit 0 means the requested observations are available, 1 means coverage remains
unresolved, and 2 means configuration or execution failed. Inspect pixel errors
even after exit 0. These reports always keep `acceptanceEligible: false` and
`wholeCloneCertified: false`. Final completion still requires scoped QA.
