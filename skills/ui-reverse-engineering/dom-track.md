# DOM Track — Step 3

The DOM/CSS track in [SKILL.md](SKILL.md): match measured values, not guesses.

## 1. Foundation (sequential, before any section)

- **Tokens** — `tokens-<w>.json` values are the design tokens. Write them as CSS
  variables or a Tailwind theme, keeping the site's own `--names`.
- **Fonts** — the actual `font-family` per role and its `@font-face` sources,
  self-hosted or from the same provider, so metrics match.
- **Global behavior** — smooth scroll with the measured Lenis/Locomotive
  options, scroll-snap, global keyframes, CSS scroll/view timelines (rebuild a
  timeline as a timeline, not a JS scroll listener).
- **Global assets** — favicon, logos, site-wide images through the asset ladder
  below.

## 2. One spec per section

Recon wrote `specs/<nn>-<slug>.json` for each section: the element tree,
non-default computed styles, verbatim text, and asset URLs. Inspect the needed
section rows, not a full-page DOM dump. Write a concise `.spec.md` only when a human or delegated-agent
handoff needs a smaller brief; do not duplicate the artifact by default. The
working brief must still identify the target component, interaction model,
responsive evidence, exact motion rows, assets, and GPU mounts. If a builder
would have to invent a fidelity-critical value, measure it or label the gap.

Merge any `dynamicSectionStates.captures` into the scaffold; rebuild their
triggers and controls without original scripts.

Capture each tab and accordion's content, plus hover and scroll-triggered
before/after styles with duration, easing, and trigger. Load-time state alone
does not establish interaction fidelity.

For reversible overlays, preserve opening, open, closing, and closed states,
including dependent header classes, scroll locks, and interrupted reopening.
Do not remove an open class at close onset unless the reference does so.
Consent preferences dismissal is distinct from accept/reject: observe the
native close control, resulting banner visibility, and reload persistence.
Pointer effects also need entry initialization, idle/leave reset, media-layer
motion, and input-modality guards, not only tween duration and easing.

## 3. Build

Group sections sharing layout or runtime state. Prove risky load/input/navigation
behavior early; verify interactions during implementation and prioritize missing
behavior over settled pixels. Delegate independent pieces only; isolate builders
touching shared files in separate subtrees/worktrees. Each verifies typecheck/build.
GPU surfaces receive only positioned empty mounts with the surface map's id,
size, z-index, and pointer-events.

## Interaction models

Settle the control model before building; changing it later is a rewrite.

1. **Scroll first.** If content changes or an active item advances on its own,
   it is scroll-driven (IntersectionObserver, scroll timeline, sticky).
2. **Then click.** Real tabs/pills swap content on click.
3. **Then hover.** Record color/scale/shadow changes with duration and easing.

Sticky/pinned sequences often reuse one wallpaper per block: identify a block by
its own container box, and capture its visual at the scroll offset where it is
active, not at scroll 0.

## Asset ladder

Label every asset with the tier used and report counts per tier.

1. **REAL** — download the file (`src`, `srcset`, `<video>`, background-image).
   Always try first.
2. **RECONSTRUCT** — inline SVG, CSS gradient, or a GPU effect handed to the
   GPU track.
3. **CAPTURED** — a live UI composited over a wallpaper (fake app window, code
   panel) is DOM on top of an image: build the DOM, or clip the composited
   region at its active offset. Downloading the wallpaper alone loses the UI.
4. **PLACEHOLDER** — a solid block or poster frame, only when 1–3 fail. Logos,
   brand marks, product screenshots, and photos of people are REAL or
   PLACEHOLDER only, never generated lookalikes.

## Do not

- Clone from a screenshot or approximate a value you could have measured.
- Rebuild a canvas shader or 3D effect as HTML.
- Freeze a `<video>` or animated SVG to a still.
- Build a click UI where the original is scroll-driven.
