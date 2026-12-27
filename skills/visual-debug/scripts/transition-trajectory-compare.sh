#!/usr/bin/env bash
# transition-trajectory-compare.sh — sample N scroll positions, AE-diff per point.
#
# Role in the motion-check pipeline:
#   This is the cheap settled-position pre-filter. It samples document
#   quartiles plus discovered pin/sticky and target-local intervals. It catches
#   missing, reversed, or phase-shifted scroll effects before the denser
#   settled-position comparison; it does not measure elapsed-time velocity.
#
# Standalone use is still supported for ad-hoc debugging (signal triage,
# regression bisecting); `video-motion-compare` also invokes this internally.
#
# Closes the "right end state, wrong trajectory" failure class. Static
# section-compare.sh only proves the resting frame matches. A scroll-scrub
# animation that arrives at the same end state via different easing or a
# different scroll threshold will pass section-compare and still feel wrong
# to a user. This script scrolls both ref and impl through the page at
# matched fractions of scrollHeight and AE-diffs each pair.
#
# Usage:
#   bash transition-trajectory-compare.sh <orig-url> <impl-url> <session> <ref-dir>
#
# Output:
#   <ref-dir>/transitions/trajectory/ref/<pct>.png
#   <ref-dir>/transitions/trajectory/impl/<pct>.png
#   <ref-dir>/transitions/trajectory/diff/<pct>.png
#   <ref-dir>/transitions/trajectory-result.txt   ← consumed by final motion QA
#
# Sample points (default): 0 25 50 75 100 (percent of document scrollHeight).
# Override: TRAJECTORY_POINTS="0 20 40 60 80 100"
#
# Threshold: per-point AE/Mpx ceiling, default 4000 (looser than section-compare
# since the intermediate frames include the in-flight transform — sub-pixel
# AA noise dominates). Override: TRAJECTORY_AE_PER_MPX_MAX=8000

set -euo pipefail

_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck source=../../../scripts/lib/viewport.sh
source "$(cd "$_SCRIPT_DIR/../../.." && pwd)/scripts/lib/viewport.sh"
# AE unit normalization (ImageMagick Q16 returns AE as count*65535). Without
# this the trajectory AE/Mpx ceiling saw 65535x-inflated values and rejected
# every point. See skills/visual-debug/scripts/lib/ae-quantum.sh.
# shellcheck source=lib/ae-quantum.sh
source "$_SCRIPT_DIR/lib/ae-quantum.sh"

VIEW_W="${VIEW_W:-1440}"
VIEW_H="${VIEW_H:-900}"
WAIT_REF="${WAIT_REF:-8000}"
WAIT_IMPL="${WAIT_IMPL:-6000}"
WAIT_SCROLL_SETTLE_MS="${WAIT_SCROLL_SETTLE_MS:-600}"
TRAJECTORY_POINTS="${TRAJECTORY_POINTS:-0 25 50 75 100}"
# Ceiling calibration (end-to-end run): a layout-aligned clone (DOM tops within
# 0.08px, Phase E "visually indistinguishable") measured a deterministic
# 4011 AE/Mpx at one sample point — cumulative 1/32px font-metric rounding
# rasterizes display-type glyphs one pixel apart. That is the documented
# sub-pixel-AA noise class this ceiling exists to absorb, so 4000 sat below
# the real noise floor. Every genuine divergence observed while calibrating
# measured 8k-175k AE/Mpx; 4200 keeps full detection power.
TRAJECTORY_AE_PER_MPX_MAX="${TRAJECTORY_AE_PER_MPX_MAX:-4200}"
FUZZ="${TRAJECTORY_FUZZ:-8%}"

ORIG_URL="${1:?Usage: transition-trajectory-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
IMPL_URL="${2:?Usage: transition-trajectory-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
SESSION="${3:?Usage: transition-trajectory-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
DIR="${4:?Usage: transition-trajectory-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"

