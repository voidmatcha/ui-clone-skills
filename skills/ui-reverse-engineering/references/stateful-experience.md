# Stateful experiences

Use this branch only when a page hides substantial content behind entry,
tutorial, canvas, wheel, or drag actions. It is not a separate public skill or
a mandatory stage for ordinary pages. A game-like site remains in scope when
the user requested its clone; its appearance alone does not justify dropping
it from a benchmark or lowering the completion bar after selection.

At recon, map observable states and the shortest real input sequence that
reaches each one. Keep the initial screen, post-entry screen, and each distinct
content/interaction surface in `ROUTING.md`; label inaccessible or unsampled
states `UNVERIFIED`. A black canvas under a preloader proves only that its
context exists, not that the scene behind the gate renders correctly.

Build and check one reachable state at a time. For every implemented gate,
compare the transition and the resulting state's rendered DOM, visible assets,
GPU frame, and controls at applicable widths. Reuse the same documented input
sequence on reference and clone. A custom probe can diagnose behavior, but
cannot replace a required check without equivalent evidence and an explicit
scope/verdict. Do not treat a trigger-only ROI as proof of a page-wide change.

Keep recording cost proportional to the claim. Start with a bounded state or
affected-region check; use full-frame comparison only when the observed effect
is page-wide. If full-frame evidence is required but storage blocks capture,
preserve the partial attempt and mark that obligation `UNMEASURABLE`. Do not
silently downscale, mask, or skip it to claim `DONE`.

Report which states were implemented and measured separately from the site's
overall verdict. Unimplemented reachable states or unresolved required checks
make the whole-page result `INCOMPLETE`, even if the landing passes Fast QA.

## Prepared controls

For a declared control behind a real input sequence, add `setupScript` to its
transition row (relative to the spec file, or absolute). The bounded shell script
receives the browser session as `$1`; use that session for real wheel/click input
and assert the required state before exiting successfully. The comparator runs
the same hashed script on reference, implementation, and reference calibration,
after recording begins and before ROI measurement and the target action.
Preparation failure stays unmeasurable. Never use setup to inject app state or
hide a fidelity difference. Declare `affectedSelector: "body"` for a page-wide
effect; setup does not change the control's click/hover classification or waive
its visual and timing checks.

## Opaque embedded states

Reconcile `opaqueFrameInspections` with `ROUTING.md`.
Unknown/malformed rows are `INCOMPLETE`; auxiliary frames need
`classificationEvidence`, content frames also need `evidenceStatus: verified`
and `verificationEvidence` for layout/assets, motion, interactions, and renderer.
A parent canvas cannot certify embedded content. Older manifests use
`surface-map.json`; unknown never means no frames.

## Reversibility and affected regions

Test reversible controls and dependent state. For wheel/drag, align post-intro
baselines; compare timing, capture/cancel, deltas, duration, transforms, and
velocity. Diagnose capture drift before tuning. Unstable evidence and failed
reference self-comparisons stay `UNMEASURABLE`/`NOISE-BOUND`, never PASS.

A trigger ROI does not certify its panel. For page-wide effects, measure
`VIDEO_COMPARE_AFFECTED_SELECTOR=body` (it widens the ROI only) and retain trigger results separately.
A hidden panel cannot be its pre-action ROI.

## Animation clocks

Preserve the observed clock origin and timestamp source, including whether the
epoch precedes GPU resource construction and whether updates use the RAF
timestamp or a later wall-clock read. Measure startup stalls and accumulated
delta-time caps before changing phase. Do not compensate for recording drift
with arbitrary offsets. Encoded constant frame rate alone does not establish
browser frame delivery cadence.

For a sequence such as press, charge, expansion and release, check where each
phase starts. A delayed frame can start the next phase at zero or advance it
by the time past its deadline. Observe which occurs, and whether release
starts from the last rendered value. Reproduce that behavior on slow frames.

Bracket each screenshot with browser timestamps relative to the delivered
input and sample a visible state value at both ends. Keep requested offsets
separate from observed intervals. When a capture spans phases, report the
raw score as diagnostic and leave timing unverified. Repeat the reference,
then replay without screenshots to measure input, frame delivery and state
changes independently. Preserve all three pairings and never pick the
closest reference or shift frames to improve a score.

## State-aware reveal identity

When repeated text remains ambiguous, an operator may supply
`reveal-state-observers.json` beside the canonical `motion.json`. This is
caller-authored configuration, not extracted site code. Set `schemaVersion: 1`
and `ref`/`impl` entries containing an IIFE `expression`, its exact UTF-8
`sha256`, source `provenance`, and `readOnly: true`. Expressions must only read
real finite numeric state; the attestation is not a JavaScript sandbox.

The checker records state with each complete candidate inventory and checks
stability before using geometry to resolve semantic ties. Missing, invalid,
unstable, or unequal state cannot establish a match. Identity matching does not
prove reveal behavior or whole-page coverage: zero measured transitions remains
unmeasurable in this opt-in path. Retain actual input and rendered-state evidence.

