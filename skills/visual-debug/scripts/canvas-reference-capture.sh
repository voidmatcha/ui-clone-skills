#!/usr/bin/env bash
# canvas-reference-capture.sh — capture a short frame sequence of the
# reference's largest large WebGL/2D canvas region and derive a compact
# "motion character" summary (dominant palette per frame, mean
# frame-to-frame delta, animates boolean).
#
# Why this exists: ui_clone.clonability / canvas-webgl-detect.sh already
# DETECT a large canvas (advisory — cannot compare pixels). ui_clone.section_palette
# already checks a still-frame's dominant colors against the ref. Neither
# captures whether/how the canvas MOVES, so an impl that froze an animated
# WebGL hero into a static substitute was never checked on that axis
# directly. This script is the reference-side half of that check; the
# impl-side half + verdict live in canvas-motion-check.sh.
#
# Usage:
#   canvas-reference-capture.sh <url> <session> <ref-dir> [frame-count] [interval-ms]
#
# Requires <ref-dir>/canvas-webgl-detection.json (Phase 0A) to already exist.
# Self-skips (exit 0, status=skip) when there is no canvas, or no canvas
# clears the "large" area gate (consistent with
# ui_clone.clonability._CANVAS_2D_MIN_AREA_RATIO — 25% of the 1440x900
# reference viewport). Only the single largest qualifying canvas is
# captured — multi-large-canvas pages are rare enough that going further
# would be scope creep for what this check needs to prove.
#
# Capture method, in order of preference (best-effort, degrades gracefully):
#   1. agent-browser element screenshot of the tagged canvas selector.
#   2. canvas.toDataURL() read via eval, when (1) fails and the canvas is
#      not tainted / cross-origin-poisoned.
#   3. Neither works (e.g. WebGL context created without
#      preserveDrawingBuffer, or a tainted canvas) -> status="unavailable".
#      This is a real, expected outcome for some WebGL canvases; the impl
#      check (canvas-motion-check.sh) treats "ref unavailable" as skip, not
#      fail — the palette/AE section-compare gates remain the fallback
#      evidence in that case, per the clonability mitigation text.
#
# Writes:
#   <ref-dir>/canvas-reference.json
#   <ref-dir>/frames/canvas-ref/frame-<n>.png (when captured)
#
# Exit 0 always (best-effort; a capture failure is recorded in the JSON's
# status field, not surfaced as a hard pipeline failure) except setup errors
# (missing args / ref-dir), which exit 2.

set -uo pipefail

URL="${1:?usage: canvas-reference-capture.sh <url> <session> <ref-dir> [frame-count] [interval-ms]}"
SESSION="${2:?usage: canvas-reference-capture.sh <url> <session> <ref-dir> [frame-count] [interval-ms]}"
REF_DIR="${3:?usage: canvas-reference-capture.sh <url> <session> <ref-dir> [frame-count] [interval-ms]}"
FRAME_COUNT="${4:-6}"
INTERVAL_MS="${5:-400}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

DETECTION="$REF_DIR/canvas-webgl-detection.json"
OUT="$REF_DIR/canvas-reference.json"
FRAMES_DIR="$REF_DIR/frames/canvas-ref"

[ -d "$REF_DIR" ] || { echo "canvas-reference-capture.sh: ref-dir not found: $REF_DIR" >&2; exit 2; }

# agent-browser eval double-JSON-encodes its stdout (a JSON string literal
# wrapping the value the page returned — same shape canvas-webgl-detect.sh
# already unwraps). Canonicalize to single-encoded JSON text (or "" when
# unparseable) so downstream grep/json.loads calls don't need to know about
# the wrapper.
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

_write_skip() {
  local reason="$1"
  "$PYTHON_BIN" - "$OUT" "$reason" <<'PY'
import json, sys
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({
    "schemaVersion": 1,
    "status": "skip",
    "reason": sys.argv[2],
}, indent=2) + "\n", encoding="utf-8")
PY
  echo "canvas-reference-capture.sh: skip — $reason"
  exit 0
}

[ -f "$DETECTION" ] || _write_skip "canvas-webgl-detection.json absent — run canvas-webgl-detect.sh first"
command -v agent-browser >/dev/null 2>&1 || _write_skip "agent-browser not found in PATH"

# ── Pick the single largest qualifying canvas (same area gate as clonability) ──
SELECTED="$("$PYTHON_BIN" - "$DETECTION" <<'PY'
import json, sys

VIEWPORT_AREA = 1440 * 900
LARGE_AREA_RATIO = 0.25  # ui_clone.clonability._CANVAS_2D_MIN_AREA_RATIO

try:
    det = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    print("")
    raise SystemExit(0)
if not isinstance(det, dict) or not det.get("hasCanvas"):
    print("")
    raise SystemExit(0)
canvases = [c for c in det.get("canvases") or [] if isinstance(c, dict)]
has_webgl = bool(det.get("hasWebGL"))
qualifying = [
    c for c in canvases
    if (has_webgl and c.get("hasWebGL")) or (c.get("area") or 0) >= VIEWPORT_AREA * LARGE_AREA_RATIO
]
if not qualifying:
    print("")
    raise SystemExit(0)
largest = max(qualifying, key=lambda c: c.get("area") or 0)
print(largest.get("index", 0))
PY
)"

if [ -z "$SELECTED" ]; then
  _write_skip "no canvas clears the large-area gate (>=25% of 1440x900 viewport) or is WebGL"
fi

