# Click-Toggle / Click-Cycle Capture — Step 2C-click

Sub-doc of [capture-transitions.md](../capture-transitions.md). Read for `click-toggle` / `click-cycle` regions and the `regions.json` schema.

For each region with `triggerType: "click-toggle"` or `"click-cycle"`.

### click-toggle (binary state: accordion, dropdown, single toggle)

```bash
# 1. Scroll element into view
agent-browser --session <project> eval "(() => {
  const el = document.querySelector('<selector>');
  el.scrollIntoView({ block: 'center' });
  const r = el.getBoundingClientRect();
  return JSON.stringify({ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) });
})()"
agent-browser --session <project> wait 500

# 2. Capture idle state — clip the CONTENT area, not just the button
# The content area is the sibling/child that changes (panel, dropdown, accordion body)
agent-browser --session <project> screenshot '<content-selector>' \
  $OUT_DIR/transitions/ref/<name>-idle.png

# 3. Click to activate
agent-browser --session <project> click <selector>
agent-browser --session <project> wait 500

# 4. Verify state changed
agent-browser --session <project> eval "(() => {
  const el = document.querySelector('<selector>');
  return JSON.stringify({
    ariaExpanded: el.getAttribute('aria-expanded'),
    dataState: el.getAttribute('data-state'),
  });
})()"

# 5. Capture active state
agent-browser --session <project> screenshot '<content-selector>' \
  $OUT_DIR/transitions/ref/<name>-active.png

# 6. Restore: click again to toggle back (or reload if one-way)
agent-browser --session <project> click <selector>
agent-browser --session <project> wait 300
```

### click-cycle (N states, e.g., tabs)

```bash
# For each tab/pill in the group:
# Click tab 0 (should already be active, but ensure consistent state)
agent-browser --session <project> click <tab-selector-0>
agent-browser --session <project> wait 500
agent-browser --session <project> screenshot '<content-selector>' \
  $OUT_DIR/transitions/ref/<name>-state-0.png

# Click tab 1
agent-browser --session <project> click <tab-selector-1>
agent-browser --session <project> wait 500
agent-browser --session <project> screenshot '<content-selector>' \
  $OUT_DIR/transitions/ref/<name>-state-1.png

# ... repeat for all tabs

# Restore to first state
agent-browser --session <project> click <tab-selector-0>
agent-browser --session <project> wait 300
```

### Validation

- Each selector crop must decode as a nonempty image; small valid element crops may be under 10KB
- idle vs active must differ (if identical, the click had no effect — remove from `regions.json`)
- For click-cycle: at least 2 states must differ from each other

### regions.json schema

**click-toggle:**
```json
{
  "triggerType": "click-toggle",
  "selector": "button[data-tab='pricing']",
  "bounds": { "x": 100, "y": 500, "w": 200, "h": 40 },
  "stateCount": 1,
  "artifacts": {
    "idle": "transitions/ref/pricing-idle.png",
    "active": "transitions/ref/pricing-active.png"
  }
}
```

**click-cycle:**
```json
{
  "triggerType": "click-cycle",
  "selector": ".tab-group",
  "bounds": { "x": 100, "y": 500, "w": 800, "h": 400 },
  "stateCount": 3,
  "artifacts": {
    "state-0": "transitions/ref/tabs-state-0.png",
    "state-1": "transitions/ref/tabs-state-1.png",
    "state-2": "transitions/ref/tabs-state-2.png"
  }
}
```

---
