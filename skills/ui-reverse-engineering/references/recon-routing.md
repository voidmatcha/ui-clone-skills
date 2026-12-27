# Recon and Routing — Step 1

## Inspect evidence

Start with `recon.json` sections, surfaces, `animationStack`, intro timing and
probe statuses. Retry failures; missing failed evidence means unknown.
When handling incomplete `sectionSpecCoverage.status` or `dynamicSectionStates.captures`,
apply [section-spec coverage](section-spec-coverage.md). A scroll sweep cannot
repair truncated structure.

Inspect `load-lifecycle-summary.json` (legacy `load-lifecycle.json`), truncation,
`scanLimited` and relevant overlays before settled markup. Three samples cannot
prove brief exit. Sweep fresh navigation through appearance, active intro,
exit and readiness. Failed capture is unknown; first paint/persistent hero is
insufficient. When handling ambiguous phases use [media-phase.md](media-phase.md).
Record disappearing loaders' assets, driver, timing, input block and handoff.

## Route surfaces and interactions

WEBGL1/WEBGL2/WEBGPU go to GPU. Animated/full-bleed CANVAS2D/CANVAS_UNKNOWN need
GPU inspection; data charts need data reconstruction. Re-embed VIDEO and preserve
SVG_ANIMATED SMIL/CSS. Other content goes to DOM.

Inspect IFRAME_OPAQUE and classify content/auxiliary with selector, rect, src,
artifact/index and status in `ROUTING.md`. Content needs layout/assets/motion/
interaction/renderer verification; GPU renderers go to GPU. Unknown inspection
stays unresolved. `captureStatus: ok` proves capture only. Legacy manifests use
`surface-map.json`. Empty parent `gpuSurfaces` cannot resolve embedded renderers.
DOM-only routing requires resolved frame/content obligations.

`clippedContent` is local. Preserve measured clips; hide sections only with
`visible: false` and `clipVisibilityEvidence.hiddenBy` ancestor evidence.
Identify smooth scroll, native timelines and scroll/click triggers. When handling substantial
entry/tutorial/room gates follow [stateful experiences](stateful-experience.md);
short pre-unlock height cannot exclude later states.

Review `motion-targets.draft.json` against `motion-inventory.json` and load order.
Resolve repeated selectors and omitted interactions on the reference. Before building,
[plan targets](field-guide.md#motion-targets) in `motion-targets.json`. Leads cannot prove coverage.
Sweep viewport steps, hover interactives and click tabs/accordions/menus.
Unexplained movement remains OBSERVED. When handling runtime Webflow IX2/Framer/GSAP or
missing library parameters use [bundle analysis](bundle-analysis.md), downloading
bundles directly because WebFetch drops numeric details. When handling unclear GPU drivers
use [canvas extraction](canvas-webgl-extraction.md). Sample state flips ±50px
with trigger geometry; watched and changed elements may differ.

Stop at unobservable bot/login walls. Never build credential collection,
deceptive impersonation or access bypass. Authorized benign interfaces retain
the requested scope, including banking/wallet/checkout appearances.

## Record the plan

For multiple routes sample reviewed landmarks with
`python -m ui_clone.fast state-check <source-origin> --plan plan.json --out <new-dir>`.
Example
`{"states":[{"path":"/about","landmark":"h1","text":"About"}],"widths":[1440,768,390]}`.
Keep unvisited states unverified.

`ROUTING.md` records topology, tracks/DOM strategy, GPU selector/box/z-index/
pointer-events/driver, and each observed effect's target, trigger, active interval,
changing properties, widths, evidence and implementation/verification status.
Use exact selectors/offsets, control outcomes, applicability and tested gated states.
Unsampled states stay UNVERIFIED; sweep-only effects stay OBSERVED.

When handling observed click controls missed by discovery, declare stable id and exact selector
in `transition-spec.json`, for example
`{"transitions":[{"id":"menu","trigger":"click","selector":".menu-control"}]}`.
Declarations bypass discovery caps; missing/unmeasurable targets stay incomplete.

Generate `TEARDOWN.md` with `python -m ui_clone.teardown tmp/ref/<component>`.
When handling decode/handoffs add stack, design system, exact effects and build plan;
otherwise link original artifacts. Tag CONFIRMED, OBSERVED or INFERRED.
