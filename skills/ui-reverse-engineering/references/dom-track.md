# DOM Track — Step 3

## Foundation

Before sections, preserve `tokens-<w>.json` as CSS variables/theme with source
`--names`, including html/body backgrounds. Keep font roles and `@font-face`
metrics, global assets, measured Lenis/Locomotive options, scroll-snap, keyframes
and CSS scroll/view timelines.

## Measured sections and states

Use `specs/<nn>-<slug>.json` element trees, non-default styles, verbatim text and
asset URLs. Inspect relevant rows. Write `.spec.md` only for a smaller handoff.
Include component, interactions, responsive evidence, exact motion, assets and
GPU mounts. Measure missing critical values or label gaps. Merge
`dynamicSectionStates.captures` and rebuild triggers/controls without original scripts.

Determine scroll, then click, then hover control models. Record before/after
styles, duration/easing, watched elements versus callback targets, and
transforms/scales/highlights/counters at entry, mid-scroll, exit and reversal.
Separate progress from time, remeasure bounds after fonts/media, reserve unseen
positions/wheel inputs, and compare trajectories plus settled frames. Preserve
carousel wraparound, slide/phase, autoplay and input. Identify sticky wallpaper
by its container and active offset.

Native WAAPI needs timeline binding, typed time, range, offsets and effect/interval
easing. Missing fields remain gaps. When handling text reveals preserve
[clipping ancestors and moving lines](field-guide.md#motion-targets).
When handling overlays, dependent controls, consent or pointer effects apply
[interaction lifecycle evidence](interaction-lifecycle.md), including native reset
and interrupted transitions. A successful command does not prove state.
Save observed header/hover/other obligations as `runtime-state-spec.json` with
viewport, native action/reset, selector, computed properties/attributes and capture
path for [bounded replay](motion-recordings.md#source-observed-runtime-states).

## Build and assets

Group shared layout/state. Verify risky load/input/navigation early and prioritize
missing behavior. Isolate independent builders in subtrees/worktrees and verify
typecheck/build. GPU mounts preserve id, box, z-index and pointer-events.

Label asset tiers and report counts. Try REAL downloads first (`src`, `srcset`,
video, background). RECONSTRUCT measured SVG/gradients or GPU effects. CAPTURED
composites need DOM over wallpaper or a clipped active-offset region. PLACEHOLDER
blocks/posters require failure of earlier tiers. Logos, brand marks, product
screenshots and people photos permit REAL or PLACEHOLDER, never generated lookalikes.
Never clone from screenshot guesses, approximate measurable values, replace shaders/3D with HTML, freeze animated
video/SVG, or substitute click controls for scroll-driven behavior.
