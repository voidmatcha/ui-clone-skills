# GPU Track — Step 3

The GPU track of the default mode in [SKILL.md](SKILL.md): capture one
GPU-rendered surface and rebuild it as a verified, runnable local module.
Evidence before implementation — match what the page's GPU pipeline actually
does (shaders, uniforms, pass order, textures, timing) instead of hand-tuning a
lookalike.

## Intake

For each surface routed to this track in `ROUTING.md`, you already have the
selector, bounding box, context type, and guessed driver from
`surface-map.json`. Write everything under
`tmp/ref/<component>/effects/<surface-id>/`.

1. Lock the surface selector, viewport, context type, driver, and baseline
   frame. When the driver or capture method is still unclear, read
   [canvas-webgl-extraction.md](canvas-webgl-extraction.md).
2. If the bundle identifies a supported rendering library, install the same
   major version and port the measured scene graph, uniforms, textures, camera,
   timing, and resize behavior.
3. Otherwise capture a WebGL1/2 frame with Spector.js or a WebGPU frame with
   WebGPU Inspector. Save the command stream, shader sources, resources, and
   uniform values beside the baseline.
4. Trace those resources back into downloaded bundles and assets. Rebuild the
   smallest runnable render loop that reproduces the captured pass order, then
   compare it against the baseline before integrating it with the page.
5. If replay is impossible because evidence is blocked or incomplete, emit a
   poster plus an explicit known gap. Do not fabricate missing shader logic.

Do not substitute a CSS gradient, image, or 2D canvas for a WebGL/WebGPU
surface to save time. QA checks that the clone runs a live WebGL/WebGPU context
over each such region and fails it otherwise. When the bundle already names the
engine (a `data-engine="three.js r163"` attribute, a three.js scene with its
geometry, textures, and uniforms), port that scene with the same library and
values; that is usually faster than a lookalike and it is SOURCE fidelity.

## Non-negotiables

- **Honest labels.** Every implementation-critical fact is SOURCE, PARTIAL, or
  GUESS; the module carries a fidelity verdict that is never upgraded later.
- **No compensation tuning.** Do not nudge brightness, speed, noise scale, or
  color to hide missing evidence; record the gap in `known-gaps.md`.
- **Baseline before refactor.** Get a verified capture baseline running before
  turning it into an editable module.
- **Cross-origin honesty.** When readback is blocked, fall back to a captured
  poster frame and say so; do not invent a shader you could not read.

## Output

Expose the module through the mount lifecycle the composite step drives
([compositing.md](compositing.md)):

```js
export function mount(canvasEl, opts) { /* start renderer + rAF loop */ return handle }
export function unmount(handle)        { /* cancel rAF, loseContext, free GPU */ }
export function resize(handle, w, h, dpr) { /* drawing buffer + viewport */ }
```

Also emit a poster frame for reduced motion and for poster-only results.
Final QA checks each surface for rendering, animation, and palette parity
against the reference; a static or recolored substitute fails.
