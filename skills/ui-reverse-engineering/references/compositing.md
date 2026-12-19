# Compositing — Step 4

Mount each effect in its observed host, including `body` overlays. Preserve
ancestor stacking contexts, position/z-index and pointer-events. Background
canvases usually use `none`; reactive surfaces need source event behavior.

Size the drawing buffer to CSS dimensions × DPR. Observe container resize.
Dispose/unmount and lose GPU contexts to avoid browser context exhaustion.
Under reduced motion show the poster; pause offscreen loops with IntersectionObserver.
Keep effects independent unless they share a driver/baseline. Mount available
posters and disclose gaps instead of leaving empty containers.

```bash
python -m ui_clone.fast gpu <impl-url> <component> <session> --ref-root tmp/ref
```

Check `gpu-composite.json` before full QA and fix live-surface failures.
Final QA adds motion/palette comparisons; context liveness alone proves neither.
