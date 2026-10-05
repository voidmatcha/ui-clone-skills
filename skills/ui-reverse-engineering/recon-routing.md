# Recon and Routing — Step 1

Step 1 of [SKILL.md](SKILL.md): route every visual region to its owning track.

## 1. Read the recon output

Start with `recon.json`: sections, GPU surfaces, `animationStack`, intro timing,
and per-step status. Retry failed probes; absence after a failure is unknown.

If `sectionSpecCoverage.status` is `incomplete`, follow
[section-spec coverage](section-spec-coverage.md) before building from the
partial structure; a full scroll sweep does not repair a truncated spec.
Inspect `dynamicSectionStates.captures` for scroll-inserted markup absent from
settled specs; if those rows are incomplete, follow
[section-spec coverage](section-spec-coverage.md).

Read `load-lifecycle-summary.json` before settled markup (older captures use
`load-lifecycle.json`); check truncation and `scanLimited`, then inspect needed
raw overlays. Three samples cannot prove a brief exit: sweep fresh navigation
through load, active intro, exit, and page readiness. Failed lifecycle capture
means unknown; first paint or a persistent hero is not splash proof. If
ambiguous, follow [media-phase.md](media-phase.md). Record disappearing loaders
in `ROUTING.md` with assets, driver, timing, input block, and handoff, even when
settled sections omit them.

## 2. Route each surface

| Surface type | Track |
| --- | --- |
| `WEBGL1` / `WEBGL2` / `WEBGPU` | GPU track — the DOM track cannot capture it |
| `CANVAS2D` / `CANVAS_UNKNOWN` | Inspect: an animated full-bleed particle field goes to the GPU track; a chart is rebuilt from its data |
| `VIDEO` | DOM track — re-embed the source `<video>`; never rebuild a loop as a canvas |
| `SVG_ANIMATED` | DOM track — keep the SMIL/CSS animation |
| `IFRAME_OPAQUE` | Inspect the embedded document; classify content versus auxiliary before deciding its track |
| Everything else | DOM track |

Classify `opaqueFrameInspections` as content or auxiliary from embedded evidence;
retain selector, rect, src, artifact/index, and status in `ROUTING.md`. Content
frames need their own layout, asset, motion, interaction, and renderer checks;
GPU renderers go to GPU. Unavailable inspection stays unresolved:
`captureStatus: ok` proves capture, not verification. Older manifests use
`surface-map.json`.

`clippedContent` is local, not a page cutoff. Reproduce measured clips; hide a
section only when `visible: false` and `clipVisibilityEvidence.hiddenBy` prove
its ancestor clip.

Identify smooth scroll (Lenis/Locomotive), CSS timelines, and whether changes
follow scroll or click. If entry, tutorial, room, or other gates hide substantial
states, follow [stateful experiences](stateful-experience.md). A short document
measured before unlock does not exclude later states.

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
- State flips: sample ±50px around the transition and record trigger geometry;
  the trigger may differ from the changing section, and the flip may be binary.

Stop when a bot wall or login makes the target unobservable. Do not build
credential collection, deceptive impersonation, or access-control bypasses.
An authorized benign interface is not rejected merely because it resembles a
bank, wallet, or checkout; keep the user's authority and requested scope intact.

## 4. Write the plan

- `ROUTING.md` in the ref dir: section topology top to bottom, each section's
  track and DOM strategy, and for each GPU surface its selector, bounding box,
  z-index, pointer-events, and driver. Add one row for every observed effect:

  | Target | Driver / trigger | Active interval | Changing properties | Widths | Evidence / check | Implementation / verification |
  | --- | --- | --- | --- | --- | --- | --- |

  Use exact selectors/offsets. Sweep-only effects remain `OBSERVED`; include
  control outcomes without registered motion. Track missing implementation and
  unverified behavior. For gated pages, name the state tested; unsampled states
  stay `UNVERIFIED`.
  Record applicability, including absent families, per [final-qa.md](final-qa.md).
- When an observed click control is absent from automatic click discovery
  (for example, a script-bound `div` or a canvas control), add it to the
  ref dir's existing `transition-spec.json` as a click transition with a
  stable `id` and exact `selector`. Example:
  `{"transitions":[{"id":"menu","trigger":"click","selector":".menu-control"}]}`.
  The click comparator treats these observed controls as required targets,
  outside its speculative first-N discovery cap. A missing selector or an
  unmeasurable comparison remains incomplete, never a clean skip.
- `TEARDOWN.md`: run `python -m ui_clone.teardown tmp/ref/<component>` for the
  deterministic evidence summary. Expand it with stack, design system, exact
  effect parameters, and build plan for a decode request or useful handoff;
  otherwise keep the details in their source artifacts and link them. Tag
  claims CONFIRMED, OBSERVED, or INFERRED.

Empty `gpuSurfaces` means no qualifying parent canvases, not resolved frames.
Use DOM-only routing only after frame classifications and content renderer
obligations are resolved; otherwise report the inspection gap.
