# Hover and CSS-State Transition Capture — Step 2C (css-hover)

Sub-doc of [capture-transitions.md](capture-transitions.md). Read for `css-hover` regions; other trigger types are in [capture-js-triggers.md](capture-js-triggers.md).

**Capture idle/active two states via eval + selector screenshot instead of video.**
Use video only when mid-transition frames matter — most hover/class/intersection comparisons need only two states.

**Choose activation method based on `triggerType`:**

### css-hover

Use the capture bridge for reference hover regions. It derives `regions.json`
from the transition spec when necessary, deduplicates identical
selector/trigger pairs, drives both real CDP hover and JavaScript hover events,
and records only non-identical PNG pairs:

```bash
python3 "$PLUGIN_ROOT/scripts/extract/capture-region-artifacts.py" \
  "$URL" "$SESSION" "$OUT_DIR"
```

The bridge uses the current `agent-browser --session <s> screenshot [selector] [path]`
interface. It writes explicit `artifacts.idle` and
`artifacts.active` paths plus `capture-region-artifacts-summary.json`.
When a hover rule is activated on an ancestor but changes a descendant, keep
the pointer hit area in `target` and record the changed descendant in
`affectedTarget`. The bridge marks the exact activation element first, then
accepts only affected matches contained by that element. Pointer dispatch and
activation geometry stay on `target`; computed styles, transition parameters,
and the tight comparison crop come from `affectedTarget`. A missing contained
affected element is a capture failure, not permission to measure an unrelated
match elsewhere in the document. When the affected selector matches nothing in
the document at all — checked at idle and again while the activation is
hovered — the bridge observes the activation in its own right and records the
descendant under `affectedTargetAbsent` instead of `affectedTarget`, so the
delta is never attributed to a target the implementation cannot be checked
against; `hover-state-compare` honours that field and does not re-derive the
descendant from `hover-css-rules.json`. A descendant that appears only while
hovered (a hover-mounted menu) is kept as an unproven candidate, and only
"descendant absent AND activation unchanged" retires the region.
Successfully observed pairs also replace auto-placeholder hover stubs in
`transition-spec.json` with live-capture provenance, the actual reference
frames, and measured property/duration/easing values. The bridge resolves a
probed region three ways. It RETIRES the candidate from `regions.json` only on
a reason in `RESOLVED_ABSENCE_REASONS` — `hover produced no observable change`,
or `affected selector not present in document and hover produced no observable
change` (the affected selector is absent AND the activation element itself
shows no delta). It KEEPS a region whose probe FAILED (selector not observable,
screenshot or crop failure, a computed-style change with no pixel delta, or
`opener control navigated instead of revealing`) as an unproven candidate, so a
corrected re-run still has something to re-probe. And it SKIPS without either
tag in the remaining cases — `scroll produced no observable change`, whose
negative is too weak to claim absence, and a dispatch-only region under an
authored spec, which is preserved rather than retired. An untagged skip leaves
unproven work the reference gate still counts.
It opens and closes `<project>-region-artifacts`; pass
`--reuse-session` only when the caller owns the named session lifecycle.
Auto-generated specs, dispatch-only regions, and interaction inventories are
reconciled to the selectors that live capture actually proved, with structured
skip reasons for stale entries. A non-hover dispatch stub is stale only when
its corresponding current `recon.json` and `motion-summary.json` signals are
explicitly false; active or unknown scroll/reveal/canvas/carousel signals remain
unsupported failures. Authored/manual inventories are never pruned; any
uncaptured obligation remains a failure for its owner to resolve.
Before capture, a non-capture-backed `regions.json` derived from an older
transition spec is refreshed when the current auto spec or its selector/trigger
signature differs. Authored regions and bridge-stamped live captures are not
overwritten.
Promoted `source_chunk` values must resolve to real files under `css/`,
`bundles/`, or `html/`. Legacy tooling labels are replaced from a matching
`hover-css-rules.json` `sourceFile` when available, otherwise with the explicit
`inline init` sentinel. This repair also runs for preserved live hover
transitions that were not recaptured, without changing their animation fields
or reference frames.

#### Never pair `hover <selector>` with `screenshot <selector>`

`agent-browser --session <s> screenshot <selector> <path>` is an element-clipped capture, and
it scrolls the element into view before shooting. Two things follow, and both
turn a real hover delta into a silently identical PNG pair:

- The scroll-into-view moves the element out from under the pointer, so the
  CSS `:hover` chain ends before the frame is taken.
- Element-clipped captures come back uniformly blank for in-flow content that
  sits outside the initially painted viewport.

So a hand-rolled `hover <sel>` → `screenshot <sel> active.png` sequence reports
`changed_px=0` for a button that visibly changes background on hover. A zero
delta from that sequence is a capture defect, not evidence that the region is
inert — do not discard the region on it.

`capture-region-artifacts.py` is the default path precisely because it avoids
this: it captures the **viewport** for both states and post-crops the measured
CSS-pixel box afterwards, from the same box for both frames. Use the bridge.
When capturing by hand — a region the bridge cannot address, or a one-off probe
— reproduce its shape:

```bash
# 1. Center the element and read its viewport-relative box (do NOT use `hover`)
agent-browser --session <s> eval "(() => { const e=document.querySelector('<sel>');
  e.scrollIntoView({block:'center',behavior:'instant'}); return 'ok'; })()"
agent-browser --session <s> wait 900
BOX=$(agent-browser --session <s> eval "(() => { const r=document.querySelector('<sel>').getBoundingClientRect();
  return Math.round(r.x)+' '+Math.round(r.y)+' '+Math.round(r.width)+' '+Math.round(r.height); })()" | tr -d '\"')
read -r BX BY BW BH <<< "$BOX"

# 2. Idle: park the pointer away from the element, capture the VIEWPORT
agent-browser --session <s> mouse move 5 5
agent-browser --session <s> wait 600
agent-browser --session <s> screenshot /tmp/vp-idle.png

# 3. Active: real pointer move to the element centre — no scroll happens now
agent-browser --session <s> mouse move $((BX + BW/2)) $((BY + BH/2))
agent-browser --session <s> wait 800   # >= transitionDuration
agent-browser --session <s> screenshot /tmp/vp-active.png

# 4. Crop both viewports to the SAME box → clip/ref/<name>-{idle,active}.png
```

Rules that keep the pair honest:

- Read the box **after** the scroll settles and **before** hovering; a
  transform-based hover (scale, translate) changes the rect, and cropping each
  frame to its own box compares two different regions.
- Crop both frames from the same box, then diff. A nonzero delta is the only
  proof; `mouse move` alone is not.
- A hover whose visual change renders outside the border box (`box-shadow`,
  `outline`, blur, an absolutely positioned reveal) needs the crop box padded,
  or the delta lands outside the crop and reads as zero.
- If the delta is still zero, the effect usually belongs to an ancestor rather
  than the probed element — re-probe the activation ancestor before writing the
  region off. Record a genuinely inert region under `discarded` with its reason,
  per [detection](detection.md) Step 2A-3.