Classify reveal obligations from the active runtime configuration and computed
styles, not animation class names or source comments alone. An entrance may be
disabled by a shipped CSS override, or released while its content is still offscreen.
Record release-time state and later viewport entry separately using real input;
neither a released animation nor a matched offscreen rectangle proves visible
motion or content coverage.

For virtual scrolling, the sidecar may also declare `traversal` with `planPath`
and `planSha256` binding an existing resolved scroll-input plan. Relative paths
resolve against the sidecar directory, never the process working directory.
Declare `samplePeriodMs` (16–1000), `maxSampleGapMs` (at least the period, at most
5000), `maxSamples` (2–10000), and `maxBytes` (1024–67108864). Use the same
hashed real-input action and measured checkpoints on both sides. The sampler
retains original node identities, effective opacity, geometry, clipped viewport
exposure, state, and timing evidence within these bounds. Missing samples,
replaced nodes, changed plans, and mismatched checkpoint states remain incomplete.
Unsupported CSS masks or clipping also leave exposure unmeasurable. Release and
exposure must occur in corresponding input phases; matching only the final state
does not establish a matching trigger.

This path verifies a hidden-to-released style transition followed by actual
viewport exposure. It does not certify animation timing or pixel fidelity;
independent native motion and visual checks still apply. Unobserved candidates
remain unresolved even when other candidates pass.
Initial numeric state and geometry equality remain exact. For continuously eased
state, optionally declare `traversal.checkpointObservers` with explicit `ref` and
`impl` observer envelopes (`expression`, `sha256`, source `provenance`, and
`readOnly: true`). Each expression must return a nonempty boolean map of actual,
source-backed lifecycle states, such as content release or footer opening.
The action receipt must retain raw numeric `state` and add the matching `phase`
map to every checkpoint. Samples retain both `observedState` and `observedPhase`.

This optional path compares checkpoint phases exactly while preserving the raw
numeric measurements. It requires a real observed phase change and distinct
forward/reverse states; missing, constant, unstable, or mismatched phases remain
unmeasurable. It never falls back to an unbound readiness flag. Input timing,
identity, exposure, and independent pixel/motion obligations still apply.
Without checkpoint observers, numeric checkpoint equality remains exact. Do not
round eased values, tune implementation clocks, or infer a clone defect merely
to satisfy this observer contract.

## Native virtual-scroll recordings

When wheel input changes virtual content without document scroll, declare an
observed `trigger: "scroll-input"` row in `transition-spec.json`. Use a unique
`id`, `affectedArea: "viewport"`, `actionScript`, explicit `dependencies`, and
`0 < timeoutSeconds <= durationSeconds <= 120`. Declare ordered `inputs`
(`wheel` with `deltaY`, or `move` with viewport `x`/`y`) and
`requiredCheckpoints` with `id`, `direction`, and one-based `afterInput`.
Both forward and reverse checkpoints are required.

For a wheel-controlled gallery, record the visible active item before input,
during motion and after settling, even when window scroll stays at zero.
Repeat the same input on a fresh reference. Keep every full-frame score and
its actual capture interval relative to delivered input. Report reference
variation, mid-transition differences and settled results separately.

For a counter-driven gallery, record both directions with a
[repeat plan](field-guide.md#repeated-inputs). Choose a stable
discrete label and a separate motion metric when available. For a press and
release, retain the measured hold duration, outward limit and return path.
A DOM counter or clip radius describes one observable property. Check the
canvas and remaining layers independently. Compare the same-side variation
before attributing an offset to the rebuild. Rebuild and replay the original
plan unchanged after a source-backed fix.

When the wheel changes a discrete state, declare `"responseStateKeys":
["activeItem"]` on the transition and include that field in each checkpoint's
`state`. Use stable strings, integers or booleans observed from the page.
Exclude clocks, continuously eased values and the requested destination.
The reference and calibration must agree and show at least two distinct
states. A clone stuck on one item fails even with passing viewport scores.
This check supplements native recording and leaves physical scroll checks intact.

The action script receives session `$1` and receipt path `$2`. Record actual
input exit codes and monotonic timestamps, then read-only checkpoint state,
visibility, and viewport evidence. Follow `ui_clone/fast/scroll_input.py`'s
receipt contract; never inject application state. Pin every script dependency.

Run `video-motion-compare.sh <ref-url> <impl-url> <session> <ref-dir>` as usual.
It discovers these declarations and records reference, clone, and reference
calibration with equal action-aligned windows. No target selector is required.
Do not set `UI_CLONE_OBSERVED_SCROLL=1` solely for virtual input; that flag also
requests the separate native-scroll family. Preserve every independently
applicable family.

Script receipts attest inputs, not fidelity. Acceptance also requires native
full-viewport recordings, matching cadence, unchanged evidence hashes, complete
pixel comparisons, and valid reference calibration. This scroll-family result
does not waive missing Fast QA sections, reveal states, or viewport coverage.
