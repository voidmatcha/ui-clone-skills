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
