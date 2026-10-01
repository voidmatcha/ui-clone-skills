#!/usr/bin/env bash
# canvas-motion-check.sh — verify the impl's large WebGL/2D canvas region
# matches the reference's captured "motion character" (placement/size,
# animates-or-not, dominant palette across frames).
#
# Pairs with canvas-reference-capture.sh, which must have already written
# <ref-dir>/canvas-reference.json (normally during Phase 0A/1). If that
# artifact is missing, this script captures it itself (best-effort) rather
# than failing — a ref dir captured before this feature existed should not
# permanently block on a check it never had a chance to seed.
#
# Usage:
#   canvas-motion-check.sh <session> <ref-url> <impl-url> <ref-dir> [frame-count] [interval-ms]
#
# What this gate checks (via ui_clone.canvas_motion.motion_verdict):
#   1. impl has a qualifying canvas region at roughly the same
#      placement/size as the ref's (viewport-fraction comparison).
#   2. impl animates-or-not matches ref (a static substitute for an
#      animated ref, or vice versa, fails).
#   3. impl's per-frame dominant palette lands within palette-parity
#      tolerance of at least one ref frame (reuses
#      ui_clone.section_palette.palette_verdict — same tolerance as the
#      section-compare palette gate).
#
# Writes:
#   <ref-dir>/canvas-motion-check.json
#
# Exit 0 on pass/skip, 1 on fail, 2 on setup error.

set -uo pipefail

SESSION="${1:?usage: canvas-motion-check.sh <session> <ref-url> <impl-url> <ref-dir> [frame-count] [interval-ms]}"
REF_URL="${2:?ref-url required}"
IMPL_URL="${3:?impl-url required}"
REF_DIR="${4:?ref-dir required}"
FRAME_COUNT="${5:-6}"
INTERVAL_MS="${6:-400}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

REF_ARTIFACT="$REF_DIR/canvas-reference.json"
OUT="$REF_DIR/canvas-motion-check.json"

[ -d "$REF_DIR" ] || { echo "canvas-motion-check.sh: ref-dir not found: $REF_DIR" >&2; exit 2; }
command -v agent-browser >/dev/null 2>&1 || { echo "canvas-motion-check.sh: agent-browser not found in PATH" >&2; exit 2; }

# See canvas-reference-capture.sh's _ab_decode for why: agent-browser eval
# double-JSON-encodes its stdout.
_ab_decode() {
  "$PYTHON_BIN" - "$1" <<'PY'
import json, sys
raw = sys.argv[1]
data = None
for candidate in (raw, raw.strip("'\"")):
    try:
        data = json.loads(candidate)
        break
    except Exception:
        continue
if isinstance(data, str):
    try:
        data = json.loads(data)
    except Exception:
        pass
print(json.dumps(data) if data is not None else "")
PY
}

_write() {
  local status="$1" reason="$2"
  "$PYTHON_BIN" - "$OUT" "$status" "$reason" <<'PY'
import json, sys
Path_out, status, reason = sys.argv[1:4]
with open(Path_out, "w", encoding="utf-8") as f:
    json.dump({"schemaVersion": 1, "status": status, "reason": reason}, f, indent=2)
    f.write("\n")
PY
  echo "canvas-motion-check.sh: $status — $reason"
}

if [ ! -f "$REF_ARTIFACT" ]; then
  echo "canvas-motion-check.sh: canvas-reference.json missing — capturing now"
  bash "$SCRIPT_DIR/canvas-reference-capture.sh" "$REF_URL" "${SESSION}-canvasref" "$REF_DIR" \
    "$FRAME_COUNT" "$INTERVAL_MS" || true
fi

if [ ! -f "$REF_ARTIFACT" ]; then
  _write "skip" "canvas-reference.json could not be produced — treating as no qualifying canvas"
  exit 0
fi

REF_STATUS="$("$PYTHON_BIN" -c "
import json
try:
    print((json.load(open('$REF_ARTIFACT')) or {}).get('status', ''))
except Exception:
    print('')
")"

if [ "$REF_STATUS" != "captured" ]; then
  _write "skip" "reference canvas-reference.json status=$REF_STATUS (no captured motion evidence to check against)"
  exit 0
fi

FRAMES_DIR="$REF_DIR/frames/canvas-impl"
mkdir -p "$FRAMES_DIR"
rm -f "$FRAMES_DIR"/frame-*.png 2>/dev/null || true

# Wait out a measured intro overlay (clonability-report.json
# verification.introSettleMs, or UI_CLONE_INTRO_SETTLE_MS) before sampling:
# frames taken while the overlay covers the canvas compare the intro, not
# the canvas. The same wait applies to ref and impl.
# shellcheck source=lib/intro-settle.sh
. "$(cd "$(dirname "$0")" && pwd)/lib/intro-settle.sh"
OPEN_WAIT_MS="$(intro_settle_wait_ms "$REF_DIR" 1500)"
agent-browser --session "$SESSION" open "$IMPL_URL" >/dev/null 2>&1 || true
agent-browser --session "$SESSION" set viewport 1440 900 >/dev/null 2>&1 || true
agent-browser --session "$SESSION" wait "$OPEN_WAIT_MS" >/dev/null 2>&1 || true

TAG_SELECTOR='[data-ucs-canvas-impl="1"]'
# Find the impl canvas whose viewport-fraction placement/size is closest to
# the ref's recorded region (index-based selectors are unreliable across
# ref/impl DOM structure — geometry is the stable comparator).
REF_REGION_JSON="$("$PYTHON_BIN" -c "
import json
print(json.dumps((json.load(open('$REF_ARTIFACT')) or {}).get('region') or {}))
")"

