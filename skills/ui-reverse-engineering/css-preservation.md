# CSS Preservation — Step 3

The preferred DOM strategy of the default mode in [SKILL.md](SKILL.md) whenever
the target ships scope-attributed or authored CSS. It preserves cascade and
responsive behavior that a measured rebuild would otherwise need to recreate.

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
2. **Stylesheets** — preserve every `<link rel=stylesheet>` and `<style>` in
   captured `<head>` order. Download linked stylesheets and retain the text of
   inline style blocks, including custom properties, media rules, and loader
   styles. Cascade order is source order across both forms; importing only the
   links can silently remove the theme and startup layout. Do not substitute
   one viewport's computed values for responsive rules. The asset metadata
   extractor records that order in `head.json` → `cssSources` and writes inline
   blocks to `css/inline-*.css`; use those files when assembling the clone.
3. **Rewrite paths** in markup and CSS after fetching exact source URLs,
   including image-transform query strings. Use query-aware deterministic
   local names for CDN images, fonts and `url(...)`. Grep the result for
   `https?://`; remaining hits should be outbound links only.
   Keep local SVG fragment references such as `url(#clip)` intact. For an
   external `sprite.svg#symbol`, fetch the SVG resource and retain the fragment
   in the rewritten URL. Reject an HTML response where an asset was expected.
   A matching URL or filename does not prove matching image pixels: CDNs may
   negotiate codecs using `Accept` and `User-Agent`. Preserve observed browser
   response bytes when available. The asset downloader accepts optional
   `image-response-evidence.json` under the reference directory for exact-URL
   raster-image evidence; use captured bodies and checksums, or observed
   image request headers. Never forward cookies or authorization, and do not
   apply image negotiation headers to scripts, stylesheets, fonts or SVG.
   When using this artifact, read its [schema](observed-image-evidence.md).
4. **Render the markup** — either split it per section from `ROUTING.md` into
   components (class names, scope attributes, and inline styles kept), or
   inject the whole captured markup as one string (the captured-markup fast path).
   Both are allowed; the second must be reported as **captured markup**, never
   as a component rebuild. By itself it does not meet the default React +
   Tailwind deliverable; use it as preservation evidence or report a
   user-requested alternative. Apply the linked and inline styles in their captured
   order, including resets and globals. Remove every original `<script>` and preload
   link; do not load or proxy the original runtime.
   If the implementation also uses Tailwind, isolate its utility selectors
   from captured class names and avoid a second global reset. Check computed
   layout and type at desktop and mobile widths before a long QA sweep: a
   utility such as `.col-4` can silently override an authored grid class.
   Verify the rendered tree after insertion, not only the captured string:
   DOM-created animation wrappers can contain block nodes inside paragraphs
   that an HTML parser reparents. Preserve legal grouping before insertion,
   and rebuild width-dependent text splits rather than retaining desktop line
   wrappers on mobile. Do not hide orphaned content with compensating CSS.

   For a deterministic component starting point instead of whole-page string
   injection, run:

   ```bash
   bash skills/ui-reverse-engineering/scripts/extract-components.sh \
     <url> <component> <session> <impl-dir> --ref-root tmp/ref
   ```

   It captures the authored stylesheet metadata before the settled DOM, then
   emits one TSX file per measured section. Capturing CSS first lets the
   transpiler release responsive and stateful properties back to the original
   cascade instead of baking the 1440px computed value inline. Treat the output
   as generated source: preserve its text and structure while wiring state and
   motion in authored code. Compare section order, tops and document height with
   recon: preserve scroller ancestors and pinned containers. Reset captured
   runtime-owned transforms/opacity through rebuilt state, including labels;
   fixed post-scroll coordinates are not responsive layout.
5. **Dead canvases** — captured `<canvas>` elements are empty: nothing draws
   into them once the original scripts are gone. Every surface recon listed in
   `gpuSurfaces` still goes through [gpu-track.md](gpu-track.md); a CSS
   gradient, image, or 2D canvas standing in for a WebGL shader fails QA's
   live-context check.
6. **Hidden states** — frameworks render only the active state. Drive the live
   site through each tab, dropdown, and dialog, save each state's markup, and
   render those states from your own components.
   Settled markup also omits loaders removed after startup. Read
   `load-lifecycle.json`, capture missing initial states, and rebuild the intro
   and its exit/handoff separately; retaining loader CSS alone is not an intro.
7. **Capture-time inline state** — elements mid-animation carry inline
   `opacity`/`transform` from the moment of capture. Your behavior code owns
   their initial state explicitly. Also inspect pixel-sized inline dimensions
   on dialogs and other responsive wrappers: a captured desktop height can
   clip mobile controls even when the preserved CSS is correct. Clear runtime
   dimensions for mobile; match SSR styles by node identity, never tag/class
   ordinal (hydration interleaves nodes).
8. **Rebuild behaviors only** — smooth scroll, GPU mounts, state machines,
   toggles, from `motion.json` numbers. CSS-driven effects (keyframes,
   transitions, scroll timelines) arrived with the stylesheets; do not
   reimplement them.

## Trigger drift

Scroll triggers computed at load go stale when lazy images and fonts shift
layout. Recompute them after the page's actual font, image, and responsive
layout lifecycle settles. When a computed value changes through a CSS custom
property, determine whether authored CSS, a class/state change, or JavaScript
writes it; do not infer the writer from the computed value alone.
On breakpoint changes, also clear or recompute only the inline properties and
state owned by the rebuilt behavior, so the preserved responsive CSS regains
control. Verify a fresh mobile load and desktop → mobile → desktop resize;
restarting scroll triggers alone does not reset a desktop-assigned width.

## Known GPU libraries

Identify canvas libraries and parameters with
[canvas-webgl-extraction.md](canvas-webgl-extraction.md), then follow
[gpu-track.md](gpu-track.md). Preserve the original render gate and fallback;
they are part of the observed behavior.
