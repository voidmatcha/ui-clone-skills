# Compositing — Step 4

Match hosts, `body` overlays, stacking, positioning and pointer behavior.
Keep effects independent unless drivers coincide. Resize buffers to CSS
dimensions × DPR on container resize. Release contexts on unmount.
Pause offscreen loops with IntersectionObserver. Use posters for reduced
motion and missing effects. Disclose gaps.

```bash
python -m ui_clone.fast gpu <impl-url> <component> <session> --ref-root tmp/ref
```

Review `gpu-composite.json`. Fix liveness failures before final motion
and palette QA. Identify overlapping canvases on both live pages.
Keep the reference's canvas order: QA pairs stacks by kind and order.
`NO_TARGETS` means zero WebGL/WebGPU checks even on successful exit.
Inspect Canvas2D and unknown surfaces separately.
