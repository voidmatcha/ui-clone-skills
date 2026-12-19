# Compare motion clocks

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Separating timing, scroll and GPU evidence

Use fresh output paths. Keep a first reference visit, the implementation
and a second reference visit in that order. Report both comparisons and
the reference repeat separately. Preserve raw elapsed time even when an
event anchor explains a large difference. These probes are diagnostic.

## Compare event clocks

Run the collector for each URL with the same ready selector and native
wheel input. Choose a selector whose appearance identifies readiness on
the page. Use `--animation-selector` for a specific CSS animation or
transition. When several effects share a selector, specify the same
`--animation-name` or `--transition-property` on each visit. Other events
remain in `otherStarts`. Repeated starts of the selected effect stay
ambiguous. A JS timeline may never emit either event.

```bash
node scripts/extract/event-timing.mjs --url "$URL" --out visit.json \
  --ready-selector 'main[data-ready]' --animation-selector '.hero-title' \
  --wheel-after-ms 6000 --wheel-delta 640 --duration-ms 9500
python -m ui_clone.fast.event_timing reference.json candidate.json --out timing.json
```

Read signed candidate-minus-reference intervals for navigation, readiness,
animation start, wheel and scroll. Inspect 10%, 50% and 90% progress relative
to the trusted wheel event. Matching endpoints alone cannot establish easing.
Missing or repeated anchors and sparse samples stay unresolved.

## Inspect small-area motion

A switch or underline can move without changing enough pixels per frame to
set a timing anchor. For selector recordings, inspect `fineMotion.intervals`
in `ref-delta-timing-frames/.timing-clusters.json` and the corresponding
`impl-delta-timing-frames/` file. Frame numbers start at one. Compare each
interval with the input time, local crops and the rendered target properties.
Keep separate intervals visible, especially when a decoration keeps moving.

The diagnostic reuses the same RGB difference mask. Its minimum changed area
is one hundredth of the alignment threshold rounded up, with a four-pixel
minimum. An interval requires three changed samples, allows up to two repeated
frames between changes and ends at missing frames. Noise can still produce
activity. An empty list cannot rule out subtle motion. These observations
never set alignment, increase SSIM or turn an unmeasurable result into a pass.

## Inspect native frames after an intro recording failure

Use a new output directory. The paired command opens three isolated visits
in order, first reference, implementation, second reference. It uses the
pinned browser runtime and the Python environment on PATH.

```bash
node scripts/extract/native-frames.mjs --url "$REFERENCE" --against "$IMPLEMENTATION" \
  --duration-ms 6000 --out entry-stream
```

Open `entry-stream/comparison.html` beside its frame folders. Read
`comparison.json` for the full comparison. The navigation clock starts at
the document time origin. The second clock uses first contentful paint by
default. Pass `--ready-selector 'html.ready'` only for a shared state marker.
The interval from the last absence to the first match includes observation
uncertainty. An absent match leaves the second clock empty. The end of the
window stays fixed relative to navigation.

To compare motion after a particular transition begins, declare the same
target for all three visits before recording.

```bash
node scripts/extract/native-frames.mjs --url "$REFERENCE" --against "$IMPLEMENTATION" \
  --animation-selector 'h1 .line:first-child' --transition-property clip-path \
  --duration-ms 8000 --out title-entry
```

Use exactly one of `--transition-property` or `--animation-name`. For a
pseudo-element, name its host and pass `--pseudo-element ::after` or
`--pseudo-element ::before`. The CSS start clock requires one trusted start
on a unique matching element with zero elapsed time. Missing or ambiguous
starts leave the affected comparisons empty. The other clocks remain available.
Read signed onset differences on the navigation clock (right minus left).
The interval from the event timestamp to listener delivery contributes to
timing uncertainty. Aligning a transition does not erase its startup delay.
Read `views.event.startupLatency` for signed differences with delivery
bounds and the interval from readiness to the start event. Negative values
are possible when the event precedes readiness. The reference range spans
the observed visits only. Overlap does not establish matching startup.
When a local build simulates an external dependency, label the calibrated
mode, identify the earlier observations used, and keep a native local mode.
Measure both on fresh visits without tuning the model to those results.

The default grid requests a pair every 100 ms, including both endpoints
when aligned. Each visit supplies at most one distinct frame per point on
each clock. Time alone selects frames. A 25 ms bound covers the target and
both timestamp intervals. `strictMeasured` counts the subset within 8 ms.
`exact` counts pairs with no differing RGB pixels. Report the requested,
measured, strict and exact counts for **each** pair. A static match or a
well-aligned subset cannot establish the full transition.
For three visits, `allThree` counts points where all three pairs were
measurable together. `allStrict` requires all three pairs within 8 ms there.
Keep both counts over the full requested grid, including missing points.

Keep `receipt.json`, `frames.jsonl`, `observation.json`, `manifest.json` and
every raw PNG. The index excludes frames before document commit and first
paint, and after the declared window. The checker re-derives the index,
checks hashes and retains cadence gaps. A missing delivery can also mean
unchanged content. Browser delivery cannot certify every display refresh.

Omit `--against` for one capture. To re-score existing streams at a declared
cadence, keep a new report and record why the cadence changed.

```bash
python -m ui_clone.fast.native_frames entry-stream/ref entry-stream/impl \
  --repeat entry-stream/repeat --step-ms 100 --max-skew-ms 25 --out audit.json
```

The defaults are 1440 × 900 at DPR 1 and 512 MiB of PNGs per visit.
`--width`, `--height` and `--max-bytes` set explicit limits. Setting
`UI_CLONE_NATIVE_FALLBACK=1` for `video-motion-compare.sh` starts this
separate diagnostic when the splash recorder fails to start or stop, or
when a verified live recording fails the cadence check. The wrapper uses
the requested viewport and needs space for three fresh visits.
`capture-delivery-*.json` records browser and encoded frame counts when
the recorder provides a matching receipt. The difference measures extra
encoded slots. It cannot identify the exact frames held or certify native FPS.
Read `views.<clock>.unmeasuredReasons` in the diagnostic comparison or use
the offline viewer to distinguish missing samples on each side from timing
uncertainty. Keep the original denominator. The wrapper keeps its original
failure and the raw recorder log. An interrupted or resource-blocked run
does not start a fallback. Avoid sharing unreviewed raw captures or URLs.
