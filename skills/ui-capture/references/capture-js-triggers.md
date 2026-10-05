# Swiper, js-class and Intersection Capture — Step 2C

Sub-doc of [capture-transitions.md](../capture-transitions.md). Read for Swiper carousels, `js-class` toggles, and scroll-triggered `intersection` entries.

### Swiper carousel

When `motion-summary.json` or the surface map reports a live Swiper, capture the
live runtime instance instead of treating library detection as sufficient:

```bash
python3 "$PLUGIN_ROOT/scripts/extract/capture-swiper-artifacts.py" \
  "$URL" "$SESSION" "$OUT_DIR"
```

The bridge owns and closes `<project>-swiper-artifacts`, discovers visible
`.swiper` elements that expose `el.swiper`, stops autoplay while measuring,
captures the current and `slideNext()` states, then restores the original
slide and autoplay state. It records `slidesPerView`, `spaceBetween`, `effect`,
`loop`, `speed`, and `autoplay` with explicit reference frames and merges the
result into existing live hover transitions. Selector screenshots are the
primary path. If an offscreen Swiper yields a blank or identical selector
capture, the bridge explicitly scrolls it into view, captures the viewport,
and post-crops the measured rectangle with ImageMagick. A missing or
pixel-identical live result remains an unsupported obligation and exits
non-zero; it is never promoted as transition evidence.

### js-class (e.g. flip card toggled by JS class)

```bash
# Confirm element position
agent-browser --session <project> eval "(() => {
  const el = document.querySelector('<selector>');
  el.scrollIntoView({ block: 'center' });
  const r = el.getBoundingClientRect();
  return JSON.stringify({ x: r.x, y: r.y, width: r.width, height: r.height });
})()"
agent-browser --session <project> wait 500

# Capture idle state
agent-browser --session <project> screenshot '<selector>' \
  $OUT_DIR/clip/ref/<name>-idle.png

# Force active state
agent-browser --session <project> eval "(() => {
  document.querySelector('<selector>').classList.add('<triggerClass>');
})()"
agent-browser --session <project> wait <transitionDuration + 100>

# Capture active state
agent-browser --session <project> screenshot '<selector>' \
  $OUT_DIR/clip/ref/<name>-active.png

# Restore original state
agent-browser --session <project> eval "(() => {
  document.querySelector('<selector>').classList.remove('<triggerClass>');
})()"
```

### intersection (scroll-triggered entry animation)

```bash
# reset: remove in-view state
agent-browser --session <project> eval "(() => {
  document.querySelectorAll('[data-in-view]').forEach(el => el.dataset.inView = 'false');
  document.querySelectorAll('.in-view, .is-visible, .animate').forEach(el => {
    el.classList.remove('in-view', 'is-visible', 'animate');
  });
})()"

# Confirm element position (after reset)
agent-browser --session <project> eval "(() => {
  const el = document.querySelector('<selector>');
  el.scrollIntoView({ block: 'center' });
  const r = el.getBoundingClientRect();
  return JSON.stringify({ x: r.x, y: r.y, width: r.width, height: r.height });
})()"
agent-browser --session <project> wait 300

# Capture before-animate state (without class)
agent-browser --session <project> screenshot '<selector>' \
  $OUT_DIR/clip/ref/<name>-before.png

# Force in-view state
agent-browser --session <project> eval "(() => {
  const el = document.querySelector('<selector>');
  el.classList.add('in-view');
  el.classList.add('is-visible');
  if (el.dataset.inView !== undefined) el.dataset.inView = 'true';
})()"
agent-browser --session <project> wait <transitionDuration + 100>

# Capture after-animate state
agent-browser --session <project> screenshot '<selector>' \
  $OUT_DIR/clip/ref/<name>-after.png
```

> **If IntersectionObserver adds its own class:** Check the class name first:
> ```bash
> agent-browser --session <project> eval "(() => document.querySelector('<selector>').className)()"
> # Scroll to trigger in-view, then check again
> ```
> Adjust the eval above with the confirmed class name.

Update each `css-hover` / `js-class` region with `artifacts.idle` and
`artifacts.active`, and each `intersection` region with `artifacts.before` and
`artifacts.after`. Run `capture-artifact-inventory-check.sh` before handoff;
do not leave bare trigger metadata for generation to interpret.

---
