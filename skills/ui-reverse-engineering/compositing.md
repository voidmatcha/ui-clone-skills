# Compositing — Step 4

Joins the DOM track's placeholder mounts with the GPU track's modules in the
default mode of [SKILL.md](SKILL.md). Most "the clone looks off" bugs live here:
an effect that renders in isolation sits at the wrong depth, swallows clicks,
or blurs once mounted.

Mount each module into its placeholder:

```js
const el = document.querySelector(MOUNT_SELECTOR);
const canvas = document.createElement('canvas');
el.appendChild(canvas);
const handle = mount(canvas, capturedOpts);
```

## Five usual failure points

1. **Size and DPR** — drawing buffer `cssWidth * dpr` by `cssHeight * dpr`,
   canvas CSS-sized to the container; call `resize()` from a ResizeObserver on
   the container, not only on window resize.
2. **Stacking** — copy `position` and `zIndex` from `surface-map.json`. A hero
   shader usually sits behind the copy.
3. **pointer-events** — copy the original. Background canvases are almost
   always `none`; cursor-reactive effects need events on.
4. **Teardown** — `unmount()` and `loseContext()` on unmount; leaked contexts
   hit the browser's ~16-context limit and later canvases go black.
5. **Reduced motion and offscreen** — render the poster frame under
   `prefers-reduced-motion: reduce`; pause the loop offscreen with an
   IntersectionObserver.

Keep multiple effects in independent containers and renderers unless they share
one driver and baseline, so one failure cannot black out the rest. When the GPU
track returned only a poster, mount the poster and list the gap; never ship an
empty container.

Before moving to the full QA sweep, verify that compositing did not replace or
lose a live GPU context:

```bash
python -m ui_clone.fast gpu <impl-url> <component> <session> --ref-root tmp/ref
```

This focused check writes `gpu-composite.json`. Fix a failing live surface now;
the final QA repeats the same liveness requirement and adds motion and palette.
