# CSS Preservation — Step 3

For pages kept as captured markup plus their own stylesheets. It preserves cascade
and responsive behavior that a measured rebuild would otherwise need to recreate.
Skip this guide when you can read the page's rules directly and rebuild its sections
as components.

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
   Also record the initial DOM before the first scroll. Compare reveal classes,
   inline transforms, pin spacers, canvas readiness and lazy image state on the
   first visit and after returning to the top. Rebuild the transitions between
   these states. Starting with the visited state can skip the first reveal.
   Preserve native `loading="lazy"`, intrinsic sizing and aspect-ratio hints
   when localizing assets. If a download requires forcing a load, do that in
   a separate pass after freezing the markup. Compare document height, scroll
   offsets and the first expanding section before and after its images decode.
   A changed page height can move a proportional midpoint even when a section
   looks identical. Recheck the transition with a fresh visit and the same
   input. Avoid compensating with fixed offsets or empty space.
   On mobile, check the request trace for offscreen desktop artwork even
   when the first frame matches. Keep conditional sections unmounted until
   their breakpoint if the reference does. Recheck which images become
   available on scroll and on resize.
2. **Stylesheets** — preserve every `<link rel=stylesheet>` and `<style>` in
   document order, including styles inserted into the body. Preserve media
   and disabled state. Keep preloads separate from applied sheets. If the
   captured markup retains a body style, include it only once at its original
   position. Download linked stylesheets and retain the text of
   inline style blocks, including custom properties, media rules, and loader
   styles. Cascade order is source order across both forms; importing only the
   links can silently remove the theme and startup layout. Do not substitute
   one viewport's computed values for responsive rules. The asset metadata
   extractor records that order in `head.json` → `cssSources` and writes inline
   blocks to `css/inline-*.css`; use those files when assembling the clone.
   Entries with `location: adopted` come from `document.adoptedStyleSheets`.
   Apply them in array order after the document's styles, including styles
   in the body. Their CSSOM text is normalized. Treat the document base as a
   fallback for relative URLs and verify each resolved asset. Check
   `cssCoverage.unavailableAdopted` for unreadable or oversized sheets.
   Check `head.json` → `shadowCoverage` for open shadow hosts in the light
   DOM. A zero-size host can paint a full viewport through its children.
   Ordinary markup serialization omits those children. Inspect accessible
   roots separately, including nested roots. Rebuild their scoped markup,
   styles and events, remove original scripts and verify the rendered result.
   A zero count cannot rule out closed roots.
   Inspect `shadowCoverage.layout.boxes` for fixed or sticky children and
   controls. Their rectangles use viewport coordinates even if the host is
   zero-sized. These hints do not certify visibility or capture content.
   Check `nestedHosts`, `truncated` and `unavailable` before interpreting an
   empty list. Verify first-visit overlays across the document and open
   roots, including generated labels. Check persistence in a separate local
   visit and keep fresh and returning states distinct.
   If direct download fails, the extractor can preserve readable same-origin
   rules already loaded in the browser. These are normalized CSSOM captures
   (`status: captured`, `provenance: browser-cssom`, `exactSourceBytes: false`),
   not original response bytes. Check `cssCoverage` for unavailable sheets and
   unresolved imports before relying on the cascade; resolve relative assets
   against each source's recorded `baseUrl`. A successful extraction command
   alone does not establish complete stylesheet coverage.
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
   Both are allowed. Start each component file converted from a capture with
   `// Captured markup` so that QA can label it. The second must be reported as
   **captured markup**, never as a component rebuild. By itself it does not meet the default React +
   Tailwind deliverable; use it as preservation evidence or report a
   user-requested alternative. Apply the linked and inline styles in their captured
   order, including resets and globals. Remove every original `<script>` and preload
   link; do not load or proxy the original runtime.
   Check the parsed tree against the live parent and child relationships.
   Removing a script can make the next element match `:first-child`.
   Check sibling order, flex basis and the height of sticky ancestors.
   If a removed nonvisual sibling changed selector matching, scope the
   affected rule to its original target or preserve that verified slot
   with an empty, inert `<template></template>` where valid. Never restore
   script attributes or contents. Check adjacent selectors and the return
   scroll after the change.
   For a standalone capture use the [detached copy checks](field-guide.md#authored-layout-and-canvas).
   With a full checkout use `preserveCapturedSlots(document.body, copy)`
   from `scripts/extract/captured-layout.mjs`
   immediately after `copy = document.body.cloneNode(true)`. On that detached
   copy it replaces hidden script, style and noscript elements with empty
   templates, including a sole child that affects `:empty`. Then sanitize
   the whole tree. Keep only the inert slots, never an original template's
   payload. Check tag-specific selectors separately. The JSX scaffold also
   preserves explicitly hidden structural slots.
   For example, a text splitter can insert block wrappers into a paragraph.
   Re-parsing that string closes the paragraph early, changes the inherited font
   and adds an empty paragraph. Before the first browser reparse, run
   `python3 scripts/extract/protect_paragraphs.py clean-body.html new-body.html`
   on complete, sanitized post-hydration body markup. Use the new file in
   the implementation. Parse into a detached template, sanitize the tree,
   then call `restoreCapturedParagraphs(template.content)` from
   `captured-layout.mjs` immediately before mounting. Do not serialize
   the restored DOM again. The helper cannot recover a paragraph already
   split by the parser. Compare the row count, font, row heights and the next
   section's top. Verify both the first and last repeated row.
   Repeat the structure check at each target width. If the original mounts
   different controls or wrappers at a narrow breakpoint, collect a fresh
   narrow snapshot and implement that branch in the responsive component.
   Check both a cold load and a resize. A separate narrow build validates
   only the captured width.
   If the implementation also uses Tailwind, isolate its utility selectors
   from captured class names and avoid a second global reset. Check computed
   layout and type at desktop and mobile widths before a long QA sweep: a
   utility such as `.col-4` can silently override an authored grid class.
   Check emitted CSS even if you only scanned behavior code. A property
   named `hidden` can generate a display utility that overrides a captured
   breakpoint. With separate Tailwind v4 imports, apply the same unused
   `prefix(ucs)` to both theme and utilities and use the prefix only for
   authored classes. Keep the captured selectors intact.
   Set `build.cssMinify: false` in Vite and keep the preserved stylesheet out of
   the file that imports Tailwind. Lightning CSS drops `rotate`, `scale` and
   `translate` when `transform` follows in the same rule. Hover motion then
   disappears without an error.
   When the preserved stylesheet is itself compiled Tailwind, reuse its classes.
   Report that your own Tailwind build generates nothing until you author
   prefixed utilities.
   For a fresh v4 entry, call `capturedUtilityEntry(document.documentElement,
   './motion.ts')` from the same helper. Write the returned `css` into the new
   entry and use its `prefix` on authored utilities. Do not replace an
   existing application's imports without migrating its utilities.
   Turn off the build's CSS minifier (Vite: `build: { cssMinify: false }`).
   It can merge a selector list that uses `:has()` into `:is()`. The whole list
   then takes its highest specificity, and another `!important` rule can win.
   If captured selectors address children of `body`, such as `body > main`,
   render those elements there and not inside the framework's root element.
   Check root/canvas widths and fixed-control bounds against the viewport:
   clipped overflow can conceal desktop coordinates baked into mobile output.
   Inspect intrinsic children as well as their container. A dock can have
   correct anchors while captured button widths or a synthesized inner
   `width: 100%` keep it wider than the reference after mobile labels hide.
   Compare container and item bounds with labels visible and hidden before
   declaring the responsive sizing repaired; fix generation rather than adding
   a site-specific width override.
   Verify the rendered tree after insertion, not only the captured string:
   DOM-created animation wrappers can contain block nodes inside paragraphs
   that an HTML parser reparents. Preserve legal grouping before insertion,
   and rebuild width-dependent text splits rather than retaining desktop line
   wrappers on mobile. Do not hide orphaned content with compensating CSS.
   Preserve whitespace-only text nodes between inline text wrappers: deleting
   them can concatenate words, change mobile line wrapping, and shift every
   later section. Compare rendered text and line counts before adjusting heights.
   Check adjacent text nodes in counters and labels too. HTML serialization
   merges them, which can change glyph spacing even with identical text and
   styles. Each full scroll snapshot includes bounded `adjacentTextRuns`.
   On a detached, inert parse of that same snapshot, import
   `restoreAdjacentText` from `scripts/extract/restore-adjacent-text.mjs` and
   call `restoreAdjacentText(doc.documentElement, snapshot.adjacentTextRuns)`
   before resolving `childNodes` paths. It checks element paths, identity
   and exact text before splitting. Missing, truncated or conflicting evidence
   requires a fresh check. Keep the restored nodes through script removal
   and insertion. Serializing them again loses the boundaries. For a rebuilt
   component, verify its rendered text nodes and label width after hydration.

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
   as generated source: many computed values and 1440px sizes can remain inline, so
   on a page with few sections, writing the components by hand is often quicker. Preserve its text and structure while wiring state and
   motion in authored code. Compare section order, tops and document height with
   recon: preserve scroller ancestors and pinned containers. Reset proven
   animation-owned transforms/opacity through rebuilt state, including labels;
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
   Check whether a class in the settled capture releases paused animations.
   Inspect CSS masks and off-DOM image requests in the hero readiness trace.
   Compare a normal load, a delayed asset and the observed timeout path.
   Restore the source trigger and fallback separately. Keep both the delay
   from navigation and the delay from release to the first animation event.
   Test the observed viewport boundary on either side, including replay.
   Compare the first response, first visible hero and settled DOM. Check for
   first-visit, replay, reduced-motion and automated-browser branches. If an
   intro is skipped, keep that result and exercise an observed site-provided
   replay control or parameter separately on both sides. Record the trigger.
   For an overlay with a frequency hint, compare a clean visit and a second
   navigation in the same tab on each side. Verify actual dismissal, hero
   visibility and input release. Rebuild the observed visit behavior using
   local state, without copying any browser storage from the reference.
   Do not alter browser identity. Keep the human path unverified if unobserved.
   When a loader is present in the first response, restore its initial state
   before the client application mounts and keep its node through handoff.
   Observe the loader's removal and the next reveal trigger on the same
   visit. Preserve any intervening animation frames, cancellation paths and
   scroll unlock. Check the initial HTML and the running page for duplicates.
   Record the active classes on `html`, `body` and the loader's ancestors
   while it is visible. Restoring a removed child under the settled root
   classes can leave its entire subtree transparent. Track the last visible
   sample and the first hidden or detached sample separately. After the exit,
   verify that the layer stays gone, the hero paints and input reaches it.
   If entry requires a gesture, compare the page on both sides of that
   gesture. Report the gate and the scene it unlocks separately.
   Record the first wheel response separately from the next one. An opening
   panel can consume the first input while the document stays at zero. Check
   the visible panel, scroll owner and input delivery before fitting a scroll
   curve. Keep any dismissal action and subsequent wheel in separate steps.
   For a gallery, repeat the same gesture during the intro and after the
   photos spread. Inspect wheel `defaultPrevented`, `scrollEvents` and
   `stationaryWindowSubject` together. A canceled wheel can still pan the
   gallery. Compare the same tile's image, bounds and movement against an
   idle visit at each viewport. Check the row and column counts on both
   sides of the layout breakpoint before reusing a desktop arrangement.
   Also compare visible status messages, dialogs and fixed cards before any
   scroll, at the end of the page and after returning to the top. A card
   created at the end may still exist when the markup is saved. Preserve
   its contents as a template and restore the observed trigger, close action,
   timeout and revisit behavior. Verify both its initial absence and later
   appearance on fresh visits. Never hide all status messages to fix one
   stale card.
   Check the current document URL before and after each scroll sweep. A
   route change can replace the original page even when the scroll position
   returns to zero. Preserve the observations for that route and capture the
   intended initial state in a fresh visit.
   Measure heading, supporting copy, icon and media separately. Preserve
   delays relative to the observed trigger (font readiness, split completion,
   media decode, landing or scroll). A visible heading can share a viewport
   with a second section whose trigger is already active on first paint.
7. **Capture-time inline state** — elements mid-animation carry inline
   `opacity`/`transform` from the moment of capture. Your behavior code owns
   their initial state explicitly. Classify each transform before clearing it:
   masonry/grid libraries may use transforms for persistent column placement,
   not an animation phase. Rebuild that placement from measured columns, gaps,
   and item sizes; compare item rectangles and overlap as well as document
   height. Matching total height does not prove correct internal layout.
   Scroll snapshots (`states/scroll/<pct>pct.json`) also retain
   `inlinePercentageGeometry`: CSS Typed OM numeric percentages can preserve
   precision lost when `outerHTML` serializes inline geometry. This read-only
   evidence never changes source styles. Resolve each `nodePath` from the
   snapshot's document element using **childNodes** (including text nodes), then
   verify `tagName`, `id`, `className`, and `styleAttribute` before using its
   values. Never bind by tag/class ordinal or apply evidence to another stop.
   `supported: false` or nonzero `readErrors` means this evidence is unavailable
   or partial; complex `calc()` values are not reconstructed. Trajectory files
   omit this detail. Inspect the authored layout before choosing a correction.
   Also inspect pixel-sized inline dimensions
   on dialogs and other responsive wrappers: a captured desktop height can
   clip mobile controls even when the preserved CSS is correct. Clear runtime
   dimensions for mobile; match SSR styles by node identity, never tag/class
   ordinal (hydration interleaves nodes).
   Audit captured state classes too: `is-ready`, `is-inview`, or similar tokens
   can freeze a settled video/reveal state even when inline styles are clean.
   Use observed class changes and source handlers to identify the owning event
   (media readiness, viewport entry, or user action), then rebuild that state in
   React. Check the initial, active, and reset states. Do not strip classes by
   name alone: a static author class may look stateful, and generated markup
   cannot infer every lifecycle driver.
8. **Rebuild behaviors only** — smooth scroll, GPU mounts, state machines,
   toggles, from `motion.json` numbers. CSS-driven effects (keyframes,
   transitions, scroll timelines) arrived with the stylesheets; do not
   reimplement them.
   An animated transform/filter on an ancestor can change a fixed descendant's
   containing block. Match the reference's wrapper lifecycle and cleanup;
   leaving an identity transform is not equivalent to restoring `none`.
   Preserve backdrop siblings and pseudo-elements as well as the main content:
   a translucent gradient or `mix-blend-mode` effect depends on the layers
   behind it. Equal computed styles on the foreground do not prove equal
   compositing. Compare representative background pixels and inspect the
   surrounding layer stack before adjusting animation durations or thresholds.
   For an SSR reference, compare initial HTML and first paint with the rebuilt
   startup. When needed, prerender the authored components in their initial state
   and hydrate that same state; do not replace the intro with settled markup or
   compensate for a different paint sequence with arbitrary delays.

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
