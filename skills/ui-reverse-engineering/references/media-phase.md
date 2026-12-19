# Media phase and ambiguous motion signals

## Applicability evidence

Use these routing/report labels in `ROUTING.md`, not as checker overrides:

- `APPLICABLE`: the reference exhibits the behavior. Require fresh `PASS` or
  retain `FAIL`, `NOTRUN`, or `UNMEASURABLE`. Missing implementation behavior
  is a defect, never evidence of inapplicability.
- `NOT_APPLICABLE`: successful discovery and a completed relevant reference
  sweep found no such behavior. Cite artifact paths and inspected widths/states;
  no recorder is required. Empty registries alone are not negative evidence;
  absence in one state does not cover unsampled states.
- `UNMEASURABLE`: failed, missing, truncated, or inaccessible evidence prevents
  deciding applicability or measuring behavior. Retain the gap, never turn it
  into `NOT_APPLICABLE` or `PASS`.

A checker exit 0 that skipped empty targets proves no measured behavior.
Reconcile it with reference evidence. `DONE` requires canonical Fast QA and all
applicable checks to pass, evidence for every N/A family, and no unresolved gaps.

Ordinary first paint or element appear animations do not establish a disappearing
intro. Record their own triggers and timing; classify splash from observed intro
behavior and handoff, not a white-to-content frame. Limited lifecycle scanning
with no recorded exit cannot establish absence without a resolving sweep.

## Media and candidate classification

Splash leaves video/canvas unmasked. Explicit
`UI_CLONE_VMC_SPLASH_MASK_SELECTORS` is diagnostic-only (`UNMEASURABLE`);
retain its selectors and per-side receipts. Stable ref/refcal plus divergent
implementation is not proof of capture corruption. Do not auto-retry or relax
arc tolerance; inspect navigation/load and overlay timing before attribution.
If ref/refcal arcs are unstable, timing is `UNMEASURABLE`, not an implementation FAIL.

Fast QA records visible-video source, playback state, time, and viewport bounds
before and after each raw/rendered and DOM capture group. A passing adjacent-
reference self-calibration does not prove the later implementation frame used
the same video phase. Keep raw pixel FAIL metrics and label attribution
uncertainty. Compare synchronized static-media frames separately, then verify
visibility/playback behavior as its own obligation. Do not mask a measured
video or canvas to turn uncertainty into PASS. The splash comparator leaves
media unmasked by default; an explicitly masked run is diagnostic-only and
cannot certify the splash. Do not relax pixel thresholds. A missing
implementation video is a separate implementation defect.

For preview-to-modal media, inspect the reference's time handoff rather than
assuming each player starts at zero. If the reference transfers `currentTime`,
pauses the preview, and seeks/resumes it on close, rebuild that lifecycle and
retain open/close receipts for both players. Verify actual open state, media
readiness, time, and pause/resume behavior; a successful click or an empty
selector result does not prove playback continuity. Separate audio may have
its own lifecycle: follow observed behavior instead of assuming video sync.

Fast QA also records `imagePhase` around each screenshot for visible `<img>`
and CSS URL backgrounds, including timed JS/GSAP carousel slides. Receipts
retain source, cumulative opacity, transform, and viewport bounds, capped at
24 images and 3,000 inspected elements. Changing or different observations
produce `attribution-unverified`; unavailable and truncated observations are
explicit. Raw metrics and verdicts remain unchanged. Equal observations do
not certify matching active slides or pixels: clipping, occlusion, canvas/SVG
imagery, decoded content, and changes between probes remain unverified.
Mirror URL differences can also cause attribution uncertainty. Diagnose a
failed timed-image slice with synchronized evidence before assigning a cause;
`no-visible-video` only describes the separate video probe.

Raw `intersectionObservers` and `waapi` entries are candidates, not proof of
reveal or splash. Observers may prefetch or control video playback;
`getAnimations()` includes CSS transitions and perpetual decorations. The
motion wrapper returns `INCOMPLETE` for unclassified candidates. Inspect
observer targets, animation `sourceType`/name/timing, and visible behavior.
Use `UI_CLONE_OBSERVED_SCROLL=1` or `UI_CLONE_OBSERVED_SPLASH=1` for confirmed
effects. Only after inspection may `UI_CLONE_CLASSIFIED_IO=non-reveal` or
`UI_CLONE_CLASSIFIED_WAAPI=non-splash` clear a nonmatching candidate. Classifying
an observer as non-reveal does not certify its video visibility/playback duty.
Record each classification and its evidence in `ROUTING.md`. For example, an
observer that only pauses offscreen video can make the scroll-reveal check
`NOT_APPLICABLE` after a completed reference sweep, while video visibility and
playback remain applicable and need verification. Perpetual WAAPI decoration
can be non-splash while its animation remains an obligation. Use a targeted
behavior check for duties the splash/scroll wrapper does not measure; retain
unmeasurable timing instead of claiming the whole motion family passed.
