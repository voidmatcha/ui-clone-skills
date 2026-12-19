# Measure one element

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Run from the checkout

Use Node 20+, npm, uv and system Chrome. Run `npm ci --ignore-scripts` in a
fresh checkout. The Node wrapper uses the package-local browser tools and
the project's Python lockfile. To select another Chromium executable set
`UI_CLONE_CHROMIUM_PATH`. The motion command needs no server registration.

```bash
node bin/ui-clone motion "$REFERENCE" --selector '.site-header' --out evidence/header
node bin/ui-clone motion "$REFERENCE" --selector '.site-header' \
  --against "$CANDIDATE" --start-px 0 --end-px 200 --out evidence/comparison
```

Each output directory must be new. Omit `--out` to allocate a directory under
`tmp/ui-clone/`. The selector must identify one visible node on each page.
Use pages you can inspect. URLs, selected text, and measurements can be sensitive.
Keep the evidence local unless you have reviewed it for sharing.

| Input | Command options | What the samples mean |
| --- | --- | --- |
| Timed CSS response to a scroll jump | `--mode scroll-action` (default) | A fresh animation on the selected element is paused and sampled against its active time window. |
| Scroll-linked position | `--mode scroll-progress --end-px 800` | The element is measured at settled scroll positions. Use `--transport lenis-wheel` for the supported Lenis path. |
| Script-driven timed response | `--driver virtual-clock --duration-ms 960` | A controlled clock advances over an explicit 320–4800 ms window in multiples of 320 ms. |

The default viewport is 1440 × 900. Set `--width`, `--height`, and
`--ready-wait-ms` for a different setup. Repeated page loads can trigger rate
limits. Stop on blocked or invalid responses. The recorder checks two independent
reference contexts before comparing a candidate. Changed identity, unstable
references and unsupported transforms leave the comparison unresolved.

Open `motion.html` for the trajectory and sampled deltas. Read `motion.json` for
the settings, recorder identity, reference digest, timing observations and
comparison details. The tracks cover X/Y translation, opacity, clip path,
background color, height, position and bounding box at 21 points. A fully aligned
comparison has 147 property and box pairs. There is no partial-credit pass.

Each box now includes the target's computed `visibility` and `zeroOpacity`,
which checks for exactly zero CSS opacity on the target or any ancestor.
A child can override inherited visibility. A child's opacity of 1 cannot undo
a parent's opacity of 0. Scrub the timeline to inspect both values. They
share one comparison with the box geometry at each sample. Matching fields
cannot dilute other differences. These flags alone cannot qualify a stationary
track as motion or prove that a box painted. Legacy recordings without these
fields compare only to each other. Re-record both sides for new coverage.

Different action durations can be observed even when the time grids cannot be
paired. In that case the chart keeps each original time axis and hides unaligned deltas.

A candidate with no fresh animation is normally unmeasurable. A narrower
diagnostic can establish a difference when the same element starts in the same
state, reaches the requested scroll position and stays unchanged in every
observed frame through the reference duration plus one second, while the
reference ends at a distinct translation or opacity. At least ten frames are
required, with gaps of at most 100 ms from the scroll through the last sample.
If an animation starts after the initial ten frames but within that window, the
result is `unmeasurable`. The report cannot distinguish a later start beyond the
window from a permanently still element. It records frame times and the
starting state without assigning a replay score.

The recorder bounds real-time scroll-action sampling to nine seconds per page
and individual scroll-progress frame reads to three seconds. A timeout yields
`unmeasurable` even when the browser reports that the page is visible. Startup,
navigation and shutdown are separate from these limits.

Simple two-keyframe effects with linear keyframe easing and nonnegative delays
also produce a [DESIGN.md](https://github.com/google-labs-code/design.md) motion
fragment. It describes the reference timing only. Keep the original JSON for
compound effects and triggers. The export never modifies an existing design system.

| Exit | Result | Next action |
| --- | --- | --- |
| 0 | `observed` or `match` | Keep the evidence for this selector and input. |
| 1 | `different` | Inspect measured differences before editing. |
| 1 | `unmeasurable` | Resolve the missing or incompatible observation and capture again. |
| 2 | Invalid request or execution failure | Check inputs, output path, browser and dependencies. |

These results are diagnostics. They cannot authorize completion. Scroll jumps
do not determine the exact trigger threshold, and controlled replay does not
measure real-time smoothness. Verify native interaction, rendered pixels, media
and other applicable states separately.
