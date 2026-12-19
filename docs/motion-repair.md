# Guard a motion repair

[Choose another diagnostic](motion.md). Read only the section matching the observed symptom.

## Guard a repair against regressions

Use a fresh independent baseline and two reference visits. Declare the viewport,
browser, input sequence, navigation anchors, targets, sample slots and missing
data policy before editing. Compare the same reference files on each side.
Keep the first 100 ms after input, even when that interval is slow to capture.
Run the input-only series separately when screenshots disturb the frame clock.

Four different questions require separate results.

| Question | Record |
| --- | --- |
| Did the image match at the requested instant? | Raw SSIM and AE with screenshot start and end relative to DCL or the trusted input event |
| Did the response reach the same progress at the same time? | Independent 50% and 90% crossing brackets from the input-only trace |
| Did the same content appear at the same scroll position? | SSIM, AE, scroll owner and measured offset, including nested containers |
| Did the end state match? | Settled SSIM and AE plus loading, media and action state |

Save each measurement as a JSON object. A minimal illustrative record follows.
Use real SHA-256 values bound to the observed build and reference image. Include
one row per reference arm and slot, even when repeated images are identical.
List uncertainty in each affected row's issues. A missing distance is null.

```json
{
  "site": "https://example.org/",
  "profile": "chromium-1440x900-dpr1-visitor-v1",
  "build": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "rows": [{
    "id": "entry-100:r1", "group": "timing",
    "ref": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "ssim": 0.91, "ae": 180, "issues": []
  }],
  "distances": {"r1:wheel-t50-ms": 3.1},
  "actions": {"return:reverse": true},
  "errors": []
}
```

```bash
python -m ui_clone.fast.clone_regression before.json after.json > decision.json
```

Exit 2 means HOLD, 1 means REGRESSION and 0 means IMPROVED or UNCHANGED.
Keep the incumbent unless the decision is IMPROVED. A lost frame, larger
distance, failed action or new error cannot be offset by gains elsewhere.
Read individual deltas on HOLD too. This paired check cannot establish capture
freshness, a meaningful action assertion or coverage missing from both arms.
Verify receipts and the declared plan separately. Every decision remains
diagnostic. Rerun source-bound QA and completion on the retained build.

## Run a bounded repair cycle

Before editing, commit the measurement plan to a local file and record its SHA-256.
Assign each independent reference its own frame IDs, even if two PNGs happen to
match. Include both directions of any scroll test. This small example shows
the format for two entry frames and a return action.

```json
{
  "site": "https://example.org/",
  "profile": "chromium-1440x900-dpr1-visitor-v1",
  "frames": {"entry-100:r1": "timing", "entry-100:r2": "timing"},
  "actions": ["return:reverse"],
  "distances": ["r1:wheel-t50-ms", "r2:wheel-t50-ms"]
}
```

```bash
plan_sha=$(shasum -a 256 protocol.json | cut -d ' ' -f 1)
# Capture the baseline and each isolated build under the frozen plan.
python -m ui_clone.fast repair-cycle protocol.json baseline.json first.json second.json \
  --protocol-sha256 "$plan_sha" --out cycle.json
```

Use the flat measurement record above with every planned row, action and
distance. Provide one to three candidates in trial order. Include only the
documented keys. Record timing losses as distances, measurement uncertainty
in row issues, and missing distances as null. Unknown fields and plan gaps
on either side cause HOLD. The capture producer must check source and image
digests against the served build and the original files. A plan digest binds
the comparison to the named checks and cannot authenticate their capture.

Read each attempt in order. Only IMPROVED updates the retained build hash.
A null `selected` means the baseline could not be verified. Existing files
and source trees stay untouched. The output must be a new file in an existing
directory. Exit 2 signals any HOLD or input error, even if another proposal
improved. Exit 1 keeps the baseline after conclusive trials. Exit 0 selects
an improvement without a HOLD. Run independent QA before accepting a change.

For automation, import `repair_cycle`, `diagnose_frame`, `check_startup_layers`,
`wheel_proposal` and `progress_gap` from `ui_clone.fast.clone_cycle`.
`repair_cycle(baseline, proposals, measure, limit=3)` takes proposal names and a
callback that builds and remeasures each candidate in isolation. Save each raw
record and inspect all attempts. Check that an authored build still contains its
startup layer markers before serving it. Inventory checks compare ordered tag
and ID pairs with a chosen data attribute. They do not prove visibility.
Include transient layers that disappear before the settled capture in both
builds. If the baseline omitted one, preserve the failed trial and start a
separate pair with matching layer inventories. Recheck the first paint and
the removal time against fresh reference visits.

`diagnose_frame` compares observed geometry, fonts, scroll owner, visible content,
canvas presence and video state. Use these clues to choose the next inspection.
For timed frames, record target, start and end in milliseconds relative to
the same event on each visit. The 60 Hz diagnostic flags `capture-clock` if
targets differ, either request starts outside −4 to +17 ms of target, or
delivery takes more than 50 ms or lands after target +50 ms. Record this in
the row's `issues`. Two equally late pictures still miss the intended phase.
Keep their raw scores and repeat the impulse with one picture per visit if
recording at 100 ms delays the 190 ms request. Report the actual intervals.
A snapshot cannot establish the trajectory between samples.

