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
See `docs/compare-website-animations.md` and `docs/motion.md` for full examples.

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