CANDIDATE_RAW="$(agent-browser --session "$SESSION" eval "(() => {
  const ref = $REF_REGION_JSON;
  const vw = window.innerWidth || 1440, vh = window.innerHeight || 900;
  const canvases = Array.from(document.querySelectorAll('canvas'));
  if (!canvases.length) return JSON.stringify({ok: false});
  let best = null, bestDist = Infinity, bestIdx = -1;
  canvases.forEach((el, i) => {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    const frac = {xFrac: r.x / vw, yFrac: r.y / vh, wFrac: r.width / vw, hFrac: r.height / vh};
    const dist = ref && Object.keys(ref).length
      ? Math.max(
          Math.abs((frac.xFrac||0) - (ref.xFrac||0)),
          Math.abs((frac.yFrac||0) - (ref.yFrac||0)),
          Math.abs((frac.wFrac||0) - (ref.wFrac||0)),
          Math.abs((frac.hFrac||0) - (ref.hFrac||0))
        )
      : 0;
    if (dist < bestDist) { bestDist = dist; best = {x: r.x, y: r.y, width: r.width, height: r.height}; bestIdx = i; }
  });
  if (!best) return JSON.stringify({ok: false});
  document.querySelectorAll('[data-ucs-canvas-impl]').forEach((n) => n.removeAttribute('data-ucs-canvas-impl'));
  canvases[bestIdx].setAttribute('data-ucs-canvas-impl', '1');
  return JSON.stringify({ok: true, x: best.x, y: best.y, width: best.width, height: best.height});
})()" 2>/dev/null)"
CANDIDATE_RAW="$(_ab_decode "$CANDIDATE_RAW")"

IMPL_REGION_JSON="null"
CAPTURED=0
if [ -n "$CANDIDATE_RAW" ] && echo "$CANDIDATE_RAW" | grep -q '"ok": *true\|"ok":true'; then
  IMPL_REGION_JSON="$(PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - "$CANDIDATE_RAW" <<'PY'
import json, sys
from ui_clone.canvas_motion import region_fraction
data = json.loads(sys.argv[1])
print(json.dumps(region_fraction(data, viewport_w=1440, viewport_h=900)))
PY
)"
  i=0
  while [ "$i" -lt "$FRAME_COUNT" ]; do
    OUT_PNG="$FRAMES_DIR/frame-$(printf '%02d' "$i").png"
    if agent-browser --session "$SESSION" screenshot "$TAG_SELECTOR" "$OUT_PNG" >/dev/null 2>&1 \
       && [ -s "$OUT_PNG" ]; then
      CAPTURED=$((CAPTURED + 1))
    else
      DATA_URL_RAW="$(agent-browser --session "$SESSION" eval "(() => {
        try {
          const el = document.querySelector('$TAG_SELECTOR');
          return el ? el.toDataURL('image/png') : '';
        } catch (e) { return ''; }
      })()" 2>/dev/null)"
      DATA_URL="$(_ab_decode "$DATA_URL_RAW")"
      if [ -n "$DATA_URL" ]; then
        "$PYTHON_BIN" - "$DATA_URL" "$OUT_PNG" <<'PY' 2>/dev/null && CAPTURED=$((CAPTURED + 1))
import base64, json, sys
try:
    raw = json.loads(sys.argv[1])
except Exception:
    sys.exit(1)
if not isinstance(raw, str):
    sys.exit(1)
marker = "base64,"
idx = raw.find(marker)
if idx == -1:
    sys.exit(1)
open(sys.argv[2], "wb").write(base64.b64decode(raw[idx + len(marker):]))
PY
      fi
    fi
    i=$((i + 1))
    if [ "$i" -lt "$FRAME_COUNT" ]; then
      agent-browser --session "$SESSION" wait "$INTERVAL_MS" >/dev/null 2>&1 || true
    fi
  done
fi

VERDICT="$(PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - \
    "$REF_ARTIFACT" "$FRAMES_DIR" "$IMPL_REGION_JSON" "$OUT" <<'PY'
import json
import sys
from pathlib import Path

from ui_clone.canvas_motion import motion_summary_from_paths, motion_verdict

ref_artifact_path, frames_dir, impl_region_json, out_path = sys.argv[1:5]
ref = json.load(open(ref_artifact_path, encoding="utf-8"))
ref_summary = ref.get("motion") or {}
ref_region = ref.get("region")
impl_region = json.loads(impl_region_json) if impl_region_json and impl_region_json != "null" else None

frames = sorted(Path(frames_dir).glob("frame-*.png"))
impl_summary = motion_summary_from_paths([str(p) for p in frames])

status, reason = motion_verdict(
    ref_summary, impl_summary, ref_region=ref_region, impl_region=impl_region
)

Path(out_path).write_text(json.dumps({
    "schemaVersion": 1,
    "status": status,
    "reason": reason,
    "ref": {"region": ref_region, "motion": ref_summary},
    "impl": {"region": impl_region, "motion": impl_summary},
}, indent=2) + "\n", encoding="utf-8")
print(status)
PY
)"

echo "canvas-motion-check.sh: wrote $OUT (status=$VERDICT, impl frames captured=$CAPTURED)"
[ "$VERDICT" = "fail" ] && exit 1
exit 0