For an entrance that disappears early, measure when the cover first appears,
which input dismisses it, when scrolling unlocks and when the element is
removed. Confirm that the next input moves the intended scroll container.
For a nested scroller, measure that element before and after the input.
If its identity changes or an ancestor also moves, report the ambiguity.
For canvas or embedded heroes, check local asset loading, player initialization
and rendered motion separately. A mounted canvas can still be blank.

For wheel fitting, pass two independent records with RAF samples, a single trusted
pixel event, the observed maximum window offset in maxY and the SHA-256
digest of each source visit in receipt. Check these hashes before use. Keep samples from at
least 80 ms before input through 1900 ms after it. A greater than 34 ms gap,
clamping, inconsistent half-slopes or divergent visits block the damping proposal.
The optional scroll event log explains where data was lost. It cannot fill missing
RAF observations. Overlap between crossing brackets gives a minimum separation
of zero and leaves the exact times unknown.

For constant-speed wheel travel, call `linear_wheel_proposal(first, second)`
on the same verified visits. It estimates `durationMs` and `wheelScale` only
when both traces follow a sustained straight ramp with matching durations.
Reject a nested scroller whose offset differs from the window. A fitted
duration is a hypothesis for an isolated implementation. Keep the original
event clock for scoring, replay a different wheel distance and check the
reverse direction before using the behavior elsewhere.

To collect additional evidence on a disposable Playwright page, use
`collectMotionSignals` from `scripts/extract/motion-signals.mjs` via
`page.evaluate(collectMotionSignals)`. Collect once during entry and again
after settling. Observe WAAPI timing, public GSAP and Lenis instances, media,
canvas bounds and scroll owners. Keep inferred stagger and Framer markers
separate from exposed parameters. Canvas bounds and video clocks alone cannot
prove presented frames. After recording canonical measurements, call
`probeInteractions(page, { selector, reload: true })` from
`scripts/extract/interaction-probe.mjs` on both sides for hover, leave, wheel,
burst, pause, reverse and return. Verify the intended target, actual event
delivery and its resulting state independently. A delivered input alone is
insufficient to claim a matching response.

For a fixed-time Chromium screenshot that must include pending fonts, use
`const recorder = await timedViewport(page)` from
`scripts/extract/timed-viewport.mjs`. Capture PNG bytes with
`await recorder.capture()` and call `await recorder.close()` in a finally
block. The recorder requests faster lossless PNG encoding, which can increase
file size. Set `{optimizeForSpeed: false}` as the second argument to replay
an earlier baseline recorded with the default Chromium encoder. Freeze the
encoder choice for both references and every candidate. Bracket each capture with
page timestamps and record the font status. Flag late captures, hidden tabs,
unexpected image dimensions and changes of navigation. Keep settled captures
separate. A deadline is a request time and cannot guarantee the displayed frame.

Use `interaction_responses(probe)` on each raw interaction recording. Compare
the two reference results and each build with
`response_differences(first, second, candidate)` from
`ui_clone.fast.clone_cycle`. Keep missing steps, changed scroll owners, changes
in direction, target properties and variation across references visible in
the report. An empty difference list covers these signatures only. Compare
pixel travel and elapsed time separately. Preserve the first input trace when
recording another pass without screenshots. Neither a repeat nor a nearby
frame can replace a missing or late observation. Reject repeated visit hashes
and duplicated raw traces before fitting a wheel response.

On reload, `returnReadyMs` bounds the wait for the same selector to become
visible (1500 ms by default, 0 to disable). Keep the initial state and elapsed
wait in `cycle.readiness`. Late visibility is a separate timing discrepancy.
Compare only identical budgets. Check hit testing and trusted hover delivery
even after the target becomes visible.

Run `bash scripts/ci/ci-local.sh --motion` with npm dependencies and Chrome
installed to exercise delayed fonts, wheel delivery and return interactions
serially. This required integration job fails if its dependencies are absent.

For a two-cycle probe, pass `expected_steps=RETURN_STEPS` to
`response_differences` (both from `ui_clone.fast.clone_cycle`). This catches
a return sequence omitted by every arm, reordered steps and different input
counts. Compare navigation type and restored offset before interpreting a
missing hover. A reload does not simulate browser back or a bfcache restore.

A target may have a visible bounding box behind a loader. Confirm that a
trusted pointerover event reached the selected node or its descendants
(`onTarget`) and that the node became hovered. A failed entry marks the
probe incomplete. Preserve subsequent wheel observations for diagnosis.

Run `reload_differences(first, second, candidate)` on the three raw probes
to compare the initial restored viewport and the viewport after reversal.
Keep both discrepancies. A match at the top does not establish a match after
input. These observations describe the window only. Compare nested scroll
owners and event delivery separately.

The interaction probe lets Chromium reload the document and records
`navigation.transport`, blocked destinations and same-origin stylesheet or
script failures. A synthetic document can change which resources load.
Re-record older probes that lack these fields. Blocked navigation or failed
dependencies leave the return comparison unresolved even when the offsets
agree. Initial observations and raw return samples remain available.
