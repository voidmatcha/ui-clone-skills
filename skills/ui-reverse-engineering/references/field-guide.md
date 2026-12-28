# Bounded work with one skill

Use the browser and the local files supplied for the task. Full installation
paths below are relative to a verified `UI_CLONE_ROOT`. If the checkout is
absent, report unavailable helpers and keep the bounded observations.

## Capture and diagnosis

Record the requested viewport, device scale, URL, input sequence and timebase.
Keep original captures and name the first difference between visits or builds.
If present, hand the evidence to `ui-capture` for more states or `visual-debug`
for deeper diagnosis. Their optional entries are `skills/ui-capture/SKILL.md`
and `skills/visual-debug/SKILL.md`.

## Motion targets

Track both the clipping ancestor and the moving child. Read their boxes,
computed transforms, opacity and visible intersection on the same frame.
Separate local translation from screen displacement and parent motion. Record
the actual scroll container and its clamped offset. Match units and clock
origins. An interrupted tween begins at the measured pose and may preserve
velocity. Check for pending callbacks after reversal.

Review the draft against the source. Freeze each ID, trigger, selector and
input history in `motion-targets.json`. Keep unsupported actions on the list.
Check the preflight URL, digest and driver. Use `motion-loop PLAN --target ID
--plan-sha256 DIGEST --out NEW` for a source-only control. For native wheel
or hover supply the observed axis, pointer, active time and missing dimensions
and times (see `docs/agent-cli.md`). Use actual document travel for input-audit.
A locked gallery needs native wheel evidence. A stationary canvas needs draw
and pixel evidence. Never invent scroll distance. For a wrapping track,
measure its full period including gaps before setting `options.wrapPx`.
If unknown, measure a continuously visible card separately. Check target
visibility and pixel changes in `regions` at entry, mid-motion and return.
Check the per-shot hit positions and empty containers before attributing
background motion to the subject. A matching position alone cannot justify
a repair. For wheel jitter read `wheel.referenceScroll` to distinguish
different sampled positions from uncertain timing before tuning easing.
Inspect `peak` for interpolated offsets and adjacent input receipts.

When a source repeat varies, investigate readiness, clock or input delivery
before changing the clone. For a repeatable mismatch, rerun with the same
settings, a fresh directory and one `--against URL` per isolated build,
baseline first. Inspect the worst intermediate sample and return. Recheck a
different gesture or viewport held out from tuning and an unchanged control.
Reject a regression on either. Run fresh final QA on the retained build.
A shortlist never closes an obligation.

## Repeated inputs

Declare the input sequence and sampling grid before the first visit. Measure
a pre-input frame, event time, first visible response, intermediate poses,
endpoint and return. Replay the same history on another visit. Retain missing
samples and outliers. Use `docs/motion-repeat.md` for the full CLI procedure
and `skills/visual-debug/references/scroll-timing.md` for exact comparisons.

## Render order

Select a visible canvas and one draw group. Record wheel delivery, scroll
writes, animation callbacks, uniforms and draw submissions in order on each
leg. Compare the pose at submission with the pose after the tick. A controlled
clock can isolate a one-frame lag. Recheck on a live clock and report any
missing frames. See `docs/motion-gpu.md` and the GPU mismatch section of
`skills/visual-debug/references/tool-routing.md` for full instrumentation.

## Authored layout and canvas

For a detached copy, preserve the number and order of hidden siblings when
structural CSS depends on them. Replace confirmed invisible script slots with
inert empty templates, sanitize the entire copy and compare computed styles.
If identities differ, stop. The reviewed checkout implements these checks in
`scripts/extract/captured-layout.mjs`.

For a canvas, trace the backing size, CSS size, scale, transforms, compositing
and draw order across distinct states. Rebuild measured geometry in local code.
Keep unsupported operations unresolved. For the automated vector probe use
`scripts/extract/canvas2d-rebuild.mjs` only when available.

For wall clocks, verify the displayed time, timezone, second markers and
any scheduled theme at a boundary. Elapsed navigation time cannot supply
these values. The checkout includes `scripts/extract/clock-face.mjs`.
Keep controlled dates separate from fresh live visits.

## Scope and acceptance

Record viewport, reference URL and required interactions before grading.
Pin the same entry selector for recon and QA. Include forward and reverse
inputs in the reviewed transition plan. Keep candidate builds and captures in
separate directories with their source and asset hashes. A nominated build
needs fresh QA. See `docs/agent-cli.md` for reference motion targets, final QA,
candidate nomination and declared experiences. A standalone observation cannot
certify a whole clone.

## Repair and benchmarks

Freeze original evidence and a failing reproduction. Make one change at a
time and replay the affected interaction plus an unchanged control. Keep
rejected candidates and their deltas. Compare original revisits before
attributing a change to the build. For full runs use `docs/motion-repair.md`
and `docs/comparative-benchmark-run-procedure.md`.
