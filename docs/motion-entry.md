# Audit hero entry and return

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Audit first entry and return

Check hero entry on fresh visits before scrolling. Record the navigation
anchor, first paint, readiness and actual exposure intervals for onset,
intermediate poses and handoff. If capturing one frame delays the next,
mark the affected pairs unresolved. Use a separate screenshot-free frame
trace of the moving elements or fresh visits per target to isolate timing.
Keep late frames and reference repeats visible. A settled score cannot
establish entry timing, and element bounds cannot establish canvas pixels.

For a first-load hero, run a separate trace before using any scroll driver.
Pass an unused output path, a duration of 500–15000 ms and up to 12 unique
CSS selectors. The recorder uses the [motion browser runtime](motion-element.md#run-from-the-checkout).

```bash
node scripts/extract/hero-entry.mjs "$REFERENCE" "$CANDIDATE" \
  hero.json 4500 '.hero h1' '.hero .subtitle' '.hero .icon'
```

Read `omissions` before accepting a stationary end pose. The two reference
visits establish which properties changed. A stationary property, reversed
direction or large amplitude difference can flag an incomplete reconstruction
even when another property moves. Review `unresolved` separately. Interruptions,
sampling gaps, competing matches and unstable references can hide omissions.

When a target attaches late or a visit has a sampling gap, read
`observedWindows` alongside `omissions`. The recorder compares ranges on
the original DOMContentLoaded clock across both reference visits and the
implementation. A missing or replaced node, a hidden document or a gap
over 80 ms splits the window. Each shared window needs at least 200 ms,
five samples per visit and some visible evidence on each side. Check
`visits` for the actual intervals and exclusions. A smaller range describes
only the sampled motion. The onset and missing intervals remain unknown.

For a headline that appears to flip, check `tiltX` and `tiltY` in degrees,
`tiltOwner` and the recorded `perspective` distances. Opposite rotations can
produce identical rectangles. The trace recognizes a simple signed rotation
on the element or one ancestor. These are local angles. Multiple rotating
ancestors, independent CSS transform properties, scaling, changed owners and
chains deeper than 32 elements can leave the angle unresolved. Inspect the
rendered frames before attributing a visual difference to that transform.

For a settled one-way reveal, inspect `omissions.halfProgress`. Each visit
uses its own observed start and end values for geometry or opacity. The
crossing window includes sampling time. Compare the DCL-relative candidate
interval with **both** reference intervals and their spread. A delay can
remain even when the final distance matches. Missing or censored crossings
are unresolved. A midpoint cannot establish the full easing curve or the
time pixels were presented.

An entrance can start at zero degrees, hold a tilt, then return to zero.
The whole trace has no unique halfway point. Read
`omissions.returnHalfProgress` separately for the return phase. Each visit
must show at least three samples spanning 80 ms at the held angle and a
one-way return. Opposite signs flag a direction change. A timing finding
requires a reference envelope no wider than 80 ms and a candidate crossing
more than 80 ms outside it. An ambiguous half-turn, unstable owner or
inconsistent hold leaves the comparison unresolved. These diagnostics
cannot establish visual acceptance.

For a delayed reveal, place `--observe` before the selectors on a fresh run.
Use a separate visit for pixel capture. Both the frame probe and the optional
WebGL instrumentation can affect scheduling.

```bash
node scripts/extract/hero-entry.mjs "$REFERENCE" "$CANDIDATE" \
  observed.json 4500 --observe '.hero h1' '.hero canvas'
node scripts/extract/hero-film.mjs "$REFERENCE" "$CANDIDATE" hero-film 4500
uv run python scripts/extract/hero-film-score.py hero-film/audit.json film-scores.json
```

Match the original capture environment before comparing scores across runs.
For example, append `--timezone America/New_York --locale en-US` to the
film command when those settings were used for the earlier capture. With
neither flag the browser uses its defaults. The audit records the requested
settings and the observed timezone, language and preferred color scheme at
both ends of every visit. Check the rendered theme separately. A page can
choose its own daylight or night palette based on the local sunset. Keep
different profiles in separate directories and report each result.

Inspect `runs.*.readiness`, `runs.*.gpu` and `clocks.rows`. Each clock keeps
the observed onset interval and reference variation. Compare against
DOMContentLoaded, first contentful paint and observed font readiness. Keep
media offsets per visit when the media identity is unknown. Check unique
canvas IDs or provide a selector that uniquely identifies the same canvas
throughout each visit. Inspect per-visit IDs and identity issues. A draw or
a scalar `uniform1f` argument records a main-thread submission. The probe
cannot verify the applied value, GPU completion, worker rendering, decoding
or presentation. Mixed setters, relinks and lost contexts can invalidate
the series. Never fit the candidate's start time to its strongest score.

With `--observe`, inspect `runs.*.readiness.assetTiming` alongside CSS
animation events. CSS masks and off-DOM image preloads can delay a reveal
even when the visible media list is empty. The first 512 observed HTTP(S)
requests initiated by `css`, `img` or `image` retain start and response end
on the performance clock. Subtract the navigation DCL time before comparing
with DCL-relative events. IDs group repeated URLs within one visit only.
Check `supported`, `truncated` and the `omitted` count. A response end may represent
an error and cannot establish decoding, visibility or a causal trigger.

Use an unused film directory and a new score file. The three bounded CDP
streams retain raw PNGs and timestamps. The recorder allows up to four
extra seconds for document load and up to 1.5 seconds for a late paint
window. The targets stay fixed. A main-frame history update can finish
without a new load event. Check `receipt.sameDocumentStops` for those
updates. A stop without a matching same-document event cannot complete
a stalled navigation. Selection uses time alone. A frame
must be within 40 ms of the declared target, have neighboring timestamps
bracketing it within a 100 ms span and stay within 34 ms across visits.
Read the DCL and FCP results separately. The scorer checks the manifest,
frame hashes, sizes and timing support, then compares both reference visits
with each other and with the candidate. Count missing and invalid slots.
A sparse stream, capture limit or absent anchor can leave slots unscored.
Check `clocks.<clock>.activity` for changes between successive targets,
especially for particles where a blank canvas can score well. Compare
the spatial distribution and strength of changes against both references.
Invalid endpoints, reused frames, missing intervening frames and excessive
gaps withhold interval evidence. These uncalibrated diagnostics leave
AE/SSIM untouched. Even complete coverage cannot close motion QA.

For a loader removed from the DOM followed by a class-triggered reveal, add
`--handoff LOADER_CSS TARGET_CSS CLASS_NAME` at the end. Use stable selectors
that match before the class changes. Pass the class name without a dot.

```bash
node scripts/extract/hero-entry.mjs "$REFERENCE" "$CANDIDATE" \
  opening.json 6000 '.loader' '.hero h1' --handoff '.loader' '.hero' 'is-ready'
```

Read `runs.*.handoff.events` for attachment, removal and trigger observations.
`frameDelta` counts requestAnimationFrame callbacks from observed removal to
the trigger. A negative delta flags a trigger observed earlier. Zero can mean
both mutations arrived in one observer batch. Check `elapsedMs` separately.
These observations cannot count displayed frames or recover mutation order
within a batch. Missing events, replaced nodes, ambiguity and an already
active class yield a null delta with an issue. This optional observer adds
work during DOM changes. Use a separate visit for pixel measurements.

Check `handoff.visibility` after the trigger. `firstClear.afterTriggerMs` measures
the first sampled frame with the loader detached, hidden or offscreen and
the target in view. A CSS exit can leave the removal event missing.
Check `last`, `samples` and `clearFrames` for a return or a hidden ancestor.
A zero-size wrapper can still have visible children. A class change or a
visible box cannot prove the screen is clear. Verify exposed content in
timed frames and keep interrupted or replaced targets unresolved.
Restore the observed exit condition in the implementation. Never delete
a loader or force the final class to pass a screenshot check.

This diagnostic visits reference, candidate and reference again in separate
1440 × 900 contexts. In schema 2, read `runs.*.preDclSamples` followed by
`runs.*.samples` for each visit. The first array starts when the body is
available and retains up to 600 frames before DOMContentLoaded. The second
keeps the requested window starting at DOMContentLoaded. Check
`preDclTruncated` even if the later samples are complete. Both arrays use
the same signed `ms` clock. If the browser reported first contentful paint,
`afterPaintMs` also gives the time relative to that page-wide milestone.
Inspect `maxGapMs`, font state, visibility, node replacement and redirects.
Reading geometry can itself trigger layout. Keep a separate visual run.

Read `subjects[].visits` for the properties and time window of the first
observed change. The interval spans the previous sample start through the
end of the changed sample. `subjects[].timing.deltaMs` gives the candidate
window minus the envelope of both reference windows. A positive lower
bound means the observed change came later than both references. A range
containing zero leaves the order uncertain. Inspect `afterPaintDeltaMs`
separately. Differences between clocks can reflect page readiness. Neither
clock establishes when the selected element's pixels reached the screen.
Different changed properties, incomplete visits, unstable selectors and
sampling intervals over 80 ms through the first change prevent a timing
comparison. With no earlier samples, the interval from DOMContentLoaded
through the first completed read counts toward the same 80 ms limit.
Inspect each visit's `timingIssue` and retain the raw traces.
The `motion-observed` label describes activity only. A font swap, initial
layout or a change in the opposite direction can produce the same label.

For image-triggered entrances include the actual `img` selector. Compare the
first sampled `complete && naturalWidth > 0` (`firstImageReadyMs`) with the
start of each movement on the same clock. This observation cannot establish
the exact load event or when a decoded image was painted. Extend the trace
past the last scheduled stagger and repeat if `changedInFinal200Ms` is true.
A null tail flag means insufficient coverage. A quiet tail still cannot rule
out a delayed reveal. Preserve shorter traces and their original scores.
For CSS entrances inspect `runs.*.cssEvents` for matching selectors, including
starts, ends and cancellations. The event `name` is the CSS animation name or
transition property. Negative `ms` values indicate event delivery before
DOMContentLoaded. Check `cssEventsTruncated`, element identity and selector
uniqueness. For a loader handoff, capture removal and the next reveal trigger
on the same visit. A removed loader may have no observed transition end.
Count animation frame callbacks between the DOM changes separately from
elapsed milliseconds. Do not infer a fixed delay from a single recording.
An event timestamp describes dispatch, not presentation. If the reference
animates while the browser parses the document, restore its initial classes
in script-free markup before paint. Attaching those classes after a client
fetch or remount can delay the entrance even with identical CSS. Inspect a
small animated grid cell by cell because whole-page SSIM can hide its absence.
Locate the intended reveal in the samples before comparing its timing. An element's
box can intersect the viewport while a mask or overlay hides its pixels.
Missing targets, duplicate matches and stationary candidates need inspection.
For a vector hero select the actual SVG root (for example, `.hero > svg`).
`vectorChanges` counts visible sample intervals with observed SVG geometry
or paint attribute changes inside a fixed viewport. This signal can include
hidden paths and misses CSS-only movement and canvas rendering. Compare
the screenshot sequence separately and test pause and resume on scroll.
`motion-observed` means both sides changed within the sample window. It
certifies neither matching trajectories nor pixel fidelity. Use the observed
replay URL on both sides if the ordinary visit bypasses the intro, and retain
both experiments.

For a scroll-triggered reveal, measure first entry and return separately.

```bash
node bin/ui-clone motion "$REFERENCE" --against "$CANDIDATE" \
  --selector '.news .card[data-id="7"]' --driver timing-audit \
  --start-px 400 --end-px 800 --duration-ms 1200 --ready-wait-ms 2000 \
  --out evidence/reveal
```

Use a unique subject, a starting position before its trigger and the measured
active duration (150–4800 ms). The audit uses six fresh browser contexts,
two visits to the reference and one to the candidate for each of two modes.
It issues instant scroll jumps. Test wheel inertia separately. An optional
`--via-px` larger than the end position adds a jump past the target before
the first measured return. Reuse the same input history for comparisons.

| Evidence | Interpretation |
| --- | --- |
| Input response | Unpaused entry, reverse and re-entry. Compare elapsed time from each input, peak errors in document coordinates, and reference repeat variation. A one-shot reveal may stay still on return. |
| Native active pixels | Three live screenshots requested at 1/12, 3/8 and 3/4 of the duration. Inspect the shutter windows. The actual screenshot instant lies within each window. |
| Settled pixels | One additional screenshot requested 300 ms after the expected duration. A moving subject remains unresolved. |
| Aligned poses | Eight preselected samples under a controlled clock. The first three active opacity samples independently estimate each onset. This mode supports fresh zero-to-one scripted fades with a unique linear or quadratic ease-out fit. |

Open `motion.html` to select a frame and inspect the three images side by
side. `capture.json` retains the traces and setup. `motion.json` contains the
capture digest, tool manifest, first-change brackets, supported fits and
comparisons. Each frame uses the original RGB viewport plus a separate crop
covering all three observed subject bounds at that point. All three pairs
must have zero changed pixels for an exact frame. The summary keeps the
requested and measured counts, repeat stability and exact counts separate.

The audit has no overall match score. A measured difference can coexist with
missing coverage. Unsupported controlled playback, repeated reference drift
or a gap over 100 ms in a native trace can leave observations unresolved.
Neither an aligned frame nor exit code 0 certifies real-time playback or Fast QA.
