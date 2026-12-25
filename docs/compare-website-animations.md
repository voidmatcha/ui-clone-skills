# How do I compare scroll animations on two websites?

Use UI Clone Skills to compare the same element on a reference page and a
rebuild. First find out what drives the motion. A header that slides away
after a scroll starts has a **time curve**. A card that follows the scrollbar
has a **position curve**. To check how a page feels under the mouse wheel,
replay the same inputs and measure where the page actually goes.

## Which measurement fits the symptom?

| What looks wrong? | What to align | Start here |
| --- | --- | --- |
| A header takes the wrong path between matching endpoints | Elapsed time after the trigger | [Timed CSS response](motion-element.md#run-from-the-checkout) |
| A pinned card appears too early | Actual position of the scrolling element and the pin boundaries | [Scroll progress](motion-element.md#run-from-the-checkout) |
| Smooth scrolling drifts after a direction change | Wheel events, travel over time and final offset | [Continuous input](motion-input.md#compare-a-continuous-input-sequence) |
| A hero skips the entrance on a second visit | Fresh navigation, first visible frame, dependency readiness and reload | [First entry and return](motion-entry.md#audit-first-entry-and-return) |
| A hover only works after opening a menu | The same open panel, reachable target, entry and exit | [Hover preparation](agent-cli.md#reaching-a-hover-target) |

## Can I try this without a live site?

Yes. From a [configured checkout](../README_detail/install.md#use-the-cli-from-a-checkout),
run the local fixtures with a new output directory.

```bash
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
```

Open `tmp/motion-controls/benchmark.html` and inspect the easing case. Both
labels travel 80 px in 500 ms. At 250 ms one has moved 25.23 px and the other
40 px. The 21 samples in the [interactive report](motion-demo.html) show why
changing the duration alone would leave a visible discrepancy.

![Both labels end at 80 px, with a 14.77 px gap halfway through.](motion-example.svg)

These fixtures test detection of known changes to one CSS transition. The
[local results](motion-pilot.md) describe the scope of that experiment.

## How do I test my own pages?

Set `REFERENCE` and `CANDIDATE` to page URLs you can inspect. Replace
`.site-header` with a selector for one visible element on each page.
Choose a scroll range that crosses the trigger. Keep the viewport, fonts,
motion preferences and starting UI state consistent.

```bash
node bin/ui-clone motion "$REFERENCE" --selector '.site-header' \
  --against "$CANDIDATE" --start-px 0 --end-px 200 --out evidence/header-time
```

For a scroll-linked effect, measure at settled positions. Check that the
page scrolls through the chosen range. A nested scrolling panel can move
while the window stays still.

```bash
node bin/ui-clone motion "$REFERENCE" --selector '.card' \
  --against "$CANDIDATE" --mode scroll-progress \
  --start-px 0 --end-px 800 --out evidence/card-position
```

Open `motion.html` in each output directory. Check `motion.json` for the
settings and repeat observations. Use fresh directories when you rerun.
If the reference visits disagree, investigate loading, video phase, scroll
restoration and sample gaps before changing the implementation.

## What if SSIM is 1 but the animation still looks wrong?

SSIM measures the images you supplied. Matching a settled frame leaves
the trigger, intermediate path and response to input untested.

1. Record the first visit before a scroll sweep consumes a one-shot reveal.
   Keep the original timestamps and the times relative to the trigger.
2. Compare the same planned samples on both pages. Keep late and missing
   frames visible. Selecting the closest-looking frame can hide a delay.
3. Replay the interaction at native speed, including interruption and reversal.
   A paused animation isolates the shape of the curve. Native input tests
   whether that curve starts and stops at the right time.
4. [Check the repair](motion-repair.md#guard-a-repair-against-regressions) against
   both reference visits and the previous implementation. Report the largest
   intermediate difference, the final offset and any unmeasured states.

Use [final QA](agent-cli.md#final-qa) for the implementation as a whole.
One matching element cannot certify a page.

## Can I estimate easing from a screen recording alone?

Yes, for a distinct patch translating along one or both axes. Trim a local clip
to the motion window. Pick a distinctive, textured part of the moving
element that is already visible in frame zero. For example, if a label
starts at (2, 0) and its text occupies 100 × 20 encoded pixels, run this
from a checkout with FFmpeg and ffprobe on your PATH.

```bash
uv run python -m ui_clone.fast.video_motion label.mkv \
  --axis y --box 2,0,100,20 --out evidence/label-video
```

Open `video.html` and move the sample slider. The line shows displacement
from the starting position. The optional curve label is the closest of
`linear`, `ease`, `ease-in`, `ease-out` and `ease-in-out` over the supplied
window. It needs at least ten samples, 12 CSS pixels of monotonic movement,
a residual within 5% of travel and a 0.5 px lead over the next fit. Trimming
changes the result. A recording alone cannot identify the authored function,
spring constants, library or DOM.

To estimate easing, a spring or multiple motion segments, use the
[local curve fitter](../skills/visual-debug/scripts/motion-fit/README.md) on the same recording.

```bash
node bin/ui-clone fit-motion evidence/label-video/video.json
```

Read `selected` for the suggested playback curve. A `windowed` result
includes idle time in its CSS. Inspect `windowed.active` for the moving part
and `windowed.reasons` for uncertainty. A `steps` result needs repeated
plateaus and an observed final jump. An accurate replay can have several
plausible control points.
Inspect `validation.status` and `validation.worstMs` before reusing a fit.
An unstable fit can agree at both endpoints. Record more frames between
`validation.worst.previousMs` and `validation.worst.nextMs`. Compare the
pooled error with `validation.nonEndpoint` when long pauses dominate.
This second statistic excludes positions equal to the first or last position.
A `spring` estimates stiffness and damping per unit mass under a
zero-initial-velocity model. A `segments` result keeps separate movements
and holds in `segments.parts`. Pass `--axis x` or `--axis y` for XY reports.
For `independent-leg-easing` in `segments.reasons`, compare each part's
start time and position with observations on both sides of the join.
`estimated-boundaries-vary` indicates a partition or timing change during
validation. Preserve the original clock when you remeasure that interval.
For a recording split into training and reserved frames, run
`node bin/ui-clone fit-motion train.json --holdout between.json`. Keep
the original time origin and reserve at least one point inside each
training interval. If the sample times were chosen in advance, add
`--schedule times.json`. Store the two lists as
`{"fit":[0,20,40],"holdout":[5,15,25,35]}` in milliseconds. Build the plan
before capture so a dropped observation cannot silently change the test.
Recheck the suggested CSS in the browser as well.

For one seekable reference, use
[`fitSeekableMotion`](../skills/visual-debug/scripts/motion-fit/guide/clocks.md#fit-a-seekable-reference).
It measures positions at known keyframes and reserves midpoints before
fitting. Compare the fixed `reserved.comparison` with the combined
`fit.holdout.comparison`. Retain any miss inside `segments.jumpBrackets`.
For saved training observations, `--keyframes frames.json` accepts a sorted
array of measured timestamps in milliseconds. For independently recorded
runtime times, use `--source-keyframes frames.json` instead. Compare
`sourceTiming.validation` with the original `validation` on the same
positions. Preserve unresolved jumps and the separate holdout score.
For an isolated Web Animation, [probe its clock](../skills/visual-debug/scripts/motion-fit/guide/clocks.md#inspect-the-clock-at-an-exact-jump)
and pass `--source-clock clock.json`. Compare time-only and progress-assisted
predictions on the same positions. Track the cost of extra timing probes.

For a paused, seekable pair, use the checkout's
[`probeMotion` example](../skills/visual-debug/scripts/motion-fit/guide/checking.md#check-motion-between-frames)
to investigate a brief jump between scheduled frames. Keep the planned
times and give both tracks the same extra requests. Include keyframe times
from moving ancestors if they share that clock. Save the peak, request
order and any contradicted rate assumption separately from the original
test. A recording alone cannot supply new measurements.

### What if the patch travels diagonally or overshoots?

Use a single two-dimensional search for each timestamp. For example, on a
300 × 160 recording of a badge starting at (24, 20), keep the whole path
inside the fixed search rectangle. Both boxes use absolute encoded pixels.

```bash
uv run python -m ui_clone.fast.video_motion badge.mp4 \
  --axis xy --box 24,20,36,22 --search-box 16,10,270,138 \
  --out evidence/badge
```

One slider moves both charts together. Each point comes from the same
matching patch. A missing or ambiguous match leaves both coordinates
unknown. The default search covers the full frame. Crop the search to
at most 160,000 pixels per frame and 24 million across the decoded clip.

When the patch starts from rest, crosses its final position repeatedly
and settles, inspect `axes.x.spring` and `axes.y.spring` in `video.json`
(or `spring` for a single axis). The fit uses actual presentation times.
It requires at least 40 samples, four crossings, sufficient displacement
and a stable tail. Each axis is fitted independently. Estimates include
natural frequency in rad/s, damping ratio, stiffness and damping per unit
mass, and residuals in CSS pixels. A null fit is inconclusive. Keyframes
can imitate a spring, and the recording does not reveal the mass.

### How do I compare video with a browser trace?

Record the same element with the timed `motion` command above. Use the same
viewport and starting event. Supply the recording's device pixel ratio if
one CSS pixel spans multiple encoded pixels. The box always uses encoded
`x,y,width,height` before rotation or scaling.

```bash
uv run python -m ui_clone.fast.video_motion label.mkv \
  --axis y --box 2,0,100,20 --motion evidence/header-time/motion.json \
  --arm reference --out evidence/label-comparison
```

Choose `--arm candidate` to measure against the rebuild's recorded path.
The dashed line interpolates the selected bounding box's displacement at
each frame's presentation timestamp. Frame zero corresponds to track time
zero. No time shift or extrapolation is applied. Even a one-frame capture
delay can create a large residual during fast travel.

- Use a local MP4, MOV, WebM, MKV or GIF with 3–600 frames, at most 256 MiB
  and up to 4096 pixels per side. Keep the patch at least 4 × 4 pixels and
  the one-axis search strip within 160,000 pixels.
- Check `video.json` for SHA-256 digests, timestamps, correlation peaks,
  unmeasured samples and the worst paired error. Repeated patterns, low
  contrast, occlusion, scale changes and movement off the chosen axis can
  defeat tracking. Inspect the clip to confirm target identity.
- Exit 0 means the measurement was recorded. Exit 1 preserves unresolved
  evidence, including time gaps above 80 ms and unequal recording windows.
  Exit 2 indicates invalid inputs or a recording error. These diagnostics
  never certify a clone.

## How can I inspect a pinned GSAP timeline?

When a page exposes GSAP and ScrollTrigger, inspect the trigger range,
pin geometry, scrub setting, nested timing and playback progress on the
same forward and return path. Choose positions that both pages can reach.
Use a fresh output path for each run. The following example uses Bash.

```bash
tool=scripts/extract/scrolltrigger-timeline.mjs
node "$tool" capture --url "$REFERENCE_URL" --positions 0,400,800 \
  --return --settle-ms 250 --out reference-timeline.json
node "$tool" capture --url "$CANDIDATE_URL" --positions 0,400,800 \
  --return --settle-ms 250 --out candidate-timeline.json
node "$tool" compare --reference reference-timeline.json \
  --candidate candidate-timeline.json --out timeline-diff.json
node "$tool" reconstruct --input reference-timeline.json \
  --sample-index 0 --out timeline-factory.json
```

With a complete sample, inspect the generated `code` in the reconstruction
report. A `ready` factory takes the application's GSAP, registered ScrollTrigger
and rebuilt DOM root. Review it before importing it as local source. Restore
the initial styles first. Check target identity again on a second visit,
especially for a class that was unique on the first visit. The factory
preserves literal tween values, relative child positions and trigger
settings. Dynamic ranges, callbacks, unresolved targets or incomplete
observations can yield `blocked`. Keep those issues and reconstruct the
missing behavior separately. Compare rendered motion after mounting.

Compare a second reference visit to estimate repeatability. Read
`differences`, `unknown` and `issues` together. Missing public getters,
ambiguous targets, unexposed easing and different plans limit the
comparison. This probe scrolls the window programmatically at 1280 × 800.
It cannot establish native wheel behavior, visual parity, authored
parameters hidden inside a bundle or whole-site completion. Check the
rendered transition separately with [timed motion](motion.md).
