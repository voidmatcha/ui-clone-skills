# Diagnose scroll transitions

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Locate a scroll change

```bash
node scripts/extract/scroll-observations.mjs --url "$URL" --selector '.card' \
  --positions 0,400,440,460,465,470,480,520 --return --settle-ms 300 \
  --out scroll.json
python -m ui_clone.fast.scroll_inference scroll.json --out scroll-report.json
```

Check requested and actual positions first. Inspect transform origins,
clipping, insets and opacity on both legs. Resample between the last
unchanged point and the first changed point to narrow a bracket. Report
the remaining range. Position sampling cannot measure native wheel inertia.

Dense scroll captures wait 0.45 seconds per position by default. A card
with a 300 ms delay and 500 ms entrance may still be moving then. Check
the animation end on both pages and repeat the reference. For a separate
endpoint diagnostic, choose a fixed wait from those observations before
looking at candidate scores. Use a fresh output directory.

```bash
SCROLL_SETTLE=1.0 bash scripts/verify/video-transition-compare.sh \
  "$SESSION" "$REF_URL" "$IMPL_URL" "$NEW_DIR" scroll
```

For a gated page also set `UI_CLONE_SCROLL_QA` to the matching QA report and
`UI_CLONE_ENTRY_SELECTOR` to the reviewed button. The manifest records the
requested wait in seconds. Changing it restarts a partial sweep. A longer
wait can miss a transient error or allow an earlier card to disappear, so
keep the original score and compare the entrance separately.

## Diagnose scroll endpoints

Use a narrow, visible selector and a new directory. Choose the approach
position and the fixed wait before measuring. Omit `--from-y` to start at
the page's initial position. The probe requires Node, Playwright Core and
Chromium. Set `UI_CLONE_CHROMIUM_PATH` for a local browser binary.

```bash
python -m ui_clone.fast.scroll_settle "$REF_URL" "$IMPL_URL" \
  --selector '.card' --from-y 920 --positions 1460,1480,1500 --return --wait-ms 450 \
  --out "$NEW_DIR"
```

Check the final destination first. An unexpected redirect invalidates the visit.
Review the destination before using it in a separate run and retain the failure.

If the page moves while `window.scrollY` stays at zero, inspect the element
whose `scrollTop` changes. For a native inner scroller, add for example
`--scroll-root '.page.lenis'` after verifying the same selector on both pages.
The approach, stops and return then use that container's vertical offsets.
The probe pins one visible scrollable element per visit and records its
dimensions, offset and outer window coordinates in `scrollRoot`. A missing,
replaced or ambiguous root, an unreachable position or a moving outer window
leaves the affected comparison unresolved. This mode does not cover
transform-only virtual scrolling. Compare the loader separately before
delaying input with `--ready-ms`.

For a click-to-enter page, add `--qa "$QA_REPORT" --entry-selector 'button.enter'`
after reviewing that button. A saved report alone cannot authorize a click.
Use the same viewport as the original run. Repeat `--selector` only when
all selected targets should be on screen at every requested position.
For artwork with `pointer-events: none`, add `--inspect '.artwork'` alongside
a required visible target. The extra layer must reach the same quiet window.
It cannot satisfy a hit test for the primary target. Its visibility remains
unverified. Inspect combined opacity on the layer and its parent before
attributing a residual to nearby text.

Inspect `report.html` offline. Each original, clone and original revisit
preserves the fixed PNG and its capture interval. Chromium captures the
compositor surface with fast lossless PNG encoding, without waiting for
fonts. Check `fixedAssets` for pending fonts and image counts on either
side of the screenshot. Image counts include offscreen content.

Check `points[].fixedTiming` before comparing fixed pixels. All three
intervals must start no earlier than 5 ms before the requested wait and
end no later than 100 ms after it, within the visit timeout. The browser
waits on the command clock and takes the first reading in the same task.
The host bounds that wait and reports transport overhead separately.
The three intervals must also share at least one instant (`commonMs`).
For example, at a 450 ms wait, 450–470 ms and 510–530 ms fit the window
individually but have a 40 ms gap. A `disjoint` or late comparison keeps
its raw pixels and stays unresolved even with zero changed pixels.
Overlap still leaves the exact compositor time unknown.