mkdir -p "$FRAMES_DIR"
rm -f "$FRAMES_DIR"/frame-*.png 2>/dev/null || true

# Wait out a measured intro overlay (clonability-report.json
# verification.introSettleMs, or UI_CLONE_INTRO_SETTLE_MS) before sampling:
# frames taken while the overlay covers the canvas compare the intro, not
# the canvas. The same wait applies to ref and impl.
# shellcheck source=lib/intro-settle.sh
. "$(cd "$(dirname "$0")" && pwd)/lib/intro-settle.sh"
OPEN_WAIT_MS="$(intro_settle_wait_ms "$REF_DIR" 1500)"
agent-browser --session "$SESSION" open "$URL" >/dev/null 2>&1 || true
agent-browser --session "$SESSION" set viewport 1440 900 >/dev/null 2>&1 || true
agent-browser --session "$SESSION" wait "$OPEN_WAIT_MS" >/dev/null 2>&1 || true

TAG_SELECTOR='[data-ucs-canvas-ref="1"]'
RECT_RAW="$(agent-browser --session "$SESSION" eval "(() => {
  const canvases = Array.from(document.querySelectorAll('canvas'));
  const el = canvases[$SELECTED];
  if (!el) return JSON.stringify({ok: false});
  document.querySelectorAll('[data-ucs-canvas-ref]').forEach((n) => n.removeAttribute('data-ucs-canvas-ref'));
  el.setAttribute('data-ucs-canvas-ref', '1');
  const r = el.getBoundingClientRect();
  return JSON.stringify({ok: true, x: r.x, y: r.y, width: r.width, height: r.height});
})()" 2>/dev/null)"
RECT_RAW="$(_ab_decode "$RECT_RAW")"

CAPTURE_METHOD="unavailable"
CAPTURED=0
if [ -n "$RECT_RAW" ] && echo "$RECT_RAW" | grep -q '"ok": *true\|"ok":true'; then
  i=0
  while [ "$i" -lt "$FRAME_COUNT" ]; do
    OUT_PNG="$FRAMES_DIR/frame-$(printf '%02d' "$i").png"
    if agent-browser --session "$SESSION" screenshot "$TAG_SELECTOR" "$OUT_PNG" >/dev/null 2>&1 \
       && [ -s "$OUT_PNG" ]; then
      CAPTURE_METHOD="screenshot-clip"
      CAPTURED=$((CAPTURED + 1))
    else
      # Fallback: canvas.toDataURL() — fails silently (empty string) on a
      # tainted / cross-origin-poisoned canvas, which is an expected outcome.
      DATA_URL_RAW="$(agent-browser --session "$SESSION" eval "(() => {
        try {
          const el = document.querySelector('$TAG_SELECTOR');
          return el ? el.toDataURL('image/png') : '';
        } catch (e) { return ''; }
      })()" 2>/dev/null)"
      DATA_URL="$(_ab_decode "$DATA_URL_RAW")"
      if [ -n "$DATA_URL" ]; then
        "$PYTHON_BIN" - "$DATA_URL" "$OUT_PNG" <<'PY' 2>/dev/null && CAPTURE_METHOD="canvas-todataurl" && CAPTURED=$((CAPTURED + 1))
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
data = base64.b64decode(raw[idx + len(marker):])
open(sys.argv[2], "wb").write(data)
PY
      fi
    fi
    i=$((i + 1))
    if [ "$i" -lt "$FRAME_COUNT" ]; then
      agent-browser --session "$SESSION" wait "$INTERVAL_MS" >/dev/null 2>&1 || true
    fi
  done
fi

if [ "$CAPTURED" -eq 0 ]; then
  "$PYTHON_BIN" - "$OUT" <<'PY'
import json, sys
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump({
        "schemaVersion": 1,
        "status": "unavailable",
        "reason": "canvas found but no frame could be captured (screenshot and toDataURL both failed — likely tainted/no preserveDrawingBuffer)",
    }, f, indent=2)
    f.write("\n")
PY
  echo "canvas-reference-capture.sh: unavailable — no frame captured"
  exit 0
fi

REGION_JSON="$(PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - "$RECT_RAW" <<'PY'
import json, sys
raw = sys.argv[1]
try:
    data = json.loads(raw)
except Exception:
    data = {}
from ui_clone.canvas_motion import region_fraction  # noqa: E402
region = region_fraction(data, viewport_w=1440, viewport_h=900) if data.get("ok") else None
print(json.dumps(region))
PY
)"

PYTHONPATH="$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - \
  "$FRAMES_DIR" "$OUT" "$SELECTED" "$CAPTURE_METHOD" "$REGION_JSON" <<'PY'
import json
import sys
from pathlib import Path

from ui_clone.canvas_motion import motion_summary_from_paths

frames_dir, out_path, index, capture_method, region_json = sys.argv[1:6]
frames = sorted(Path(frames_dir).glob("frame-*.png"))
summary = motion_summary_from_paths([str(p) for p in frames])
region = json.loads(region_json) if region_json and region_json != "null" else None

Path(out_path).write_text(json.dumps({
    "schemaVersion": 1,
    "status": "captured",
    "canvasIndex": int(index),
    "captureMethod": capture_method,
    "region": region,
    "framePaths": [str(p.relative_to(Path(out_path).parent)) for p in frames],
    "motion": summary,
}, indent=2) + "\n", encoding="utf-8")
PY

echo "canvas-reference-capture.sh: wrote $OUT ($CAPTURED frame(s), method=$CAPTURE_METHOD)"
