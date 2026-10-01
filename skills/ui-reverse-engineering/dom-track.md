# DOM Track — Step 3

The DOM/CSS track of the default mode in [SKILL.md](SKILL.md). The gap between
a clone that reads as pixel-perfect and one that reads as generic is almost
entirely whether spacing, type scale, and colors are the site's real computed
values. The method removes guessing.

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
non-default computed styles, verbatim text, and asset URLs. Read that JSON
directly. Write a concise `.spec.md` only when a human or delegated-agent
handoff needs a smaller brief; do not duplicate the artifact by default. The
working brief must still identify the target component, interaction model,
responsive evidence, exact motion rows, assets, and GPU mounts. If a builder
would have to invent a fidelity-critical value, measure it or label the gap.

Capture every state, not only the default: click each tab and accordion, record
per-state content, and record hover and scroll-triggered before/after styles
with duration, easing, and trigger. A section that only reproduces its
load-time state breaks the moment someone interacts with it.

## 3. Build

Build cohesive sections together when they share layout or runtime state.
Delegate only genuinely independent pieces (distinct card variants, separate
widgets); over-splitting adds merge cost with no fidelity gain. Parallel builders
that may touch shared files work in separate subtrees or worktrees. Each builder
verifies typecheck/build before finishing. GPU surfaces get only a positioned
empty mount with the surface map's id, size, z-index, and pointer-events.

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
