# Canvas/WebGL Extraction — Step 3

Used from [recon-routing.md](recon-routing.md) step 3 and
[gpu-track.md](gpu-track.md) whenever a `CANVAS2D`/`CANVAS_UNKNOWN`/`WEBGL*`
surface's driver is unclear. Identify the engine before deciding whether to
reuse a library, capture and replay it, or fall back to a poster.

## Identify the driver first

```bash
agent-browser --session <s> eval "(() => {
  const r = performance.getEntriesByType('resource').map(e => e.name);
  return JSON.stringify({
    spline: r.filter(u => u.includes('spline') || u.includes('.splinecode')),
    rive: r.filter(u => u.includes('.riv')),
    lottie: r.filter(u => u.includes('lottie') || u.includes('bodymovin')),
    glb: r.filter(u => u.includes('.glb') || u.includes('.gltf'))
  }, null, 2);
})()"
```

| Engine | Network signal | Bundle pattern |
|--------|----------------|-----------------|
| Spline | `.splinecode`, `draco_decoder.wasm` | `SplineRuntime`, OGL `vertex:`/`fragment:` |
| Three.js | `.glb`/`.gltf` | `THREE.`, `PerspectiveCamera`, `WebGLRenderer` |
| Rive | `.riv` | `RiveCanvas`, `rive-wasm` |
| Lottie | animation JSON | `lottie-web`, `bodymovin` |
| Custom WebGL | canvas only | `getContext('webgl')`, raw GLSL strings |

Download the JS chunks the same way as [bundle-analysis.md](bundle-analysis.md)
(`curl` to `tmp/ref/<c>/bundles/`, never `WebFetch`, read-only grep only —
never execute a bundle).

## Known library → reuse with captured props

Spline/Rive/Lottie/three.js scenes are data-driven: the scene file controls
the animation, the bundle only wires it to DOM events. When the bundle names
one of these (or `@paper-design`, `unicorn.studio`, `spline-viewer`,
`@react-three`, `ogl`), this is the fast, high-fidelity path — install the
same package, pass the same props, point it at the same scene/asset URL.
That is SOURCE fidelity and faster than rebuilding a lookalike.

1. **Scene/asset URL** — grep the resource list above for the `.riv`,
   `.splinecode`, `.json`, or `.glb` URL and download it.
2. **Interaction wiring** — grep the bundle for the engine's event API:
   `stateMachineInputs|SMIInput|SMITrigger` (Rive), `splineMouseDown|
   SplineEventName` (Spline), `lottie.loadAnimation|playSegments|setSpeed`
   (Lottie). Map each hit to its trigger (hover, click, scroll) and record
   states/transitions.
3. **Reference frames** — capture each state (default, hover, post-click) as
   a screenshot so the built mount can be compared state-by-state, not just
   at rest.
4. **Playback defaults** — `autoplay`, `loop`, `speed` from the load call, for
   a non-interactive loop that needs no state-machine wiring at all.

For a custom three.js scene, extract concrete values instead of reusing a
package:

| Category | grep pattern | Extract |
|----------|-------------|---------|
| Camera | `PerspectiveCamera\|fov\|camera\.position` | FOV, position, near/far |
| Renderer | `WebGLRenderer\|antialias\|alpha\|pixelRatio` | antialias, alpha, dpr cap |
| Particles | `Float32Array\|BufferGeometry\|Points` | count, buffer attributes |
| Distribution | `Math\.cos\|Math\.sin\|Math\.random` | position formula |
| Colors | `Color\|0x[0-9a-fA-F]{6}` | exact hex values |
| Shaders | `vertexShader\|fragmentShader\|gl_Position` | full GLSL source |
| Animation | `requestAnimationFrame\|rotation\.\|time\s*\+=` | speed, increment |

Common distributions: sphere shell `r*sin(phi)*cos(theta)`; disk-with-depth
`R*cos(angle)`, `R*sin(angle)`, `randFloat(-d, d)`; Fibonacci sphere
`acos(2*random-1)` for phi. Common defaults worth checking against:
`Math.min(dpr, 2)` pixel-ratio cap, `sizeAttenuation: true`, `depthWrite:
false` for transparent blending.

## When no engine is identifiable — capture, or poster

If the bundle shows only raw `getContext('webgl')` calls with no named
engine, or the shader is too dense to fully recover, see
[gpu-track.md](gpu-track.md) for the Spector.js/WebGPU Inspector capture-and-
replay path. When capture is blocked (cross-origin readback, obfuscated
minified shader, time budget), fall back honestly:

- Record a poster frame and label the gap in `known-gaps.md` — never invent a
  shader you could not read.
- A large canvas or any WebGL canvas still gets a short opaque-pixel
  reference sequence (a few frames over ~2s) even when scene extraction is
  incomplete, so the final compare can at least catch a static or
  wrong-palette substitute standing in for real motion. This is a cheap
  fallback signal, not a replacement for the extraction above.

## Non-negotiables

- Every implementation-critical fact is SOURCE, PARTIAL, or GUESS; never
  upgrade a label later to hide a gap.
- Never substitute a CSS gradient, image, or static canvas for a WebGL/WebGPU
  surface — [gpu-track.md](gpu-track.md)'s final check requires a live
  context over that region.
- Never run a downloaded bundle; grep only.
