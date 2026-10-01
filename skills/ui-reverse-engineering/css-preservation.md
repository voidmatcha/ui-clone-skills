# CSS Preservation — Step 3

The preferred DOM strategy of the default mode in [SKILL.md](SKILL.md) whenever
the target ships scope-attributed or authored CSS. Reusing the site's own
stylesheets reached 0.02–0.06% pixel diff in one pass on a real run, where a
rebuild from measured values lands at 1–3% after several fix rounds.

## When it applies

Vue scoped styles (`data-v-*`), CSS Modules or styled-components hashes,
Angular `_ngcontent-*`, Next.js static CSS chunks, or pages whose rules mostly
come from authored stylesheets rather than utility classes. The class names and
attributes are baked into the rendered DOM, so post-hydration markup plus the
site's stylesheets reproduces the DOM layer exactly. It does not apply when the
user wants a maintainable rebuild or a specific stack.

## Recipe

1. **Post-hydration markup** — after a full settle scroll, save
   `document.documentElement.outerHTML` to a file (not view-source; the served
   HTML lacks client-rendered state).
2. **Stylesheets** — download every `<link rel=stylesheet>` in document order
   and keep that order; cascade order is load order.
3. **Rewrite paths** in markup and CSS: site URLs, CDN images (drop query
   strings, keep deterministic names), fonts, `url(...)`. Grep the result for
   `https?://`; remaining hits should be outbound links only.
4. **Render the markup** — either split it per section from `ROUTING.md` into
   components (class names, scope attributes, and inline styles kept), or
   inject the whole captured markup as one string (the captured-markup fast path).
   Both are allowed; the second must be reported as **captured markup**, never
   as a component rebuild. Import the stylesheets from the entrypoint,
   including resets and globals. Remove every original `<script>` and preload
   link; do not load or proxy the original runtime.

   For a deterministic component starting point instead of whole-page string
   injection, run:

   ```bash
   bash scripts/extract-components.sh \
     <url> <component> <session> <impl-dir> --ref-root tmp/ref
   ```

   It captures the authored stylesheet metadata before the settled DOM, then
   emits one TSX file per measured section. Capturing CSS first lets the
   transpiler release responsive and stateful properties back to the original
   cascade instead of baking the 1440px computed value inline. Treat the output
   as generated source: preserve its text and structure while wiring state and
   motion in authored code.
5. **Dead canvases** — captured `<canvas>` elements are empty: nothing draws
   into them once the original scripts are gone. Every surface recon listed in
   `gpuSurfaces` still goes through [gpu-track.md](gpu-track.md); a CSS
   gradient, image, or 2D canvas standing in for a WebGL shader fails QA's
   live-context check.
6. **Hidden states** — frameworks render only the active state. Drive the live
   site through each tab, dropdown, and dialog, save each state's markup, and
   render those states from your own components.
7. **Capture-time inline state** — elements mid-animation carry inline
   `opacity`/`transform` from the moment of capture. Your behavior code owns
   their initial state explicitly.
8. **Rebuild behaviors only** — smooth scroll, GPU mounts, state machines,
   toggles, from `motion.json` numbers. CSS-driven effects (keyframes,
   transitions, scroll timelines) arrived with the stylesheets; do not
   reimplement them.

## Trigger drift

Scroll triggers computed at load go stale when lazy images and fonts shift
layout. Refresh them when the document height changes:

```js
let lastH = 0, t = 0;
new ResizeObserver(() => {
  const h = document.documentElement.scrollHeight;
  if (h === lastH) return; lastH = h;
  clearTimeout(t); t = setTimeout(() => ScrollTrigger.refresh(), 120);
}).observe(document.body);
```

When a computed style reads a CSS variable (`color-mix(... var(--x-progress)
...)`), the site's JS writes that variable; toggling a class changes nothing.

## Known GPU libraries

Before sending a canvas to the GPU track, grep the bundles for
`data-paper-shader` / `@paper-design`, `unicorn.studio`, `spline-viewer`,
`rive`, `lottie`, `@react-three`, `ogl`. An off-the-shelf component usually
carries its props verbatim in the bundle: install the same package with the same
props (SOURCE fidelity) and copy the site's render gate (reduced motion,
pointer, width, GPU checks), because the fallback is part of the look. When the
original mounts the wrapper conditionally, keep the mount element visually
inert and put the styling on the mounted component.