if [[ "$DIR" != /* ]]; then
  DIR="$(pwd)/$DIR"
fi

if ! command -v agent-browser >/dev/null 2>&1; then
  echo "ERROR: agent-browser CLI not on PATH" >&2
  exit 2
fi
if ! command -v magick >/dev/null 2>&1; then
  echo "ERROR: ImageMagick (magick) not on PATH" >&2
  exit 2
fi

SESSION_REF="${SESSION}-tj-ref"
SESSION_IMPL="${SESSION}-tj-impl"

cleanup() {
  agent-browser --session "$SESSION_REF"  close 2>/dev/null || true
  agent-browser --session "$SESSION_IMPL" close 2>/dev/null || true
}
trap cleanup EXIT

OUT_DIR="$DIR/transitions/trajectory"
mkdir -p "$OUT_DIR/ref" "$OUT_DIR/impl" "$OUT_DIR/diff"

structural_only_mode() {
  python3 - "$DIR" <<'PY'
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ref_dir = Path(sys.argv[1])
asset_sub = ref_dir / "asset-substitution.json"
result = ref_dir / "sections" / "result.txt"
if not asset_sub.exists() or not result.exists():
    print("false")
    raise SystemExit(0)
try:
    data = json.loads(asset_sub.read_text(encoding="utf-8"))
except Exception:
    print("false")
    raise SystemExit(0)
if not data.get("structuralOnlySections"):
    print("false")
    raise SystemExit(0)
text = result.read_text(encoding="utf-8", errors="replace")
m = re.search(r"\*\*Result:\s*(\d+)\s+PASS,\s*(\d+)\s+FAIL,\s*(\d+)\s+SKIP,\s*(\d+)\s+STRUCTURAL_ONLY", text)
if not m:
    print("false")
    raise SystemExit(0)
fail = int(m.group(2))
structural = int(m.group(4))
print("true" if fail == 0 and structural > 0 else "false")
PY
}

# Open both sites once; reuse the session for every scroll-sample point so
# scroll-scrub timelines stay continuous instead of re-initializing per probe.
ENTRY_QA=""
if [ -f "$DIR/fast-qa.json" ]; then ENTRY_QA="$DIR/fast-qa.json"; fi
ENTRY_KEY="$(ab_scroll_entry "$ENTRY_QA" "$ORIG_URL" "$IMPL_URL" "$VIEW_W")" || exit 2
ab_open_at_viewport "$SESSION_REF"  "$ORIG_URL" "$VIEW_W" "$VIEW_H" "$((WAIT_REF / 1000))"
ab_open_at_viewport "$SESSION_IMPL" "$IMPL_URL" "$VIEW_W" "$VIEW_H" "$((WAIT_IMPL / 1000))"
if [ -n "$ENTRY_KEY" ]; then
  for side in ref impl; do
    session="$SESSION_REF"
    if [ "$side" = impl ]; then session="$SESSION_IMPL"; fi
    ab_scroll_entry "$ENTRY_QA" "$ORIG_URL" "$IMPL_URL" "$VIEW_W" \
      "$ENTRY_KEY" "$session" "$side" "$OUT_DIR/entry/$side" || exit 2
  done
fi

# Dynamic-element masking (end-to-end run): trajectory compares FULL frames at
# matched scroll fractions, so content whose state is TIME-coupled — video
# frames, timer carousels, autoplaying media — diverges by phase on every
# sample and buries the actual scroll-driven trajectory under noise (all 5
# points exceeded the ceiling on a 14/14-section-PASS clone). Mask the same
# dynamic families section-compare masks: base media tags + transition-spec
# entries declared dynamic:true. Media poster siblings are time-coupled to
# video readiness too, so mask only images immediately paired with a video;
# ordinary static images remain fidelity evidence. A class substring can
# match a whole section on just one side even with identical selector lists.
# Keep carousels and slideshows visible unless explicitly declared dynamic.
DYN_SELECTORS="canvas, video, img:has(+ video), video + img, iframe, nav, section:has(canvas), [class*=\"playground\"]:has(canvas)"
if [ -f "$DIR/transition-spec.json" ]; then
  EXTRA_DYN=$(python3 - "$DIR/transition-spec.json" <<'PY' 2>/dev/null || true
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit(0)
targets = [
    str(t.get("target") or "") for t in d.get("transitions") or []
    if isinstance(t, dict) and t.get("dynamic") is True
]
print(", ".join(t for t in targets if t and '"' not in t))
PY
)
  [ -n "$EXTRA_DYN" ] && DYN_SELECTORS="$DYN_SELECTORS, $EXTRA_DYN"
fi

PROTECTED_TRAJ_TARGETS=""
if [ -f "$DIR/transition-spec.json" ]; then
  PROTECTED_TRAJ_TARGETS=$(python3 - "$DIR/transition-spec.json" <<'PY' 2>/dev/null || true
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit(0)
out = []
for t in d.get("transitions") or []:
    if not isinstance(t, dict) or t.get("dynamic") is True:
        continue
    target = str(t.get("target") or "").strip()
    if not target or '"' in target or "'" in target:
        continue
    animation = t.get("animation") if isinstance(t.get("animation"), dict) else {}
    labels = [
        str(t.get("id") or ""),
        str(t.get("trigger") or ""),
        str(t.get("type") or ""),
        str(animation.get("type") or ""),
    ]
    if any(kind in label for label in labels for kind in ("scroll-state-machine", "scroll-scrub")):
        out.append(target)
print(", ".join(dict.fromkeys(out)))
PY
)
fi

MASK_JS="(() => { const protectedTargets = '${PROTECTED_TRAJ_TARGETS}'.split(',').map((s) => s.trim()).filter(Boolean); for (const sel of protectedTargets) { for (const el of document.querySelectorAll(sel)) { const st = getComputedStyle(el); const r = el.getBoundingClientRect(); if (st.display !== 'none' && st.visibility !== 'hidden' && Number.parseFloat(st.opacity || '1') > 0.01 && r.width > 1 && r.height > 1) { el.setAttribute('data-ui-clone-traj-protected', 'true'); } } } const st = document.createElement('style'); st.id='__traj-mask__'; st.textContent = '${DYN_SELECTORS} { visibility: hidden !important; }'; document.head.appendChild(st); if (protectedTargets.length) { const rst = document.createElement('style'); rst.id='__traj-mask-target-restore__'; rst.textContent = '[data-ui-clone-traj-protected], [data-ui-clone-traj-protected] * { visibility: visible !important; }'; document.head.appendChild(rst); } return 'masked'; })()"
agent-browser --session "$SESSION_REF" eval "$MASK_JS" >/dev/null 2>&1 || true
agent-browser --session "$SESSION_IMPL" eval "$MASK_JS" >/dev/null 2>&1 || true

read_scroll_range() {
  local session="$1"
  agent-browser --session "$session" eval \
    "(() => { const lenis = window.lenis; if (lenis && Number.isFinite(Number(lenis.limit)) && Number(lenis.limit) > 0) return Math.max(0, Number(lenis.limit)); return Math.max(document.documentElement.scrollHeight - window.innerHeight, 0); })()" \
    2>/dev/null | tr -d '\n\r ' || echo "0"
}

set_scroll_position() {
  local session="$1" y="$2"
  agent-browser --session "$session" eval \
    "(() => { const y = $y; const lenis = window.lenis; if (lenis && typeof lenis.scrollTo === 'function' && Number(lenis.limit) > 0) { lenis.scrollTo(y, {immediate: true, force: true}); return Math.round(Number(lenis.scroll) || y); } window.scrollTo({top: y, behavior: 'instant'}); return Math.round(window.scrollY); })()" \
    >/dev/null
}

read_scroll_position() {
  agent-browser --session "$1" eval \
    "(() => { const lenis = window.lenis; const y = lenis && Number(lenis.limit) > 0 ? Number(lenis.scroll) : window.scrollY; return Math.round(y); })()" \
    2>/dev/null | tr -d '\n\r ' || true
}

# A page can keep moving after the jump: a snap starts late and carries it to
# the next stop. Wait until both pages stay at one place, for up to 3 seconds.
wait_scroll_rest() {
  local before="" now="" still=0 _look
  for _look in $(seq 1 15); do
    now="$(read_scroll_position "$SESSION_REF") $(read_scroll_position "$SESSION_IMPL")"
    if [ "$now" = "$before" ]; then still=$((still + 1)); else still=0; fi
    [ "$still" -ge 2 ] && return 0
    before="$now"
    sleep 0.2
  done
  echo "scroll still moving 3 s after the jump: $now" >&2
}

# Scroll height may differ between ref and impl when the impl viewport's
# content is shorter (lazy images, missing sections). Use ref's scrollHeight
# as the trajectory ruler; impl scrolls to the same FRACTION, not the same
# pixel — that's the only way a 0.8x-height impl can be compared trajectory-
# wise against the ref without phase-shifting every sample point.
REF_HEIGHT=$(read_scroll_range "$SESSION_REF")
IMPL_HEIGHT=$(read_scroll_range "$SESSION_IMPL")

echo "ref scroll-range: ${REF_HEIGHT}px  impl scroll-range: ${IMPL_HEIGHT}px"

if [ "$REF_HEIGHT" -le 0 ] && [ "$IMPL_HEIGHT" -le 0 ]; then
  # Pages don't scroll — trajectory is undefined but not a failure.
  {
    echo "# trajectory-compare: no-scroll page"
    echo "✅ skipped: neither page scrolls; trajectory check N/A"
  } > "$DIR/transitions/trajectory-result.txt"
  exit 0
fi

# Coarse document fractions can jump over a short pin/sticky interval. Sample
# three interior points for every substantial reference interval. Preserve two
# decimal places: rounding a 100,000px page to a whole percent can move a probe
# 500px and miss the interval it was meant to cover.
POINTS_JS="$_SCRIPT_DIR/lib/discover-trajectory-points.js"
INTERVAL_POINTS=""
if [ -f "$POINTS_JS" ]; then
  INTERVAL_POINTS=$(sed "s/globalThis.__UI_CLONE_SCROLL_LIMIT__/$REF_HEIGHT/g" "$POINTS_JS" \
    | agent-browser --session "$SESSION_REF" eval --stdin \
    2>/dev/null | tr -d '"\n\r' || true)
fi
if [ -n "$INTERVAL_POINTS" ]; then
  TRAJECTORY_POINTS=$(printf '%s\n' "$TRAJECTORY_POINTS $INTERVAL_POINTS" \
    | tr ' ' '\n' | awk '/^[0-9]+([.][0-9]+)?$/' | sort -n | uniq | paste -sd ' ' -)
  echo "pin/sticky interval samples: $INTERVAL_POINTS"
fi

settle_scroll_fraction() {
  local pct="$1"
  local ref_range="$REF_HEIGHT"
  local impl_range="$IMPL_HEIGHT"
  local _pass

  # The first jump can activate content-visibility/lazy layout and change the
  # live scroll range. Browser scroll anchoring may then move one side while
  # leaving the other at the requested offset. Re-read both ranges and apply
  # the same fraction until the post-activation range has been observed and
  # applied. Three passes are intentional: some pin runtimes publish their new
  # range only after the second jump's paint, so a two-pass probe can still
  # capture one side at the old fraction.
  for _pass in 1 2 3; do
    if [ "$_pass" -ge 2 ]; then
      ref_range=$(read_scroll_range "$SESSION_REF")
      impl_range=$(read_scroll_range "$SESSION_IMPL")
    fi
    [[ "$ref_range" =~ ^[0-9]+([.][0-9]+)?$ ]] || ref_range="$REF_HEIGHT"
    [[ "$impl_range" =~ ^[0-9]+([.][0-9]+)?$ ]] || impl_range="$IMPL_HEIGHT"

    REF_Y=$(awk -v h="$ref_range" -v p="$pct" 'BEGIN { printf "%d", h * p / 100 }')
    IMPL_Y=$(awk -v h="$impl_range" -v p="$pct" 'BEGIN { printf "%d", h * p / 100 }')
    set_scroll_position "$SESSION_REF" "$REF_Y"
    set_scroll_position "$SESSION_IMPL" "$IMPL_Y"
    sleep "$(awk -v ms="$WAIT_SCROLL_SETTLE_MS" 'BEGIN { printf "%.3f", ms/1000 }')"
  done
  wait_scroll_rest
}

REPORT="$DIR/transitions/trajectory-result.txt"

_GLOBAL_TRAJECTORY_POINTS="$TRAJECTORY_POINTS"
if [ -n "$PROTECTED_TRAJ_TARGETS" ]; then
  # Global quarter-page probes miss early/local scrubs. Preserve those probes
  # and add observed changing intervals' start/mid/end without inventing ranges.
  _SAMPLE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
  if ! _LOCAL_POINTS=$(PYTHONPATH="$_SAMPLE_ROOT" python3 -m ui_clone.trajectory_samples "$DIR" "$PROTECTED_TRAJ_TARGETS" $TRAJECTORY_POINTS); then
    printf '%s\n' '❌ Local trajectory range evidence missing; inspect transitions/trajectory-sampling.json' > "$REPORT"
    exit 2
  fi
  TRAJECTORY_POINTS="$_LOCAL_POINTS"
fi

STRUCTURAL_ONLY_MODE="${STRUCTURAL_TRAJECTORY_MODE:-$(structural_only_mode)}"
if [ "$STRUCTURAL_ONLY_MODE" = "true" ]; then
  SIG_DIR="$OUT_DIR/structural"
  mkdir -p "$SIG_DIR"
  # Structural comparison needs a selector that identifies the moving surface.
  # Accept an explicit override or asset-substitution declaration; an implicit
  # site-specific default would make an empty target set look authoritative.
  STRUCT_SELECTOR="${STRUCTURAL_TRAJECTORY_SELECTOR:-}"
  if [ -z "$STRUCT_SELECTOR" ]; then
    STRUCT_SELECTOR=$(python3 - "$DIR/asset-substitution.json" <<'PY' 2>/dev/null || true
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit(0)
sel = d.get("structuralMotionSelector")
if isinstance(sel, str) and sel.strip():
    sys.stdout.write(sel.strip())
PY
)
  fi
  if [ -z "$STRUCT_SELECTOR" ]; then
    {
      echo "# transition-trajectory-compare"
      echo "# mode: structural-motion"
      echo "❌ structural motion selector missing"
      echo "Set STRUCTURAL_TRAJECTORY_SELECTOR or asset-substitution.json structuralMotionSelector."
    } > "$REPORT"
    exit 2
  fi
  STRUCT_SEL_B64=$(printf '%s' "$STRUCT_SELECTOR" | base64 | tr -d '\n')
  SIGNATURE_JS='(() => JSON.stringify([...document.querySelectorAll(atob("'"$STRUCT_SEL_B64"'"))].map((el) => { const r = el.getBoundingClientRect(); const st = getComputedStyle(el); const key = [...el.classList].filter((c) => c !== "patch").sort().join(".") || el.className; const matrix = st.transform && st.transform !== "none" ? st.transform.match(/matrix.*\(([^)]+)\)/) : null; const parts = matrix ? matrix[1].split(",").map((v) => Number.parseFloat(v.trim())) : []; const ty = parts.length >= 6 ? parts[5] : 0; return { key, className: el.className, top: r.top, left: r.left, width: r.width, height: r.height, bottom: r.bottom, right: r.right, transform: st.transform, ty, visible: r.width > 1 && r.height > 1 && r.bottom >= -200 && r.top <= window.innerHeight + 200 }; }), null, 2))()'
  {
    echo "# transition-trajectory-compare"
    echo "# mode: structural-motion"
    echo "# structural-motion selector: $STRUCT_SELECTOR"
    echo "# sampled points: $TRAJECTORY_POINTS"
    echo "# ref scroll-range: ${REF_HEIGHT}px  impl scroll-range: ${IMPL_HEIGHT}px"
    echo
  } > "$REPORT"

  for pct in $TRAJECTORY_POINTS; do
    settle_scroll_fraction "$pct"
    agent-browser --session "$SESSION_REF"  eval "$SIGNATURE_JS" > "$SIG_DIR/ref-$pct.json"
    agent-browser --session "$SESSION_IMPL" eval "$SIGNATURE_JS" > "$SIG_DIR/impl-$pct.json"
  done

  python3 - "$SIG_DIR" "$REPORT" $TRAJECTORY_POINTS <<'PY'
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sig_dir = Path(sys.argv[1])
report = Path(sys.argv[2])
points = sys.argv[3:]

MAX_TOP_DELTA = 90
MAX_LEFT_DELTA = 80
MAX_SIZE_RATIO = 0.40
MAX_TY_DELTA = 130

def load(path: Path) -> list[dict]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []

def visible_map(items: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for item in items:
        key = str(item.get("key") or "")
        if key and item.get("visible"):
            out[key] = item
    return out

rows: list[str] = [
    "| point | target | topΔ | leftΔ | sizeΔ | tyΔ | status |",
    "| --- | --- | ---: | ---: | ---: | ---: | --- |",
]
fail = 0
passed = 0
compared = 0

for point in points:
    ref = visible_map(load(sig_dir / f"ref-{point}.json"))
    impl = visible_map(load(sig_dir / f"impl-{point}.json"))
    keys = sorted(set(ref) | set(impl))
    if not keys:
        rows.append(f"| {point}% | — | — | — | — | — | ⚠️ no visible motion targets |")
        continue
    for key in keys:
        r = ref.get(key)
        i = impl.get(key)
        compared += 1
        if not r or not i:
            fail += 1
            rows.append(f"| {point}% | `{key}` | — | — | — | — | ❌ missing target |")
            continue
        top_delta = abs(float(r.get("top", 0)) - float(i.get("top", 0)))
        left_delta = abs(float(r.get("left", 0)) - float(i.get("left", 0)))
        width_ref = max(abs(float(r.get("width", 0))), 1.0)
        height_ref = max(abs(float(r.get("height", 0))), 1.0)
        size_delta = max(
            abs(float(r.get("width", 0)) - float(i.get("width", 0))) / width_ref,
            abs(float(r.get("height", 0)) - float(i.get("height", 0))) / height_ref,
        )
        ty_delta = abs(float(r.get("ty", 0)) - float(i.get("ty", 0)))
        ok = (
            top_delta <= MAX_TOP_DELTA
            and left_delta <= MAX_LEFT_DELTA
            and size_delta <= MAX_SIZE_RATIO
            and ty_delta <= MAX_TY_DELTA
        )
        if ok:
            passed += 1
            status = "✅"
        else:
            fail += 1
            status = "❌"
        rows.append(
            f"| {point}% | `{key}` | {top_delta:.0f} | {left_delta:.0f} | "
            f"{size_delta:.2f} | {ty_delta:.0f} | {status} |"
        )

with report.open("a", encoding="utf-8") as fh:
    fh.write("\n".join(rows))
    fh.write("\n\n")
    if compared == 0:
        fh.write("❌ no visible motion targets sampled — structural trajectory probe is vacuous\n")
        raise SystemExit(1)
    if fail:
        fh.write(f"❌ {fail}/{compared} structural motion target sample(s) exceeded trajectory thresholds\n")
        raise SystemExit(1)
    fh.write(f"✅ all {passed}/{compared} visible structural motion target samples within trajectory thresholds\n")
PY
  STATUS=$?
  echo "Wrote $REPORT"
  exit "$STATUS"
fi

TARGET_TRAJECTORY_MODE="${TARGET_TRAJECTORY_MODE:-auto}"
if [ "$TARGET_TRAJECTORY_MODE" != "off" ] && [ -n "$PROTECTED_TRAJ_TARGETS" ]; then
  TARGET_DIR="$OUT_DIR/target"
  mkdir -p "$TARGET_DIR" "$OUT_DIR/diagnostic-full-frame/ref" "$OUT_DIR/diagnostic-full-frame/impl" "$OUT_DIR/diagnostic-full-frame/diff"
  : > "$TARGET_DIR/full-frame-diagnostic.tsv"
  TARGET_SEL_B64=$(printf '%s' "$PROTECTED_TRAJ_TARGETS" | base64 | tr -d '\n')
  TARGET_SIGNATURE_JS='(() => JSON.stringify(atob("'"$TARGET_SEL_B64"'").split(",").map((sel) => sel.trim()).filter(Boolean).map((sel) => { const el = document.querySelector(sel); if (!el) return { selector: sel, missing: true }; const r = el.getBoundingClientRect(); const st = getComputedStyle(el); const matrix = st.transform && st.transform !== "none" ? st.transform.match(/matrix.*\(([^)]+)\)/) : null; const parts = matrix ? matrix[1].split(",").map((v) => Number.parseFloat(v.trim())) : []; const ty = parts.length >= 6 ? parts[5] : 0; const className = typeof el.className === "string" ? el.className : String(el.className && el.className.baseVal || ""); return { selector: sel, className, top: r.top, left: r.left, width: r.width, height: r.height, bottom: r.bottom, right: r.right, transform: st.transform, ty, opacity: st.opacity, visibility: st.visibility, display: st.display, rendered: st.display !== "none" && st.visibility !== "hidden" && Number.parseFloat(st.opacity || "1") > 0.01 && r.width > 1 && r.height > 1 }; }), null, 2))()'
  {
    echo "# transition-trajectory-compare"
    echo "# mode: target-motion"
    echo "# target selectors: $PROTECTED_TRAJ_TARGETS"
    echo "# sampled points: $TRAJECTORY_POINTS"
    echo "# ref scroll-range: ${REF_HEIGHT}px  impl scroll-range: ${IMPL_HEIGHT}px"
    echo
  } > "$REPORT"

  for pct in $TRAJECTORY_POINTS; do
    settle_scroll_fraction "$pct"
    agent-browser --session "$SESSION_REF"  eval "$TARGET_SIGNATURE_JS" > "$TARGET_DIR/ref-$pct.json"
    agent-browser --session "$SESSION_IMPL" eval "$TARGET_SIGNATURE_JS" > "$TARGET_DIR/impl-$pct.json"

    # Local points add authoritative geometry evidence, not another full-frame
    # diagnostic sweep. Keep optional pixel diagnostics at the original points.
    case " $_GLOBAL_TRAJECTORY_POINTS " in
      *" $pct "*) ;;
      *) continue ;;
    esac
    REF_PNG="$OUT_DIR/diagnostic-full-frame/ref/${pct}.png"
    IMPL_PNG="$OUT_DIR/diagnostic-full-frame/impl/${pct}.png"
    DIFF_PNG="$OUT_DIR/diagnostic-full-frame/diff/${pct}.png"
    agent-browser --session "$SESSION_REF"  screenshot "$REF_PNG"  >/dev/null || true
    agent-browser --session "$SESSION_IMPL" screenshot "$IMPL_PNG" >/dev/null || true
    if [ -s "$REF_PNG" ] && [ -s "$IMPL_PNG" ]; then
      REF_SIZE=$(magick identify -format "%wx%h" "$REF_PNG" 2>/dev/null || echo "")
      IMPL_SIZE=$(magick identify -format "%wx%h" "$IMPL_PNG" 2>/dev/null || echo "")
      if [ -n "$REF_SIZE" ] && [ "$REF_SIZE" != "$IMPL_SIZE" ]; then
        magick "$IMPL_PNG" -resize "$REF_SIZE!" -quality 95 "$IMPL_PNG" 2>/dev/null || true
      fi
      AE=$(magick compare -metric AE -fuzz "$FUZZ" "$REF_PNG" "$IMPL_PNG" "$DIFF_PNG" 2>&1 || true)
      AE=$(echo "$AE" | head -1 | awk '{ if ($1 ~ /^[0-9.eE+-]+$/) printf "%.0f", $1 }')
      [ -n "$AE" ] && AE=$(_ae_normalize "$AE")
      if [ -n "$AE" ] && [ -n "$REF_SIZE" ]; then
        REF_W=$(echo "$REF_SIZE" | cut -dx -f1)
        REF_H=$(echo "$REF_SIZE" | cut -dx -f2)
        AE_PER_MPX=$(awk -v ae="$AE" -v w="$REF_W" -v h="$REF_H" \
          'BEGIN { area = (w*h)/1000000; if (area > 0) printf "%.0f", ae/area; else print "0" }')
        printf "%s\t%s\t%s\n" "$pct" "$AE" "$AE_PER_MPX" >> "$TARGET_DIR/full-frame-diagnostic.tsv"
      fi
    fi
  done

  python3 - "$TARGET_DIR" "$REPORT" $TRAJECTORY_POINTS <<'PY'
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

sig_dir = Path(sys.argv[1])
report = Path(sys.argv[2])
points = sys.argv[3:]

MAX_TOP_DELTA = 12
MAX_LEFT_DELTA = 16
MAX_SIZE_RATIO = 0.25
MAX_TY_DELTA = 16

def load(path: Path) -> list[dict]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []

def by_selector(items: list[dict]) -> dict[str, dict]:
    return {str(item.get("selector") or ""): item for item in items if item.get("selector")}

def rendered(item: dict | None) -> bool:
    return bool(item and item.get("rendered"))

def norm_class(value: object) -> str:
    return " ".join(sorted(str(value or "").split()))

def num(item: dict, key: str) -> float:
    try:
        value = float(item.get(key, 0))
        return value if math.isfinite(value) else 0.0
    except Exception:
        return 0.0

rows: list[str] = [
    "| point | target | topΔ | leftΔ | sizeΔ | tyΔ | class | status |",
    "| --- | --- | ---: | ---: | ---: | ---: | --- | --- |",
]
fail = 0
passed = 0
skipped = 0
compared = 0

for point in points:
    ref = by_selector(load(sig_dir / f"ref-{point}.json"))
    impl = by_selector(load(sig_dir / f"impl-{point}.json"))
    selectors = sorted(set(ref) | set(impl))
    if not selectors:
        rows.append(f"| {point}% | — | — | — | — | — | — | ⚠️ no target samples |")
        continue
    for sel in selectors:
        r = ref.get(sel)
        i = impl.get(sel)
        if not r or not i or r.get("missing") or i.get("missing"):
            fail += 1
            rows.append(f"| {point}% | `{sel}` | — | — | — | — | — | ❌ missing target |")
            continue
        if not rendered(r) and not rendered(i):
            skipped += 1
            rows.append(f"| {point}% | `{sel}` | — | — | — | — | — | ⚪ hidden at viewport |")
            continue
        compared += 1
        if rendered(r) != rendered(i):
            fail += 1
            rows.append(f"| {point}% | `{sel}` | — | — | — | — | — | ❌ render-state mismatch |")
            continue
        top_delta = abs(num(r, "top") - num(i, "top"))
        left_delta = abs(num(r, "left") - num(i, "left"))
        width_ref = max(abs(num(r, "width")), 1.0)
        height_ref = max(abs(num(r, "height")), 1.0)
        size_delta = max(
            abs(num(r, "width") - num(i, "width")) / width_ref,
            abs(num(r, "height") - num(i, "height")) / height_ref,
        )
        ty_delta = abs(num(r, "ty") - num(i, "ty"))
        class_ok = norm_class(r.get("className")) == norm_class(i.get("className"))
        ok = (
            top_delta <= MAX_TOP_DELTA
            and left_delta <= MAX_LEFT_DELTA
            and size_delta <= MAX_SIZE_RATIO
            and ty_delta <= MAX_TY_DELTA
            and class_ok
        )
        if ok:
            passed += 1
            status = "✅"
        else:
            fail += 1
            status = "❌"
        rows.append(
            f"| {point}% | `{sel}` | {top_delta:.1f} | {left_delta:.1f} | "
            f"{size_delta:.2f} | {ty_delta:.1f} | {'✅' if class_ok else '❌'} | {status} |"
        )

diag = sig_dir / "full-frame-diagnostic.tsv"
with report.open("a", encoding="utf-8") as fh:
    fh.write("\n".join(rows))
    fh.write("\n\n")
    if diag.exists():
        fh.write("## target-motion diagnostic: full-frame AE\n\n")
        fh.write("| point | AE | AE/Mpx |\n")
        fh.write("| --- | ---: | ---: |\n")
        for line in diag.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                fh.write(f"| {parts[0]}% | {parts[1]} | {parts[2]} |\n")
        fh.write("\n")
    if compared == 0:
        fh.write("❌ no rendered declared targets sampled — target trajectory probe is vacuous\n")
        raise SystemExit(1)
    if fail:
        fh.write(f"❌ {fail}/{compared + fail} declared target trajectory sample(s) exceeded thresholds; {skipped} hidden sample(s) skipped\n")
        raise SystemExit(1)
    fh.write(f"✅ all {passed}/{compared} declared target trajectory samples within thresholds; {skipped} hidden sample(s) skipped\n")
PY
  STATUS=$?
  echo "Wrote $REPORT"
  exit "$STATUS"
fi

{
  echo "# transition-trajectory-compare"
  echo "# sampled points: $TRAJECTORY_POINTS"
  echo "# AE/Mpx ceiling: $TRAJECTORY_AE_PER_MPX_MAX (fuzz $FUZZ)"
  echo "# ref scroll-range: ${REF_HEIGHT}px  impl scroll-range: ${IMPL_HEIGHT}px"
  echo
  printf "| point | AE | AE/Mpx | status |\n"
  printf "| --- | --- | --- | --- |\n"
} > "$REPORT"

FAIL_COUNT=0
PASS_COUNT=0
FAILED_POINTS=""

for pct in $TRAJECTORY_POINTS; do
  settle_scroll_fraction "$pct"

  REF_PNG="$OUT_DIR/ref/${pct}.png"
  IMPL_PNG="$OUT_DIR/impl/${pct}.png"
  DIFF_PNG="$OUT_DIR/diff/${pct}.png"

  # Chromium can defer rasterizing a newly exposed native-scroll subtree until
  # the first screenshot request. Capture and discard one warm-up frame on both
  # sides; otherwise the impl's first bottom-of-page frame can contain only a
  # few footer descendants while the DOM and computed styles are already final.
  # Keep each session's warm-up and authoritative frame consecutive. On the
  # shared browser daemon, interleaving ref/impl captures can evict the first
  # session's freshly rasterized native-scroll tiles before its final frame.
  agent-browser --session "$SESSION_REF" screenshot "$OUT_DIR/ref/.warmup.png" >/dev/null
  sleep 0.1
  if [ -n "${UI_CLONE_AUTOPLAY_PLAN:-}" ]; then
    python3 "$_SCRIPT_DIR/../../../ui_clone/fast/autoplay.py" "$SESSION_REF" ref \
      "$OUT_DIR/autoplay/$pct" "$REF_PNG" || exit 2
  else
    agent-browser --session "$SESSION_REF" screenshot "$REF_PNG" >/dev/null
  fi
  agent-browser --session "$SESSION_IMPL" screenshot "$OUT_DIR/impl/.warmup.png" >/dev/null
  sleep 0.1
  if [ -n "${UI_CLONE_AUTOPLAY_PLAN:-}" ]; then
    python3 "$_SCRIPT_DIR/../../../ui_clone/fast/autoplay.py" "$SESSION_IMPL" impl \
      "$OUT_DIR/autoplay/$pct" "$IMPL_PNG" || exit 2
  else
    agent-browser --session "$SESSION_IMPL" screenshot "$IMPL_PNG" >/dev/null
  fi

  if [ ! -s "$REF_PNG" ] || [ ! -s "$IMPL_PNG" ]; then
    printf "| %s%% | ERROR | — | ⚠️ |\n" "$pct" >> "$REPORT"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    continue
  fi

  # Normalize impl to ref dimensions before diff — a smaller-viewport impl
  # produces a smaller screenshot, and magick AE on size-mismatched inputs
  # returns the entire pixel count as different.
  REF_SIZE=$(magick identify -format "%wx%h" "$REF_PNG" 2>/dev/null || echo "")
  IMPL_SIZE=$(magick identify -format "%wx%h" "$IMPL_PNG" 2>/dev/null || echo "")
  if [ -n "$REF_SIZE" ] && [ "$REF_SIZE" != "$IMPL_SIZE" ]; then
    magick "$IMPL_PNG" -resize "$REF_SIZE!" -quality 95 "$IMPL_PNG" 2>/dev/null
  fi

  AE=$(magick compare -metric AE -fuzz "$FUZZ" "$REF_PNG" "$IMPL_PNG" "$DIFF_PNG" 2>&1 || true)
  AE=$(echo "$AE" | head -1 | awk '{ if ($1 ~ /^[0-9.eE+-]+$/) printf "%.0f", $1 }')
  # Normalize count*QuantumRange back to a raw pixel count (see ae-quantum.sh).
  [ -n "$AE" ] && AE=$(_ae_normalize "$AE")

  if [ -z "$AE" ]; then
    printf "| %s%% | ERROR | — | ⚠️ |\n" "$pct" >> "$REPORT"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    continue
  fi

  REF_W=$(echo "$REF_SIZE" | cut -dx -f1)
  REF_H=$(echo "$REF_SIZE" | cut -dx -f2)
  AE_PER_MPX=$(awk -v ae="$AE" -v w="$REF_W" -v h="$REF_H" \
    'BEGIN { area = (w*h)/1000000; if (area > 0) printf "%.0f", ae/area; else print "0" }')

  if [ "$AE_PER_MPX" -le "$TRAJECTORY_AE_PER_MPX_MAX" ]; then
    STATUS="✅"
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    STATUS="❌"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    FAILED_POINTS="$FAILED_POINTS $pct:$AE_PER_MPX"
  fi

  printf "| %s%% | %s | %s | %s |\n" "$pct" "$AE" "$AE_PER_MPX" "$STATUS" >> "$REPORT"
done

# A page may tilt cards at random or run a marquee, so two visits to it differ. Visit the reference again, scroll
# it through the same points and compare it with its first pictures where the implementation failed.
UNSTABLE_COUNT=0
recheck_reference() {
  local pct failed ae per_mpx again last="${FAILED_POINTS##* }"
  mkdir -p "$OUT_DIR/ref-again"
  ab_open_at_viewport "$SESSION_REF" "$ORIG_URL" "$VIEW_W" "$VIEW_H" "$((WAIT_REF / 1000))" || return 0
  if [ -n "$ENTRY_KEY" ]; then
    ab_scroll_entry "$ENTRY_QA" "$ORIG_URL" "$IMPL_URL" "$VIEW_W" \
      "$ENTRY_KEY" "$SESSION_REF" ref "$OUT_DIR/entry/ref-again" || return 0
  fi
  agent-browser --session "$SESSION_REF" eval "$MASK_JS" >/dev/null 2>&1 || true
  for pct in $TRAJECTORY_POINTS; do
    settle_scroll_fraction "$pct"
    failed="$(printf '%s\n' $FAILED_POINTS | awk -F: -v p="$pct" '$1 == p { print $2 }')"
    if [ -n "$failed" ]; then
      again="$OUT_DIR/ref-again/${pct}.png"
      agent-browser --session "$SESSION_REF" screenshot "$OUT_DIR/ref-again/.warmup.png" >/dev/null || return 0
      sleep 0.1
      agent-browser --session "$SESSION_REF" screenshot "$again" >/dev/null || return 0
      ae=$(magick compare -metric AE -fuzz "$FUZZ" "$OUT_DIR/ref/${pct}.png" "$again" null: 2>&1 || true)
      ae=$(echo "$ae" | head -1 | awk '{ if ($1 ~ /^[0-9.eE+-]+$/) printf "%.0f", $1 }')
      [ -z "$ae" ] || ae=$(_ae_normalize "$ae")
      per_mpx=$(awk -v ae="${ae:-0}" -v w="$REF_W" -v h="$REF_H" 'BEGIN { printf "%.0f", ae / (w * h / 1000000) }')
      if [ "$per_mpx" -gt "$TRAJECTORY_AE_PER_MPX_MAX" ] && [ $((failed * 2)) -le $((per_mpx * 3)) ]; then
        UNSTABLE_COUNT=$((UNSTABLE_COUNT + 1)); FAIL_COUNT=$((FAIL_COUNT - 1))
        awk -v row="| $pct% |" -v own="$per_mpx" 'index($0, row) == 1 { sub(/❌ \|$/, "⚪ unmeasurable: two visits to the reference differ by " own " |") } { print }' \
          "$REPORT" > "$REPORT.new" && mv "$REPORT.new" "$REPORT"
      fi
    fi
    [ "$pct" != "${last%%:*}" ] || return 0
  done
}
if [ -n "$FAILED_POINTS" ] && [ -z "${UI_CLONE_AUTOPLAY_PLAN:-}" ]; then recheck_reference; fi

{
  echo
  if [ "$UNSTABLE_COUNT" -gt 0 ]; then
    echo "⚪ $UNSTABLE_COUNT sample point(s) unmeasurable — the reference differs from itself there about as much as the implementation does; never a pass"
  fi
  if [ "$FAIL_COUNT" -eq 0 ]; then
    [ "$UNSTABLE_COUNT" -gt 0 ] && echo "✅ the other $PASS_COUNT sample points are within ceiling" || echo "✅ all $PASS_COUNT sample points within ceiling"
  else
    echo "❌ $FAIL_COUNT/$((PASS_COUNT + FAIL_COUNT + UNSTABLE_COUNT)) sample point(s) exceeded ceiling — trajectory diverges"
    echo "Inspect diffs in $OUT_DIR/diff/ and tighten the scrub/easing parameters."
    RANGE_GAP=$((REF_HEIGHT - IMPL_HEIGHT))
    if [ "${RANGE_GAP#-}" -ge 1 ] && [ "${RANGE_GAP#-}" -le 4 ]; then
      echo "The scroll ranges differ by ${RANGE_GAP#-}px, so some points were taken ${RANGE_GAP#-}px apart. Fix the document height first: hidden text or a spacer at the end of the page is a common cause."
    fi
  fi
} >> "$REPORT"

echo "Wrote $REPORT"
if [ "$FAIL_COUNT" -eq 0 ]; then
  [ "$UNSTABLE_COUNT" -eq 0 ] || exit 3  # nothing diverged, but not every point could be judged
  exit 0
fi
exit 1
