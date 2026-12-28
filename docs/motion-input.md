# Compare continuous input

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Compare a continuous input sequence

```bash
node bin/ui-clone motion "$REFERENCE" --against "$CANDIDATE" \
  --selector '.news .card[data-id="7"]' --driver input-audit \
  --start-px 400 --end-px 800 --duration-ms 1400 --ready-wait-ms 2000 \
  --step-ms 16 --control-css --out evidence/input
```

Choose one stable element and include delay and travel in the duration
(150–4800 ms). Use a new output directory. Two reference visits and one
candidate visit run in isolated contexts for each experiment.

- **Fixed time from input.** A scripted instant scroll starts at zero.
  Record the requested grid (8–100 ms steps, default 16), the duration
  boundary and two steps of tail. The optional `--via-px` affects only this
  experiment. Inspect the recorded scroll and animation frame callback order,
  before/after shutter receipts and first-change intervals. No offset search
  or time warping is applied. The fixed grid is a controlled experiment.
  Choose the setup dwell before capture. `--setup-ms` defaults to 1200 ms
  per setup position, independent of the recording duration and tail.
  To reproduce an earlier input audit without this field, use its duration
  plus twice its sample interval. Keep readiness, dwell and step fixed
  when extending a recording. Native wheel timing is separate.
  It cannot establish physical display cadence or native callback semantics.
- **CSS control.** Opt in with `--control-css` to pause supported animations
  on the document timeline and advance their local times on that grid.
  Authored easing, keyframes and delays remain in effect. Unsupported
  timelines, late observation and external seeks can invalidate the run.
  The seek check uses the browser's readback after each time assignment.
  A change in text or background color alone needs a visible change in
  the target crop before it can count as motion. Movement while an
  ancestor is fully transparent stays in the raw geometry. Onset and
  active frames exclude that hidden movement.
  Do not infer native completion callback behavior from this experiment.
- **Native wheel.** Record browser-delivered trusted wheel events and
  replay the first reference input sequence with pauses, reverse and
  re-entry. A custom `--wheel-trace` accepts a JSON array or an `inputs`
  array of records like `{"ms":0,"deltaY":100}` with increasing elapsed
  times starting at zero. Inspect delivery and reference jitter separately.
  The recorder estimates the display interval before sending inputs.
  Dispatch uses absolute deadlines on the host clock so a slow frame or a
  pending acknowledgement cannot delay scheduling the next event. For B and
  C, submit subsequent events half a measured frame before the target listener
  timestamp, capped at half the first input gap. Each delivery retains the
  unchanged target and the command lead in `leadMs`. Inspect
  `dispatchMs` and `ackDurationMs` separately from `frameMs`, the last renderer
  frame before receipt relative to the first such frame. The original
  listener timestamps still determine delivery drift and trajectory error.
  Each wheel receipt includes `cancelable`. A later task reads
  `defaultPrevented` and records the delay from the listener in
  `checkedAfterMs`. Null means the check did not finish. An earlier
  capture listener can stop propagation before this recorder sees a wheel.
  Missing receipts leave cancellation unknown.

  When the window stays still, inspect `stationaryWindowSubject` in the
  raw wheel file. It reports maximum absolute changes in viewport left and
  top from the last available pre-input geometry. Both observations need
  an in-viewport box, positive effective opacity, loaded fonts and available
  images. A null summary gives no displacement estimate. These checks do
  not detect occlusion. A nested scroller, an ancestor transform or an
  unrelated animation can all move a subject. Check `scrollEvents` and
  compare with an idle visit before attributing the motion to a wheel.
  Neither cancellation nor displacement satisfies document travel checks.

  Inspect the actual event and response times for each leg. Unstable
  reference timing can leave a trajectory difference unresolved.
  The live trajectory is sampled independently of the fixed screenshot grid.
  Each direction also has a common checkpoint one response duration after
  its last reference input. The first sample within the next 34 ms records
  scroll position and opacity. A missing sample leaves the checkpoint empty.
  For an independently known reveal threshold, set `--wheel-boundary-px`
  strictly between the start and end positions. The report brackets the
  first opacity change relative to the scroll event crossing that threshold.
  A negative lower bound means the sampling interval straddled the crossing.
  Missing observations, earlier changes or a gap over 34 ms leave the interval
  unresolved. These diagnostics never shift the timeline or certify a match.

Open `motion.html` and inspect `motion.json` alongside `capture.json`.
Report requested, measured and RGB-exact samples for the full sequence
and the active interval. A missing crop or an unstable reference stays
visible. A still subject gives no evidence of a transition. Exit 0 indicates
observations for both experiments, 1 a difference or unresolved coverage,
and 2 an execution or configuration error. These results never certify a
whole clone or replace the completion checks.

## Try a bounded local delay change

Only pass `--repair-file path/to/timing.json` for a candidate that reads
that local file on every fresh load. The file must contain only
`{"schema":"ui-clone/reveal-delay-v1","delayMs":32}` with an integer delay
in 0–4800 ms. Without this flag the command leaves the candidate untouched.
The trial subtracts the measured first-change difference (up to 100 ms) from
the delay when repeated reference frames are stable and wheel observations
are available. It saves the original bytes in the evidence directory.
Retention requires exact frames and a measured wheel response both on
replay and on a second grid with an alternate wheel gesture. A failed
validation restores the original bytes unless another writer intervened.
Read `repair.status` and the trial reports separately. The top-level results
and exit code still describe the baseline. An abrupt process kill can
require manual recovery from `original-delay.json`.
