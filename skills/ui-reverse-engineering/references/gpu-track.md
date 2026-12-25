# GPU Track — Step 3

The GPU track in [SKILL.md](../SKILL.md): rebuild each captured surface as a
verified local module, matching shaders, uniforms, pass order, textures, and
timing rather than hand-tuning a lookalike.

## Intake

For each surface routed to this track in `ROUTING.md`, you already have the
selector, bounding box, context type, and guessed driver from
`surface-map.json`. Write everything under
`tmp/ref/<component>/effects/<surface-id>/`.

Check which renderer actually drew the first visible frame. Some sites
create a WebGL context, detect a software renderer such as SwiftShader,
hide the canvas and show a CSS poster. Record the renderer family, canvas
visibility, background and evidence of repeated draws. Never create a
context just to probe an uninitialized canvas. A poster match covers only
that branch. If the site exposes a 3D replay option, exercise it on both
sides in separate fresh visits. Keep the ordinary visit in the report.
Compare fixed scene times separately from continuous camera motion, input
response and wall-clock loading. Report an unobserved 3D branch as a gap.

1. Lock the surface selector, viewport, context type, driver, and baseline
   frame. When the driver or capture method is still unclear, read
   [canvas-webgl-extraction.md](canvas-webgl-extraction.md).
2. If the bundle identifies a supported rendering library, pin its observed
   version/revision before porting the scene graph, uniforms, textures, camera,
   timing, and resize behavior. Matching only the major version is insufficient
   for pre-1.0 renderers; if the exact revision is unknown, record that gap.
3. For Canvas 2D, use the [manual trace](field-guide.md#authored-layout-and-canvas) when working alone.
   With a full checkout use `scripts/extract/canvas2d-rebuild.mjs`
   in a fresh diagnostic context. Install `installCanvas2DProbe` with
   `page.addInitScript` before navigation. At each predetermined time, read
   `window.__ucsCanvas2D(canvas)` and record the measured clock, scroll
   position and direction. Keep failed reads. The probe records vector
   paths, text, image references and one level of canvas tiles. It snapshots
   linear, radial and conic gradients at paint time, including the order
   of repeated stops. Patterns, clipping, arbitrary pixel writes and budget
   overruns still require a separate implementation.

   When fractional CSS dimensions leave the clear rectangle less than one
   backing pixel short, try `{verifyClearEdges: true}` on a separate visit.
   The probe checks the last row and column for transparency before dropping
   history. Pixel reads can change frame timing. Keep scoring visits unprobed.

   For a dedicated noise layer, `measureGrain(canvas)` reports pixel statistics.
   Use `drawUniformGrain(canvas, {width, height})` only if the source confirms
   opaque uniform grayscale noise. Regenerate it at the observed cadence and
   preserve CSS compositing. Record the raw pixel difference between random
   realizations even when their distributions match.

   In the rebuilt page load the local font rules, await
   `loadCanvas2DFonts(pose)` and verify the matched faces. Supply a map from
   each original image URL to its decoded, verified local image. Call
   `drawCanvas2DPose(canvas, pose, assets)` on a dedicated canvas for one
   state. For motion, `canvas2DTrack(canvas, samples, assets)` returns a
   function taking elapsed milliseconds. Supply increasing `{ms, pose}`
   samples on one clock. It holds the preceding sample and returns false
   outside the window. Wire the appropriate clock to the rebuilt behavior.
   For cumulative tile drawings, pass `{recordProgress: true}` when installing
   the probe. `canvas2DProgress(canvas, pose, assets)` seeks the recorded
   command sequence on the source performance clock in 16 ms bins. Preserve
   its origin relative to the chosen trigger. A full clear starts new history.
   Initialize inside the component's mount effect after inserting the canvas.
   Scheduling a frame at module load can run before React attaches the node.
   Confirm the correct backing dimensions and at least two time-separated
   draw counts before scoring a moving surface. Retain any page errors.
   Check font fallback, changing pixels and a fresh timed return separately.
4. For a single-pass WebGL canvas, try
   `node scripts/extract/webgl-rebuild.mjs --url "$URL" --selector "$SELECTOR" --out "$NEW_SURFACE_DIR"`
   from the plugin root. Check `capture.json` for unsupported state and
   measured uniform tracks. Verify `renderer.mjs` against fresh draws,
   changed pixels and the original timeline. Phase zero starts at the
   first recorded sample. A bounded replay cannot certify later motion.
   Float vector and matrix uploads (`uniform*fv`, `uniformMatrix*fv`) support
   JavaScript arrays and captured `Float32Array` payloads. Replay fits the
   payload components while preserving transpose and WebGL2 upload offsets.
   Nonlinear components retain bounded sample holds; changing payload length
   or upload metadata requires another reconstruction path.
   For multi-draw WebGL, run `scripts/extract/scene-trace.mjs` on the same
   canvas and scroll path in each build and a repeat reference. Compare
   ordered traces with `python -m ui_clone.fast.scene_compare`. Inspect
   model-view orientation and draw counts even if projection matches.
   Keep composited pixels and continuous input response as separate checks.
   For a wheel-driven scene, select a consistent draw group in advance and
   [trace wheel motion](field-guide.md#render-order).
   Compare the input and return on the same visit. Preserve raw event timing,
   position crossings and screen recordings separately.
   For an early discrepancy, compare the same poses with the camera
   stationary. Check each object's world position, projected scale and
   render order before introducing a timing correction. Review
   [scroll timing](field-guide.md#repeated-inputs) for repeat controls.
   When the scene advances continuously in JS, use the
   [controlled clock](field-guide.md#render-order)
   to test whether rendering precedes a scroll update. Check the order
   across visits and [compare callback order](field-guide.md#render-order)
   under both clocks before changing the live render loop. Verify actual page
   positions, matrix changes and visible frames with native input too.
   For other surfaces, capture a WebGL1/2 frame with Spector.js or a WebGPU frame with
   WebGPU Inspector. Save the command stream, shader sources, resources, and
   uniform values beside the baseline.
5. Trace those resources back into downloaded bundles and assets. Rebuild the
   smallest runnable render loop that reproduces the captured pass order, then
   compare it against the baseline before integrating it with the page.
6. If replay is impossible because evidence is blocked or incomplete, emit a
   poster plus an explicit known gap. Do not fabricate missing shader logic.

QA requires live WebGL/WebGPU over each corresponding region; gradients,
images, and 2D canvases fail. When source identifies the engine (e.g.
`data-engine="three.js r163"`) and scene, port its library, geometry, textures,
uniforms, and values for SOURCE fidelity.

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