A second PNG records the first quiet endpoint observed after the fixed
capture. By default, each
target must remain unchanged for 140 ms over at least three animation frames
with loaded fonts, a positive opacity, a visible hit-test point and no pending
or active animation on itself, its ancestors or descendants. The probe checks
both sides of the screenshot. A hidden, replaced, missing or continuously
animating target can leave the diagnostic incomplete at the 3200 ms deadline.
Use `--quiet-ms` and `--timeout-ms` to declare a different window in advance.

Read `report.json` and each visit's `observation.json` for the measured
intervals, animation history and target samples. Compare all three pairs
of unmasked RGB screenshots. Check the original revisit first. If only the
fixed sample differs, inspect the entrance trajectory. If the endpoint
still differs, check signed box deltas and changed CSS properties. The
report counts changed pixels inside the union of shifted or resized target
boxes once and shows how many remain outside. A spatial overlap cannot
establish causality.

Check `pixelAgreement` when all three images are available. It separates
locations where both originals agree and the clone differs from those
where the originals vary. At the latter locations the clone can match only
the first, only the revisit, or neither. The pairwise scores still use
every pixel. Two visits cannot establish long-term stability.

Inspect `uniformRGB` for each captured image. A single color can be an
intentional loading state. Even exact equality then says nothing about
the detail revealed later. Compare subsequent frames with visible content.
A spinner can leave a nearly solid frame. `revealCheck` reports an exact RGB
color covering at least 99% of the implementation when neither original has
a color covering 90%. It requires all three frames and leaves scores unchanged.
Verify [loader exit and content reveal](motion-entry.md#audit-first-entry-and-return),
ancestor opacity and renderer startup. A sparse frame alone proves no cause.

Use `localDifference` to locate the 72 × 60 region with the most differing
RGB pixels where the two originals agree. Small viewports cap each
dimension. The search checks every placement and breaks ties by top, then
left. The denominator includes the entire region, including pixels where
the originals differ. A null value means no such mismatch was found.
An absent field means the measurement is unavailable. This location helps
guide inspection without inferring severity or changing the score.

When transferring motion across visits, keep node IDs local to their
document. Verify the target's ancestor path, role, content and unique
identity again. Inserted siblings or a different hydration order can shift
an entire list of indices. Keep ambiguous targets unresolved.

For matching endpoints, check `animationDifferences` before comparing
the trajectory. The probe groups sampled effects on each target, its
ancestors and its descendants. It compares declared timing, playback
rates and easing at up to 32 keyframes. Read `countDifferences` separately.
For example, a variable stagger may change both original delays while
each visit still records one opacity transition. Zero such observations
in the clone merit a trajectory check. Counts describe samples, so a
missing observation alone cannot prove that the effect never ran. A changing declaration,
ambiguous target or sampling gap over 100 ms can leave the comparison
unresolved. For unique matching declarations, compare the windows from
the previous sample to the first observation. A later window can flag a
delayed trigger even when the durations match. These windows cannot prove
exact onset. Short effects may fall between samples. Use frame evidence
to assess motion even when this list is empty.

For a follow-up property trace, keep the command clock and the first
trusted input event clock separate. Pick a common grid before comparing
visits. For instance, compare the first two seconds of an opacity reveal
at 60 Hz, using linear interpolation only between two real samples at
most two frames apart. Report missing slots, the original revisit error
and the error against each original. Call these interpolated property
values. They cannot supply missing screenshots. A smaller error after
event alignment can indicate input delivery jitter. Keep the command
result and never search for a shift that maximizes the score.

For wheel reversals, listen continuously from before the first input
through the last settle window. A transition can start on the way down
and finish between inputs or on the way back up. Match events by node,
pseudo-element and property. Keep cancellations, overlapping runs and
unpaired starts or ends explicit. CSS `elapsedTime` and the time between
callbacks measure different intervals.

For a menu or card inserted or removed by script, inspect `earlyPresence`.
It compares selector counts at the first three animation frame callbacks
after scrolling. Each visit keeps the sample times in `earlyFrames`.
Counts include transparent or covered boxes with positive dimensions
in the viewport. A count difference can expose a one-frame mismatch even
if both screenshots match. It cannot prove painted pixels or rescue an
incomplete endpoint. Missing samples stay unresolved.

When both visits start with an empty slot, check `boxArrivalDifferences`
for elements added after the first three callbacks. A script can insert an
element without triggering a CSS animation. For a completed observation,
each window ends at the first in-viewport sample and extends back by that
visit's largest frame gap, bounded by the scroll command. The report checks
whether the two original windows overlap before flagging the clone as
earlier or later than both. It skips unmatched targets, different scroll
positions and gaps over 100 ms. Overlap leaves timing undecided. Transparent
or covered boxes count here too. Verify visible motion separately.

If an endpoint is missing, read `endpointBlockers` alongside the visit
issue. A zero combined opacity, an unconfirmed hit test and an active
animation call for different follow-up checks. Keep the original request
in the report when narrowing a selector for a separate measurement.

A fixed wait after each scroll does not fix the age of the page. A slow
screenshot or a long settle can push the next input back. Check
`points[].fixedClock` alongside `fixedTiming`. The first compares all three
visits on the document clock. The second checks the scroll-relative
intervals. A scheduled run also requires a shared document interval.
`fixedClock.entryPhase` reports the intervals since the trusted click
on the reviewed button, if used. Check that clock for animations triggered
by entry. When those intervals are disjoint or missing, the entry phase
remains unverified even if scroll timing agrees. Use `documentPhase`
for motion driven by the age of the page. Never switch origins after
seeing the images to obtain a closer match.

For autonomous motion, use `--cadence-ms auto` on a separate sweep. This
reserves the endpoint timeout plus 1,000 ms between inputs on all three
visits. With the default timeout the interval is 4,200 ms. The plan records
the resolved interval before launch. Check `documentTiming.withinWindow`
against `documentTiming.total`. The zero-based `unresolved` list includes
missing steps. These counts cover clock alignment only.

To match a specified input rate, use a number such as `--ready-ms 3600
--wait-ms 520 --timeout-ms 1900 --cadence-ms 2500`. This schedules scrolls
3,600, 6,100 and 8,600 ms after DOMContentLoaded, regardless of how quickly
the last endpoint settled. Scheduled visits can observe assets still loading.
Inspect `fixedAssets` and allow time for any reviewed entry action and the
initial approach before the first slot. A scheduled visit with either step
still waits for page load. A reviewed button can appear during the remaining
time before the first slot. It must stay absent after entry at each scheduled
input. A sweep without cadence retains its
post-load wait and can sample a different document age on each visit.
Leave room for the endpoint
and capture overhead between slots. A missed slot stays incomplete.
The tool preserves each late frame and the next original deadline.

The document check allows at most 50 ms between the three scroll commands
and 100 ms from the earliest screenshot start to the latest finish.
Scheduled commands must also fall within 5 ms early to 50 ms late,
and screenshots within 5 ms early to 100 ms late relative to the
requested sample. A common document time cannot establish equal video
phase, the same animation start event or matching pixels.

For a card that disappears and returns, inspect three parts of the same run.

1. `points[].selectorStates` checks the same selector immediately before and
   after the fixed screenshot. It distinguishes CSS hiding, zero size,
   offscreen movement, zero combined opacity and hit-test results. A detached
   node left the document. A selector-lost node remains connected. A selector
   that never identified a node cannot establish either event. A missed hit
   test can also reflect pointer settings.
2. `stateTransitions.events` includes adjacent steps and every intervening
   stop on a return path. For example, a card can go from hit to detached
   and back on the original while the clone only changes opacity. A changed
   tag or text, a remount, multiple matches, an unstable screenshot or a
   missing stop leaves that path unresolved. Visit-local node IDs must stay
   consistent within each document.
3. `points[].timeGrid` can expose a temporary disappearance between the
   scroll command and matching screenshots. It compares 50 ms ticks strictly
   before the requested wait, up to two seconds or 240 animation frames.
   Two consecutive callbacks must bracket the tick with the same box state
   at the exact requested offset. Positive means an in-viewport box above
   zero combined opacity. No box includes CSS hiding and offscreen movement.
   A transition inside the bracket stays unknown. Runs group consecutive
   ticks, without interpolation, time shifts or a best-frame search.

These checks require three visits, a verified fixed image per visit and
reliable sampling. Callback gaps above 100 ms leave the sample unresolved.
If a target exceeds 8,192 UTF-16 code units or 8,192 descendant nodes,
select a smaller child in a fresh run. The affected selector stays
unavailable and blocks the endpoint. Sibling measurements remain visible.
Inspect `reference-varied` before attributing a difference to the clone. Matching
sampled states can coexist with different easing, clipping, occlusion or
pixels. An exit can be informative while the endpoint remains incomplete.

For scroll-driven video, pass a unique video selector to `--inspect`.
Compare `points[].videoStates` across outbound and return positions before
adjusting opacity. A transparent video can still be playing. Check playback,
loop, rate, readiness and dimensions separately. `heldTime` compares seconds
only when all three videos stay paused and keep the same time through their
individual captures. A seek in progress leaves the result unresolved.
Matching player state cannot identify the displayed frame or media content.

For a fractional text shift, select the parent and its inline child.
`textRuns` reports UTF-16 lengths of the parent's leading text nodes and
the text nodes immediately preceding the child. A length change from
`[6, 1]` to `[7]` with identical text can indicate a merged separator.
The probe checks contiguous runs up to 64 nodes and 8192 code units.
Verify [text boundaries](../skills/ui-reverse-engineering/references/css-preservation.md)
after insertion or hydration before adjusting CSS.

Use `--return` with 2–12 increasing or decreasing offsets. The example visits
1460, 1480, 1500, 1480 and 1460 in order on each page. The approach at 920
is outside the comparison. Use step numbers to find individual visits to
the same offset. For an open card, check the intermediate box even when both
ends match. A document-anchored card moves up by the scroll delta. A
viewport-fixed card stays put.

Read `history` for changes between adjacent endpoints and for state changes
on returning to a position. Node identity is local to one visit. Reordered
or replaced nodes can make a comparison unresolved. Check gaps before
describing a path. Two measured endpoints can agree across a gap while the
motion in between remains unknown. If a decorative layer becomes fully
transparent, retain the incomplete observation and probe the visible card
separately. A matching displacement can coexist with a constant offset.
Check absolute boxes, pixels and the independent reference revisit too.

Trace the actual trigger before fitting a reveal threshold. For example,
an observer may watch a label and reveal adjacent artwork. Check its root,
margin, thresholds and callback branch in the source. Identify the element
that changes separately. Check whether the observer stops watching after
entry, then test both directions at offsets withheld from the initial fit.

For an instrumented recon, read `motion.json` → `intersectionObservers` for
the initial load. For subsequent scrolls, check the matching sweep's
`intersections` status in `recon.json` and open its `intersections.json`.
Every viewport reload has its own node IDs and time origin.
Use `targetRecords` to distinguish repeated selectors. Match their IDs to
`deliveries[].entries` and the same visit's animation starts. Each entry
has its own observation time, box and root bounds. The callback can run
later at `deliveredMs`. Check `intersectionTrace.dropped` for incomplete
evidence. A batch's `synchronousMutations` names the elements and attributes
written during that callback. Multiple entries can share a batch. Timers,
deferred rendering and other asynchronous changes fall outside the batch.
Use the source to verify which observation caused a particular change.

This probe observes document scroll and selected DOM properties. Hit tests
can miss elements with disabled pointer events. A later timer, canvas, video
or paint-only change can escape the quiet window. Endpoint clocks are
independent. Preserve the original timed comparison, wheel and transition
evidence. Exit 0 means the observation completed. It grants no QA pass.
