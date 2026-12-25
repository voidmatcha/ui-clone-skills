# Measure one element

Two transitions can finish in the same place at the same time and still look different.
In the [offline demo](motion-demo.html), the reference moves **25.23 px** in the
first 250 ms. The candidate travels **40 px**. Both reach 80 px at 500 ms.
Open the downloaded HTML in a browser, change the property to opacity, then
compare the middle and end samples. The candidate swapped the easing functions.

If the symptom is a late reveal, a stuck card or drift after a wheel event,
[choose a measurement by symptom](compare-website-animations.md).
For a local recording, [track a patch in one or two dimensions and compare it with a browser trace](compare-website-animations.md#can-i-estimate-easing-from-a-screen-recording-alone).

For nested GSAP motion, [inspect a pinned timeline in both scroll directions](compare-website-animations.md#how-can-i-inspect-a-pinned-gsap-timeline).

Open one guide for the symptom being investigated. Keep the same viewport, browser,
input sequence and declared sample times for reference and implementation. Preserve
reference repeats, missing observations and failures. These diagnostics cannot
establish whole-clone completion. See the [final QA requirements](../skills/ui-reverse-engineering/references/final-qa.md).

| Symptom or task | Read |
| --- | --- |
| One CSS property or element differs | [Element measurements](motion-element.md) |
| Hero, loader, reveal or return differs | [First entry and return](motion-entry.md) |
| A transition changes during continuous input | [Input sequence](motion-input.md) |
| It is unclear whether one exact path exists | The visual-debug guide `references/choose-measurement.md` |
| Repeated visits produce different behavior | [Repeat experiment](motion-repeat.md) |
| Clocks or recording windows disagree | [Timing evidence](motion-timing.md) |
| Cards differ after a scroll or reversal | [Scroll diagnostics](motion-scroll.md) |
| Canvas or WebGL differs | [GPU diagnostics](motion-gpu.md) |
| Validate the diagnostic tools locally | [Local controls](motion-checks.md) |
| Compare an isolated fix and detect regression | [Repair procedure](motion-repair.md) |

The section links below retain the earlier guide's addresses. Each opens the
corresponding section in its focused guide.

## Run from the checkout

When investigating this case, [read this section](motion-element.md#run-from-the-checkout).

## Audit first entry and return

When investigating this case, [read this section](motion-entry.md#audit-first-entry-and-return).

## Compare a continuous input sequence

When investigating this case, [read this section](motion-input.md#compare-a-continuous-input-sequence).

### Try a bounded local delay change

When investigating this case, [read this section](motion-input.md#try-a-bounded-local-delay-change).

## Repeat an input experiment

When investigating this case, [read this section](motion-repeat.md#repeat-an-input-experiment).

## Separating timing, scroll and GPU evidence

When investigating this case, [read this section](motion-timing.md#separating-timing-scroll-and-gpu-evidence).

### Compare event clocks

When investigating this case, [read this section](motion-timing.md#compare-event-clocks).

### Inspect native frames after an intro recording failure

When investigating this case, [read this section](motion-timing.md#inspect-native-frames-after-an-intro-recording-failure).

### Locate a scroll change

When investigating this case, [read this section](motion-scroll.md#locate-a-scroll-change).

### Diagnose scroll endpoints

When investigating this case, [read this section](motion-scroll.md#diagnose-scroll-endpoints).

### Rebuild one single-pass WebGL surface

When investigating this case, [read this section](motion-gpu.md#rebuild-one-single-pass-webgl-surface).

### Check GPU surfaces individually

When investigating this case, [read this section](motion-gpu.md#check-gpu-surfaces-individually).

### Inspect multi-draw WebGL motion

When investigating this case, [read this section](motion-gpu.md#inspect-multi-draw-webgl-motion).

### Follow WebGL through wheel motion

When investigating this case, [read this section](motion-gpu.md#follow-webgl-through-wheel-motion).

### Isolate WebGL frame order with a controlled clock

When investigating this case, [read this section](motion-gpu.md#isolate-webgl-frame-order-with-a-controlled-clock).

### Trace scroll writes and WebGL submissions

When investigating this case, [read this section](motion-gpu.md#trace-scroll-writes-and-webgl-submissions).

## Reproduce the local checks

When investigating this case, [read this section](motion-checks.md#reproduce-the-local-checks).

### Repeat local browser controls over two hours

When investigating this case, [read this section](motion-checks.md#repeat-local-browser-controls-over-two-hours).

## Optional headless shell

When investigating this case, [read this section](motion-checks.md#optional-headless-shell).

## Guard a repair against regressions

When investigating this case, [read this section](motion-repair.md#guard-a-repair-against-regressions).

### Run a bounded repair cycle

When investigating this case, [read this section](motion-repair.md#run-a-bounded-repair-cycle).
