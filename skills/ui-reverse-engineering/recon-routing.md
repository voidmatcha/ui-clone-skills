# Recon and Routing — Step 1

Phase 1 of the default mode in [SKILL.md](SKILL.md). Its product is a routing
plan: every visual region, the material it is made of, and the track that owns
it.

## 1. Read the recon output

`python -m ui_clone.fast recon` already ran the probes with preload
instrumentation (real canvas context types, live motion runtimes). Start from
`recon.json`: sections, GPU surfaces, `animationStack`, intro settle time, and
per-step `captureStatus`. A failed step is not a skip: rerun recon, or rerun
that probe by hand, before building on its absence.

## 2. Route each surface

| Surface type | Track |
| --- | --- |
| `WEBGL1` / `WEBGL2` / `WEBGPU` | GPU track — the DOM track cannot capture it |
| `CANVAS2D` / `CANVAS_UNKNOWN` | Inspect: an animated full-bleed particle field goes to the GPU track; a chart is rebuilt from its data |
| `VIDEO` | DOM track — re-embed the source `<video>`; never rebuild a loop as a canvas |
| `SVG_ANIMATED` | DOM track — keep the SMIL/CSS animation |
| Everything else | DOM track |

When `recon.json` lists `clippedContent`, the page hides everything below that
wrapper's clip (often a script-set inline `max-height` with `overflow: clip`):
visitors never see sections marked `visible: false`. Reproduce the clip at the
measured height; do not show content the original hides.

Record the interaction model: smooth scroll (Lenis / Locomotive) and CSS
scroll/view timelines change how sections must be built. Confirm by scrolling:
does content change on its own (scroll-driven) or only on click?

## 3. Sweep what the probes cannot see

Scroll in viewport steps, hover the obvious interactives, click every
tab/accordion/menu. Anything that moves but is not explained by `motion.json`
is OBSERVED and needs its mechanism found:

- Library-driven motion with missing params, or Webflow IX2 / Framer / GSAP
  timelines built at runtime: download the bundles and extract params per
  [bundle-analysis.md](bundle-analysis.md). Never WebFetch a bundle; the
  summarizer drops the numbers you need.
- Canvas or WebGL surfaces whose driver is unclear: see
  [canvas-webgl-extraction.md](canvas-webgl-extraction.md) before the GPU track.
- State flips (header theme, content swap): sample the original at ±50px around
  the transition and record the exact trigger geometry. The trigger element is
  often not the section that changes, and a flip may be binary where you
  assumed scrubbed.

Stop when a bot wall or login makes the target unobservable. Do not build
credential collection, deceptive impersonation, or access-control bypasses.
An authorized benign interface is not rejected merely because it resembles a
bank, wallet, or checkout; keep the user's authority and requested scope intact.

## 4. Write the plan

- `ROUTING.md` in the ref dir: section topology top to bottom, each section's
  track and DOM strategy, and for each GPU surface its selector, bounding box,
  z-index, pointer-events, and guessed driver.
- `TEARDOWN.md`: run `python -m ui_clone.teardown tmp/ref/<component>` for the
  deterministic skeleton, then add the stack, the measured design system, every
  effect with its exact runtime parameters, and the build plan. Tag every claim
  CONFIRMED (runtime and source agree), OBSERVED (runtime only), or INFERRED.
  This is the briefing the builders get, and the whole deliverable of a
  decode request.

With no GPU surfaces, say so and run only the DOM track.
