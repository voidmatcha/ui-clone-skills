# Mousemove and Auto-Timer Capture — Steps 2D and 2E

Sub-doc of [capture-transitions.md](../capture-transitions.md). Read for cursor-reactive and auto-timer regions.

## Step 2D: Mousemove / cursor-reactive

**One video only** — no matrix screenshots. Record a continuous path that covers the whole element:

```bash
agent-browser --session <project> record start $OUT_DIR/transitions/ref/mousemove-<name>.webm
agent-browser --session <project> set viewport 1440 900
agent-browser --session <project> wait 3000

# Scroll to element — use scrollIntoView, check rect.top confirms it's in viewport
agent-browser --session <project> eval "(() => { document.querySelector('<selector>').scrollIntoView({block:'start'}); return window.scrollY; })()"
agent-browser --session <project> wait 1000

# Verify recording shows the element (not blank/wrong page)
agent-browser --session <project> screenshot /tmp/mousemove-verify.png
# Read the screenshot — if it shows the wrong content, the recording context hasn't caught up.
# In that case: agent-browser --session <project> wait 2000 and re-verify.

agent-browser --session <project> eval "(() => {
  const el = document.querySelector('<selector>');
  const r = el.getBoundingClientRect();

  // 10×10 grid raster path: top-left zigzag covering entire element
  const points = [];
  for (let row = 0; row < 10; row++) {
    for (let col = 0; col < 10; col++) {
      // Alternate row direction for raster scan
      const c = row % 2 === 0 ? col : 9 - col;
      points.push({
        x: r.left + r.width * (c + 0.5) / 10,
        y: r.top + r.height * (row + 0.5) / 10
      });
    }
  }

  // Also dispatch to document in case listener is on document/window
  let i = 0;
  const step = () => {
    const p = points[i];
    const evt = new MouseEvent('mousemove', { clientX: p.x, clientY: p.y, bubbles: true });
    el.dispatchEvent(evt);
    document.dispatchEvent(new MouseEvent('mousemove', { clientX: p.x, clientY: p.y, bubbles: true }));
    i++;
    if (i < points.length) setTimeout(step, 120);  // ~8s total for 100 points
  };
  step();
})()"

# 100 points × 120ms = ~12s
agent-browser --session <project> wait 13000
agent-browser --session <project> record stop
```

This single video shows the cursor sweeping the full element in a raster pattern — every region covered, movement visible throughout.

Update the region with:

```json
"artifacts": { "video": "transitions/ref/mousemove-<name>.webm" }
```

---

## Step 2E: Auto-timer transitions

Only record if the element visually changes on its own (no user interaction needed):

```bash
agent-browser --session <project> record start $OUT_DIR/transitions/ref/timer-<name>.webm
agent-browser --session <project> set viewport 1440 900
agent-browser --session <project> wait 3000

# Scroll to element (AFTER record start — record creates fresh context)
agent-browser --session <project> eval "(() => { document.querySelector('<selector>').scrollIntoView({block:'center'}); return window.scrollY; })()"
agent-browser --session <project> wait 1000

# Wait for 2-3 full cycles
agent-browser --session <project> wait <interval_ms * 3>
agent-browser --session <project> record stop
```

Update the region with:

```json
"artifacts": { "video": "transitions/ref/timer-<name>.webm" }
```

---
