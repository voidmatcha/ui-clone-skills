#!/usr/bin/env bash
# video-transition-compare.sh — Video-based transition comparison
# Records the same interaction on original + implementation, extracts frames at 60fps,
# runs SSIM batch comparison, outputs pass/fail table.
#
# FPS policy: all video frame extraction in this repo uses 60fps. FPS=60 is the
# canonical default below; override only if a target site renders at a lower rate.
# Live encoded streams must have the requested cadence; extraction cannot
# manufacture temporal evidence by duplicating lower-rate source frames.
# Encoded stream metadata alone does not prove native browser frame delivery.
#
# Usage:
#   bash video-transition-compare.sh <session> <orig-url> <impl-url> <output-dir> <action-script>
#
# Arguments:
#   session      — agent-browser session name
#   orig-url     — original site URL
#   impl-url     — implementation URL
#   output-dir   — where to save frames and results (e.g., tmp/ref/same-energy/transitions)
#   action-script — path to a shell script that performs the interaction (click, etc.)
#                   OR one of the built-in actions:
#                     "splash"             — record page load (no interaction)
#                     "scroll"             — scroll-POSITION-aligned still compare
#                                            (SCROLL_SAMPLES fractions, SCROLL_SETTLE
#                                            wait, no video — see scroll branch below)
#                     "click:<selector>"   — click element and record transition
#                     "hover:<selector>"   — real-mouse hover and record entry arc
#                     "hover-and-out:<selector>"
#                                          — hover, record entry arc, move mouse
#                                            away, record exit arc. Total
#                                            recording = 2 * RECORD_DURATION.
#
# Example:
#   bash video-transition-compare.sh same-energy https://same.energy/ http://localhost:4001/same-energy \
#     tmp/ref/same-energy/transitions "click:[class*=image_container]"
#
# Output:
#   <output-dir>/ref-frames/   — 60fps frames from original
#   <output-dir>/impl-frames/  — 60fps frames from implementation
#   <output-dir>/diff-frames/  — diff images for failing frames
#   <output-dir>/result.txt    — SSIM comparison results
#
# Requirements: agent-browser, ffmpeg, imagemagick (compare)

set -euo pipefail

SESSION="${1:?Usage: video-transition-compare.sh <session> <orig> <impl> <outdir> <action>}"
ORIG_URL="${2:?}"
IMPL_URL="${3:?}"
OUT_DIR="${4:?}"
ACTION="${5:?}"
VMC_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/viewport.sh
source "$VMC_SCRIPT_DIR/../lib/viewport.sh"
# shellcheck source=lib/result-excerpt.sh
source "$VMC_SCRIPT_DIR/lib/result-excerpt.sh"
ROI_HELPER="$VMC_SCRIPT_DIR/lib/video_compare_roi.py"
CAPTURE_RETRY_HELPER="$VMC_SCRIPT_DIR/lib/selector_capture_retry.py"
HOVER_ACTION_RECEIPT_HELPER="$VMC_SCRIPT_DIR/lib/hover_action_receipt.py"
ATTEMPT_ARCHIVE_HELPER="$VMC_SCRIPT_DIR/lib/attempt_archive.py"
LOCK_HELPER="$VMC_SCRIPT_DIR/../lib/exclusive-lock.sh"
if [ ! -f "$LOCK_HELPER" ]; then
  echo "video-transition-compare: exclusive lock helper missing: $LOCK_HELPER" >&2
  exit 2
fi
# shellcheck source=../lib/exclusive-lock.sh
source "$LOCK_HELPER"
TRANSITION_LOCK_DIR="$OUT_DIR/.transition-compare.lock"
TRANSITION_LOCK_TOKEN="$$-$(date +%s%N | tail -c 8)"
export UI_CLONE_VMC_INVOCATION_ID="${UI_CLONE_VMC_INVOCATION_ID:-$TRANSITION_LOCK_TOKEN}"
TRANSITION_LOCK_HELD=0

RECORD_DURATION="${RECORD_DURATION:-5}"
RECORD_WINDOW_DURATION="$RECORD_DURATION"
if [[ "$ACTION" == hover-and-out:* ]]; then
  RECORD_WINDOW_DURATION=$(awk -v duration="$RECORD_DURATION" 'BEGIN { printf "%.6f", duration * 2 }')
fi
SSIM_THRESHOLD="${SSIM_THRESHOLD:-0.90}"
# Self-calibration is on by default for every selector-driven recording: record the
# reference a second time (same action, same forced target) and judge each
# impl frame against min(SSIM_THRESHOLD, ref-vs-refcal SSIM at that frame -
# margin) instead of the static threshold alone, and the arc-timing verdict
# against the live ref-vs-refcal arc noise floor (arc_calibrated_verdict,
# already used by splash mode). Off by default — every other caller of this
# script may explicitly set UI_CLONE_VMC_SELF_CALIBRATE=0 only for a bounded
# diagnostic that needs the old strict verdict. A checker must establish its
# reference-vs-reference noise floor before it can fail a clone.
UI_CLONE_VMC_SELF_CALIBRATE="${UI_CLONE_VMC_SELF_CALIBRATE:-1}"
UI_CLONE_VMC_SELF_CALIBRATE_MARGIN="${UI_CLONE_VMC_SELF_CALIBRATE_MARGIN:-0.03}"
# A single second reference recording is one noise sample, so a ROI whose
# reference fails against itself (self SSIM below the threshold) can still put
# the impl a little below that sample. When every failing frame is that case,
# the verdict is UNMEASURABLE (noise-bound, exit 2), never PASS and never an
# implementation FAIL. An impl more than this margin below the reference's own
# self score stays a FAIL.
UI_CLONE_VMC_NOISE_BOUND_MARGIN="${UI_CLONE_VMC_NOISE_BOUND_MARGIN:-0.10}"
# Opt-in canvas hiding (click-state-compare.sh sets this): the fast-QA
# approach to a live GPU/canvas layer bleeding into an unrelated selector's
# ROI (ui_clone/fast/qa_browser.py's install_gpu_toggle hides canvas for its DOM
# layer the same way; GPU surfaces are verified separately by fast QA's
# live-context and motion checks, not here). Injects visibility:hidden on
# every <canvas> before the click action on ref/refcal/impl alike, so a
# non-deterministic canvas cannot masquerade as (or mask) a real click
# defect. Off by default — same opt-in pattern as self-calibration.
UI_CLONE_VMC_HIDE_CANVAS="${UI_CLONE_VMC_HIDE_CANVAS:-0}"
FPS="${FPS:-60}"
PRE_ACTION_WAIT="${PRE_ACTION_WAIT:-3}"
VIEW_W="${VIEW_W:-1440}"
VIEW_H="${VIEW_H:-900}"
# Target-local delta frames can retain WebM compression and subpixel text raster
# noise after the last pre-action frame is subtracted. The raw SSIM verdict
# stays authoritative; a narrowly bounded, explicitly reported AA rescue may
# retry borderline selector deltas with a 0.3px low-pass only after arc timing
# passes.
VIDEO_COMPARE_TARGET_DELTA_BLUR="0.3"
VIDEO_COMPARE_TARGET_AA_RESCUE_BAND="0.02"
# Fixed material-motion floor for selector-local delta frames. This is not an
# environment knob: low-amplitude static foreground codec residue may be removed,
# but real one-sided target motion must stay visible to the comparator.
VIDEO_COMPARE_TARGET_STATIC_NOISE_THRESHOLD="6%"
# Timing support uses a slightly lower, still fixed floor. A low-contrast state
# layer can move by about 5% while WebM edge residue affects too few pixels to
# cross the ROI's 5%-area change threshold.
VIDEO_COMPARE_TARGET_TIMING_NOISE_THRESHOLD="4%"
# Separate clusters after a 0.5-second gap at 60 fps. Ignore isolated late
# changes such as encoder residue, and retain sustained subsequent motion.
VIDEO_COMPARE_TARGET_TIMING_CLUSTER_GAP_FRAMES="30"
# Independent hover recordings can disagree for up to three source samples at
# action onset. Classify by elapsed time, not extracted row count: a 10fps WebM
# expanded to 60fps produces six duplicate rows for each 100ms source sample.
# This only permits a bounded retry/unmeasurable verdict; it never turns a
# divergent comparison into a pass.
VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS="${VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS:-0.3}"
if ! awk -v value="$VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS" '
  BEGIN {
    valid = value ~ /^[0-9]+([.][0-9]+)?$/ && value > 0 && value <= 0.3
    exit(valid ? 0 : 1)
  }
'; then
  echo "video-transition-compare: invalid VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS='$VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS'; using bounded default 0.3" >&2
  VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS="0.3"
fi
# Retain a real pre-action frame for selector-local delta comparison while
# aligning every working clip to the browser-recorded action timestamp. The
# previous last-N-seconds trim could begin after the action when record stop
# added a variable orchestration tail, silently discarding transition onset.
VIDEO_COMPARE_ACTION_BASELINE_SECONDS="0.25"

# Cleanup browser sessions on exit (including errors/signals)
cleanup_browsers() {
  if [ "$TRANSITION_LOCK_HELD" = "1" ]; then
    ui_clone_exclusive_lock_release "$TRANSITION_LOCK_DIR" "$TRANSITION_LOCK_TOKEN"
    TRANSITION_LOCK_HELD=0
  fi
  agent-browser --session "${SESSION}-orig" close 2>/dev/null || true
  agent-browser --session "${SESSION}-impl" close 2>/dev/null || true
  agent-browser --session "${SESSION}-refcal" close 2>/dev/null || true
}
trap cleanup_browsers EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir -p "$OUT_DIR"
# Slow-load navigation recoveries (nav-recovery.sh) are logged here and in the
# wrapper output; a rerun starts a fresh log (the prior one is archived below).
export UI_CLONE_NAV_EVENTS="$OUT_DIR/navigation-recovery.json"
if ! ui_clone_exclusive_lock_acquire \
  "$TRANSITION_LOCK_DIR" "$TRANSITION_LOCK_TOKEN" \
  "transition artifact dir $OUT_DIR" "$SESSION"; then
  exit 2
fi
TRANSITION_LOCK_HELD=1

# Preserve the previous invocation before any cleanup, recording, or sidecar
# write. A copy keeps the current paths available to chunk resumes and seeded
# recording comparisons; historical bytes must not share writable hard links.
# Snapshots include interrupted invocations and are evidence, not verdicts.
# Verdict-bearing files are copied whole; frame directories keep a bounded
# sample, recorded with per-frame digests in attempt-retention.json
# (UI_CLONE_VMC_ATTEMPT_FRAME_SAMPLES=all copies every frame).
archive_previous_transition_attempt() {
  python3 "$ATTEMPT_ARCHIVE_HELPER" "$OUT_DIR"
}
archive_previous_transition_attempt || exit 2
rm -f "$UI_CLONE_NAV_EVENTS"

# The archive guard only runs when a prior invocation exists. A first capture
# also needs room for its raw recording and frame extraction. This configurable
# floor is a safety reserve, not a prediction that the complete comparison fits.
# The initial splash preflight also records a planning estimate for all three
# recordings. It is advisory because PNG compression varies; live materialization
# guards remain authoritative and preserve partial evidence on resource stops.
preflight_capture_space() {
  local phase="$1"
  local window_duration="${RECORD_WINDOW_DURATION:-$RECORD_DURATION}"
  PYTHONPATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}" \
  python3 - "$OUT_DIR" "$phase" "${UI_CLONE_VMC_MIN_FREE_BYTES:-536870912}" "$ACTION" "$VIEW_W" "$VIEW_H" "$FPS" "$window_duration" <<'PY'
import json
import os
import shutil
import sys
from pathlib import Path

root, phase, minimum_raw = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
action, width, height, fps, duration = sys.argv[4:]
try:
    minimum = int(minimum_raw)
    if minimum < 0:
        raise ValueError
except ValueError:
    print(f"INCOMPLETE: invalid UI_CLONE_VMC_MIN_FREE_BYTES={minimum_raw!r}", file=sys.stderr)
    raise SystemExit(2)
available = shutil.disk_usage(root).free
if phase == "initial":
    # Keep the full-family estimate advisory. The active extraction stores
    # complete frames incrementally and guards one native frame before each write.
    from ui_clone.frame_budget import estimate_extraction_bytes

    try:
        est = estimate_extraction_bytes(
            float(fps), float(duration), int(width), int(height)
        )
    except ValueError:
        print("INCOMPLETE: invalid frame estimate inputs", file=sys.stderr)
        raise SystemExit(2)
    scratch = int(width) * int(height) * 8 + 65536
    needed = scratch + minimum
    blocked = available < needed
    (root / "frame-budget.json").write_text(
        json.dumps({"schemaVersion": 1, **est, "mode": "streamed-lossless-deduplicated",
                    "projectedAdditionalBytes": scratch, "availableBytes": available,
                    "reserveBytes": minimum, "requiredFreeBytes": needed,
                    "blocked": blocked}, indent=2) + "\n", encoding="utf-8")
    if blocked:
        receipt = {
            "schemaVersion": 1,
            "invocationId": os.environ.get("UI_CLONE_VMC_INVOCATION_ID"),
            "status": "INCOMPLETE_RESOURCE_BLOCKED",
            "phase": phase,
            "availableBytes": available,
            "requiredFreeBytes": needed,
            "projectedAdditionalBytes": scratch,
            "mode": "streamed-lossless-deduplicated",
            "recordingStarted": False,
        }
        (root / "resource-status.json").write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(f"INCOMPLETE: streamed extraction needs {scratch} native-frame scratch bytes "
              f"plus {minimum} reserve; free {available}. "
              f"Free {needed - available} bytes before retrying.",
              file=sys.stderr)
        raise SystemExit(2)
if phase == "initial" and action == "splash":
    try:
        frame_count = max(1, int(float(fps) * float(duration)))
        # Match the yuv420p extraction guard's four-byte raster bound, plus
        # a quarter byte/pixel for raw video. Unknown formats may need more.
        pixels_across_families = int(width) * int(height) * frame_count * 3
        estimate = pixels_across_families * 4 + pixels_across_families // 4
    except ValueError:
        print("INCOMPLETE: invalid splash projection inputs", file=sys.stderr)
        raise SystemExit(2)
    planning = {
        "schemaVersion": 1,
        "invocationId": os.environ.get("UI_CLONE_VMC_INVOCATION_ID"),
        "status": "advisory",
        "scope": "ref+impl+refcal raw video and PNG families",
        "assumption": "4 PNG bytes/pixel plus 0.25 raw-video byte/pixel/frame; yuv420p planning bound",
        "projectedAdditionalBytes": estimate,
        "availableBytes": available,
        "reserveBytes": minimum,
        "mayExhaustSpace": available < estimate + minimum,
    }
    (root / "capture-budget.json").write_text(
        json.dumps(planning, indent=2) + "\n", encoding="utf-8"
    )
    if planning["mayExhaustSpace"]:
        print("WARNING: splash extraction may exhaust disk; see capture-budget.json", file=sys.stderr)
if available >= minimum:
    raise SystemExit(0)
receipt = {
    "schemaVersion": 1,
    "invocationId": os.environ.get("UI_CLONE_VMC_INVOCATION_ID"),
    "status": "INCOMPLETE_RESOURCE_BLOCKED",
    "phase": phase,
    "availableBytes": available,
    "requiredFreeBytes": minimum,
    "recordingStarted": any(root.glob("*-video/raw.*")),
}
(root / "resource-status.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
print(f"INCOMPLETE: insufficient free disk before {phase} recording "
      f"(need {minimum} bytes, free {available} bytes)", file=sys.stderr)
raise SystemExit(2)
PY
}

# Budget each new PNG family independently. Extraction uses a raster bound;
# normalization uses the largest observed source PNG with 4x expansion headroom
# (and PNG overhead), capped at the raster bound. Compression can change after
# subtraction/masking, so this estimate is backed by live reserve checks.
# The reserve is also checked while a producer runs so concurrent writers cannot
# silently consume it. Resource stops are fatal even in best-effort calibration.
#
# Per-frame guards ("single" and "reserve") dominate runtime when each one
# starts a Python interpreter (~0.2 s against ~0.01 s of ROI-sized magick work;
# a hover/click target made ~3000 of them). When free space clearly exceeds the
# reserve plus the same 4x-source bound the Python guard applies, run the
# producer directly and re-check free space afterwards. Any shortfall, an
# unreadable size or UI_CLONE_VMC_GUARD_PYTHON=1 uses the Python guard, which
# stays the only writer of resource-status.json.
#
# With 1 GiB to spare beyond that, one reading of the free space covers the next
# 32 frames for at most 3 seconds. Starting df, awk and stat for each frame took
# most of a comparison on a computer that scans every new process.
guard_materialization() {
  local phase="$1" mode="$2" source="$3"
  shift 3
  if [[ "$mode" == "single" && "$#" -gt 0 && "${UI_CLONE_VMC_GUARD_PYTHON:-0}" != "1" && "${_GUARD_FRAMES:-0}" -gt 0 \
      && $((SECONDS - _GUARD_READ_AT)) -lt 3 ]]; then
    _GUARD_FRAMES=$((_GUARD_FRAMES - 1))
    "$@"
    return
  fi
  _GUARD_FRAMES=0
  # A "reserve" call that carries a producer (stream extraction) keeps the
  # supervised Python path; only bare reserve checks and ROI-sized per-frame
  # producers take the fast path.
  if [[ "${UI_CLONE_VMC_GUARD_PYTHON:-0}" != "1" && ( "$mode" == "single" || ( "$mode" == "reserve" && "$#" -eq 0 ) ) ]]; then
    local reserve="${UI_CLONE_VMC_MIN_FREE_BYTES:-536870912}" bound=0 size free kib
    _guard_free() {
      kib=$(df -Pk "$OUT_DIR" 2>/dev/null | awk 'NR == 2 { print $4 }')
      [[ "$kib" =~ ^[0-9]+$ ]] || return 1
      free=$((kib * 1024))
    }
    if [[ "$mode" == "single" ]]; then
      size=$(stat -c %s "$source" 2>/dev/null || stat -f %z "$source" 2>/dev/null || true)
      if [[ "$size" =~ ^[0-9]+$ ]]; then bound=$((size * 4 + 65536)); else bound=-1; fi
    fi
    if [[ "$reserve" =~ ^[0-9]+$ && "$bound" -ge 0 ]] \
        && _guard_free && [ "$free" -ge $((reserve + bound)) ]; then
      if [[ "$#" -eq 0 ]]; then return 0; fi
      local producer_status=0
      "$@" || producer_status=$?
      if _guard_free && [ "$free" -ge "$reserve" ]; then
        if [ "$free" -ge $((reserve + bound + 1073741824)) ]; then _GUARD_FRAMES=32; _GUARD_READ_AT=$SECONDS; fi
        return "$producer_status"
      fi
      # The producer left less than the reserve: let the Python guard record it.
      guard_materialization "$phase" reserve "$source" || return $?
      return "$producer_status"
    fi
  fi
  python3 - "$OUT_DIR" "$phase" "$mode" "$source" "$FPS" \
    "${UI_CLONE_VMC_MIN_FREE_BYTES:-536870912}" "$@" <<'PY'
import json
import math
import os
import shutil
import signal
import struct
import subprocess
import sys
from pathlib import Path

root, phase, mode, source = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
fps, reserve = float(sys.argv[5]), int(sys.argv[6])
if reserve < 0:
    raise SystemExit(2)
command = sys.argv[7:]
bytes_per_pixel = 8
if mode == "video":
    metadata = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height,duration,pix_fmt:format=duration", "-of", "json", str(source),
    ]))
    stream = metadata["streams"][0]
    duration = float(stream.get("duration") or metadata["format"]["duration"])
    count = math.ceil(duration * fps) + 1
    pixels = int(stream["width"]) * int(stream["height"])
    # The default PNG conversion of 8-bit limited/full-range YUV420 is rgb24.
    # Four bytes per pixel cover its three color bytes plus PNG overhead.
    # Unknown or deeper source formats retain the eight-byte bound.
    if stream.get("pix_fmt") in {"yuv420p", "yuvj420p"}:
        bytes_per_pixel = 4
elif mode == "reserve":
    count, pixels = 0, 0
else:
    if mode == "single":
        frames = [source]
    elif mode == "family":
        frames = list(source.glob("f-*.png"))
        for directory in command:
            if directory:
                frames.extend(Path(directory).glob("f-*.png"))
        command = []
    else:
        frames = list(source.glob("f-*.png"))
    count, pixels = len(frames), 0
    frame_sizes = []
    for frame in frames:
        frame_sizes.append(frame.stat().st_size)
        with frame.open("rb") as handle:
            header = handle.read(24)
        if header[:8] != b"\x89PNG\r\n\x1a\n" or len(header) != 24:
            raise SystemExit(f"Invalid PNG capacity input: {frame}")
        width, height = struct.unpack(">II", header[16:24])
        pixels = max(pixels, width * height)
per_frame = pixels * bytes_per_pixel + 65536
if mode in {"video", "reserve"}:
    additional = count * per_frame
else:
    # Bound each output by its own source frame (4x headroom), not by the largest
    # frame in the family: a 900-frame hover family of ~0.7 MB deltas with one
    # 1.7 MB outlier projected 6.3 GB against ~0.6 GB actually written and
    # stopped a measurable run. The per-frame "single" guard still checks the
    # real frame at write time.
    bounds = [min(per_frame, size * 4 + 65536) for size in frame_sizes]
    additional = sum(bounds)
    per_frame = max(bounds, default=per_frame)
if mode == "family":
    additional += per_frame  # One temporary union mask.

def check(projected):
    available = shutil.disk_usage(root).free
    required = reserve + projected
    if available >= required:
        return True
    receipt = {
        "schemaVersion": 1, "status": "INCOMPLETE_RESOURCE_BLOCKED",
        "invocationId": os.environ.get("UI_CLONE_VMC_INVOCATION_ID"),
        "phase": phase, "availableBytes": available,
        "requiredFreeBytes": required, "reserveBytes": reserve,
        "projectedAdditionalBytes": projected,
        "recordingStarted": any(root.glob("*-video/raw.*")),
    }
    (root / "resource-status.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"INCOMPLETE: insufficient free disk during {phase} "
          f"(need {required} bytes, free {available} bytes)", file=sys.stderr)
    return False

if not check(additional):
    raise SystemExit(2)
if command:
    process = subprocess.Popen(command, start_new_session=True)

    def stop_producer():
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()

    def interrupted(signum, _frame):
        stop_producer()
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    while process.poll() is None:
        if not check(0):
            stop_producer()
            raise SystemExit(2)
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
    if not check(0):
        raise SystemExit(2)
    raise SystemExit(process.returncode)
PY
  local status=$?
  if [ "$status" -ne 0 ] && [ -f "$OUT_DIR/resource-status.json" ]; then
    exit 2
  fi
  return "$status"
}

stop_on_resource_receipt() {
  if [ -f "$OUT_DIR/resource-status.json" ]; then
    cat "$OUT_DIR/resource-status.json" >&2
    exit 2
  fi
}
if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" != "1" && "$ACTION" != "scroll" ]]; then
  preflight_capture_space "initial" || exit 2
fi

# Optional: skip SSIM comparison, just extract frames for manual review
SKIP_SSIM="${SKIP_SSIM:-false}"
# Optional: only compare timing (detect when frames start changing)
TIMING_ONLY="${TIMING_ONLY:-false}"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${BOLD}═══ Transition Compare ═══${NC}"
echo "Original: $ORIG_URL"
echo "Implementation: $IMPL_URL"
echo "Action: $ACTION"
echo "Duration: ${RECORD_WINDOW_DURATION}s, FPS: $FPS, SSIM threshold: $SSIM_THRESHOLD"
if [[ "$UI_CLONE_VMC_HIDE_CANVAS" == "1" ]]; then
  echo "Canvas: hidden during recording (${CANVAS_MASK_SELECTORS:-canvas}) — GPU surfaces verified separately"
fi
echo ""

mkdir -p "$OUT_DIR"/{ref-video,impl-video,ref-frames,impl-frames,diff-frames}

SCROLL_INPUT_ACTIVE=0
SCROLL_INPUT_HELPER="$VMC_SCRIPT_DIR/../../ui_clone/fast/scroll_input.py"
if [[ "$ACTION" == scroll-input:* ]]; then
  SCROLL_INPUT_ACTIVE=1
  if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" == "1" || "$SKIP_SSIM" == "true" || "$TIMING_ONLY" == "true" ]]; then
    echo "UNMEASURABLE: scroll-input requires live full-viewport pixel comparison" >&2
    exit 2
  fi
  python3 "$SCROLL_INPUT_HELPER" resolve "${VIDEO_COMPARE_SCROLL_SPEC:-}" "${ACTION#scroll-input:}" \
    "$OUT_DIR/scroll-input-plan.json" "$VIEW_W" "$VIEW_H" || exit 2
  RECORD_DURATION=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["contract"]["durationSeconds"])' "$OUT_DIR/scroll-input-plan.json")
  RECORD_WINDOW_DURATION="$RECORD_DURATION"
  UI_CLONE_VMC_SELF_CALIBRATE=1
fi
TARGET_ROI_SELECTOR=""
# Names the action in the UNMEASURABLE messages shared by click and hover captures.
TARGET_ACTION_KIND="hover"
case "$ACTION" in
  click:*) TARGET_ROI_SELECTOR="${ACTION#click:}"; TARGET_ACTION_KIND="click" ;;
  hover:*) TARGET_ROI_SELECTOR="${ACTION#hover:}" ;;
  hover-and-out:*) TARGET_ROI_SELECTOR="${ACTION#hover-and-out:}" ;;
esac
# Declared selector actions can require real input before the target exists.
# Wrappers pass the spec, preserving click:/hover: ROI and calibration semantics.
resolve_selector_setup() {
  python3 - "${VIDEO_COMPARE_TRANSITION_SPEC:-}" "${VIDEO_COMPARE_TARGET_ID:-}" \
    "$TARGET_ROI_SELECTOR" "$TARGET_ACTION_KIND" "${VIDEO_COMPARE_AFFECTED_SELECTOR:-}" \
    "$OUT_DIR/selector-setup.json" "${VIDEO_COMPARE_SETUP_TIMEOUT_SECONDS:-60}" <<'PY'
import hashlib
import json
import math
import sys
from pathlib import Path

spec_name, target_id, selector, kind, affected, output, timeout_raw = sys.argv[1:]
plan = {"enabled": False, "selector": selector, "affectedSelector": affected or selector}
try:
    timeout = float(timeout_raw)
    if not math.isfinite(timeout) or not 0 < timeout <= 120:
        raise ValueError("setup timeout must be finite, >0 and <=120 seconds")
    if spec_name and selector:
        spec_path = Path(spec_name).resolve(strict=True)
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        rows = spec["transitions"]
        if not isinstance(rows, list):
            raise ValueError("transition rows must be an array")
        matches = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("malformed transition row")
            trigger = row.get("trigger", "")
            trigger = trigger.get("type", "") if isinstance(trigger, dict) else trigger
            raw = row.get("selector") or row.get("target") or ""
            if not isinstance(raw, str):
                raise ValueError("malformed transition selector")
            selectors = [raw] + [part.strip() for part in raw.split(",")]
            if str(trigger).startswith(kind) and selector in selectors:
                matches.append(row)
        named = [row for row in matches if str(row.get("id") or row.get("name") or row.get("selector") or "") == target_id]
        if target_id:
            if not named:
                raise ValueError("declared target id does not match selector and trigger")
            matches = named
        contracts = {(json.dumps(row.get("setupScript")), json.dumps(row.get("affectedSelector"))) for row in matches}
        if len(contracts) > 1:
            raise ValueError("ambiguous selector setup declarations")
        if matches:
            row = matches[0]
            if "affectedSelector" in row:
                value = row["affectedSelector"]
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("affectedSelector must be a non-empty string")
                if affected and affected != value:
                    raise ValueError("affectedSelector conflicts with caller")
                plan["affectedSelector"] = value
            if "setupScript" in row:
                value = row["setupScript"]
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("setupScript must be a non-empty path")
                path = Path(value)
                path = (spec_path.parent / path).resolve(strict=True) if not path.is_absolute() else path.resolve(strict=True)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                plan.update(enabled=True, script=str(path), scriptSha256=digest,
                            timeoutSeconds=timeout, transitionSpec=str(spec_path))
    plan["status"] = "ready"
except (OSError, ValueError, KeyError, TypeError) as exc:
    plan.update(status="unmeasurable", error=str(exc))
Path(output).write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
if plan["status"] != "ready":
    print("UNMEASURABLE: selector setup declaration: " + str(plan["error"]), file=sys.stderr)
    raise SystemExit(2)
PY
}

run_selector_setup() {  # <session> <ref|impl|refcal>
  python3 - "$OUT_DIR/selector-setup.json" "$1" "$2" "$OUT_DIR/$2-video" <<'PY'
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

plan_path, session, side, directory = sys.argv[1:]
receipt = {"session": session, "side": side, "phase": "after-record-before-roi",
           "startedAt": time.time(), "status": "unmeasurable"}
started = time.monotonic()
out = Path(directory)
out.mkdir(parents=True, exist_ok=True)
try:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    if plan.get("status") != "ready":
        raise ValueError("setup declaration is not ready")
    if plan.get("enabled") is False:
        raise SystemExit(0)
    script = Path(plan["script"])
    receipt.update(script=str(script), scriptSha256=plan["scriptSha256"],
                   selector=plan["selector"], affectedSelector=plan["affectedSelector"],
                   timeoutSeconds=plan["timeoutSeconds"])
    if hashlib.sha256(script.read_bytes()).hexdigest() != plan["scriptSha256"]:
        raise ValueError("setup script changed after declaration")
    with (out / "setup.log").open("wb") as log:
        process = subprocess.Popen(["bash", str(script), session], stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=plan["timeoutSeconds"])
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
            receipt["timedOut"] = True
            raise ValueError("setup action exceeded its deadline") from None
    receipt["exitCode"] = code
    if code != 0:
        raise ValueError(f"setup action failed (exit {code})")
    if hashlib.sha256(script.read_bytes()).hexdigest() != plan["scriptSha256"]:
        raise ValueError("setup script changed during execution")
    receipt["status"] = "pass"
except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
    receipt["error"] = str(exc)
receipt.update(finishedAt=time.time(), durationSeconds=time.monotonic() - started)
(out / "setup.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
if receipt["status"] != "pass":
    print(f"UNMEASURABLE: {side} selector setup: {receipt['error']}", file=sys.stderr)
    raise SystemExit(2)
print(f"Selector setup {side}: pass; evidence={out / 'setup.json'}; sha256={receipt['scriptSha256']}")
PY
}

resolve_selector_setup || exit 2
SELECTOR_SETUP_ENABLED=$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1]))["enabled"]))' "$OUT_DIR/selector-setup.json")
VIDEO_COMPARE_AFFECTED_SELECTOR=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["affectedSelector"])' "$OUT_DIR/selector-setup.json")
TARGET_MEASURE_SELECTOR="${VIDEO_COMPARE_AFFECTED_SELECTOR:-$TARGET_ROI_SELECTOR}"
TARGET_ROI_FORCED_MATCH_INDEX=""
TARGET_ROI_FORCED_SCROLL_Y=""
# Comparison output directories may be reused by bounded retry callers. Remove
# only generated per-run sidecars and target-delta directories before the new
# verdict so a prior AA rescue cannot leak into this comparison.
rm -f "$OUT_DIR/"{ref,impl,refcal}-video/setup.{json,log}
rm -f \
  "$OUT_DIR/diff-frames/"*.txt \
  "$OUT_DIR/target-aa-filter.json" \
  "$OUT_DIR/target-static-foreground-filter.json" \
  "$OUT_DIR/capture-retry.json" \
  "$OUT_DIR/reference-self-calibration.json" \
  "$OUT_DIR/resource-status.json" \
  "$OUT_DIR/ref-video/hover-action.raw.json" \
  "$OUT_DIR/impl-video/hover-action.raw.json" \
  "$OUT_DIR/ref-video/action-onset-seconds.txt" \
  "$OUT_DIR/impl-video/action-onset-seconds.txt" 2>/dev/null || true
rm -rf \
  "$OUT_DIR/ref-delta-frames" \
  "$OUT_DIR/impl-delta-frames" \
  "$OUT_DIR/ref-delta-aa-frames" \
  "$OUT_DIR/impl-delta-aa-frames" \
  "$OUT_DIR/ref-delta-material-frames" \
  "$OUT_DIR/impl-delta-material-frames" \
  "$OUT_DIR/ref-delta-timing-frames" \
  "$OUT_DIR/impl-delta-timing-frames"

TARGET_ROI_PADDING="${VIDEO_COMPARE_TARGET_PADDING:-12}"
TARGET_ROI_REF_RAW="$OUT_DIR/ref-video/target-rect.raw.json"
TARGET_ROI_IMPL_RAW="$OUT_DIR/impl-video/target-rect.raw.json"
TARGET_ROI_PLAN="$OUT_DIR/target-roi.json"
TARGET_ROI_REF_FILTER=""
TARGET_ROI_IMPL_FILTER=""

hover_state_snapshot_js() {
  local allow_measurement_ancestor=false
  case "${ACTION:-}" in click:*) allow_measurement_ancestor=true ;; esac
  cat <<JS
    // Only an explicit click measurement may contain its action target.
    const measurementRelated = (actionEl, candidate) => Boolean(actionEl && candidate && (
      candidate === actionEl || actionEl.contains(candidate) ||
      ($allow_measurement_ancestor && candidate.contains(actionEl))
    ));
JS
  cat <<'JS'
    const watchedStyle = (el) => {
      const style = getComputedStyle(el);
      return {
        color: style.color,
        backgroundColor: style.backgroundColor,
        borderTopColor: style.borderTopColor,
        borderRightColor: style.borderRightColor,
        borderBottomColor: style.borderBottomColor,
        borderLeftColor: style.borderLeftColor,
        opacity: style.opacity,
        transform: style.transform,
        filter: style.filter,
        boxShadow: style.boxShadow,
        textDecorationLine: style.textDecorationLine,
        textDecorationColor: style.textDecorationColor,
        fontWeight: style.fontWeight,
        letterSpacing: style.letterSpacing
      };
    };
    const classPath = (el) => {
      const path = [];
      let current = el;
      for (let depth = 0; current && depth < 6; depth += 1, current = current.parentElement) {
        const id = current.id ? `#${current.id}` : '';
        const classes = Array.from(current.classList || []).slice(0, 16).sort().join('.');
        path.push(`${current.tagName.toLowerCase()}${id}${classes ? `.${classes}` : ''}`);
      }
      return path;
    };
    const transitionContract = (el) => {
      const style = getComputedStyle(el);
      const split = (value) => value.split(',').map((part) => part.trim()).filter(Boolean);
      const normalizeTime = (value) => {
        const raw = value.trim();
        if (raw.endsWith('ms')) return String(Number.parseFloat(raw) / 1000);
        if (raw.endsWith('s')) return String(Number.parseFloat(raw));
        return raw;
      };
      return {
        property: split(style.transitionProperty).join(','),
        duration: split(style.transitionDuration).map(normalizeTime).join(','),
        delay: split(style.transitionDelay).map(normalizeTime).join(','),
        timingFunction: style.transitionTimingFunction.replace(/\s+/g, ' ').trim()
      };
    };
JS
}

hover_timing_probe_js() {
  cat <<'JS'
    const hoverProofKey = (selector, matchIndex) => `${selector}::${matchIndex}`;
    const activeAnimationCount = (el) => {
      const related = [el, ...classPathElements(el).slice(1)];
      const seen = new Set();
      let count = 0;
      for (const node of related) {
        const animations = typeof node.getAnimations === 'function'
          ? node.getAnimations({ subtree: node === el })
          : [];
        for (const animation of animations) {
          if (seen.has(animation)) continue;
          seen.add(animation);
          if (animation.playState !== 'idle' && animation.playState !== 'finished') count += 1;
        }
      }
      return count;
    };
    const classPathElements = (el) => {
      const elements = [];
      let current = el;
      for (let depth = 0; current && depth < 6; depth += 1, current = current.parentElement) {
        elements.push(current);
      }
      return elements;
    };
    const hoverSnapshot = (actionEl, measurementEl = actionEl) => ({
      watchedStyle: watchedStyle(measurementEl),
      ancestorClassPath: classPath(measurementEl),
      hovered: actionEl.matches(':hover'),
      activeAnimationCount: activeAnimationCount(measurementEl)
    });
    const changedKeys = (initial, final) =>
      Object.keys(initial.watchedStyle || {})
        .filter((key) => initial.watchedStyle[key] !== final.watchedStyle[key])
        .sort();
    window.__uiCloneHoverTimingProofs = window.__uiCloneHoverTimingProofs || {};
JS
}

capture_target_roi() {
  local session="$1"
  local selector="$2"
  local measure_selector out
  # Callers that never separate the action selector from the measured element
  # use the three-argument form (session, selector, out).
  if [ "$#" -ge 4 ]; then
    measure_selector="$3"
    out="$4"
  else
    measure_selector="$selector"
    out="${3:-}"
  fi
  local forced_match_index="${5:-}"
  local forced_scroll_y="${6:-}"
  local selector_json measure_selector_json forced_match_index_json forced_scroll_y_json
  selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$selector")
  measure_selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$measure_selector")
  forced_match_index_json=$(python3 -c 'import json,sys; value=sys.argv[1]; print("null" if value == "" else json.dumps(int(value)))' "$forced_match_index")
  forced_scroll_y_json=$(python3 -c 'import json,sys; value=sys.argv[1]; print("null" if value == "" else json.dumps(float(value)))' "$forced_scroll_y")
  agent-browser --session "$session" mouse move -100 -100 >/dev/null 2>&1 || true
  sleep 0.25
  agent-browser --session "$session" eval "(async () => {
$(hover_state_snapshot_js)
    const actionSelector = $selector_json;
    const measureSelector = $measure_selector_json || actionSelector;
    const forcedMatchIndex = $forced_match_index_json;
    const forcedScrollY = $forced_scroll_y_json;
    const matches = Array.from(document.querySelectorAll(actionSelector));
    const measurementMatches = Array.from(document.querySelectorAll(measureSelector));
    const maxScrollY = () => Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
    if (forcedScrollY !== null) {
      const boundedForcedScrollY = Math.max(0, Math.min(maxScrollY(), forcedScrollY));
      window.scrollTo(window.scrollX, boundedForcedScrollY);
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
    const rendered = (el) => {
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      if (typeof el.checkVisibility === 'function' &&
          !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
        return false;
      }
      return style.display !== 'none' &&
        style.visibility !== 'hidden' &&
        Number.parseFloat(style.opacity || '1') > 0 &&
        style.pointerEvents !== 'none' &&
        rect.width > 0 && rect.height > 0;
    };
    const renderedForMeasurement = (el) => {
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      if (typeof el.checkVisibility === 'function' &&
          !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
        return false;
      }
      return style.display !== 'none' &&
        style.visibility !== 'hidden' &&
        Number.parseFloat(style.opacity || '1') > 0 &&
        rect.width > 0 && rect.height > 0;
    };
    const inViewport = (rect) =>
      rect.bottom > 0 && rect.right > 0 &&
      rect.top < window.innerHeight && rect.left < window.innerWidth;
    // Smooth-scroll runtimes (Lenis, Locomotive) keep animating for hundreds of
    // ms after scrollTo returns. Sample scrollY until it stops moving so the
    // candidate rects below are read against a settled page.
    const settle = async () => {
      const settleStartedAt = performance.now();
      let lastScrollY = window.scrollY;
      let stableScrollSamples = 0;
      while (stableScrollSamples < 4 &&
          performance.now() - settleStartedAt < 3000) {
        await new Promise((resolve) => setTimeout(resolve, 50));
        if (Math.abs(window.scrollY - lastScrollY) < 0.5) {
          stableScrollSamples += 1;
        } else {
          stableScrollSamples = 0;
        }
        lastScrollY = window.scrollY;
      }
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)));
    };
    const colorAlpha = (color) => {
      const match = String(color || '').match(/rgba?\\(([^)]+)\\)/i);
      if (!match) return 0;
      const parts = match[1].split(',').map((part) => Number.parseFloat(part.trim()));
      if (parts.length < 3 || parts.slice(0, 3).some((part) => Number.isNaN(part))) return 0;
      return parts.length >= 4 && !Number.isNaN(parts[3]) ? parts[3] : 1;
    };
    const sampleBackdropLayers = (rect) => {
      const points = [
        [rect.left + rect.width / 2, rect.top + rect.height / 2],
        [rect.left + 1, rect.top + 1],
        [rect.right - 1, rect.top + 1],
        [rect.left + 1, rect.bottom - 1],
        [rect.right - 1, rect.bottom - 1]
      ];
      const layers = [];
      const seen = new Set();
      for (const [rawX, rawY] of points) {
        const x = Math.min(window.innerWidth - 1, Math.max(0, rawX));
        const y = Math.min(window.innerHeight - 1, Math.max(0, rawY));
        for (const layer of document.elementsFromPoint(x, y)) {
          if (seen.has(layer)) continue;
          seen.add(layer);
          layers.push(layer);
        }
      }
      return layers;
    };
    const backdropComplexity = (candidate, measurementEl) => {
      const rect = measurementEl.getBoundingClientRect();
      let complexity = 0;
      for (const layer of sampleBackdropLayers(rect)) {
        if (layer === candidate || candidate.contains(layer) || layer.contains(candidate)) {
          continue;
        }
        const style = getComputedStyle(layer);
        const layerRect = layer.getBoundingClientRect();
        if (
          style.display === 'none' ||
          style.visibility === 'hidden' ||
          Number.parseFloat(style.opacity || '1') <= 0.01 ||
          layerRect.width <= 0 ||
          layerRect.height <= 0
        ) {
          continue;
        }
        const layerText = (layer.textContent || '').trim();
        complexity += 1;
        if (layerText) complexity += 2;
        if (layer.getAnimations({ subtree: true }).length > 0) complexity += 2;
        const transitionDuration = style.transitionDuration || '';
        if (transitionDuration && transitionDuration !== '0s') complexity += 1;
        if (Number.parseFloat(style.opacity || '1') * colorAlpha(style.backgroundColor) >= 0.95) {
          break;
        }
      }
      return complexity;
    };
    const resolveMeasurementEl = (actionEl) => {
      if (measureSelector === actionSelector) return actionEl;
      return measurementMatches.find((candidate) =>
        renderedForMeasurement(candidate) &&
        measurementRelated(actionEl, candidate)
      ) || null;
    };
    const visibleCandidatesAtCurrentPosition = () => matches
      .map((candidate, matchIndex) => {
        const rect = candidate.getBoundingClientRect();
        const measurementEl = resolveMeasurementEl(candidate);
        const measurementRect = measurementEl ? measurementEl.getBoundingClientRect() : null;
        if (
          !rendered(candidate) ||
          !inViewport(rect) ||
          !measurementEl ||
          !renderedForMeasurement(measurementEl) ||
          !inViewport(measurementRect)
        ) {
          return null;
        }
        return {
          el: candidate,
          matchIndex,
          complexity: backdropComplexity(candidate, measurementEl),
          scrollX: window.scrollX,
          scrollY: window.scrollY
        };
      })
      .filter(Boolean);
    const selectVisibleCandidate = () => {
      const visibleCandidates = visibleCandidatesAtCurrentPosition();
      if (forcedMatchIndex !== null) {
        return visibleCandidates.find((candidate) => candidate.matchIndex === forcedMatchIndex) || null;
      }
      visibleCandidates.sort((left, right) =>
        (left.complexity - right.complexity) || (left.matchIndex - right.matchIndex));
      return visibleCandidates[0] || null;
    };
    let fallbackReason = null;
    let probeIndex = null;
    let selected = selectVisibleCandidate();
    let el = selected ? selected.el : null;
    // A forced replay position (impl side, matching the scroll state the
    // reference side already resolved the target at) is a HINT, not a
    // guarantee: a document that is a few pixels taller/shorter than the
    // side that produced it — lazy image reflow, a webfont swap, a sticky
    // header still animating in — lands the exact same scrollY just outside
    // the target's rect while the reference side, which never had a forced
    // position to trust, fell through to these same retries and found it.
    // Without this fallback a forced-position miss was reported UNMEASURABLE
    // after a single 350ms wait with zero retry margin — asymmetric with the
    // reference side's three-tier search — even on a page identical to the
    // one that produced the forced position (ref-vs-ref self-comparison).
    // forcedMatchIndex still pins WHICH match is acceptable throughout.
    if (!el && forcedScrollY !== null) {
      await settle();
      selected = selectVisibleCandidate();
      el = selected ? selected.el : null;
      if (!el && forcedMatchIndex !== null && matches[forcedMatchIndex]
          && rendered(matches[forcedMatchIndex])) {
        matches[forcedMatchIndex].scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)));
        selected = selectVisibleCandidate();
        el = selected ? selected.el : null;
      }
      if (el) fallbackReason = 'forced-position-settled-after-retry';
    }
    if (!el) {
      for (const candidate of matches) {
        if (!rendered(candidate)) continue;
        candidate.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)));
        selected = selectVisibleCandidate();
        el = selected ? selected.el : null;
        if (el) break;
      }
    }
    if (!el && matches.length) {
      // scrollIntoView cannot reveal fixed/state-gated targets: their own
      // document position never moves, while page scroll changes the state
      // that brings them onscreen. Sweep bounded page positions and allow the
      // scroll spring to settle before declaring the selector unmeasurable.
      const maxScroll = Math.max(0, document.documentElement.scrollHeight - innerHeight);
      const scrollStep = Math.max(400, Math.floor(innerHeight * 0.75));
      for (let y = 0; y <= maxScroll; y += scrollStep) {
        window.scrollTo(0, y);
        await new Promise((resolve) => setTimeout(resolve, 350));
        selected = selectVisibleCandidate();
        el = selected ? selected.el : null;
        if (el) break;
      }
    }
    if (!el && matches.length) {
      // The fixed-step sweep above misses targets that only mount at curated
      // page positions (nav re-show bands, pinned sections, footer reveals).
      // Probe those positions explicitly and let the scroll runtime settle
      // before declaring the selector unmeasurable.
      const maxScroll = Math.max(
        0,
        document.documentElement.scrollHeight - window.innerHeight,
        document.body ? document.body.scrollHeight - window.innerHeight : 0
      );
      const rawProbePositions = [
        window.scrollY,
        0,
        window.innerHeight * 0.4,
        window.innerHeight * 0.8,
        window.innerHeight * 1.2,
        maxScroll * 0.25,
        maxScroll * 0.5,
        maxScroll * 0.75,
        maxScroll
      ];
      const __uiCloneProbeScrollPositions = [];
      for (const raw of rawProbePositions) {
        const y = Math.max(0, Math.min(maxScroll, Math.round(Number(raw) || 0)));
        if (!__uiCloneProbeScrollPositions.includes(y)) {
          __uiCloneProbeScrollPositions.push(y);
        }
      }
      for (let index = 0; index < __uiCloneProbeScrollPositions.length; index += 1) {
        const y = __uiCloneProbeScrollPositions[index];
        window.scrollTo(0, y);
        window.dispatchEvent(new Event('scroll'));
        await settle();
        selected = selectVisibleCandidate();
        el = selected ? selected.el : null;
        if (el) {
          fallbackReason = 'scroll-probe-visible-match';
          probeIndex = index;
          break;
        }
      }
    }
    if (!el) {
      const unavailableReason = forcedMatchIndex !== null
        ? 'forced-match-unavailable'
        : (matches.length ? 'no-rendered-match' : 'selector-absent');
      return JSON.stringify({
        found: false,
        reason: forcedScrollY !== null ? 'forced-scroll-state-unavailable' : unavailableReason,
        matchIndex: forcedMatchIndex,
        matchCount: matches.length,
        measurementMatchCount: measurementMatches.length
      });
    }
    const measurementEl = resolveMeasurementEl(el);
    const actionRect = el.getBoundingClientRect();
    const rect = measurementEl ? measurementEl.getBoundingClientRect() : null;
    if (!measurementEl || !rendered(el) || !inViewport(actionRect) || !renderedForMeasurement(measurementEl) || !inViewport(rect)) {
      return JSON.stringify({
        found: false,
        reason: measurementEl ? 'no-visible-in-viewport-match' : 'no-affected-match',
        matchCount: matches.length,
        measurementMatchCount: measurementMatches.length
      });
    }
    return JSON.stringify({
      found: true,
      selector: actionSelector,
      matchIndex: matches.indexOf(el),
      matchCount: matches.length,
      measurementSelector: measureSelector,
      measurementMatchIndex: measurementMatches.indexOf(measurementEl),
      measurementMatchCount: measurementMatches.length,
      selection: {
        backdropComplexity: selected.complexity,
        scrollX: selected.scrollX,
        scrollY: selected.scrollY
      },
      scrollState: {
        scrollX: window.scrollX,
        scrollY: window.scrollY,
        maxScrollY: maxScrollY(),
        progressY: maxScrollY() > 0 ? window.scrollY / maxScrollY() : 0
      },
      fallbackReason,
      scrollProbeIndex: probeIndex,
      transition: transitionContract(measurementEl),
      state: {
        phase: 'idle',
        watchedStyle: watchedStyle(measurementEl),
        ancestorClassPath: classPath(measurementEl)
      },
      actionRect: {
        x: actionRect.x,
        y: actionRect.y,
        width: actionRect.width,
        height: actionRect.height
      },
      rect: {
        x: rect.x,
        y: rect.y,
        width: rect.width,
        height: rect.height
      }
    });
  })()" > "$out" 2> "$out.stderr"
  if ! target_center_from_rect "$out" "$VIEW_W" "$VIEW_H" >/dev/null; then
    echo "  selector has no visible in-viewport match: $selector" >&2
    return 1
  fi
  if [ "${UI_CLONE_VMC_HIDE_CANVAS:-0}" = "beside" ]; then hide_canvas_beside_target "$session" "$out"; fi
}

# The crop around a target has a margin. A running canvas next to the target shows in it in another phase on every
# visit. Hide only canvases that do not touch the target: a hover may drive one that lies under it.
hide_canvas_beside_target() {
  local js
  js="$(python3 - "$2" <<'PY'
import json
import sys

value = json.loads(open(sys.argv[1], encoding="utf-8").read())
while isinstance(value, str):
    value = json.loads(value)
rects = [r for r in (value.get("rect"), value.get("actionRect")) if isinstance(r, dict)]
print("(() => { const rects = " + json.dumps(rects) + """; let hidden = 0;
  for (const canvas of document.querySelectorAll('canvas')) {
    const c = canvas.getBoundingClientRect();
    if (rects.some(r => c.left < r.x + r.width && c.right > r.x && c.top < r.y + r.height && c.bottom > r.y)) continue;
    canvas.style.setProperty('visibility', 'hidden', 'important'); hidden++;
  }
  return 'canvases hidden beside the target: ' + hidden; })()""")
PY
)" || return 0
  agent-browser --session "$1" eval "$js" 2>/dev/null | head -1 || true
}

target_center_from_rect() {
  python3 - "$1" "$2" "$3" <<'PY'
import json
import sys

try:
    value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
    while isinstance(value, str):
        value = json.loads(value)
    rect = value.get("actionRect") or value["rect"]
    if value.get("found") is not True:
        raise ValueError
    viewport_width = float(sys.argv[2])
    viewport_height = float(sys.argv[3])
    left = max(0.0, float(rect["x"]))
    top = max(0.0, float(rect["y"]))
    right = min(viewport_width, float(rect["x"]) + float(rect["width"]))
    bottom = min(viewport_height, float(rect["y"]) + float(rect["height"]))
    if right <= left or bottom <= top:
        raise ValueError
    x = (left + right) / 2
    y = (top + bottom) / 2
except Exception:
    raise SystemExit(1)
print(f"{round(x)}\t{round(y)}")
PY
}

target_match_index_from_rect() {
  python3 - "$1" <<'PY'
import json
import sys

value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
while isinstance(value, str):
    value = json.loads(value)
match_index = value.get("matchIndex")
if not isinstance(match_index, int) or isinstance(match_index, bool) or match_index < 0:
    raise SystemExit(1)
print(match_index)
PY
}

target_scroll_y_from_rect() {
  python3 - "$1" <<'PY'
import json
import sys

value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
while isinstance(value, str):
    value = json.loads(value)
scroll_state = value.get("scrollState") or {}
scroll_y = scroll_state.get("scrollY")
if not isinstance(scroll_y, (int, float)) or isinstance(scroll_y, bool):
    raise SystemExit(1)
print(scroll_y)
PY
}

restore_visible_target_rect() {
  local session="$1"
  local selector="$2"
  local measure_selector target_rect
  # Callers that never separate the action selector from the measured element
  # use the three-argument form (session, selector, target_rect).
  if [ "$#" -ge 4 ]; then
    measure_selector="$3"
    target_rect="$4"
  else
    measure_selector="$selector"
    target_rect="${3:-}"
  fi
  local selector_json measure_selector_json target_payload_json match_index measurement_match_index
  local target_scroll_y
  [ -n "$target_rect" ] || return 0
  selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$selector")
  measure_selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$measure_selector")
  target_payload_json=$(python3 - "$target_rect" <<'PY'
import json
import sys

value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
while isinstance(value, str):
    value = json.loads(value)
print(json.dumps({
    "selection": value.get("selection"),
    "scrollState": value.get("scrollState"),
}))
PY
  )
  if ! read -r match_index measurement_match_index < <(python3 - "$target_rect" <<'PY'
import json
import sys

value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
while isinstance(value, str):
    value = json.loads(value)
match_index = value.get("matchIndex")
if not isinstance(match_index, int) or isinstance(match_index, bool) or match_index < 0:
    raise SystemExit(1)
measurement_match_index = value.get("measurementMatchIndex")
if not isinstance(measurement_match_index, int) or isinstance(measurement_match_index, bool):
    measurement_match_index = -1
print(match_index, measurement_match_index)
PY
  ); then
    echo "UNMEASURABLE: $TARGET_ACTION_KIND target match index is unavailable"
    return 2
  fi
  target_scroll_y=$(python3 - "$target_rect" <<'PY'
import json
import sys

try:
    value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
    while isinstance(value, str):
        value = json.loads(value)
    y = None
    if isinstance(value, dict):
        scroll_state = value.get("scrollState")
        if isinstance(scroll_state, dict):
            y = scroll_state.get("scrollY")
        if y is None:
            scroll = value.get("scroll")
            if isinstance(scroll, dict):
                y = scroll.get("y")
    if isinstance(y, bool) or not isinstance(y, (int, float)):
        raise ValueError
    print(max(0, round(float(y))))
except Exception:
    print("null")
PY
  )
  agent-browser --session "$session" eval "(async () => {
$(hover_state_snapshot_js)
    const actionSelector = $selector_json;
    const measureSelector = $measure_selector_json || actionSelector;
    const previousTargetPayload = $target_payload_json;
    const savedScrollY = $target_scroll_y;
    if (Number.isFinite(savedScrollY) && savedScrollY >= 0) {
      window.scrollTo(0, savedScrollY);
      window.dispatchEvent(new Event('scroll'));
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }
    const matches = Array.from(document.querySelectorAll(actionSelector));
    const measurementMatches = Array.from(document.querySelectorAll(measureSelector));
    const maxScrollY = () => Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
    const matchIndex = $match_index;
    const measurementMatchIndex = $measurement_match_index;
    let el = matches[matchIndex];
    if (!el) {
      return JSON.stringify({
        found: false,
        selector: actionSelector,
        matchIndex,
        matchCount: matches.length
      });
    }
    const renderedForAction = (candidate) => {
      const candidateStyle = getComputedStyle(candidate);
      const candidateRect = candidate.getBoundingClientRect();
      if (typeof candidate.checkVisibility === 'function' &&
          !candidate.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
        return false;
      }
      return candidateStyle.display !== 'none' &&
        candidateStyle.visibility !== 'hidden' &&
        Number.parseFloat(candidateStyle.opacity || '1') > 0 &&
        candidateStyle.pointerEvents !== 'none' &&
        candidateRect.width > 0 && candidateRect.height > 0;
    };
    const rectInViewport = (candidateRect) => candidateRect.bottom > 0 && candidateRect.right > 0 &&
      candidateRect.top < innerHeight && candidateRect.left < innerWidth;
    // Smooth-scroll runtimes keep animating after scrollTo returns; sample
    // scrollY until it stops so the restored rect is read on a settled page.
    const settle = async () => {
      const settleStartedAt = performance.now();
      let lastScrollY = window.scrollY;
      let stableScrollSamples = 0;
      while (stableScrollSamples < 4 &&
          performance.now() - settleStartedAt < 3000) {
        await new Promise((resolve) => setTimeout(resolve, 50));
        if (Math.abs(window.scrollY - lastScrollY) < 0.5) {
          stableScrollSamples += 1;
        } else {
          stableScrollSamples = 0;
        }
        lastScrollY = window.scrollY;
      }
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)));
    };
    const findVisibleMatch = async (allowScrollIntoView) => {
      let found = matches.find((candidate) => {
        const candidateRect = candidate.getBoundingClientRect();
        return renderedForAction(candidate) && rectInViewport(candidateRect);
      });
      if (found || !allowScrollIntoView) return found || null;
      for (const candidate of matches) {
        if (!renderedForAction(candidate)) continue;
        candidate.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        await settle();
        const candidateRect = candidate.getBoundingClientRect();
        if (renderedForAction(candidate) && rectInViewport(candidateRect)) {
          found = candidate;
          break;
        }
      }
      return found || null;
    };
    let resolvedMatchIndex = matchIndex;
    let fallbackReason = null;
    let probeIndex = null;
    el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    await settle();
    let rect = el.getBoundingClientRect();
    let visible = renderedForAction(el) && rectInViewport(rect);
    if (!visible) {
      // The saved match can be a duplicate that this run's DOM order or
      // dynamic mount left offscreen. Re-select a visible sibling match
      // rather than reporting the recorded index as unmeasurable.
      fallbackReason = 'saved-match-not-visible';
      for (const candidate of matches) {
        if (!renderedForAction(candidate)) continue;
        candidate.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        await settle();
        const candidateRect = candidate.getBoundingClientRect();
        if (renderedForAction(candidate) && rectInViewport(candidateRect)) {
          el = candidate;
          rect = candidateRect;
          resolvedMatchIndex = matches.indexOf(candidate);
          visible = true;
          break;
        }
      }
    }
    if (!visible) {
      // Dynamic nav re-hide can make the recorded scroll position no longer
      // reveal the target at all. Re-probe bounded page positions.
      const maxScroll = Math.max(
        0,
        document.documentElement.scrollHeight - innerHeight,
        document.body ? document.body.scrollHeight - innerHeight : 0
      );
      const rawProbePositions = [
        savedScrollY,
        window.scrollY,
        0,
        innerHeight * 0.4,
        innerHeight * 0.8,
        innerHeight * 1.2,
        maxScroll * 0.25,
        maxScroll * 0.5,
        maxScroll * 0.75,
        maxScroll
      ];
      const __uiCloneRestoreProbeScrollPositions = [];
      const restoreProbeMarker = 'restore-scroll-probe-visible-match';
      for (const raw of rawProbePositions) {
        const y = Math.max(0, Math.min(maxScroll, Math.round(Number(raw) || 0)));
        if (!__uiCloneRestoreProbeScrollPositions.includes(y)) {
          __uiCloneRestoreProbeScrollPositions.push(y);
        }
      }
      for (let index = 0; index < __uiCloneRestoreProbeScrollPositions.length; index += 1) {
        const y = __uiCloneRestoreProbeScrollPositions[index];
        window.scrollTo(0, y);
        window.dispatchEvent(new Event('scroll'));
        await settle();
        const found = await findVisibleMatch(false);
        if (found) {
          el = found;
          rect = found.getBoundingClientRect();
          resolvedMatchIndex = matches.indexOf(found);
          fallbackReason = restoreProbeMarker;
          probeIndex = index;
          visible = true;
          break;
        }
      }
    }
    const renderedForMeasurement = (candidate) => {
      if (!candidate) return false;
      const measurementStyle = getComputedStyle(candidate);
      const measurementRect = candidate.getBoundingClientRect();
      return measurementStyle.display !== 'none' &&
        measurementStyle.visibility !== 'hidden' &&
        Number.parseFloat(measurementStyle.opacity || '1') > 0 &&
        measurementRect.width > 0 && measurementRect.height > 0 &&
        measurementRect.bottom > 0 && measurementRect.right > 0 &&
        measurementRect.top < innerHeight && measurementRect.left < innerWidth;
    };
    let measurementEl = measureSelector === actionSelector
      ? el
      : measurementMatches[measurementMatchIndex];
    if (
      measureSelector !== actionSelector &&
      (!measurementRelated(el, measurementEl) || !renderedForMeasurement(measurementEl))
    ) {
      measurementEl = measurementMatches.find((candidate) =>
        measurementRelated(el, candidate) && renderedForMeasurement(candidate)
      ) || null;
    }
    const measurementRect = measurementEl ? measurementEl.getBoundingClientRect() : null;
    return JSON.stringify({
      found: visible && Boolean(measurementEl) && renderedForMeasurement(measurementEl),
      selector: actionSelector,
      matchIndex: resolvedMatchIndex,
      matchCount: matches.length,
      fallbackReason,
      scrollProbeIndex: probeIndex,
      measurementSelector: measureSelector,
      measurementMatchIndex: measurementEl ? measurementMatches.indexOf(measurementEl) : -1,
      measurementMatchCount: measurementMatches.length,
      selection: previousTargetPayload.selection || null,
      scrollState: {
        scrollX: window.scrollX,
        scrollY: window.scrollY,
        maxScrollY: maxScrollY(),
        progressY: maxScrollY() > 0 ? window.scrollY / maxScrollY() : 0
      },
      transition: measurementEl ? transitionContract(measurementEl) : null,
      state: {
        phase: 'idle',
        watchedStyle: measurementEl ? watchedStyle(measurementEl) : {},
        ancestorClassPath: measurementEl ? classPath(measurementEl) : []
      },
      actionRect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      rect: measurementRect
        ? { x: measurementRect.x, y: measurementRect.y, width: measurementRect.width, height: measurementRect.height }
        : null
    });
  })()" > "$target_rect" 2> "$target_rect.stderr"
  if ! target_center_from_rect "$target_rect" "$VIEW_W" "$VIEW_H" >/dev/null; then
    echo "UNMEASURABLE: captured hover target is no longer resolvable"
    return 2
  fi
}

hover_visible_target() {
  local session="$1"
  local selector="$2"
  local measure_selector="$3"
  local target_rect="${4:-}"
  local receipt="${5:-}"
  local center target_x target_y selector_json measure_selector_json match_index measurement_match_index
  if [ -z "$target_rect" ]; then
    agent-browser --session "$session" hover "$selector" 2>&1 | head -1
    return
  fi
  if ! center=$(target_center_from_rect "$target_rect" "$VIEW_W" "$VIEW_H"); then
    echo "UNMEASURABLE: captured hover target is no longer resolvable"
    return 2
  fi
  IFS=$'\t' read -r target_x target_y <<< "$center"
  selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$selector")
  measure_selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$measure_selector")
  if ! read -r match_index measurement_match_index < <(python3 - "$target_rect" <<'PY'
import json
import sys

value = json.loads(open(sys.argv[1], encoding="utf-8").read().strip())
while isinstance(value, str):
    value = json.loads(value)
match_index = value.get("matchIndex")
if not isinstance(match_index, int) or isinstance(match_index, bool) or match_index < 0:
    raise SystemExit(1)
measurement_match_index = value.get("measurementMatchIndex")
if not isinstance(measurement_match_index, int) or isinstance(measurement_match_index, bool):
    measurement_match_index = -1
print(match_index, measurement_match_index)
PY
  ); then
    echo "UNMEASURABLE: hover target match index is unavailable"
    return 2
  fi
  if [ -n "$receipt" ]; then
    agent-browser --session "$session" eval "(() => {
$(hover_state_snapshot_js)
$(hover_timing_probe_js)
      const selector = $selector_json;
      const measureSelector = $measure_selector_json || selector;
      const matchIndex = $match_index;
      const measurementMatchIndex = $measurement_match_index;
      const matches = Array.from(document.querySelectorAll(selector));
      const measurementMatches = Array.from(document.querySelectorAll(measureSelector));
      const el = matches[matchIndex];
      if (!el) return 'missing-target';
      const renderedMeasurement = (candidate) => {
        if (!candidate) return false;
        const style = getComputedStyle(candidate);
        const rect = candidate.getBoundingClientRect();
        return style.display !== 'none' &&
          style.visibility !== 'hidden' &&
          Number.parseFloat(style.opacity || '1') > 0 &&
          rect.width > 0 && rect.height > 0;
      };
      const resolveMeasurementEl = (actionEl) => {
        if (measureSelector === selector) return actionEl;
        const indexed = measurementMatches[measurementMatchIndex];
        if (measurementRelated(actionEl, indexed) && renderedMeasurement(indexed)) {
          return indexed;
        }
        return measurementMatches.find((candidate) =>
          measurementRelated(actionEl, candidate) && renderedMeasurement(candidate)
        ) || null;
      };
      const measurementEl = resolveMeasurementEl(el);
      if (!measurementEl) return 'missing-measurement-target';
      const key = hoverProofKey(selector, matchIndex);
      const proof = {
        schemaVersion: 1,
        selector,
        matchIndex,
        matchCount: matches.length,
        measurementSelector: measureSelector,
        measurementMatchIndex: measurementMatches.indexOf(measurementEl),
        measurementMatchCount: measurementMatches.length,
        armedAt: performance.now(),
        moveAt: null,
        firstPointerEvent: null,
        firstMutation: null,
        firstCommitRaf: null,
        firstHoverRaf: null,
        stableAt: null,
        stableHoverRafCount: 0,
        initial: hoverSnapshot(el, measurementEl),
        commit: null,
        mutation: null,
        final: null,
        changedStyleKeys: [],
        pointerObserved: false,
        mutationObserved: false,
        rafObserved: false,
        maxActiveAnimationCount: activeAnimationCount(measurementEl),
        classMutations: [],
        done: false
      };
      const markPointer = () => {
        if (proof.firstPointerEvent === null) {
          proof.firstPointerEvent = performance.now();
          proof.pointerObserved = true;
        }
      };
      el.addEventListener('pointerover', markPointer, { once: true, capture: true });
      el.addEventListener('pointerenter', markPointer, { once: true, capture: true });
      el.addEventListener('mouseenter', markPointer, { once: true, capture: true });
      const observer = new MutationObserver((records) => {
        if (proof.firstPointerEvent === null) return;
        if (records.some((record) => record.type === 'attributes' && record.attributeName === 'class')) {
          proof.classMutations.push({
            time: performance.now(),
            ancestorClassPath: classPath(measurementEl)
          });
        }
      });
      const observedNodes = new Set([
        ...classPathElements(el),
        ...classPathElements(measurementEl)
      ]);
      for (const node of observedNodes) {
        observer.observe(node, { attributes: true, attributeFilter: ['class'] });
      }
      proof.observer = observer;
      window.__uiCloneHoverTimingProofs[key] = proof;
      const stableSignature = (snapshot) => JSON.stringify({
        watchedStyle: snapshot.watchedStyle,
        ancestorClassPath: snapshot.ancestorClassPath,
        hovered: snapshot.hovered
      });
      const sampleSnapshot = (snapshot) => ({
        watchedStyle: snapshot.watchedStyle,
        ancestorClassPath: snapshot.ancestorClassPath,
        hovered: snapshot.hovered
      });
      const finalize = (samples) => {
        if (!samples.length) {
          samples.push({ time: performance.now(), snapshot: hoverSnapshot(el, measurementEl) });
        }
        const finalSample = samples[samples.length - 1];
        proof.final = sampleSnapshot(finalSample.snapshot);
        const finalSignature = stableSignature(finalSample.snapshot);
        let suffixStart = samples.length - 1;
        while (
          suffixStart > 0 &&
          stableSignature(samples[suffixStart - 1].snapshot) === finalSignature
        ) {
          suffixStart -= 1;
        }
        proof.stableHoverRafCount = samples.length - suffixStart;
        const commitSample = samples[suffixStart];
        proof.firstCommitRaf = commitSample.time;
        proof.commit = sampleSnapshot(commitSample.snapshot);
        if (proof.stableHoverRafCount >= 2) proof.stableAt = samples[suffixStart + 1].time;
        const relevantMutation = (proof.classMutations || []).find((mutation) =>
          mutation.time >= (proof.firstPointerEvent || 0) &&
          mutation.time <= proof.firstCommitRaf &&
          JSON.stringify(mutation.ancestorClassPath) === JSON.stringify(proof.final.ancestorClassPath)
        );
        if (relevantMutation) {
          proof.firstMutation = relevantMutation.time;
          proof.mutation = relevantMutation;
          proof.mutationObserved = true;
        }
        proof.changedStyleKeys = changedKeys(proof.initial, proof.final);
        proof.observer.disconnect();
        delete proof.observer;
        delete proof.classMutations;
        proof.done = true;
      };
      (async () => {
        const samples = [];
        while (proof.moveAt === null && performance.now() - proof.armedAt < 1000) {
          await new Promise((resolve) => requestAnimationFrame(resolve));
        }
        const pointerWaitStart = proof.moveAt || performance.now();
        while (proof.firstPointerEvent === null && performance.now() - pointerWaitStart < 1000) {
          await new Promise((resolve) => requestAnimationFrame(resolve));
        }
        const startAt = proof.firstPointerEvent || proof.moveAt || performance.now();
        const timeoutAt = startAt + 250;
        while (performance.now() <= timeoutAt) {
          await new Promise((resolve) => requestAnimationFrame(resolve));
          const sampledAt = performance.now();
          const snapshot = hoverSnapshot(el, measurementEl);
          proof.rafObserved = true;
          proof.maxActiveAnimationCount = Math.max(
            proof.maxActiveAnimationCount || 0,
            snapshot.activeAnimationCount
          );
          if (snapshot.hovered && proof.firstHoverRaf === null) proof.firstHoverRaf = sampledAt;
          samples.push({ time: sampledAt, snapshot });
        }
        finalize(samples);
      })();
      return 'armed';
    })()" >/dev/null 2>&1 || true
    agent-browser --session "$session" eval "(() => {
$(hover_timing_probe_js)
      const proof = window.__uiCloneHoverTimingProofs[hoverProofKey($selector_json, $match_index)];
      if (proof) proof.moveAt = performance.now();
      return 'move-marked';
    })()" >/dev/null 2>&1 || true
  fi
  agent-browser --session "$session" mouse move "$target_x" "$target_y" 2>&1 | head -1
  [ -n "$receipt" ] || return 0
  agent-browser --session "$session" eval "(async () => {
$(hover_state_snapshot_js)
$(hover_timing_probe_js)
    await new Promise((resolve) =>
      requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const selector = $selector_json;
    const measureSelector = $measure_selector_json || selector;
    const matches = Array.from(document.querySelectorAll(selector));
    const measurementMatches = Array.from(document.querySelectorAll(measureSelector));
    const matchIndex = $match_index;
    const measurementMatchIndex = $measurement_match_index;
    const el = matches[matchIndex];
    if (!el) {
      return JSON.stringify({
        found: false,
        selector,
        matchIndex,
        matchCount: matches.length
      });
    }
    const renderedMeasurement = (candidate) => {
      if (!candidate) return false;
      const style = getComputedStyle(candidate);
      const rect = candidate.getBoundingClientRect();
      return style.display !== 'none' &&
        style.visibility !== 'hidden' &&
        Number.parseFloat(style.opacity || '1') > 0 &&
        rect.width > 0 && rect.height > 0;
    };
    const resolveMeasurementEl = (actionEl) => {
      if (measureSelector === selector) return actionEl;
      const indexed = measurementMatches[measurementMatchIndex];
      if (measurementRelated(actionEl, indexed) && renderedMeasurement(indexed)) {
        return indexed;
      }
      return measurementMatches.find((candidate) =>
        measurementRelated(actionEl, candidate) && renderedMeasurement(candidate)
      ) || null;
    };
    const measurementEl = resolveMeasurementEl(el);
    const actionRect = el.getBoundingClientRect();
    const rect = measurementEl ? measurementEl.getBoundingClientRect() : null;
    const x = Math.min(Math.max(actionRect.left + actionRect.width / 2, 0), innerWidth - 1);
    const y = Math.min(Math.max(actionRect.top + actionRect.height / 2, 0), innerHeight - 1);
    const hit = document.elementFromPoint(x, y);
    const proofKey = hoverProofKey(selector, matchIndex);
    const proof = window.__uiCloneHoverTimingProofs
      ? window.__uiCloneHoverTimingProofs[proofKey]
      : null;
    if (proof) {
      const deadline = performance.now() + 2000;
      while (!proof.done && performance.now() <= deadline) {
        await new Promise((resolve) => requestAnimationFrame(resolve));
      }
    }
    return JSON.stringify({
      found: Boolean(measurementEl),
      selector,
      matchIndex,
      matchCount: matches.length,
      measurementSelector: measureSelector,
      measurementMatchIndex: measurementEl ? measurementMatches.indexOf(measurementEl) : -1,
      measurementMatchCount: measurementMatches.length,
      hovered: el.matches(':hover'),
      pointerReachable: Boolean(hit && (hit === el || el.contains(hit))),
      state: {
        phase: 'hover',
        watchedStyle: measurementEl ? watchedStyle(measurementEl) : {},
        ancestorClassPath: measurementEl ? classPath(measurementEl) : []
      },
      transition: measurementEl ? transitionContract(measurementEl) : null,
      hoverProof: proof || null,
      actionRect: { x: actionRect.x, y: actionRect.y, width: actionRect.width, height: actionRect.height },
      rect: rect ? { x: rect.x, y: rect.y, width: rect.width, height: rect.height } : null
    });
  })()" > "$receipt" 2> "$receipt.stderr"
  if [ ! -f "$HOVER_ACTION_RECEIPT_HELPER" ] \
    || ! python3 "$HOVER_ACTION_RECEIPT_HELPER" "$receipt"; then
    echo "UNMEASURABLE: real pointer did not verify the intended hover target"
    return 2
  fi
  return 0
}

prepare_target_roi_filters() {
  [ -n "$TARGET_ROI_SELECTOR" ] || return 0
  if [ ! -f "$ROI_HELPER" ]; then
    echo -e "${RED}UNMEASURABLE: target ROI helper missing at $ROI_HELPER${NC}"
    return 1
  fi
  local filters
  if ! filters=$(python3 "$ROI_HELPER" plan \
      "$TARGET_ROI_REF_RAW" "$TARGET_ROI_IMPL_RAW" \
      "$VIEW_W" "$VIEW_H" "$TARGET_ROI_PADDING" \
      "$TARGET_ROI_SELECTOR" "$TARGET_ROI_PLAN"); then
    echo -e "${RED}UNMEASURABLE: selector target ROI could not be resolved on both sides${NC}"
    return 1
  fi
  IFS=$'\t' read -r TARGET_ROI_REF_FILTER TARGET_ROI_IMPL_FILTER <<< "$filters"
  if [ -z "$TARGET_ROI_REF_FILTER" ] || [ -z "$TARGET_ROI_IMPL_FILTER" ]; then
    echo -e "${RED}UNMEASURABLE: selector target ROI filters are incomplete${NC}"
    return 1
  fi
  echo "  Target ROI: $TARGET_ROI_SELECTOR"
  if [ "$TARGET_MEASURE_SELECTOR" != "$TARGET_ROI_SELECTOR" ]; then
    echo "  Measured over: $TARGET_MEASURE_SELECTOR (VIDEO_COMPARE_AFFECTED_SELECTOR)"
  fi
  echo "    ref:  $TARGET_ROI_REF_FILTER"
  echo "    impl: $TARGET_ROI_IMPL_FILTER"
  return 0
}

# ── Helper: perform action ──
perform_action() {
  local session="$1"
  local action="$2"
  local target_rect="${3:-}"
  local action_receipt="${4:-}"
  local action_onset_file="${5:-}"

  if [[ "$action" == "splash" ]]; then
    # Splash: just wait — the recording captures page load
    sleep "$RECORD_DURATION"
  elif [[ "$action" == click:* ]]; then
    local selector="${action#click:}"
    local selector_json match_index click_receipt receipt_is_temporary click_center click_x click_y click_phase
    selector_json=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$selector")
    restore_visible_target_rect "$session" "$selector" "$TARGET_MEASURE_SELECTOR" "$target_rect" || return 2
    # Pointer-gesture handlers (Framer/motion onTap, pointerdown listeners) ignore
    # a synthetic DOM click. Require the same target before and after moving.
    click_x=-1; click_y=-1
    if [ -n "$target_rect" ] && click_center=$(target_center_from_rect "$target_rect" "$VIEW_W" "$VIEW_H"); then
      IFS=$'\t' read -r click_x click_y <<< "$click_center"
    fi
    if ! match_index=$(python3 - "$target_rect" <<'PY'
import json
import sys

try:
    payload = json.load(open(sys.argv[1], encoding="utf-8"))
    value = payload
    for _ in range(4):
        if isinstance(value, dict) and isinstance(value.get("data"), dict) and "result" in value["data"]:
            value = value["data"]["result"]
        elif isinstance(value, str):
            value = json.loads(value)
        else:
            break
    index = value.get("matchIndex") if isinstance(value, dict) else None
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("invalid matchIndex")
    print(index)
except (OSError, ValueError, TypeError, json.JSONDecodeError):
    raise SystemExit(2)
PY
    ); then
      echo "UNMEASURABLE: click target match index is unavailable"
      return 2
    fi
    sleep "$PRE_ACTION_WAIT"
    capture_action_onset "$session" "$action_onset_file" || return 2
    click_receipt="$action_receipt"
    receipt_is_temporary=0
    if [ -z "$click_receipt" ]; then
      click_receipt=$(mktemp "${TMPDIR:-/tmp}/ui-clone-click-action.XXXXXX")
      receipt_is_temporary=1
    fi
    for click_phase in before-move after-move; do
      if [ "$click_phase" = after-move ] && ! agent-browser --session "$session" mouse move "$click_x" "$click_y" >/dev/null 2>&1; then
        echo "UNMEASURABLE: pointer click dispatch failed"
        [ "$receipt_is_temporary" = "0" ] || rm -f "$click_receipt" "$click_receipt.stderr"
        return 2
      fi
      if ! agent-browser --session "$session" eval "(() => {
        const selector = $selector_json;
        const matchIndex = $match_index;
        try {
          const matches = Array.from(document.querySelectorAll(selector));
          const el = matches[matchIndex];
          if (!el) {
            return JSON.stringify({ found: false, clicked: false, selector, matchIndex, matchCount: matches.length });
          }
          const pointX = $click_x;
          const pointY = $click_y;
          const hit = pointX >= 0 && pointY >= 0 ? document.elementFromPoint(pointX, pointY) : null;
          const sameTarget = '$click_phase' === 'before-move' || window.__uiCloneVideoClickTarget === el;
          if ('$click_phase' === 'before-move') window.__uiCloneVideoClickTarget = el;
          const pointerHit = sameTarget && el.isConnected && !!hit && (hit === el || el.contains(hit));
          return JSON.stringify({
            found: true,
            clicked: false,
            dispatch: null,
            pointerHit,
            phase: '$click_phase',
            pointX,
            pointY,
            selector,
            matchIndex,
            matchCount: matches.length,
            connected: el.isConnected
          });
        } catch (error) {
          return JSON.stringify({
            found: false,
            clicked: false,
            selector,
            matchIndex,
            error: String(error && (error.stack || error.message) || error)
          });
        }
      })()" > "$click_receipt" 2> "$click_receipt.stderr"; then
        echo "UNMEASURABLE: click action evaluation failed"
        [ "$receipt_is_temporary" = "0" ] || rm -f "$click_receipt" "$click_receipt.stderr"
        return 2
      fi
      if ! python3 - "$click_receipt" "$selector" "$match_index" "$click_phase" <<'PY'
import json
import sys

value = None
try:
    value = json.load(open(sys.argv[1], encoding="utf-8"))
    for _ in range(4):
        if isinstance(value, dict) and isinstance(value.get("data"), dict) and "result" in value["data"]:
            value = value["data"]["result"]
        elif isinstance(value, dict) and "result" in value:
            value = value["result"]
        elif isinstance(value, str):
            value = json.loads(value)
        else:
            break
    valid = (
        isinstance(value, dict)
        and value.get("found") is True
        and value.get("clicked") is False
        and value.get("pointerHit") is True
        and value.get("selector") == sys.argv[2]
        and value.get("matchIndex") == int(sys.argv[3])
        and isinstance(value.get("matchCount"), int)
        and value["matchCount"] > int(sys.argv[3])
    )
except (OSError, ValueError, TypeError, json.JSONDecodeError):
    valid = False
if not valid:
    if isinstance(value, dict) and value.get("found") is True and value.get("pointerHit") is False:
        print(f"UNMEASURABLE: click target is occluded or changed during {sys.argv[4]}")
    else:
        print("UNMEASURABLE: click action did not verify the intended target")
    raise SystemExit(2)
PY
      then
        [ "$receipt_is_temporary" = "0" ] || rm -f "$click_receipt" "$click_receipt.stderr"
        return 2
      fi
    done
    if ! { agent-browser --session "$session" mouse down left >/dev/null 2>&1 \
      && agent-browser --session "$session" mouse up left >/dev/null 2>&1; }; then
      agent-browser --session "$session" mouse up left >/dev/null 2>&1 || true
      echo "UNMEASURABLE: pointer click dispatch failed"
      [ "$receipt_is_temporary" = "0" ] || rm -f "$click_receipt" "$click_receipt.stderr"
      return 2
    fi
    if ! python3 - "$click_receipt" <<'PY'
import json
import sys

path = sys.argv[1]
value = json.load(open(path, encoding="utf-8"))
for _ in range(4):
    if isinstance(value, dict) and isinstance(value.get("data"), dict) and "result" in value["data"]:
        value = value["data"]["result"]
    elif isinstance(value, dict) and "result" in value:
        value = value["result"]
    elif isinstance(value, str):
        value = json.loads(value)
    else:
        break
value.update(clicked=True, dispatch="pointer")
with open(path, "w", encoding="utf-8") as handle:
    json.dump(value, handle)
PY
    then
      echo "UNMEASURABLE: cannot write pointer click receipt"
      [ "$receipt_is_temporary" = "0" ] || rm -f "$click_receipt" "$click_receipt.stderr"
      return 2
    fi
    [ "$receipt_is_temporary" = "0" ] || rm -f "$click_receipt" "$click_receipt.stderr"
    sleep "$RECORD_DURATION"
  elif [[ "$action" == hover:* ]]; then
    # Hover motion arc. Moves agent-browser's real pointer to the same visible
    # match used for ROI capture so `:hover` fires on the measured element.
    # PRE_ACTION_WAIT lets the page settle before hover so the baseline frames
    # are clean; RECORD_DURATION after hover captures the full entry transition.
    # We don't un-hover — entry-arc coverage is the primary value here; exit is
    # symmetric in most designs and adding move-away would double the per-target
    # time budget without proportional bug coverage.
    local selector="${action#hover:}"
    restore_visible_target_rect "$session" "$selector" "$TARGET_MEASURE_SELECTOR" "$target_rect" || return 2
    sleep "$PRE_ACTION_WAIT"
    capture_action_onset "$session" "$action_onset_file" || return 2
    hover_visible_target \
      "$session" "$selector" "$TARGET_MEASURE_SELECTOR" "$target_rect" "$action_receipt" || return 2
    sleep "$RECORD_DURATION"
  elif [[ "$action" == hover-and-out:* ]]; then
    # Hover entry + exit arc. Captures the case where the exit transition is
    # NOT symmetric with entry (different easing on close, hover-delay,
    # group-hover chain unwind, scaleY-then-translate panel collapses).
    # Symmetric designs are the common case — entry-only `hover:` is cheaper
    # and the default for hover-state-compare.sh; this mode is opt-in for
    # asymmetric designs (Webflow IX2 "On Mouse Leave" handlers, custom
    # cubic-bezier on exit, etc.) where the entry-only sweep would miss real
    # divergence. Total recording length is 2 × RECORD_DURATION.
    #
    # Mouse-move target (0,0) is chosen because (a) it is always inside the
    # viewport (so the cursor doesn't land outside the captured frame and
    # leave :hover stuck on the previous target via Chrome's "last hover
    # under cursor" behavior), and (b) it is at the top-left corner of the
    # page where the typical hover target is unlikely to overlap a
    # second-level element. Pages with full-bleed top-left elements (sticky
    # header, hero menu) can override via the MOUSE_AWAY_X / MOUSE_AWAY_Y
    # env vars.
    local selector="${action#hover-and-out:}"
    local away_x="${MOUSE_AWAY_X:-0}"
    local away_y="${MOUSE_AWAY_Y:-0}"
    restore_visible_target_rect "$session" "$selector" "$TARGET_MEASURE_SELECTOR" "$target_rect" || return 2
    sleep "$PRE_ACTION_WAIT"
    capture_action_onset "$session" "$action_onset_file" || return 2
    hover_visible_target \
      "$session" "$selector" "$TARGET_MEASURE_SELECTOR" "$target_rect" "$action_receipt" || return 2
    sleep "$RECORD_DURATION"
    agent-browser --session "$session" mouse move "$away_x" "$away_y" 2>&1 | head -1
    sleep "$RECORD_DURATION"
  elif [[ "$action" == scroll-input:* ]]; then
    capture_action_onset "$session" "$action_onset_file" || return 2
    local side_dir side
    side_dir=$(dirname "$action_onset_file")
    side=$(basename "$side_dir"); side="${side%-video}"
    python3 "$SCROLL_INPUT_HELPER" run "$OUT_DIR/scroll-input-plan.json" "$session" "$side" "$side_dir" || return 2
  elif [[ -f "$action" ]]; then
    # Custom script
    bash "$action" "$session"
  else
    echo "Unknown action: $action"
    exit 1
  fi
}

parse_record_timing_eval() {
  python3 - "$1" "$2" "$3" <<'PY'
import json
import math
import sys
from pathlib import Path

prefix, phase, cli_exit = sys.argv[1:]
receipt = {"phase": phase, "cliExitCode": int(cli_exit), "parseStatus": "invalid"}
try:
    if int(cli_exit) != 0:
        raise ValueError("agent-browser eval failed")
    value = json.loads(Path(prefix + ".stdout").read_text())
    for _ in range(6):
        if isinstance(value, dict) and value.get("success") is False:
            raise ValueError("agent-browser reported an unsuccessful eval")
        if isinstance(value, dict) and "data" in value:
            value = value["data"]
        elif isinstance(value, dict) and "result" in value:
            value = value["result"]
        elif isinstance(value, str):
            try:
                value = json.loads(value)
            except (ValueError, TypeError):
                break
        else:
            break
    if phase == "record-epoch":
        if not isinstance(value, dict):
            raise ValueError("epoch response lacked its clock receipt")
        for key in ("performanceMs", "wallMs"):
            clock = value.get(key)
            if isinstance(clock, bool) or not isinstance(clock, (int, float)) or not math.isfinite(clock) or clock < 0:
                raise ValueError("epoch clock is missing or invalid: " + key)
        if value["wallMs"] <= 0:
            raise ValueError("wall epoch must be positive")
    else:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError("action onset must be finite and positive")
    receipt.update(parseStatus="valid", value=value)
except (ValueError, TypeError, OSError) as error:
    receipt["error"] = str(error)
Path(prefix + ".receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
if receipt["parseStatus"] != "valid":
    sys.exit(2)
if phase == "action-onset":
    print(format(receipt["value"], ".6f"))
PY
}

# `record start` opens a fresh browser context, which reloads the page. A
# gated intro (boot cover, scroll lock) therefore restarts inside the
# recording; hover/click targets are hidden until it settles. Callers pass the
# measured settle as UI_CLONE_INTRO_SETTLE_MS (clamped to 15s); the working
# video is trimmed to the action onset, so the wait adds no compared frames.
wait_post_record_settle() {
  local session="$1" ms="${UI_CLONE_INTRO_SETTLE_MS:-0}"
  case "$ms" in
    '' | *[!0-9]*) ms=0 ;;
  esac
  if [ "$ms" -gt 15000 ]; then ms=15000; fi
  if [ "$ms" -gt 0 ]; then
    echo "  ▸ post-record intro settle ${ms}ms"
    agent-browser --session "$session" wait "$ms" >/dev/null 2>&1 || true
  fi
}

start_record_epoch() {
  local session="$1"
  local prefix="$2/record-epoch" cli_exit=0
  agent-browser --session "$session" eval \
    '(() => {
      window.__uiCloneVmcRecordEpoch = performance.now();
      window.__uiCloneVmcRecordEpochWallMs = Date.now();
      return {performanceMs: window.__uiCloneVmcRecordEpoch,
        wallMs: window.__uiCloneVmcRecordEpochWallMs};
    })()' \
    >"$prefix.stdout" 2>"$prefix.stderr" || cli_exit=$?
  printf '%s\n' "$cli_exit" > "$prefix.exit-code.txt"
  if ! parse_record_timing_eval "$prefix" record-epoch "$cli_exit"; then
    echo "UNMEASURABLE: recorder epoch initialization failed (see $prefix.receipt.json)"
    return 2
  fi
}

open_session_or_unmeasurable() {
  local session="$1"
  local url="$2"
  # A slow reference whose `load` outlasts agent-browser's fixed ~25s navigation
  # wait fails `open` with the document already committed; ab_open_recover
  # continues on a committed document, retries once otherwise, and records it.
  if ! ab_open_recover "$session" "$url"; then
    echo -e "${RED}UNMEASURABLE: browser navigation failed for selector recording${NC}"
    return 2
  fi
}

capture_action_onset() {
  local session="$1"
  local out="${2:-}"
  local raw prefix cli_exit=0
  [ -n "$out" ] || return 0
  prefix="$(dirname "$out")/action-onset"
  rm -f "$out"
  agent-browser --session "$session" eval \
    '(() => {
      const epoch = Number(window.__uiCloneVmcRecordEpoch);
      const wallEpoch = Number(window.__uiCloneVmcRecordEpochWallMs);
      const perfRelative = Number.isFinite(epoch)
        ? (performance.now() - epoch) / 1000
        : NaN;
      const wallRelative = Number.isFinite(wallEpoch)
        ? (Date.now() - wallEpoch) / 1000
        : NaN;
      if (Number.isFinite(perfRelative) && perfRelative > 0) {
        if (
          Number.isFinite(wallRelative) && wallRelative > 0 &&
          perfRelative > wallRelative + 1
        ) {
          return wallRelative.toFixed(6);
        }
        return perfRelative.toFixed(6);
      }
      if (Number.isFinite(wallRelative) && wallRelative > 0) {
        return wallRelative.toFixed(6);
      }
      return "";
    })()' \
    >"$prefix.stdout" 2>"$prefix.stderr" || cli_exit=$?
  printf '%s\n' "$cli_exit" > "$prefix.exit-code.txt"
  if ! raw=$(parse_record_timing_eval "$prefix" action-onset "$cli_exit"); then
    echo "UNMEASURABLE: recorded action onset timestamp is unavailable (see $prefix.receipt.json)"
    return 2
  fi
  printf '%s\n' "$raw" > "$out"
}

# ── Time-coupled media freeze ──
# Autoplaying <video> frames dominate frame-aligned SSIM: a hover target
# overlaying the hero video read flat 0.84 across all 534 frames (backdrop
# frame PHASE, not the hover arc) and scroll/splash modes compared different
# playback phases between the live-network ref and localhost impl. Freeze
# every video identically on BOTH sessions before recording: stub play() at
# the prototype (the ref bundle AND impl controllers re-kick play() on
# scroll — a one-shot pause un-freezes mid-recording), then pause at frame 0.
# Presence/playback/loop fidelity stays enforced elsewhere (video-play-proof,
# runtime-frame-proof, required-media-coverage, transition-fires video kind);
# this removes only frame phase from the VISUAL comparison — a missing or
# wrong video still diffs at its first frame.
# Codex review: do NOT mutate autoplay/loop attributes (loop semantics have
# no other verifying gate — flipping them here could hide a one-sided loop
# defect); only pause at frame 0. Captured attributes go to a sidecar so
# attribute fidelity stays auditable, and the frozen visual verdict remains
# composed with the LIVE media proofs at the post-implement gate (the same
# required-check set always contains video-play-proof / runtime-frame-proof /
# required-media-coverage / transition-fires video kind).
# Two freeze variants:
# - steady-state (hover/scroll): KICK playback first and wait for each video
#   to actually start (or 3s timeout) so play-coupled UI — poster/thumbnail
#   crossfades — reaches the SAME steady state on both sides (localhost
#   videos have played by freeze time, live-network ones may not have:
#   freezing immediately left the poster visible on one side only and made
#   the diff WORSE than the phase noise it removed). Then stub play() at the
#   prototype (site JS re-kicks play() on scroll) and pin every video at
#   frame 0. A video that gets its source later starts through its autoplay
#   attribute, not play(), so a capture listener pins it when it starts.
# - immediate (splash): recording is already running and the splash overlay
#   owns the early frames; pin without kicking (a kick mid-splash would
#   record a play->pause flash at side-dependent times). The repeated
#   re-pause sweeps catch videos that start during the splash.
FREEZE_STEADY_JS="(async () => { const vids = Array.from(document.querySelectorAll('video')); await Promise.all(vids.map((v) => new Promise((res) => { if (v.currentTime > 0 || v.ended) return res(1); const t = setTimeout(res, 3000); v.addEventListener('playing', () => { clearTimeout(t); res(1); }, { once: true }); try { const p = v.play(); if (p && p.catch) p.catch(() => {}); } catch (_) {} }))); try { HTMLMediaElement.prototype.play = function () { return Promise.resolve(); }; } catch (_) {} const attrs = vids.map((v) => ({ src: (v.currentSrc || v.src || '').split('/').pop(), autoplay: v.autoplay, loop: v.loop, muted: v.muted, playsInline: v.playsInline })); const fr = () => { document.querySelectorAll('video').forEach((v) => { try { v.pause(); v.currentTime = 0; } catch (_) {} }); }; document.addEventListener('playing', (e) => { try { e.target.pause(); e.target.currentTime = 0; } catch (_) {} }, true); fr(); setTimeout(fr, 300); setTimeout(fr, 1200); return JSON.stringify(attrs); })()"
FREEZE_IMMEDIATE_JS="(() => { try { HTMLMediaElement.prototype.play = function () { return Promise.resolve(); }; } catch (_) {} const attrs = []; document.querySelectorAll('video').forEach((v) => { attrs.push({ src: (v.currentSrc || v.src || '').split('/').pop(), autoplay: v.autoplay, loop: v.loop, muted: v.muted, playsInline: v.playsInline }); }); const fr = () => { document.querySelectorAll('video').forEach((v) => { try { v.pause(); v.currentTime = 0; } catch (_) {} }); }; fr(); setTimeout(fr, 300); setTimeout(fr, 1200); return JSON.stringify(attrs); })()"

freeze_videos() {
  [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ] || return 0  # Full viewport includes live media/GPU.
  # $1 = session, $2 = sidecar label (ref|impl), $3 = variant (steady|immediate)
  local _js="$FREEZE_STEADY_JS"
  [[ "${3:-steady}" == "immediate" ]] && _js="$FREEZE_IMMEDIATE_JS"
  local _out
  _out=$(agent-browser --session "$1" eval "$_js" 2>/dev/null || true)
  printf '%s\n' "$_out" > "$OUT_DIR/media-freeze-${2}.json" 2>/dev/null || true
}

# ── Splash media mask (distribution redesign fix a) ──
# freeze_videos pins <video> at frame 0, but on some sites the hero <video>
# re-kicks play() after the splash dismisses (autoplay remount defeats the
# one-shot pause), so the post-splash tail is a playing video compared at
# offset timestamps — SSIM noise + bogus change points to the recording end.
# Splash media can itself be the measured transition. Never hide it by default.
# An explicit mask is diagnostic-only: its result cannot certify the splash.
SPLASH_MASK_SELECTORS="${UI_CLONE_VMC_SPLASH_MASK_SELECTORS-}"
_splash_mask_media() {
  local session="$1" side="$2"
  [[ -z "$SPLASH_MASK_SELECTORS" ]] && return 0
  local js receipt
  js="(() => { try { const selector=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$SPLASH_MASK_SELECTORS"); const matches=[...document.querySelectorAll(selector)]; const visible=matches.filter(el=>{const r=el.getBoundingClientRect(),s=getComputedStyle(el);return r.width>0&&r.height>0&&r.right>0&&r.bottom>0&&r.left<innerWidth&&r.top<innerHeight&&s.visibility!=='hidden'&&s.display!=='none';}); let style=document.getElementById('__vmc_media_mask'); if(!style){style=document.createElement('style');style.id='__vmc_media_mask';(document.head||document.documentElement).appendChild(style);} style.textContent=selector+' { visibility: hidden !important; }'; return JSON.stringify({selectors:selector,matchedNow:matches.length,visibleNow:visible.length,futureMatchesPossible:true,verdictScope:'diagnostic-only'}); } catch(e) { return JSON.stringify({error:String(e),verdictScope:'diagnostic-only'}); } })()"
  receipt=$(agent-browser --session "$session" eval "$js" 2>&1) || receipt="mask eval failed: $receipt"
  printf '%s\n' "$receipt" > "$OUT_DIR/splash-mask-${side}.txt"
  printf '%s\n' "$receipt" | head -1
}

_splash_navigation_receipt() {
  local session="$1" side="$2" receipt
  receipt=$(agent-browser --session "$session" eval \
    "(() => { const n=performance.getEntriesByType('navigation')[0]; return JSON.stringify({readyState:document.readyState,nowMs:performance.now(),navigation:n?{type:n.type,domContentLoadedEndMs:n.domContentLoadedEventEnd,loadEventEndMs:n.loadEventEnd,responseEndMs:n.responseEnd}:null,scope:'navigation timing only; recording-frame anchor not established'}); })()" \
    2>&1) || receipt="navigation receipt unavailable: $receipt"
  printf '%s\n' "$receipt" > "$OUT_DIR/splash-navigation-${side}.txt"
}

# ── Canvas hiding for click/hover selector recordings (opt-in) ──
# The same fast-QA technique install_gpu_toggle uses for its DOM layer:
# painting a mask over a canvas erases whatever is drawn on/behind it, so the
# canvas is HIDDEN (visibility:hidden) instead. A live GPU/WebGL canvas
# (especially position:fixed, covering unrelated page regions) is
# non-deterministic across page loads and can dominate an unrelated
# selector's small ROI crop — self-calibration's noise floor cannot always
# absorb it (measured ref-vs-ref SSIM as low as 0.42 on one such target).
# GPU surfaces themselves are verified separately (fast QA's live-context
# and motion checks) — this script never asserts anything about canvas
# content, so hiding it here trades no coverage away.
CANVAS_MASK_SELECTORS="${UI_CLONE_VMC_HIDE_CANVAS_SELECTORS:-canvas}"
_hide_canvas_for_action() {
  [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ] || return 0  # Full viewport includes live media/GPU.
  local session="$1"
  [[ "$UI_CLONE_VMC_HIDE_CANVAS" == "1" ]] || return 0
  [[ -z "$CANVAS_MASK_SELECTORS" ]] && return 0
  local js
  js="(() => { try { var id='__vmc_canvas_mask'; var s=document.getElementById(id); if(!s){ s=document.createElement('style'); s.id=id; (document.head||document.documentElement).appendChild(s); } s.textContent=$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1] + " { visibility: hidden !important; }"))' "$CANVAS_MASK_SELECTORS"); return 'canvas-hidden'; } catch (e) { return 'err:'+e; } })()"
  agent-browser --session "$session" eval "$js" 2>/dev/null | head -1
}

# ── Scroll mode: position-aligned still comparison (no video) ──
# Time-indexed scroll video SSIM is non-discriminative: the sweep quantizes
# into instant scroll steps scheduled per-side with in-page setTimeout, and
# main-thread contention slides step execution by ±1 step independently per
# side — the live reference compared against ITSELF failed 210/324 frames
# (65%). Evidence: e2e closeout tool-gap brief (video-motion-scroll-tool-gap.md).
# Instead both sides screenshot at the same proportional scroll fractions
# after a settle wait and same-named position frames are SSIM-compared —
# identical pages compare identical pixels by construction (ref-vs-ref
# self-test passes structurally; regression-locked by
# tests/test_scroll_position_compare.py).
#
# Spec-declared dynamic masking is shared by scroll-position captures and
# selector-driven hover/click recordings. The latter commonly targets a
# control drawn over a cross-origin video/iframe: pausing local <video> nodes
# cannot freeze the reference iframe, so the changing backdrop would dominate
# the small control ROI even when the control arc itself is exact.
MASK_AREA_CAP_PCT="${VIDEO_COMPARE_MASK_AREA_CAP_PCT:-25}"
mask_dynamic_selectors() {
  [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ] || return 0  # Full viewport includes live media/GPU.
  # $1 = session, $2 = sidecar label (ref|impl)
  local session="$1" label="$2"
  local sels="${VIDEO_COMPARE_DYNAMIC_SELECTORS:-}"
  [[ -z "$sels" ]] && { printf '[]' > "$OUT_DIR/dynamic-mask-${label}.json"; return 0; }
  local js
  js="(() => {
    const cap = ${MASK_AREA_CAP_PCT};
    let protectedTargets = [];
    try {
      const targetSelector = $(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "${TARGET_ROI_SELECTOR:-}");
      if (targetSelector) protectedTargets = Array.from(document.querySelectorAll(targetSelector));
    } catch (_) {}
    const rendered = (el) => {
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      return style.display !== 'none'
        && style.visibility !== 'hidden'
        && Number.parseFloat(style.opacity || '1') > 0
        && rect.width > 0 && rect.height > 0;
    };
    const inViewport = (el) => {
      const rect = el.getBoundingClientRect();
      return rect.bottom > 0 && rect.right > 0
        && rect.top < innerHeight && rect.left < innerWidth;
    };
    // Match capture_target_roi: preserve only the visible target this run will
    // actually drive. Protecting every same-selector control let a distant
    // slideshow keep an unrelated dynamic backdrop alive.
    const intendedTarget = protectedTargets.find((el) => rendered(el) && inViewport(el))
      || protectedTargets.find(rendered)
      || null;
    const pageArea = Math.max(document.documentElement.scrollWidth, window.innerWidth)
      * Math.max(document.documentElement.scrollHeight, window.innerHeight);
    const out = [];
    let maskedPct = 0;
    for (const sel of $(python3 -c 'import json,sys; print(json.dumps(sys.argv[1].split("||")))' "$sels")) {
      let els = [];
      try { els = Array.from(document.querySelectorAll(sel)); } catch (e) { out.push({sel, error: String(e), count: 0, masked: false}); continue; }
      const protectedByTarget = Boolean(
        intendedTarget && els.some((el) => el === intendedTarget || el.contains(intendedTarget))
      );
      let area = 0;
      for (const el of els) { const r = el.getBoundingClientRect(); area += Math.max(0, r.width) * Math.max(0, r.height); }
      const areaPct = pageArea ? (area / pageArea) * 100 : 0;
      // Selector recordings compare a small target-local ROI. When the target
      // is independently preserved, exact spec-declared dynamic regions can
      // all be masked without erasing it, even if unrelated earlier masks
      // consumed the page-wide area budget. Full-page scroll captures keep the
      // strict cumulative cap.
      const withinCap = els.length > 0 && (
        Boolean(intendedTarget) || (maskedPct + areaPct) <= cap
      );
      let hiddenCount = 0;
      let persistentRule = false;
      if (withinCap) {
        if (!protectedByTarget) maskedPct += areaPct;
        if (!protectedByTarget) {
          const style = document.createElement('style');
          style.setAttribute('data-ui-clone-dynamic-mask', sel);
          style.textContent = sel + '{visibility:hidden!important}';
          document.head.appendChild(style);
          persistentRule = true;
          hiddenCount = els.length;
        }
        for (const el of els) {
          if (persistentRule) continue;
          if (!(intendedTarget && (el === intendedTarget || el.contains(intendedTarget)))) {
            el.style.visibility = 'hidden';
            hiddenCount++;
            continue;
          }
          // The dynamic region contains the hover control. Keep the control's
          // ancestor path visible, but hide every sibling branch around it.
          // This freezes a canvas/video backdrop without erasing the target.
          let cursor = intendedTarget;
          while (cursor && cursor !== el) {
            const parent = cursor.parentElement;
            if (!parent) break;
            for (const sibling of parent.children) {
              if (sibling !== cursor && !sibling.contains(intendedTarget)) {
                sibling.style.visibility = 'hidden';
                hiddenCount++;
              }
            }
            cursor = parent;
          }
        }
      }
      const masked = hiddenCount > 0;
      out.push({
        sel,
        count: els.length,
        areaPct: Math.round(areaPct * 10) / 10,
        masked,
        protectedByTarget,
        hiddenCount,
        persistentRule
      });
    }
    return JSON.stringify(out);
  })()"
  local raw
  raw=$(agent-browser --session "$session" eval "$js" 2>/dev/null | tail -1)
  python3 -c '
import json, sys
raw = sys.argv[1]
try:
    value = json.loads(raw)
    if isinstance(value, str):
        value = json.loads(value)
except Exception:
    value = []
print(json.dumps(value))
' "$raw" > "$OUT_DIR/dynamic-mask-${label}.json" 2>/dev/null || printf '[]' > "$OUT_DIR/dynamic-mask-${label}.json"
}

if [[ "$ACTION" == "scroll" ]]; then
  # shellcheck source=lib/position-compare.sh
  _VMC_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  source "$_VMC_SCRIPT_DIR/lib/position-compare.sh"
  SCROLL_SAMPLES="${SCROLL_SAMPLES:-24}"
  SCROLL_SETTLE="${SCROLL_SETTLE:-0.45}"
  if ! [[ "$SCROLL_SETTLE" =~ ^([0-9]+([.][0-9]*)?|[.][0-9]+)$ ]]; then
    echo "UNMEASURABLE: SCROLL_SETTLE must be a nonnegative duration in seconds" >&2
    exit 2
  fi

  # Stall-exposure reduction: the position sweep is captured in
  # idempotent, manifest-checkpointed chunks. The manifest is persisted after
  # every position, so a lost background-shell completion wake-up (2 confirmed
  # incidents) re-runs and RESUMES from disk instead of restarting the whole
  # sweep. UI_CLONE_VMC_SCROLL_CHUNK bounds positions captured per invocation
  # (default: the full sweep — behaviour identical to the monolithic run). The
  # comparison below reads every persisted frame, so the verdict is unchanged.
  _VMC_REPO_ROOT="$(cd "$_VMC_SCRIPT_DIR/../.." && pwd)"
  SCROLL_CHUNK_MANIFEST="$OUT_DIR/scroll-chunk-manifest.json"
  SCROLL_RESUME_MARKER="$OUT_DIR/scroll-resume.json"
  SCROLL_CHUNK_SIZE="${UI_CLONE_VMC_SCROLL_CHUNK:-$((SCROLL_SAMPLES + 1))}"
  vmc_manifest_py() {
    PYTHONPATH="$_VMC_REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -m ui_clone.scroll_chunk_manifest "$@"
  }

  # Resume run-identity (batch-4 review MAJOR 1): the manifest keyed resume on
  # SCROLL_SAMPLES alone, so fully-captured pos-*.png frames from a PRIOR
  # url/viewport/action/mask run with the same sample count were reused — a
  # replay attack minting a verdict from another page's frames. Bind resume to a
  # run identity (orig/impl URL, viewport, action, dynamic-mask selectors,
  # script version); a mismatch is NOT resumable, so the stale frames + manifest
  # are wiped and recaptured below.
  # A completed sweep is never a cache: every top-level invocation gets a new
  # nonce. Only an explicitly incomplete sweep (scroll-resume.json) may reuse
  # its frames, and the marker carries the nonce across the wrapper's bounded
  # resume loop. This prevents a fresh QA run from accepting old position
  # frames when the URL and coarse live-page digest happen to stay unchanged.
  SCROLL_RUN_NONCE="$(python3 - "$SCROLL_RESUME_MARKER" <<'PY'
import json
import secrets
import sys

try:
    marker = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, ValueError, TypeError):
    marker = {}
nonce = marker.get("runNonce") if isinstance(marker, dict) else None
print(nonce if isinstance(nonce, str) and nonce else secrets.token_hex(16))
PY
)"
  SCROLL_AUTOPLAY_KEY=""
  if [ -n "${UI_CLONE_AUTOPLAY_PLAN:-}" ]; then
    SCROLL_AUTOPLAY_KEY="$(python3 -c 'import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$UI_CLONE_AUTOPLAY_PLAN")"
  fi
  ENTRY_QA="${UI_CLONE_SCROLL_QA:-}"
  ENTRY_KEY="$(ab_scroll_entry "$ENTRY_QA" "$ORIG_URL" "$IMPL_URL" "$VIEW_W")" || exit 2
  SCROLL_RUN_IDENTITY="$(printf '%s' "${ORIG_URL}|${IMPL_URL}|${VIEW_W}x${VIEW_H}|${ACTION}|${VIDEO_COMPARE_DYNAMIC_SELECTORS:-}|${ENTRY_KEY}|${SCROLL_SETTLE}|${SCROLL_RUN_NONCE}|${SCROLL_AUTOPLAY_KEY}|scrollv2" | python3 -c 'import sys,hashlib; print(hashlib.md5(sys.stdin.buffer.read()).hexdigest())' 2>/dev/null || echo "noid")"

  # Anti-contamination, resume-aware: the out-dir may hold
  # 60fps f-*.png frames from a prior time-indexed run. Always clear those and
  # stale diffs. The pos-*.png are this sweep's PERSISTED chunk artifacts — keep
  # them when resuming the SAME sample grid (so a re-invocation continues from
  # disk); wipe them and the manifest only for a FRESH sweep (no manifest, or a
  # different SCROLL_SAMPLES, whose position fractions would not line up).
  # Resumable iff the on-disk manifest matches BOTH the sample grid AND the run
  # identity (replay-attack guard). A mismatch (different page/viewport/action/
  # mask, or no manifest) is not resumable -> fresh sweep, stale frames wiped.
  # Live page-region digest (batch-7 ITEM 6 / EVASION 3): resume must bind to
  # the ACTUAL target page, not just a self-asserted identity string. Capture a
  # digest of stable rendered text/geometry AND the loaded resource identities.
  # Text + scrollHeight alone reused stale frames after a CSS/JS-only rebuild
  # whose copy and page height stayed unchanged; Vite/Next asset
  # URLs make that implementation revision visible without hashing pixels.
  # A prior run's frames whose manifest stored a DIFFERENT page region/resource
  # digest are not resumable. The same eval reports whether the page has a
  # scroll range (drives the distinctness verdict: a non-scrolling page
  # legitimately yields identical frames).
  # Inspect the same viewport and post-entry page as the position sweep.
  # Close this visit so the timed captures still start independently.
  REGION_SESSION="${SESSION}-impl"
  ab_open_at_viewport "$REGION_SESSION" "$IMPL_URL" "$VIEW_W" "$VIEW_H" "$PRE_ACTION_WAIT" || exit 2
  if [ -n "$ENTRY_KEY" ]; then
    ab_scroll_entry "$ENTRY_QA" "$ORIG_URL" "$IMPL_URL" "$VIEW_W" \
      "$ENTRY_KEY" "$REGION_SESSION" impl "$OUT_DIR/entry/region" || exit 2
  fi
  LIVE_REGION_RAW="$(agent-browser --session "$REGION_SESSION" eval '(() => { var b = document.body ? (document.body.innerText || "") : ""; var resources = performance.getEntriesByType("resource").map((entry) => { try { var url = new URL(entry.name, location.href); return url.pathname + url.search; } catch (_) { return String(entry.name || ""); } }).filter(Boolean).sort(); var styles = Array.from(document.styleSheets || []).map((sheet) => sheet.href || "inline").sort(); return JSON.stringify({ t: b.slice(0, 4000), sh: document.documentElement.scrollHeight, iw: window.innerWidth, ih: window.innerHeight, resources: resources, styles: styles, range: (document.documentElement.scrollHeight - window.innerHeight) > 0 }); })()' 2>/dev/null || echo '{}')"
  agent-browser --session "$REGION_SESSION" close >/dev/null 2>&1 || exit 2
  LIVE_REGION_DIGEST="$(printf '%s' "$LIVE_REGION_RAW" | python3 -c 'import sys,hashlib; print(hashlib.md5(sys.stdin.buffer.read()).hexdigest())' 2>/dev/null || echo nodigest)"
  LIVE_HAS_RANGE="$(printf '%s' "$LIVE_REGION_RAW" | python3 -c 'import sys, json
v = sys.stdin.read().strip()
for _ in range(3):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except (ValueError, TypeError):
            break
    else:
        break
print(int(v["range"]) if isinstance(v, dict) and type(v.get("range")) is bool else "unknown")')" || exit 2
  if [ "$LIVE_HAS_RANGE" = unknown ]; then
    if [ -n "$ENTRY_KEY" ]; then
      echo "UNMEASURABLE: missing post-entry scroll range" >&2
      exit 2
    fi
    LIVE_HAS_RANGE=1
  fi

  _VMC_RESUMING=0
  if [ -f "$SCROLL_CHUNK_MANIFEST" ] \
     && vmc_manifest_py resumable "$SCROLL_CHUNK_MANIFEST" "$SCROLL_SAMPLES" "$SCROLL_RUN_IDENTITY" "$LIVE_REGION_DIGEST" >/dev/null 2>&1; then
    _VMC_RESUMING=1
  fi
  rm -f "$OUT_DIR/ref-frames/"f-*.png "$OUT_DIR/impl-frames/"f-*.png "$OUT_DIR/diff-frames/"*.png 2>/dev/null || true
  if [ "$_VMC_RESUMING" = 0 ]; then
    rm -f "$OUT_DIR/ref-frames/"*.png "$OUT_DIR/impl-frames/"*.png 2>/dev/null || true
    rm -f "$OUT_DIR"/scroll-entry-{ref,impl,refcal}-[0-9]*.json 2>/dev/null || true
    rm -f "$SCROLL_CHUNK_MANIFEST" 2>/dev/null || true
  else
    echo "  ↻ resuming scroll sweep from manifest ($SCROLL_CHUNK_MANIFEST)"
  fi

  # Spec-declared dynamic-region masking (observed poster-crossfade class): transition-spec
  # entries with dynamic:true name regions whose presentation state is
  # nondeterministic on the live ref (video/poster crossfades). section-compare
  # already masks them (EXCLUDE_DYNAMIC); the position compare gets the same
  # treatment with the codex-reviewed anti-cheat bounds: exact spec selectors
  # only, identical visibility:hidden on BOTH sides, per-side match counts
  # recorded to a sidecar (a ref-present selector missing from the impl is a
  # FAIL row, so masking can never hide a deleted element), and a total
  # masked-area cap (default 25% of the full scrolled PAGE area — the surface
  # the position sweep compares) above which the selector is NOT masked — an
  # overbroad selector must not blank the comparison. The denominator is the
  # page, not one viewport: observed sidecars recorded areaPct 201/135/63 PERCENT
  # of a single viewport on a 22-viewport page, so every full-bleed
  # spec-declared dynamic section (the eatReal timer carousel at 41.8%) was
  # silently unmaskable and pos-024 failed at every fan-out viewport.
  # Inspect startup state in the existing first scroll command. An extra
  # browser round trip here could itself move a capture past the intro.
  SCROLL_ENTRY_JS='(() => {
    try {
      const nav = performance.getEntriesByType("navigation")[0];
      const now = performance.now();
      const age = stamp => stamp > 0 && stamp <= now ? now - stamp : null;
      const nodes = document.querySelectorAll("[data-frequency], [aria-busy=true], [role=progressbar], [class*=intro i], [id*=intro i], [class*=loader i], [id*=loader i]");
      const layers = [];
      for (let i = 0; i < Math.min(nodes.length, 96); i++) {
        const el = nodes[i], box = el.getBoundingClientRect();
        const w = Math.min(box.right, innerWidth) - Math.max(box.left, 0);
        const h = Math.min(box.bottom, innerHeight) - Math.max(box.top, 0);
        if (w <= 0 || h <= 0 || w * h < innerWidth * innerHeight * 0.5) continue;
        const css = getComputedStyle(el);
        layers.push({sessionHint: el.getAttribute("data-frequency") === "session",
          position: css.position, visibility: css.visibility, opacity: Number(css.opacity),
          fraction: w * h / (innerWidth * innerHeight)});
      }
      return {observed: true, atMs: now, dclAgeMs: age(nav?.domContentLoadedEventStart),
        loadAgeMs: age(nav?.loadEventEnd), navigation: nav?.type ?? null,
        readyState: document.readyState, hidden: document.hidden, y: scrollY,
        candidates: nodes.length, truncated: nodes.length > 96, layers};
    } catch (_) { return {observed: false}; }
  })()'
  capture_scroll_positions() {
    # $1 = session, $2 = url, $3 = frames-dir, $4 = freeze sidecar label
    local session="$1" url="$2" frames_dir="$3" label="$4"
    mkdir -p "$frames_dir"
    # Resume: the manifest lists positions not yet captured for this side, capped
    # at one chunk. Empty => this side is already fully captured (re-invocation
    # after a lost wake-up), so do not re-open the browser.
    local pending
    pending="$(vmc_manifest_py next "$SCROLL_CHUNK_MANIFEST" "$label" "$SCROLL_SAMPLES" "$SCROLL_CHUNK_SIZE" "$frames_dir")"
    if [ -z "$pending" ]; then
      echo "  ↻ $label positions already captured — resuming from manifest"
      return 0
    fi
    # Responsive pin runtimes cache geometry during navigation. Establish the
    # requested viewport before opening the page, then assert it after load.
    ab_open_at_viewport "$session" "$url" "$VIEW_W" "$VIEW_H" "$PRE_ACTION_WAIT"
    if [ -n "$ENTRY_KEY" ]; then
      ab_scroll_entry "$ENTRY_QA" "$ORIG_URL" "$IMPL_URL" "$VIEW_W" \
        "$ENTRY_KEY" "$session" "$label" "$OUT_DIR/entry/$label-${pending%%[[:space:]]*}" || exit 2
    fi
    freeze_videos "$session" "$label"
    mask_dynamic_selectors "$session" "$label"
    local i
    local achieved_y entry_js entry_file
    entry_js="$SCROLL_ENTRY_JS"
    for i in $pending; do
      entry_file=/dev/null
      if [ "$entry_js" != null ]; then
        entry_file="$OUT_DIR/scroll-entry-${label}-$i.json"
      fi
      # Return the ACHIEVED window.scrollY (after the clamp), not the target, so
      # the manifest can tell a sticky/static region (identical frames at the
      # same offset) from genuine partial-run padding (batch-8 minor).
      agent-browser --session "$session" eval "(() => {
        const entry = $entry_js;
        const lenis = window.lenis;
        const max = lenis && Number.isFinite(Number(lenis.limit)) && Number(lenis.limit) > 0
          ? Number(lenis.limit)
          : Math.max(document.documentElement.scrollHeight - window.innerHeight, 0);
        const target = ($i/$SCROLL_SAMPLES)*max;
        if (lenis && typeof lenis.scrollTo === 'function' && Number(lenis.limit) > 0) {
          lenis.scrollTo(target, {immediate: true, force: true});
          return entry;
        }
        window.scrollTo({top: target, behavior: 'instant'});
        return entry;
      })()" >"$entry_file" 2>/dev/null
      entry_js=null
      sleep "$SCROLL_SETTLE" || exit 2
      achieved_y="$(agent-browser --session "$session" eval "(() => {
        const lenisY = window.lenis?.scroll;
        const nativeY = Number(window.scrollY);
        const achieved = typeof lenisY === 'number' && Number.isFinite(lenisY) && lenisY >= 0
          ? lenisY
          : Number.isFinite(nativeY) && nativeY >= 0 ? nativeY : 0;
        return String(Math.round(achieved));
      })()" 2>/dev/null | tr -dc '0-9')"
      if [ -n "${UI_CLONE_AUTOPLAY_PLAN:-}" ]; then
        python3 "$VMC_SCRIPT_DIR/../../ui_clone/fast/autoplay.py" "$session" "$label" \
          "$OUT_DIR/autoplay/$i" "$frames_dir/pos-$(printf '%03d' "$i").png" || exit 2
      else
        agent-browser --session "$session" screenshot "$frames_dir/pos-$(printf '%03d' "$i").png" >/dev/null 2>&1
      fi
      # Checkpoint after every position so an interrupted sweep resumes
      # losslessly. frames_dir is passed so the per-frame content fingerprint is
      # recorded at capture (a later content-swap is then re-pending, batch-6
      # ITEM 6). The run identity is persisted so a later invocation for a
      # DIFFERENT page/viewport/action is not resumable (replay-attack guard).
      # The achieved scroll offset is recorded for the sticky-static distinction.
      vmc_manifest_py record "$SCROLL_CHUNK_MANIFEST" "$label" "$SCROLL_SAMPLES" "$i" "$frames_dir" "$SCROLL_RUN_IDENTITY" "${achieved_y:-0}" || true
    done
  }

  echo -e "${BOLD}▸ Capturing position-aligned scroll samples (N=$((SCROLL_SAMPLES + 1)), settle=${SCROLL_SETTLE}s)...${NC}"
  capture_scroll_positions "${SESSION}-orig" "$ORIG_URL" "$OUT_DIR/ref-frames" ref
  agent-browser --session "${SESSION}-orig" close 2>/dev/null
  echo "  ✓ Original positions captured"
  capture_scroll_positions "${SESSION}-impl" "$IMPL_URL" "$OUT_DIR/impl-frames" impl
  agent-browser --session "${SESSION}-impl" close 2>/dev/null
  echo "  ✓ Implementation positions captured"

  # Bind partial chunks before the resume marker is written. Without this
  # digest the next invocation discards every previously captured position.
  python3 - "$SCROLL_CHUNK_MANIFEST" "$LIVE_REGION_DIGEST" "$LIVE_HAS_RANGE" "$SCROLL_SETTLE" <<'PYBIND' || exit 2
import json
import sys
from pathlib import Path

path, digest, has_range, wait_seconds = sys.argv[1:]
manifest = Path(path)
data = json.loads(manifest.read_bytes())
data["regionDigest"] = digest
data["hasScrollRange"] = has_range == "1"
data["settleSeconds"] = float(wait_seconds)
manifest.write_text(json.dumps(data, indent=2) + "\n")
PYBIND

  # Chunked-resume gate: when UI_CLONE_VMC_SCROLL_CHUNK bounds the sweep, a
  # single invocation may capture only part of it. Comparing a partial sweep
  # would mint a false verdict, so stop here without a verdict and signal that a
  # resume invocation is needed. The default (chunk = full sweep) always
  # completes both sides in one pass, so this branch never fires there and the
  # verdict is identical to the monolithic run.
  if ! vmc_manifest_py complete "$SCROLL_CHUNK_MANIFEST" ref "$SCROLL_SAMPLES" "$OUT_DIR/ref-frames" \
     || ! vmc_manifest_py complete "$SCROLL_CHUNK_MANIFEST" impl "$SCROLL_SAMPLES" "$OUT_DIR/impl-frames"; then
    REF_LEFT="$(vmc_manifest_py next "$SCROLL_CHUNK_MANIFEST" ref "$SCROLL_SAMPLES" "$((SCROLL_SAMPLES + 1))" "$OUT_DIR/ref-frames" | wc -w | tr -d ' ')"
    IMPL_LEFT="$(vmc_manifest_py next "$SCROLL_CHUNK_MANIFEST" impl "$SCROLL_SAMPLES" "$((SCROLL_SAMPLES + 1))" "$OUT_DIR/impl-frames" | wc -w | tr -d ' ')"
    echo -e "${BOLD}↻ scroll sweep chunk captured; ref ${REF_LEFT} / impl ${IMPL_LEFT} positions pending — re-run to resume (manifest: $SCROLL_CHUNK_MANIFEST)${NC}"
    python3 - "$SCROLL_RESUME_MARKER" "${REF_LEFT:-0}" "${IMPL_LEFT:-0}" "$SCROLL_CHUNK_MANIFEST" "$SCROLL_RUN_NONCE" <<'PY'
import json
import sys

path, ref_pending, impl_pending, manifest, nonce = sys.argv[1:]
with open(path, "w", encoding="utf-8") as fh:
    json.dump({
        "status": "resume",
        "reason": "scroll sweep incomplete",
        "refPending": int(ref_pending),
        "implPending": int(impl_pending),
        "manifest": manifest,
        "runNonce": nonce,
    }, fh)
    fh.write("\n")
PY
    exit 0
  fi
  rm -f "$SCROLL_RESUME_MARKER" 2>/dev/null || true

  # Verdict-integrity gate (batch-7 ITEM 6): independently re-derive frame
  # count + distinctness FROM DISK (manifest hashes are advisory) before the
  # SSIM verdict. Duplicate frame content across distinct scroll positions is
  # partial-run padding (EVASION 2) — ref==impl on padded frames would pass
  # SSIM, so the verdict must reject it here. Non-scrolling pages are exempt via
  # the manifest's hasScrollRange flag.
  POSITION_EXIT=0
  POSITION_INTEGRITY_FAIL=0
  POSITION_UNMEASURABLE=0
  if ! vmc_manifest_py verify "$SCROLL_CHUNK_MANIFEST" ref "$SCROLL_SAMPLES" "$OUT_DIR/ref-frames" \
     || ! vmc_manifest_py verify "$SCROLL_CHUNK_MANIFEST" impl "$SCROLL_SAMPLES" "$OUT_DIR/impl-frames"; then
    echo -e "${BOLD}❌ scroll verdict-integrity: frame count mismatch or duplicate-frame padding across distinct positions — not a real sweep${NC}"
    POSITION_EXIT=1
    POSITION_INTEGRITY_FAIL=1
  fi

  echo -e "${BOLD}▸ Comparing position-aligned frames (threshold=$SSIM_THRESHOLD)...${NC}"
  compare_position_frames "$OUT_DIR/ref-frames" "$OUT_DIR/impl-frames" "$OUT_DIR/diff-frames" "$SSIM_THRESHOLD" || POSITION_EXIT=1

  # Anti-cheat companion to dynamic masking: a selector that matched on the
  # ref but not on the impl means the impl is MISSING the dynamic element —
  # masking hid its pixels, so re-surface it as an explicit FAIL row.
  MASK_MISSING=$(python3 - "$OUT_DIR/dynamic-mask-ref.json" "$OUT_DIR/dynamic-mask-impl.json" <<'PY' 2>/dev/null || true
import json, sys
def load(p):
    try:
        return {e["sel"]: e for e in json.load(open(p)) if isinstance(e, dict)}
    except Exception:
        return {}
ref, impl = load(sys.argv[1]), load(sys.argv[2])
for sel, e in ref.items():
    if e.get("count", 0) > 0 and impl.get(sel, {}).get("count", 0) == 0:
        print(sel)
PY
)
  if [[ -n "$MASK_MISSING" ]]; then
    while IFS= read -r _sel; do
      [[ -z "$_sel" ]] && continue
      POSITION_FAIL=$((POSITION_FAIL + 1))
      POSITION_RESULTS="${POSITION_RESULTS}| dynamic-selector ${_sel} | missing-in-impl | ❌ |\n"
      POSITION_EXIT=1
    done <<< "$MASK_MISSING"
  fi

  # Ref-vs-ref calibration runs on any failing sweep. Only borderline impl
  # scores can pass by the bounded noise floor; stable-reference divergence
  # and missing impl frames remain FAIL. Missing or unstable reference
  # calibration is UNMEASURABLE and still blocks acceptance. The
  # borderline gate was backwards: it skipped calibration precisely when the
  # reference was most unstable, and a large deviation was assumed to be a
  # genuine defect. Measured on one observed site, capturing the
  # REFERENCE twice at the same scroll fractions gives ref-vs-ref SSIM 0.640 at
  # pos-010 while impl-vs-impl at the same position is 1.000000 — the impl
  # matched the ref (0.797) BETTER than the ref matched itself, and the failing
  # position set moved between runs ({010,014} then {014,018,019}). Calling
  # that an implementation defect sends the agent editing component source that
  # is not wrong.
  #
  # A position whose ref-vs-ref score is itself below the threshold carries no
  # information about the impl. Keep acceptance blocked, but classify it as
  # UNMEASURABLE instead of an implementation failure.
  if [[ "$POSITION_EXIT" -eq 1 && -z "$MASK_MISSING" ]]; then
    # A missing impl frame is not a noisy score — the implementation rendered
    # NOTHING at that position, and no ref-vs-ref measurement can speak to it.
    # The old BORDERLINE_ONLY awk disqualified the whole calibration on such a
    # row; dropping that gate to always calibrate would have let a sweep whose
    # only other failures are within the noise floor reach RECAL_FAIL == 0 and
    # zero out POSITION_FAIL, turning a missing frame into a PASS. Calibration
    # still runs (its per-row notes are useful), but it may never release.
    RECAL_MISSING_FRAME=$(awk -F'\t' '
      $3 == "missing-impl-frame" { found = 1 }
      END { print found ? "yes" : "no" }' "$OUT_DIR/diff-frames/position-ssim.tsv")
    if true; then
      echo -e "${BOLD}▸ Failing positions — calibrating ref-vs-ref noise floor...${NC}"
      capture_scroll_positions "${SESSION}-refcal" "$ORIG_URL" "$OUT_DIR/refcal-frames" refcal
      agent-browser --session "${SESSION}-refcal" close 2>/dev/null
      RECAL_FAIL=0
      RECAL_UNSTABLE=0
      RECAL_MISSING_REF=0
      RECAL_MISSING_IMPL=$(awk -F'\t' '$3 == "missing-impl-frame" { n++ } END { print n+0 }' "$OUT_DIR/diff-frames/position-ssim.tsv")
      RECAL_PASS=0
      RECAL_NOTES=""
      while IFS=$'\t' read -r name ssim verdict; do
        if [[ "$verdict" == "missing-impl-frame" ]]; then
          RECAL_NOTES="${RECAL_NOTES}| ${name} | missing-impl-frame | ❌ missing implementation frame |\n"
          continue
        fi
        [[ "$verdict" != "fail" ]] && continue
        REFCAL_F="$OUT_DIR/refcal-frames/$name"
        REF_F="$OUT_DIR/ref-frames/$name"
        if [[ ! -f "$REFCAL_F" ]]; then
          RECAL_MISSING_REF=$((RECAL_MISSING_REF + 1))
          RECAL_NOTES="${RECAL_NOTES}| ${name} | ${ssim} | ⚠️ UNMEASURABLE — reference calibration frame missing |\n"
          continue
        fi
        REFREF=$(ffmpeg -i "$REF_F" -i "$REFCAL_F" -lavfi "ssim" -f null - 2>&1 | grep -oE 'All:[0-9.]+' | cut -d: -f2 || true)
        if [[ ! "$REFREF" =~ ^[0-9]+(\.[0-9]+)?$ ]]; then
          RECAL_MISSING_REF=$((RECAL_MISSING_REF + 1))
          RECAL_NOTES="${RECAL_NOTES}| ${name} | ${ssim} | ⚠️ UNMEASURABLE — reference calibration SSIM unavailable |\n"
        elif awk -v r="$REFREF" -v t="$SSIM_THRESHOLD" 'BEGIN { exit !(r + 0 < t + 0) }'; then
          # The reference does not reproduce itself here. This position is
          # unmeasurable, never a pass or an implementation failure.
          RECAL_UNSTABLE=$((RECAL_UNSTABLE + 1))
          RECAL_NOTES="${RECAL_NOTES}| ${name} | ${ssim} | ⚠️ UNMEASURABLE ref-unstable — the REFERENCE scores ${REFREF} against a second capture of itself (below the ${SSIM_THRESHOLD} threshold); fix capture stability, not component source |\n"
        elif noise_floor_allows "$ssim" "$REFREF" "$SSIM_THRESHOLD"; then
          RECAL_PASS=$((RECAL_PASS + 1))
          RECAL_NOTES="${RECAL_NOTES}| ${name} | ${ssim} | ✅ pass-by-noise-floor (refref=${REFREF}) |\n"
        else
          RECAL_FAIL=$((RECAL_FAIL + 1))
          # In a control the impl frame is itself another reference repeat.
          # Keep both scores and the failure even when the repeats disagree.
          repeat_note=""
          if [[ "$ORIG_URL" == "$IMPL_URL" ]]; then
            repeat_note=" — same-URL repeats disagree across the threshold; check capture stability"
          fi
          RECAL_NOTES="${RECAL_NOTES}| ${name} | ${ssim} | ❌ below noise floor (refref=${REFREF})${repeat_note} |\n"
        fi
      done < "$OUT_DIR/diff-frames/position-ssim.tsv"
      if [[ "$RECAL_FAIL" -gt 0 && "$ORIG_URL" != "$IMPL_URL" ]]; then
        RECAL_NOTES="${RECAL_NOTES}\nCalibration used one reference repeat. Compare the original against itself at the failing positions before attributing the difference to the implementation.\n"
      fi
      echo -e "$RECAL_NOTES"
      POSITION_PASS=$((POSITION_PASS + RECAL_PASS))
      POSITION_FAIL=$((RECAL_FAIL + RECAL_MISSING_IMPL))
      POSITION_UNMEASURABLE=$((RECAL_UNSTABLE + RECAL_MISSING_REF))
      POSITION_RESULTS="$RECAL_NOTES"
      if [[ "$RECAL_UNSTABLE" -gt 0 ]]; then
        echo "  ⚠️  ${RECAL_UNSTABLE} position(s) have an unstable reference (ref-vs-ref below threshold) — UNMEASURABLE, not clone defects"
      fi
      if [[ "$RECAL_MISSING_FRAME" == "yes" ]]; then
        echo "  ⚠️  a position has no impl frame at all — calibration cannot release this sweep"
      elif [[ "$POSITION_FAIL" -eq 0 && "$POSITION_UNMEASURABLE" -eq 0 && "$POSITION_INTEGRITY_FAIL" -eq 0 ]]; then
        echo "  ✓ all failing positions within the measured ref-vs-ref noise floor"
        POSITION_EXIT=0
      fi
    fi
  fi

  {
    printf '%s\n' \
      "Transition Compare Results (scroll: position-aligned)" \
      "==========================" \
      "Original: $ORIG_URL" \
      "Implementation: $IMPL_URL" \
      "Action: $ACTION" \
      "Requested settle seconds: $SCROLL_SETTLE" \
      "Total frames: $POSITION_TOTAL" \
      "Pass: $POSITION_PASS" \
      "Fail: $POSITION_FAIL" \
      "Unmeasurable: $POSITION_UNMEASURABLE" \
      "Integrity: $([ "$POSITION_INTEGRITY_FAIL" -eq 0 ] && echo pass || echo unmeasurable)" \
      "Threshold: $SSIM_THRESHOLD" \
      ""
    printf '%b' "$POSITION_RESULTS"
  } > "$OUT_DIR/result.txt"

  if [[ "$POSITION_FAIL" -eq 0 && "$POSITION_UNMEASURABLE" -eq 0 && "$POSITION_INTEGRITY_FAIL" -eq 0 ]]; then
    echo -e "${GREEN}ALL PASS${NC} — scroll-position states match original"
    exit 0
  elif [[ "$POSITION_FAIL" -gt 0 ]]; then
    echo "Diff images saved to: $OUT_DIR/diff-frames/"
    echo -e "${RED}${POSITION_FAIL} FAIL${NC} — scroll-position states differ from original"
    exit 1
  fi
  echo -e "${BOLD}${POSITION_UNMEASURABLE} UNMEASURABLE${NC} — reference/capture instability; no implementation divergence established"
  exit 2
fi

# ── Splash navigation anchor (specific regression fix b) ───────────────────────────
# The splash window used to be pure wall-clock: record, open, sleep N. The
# live ref's hydration latency shifts the splash inside that window by
# seconds run-to-run — late starts clip the arc (vacuous all-PASS on a
# settled tail) and early starts compare different phases. Anchor the
# window END on a deterministic page event instead: after navigation, poll
# until the document is complete and the body has painted, THEN run the
# fixed-duration tail. Both sides get the same logical window regardless of
# load latency.
ANCHOR_TIMEOUT_S="${UI_CLONE_VMC_ANCHOR_TIMEOUT_S:-12}"
_wait_nav_anchor() {
  local session="$1"
  local waited=0
  while [ "$waited" -lt "$ANCHOR_TIMEOUT_S" ]; do
    local ready
    ready=$(agent-browser --session "$session" eval '(() => document.readyState === "complete" && !!document.body && document.body.getBoundingClientRect().height > 0)()' 2>/dev/null | tail -1)
    case "$ready" in *true*) return 0 ;; esac
    sleep 0.5
    waited=$((waited + 1))
  done
  # A side that never reaches the anchor records a
  # SHIFTED window — exactly the nondeterminism this anchor exists to close.
  # Timeout is an attempt FAILURE (the caller retries, then goes
  # unmeasurable), never a silent shifted-window run.
  echo "  ⚠ navigation anchor timed out after ${ANCHOR_TIMEOUT_S}s — attempt failed"
  return 1
}

# Splash recording with validated retry (specific regression fix b): the recorder
# itself flakes — recordings truncate to <1s under load (the run-5 class:
# ref 60 / impl 36 frames). A truncated capture used to flow straight into
# a vacuous verdict; now the recorded duration is validated immediately and
# the side re-records up to 3 attempts before the run is declared
# unmeasurable.
_recorded_duration() {
  ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$1" 2>/dev/null || echo 0
}

write_video_source_metadata() {
  local video="$1"
  local out="$2"
  python3 - "$video" "$out" "$FPS" "${UI_CLONE_VMC_SKIP_RECORD:-0}" <<'PY'
import json
import math
import os
import subprocess
import sys
from fractions import Fraction
from hashlib import md5, sha256
from pathlib import Path

video = Path(sys.argv[1])
out = Path(sys.argv[2])
extracted_fps = int(sys.argv[3])
live_capture = sys.argv[4] != "1"
if extracted_fps <= 0:
    raise SystemExit("invalid extracted fps")
digest = sha256(video.read_bytes()).hexdigest()
record_stop = None
stop_path = video.parent / "record-stop.json"

def recorded_path():
    """The recording that this video is, or was cut from."""
    if video.name != "working.mkv":
        return video.resolve()
    clip = json.loads((video.parent / "working-video.json").read_text())
    raw = Path(clip["rawWebm"])
    same = (clip["workingMd5"] == md5(video.read_bytes()).hexdigest()
            and clip["rawMd5"] == md5(raw.read_bytes()).hexdigest())
    return raw.resolve() if same else None

if live_capture and stop_path.is_file():
    try:
        stop = json.loads(stop_path.read_text())
        data = stop.get("data", {})
        bound = Path(data.get("path", "")).resolve() == recorded_path()
        captured, written = data.get("capturedFrames"), data.get("frames")
        valid = (stop.get("success") is True and bound
                 and type(captured) is int and type(written) is int
                 and captured > 0 and written > 0)
        record_stop = {
            "sha256": sha256(stop_path.read_bytes()).hexdigest(),
            "valid": valid,
            "capturedFrames": captured if type(captured) is int else None,
            "writtenFrames": written if type(written) is int else None,
            "requestedFps": data.get("fps"),
            "heldFrames": max(0, written - captured) if valid else None,
            "nativeTimestampCadenceProven": False,
        }
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        record_stop = {"valid": False, "nativeTimestampCadenceProven": False}
probe = subprocess.run(
    [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=r_frame_rate,avg_frame_rate:frame=best_effort_timestamp_time",
        "-of",
        "json",
        str(video),
    ],
    check=False,
    capture_output=True,
    text=True,
)
if probe.returncode != 0:
    raise SystemExit("ffprobe failed")
payload = json.loads(probe.stdout or "{}")
streams = payload.get("streams")
if not isinstance(streams, list) or not streams:
    raise SystemExit("missing video stream")
stream = streams[0]
r_raw = stream.get("r_frame_rate")
avg_raw = stream.get("avg_frame_rate")
timestamps = []
invalid_timestamps = 0
for frame in payload.get("frames", []):
    try:
        timestamp = float(frame["best_effort_timestamp_time"])
        if not math.isfinite(timestamp):
            raise ValueError("nonfinite timestamp")
        timestamps.append(timestamp)
    except (KeyError, TypeError, ValueError):
        invalid_timestamps += 1
intervals = [right - left for left, right in zip(timestamps, timestamps[1:])]
# PTS gaps expose encoded timing only. They cannot prove native frame delivery.
encoded_timing = {
    "timestampCount": len(timestamps),
    "invalidTimestampCount": invalid_timestamps,
    "firstTimestampSeconds": timestamps[0] if timestamps else None,
    "lastTimestampSeconds": timestamps[-1] if timestamps else None,
    "minimumIntervalSeconds": min(intervals) if intervals else None,
    "maximumIntervalSeconds": max(intervals) if intervals else None,
    "nonIncreasingIntervalCount": sum(interval <= 0 for interval in intervals),
    "evidence": "encoded-presentation-timestamps",
    "nativeFrameDeliveryProven": False,
}
# Retain encoded cadence; ffprobe cannot establish native browser delivery.
receipt = {
    "schemaVersion": 1,
    "rawWebmSha256": digest,
    "rFrameRate": r_raw,
    "avgFrameRate": avg_raw,
    "extractedFps": extracted_fps,
    "cfr": False,
    "liveCapture": live_capture,
    "requestedCaptureFps": extracted_fps if live_capture else None,
    "cadenceEvidence": "encoded-stream-metadata",
    "encodedCadenceMatchesRequested": False if live_capture else None,
    "nativeCaptureCadenceMatches": None,
    "recorderFrameDelivery": record_stop,
    "encodedTiming": encoded_timing,
    "validationStatus": "pending",
    "validationReason": None,
}
def held_while_moving():
    """Split the held frames of a recording into rest and gaps inside motion.

    The recorder sends a frame when the page paints, and repeats the last one until then. A repeat that lasts
    over a quarter of a second is a page at rest; a shorter one between two changes is a frame that is missing.
    """
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0", "-f", "framemd5", "-"],
                             capture_output=True, text=True, check=False)
    pictures = [line.rsplit(",", 1)[1].strip() for line in decoded.stdout.splitlines() if line and line[0] != "#"]
    if decoded.returncode != 0 or len(pictures) != len(timestamps):
        return None
    changes = [index for index in range(1, len(pictures)) if pictures[index] != pictures[index - 1]]
    gaps = [right - left for left, right in zip(changes, changes[1:]) if (right - left) * 4 <= extracted_fps]
    missing = sum(gap - 1 for gap in gaps)
    return {"changedFrames": len(changes), "missingInMotion": missing,
            "accepted": missing * 10 <= missing + len(gaps)}

def save_receipt():
    out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

def reject(reason):
    receipt.update(validationStatus="unmeasurable", validationReason=reason)
    save_receipt()
    raise SystemExit(reason)

save_receipt()
if not isinstance(r_raw, str) or not isinstance(avg_raw, str):
    reject("missing frame rate")
try:
    r_rate = Fraction(r_raw)
    avg_rate = Fraction(avg_raw)
except (ValueError, ZeroDivisionError):
    reject("invalid frame rate")
if r_rate <= 0 or avg_rate <= 0 or r_rate != avg_rate:
    reject("missing/unknown/VFR source cadence")
ratio = Fraction(extracted_fps, 1) / r_rate
if ratio.denominator != 1 or ratio.numerator <= 0:
    reject("noninteger source/extracted cadence")
source_fps = float(r_rate)
if not math.isfinite(source_fps):
    reject("invalid source fps")
receipt = {
    "schemaVersion": 1,
    "rawWebmSha256": digest,
    "rFrameRate": r_raw,
    "avgFrameRate": avg_raw,
    "sourceFps": source_fps,
    "cfr": True,
    "extractedFps": extracted_fps,
    "sourceToExtractedRatio": ratio.numerator,
    "liveCapture": live_capture,
    "requestedCaptureFps": extracted_fps if live_capture else None,
    "cadenceEvidence": "encoded-stream-metadata",
    "encodedCadenceMatchesRequested": r_rate == Fraction(extracted_fps, 1) if live_capture else None,
    "nativeCaptureCadenceMatches": None,
    "recorderFrameDelivery": record_stop,
    "encodedTiming": encoded_timing,
    "validationStatus": "accepted-encoded-cadence",
    "validationReason": None,
}
if live_capture and r_rate != Fraction(extracted_fps, 1):
    reject("live source cadence does not match requested capture FPS")
if live_capture and record_stop and not record_stop.get("valid"):
    reject("recorder frame delivery receipt is invalid or belongs to another recording")
if (live_capture and record_stop and record_stop.get("valid") and record_stop["heldFrames"] > 0
        and os.environ.get("MOTION_JUDGED_ON_CLIP") != "1"):
    record_stop["motion"] = held_while_moving()
    if not (record_stop["motion"] or {}).get("accepted"):
        receipt["nativeCaptureCadenceMatches"] = False
        reject("recorder held browser frames to fill encoded capture cadence")
save_receipt()
PY
}

validate_recording_geometry() {
  python3 - "$OUT_DIR/recording-geometry.json" "$@" <<'PY'
import json
import subprocess
import sys
from pathlib import Path

recordings = []
reasons = []
for name in dict.fromkeys(sys.argv[2:]):
    row = {"path": name}
    try:
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
            "stream=width,height", "-of", "json", name,
        ], capture_output=True, text=True, check=True, timeout=15)
        stream = json.loads(probe.stdout)["streams"][0]
        width, height = stream.get("width"), stream.get("height")
        if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
            raise ValueError("missing or invalid frame dimensions")
        row.update(width=width, height=height)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError) as exc:
        row["error"] = str(exc)
        reasons.append(f"recording geometry unavailable: {name}")
    recordings.append(row)
dimensions = {(row["width"], row["height"]) for row in recordings if "width" in row}
if len(dimensions) > 1:
    reasons.append("recording geometry mismatch: " + "; ".join(
        f"{row['path']}={row['width']}x{row['height']}" for row in recordings if "width" in row
    ))
if len(recordings) < 2:
    reasons.append("recording geometry requires both reference and implementation")
receipt = {"schemaVersion": 1, "status": "unmeasurable" if reasons else "compatible",
           "recordings": recordings, "reasons": reasons}
Path(sys.argv[1]).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
if reasons:
    print("UNMEASURABLE: " + "; ".join(reasons), file=sys.stderr)
    raise SystemExit(2)
PY
}

# Stop after the first recording when the installed recorder cannot reach the requested rate.
require_recorder_fps() {  # <raw video>
  [ "${#RECORD_FPS_ARGS[@]}" -eq 0 ] || return 0
  MOTION_JUDGED_ON_CLIP=1 write_video_source_metadata "$1" "${1%/*}/source-metadata.json" && return 0
  echo "UNMEASURABLE: the recording does not have the requested ${FPS} fps, and this agent-browser has no record --fps option; use 0.45.0 or newer" >&2
  return 1
}

configure_record_fps() {
  RECORD_FPS_ARGS=()
  local help capability="unknown" help_source="none"
  # Recent hosts expose recording options only in command-specific help.
  # Older hosts may expose them only in the global command summary.
  if help=$(agent-browser --session "$SESSION" record --help 2>/dev/null); then
    capability="unadvertised"
    help_source="record"
    if printf '%s\n' "$help" | grep -Eq -- '(^|[[:space:]]|\[)--fps([[:space:]]|=|\]|$)'; then
      RECORD_FPS_ARGS=(--fps "$FPS")
      capability="advertised"
    fi
  fi
  if [ "$capability" != "advertised" ] && help=$(agent-browser --session "$SESSION" --help 2>/dev/null); then
    capability="unadvertised"
    help_source="global"
    if printf '%s\n' "$help" | grep -Eq 'record start.*--fps'; then
      RECORD_FPS_ARGS=(--fps "$FPS")
      capability="advertised"
    fi
  fi
  python3 - "$OUT_DIR/recording-capability.json" "$FPS" "$capability" "$help_source" <<'PY'
import json
import sys
from pathlib import Path

capability = sys.argv[3]
Path(sys.argv[1]).write_text(json.dumps({
    "schemaVersion": 1,
    "recorder": "agent-browser",
    "requestedCaptureFps": int(sys.argv[2]),
    "fpsOptionCapability": capability,
    "fpsHelpSource": sys.argv[4],
    "fpsOptionPassed": capability == "advertised",
    "observedCaptureFps": None,
    "nativeCaptureCadenceMatches": None,
    "requiresSourceCadenceValidation": True,
}, indent=2) + "\n", encoding="utf-8")
PY
  if [ "$capability" != "advertised" ]; then
    echo "Capture FPS control $capability; requested ${FPS}fps remains unverified until raw source cadence validation." >&2
  fi
}

stop_record_with_receipt() {
  local session="$1" video="$2" code=0
  agent-browser --session "$session" --json record stop > "${video%/*}/record-stop.json" \
    2> "${video%/*}/record-stop.stderr" || code=$?
  if [ "$code" -ne 0 ]; then
    if grep -qi 'encoder fell' "${video%/*}/record-stop.json" 2>/dev/null; then
      echo "UNMEASURABLE: recorder stop failed: the recording encoder fell behind this page on this computer (see ${video%/*}/record-stop.json)" >&2
      return 2
    fi
    echo "UNMEASURABLE: recorder stop failed (see ${video%/*}/record-stop.json)" >&2
    return 2
  fi
}

bind_capture_retry_source_metadata() {
  local receipt="$1"
  [ -f "$receipt" ] || return 0
  python3 - "$receipt" "$OUT_DIR/ref-video/source-metadata.json" "$OUT_DIR/impl-video/source-metadata.json" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

receipt_path, ref_path, impl_path = [Path(value) for value in sys.argv[1:]]

def load_bound(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "payload": payload,
    }

receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
receipt["sourceMetadata"] = {
    "ref": load_bound(ref_path),
    "impl": load_bound(impl_path),
}
receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
PY
}

retain_failed_splash_attempt() {
  local out_video="$1" side="$2" attempt="$3" reason="$4" duration="$5"
  local attempt_dir
  mkdir -p "$OUT_DIR/recording-attempts"
  attempt_dir=$(mktemp -d "$OUT_DIR/recording-attempts/${side}-${attempt}-XXXXXX") || return 2
  if [ -f "$out_video" ]; then
    mv "$out_video" "$attempt_dir/raw.webm"
  fi
  if [ -f "$OUT_DIR/media-freeze-${side}.json" ]; then
    mv "$OUT_DIR/media-freeze-${side}.json" "$attempt_dir/media-freeze.json"
  fi
  if [ -f "${out_video%/*}/record-stop.json" ]; then
    mv "${out_video%/*}/record-stop.json" "$attempt_dir/record-stop.json"
  fi
  python3 - "$attempt_dir/receipt.json" "$side" "$attempt" "$reason" "$duration" <<'PY'
import json
import sys
from pathlib import Path

path, side, attempt, reason, duration = sys.argv[1:]
Path(path).write_text(json.dumps({
    "schemaVersion": 1,
    "status": "INCOMPLETE_RETRY",
    "side": side,
    "attempt": int(attempt),
    "reason": reason,
    "observedDurationSeconds": duration,
    "rawRetained": (Path(path).parent / "raw.webm").is_file(),
}, indent=2) + "\n", encoding="utf-8")
PY
}

_prepare_splash_pointer() {
  local session="$1" side="$2" attempt="$3" directory="$4"
  local stage code=0 failed_stage="" records=""
  mkdir -p "$directory" || return 2
  # Native input on the blank document cannot trigger the site's pointer handlers.
  # Retain each attempt separately; no page-state mutation or visual mask is used.
  for stage in blank viewport pointer; do
    case "$stage" in
      blank) agent-browser --session "$session" open about:blank > "$directory/splash-prepare-${attempt}-${stage}.log" 2>&1 ;;
      viewport) agent-browser --session "$session" set viewport "$VIEW_W" "$VIEW_H" > "$directory/splash-prepare-${attempt}-${stage}.log" 2>&1 ;;
      pointer) agent-browser --session "$session" mouse move -100 -100 > "$directory/splash-prepare-${attempt}-${stage}.log" 2>&1 ;;
    esac
    code=$?
    records="${records}${stage}:${code} "
    if [ "$code" -ne 0 ]; then failed_stage="$stage"; break; fi
  done
  python3 - "$directory/splash-pointer-prepare-${attempt}.json" "$session" "$side" "$attempt" "$records" "$failed_stage" "$VIEW_W" "$VIEW_H" <<'PY_SPLASH_POINTER'
import json
import sys
import time
from pathlib import Path

path, session, side, attempt, records, failed, width, height = sys.argv[1:]
Path(path).write_text(json.dumps({
    "schemaVersion": 1,
    "status": "incomplete" if failed else "prepared",
    "session": session, "side": side, "attempt": int(attempt),
    "phase": "blank-before-record-and-navigation",
    "document": "about:blank", "pointer": {"x": -100, "y": -100},
    "viewport": {"width": int(width), "height": int(height)},
    "steps": [{"stage": row.split(":")[0], "exitCode": int(row.split(":")[1])}
              for row in records.split()],
    "failedStage": failed or None, "finishedWallTime": time.time(),
}, indent=2) + "\n")
PY_SPLASH_POINTER
  if [ "$?" -ne 0 ] || [ -n "$failed_stage" ]; then
    echo "UNMEASURABLE: $side splash pointer preparation failed (${failed_stage:-receipt})" >&2
    return 2
  fi
}

_splash_record() {
  local session="$1" url="$2" out_video="$3" side="$4"
  local attempt dur
  SPLASH_POINTER_PREPARATION_FAILED=0
  for attempt in 1 2 3; do
    preflight_capture_space "${side}-splash-attempt-${attempt}" || return 2
    if ! _prepare_splash_pointer "$session" "$side" "$attempt" "${out_video%/*}"; then
      SPLASH_POINTER_PREPARATION_FAILED=1
      return 2
    fi
    if ! agent-browser --session "$session" record start "$out_video" \
        ${RECORD_FPS_ARGS[@]+"${RECORD_FPS_ARGS[@]}"} 2>&1 | head -1; then
      echo "UNMEASURABLE: $side recorder start failed" >&2
      return 2
    fi
    sleep 0.2
    # A failed open is not fatal here: the navigation-anchor wait below re-records
    # or ends UNMEASURABLE. ab_open_recover keeps the timeout visible and logged.
    ab_open_recover "$session" "$url" "$side-splash" || true
    freeze_videos "$session" "$side" immediate
    _splash_mask_media "$session" "$side"
    if ! _wait_nav_anchor "$session"; then
      echo "  ⚠ $side never reached the navigation anchor — re-recording (attempt $attempt/3)"
      stop_record_with_receipt "$session" "$out_video" || return 2
      retain_failed_splash_attempt "$out_video" "$side" "$attempt" "navigation-anchor-timeout" "0" || return 2
      agent-browser --session "$session" close 2>/dev/null
      continue
    fi
    sleep "$RECORD_DURATION"
    stop_record_with_receipt "$session" "$out_video" || return 2
    _splash_navigation_receipt "$session" "$side"
    dur=$(_recorded_duration "$out_video")
    if awk -v d="$dur" -v m="$RECORD_DURATION" 'BEGIN{exit !(d+0 >= m * 0.6)}'; then
      if ! write_video_source_metadata "$out_video" "${out_video%/*}/source-metadata.json"; then
        echo "UNMEASURABLE: $side live splash capture cadence does not support requested FPS" >&2
        [ "${#RECORD_FPS_ARGS[@]}" -gt 0 ] || echo "This agent-browser has no record --fps option; use 0.45.0 or newer." >&2
        return 2
      fi
      return 0
    fi
    echo "  ⚠ $side splash recording truncated (${dur}s < ${RECORD_DURATION}s window) — re-recording (attempt $attempt/3)"
    retain_failed_splash_attempt "$out_video" "$side" "$attempt" "truncated" "$dur" || return 2
    agent-browser --session "$session" close 2>/dev/null
  done
  echo -e "${RED}ERROR: $side splash recording kept truncating after 3 attempts — unmeasurable${NC}"
  return 1
}

# Self-calibration only applies to non-splash selector-driven modes (click,
# hover) with a real recording pass — splash already has its own live
# refcal/distribution calibration below, and a pre-seeded test fixture has no
# reference URL to re-record.
SELF_CAL_ELIGIBLE=0
if [[ "$UI_CLONE_VMC_SELF_CALIBRATE" == "1" && "$ACTION" != "splash" \
      && ( -n "$TARGET_ROI_SELECTOR" || "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ) && "${UI_CLONE_VMC_SKIP_RECORD:-0}" != "1" ]]; then
  SELF_CAL_ELIGIBLE=1
fi

# Test hook (specific regression corrupted-frame fixture): skip the browser phases and
# run extraction/compare against pre-seeded $OUT_DIR/{ref,impl}-video/raw.webm.
if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" == "1" ]]; then
  echo -e "${YELLOW}▸ UI_CLONE_VMC_SKIP_RECORD=1 — using pre-seeded recordings${NC}"
else

configure_record_fps

# ── Phase 1: Record original ──
echo -e "${BOLD}▸ Recording original...${NC}"

if [[ "$ACTION" == "splash" ]]; then
  # Splash symmetry: this side used to record seconds 3..8
  # after navigation while the impl recorded 0..5 — frame-aligned SSIM then
  # compared a settled page against a mid-splash one by construction. Record
  # from navigation start on BOTH sides (blank page, viewport, record, open),
  # with duration-validated retry (_splash_record handles record start/stop).
  _splash_record "${SESSION}-orig" "$ORIG_URL" "$OUT_DIR/ref-video/raw.webm" ref || exit 2
else
  open_session_or_unmeasurable "${SESSION}-orig" "$ORIG_URL" || exit 2
  sleep "$PRE_ACTION_WAIT"
  agent-browser --session "${SESSION}-orig" set viewport "$VIEW_W" "$VIEW_H" 2>&1 | head -1
  preflight_capture_space "ref-selector" || exit 2
  if ! agent-browser --session "${SESSION}-orig" record start "$OUT_DIR/ref-video/raw.mp4" \
      ${RECORD_FPS_ARGS[@]+"${RECORD_FPS_ARGS[@]}"} 2>&1 | head -1; then
    echo "UNMEASURABLE: reference recorder start failed" >&2
    exit 2
  fi
  if ! start_record_epoch "${SESSION}-orig" "$OUT_DIR/ref-video"; then
    agent-browser --session "${SESSION}-orig" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-orig" close >/dev/null 2>&1 || true
    exit 2
  fi
  wait_post_record_settle "${SESSION}-orig"
  if ! run_selector_setup "${SESSION}-orig" ref; then
    agent-browser --session "${SESSION}-orig" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-orig" close >/dev/null 2>&1 || true
    exit 2
  fi
  # record start creates a fresh browser context. Runtime mutations made
  # before it (video freeze, dynamic masks) are discarded by that context
  # swap, so apply them only after recording has started.
  freeze_videos "${SESSION}-orig" ref
  mask_dynamic_selectors "${SESSION}-orig" ref
  _hide_canvas_for_action "${SESSION}-orig"
  if [ -n "$TARGET_ROI_SELECTOR" ]; then
    if ! capture_target_roi \
        "${SESSION}-orig" "$TARGET_ROI_SELECTOR" "$TARGET_MEASURE_SELECTOR" "$TARGET_ROI_REF_RAW"; then
      echo -e "${RED}UNMEASURABLE: reference ${TARGET_ACTION_KIND} target ROI capture failed${NC}"
      agent-browser --session "${SESSION}-orig" close 2>/dev/null
      exit 2
    fi
    if ! TARGET_ROI_FORCED_MATCH_INDEX=$(target_match_index_from_rect "$TARGET_ROI_REF_RAW"); then
      echo -e "${RED}UNMEASURABLE: reference ${TARGET_ACTION_KIND} target match index is unavailable${NC}"
      agent-browser --session "${SESSION}-orig" close 2>/dev/null
      exit 2
    fi
    if ! TARGET_ROI_FORCED_SCROLL_Y=$(target_scroll_y_from_rect "$TARGET_ROI_REF_RAW"); then
      echo -e "${RED}UNMEASURABLE: reference ${TARGET_ACTION_KIND} target scroll state is unavailable${NC}"
      agent-browser --session "${SESSION}-orig" close 2>/dev/null
      exit 2
    fi
  fi
  sleep 2
  if ! perform_action \
      "${SESSION}-orig" "$ACTION" "$TARGET_ROI_REF_RAW" \
      "$OUT_DIR/ref-video/hover-action.raw.json" \
      "$OUT_DIR/ref-video/action-onset-seconds.txt"; then
    agent-browser --session "${SESSION}-orig" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-orig" close 2>/dev/null || true
    echo -e "${RED}UNMEASURABLE: reference selector action was not verified${NC}"
    exit 2
  fi
  stop_record_with_receipt "${SESSION}-orig" "$OUT_DIR/ref-video/raw.mp4" || exit 2
fi

agent-browser --session "${SESSION}-orig" close 2>/dev/null
[[ "$ACTION" == "splash" ]] || require_recorder_fps "$OUT_DIR/ref-video/raw.mp4" || exit 2

echo "  ✓ Original recorded"

# ── Phase 2: Record implementation ──
echo -e "${BOLD}▸ Recording implementation...${NC}"

if [[ "$ACTION" == "splash" ]]; then
  # Viewport parity: record BEFORE opening the URL to catch the
  # splash from t=0, with the viewport pinned on a blank page first (the
  # impl side once recorded at the session default and every frame pair
  # size-mismatched). Duration-validated retry via _splash_record.
  _splash_record "${SESSION}-impl" "$IMPL_URL" "$OUT_DIR/impl-video/raw.webm" impl || exit 2
else
  open_session_or_unmeasurable "${SESSION}-impl" "$IMPL_URL" || exit 2
  sleep "$PRE_ACTION_WAIT"
  agent-browser --session "${SESSION}-impl" set viewport "$VIEW_W" "$VIEW_H" 2>&1 | head -1
  preflight_capture_space "impl-selector" || exit 2
  if ! agent-browser --session "${SESSION}-impl" record start "$OUT_DIR/impl-video/raw.mp4" \
      ${RECORD_FPS_ARGS[@]+"${RECORD_FPS_ARGS[@]}"} 2>&1 | head -1; then
    echo "UNMEASURABLE: implementation recorder start failed" >&2
    exit 2
  fi
  if ! start_record_epoch "${SESSION}-impl" "$OUT_DIR/impl-video"; then
    agent-browser --session "${SESSION}-impl" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-impl" close >/dev/null 2>&1 || true
    exit 2
  fi
  wait_post_record_settle "${SESSION}-impl"
  if ! run_selector_setup "${SESSION}-impl" impl; then
    agent-browser --session "${SESSION}-impl" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-impl" close >/dev/null 2>&1 || true
    exit 2
  fi
  freeze_videos "${SESSION}-impl" impl
  mask_dynamic_selectors "${SESSION}-impl" impl
  _hide_canvas_for_action "${SESSION}-impl"
  if [ -n "$TARGET_ROI_SELECTOR" ]; then
    if ! capture_target_roi \
        "${SESSION}-impl" "$TARGET_ROI_SELECTOR" "$TARGET_MEASURE_SELECTOR" "$TARGET_ROI_IMPL_RAW" "$TARGET_ROI_FORCED_MATCH_INDEX" "$TARGET_ROI_FORCED_SCROLL_Y"; then
      echo -e "${RED}UNMEASURABLE: implementation ${TARGET_ACTION_KIND} target ROI capture failed${NC}"
      agent-browser --session "${SESSION}-impl" close 2>/dev/null
      exit 2
    fi
  fi
  sleep 2
  if ! perform_action \
      "${SESSION}-impl" "$ACTION" "$TARGET_ROI_IMPL_RAW" \
      "$OUT_DIR/impl-video/hover-action.raw.json" \
      "$OUT_DIR/impl-video/action-onset-seconds.txt"; then
    agent-browser --session "${SESSION}-impl" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-impl" close 2>/dev/null || true
    echo -e "${RED}UNMEASURABLE: implementation selector action was not verified${NC}"
    exit 2
  fi
  stop_record_with_receipt "${SESSION}-impl" "$OUT_DIR/impl-video/raw.mp4" || exit 2
fi

agent-browser --session "${SESSION}-impl" close 2>/dev/null

echo "  ✓ Implementation recorded"

# ── Phase 2.5: Record reference calibration (refcal, self-calibration only) ──
# A second, independent load of the SAME reference URL, replaying the exact
# forced match/scroll ref1 resolved so it targets the identical element/state.
# Any failure here is non-fatal to the primary comparison — calibration is an
# enhancement, so a refcal capture problem just falls back to the strict,
# uncalibrated verdict rather than aborting a run that otherwise measured
# cleanly.
if [[ "$SELF_CAL_ELIGIBLE" -eq 1 ]]; then
  echo -e "${BOLD}▸ Recording reference calibration (refcal)...${NC}"
  preflight_capture_space "refcal-selector" || exit 2
  TARGET_ROI_REFCAL_RAW="$OUT_DIR/refcal-video/target-roi-refcal.json"
  mkdir -p "$OUT_DIR/refcal-video"
  if ! { ab_open_recover "${SESSION}-refcal" "$ORIG_URL" refcal \
      && sleep "$PRE_ACTION_WAIT" \
      && agent-browser --session "${SESSION}-refcal" set viewport "$VIEW_W" "$VIEW_H" 2>&1 | head -1; }; then
    echo -e "${YELLOW}  ⚠ refcal navigation or viewport failed — continuing without self-calibration (strict verdict)${NC}"
    agent-browser --session "${SESSION}-refcal" close 2>/dev/null || true
    SELF_CAL_ELIGIBLE=0
  elif ! agent-browser --session "${SESSION}-refcal" record start "$OUT_DIR/refcal-video/raw.mp4" \
      ${RECORD_FPS_ARGS[@]+"${RECORD_FPS_ARGS[@]}"} 2>&1 | head -1; then
    echo -e "${YELLOW}  ⚠ refcal recorder start failed — continuing without self-calibration (strict verdict)${NC}"
    agent-browser --session "${SESSION}-refcal" close 2>/dev/null || true
    SELF_CAL_ELIGIBLE=0
  else
  REFCAL_EPOCH_READY=1
  start_record_epoch "${SESSION}-refcal" "$OUT_DIR/refcal-video" || REFCAL_EPOCH_READY=0
  [ "$REFCAL_EPOCH_READY" -eq 1 ] && wait_post_record_settle "${SESSION}-refcal"
  if [ "$REFCAL_EPOCH_READY" -eq 1 ] && ! run_selector_setup "${SESSION}-refcal" refcal; then
    agent-browser --session "${SESSION}-refcal" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-refcal" close >/dev/null 2>&1 || true
    exit 2
  fi
  freeze_videos "${SESSION}-refcal" refcal
  mask_dynamic_selectors "${SESSION}-refcal" refcal
  _hide_canvas_for_action "${SESSION}-refcal"
  if [ "$REFCAL_EPOCH_READY" -ne 1 ] || { [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ] && ! capture_target_roi \
      "${SESSION}-refcal" "$TARGET_ROI_SELECTOR" "$TARGET_MEASURE_SELECTOR" "$TARGET_ROI_REFCAL_RAW" \
      "$TARGET_ROI_FORCED_MATCH_INDEX" "$TARGET_ROI_FORCED_SCROLL_Y"; }; then
    echo -e "${YELLOW}  ⚠ refcal capture failed — continuing without self-calibration (strict verdict)${NC}"
    agent-browser --session "${SESSION}-refcal" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-refcal" close 2>/dev/null || true
    SELF_CAL_ELIGIBLE=0
  elif ! ( sleep 2; perform_action \
      "${SESSION}-refcal" "$ACTION" "$TARGET_ROI_REFCAL_RAW" \
      "$OUT_DIR/refcal-video/hover-action.raw.json" \
      "$OUT_DIR/refcal-video/action-onset-seconds.txt" ); then
    echo -e "${YELLOW}  ⚠ refcal action was not verified — continuing without self-calibration (strict verdict)${NC}"
    agent-browser --session "${SESSION}-refcal" record stop >/dev/null 2>&1 || true
    agent-browser --session "${SESSION}-refcal" close 2>/dev/null || true
    SELF_CAL_ELIGIBLE=0
  else
    stop_record_with_receipt "${SESSION}-refcal" "$OUT_DIR/refcal-video/raw.mp4" || exit 2
    # The clip around the action is judged for missing frames once it has been cut.
    if ! MOTION_JUDGED_ON_CLIP="${TARGET_ROI_SELECTOR:+1}" write_video_source_metadata "$OUT_DIR/refcal-video/raw.mp4" \
        "$OUT_DIR/refcal-video/source-metadata.json"; then
      echo "UNMEASURABLE: reference calibration live capture cadence does not support requested FPS" >&2
      exit 2
    fi
    agent-browser --session "${SESSION}-refcal" close 2>/dev/null
    echo "  ✓ Reference calibration recorded"
  fi
  fi
  if { [ "$SELECTOR_SETUP_ENABLED" -eq 1 ] || [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]; } && [ "$SELF_CAL_ELIGIBLE" -ne 1 ]; then
    echo "UNMEASURABLE: declared selector setup requires a successful refcal replay" >&2
    exit 2
  fi
fi

fi  # UI_CLONE_VMC_SKIP_RECORD

if ! prepare_target_roi_filters; then
  exit 2
fi

# ── Phase 3: Extract frames at 60fps ──
echo -e "${BOLD}▸ Extracting frames at ${FPS}fps...${NC}"

# The old `ffmpeg ... 2>/dev/null` swallowed extraction
# failures, so the PREVIOUS run's frames stayed in the frame dirs and the
# verdict silently compared stale frames against a fresh recording (run-3
# reported a byte-identical verdict to run-2 after an impl retime). Frame
# dirs are wiped BEFORE extraction, ffmpeg stderr is surfaced, a failed or
# empty extraction is a HARD error, and each frame dir is fingerprinted to
# its source recording so cross-run reuse is structurally impossible.
rm -f "$OUT_DIR/ref-frames/"*.png "$OUT_DIR/impl-frames/"*.png "$OUT_DIR/diff-frames/"*.png \
      "$OUT_DIR/ref-frames/.fingerprint" "$OUT_DIR/impl-frames/.fingerprint" \
      "$OUT_DIR/ref-frames/.first-change" "$OUT_DIR/impl-frames/.first-change" \
      "$OUT_DIR/ref-frames/.last-change" "$OUT_DIR/impl-frames/.last-change" 2>/dev/null || true

_video_md5() {
  python3 -c 'import hashlib,sys;print(hashlib.md5(open(sys.argv[1],"rb").read()).hexdigest())' "$1" 2>/dev/null || echo "unreadable"
}

_raw_video_path() {
  local side="$1" raw extension=mp4
  # The live splash recorder writes WebM; selector/custom actions write MP4.
  # Never fall back to another live artifact: it may belong to an earlier run.
  [ "$ACTION" != "splash" ] || extension=webm
  raw="$OUT_DIR/${side}-video/raw.$extension"
  if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" == "1" ]]; then
    local mp4="$OUT_DIR/${side}-video/raw.mp4"
    local webm="$OUT_DIR/${side}-video/raw.webm"
    if [ -s "$mp4" ] && [ -s "$webm" ]; then
      echo "UNMEASURABLE: $side has ambiguous pre-seeded MP4 and WebM recordings" >&2
      return 2
    fi
    if [ -s "$mp4" ]; then raw="$mp4"; else raw="$webm"; fi
  fi
  if [ ! -s "$raw" ]; then
    echo "UNMEASURABLE: $side recording is missing or empty: $raw" >&2
    return 2
  fi
  printf '%s\n' "$raw"
}

_selector_working_video() {
  local side="$1"
  local raw
  local working="$OUT_DIR/${side}-video/working.mkv"
  local receipt="$OUT_DIR/${side}-video/working-video.json"
  local fflog="$OUT_DIR/ffmpeg-trim-${side}.log"
  local raw_duration trim_start working_duration action_onset_file action_onset

  raw=$(_raw_video_path "$side") || return 2
  if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" != "1" ]] \
      && ! MOTION_JUDGED_ON_CLIP="${TARGET_ROI_SELECTOR:+1}" write_video_source_metadata \
        "$raw" "$OUT_DIR/${side}-video/source-metadata.json"; then
    echo "UNMEASURABLE: $side live capture cadence does not support requested FPS" >&2
    return 2
  fi
  [ -n "$TARGET_ROI_SELECTOR" ] || [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ] || { printf '%s\n' "$raw"; return 0; }
  if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" == "1" ]]; then
    printf '%s\n' "$raw"
    return 0
  fi

  raw_duration=$(_recorded_duration "$raw")
  if ! awk -v value="$raw_duration" 'BEGIN { exit !(value + 0 > 0) }'; then
    echo -e "${RED}UNMEASURABLE: selector ${side} recording duration is unavailable${NC}"
    return 2
  fi

  action_onset_file="$OUT_DIR/${side}-video/action-onset-seconds.txt"
  action_onset=$(cat "$action_onset_file" 2>/dev/null || true)
  if [[ ! "$action_onset" =~ ^[0-9]+([.][0-9]+)?$ ]] \
    || ! awk -v onset="$action_onset" -v duration="$raw_duration" \
      'BEGIN { exit !(onset + 0 > 0 && onset + 0 < duration + 0) }'; then
    echo -e "${RED}UNMEASURABLE: selector ${side} action onset cannot be aligned to the raw recording${NC}"
    return 2
  fi

  # Browser-side record stop/save may keep a variable orchestration tail after
  # the intended selector window. Preserve the raw recording for audit, but align the
  # bounded working clip to the measured action onset instead of assuming the
  # selector window begins at the action. Keep a short baseline
  # so target-local delta frames have a true pre-action source frame.
  trim_start=$(awk -v onset="$action_onset" -v baseline="$VIDEO_COMPARE_ACTION_BASELINE_SECONDS" '
    BEGIN {
      start = onset - baseline
      if (start < 0) start = 0
      printf "%.6f", start
    }
  ')
  [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ] || trim_start="$action_onset"
  # Keep the browser recording's native frame rate while trimming. The final
  # extraction below is the single place that resamples to $FPS; doing it here
  # as well inflated a 10fps selector recording to 60fps and encoded the same
  # duplicate frames twice.
  # A lossy intermediate can create GOP-boundary pixel changes after a control
  # has settled. Preserve decoded source pixels and monitor the disk floor.
  if ! guard_materialization "selector-trim-${side}" reserve "$raw" \
      ffmpeg -y -ss "$trim_start" -i "$raw" -t "$RECORD_WINDOW_DURATION" \
      -an -c:v ffv1 -level 3 \
      "$working" 2> "$fflog"; then
    echo -e "${RED}UNMEASURABLE: selector ${side} working WebM trim failed${NC}"
    echo "  ffmpeg stderr (tail):"
    tail -5 "$fflog" | sed 's/^/    /'
    return 2
  fi
  working_duration=$(_recorded_duration "$working")
  if ! awk -v value="$working_duration" -v record="$RECORD_WINDOW_DURATION" '
    BEGIN { exit !(value + 0 > 0 && value <= record + 0.25) }
  '; then
    echo -e "${RED}UNMEASURABLE: selector ${side} working WebM duration is outside the bounded tail (${working_duration}s)${NC}"
    return 2
  fi
  if [[ "$ACTION" == hover-and-out:* || "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]] \
    && ! awk -v value="$working_duration" -v record="$RECORD_WINDOW_DURATION" \
      'BEGIN { exit !(value + 0 >= record - 0.25) }'; then
    echo -e "${RED}UNMEASURABLE: selector ${side} recording ended before the hover exit window (${working_duration}s < ${RECORD_WINDOW_DURATION}s)${NC}"
    return 2
  fi
  python3 - "$receipt" "$raw" "$working" "$raw_duration" "$trim_start" "$working_duration" "$RECORD_WINDOW_DURATION" "$FPS" "$action_onset" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

receipt, raw, working, raw_duration, trim_start, working_duration, record_duration, fps, action_onset = sys.argv[1:]

def md5(path: str) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()

payload = {
    "schemaVersion": 1,
    "mode": "selector-action-aligned-working-video",
    "rawWebm": raw,
    "workingWebm": working,
    "workingCodec": "ffv1",
    "workingLossless": True,
    "rawMd5": md5(raw),
    "workingMd5": md5(working),
    "rawDurationSeconds": float(raw_duration),
    "trimStartSeconds": float(trim_start),
    "rawActionOnsetSeconds": float(action_onset),
    "actionOnsetSeconds": float(action_onset) - float(trim_start),
    "workingDurationSeconds": float(working_duration),
    "recordDurationSeconds": float(record_duration),
    "extractedFps": int(float(fps)),
}
Path(receipt).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
PY
  printf '%s\n' "$working"
}

build_target_roi_delta_frames() {
  local source_dir="$1"
  local delta_dir="$2"
  local blur="${3:-0}"
  [ "$#" -ge 4 ] || return 1
  local baseline_index="$4"
  local base frame out
  guard_materialization "$(basename "$delta_dir")" frames "$source_dir" || exit 2
  mkdir -p "$delta_dir"
  rm -f "$delta_dir"/f-*.png 2>/dev/null || true
  if [[ ! "$baseline_index" =~ ^[0-9]+$ ]] || [ "$baseline_index" -lt 1 ]; then
    return 1
  fi
  base=$(printf "%s/f-%06d.png" "$source_dir" "$baseline_index")
  [ -f "$base" ] || return 1
  for frame in "$source_dir"/f-*.png; do
    [ -f "$frame" ] || continue
    out="$delta_dir/$(basename "$frame")"
    if awk -v value="$blur" 'BEGIN { exit !(value + 0 > 0) }'; then
      if ! guard_materialization "$(basename "$delta_dir")" single "$frame" magick "$base" "$frame" \
          -compose difference -composite \
          -blur "0x${blur}" -define png:compression-level=1 "$out"; then
        return 1
      fi
    elif ! guard_materialization "$(basename "$delta_dir")" single "$frame" magick "$base" "$frame" -compose difference -composite \
        -define png:compression-level=1 "$out"; then
      return 1
    fi
  done
  [ "$(find "$delta_dir" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')" -gt 0 ]
}

_extract_frames() {
  local video="$1" frames_dir="$2" side="$3"
  local fflog="$OUT_DIR/ffmpeg-extract-${side}.log"
  local filter="fps=$FPS"
  # refcal is a second capture of the REFERENCE (self-calibration only —
  # splash never sets TARGET_ROI_REF_FILTER, so this is a no-op there), and
  # must be cropped identically to ref for the ref-vs-refcal SSIM series to
  # be comparing the same region.
  if { [ "$side" = "ref" ] || [ "$side" = "refcal" ]; } && [ -n "$TARGET_ROI_REF_FILTER" ]; then
    filter="$filter,$TARGET_ROI_REF_FILTER"
  elif [ "$side" = "impl" ] && [ -n "$TARGET_ROI_IMPL_FILTER" ]; then
    filter="$filter,$TARGET_ROI_IMPL_FILTER"
  fi
  # Bound one native frame at a time. Complete source cadence and resolution
  # are retained; byte-identical frames share storage through hardlinks.
  local scratch_bound
  scratch_bound=$(python3 - "$video" <<'PYBOUND'
import json
import subprocess
import sys
metadata = json.loads(subprocess.check_output([
    "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
    "stream=width,height", "-of", "json", sys.argv[1],
]))["streams"][0]
print(int(metadata["width"]) * int(metadata["height"]) * 8 + 65536)
PYBOUND
  ) || {
    echo "ERROR: ffmpeg frame extraction FAILED for $side recording (source probe failed)" >&2
    exit 2
  }
  if ! guard_materialization "${side}-extraction" reserve "$video" \
      python3 "${VIDEO_STREAM_HELPER:-$(dirname "${BASH_SOURCE[0]}")/lib/stream_video_frames.py}" \
        "$OUT_DIR" "$frames_dir" "$side" "$scratch_bound" \
        "${UI_CLONE_VMC_MIN_FREE_BYTES:-536870912}" \
        ffmpeg -v error -i "$video" -vf "$filter" -f image2pipe -c:v png -compression_level 9 -pred mixed pipe:1 2> "$fflog"; then
    echo -e "${RED}ERROR: ffmpeg frame extraction FAILED for $side recording${NC}"
    echo "  ffmpeg stderr (tail):"
    tail -5 "$fflog" | sed 's/^/    /'
    echo "  Hard error — a failed extraction must never fall through to a verdict on stale frames."
    exit 2
  fi
  local count
  count=$(find "$frames_dir" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')
  if [ "$count" -eq 0 ]; then
    echo -e "${RED}ERROR: ffmpeg produced 0 frames for $side recording${NC}"
    tail -5 "$fflog" | sed 's/^/    /'
    exit 2
  fi
  _video_md5 "$video" > "$frames_dir/.fingerprint"
}

build_target_roi_material_delta_frames() {
  local ref_delta_dir="$1"
  local impl_delta_dir="$2"
  local ref_out="$3"
  local impl_out="$4"
  local threshold="$5"
  local ref_offset="${6:-0}"
  local impl_offset="${7:-0}"
  local aligned_count="${8:-0}"
  local refcal_delta_dir="${9:-}"
  local refcal_out="${10:-}"
  local refcal_offset="${11:-0}"
  local ref_frame impl_frame refcal_frame ref_base impl_base refcal_base mask k

  guard_materialization "material-normalization" family "$ref_delta_dir" \
    "$impl_delta_dir" "$refcal_delta_dir" || exit 2

  mkdir -p "$ref_out" "$impl_out"
  rm -f "$ref_out"/f-*.png "$impl_out"/f-*.png "$ref_out"/.material-mask-*.png 2>/dev/null || true
  if [[ -n "$refcal_delta_dir" && -n "$refcal_out" ]]; then
    mkdir -p "$refcal_out"
    rm -f "$refcal_out"/f-*.png 2>/dev/null || true
  fi

  if [[ ! "$aligned_count" =~ ^[0-9]+$ ]] || [ "$aligned_count" -lt 1 ]; then
    return 1
  fi
  for k in $(seq 1 "$aligned_count"); do
    guard_materialization "material-normalization" reserve "$ref_delta_dir" || exit 2
    ref_base=$(printf "f-%06d.png" $((k + ref_offset)))
    impl_base=$(printf "f-%06d.png" $((k + impl_offset)))
    refcal_base=$(printf "f-%06d.png" $((k + refcal_offset)))
    ref_frame="$ref_delta_dir/$ref_base"
    impl_frame="$impl_delta_dir/$impl_base"
    [ -f "$ref_frame" ] || continue
    [ -f "$impl_frame" ] || continue
    mask="$ref_out/.material-mask-$(printf '%06d' "$k").png"

    # Union mask: keep a pixel when any ALIGNED side has material target-local delta.
    # This removes shared/static low-amplitude WebM residue without hiding
    # reference-only motion; one-sided material pixels remain in the mask. When
    # live self-calibration is active, all three comparisons must use the same
    # support or pair-specific masks can manufacture an SSIM difference.
    if [[ -n "$refcal_delta_dir" && -n "$refcal_out" ]]; then
      refcal_frame="$refcal_delta_dir/$refcal_base"
      [ -f "$refcal_frame" ] || continue
      if ! guard_materialization "material-mask" single "$ref_frame" magick "$ref_frame" "$impl_frame" \
          -alpha off -compose Lighten -composite \
          "$refcal_frame" -compose Lighten -composite \
          -separate -evaluate-sequence max \
          -threshold "$threshold" "$mask"; then
        return 1
      fi
    elif ! guard_materialization "material-mask" single "$ref_frame" magick "$ref_frame" "$impl_frame" \
      -alpha off -compose Lighten -composite \
      -separate -evaluate-sequence max \
      -threshold "$threshold" "$mask"; then
      return 1
    fi
    if ! guard_materialization "material-ref" single "$ref_frame" magick "$ref_frame" "$mask" -alpha off -compose Multiply -composite "$ref_out/$ref_base"; then
      return 1
    fi
    if ! guard_materialization "material-impl" single "$impl_frame" magick "$impl_frame" "$mask" -alpha off -compose Multiply -composite "$impl_out/$impl_base"; then
      return 1
    fi
    if [[ -n "$refcal_delta_dir" && -n "$refcal_out" ]] \
      && ! guard_materialization "material-refcal" single "$refcal_frame" magick "$refcal_frame" "$mask" -alpha off -compose Multiply -composite "$refcal_out/$refcal_base"; then
      return 1
    fi
    rm -f "$mask"
  done

  guard_materialization "material-normalization-complete" reserve "$ref_delta_dir" || exit 2
  [ "$(find "$ref_out" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')" -gt 0 ] \
    && [ "$(find "$impl_out" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')" -gt 0 ] \
    && { [[ -z "$refcal_delta_dir" || -z "$refcal_out" ]] \
      || [ "$(find "$refcal_out" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')" -gt 0 ]; }
}

target_dimensions_close() {
  python3 -c '
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
ref = data["ref"]["target"]
impl = data["impl"]["target"]
delta = max(
    abs(float(ref["width"]) - float(impl["width"])),
    abs(float(ref["height"]) - float(impl["height"])),
)
print(1 if delta <= 1.0 else 0)
' "$OUT_DIR/target-roi.json" 2>/dev/null || echo 0
}

target_material_rescue_eligible() {
  local selector="$1"
  local threshold="$2"
  local actual_rows="$3"
  local raw_rows="$4"
  local material_rows="$5"
  local material_fail="$6"
  local ref_first="$7"
  local ref_last="$8"
  local impl_first="$9"
  local impl_last="${10}"

  if [[ ! "$actual_rows" =~ ^[0-9]+$ || ! "$raw_rows" =~ ^[0-9]+$ \
        || ! "$material_rows" =~ ^[0-9]+$ || ! "$material_fail" =~ ^[0-9]+$ \
        || ! "$ref_first" =~ ^[0-9]+$ || ! "$ref_last" =~ ^[0-9]+$ \
        || ! "$impl_first" =~ ^[0-9]+$ || ! "$impl_last" =~ ^[0-9]+$ ]]; then
    return 1
  fi
  if [ "$actual_rows" -lt 1 ] \
    || [ "$raw_rows" -ne "$actual_rows" ] \
    || [ "$material_rows" -ne "$actual_rows" ] \
    || [ "$material_fail" -ne 0 ]; then
    return 1
  fi
  if { [ "$ref_first" -eq 1 ] && [ "$ref_last" -eq 1 ]; } \
    || { [ "$impl_first" -eq 1 ] && [ "$impl_last" -eq 1 ]; }; then
    return 1
  fi
  if [ "$(target_dimensions_close)" -ne 1 ]; then
    return 1
  fi
  python3 - \
    "$selector" \
    "$threshold" \
    "$OUT_DIR/ref-video/hover-action.raw.json" \
    "$OUT_DIR/impl-video/hover-action.raw.json" <<'PY'
import json
import sys
from pathlib import Path
from typing import Any, Optional

selector, threshold_text, ref_path, impl_path = sys.argv[1:]
try:
    float(threshold_text)
except ValueError:
    raise SystemExit(1)


def unwrap(value: Any) -> Any:
    for _ in range(4):
        if isinstance(value, dict):
            data = value.get("data")
            if isinstance(data, dict) and "result" in data:
                value = data["result"]
                continue
            return value
        if not isinstance(value, str):
            return value
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return None
    return value


def load(path: str) -> dict[str, Any]:
    try:
        value = unwrap(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValueError):
        raise SystemExit(1)
    if not isinstance(value, dict):
        raise SystemExit(1)
    return value


def receipt_ok(receipt: dict[str, Any]) -> bool:
    if receipt.get("found") is not True:
        return False
    if receipt.get("hovered") is not True:
        return False
    if receipt.get("pointerReachable") is not True:
        return False
    if receipt.get("selector") != selector:
        return False
    match_index = receipt.get("matchIndex")
    if not isinstance(match_index, int) or isinstance(match_index, bool) or match_index < 0:
        return False
    proof = receipt.get("hoverProof")
    if not isinstance(proof, dict):
        return False
    if proof.get("done") is not True:
        return False
    if proof.get("pointerObserved") is not True:
        return False
    if proof.get("rafObserved") is not True:
        return False
    if proof.get("selector") != selector:
        return False
    if proof.get("matchIndex") != match_index:
        return False
    changed = proof.get("changedStyleKeys")
    if not isinstance(changed, list):
        return False
    if proof.get("done") is not True:
        return False
    if not isinstance(proof.get("maxActiveAnimationCount"), int) or isinstance(proof.get("maxActiveAnimationCount"), bool):
        return False
    if proof["maxActiveAnimationCount"] < 1:
        return False
    for key in ("firstPointerEvent", "firstCommitRaf", "firstHoverRaf"):
        if not isinstance(proof.get(key), (int, float)) or isinstance(proof.get(key), bool):
            return False
    if proof["firstCommitRaf"] < proof["firstPointerEvent"]:
        return False
    if proof["firstHoverRaf"] < proof["firstPointerEvent"]:
        return False
    return any(key in {"backgroundColor", "color", "borderTopColor", "borderRightColor", "borderBottomColor", "borderLeftColor"} for key in changed)


def duration_seconds(value: Any) -> float:
    if not isinstance(value, str):
        return 0.0
    raw = value.strip()
    try:
        if raw.endswith("ms"):
            return float(raw[:-2]) / 1000
        if raw.endswith("s"):
            return float(raw[:-1])
        return float(raw)
    except ValueError:
        return 0.0


def material_keys(receipt: dict[str, Any]) -> list[str]:
    proof = receipt["hoverProof"]
    return sorted(
        key
        for key in proof["changedStyleKeys"]
        if key in {"backgroundColor", "color", "borderTopColor", "borderRightColor", "borderBottomColor", "borderLeftColor"}
    )


def watched_endpoint(receipt: dict[str, Any], phase: str, keys: list[str]) -> Optional[dict[str, Any]]:
    proof = receipt["hoverProof"]
    payload = proof.get(phase)
    if not isinstance(payload, dict):
        return None
    watched = payload.get("watchedStyle")
    if not isinstance(watched, dict):
        return None
    return {key: watched.get(key) for key in keys}


def transition_contract(receipt: dict[str, Any]) -> Optional[dict[str, Any]]:
    transition = receipt.get("transition")
    if not isinstance(transition, dict):
        return None
    contract = {
        "property": transition.get("property"),
        "duration": transition.get("duration"),
        "delay": transition.get("delay"),
        "timingFunction": transition.get("timingFunction"),
    }
    if not all(isinstance(value, str) for value in contract.values()):
        return None
    return contract


def split_css_list(value: str) -> list[str]:
    return [part.strip().lower() for part in value.split(",") if part.strip()]


def repeated_item(values: list[str], index: int) -> str:
    if not values:
        return ""
    return values[index % len(values)]


def transitioned_names_for_key(key: str) -> set[str]:
    mapping = {
        "backgroundColor": {"background-color", "background"},
        "color": {"color"},
        "borderTopColor": {"border-top-color", "border-color"},
        "borderRightColor": {"border-right-color", "border-color"},
        "borderBottomColor": {"border-bottom-color", "border-color"},
        "borderLeftColor": {"border-left-color", "border-color"},
    }
    return mapping.get(key, set())


def material_key_has_positive_transition(receipt: dict[str, Any], key: str) -> bool:
    contract = transition_contract(receipt)
    if contract is None:
        return False
    properties = split_css_list(contract["property"])
    durations = split_css_list(contract["duration"])
    if not properties or not durations:
        return False
    targets = transitioned_names_for_key(key)
    for index, prop in enumerate(properties):
        duration = repeated_item(durations, index)
        if duration_seconds(duration) <= 0:
            continue
        if prop == "all" or prop in targets:
            return True
    return False


ref = load(ref_path)
impl = load(impl_path)
if not receipt_ok(ref) or not receipt_ok(impl):
    raise SystemExit(1)
if ref.get("matchIndex") != impl.get("matchIndex"):
    raise SystemExit(1)
if ref.get("matchCount") != impl.get("matchCount"):
    raise SystemExit(1)
ref_keys = material_keys(ref)
impl_keys = material_keys(impl)
if not ref_keys or ref_keys != impl_keys:
    raise SystemExit(1)
ref_endpoints: dict[str, dict[str, Any]] = {}
for phase in ("initial", "final"):
    ref_endpoint = watched_endpoint(ref, phase, ref_keys)
    impl_endpoint = watched_endpoint(impl, phase, ref_keys)
    if ref_endpoint is None or impl_endpoint is None or ref_endpoint != impl_endpoint:
        raise SystemExit(1)
    ref_endpoints[phase] = ref_endpoint
if ref_endpoints["initial"] == ref_endpoints["final"]:
    raise SystemExit(1)
if transition_contract(ref) != transition_contract(impl):
    raise SystemExit(1)
if not any(
    material_key_has_positive_transition(ref, key)
    and material_key_has_positive_transition(impl, key)
    for key in ref_keys
):
    raise SystemExit(1)
PY
}

build_target_roi_timing_delta_frames() {
  local source_dir="$1"
  local out_dir="$2"
  local threshold="$3"
  local padding="${4:-0}"
  local plan="${5:-}" side="${6:-ref}" target_rect="${7:-}"
  local geometry=""
  local frame base dimensions width height inner_width inner_height magick_args=()

  guard_materialization "$(basename "$out_dir")" frames "$source_dir" || exit 2

  mkdir -p "$out_dir"
  rm -f "$out_dir"/f-*.png 2>/dev/null || true
  if [ -n "$plan" ]; then
    # Viewport clamping makes nominal padding asymmetric. Derive the timing
    # footprint from the actual target and the crop used to extract this side.
    if ! geometry=$(python3 - "$plan" "$side" "$target_rect" "${ROI_HELPER:-}" <<'PY_CROP'
import json
import math
import runpy
import sys
from pathlib import Path

try:
    region = json.loads(Path(sys.argv[1]).read_text())[sys.argv[2]]
    crop, target = region["crop"], region["target"]
    if sys.argv[3]:
        target = runpy.run_path(sys.argv[4])["load_target_rect"](Path(sys.argv[3]))
    # Keep every pixel intersecting the target, clipped to the captured image.
    x = max(0, math.floor(target["x"] - crop["x"]))
    y = max(0, math.floor(target["y"] - crop["y"]))
    right = min(crop["width"], math.ceil(target["x"] + target["width"] - crop["x"]))
    bottom = min(crop["height"], math.ceil(target["y"] + target["height"] - crop["y"]))
    if right <= x or bottom <= y:
        raise ValueError("target does not intersect captured crop")
    print(f"{right - x}x{bottom - y}+{x}+{y}")
except (KeyError, TypeError, ValueError, OSError) as exc:
    print(f"target timing crop failed: {exc}", file=sys.stderr)
    raise SystemExit(1)
PY_CROP
    ); then
      return 1
    fi
  fi
  for frame in "$source_dir"/f-*.png; do
    [ -f "$frame" ] || continue
    base="$(basename "$frame")"
    # Keep the command array non-empty so nounset-safe expansion works on
    # Bash 3.2 and Bash 5.x even when padding is disabled.
    magick_args=("$frame")
    if [ -n "$geometry" ]; then
      magick_args+=(-crop "$geometry" +repage)
    elif [[ "$padding" =~ ^[0-9]+$ ]] && [ "$padding" -gt 0 ]; then
      dimensions=$(identify -format '%w %h' "$frame" 2>/dev/null || echo "0 0")
      read -r width height <<< "$dimensions"
      inner_width=$((width - 2 * padding))
      inner_height=$((height - 2 * padding))
      if [ "$inner_width" -gt 0 ] && [ "$inner_height" -gt 0 ]; then
        magick_args+=(-crop "${inner_width}x${inner_height}+${padding}+${padding}" +repage)
      fi
    fi
    # Apply a side-local material mask. Timing must not borrow support from the
    # other side at an unrelated absolute timestamp; ref/impl action onsets are
    # measured independently and aligned only after each arc is detected. The
    # timing signal excludes ROI padding so a high-contrast animated backdrop
    # outside the actual control cannot extend a small hover arc.
    if ! guard_materialization "$(basename "$out_dir")" single "$frame" magick "${magick_args[@]}" \
        \( +clone -alpha off -separate -evaluate-sequence max \
          -threshold "$threshold" \) \
        -alpha off -compose Multiply -composite \
        -define png:compression-level=1 "$out_dir/$base"; then
      return 1
    fi
  done
  [ "$(find "$out_dir" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')" -gt 0 ]
}

REF_VIDEO_SOURCE=$(_selector_working_video ref) || exit 2
IMPL_VIDEO_SOURCE=$(_selector_working_video impl) || exit 2

# Full-frame coordinates must agree before CSS-coordinate ROI cropping can
# discard the evidence of a recorder viewport mismatch. Include raw sources
# as well as trimmed working videos; neither is resized to make them agree.
REF_RAW_VIDEO_SOURCE=$(_raw_video_path ref) || exit 2
IMPL_RAW_VIDEO_SOURCE=$(_raw_video_path impl) || exit 2
GEOMETRY_SOURCES=("$REF_RAW_VIDEO_SOURCE" "$IMPL_RAW_VIDEO_SOURCE" "$REF_VIDEO_SOURCE" "$IMPL_VIDEO_SOURCE")
if [[ "$SELF_CAL_ELIGIBLE" -eq 1 ]] && REFCAL_RAW_VIDEO_SOURCE=$(_raw_video_path refcal 2>/dev/null); then
  GEOMETRY_SOURCES+=("$REFCAL_RAW_VIDEO_SOURCE")
fi
validate_recording_geometry "${GEOMETRY_SOURCES[@]}" || exit 2

_extract_frames "$REF_VIDEO_SOURCE" "$OUT_DIR/ref-frames" ref
_extract_frames "$IMPL_VIDEO_SOURCE" "$OUT_DIR/impl-frames" impl

REFCAL_AVAILABLE=0
if [[ "$SELF_CAL_ELIGIBLE" -eq 1 ]] \
    && _raw_video_path refcal >/dev/null 2>&1; then
  rm -f "$OUT_DIR/refcal-frames/"*.png "$OUT_DIR/refcal-frames/.fingerprint" \
        "$OUT_DIR/refcal-frames/.first-change" "$OUT_DIR/refcal-frames/.last-change" 2>/dev/null || true
  mkdir -p "$OUT_DIR/refcal-frames"
  # Best-effort: any extraction problem here just drops self-calibration for
  # this run rather than failing a comparison that otherwise measured
  # cleanly. _extract_frames calls `exit` on failure by design (a failed
  # extraction must never fall through to a verdict on stale ref/impl
  # frames) — run it in a subshell here so that exit only ends the subshell,
  # not this whole comparison.
  if REFCAL_VIDEO_SOURCE=$(_selector_working_video refcal 2>/dev/null) \
      && { [ -z "$TARGET_ROI_SELECTOR" ] || write_video_source_metadata "$REFCAL_VIDEO_SOURCE" \
        "$OUT_DIR/refcal-video/source-metadata.json" >/dev/null 2>&1; } \
      && ( _extract_frames "$REFCAL_VIDEO_SOURCE" "$OUT_DIR/refcal-frames" refcal ) \
        >/dev/null 2>&1; then
    REFCAL_AVAILABLE=1
  else
    stop_on_resource_receipt
    echo -e "${YELLOW}  ⚠ refcal frame extraction failed — continuing without self-calibration (strict verdict)${NC}"
  fi
fi

if [ -n "$TARGET_ROI_SELECTOR" ]; then
  if ! write_video_source_metadata "$REF_VIDEO_SOURCE" "$OUT_DIR/ref-video/source-metadata.json" \
    || ! write_video_source_metadata "$IMPL_VIDEO_SOURCE" "$OUT_DIR/impl-video/source-metadata.json"; then
    echo -e "${RED}UNMEASURABLE: the clip around the action has no usable source cadence, or frames are missing while it moves${NC}"
    exit 2
  fi
  if ! python3 - "$OUT_DIR/ref-video/source-metadata.json" "$OUT_DIR/impl-video/source-metadata.json" <<'PY'
import json
import sys

ref = json.load(open(sys.argv[1], encoding="utf-8"))
impl = json.load(open(sys.argv[2], encoding="utf-8"))
fields = (
    "rFrameRate",
    "avgFrameRate",
    "sourceFps",
    "cfr",
    "extractedFps",
    "sourceToExtractedRatio",
)
if any(ref.get(field) != impl.get(field) for field in fields):
    raise SystemExit(1)
PY
  then
    echo -e "${RED}UNMEASURABLE: ref/impl raw WebM source cadence differs${NC}"
    exit 2
  fi
fi

# Fingerprint validation: the frames being compared must come from THIS
# run's recordings. (In-process this is guaranteed by the wipe above; the
# check protects manual phase re-runs and future refactors.)
for SIDE in ref impl; do
  FP_FILE="$OUT_DIR/${SIDE}-frames/.fingerprint"
  case "$SIDE" in
    ref) CUR_FP="$(_video_md5 "$REF_VIDEO_SOURCE")" ;;
    impl) CUR_FP="$(_video_md5 "$IMPL_VIDEO_SOURCE")" ;;
    *) CUR_FP="unreadable" ;;
  esac
  if [ ! -f "$FP_FILE" ] || [ "$(cat "$FP_FILE")" != "$CUR_FP" ]; then
    echo -e "${RED}ERROR: ${SIDE}-frames fingerprint does not match the current recording — stale frames${NC}"
    exit 2
  fi
done

REF_COUNT=$(find "$OUT_DIR/ref-frames" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')
IMPL_COUNT=$(find "$OUT_DIR/impl-frames" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')
MIN_COUNT=$((REF_COUNT < IMPL_COUNT ? REF_COUNT : IMPL_COUNT))

echo "  Ref frames: $REF_COUNT, Impl frames: $IMPL_COUNT, Comparing: $MIN_COUNT"

if [[ "$MIN_COUNT" -eq 0 ]]; then
  echo -e "${RED}ERROR: No frames to compare${NC}"
  exit 2
fi

# ── Phase 3.5: Timing analysis (always runs) ──
echo -e "${BOLD}▸ Analyzing transition timing...${NC}"

# Timing analysis + first-change index live in a sourceable lib so the
# synthetic-frame regression tests can drive them directly.
# shellcheck source=lib/frame-align.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/frame-align.sh"

REF_TIMING_SEARCH_START=1
IMPL_TIMING_SEARCH_START=1
REF_ACTION_ONSET_SECONDS=""
IMPL_ACTION_ONSET_SECONDS=""
REF_ACTION_ONSET_RAW_SECONDS=""
IMPL_ACTION_ONSET_RAW_SECONDS=""
ACTION_ONSET_DERIVED_FROM_RETAINED_TAIL=false
if [ -n "$TARGET_ROI_SELECTOR" ]; then
  if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" == "1" ]]; then
    REF_ACTION_ONSET_SECONDS="${VIDEO_COMPARE_REF_ACTION_ONSET_SECONDS:-${VIDEO_COMPARE_ACTION_ONSET_SECONDS:-}}"
    IMPL_ACTION_ONSET_SECONDS="${VIDEO_COMPARE_IMPL_ACTION_ONSET_SECONDS:-${VIDEO_COMPARE_ACTION_ONSET_SECONDS:-}}"
  else
    REF_ACTION_ONSET_SECONDS=$(cat "$OUT_DIR/ref-video/action-onset-seconds.txt" 2>/dev/null || true)
    IMPL_ACTION_ONSET_SECONDS=$(cat "$OUT_DIR/impl-video/action-onset-seconds.txt" 2>/dev/null || true)
  fi
  for ACTION_ONSET_SECONDS in "$REF_ACTION_ONSET_SECONDS" "$IMPL_ACTION_ONSET_SECONDS"; do
    if [[ ! "$ACTION_ONSET_SECONDS" =~ ^[0-9]+([.][0-9]+)?$ ]] \
      || ! awk -v seconds="$ACTION_ONSET_SECONDS" \
        'BEGIN { exit !(seconds + 0 > 0) }'; then
      echo -e "${RED}UNMEASURABLE: selector action onset must be an explicit positive number${NC}"
      echo "  Set VIDEO_COMPARE_ACTION_ONSET_SECONDS for skip-record evidence."
      exit 2
    fi
  done
  REF_ACTION_ONSET_RAW_SECONDS="$REF_ACTION_ONSET_SECONDS"
  IMPL_ACTION_ONSET_RAW_SECONDS="$IMPL_ACTION_ONSET_SECONDS"
  if [[ "${UI_CLONE_VMC_SKIP_RECORD:-0}" != "1" ]]; then
    REF_ACTION_ONSET_SECONDS=$(python3 -c \
      'import json,sys; print("%.6f" % json.load(open(sys.argv[1], encoding="utf-8"))["actionOnsetSeconds"])' \
      "$OUT_DIR/ref-video/working-video.json") || {
      echo -e "${RED}UNMEASURABLE: aligned reference action onset is unavailable${NC}"
      exit 2
    }
    IMPL_ACTION_ONSET_SECONDS=$(python3 -c \
      'import json,sys; print("%.6f" % json.load(open(sys.argv[1], encoding="utf-8"))["actionOnsetSeconds"])' \
      "$OUT_DIR/impl-video/working-video.json") || {
      echo -e "${RED}UNMEASURABLE: aligned implementation action onset is unavailable${NC}"
      exit 2
    }
  fi
  _normalize_selector_action_onset() {
    local seconds="$1"
    local frame_count="$2"
    local fps="$3"
    local record_duration="$4"
    python3 - "$seconds" "$frame_count" "$fps" "$record_duration" <<'PY'
import math
import sys

try:
    seconds = float(sys.argv[1])
    frame_count = int(sys.argv[2])
    fps = float(sys.argv[3])
    record_duration = float(sys.argv[4])
except Exception:
    raise SystemExit(2)
if not (
    math.isfinite(seconds)
    and math.isfinite(fps)
    and math.isfinite(record_duration)
    and seconds > 0
    and frame_count > 0
    and fps > 0
    and record_duration > 0
):
    raise SystemExit(2)
if int(seconds * fps) + 1 <= frame_count:
    print(f"{seconds:.6f}\t0")
    raise SystemExit(0)
video_duration = frame_count / fps
derived = max(0.0, video_duration - record_duration)
if int(derived * fps) + 1 < 1 or int(derived * fps) + 1 > frame_count:
    raise SystemExit(2)
print(f"{derived:.6f}\t1")
PY
  }
  _ref_normalized=$(_normalize_selector_action_onset "$REF_ACTION_ONSET_SECONDS" "$REF_COUNT" "$FPS" "$RECORD_WINDOW_DURATION") || {
    echo -e "${RED}UNMEASURABLE: selector action onset cannot be mapped into retained ref video timeline${NC}"
    exit 2
  }
  _impl_normalized=$(_normalize_selector_action_onset "$IMPL_ACTION_ONSET_SECONDS" "$IMPL_COUNT" "$FPS" "$RECORD_WINDOW_DURATION") || {
    echo -e "${RED}UNMEASURABLE: selector action onset cannot be mapped into retained impl video timeline${NC}"
    exit 2
  }
  IFS=$'\t' read -r REF_ACTION_ONSET_SECONDS _ref_onset_derived <<< "$_ref_normalized"
  IFS=$'\t' read -r IMPL_ACTION_ONSET_SECONDS _impl_onset_derived <<< "$_impl_normalized"
  if [ "$_ref_onset_derived" = "1" ] || [ "$_impl_onset_derived" = "1" ]; then
    if [ "$_ref_onset_derived" != "$_impl_onset_derived" ]; then
      echo -e "${RED}UNMEASURABLE: selector action onset mapping differs between ref and impl retained videos${NC}"
      exit 2
    fi
    ACTION_ONSET_DERIVED_FROM_RETAINED_TAIL=true
    echo "  Selector action onset exceeded retained video timeline; derived onset from retained video tail (record duration ${RECORD_WINDOW_DURATION}s)"
  fi
  REF_TIMING_SEARCH_START=$(awk -v seconds="$REF_ACTION_ONSET_SECONDS" -v fps="$FPS" '
    BEGIN {
      printf "%d", int((seconds + 0) * (fps + 0)) + 1
    }
  ')
  IMPL_TIMING_SEARCH_START=$(awk -v seconds="$IMPL_ACTION_ONSET_SECONDS" -v fps="$FPS" '
    BEGIN {
      printf "%d", int((seconds + 0) * (fps + 0)) + 1
    }
  ')
  echo "  Selector action timing floors: ref frame $REF_TIMING_SEARCH_START (${REF_ACTION_ONSET_SECONDS}s), impl frame $IMPL_TIMING_SEARCH_START (${IMPL_ACTION_ONSET_SECONDS}s)"
fi

TARGET_REF_DELTA_BASELINE_FRAME=1
TARGET_IMPL_DELTA_BASELINE_FRAME=1
COMPARE_REF_FRAMES="$OUT_DIR/ref-frames"
COMPARE_IMPL_FRAMES="$OUT_DIR/impl-frames"
COMPARE_REFCAL_FRAMES="$OUT_DIR/refcal-frames"
TIMING_REF_FRAMES="$OUT_DIR/ref-frames"
TIMING_IMPL_FRAMES="$OUT_DIR/impl-frames"
if [ -n "$TARGET_ROI_SELECTOR" ]; then
  if [ "$REF_TIMING_SEARCH_START" -gt 1 ]; then
    TARGET_REF_DELTA_BASELINE_FRAME=$((REF_TIMING_SEARCH_START - 1))
  fi
  if [ "$IMPL_TIMING_SEARCH_START" -gt 1 ]; then
    TARGET_IMPL_DELTA_BASELINE_FRAME=$((IMPL_TIMING_SEARCH_START - 1))
  fi
  TARGET_REF_DELTA_BASELINE_NAME=$(printf "f-%06d.png" "$TARGET_REF_DELTA_BASELINE_FRAME")
  TARGET_IMPL_DELTA_BASELINE_NAME=$(printf "f-%06d.png" "$TARGET_IMPL_DELTA_BASELINE_FRAME")
  if [ ! -f "$OUT_DIR/ref-frames/$TARGET_REF_DELTA_BASELINE_NAME" ] \
    || [ ! -f "$OUT_DIR/impl-frames/$TARGET_IMPL_DELTA_BASELINE_NAME" ]; then
    echo -e "${RED}UNMEASURABLE: pre-action target ROI baseline frame is missing${NC}"
    echo "  Expected: ref $TARGET_REF_DELTA_BASELINE_NAME, impl $TARGET_IMPL_DELTA_BASELINE_NAME"
    exit 2
  fi

  COMPARE_REF_FRAMES="$OUT_DIR/ref-delta-frames"
  COMPARE_IMPL_FRAMES="$OUT_DIR/impl-delta-frames"
  TIMING_REF_FRAMES="$OUT_DIR/ref-delta-timing-frames"
  TIMING_IMPL_FRAMES="$OUT_DIR/impl-delta-timing-frames"
  echo -e "${BOLD}▸ Normalizing selector frames to target-local deltas...${NC}"
  if ! build_target_roi_delta_frames \
      "$OUT_DIR/ref-frames" "$COMPARE_REF_FRAMES" \
      "0" "$TARGET_REF_DELTA_BASELINE_FRAME" \
    || ! build_target_roi_delta_frames \
      "$OUT_DIR/impl-frames" "$COMPARE_IMPL_FRAMES" \
      "0" "$TARGET_IMPL_DELTA_BASELINE_FRAME" \
    || ! build_target_roi_timing_delta_frames \
      "$COMPARE_REF_FRAMES" "$TIMING_REF_FRAMES" \
      "$VIDEO_COMPARE_TARGET_TIMING_NOISE_THRESHOLD" "$TARGET_ROI_PADDING" "$TARGET_ROI_PLAN" ref \
    || ! build_target_roi_timing_delta_frames \
      "$COMPARE_IMPL_FRAMES" "$TIMING_IMPL_FRAMES" \
      "$VIDEO_COMPARE_TARGET_TIMING_NOISE_THRESHOLD" "$TARGET_ROI_PADDING" "$TARGET_ROI_PLAN" impl; then
    echo -e "${RED}UNMEASURABLE: target ROI delta normalization failed${NC}"
    exit 2
  fi
  echo "  Target delta baselines: ref $TARGET_REF_DELTA_BASELINE_NAME, impl $TARGET_IMPL_DELTA_BASELINE_NAME"

  # Self-calibration: refcal must be normalized to target-local deltas the
  # SAME WAY ref is, using ref's own baseline frame index (refcal shares
  # ref's action/timing, so its pre-action baseline is expected at the same
  # offset) — comparing a delta-normalized ref frame against a RAW refcal
  # frame would measure the baseline-subtraction itself, not genuine
  # ref-vs-ref noise. Best-effort: any failure here just drops calibration.
  COMPARE_REFCAL_FRAMES="$OUT_DIR/refcal-frames"
  if [[ "${REFCAL_AVAILABLE:-0}" -eq 1 ]]; then
    COMPARE_REFCAL_FRAMES="$OUT_DIR/refcal-delta-frames"
    if ! build_target_roi_delta_frames \
        "$OUT_DIR/refcal-frames" "$COMPARE_REFCAL_FRAMES" \
        "0" "$TARGET_REF_DELTA_BASELINE_FRAME"; then
      echo -e "${YELLOW}  ⚠ refcal delta normalization failed — continuing without self-calibration (strict verdict)${NC}"
      REFCAL_AVAILABLE=0
    fi
  fi
fi

# Selector timing runs on the same union material-motion support used by the
# bounded static-foreground rescue. This prevents low-amplitude WebM residue
# from extending the measured arc, while reference-only material motion remains
# in both timing masks and therefore cannot be hidden by a static implementation.
FRAME_CHANGE_CLUSTER_GAP_FRAMES="$VIDEO_COMPARE_TARGET_TIMING_CLUSTER_GAP_FRAMES" \
  analyze_timing "$TIMING_REF_FRAMES" "Original" "$REF_TIMING_SEARCH_START"
FRAME_CHANGE_CLUSTER_GAP_FRAMES="$VIDEO_COMPARE_TARGET_TIMING_CLUSTER_GAP_FRAMES" \
  analyze_timing "$TIMING_IMPL_FRAMES" "Implementation" "$IMPL_TIMING_SEARCH_START"
if [ -n "$TARGET_ROI_SELECTOR" ]; then
  cp "$TIMING_REF_FRAMES/.first-change" "$OUT_DIR/ref-frames/.first-change"
  cp "$TIMING_REF_FRAMES/.last-change" "$OUT_DIR/ref-frames/.last-change"
  cp "$TIMING_IMPL_FRAMES/.first-change" "$OUT_DIR/impl-frames/.first-change"
  cp "$TIMING_IMPL_FRAMES/.last-change" "$OUT_DIR/impl-frames/.last-change"
fi

# Self-calibration: refcal's timing basis must match ref's exactly (same
# union material-motion support, same search-start frame) or its arc is not
# comparable to ref's arc at all.
if [[ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]]; then
  if [ "$REFCAL_AVAILABLE" -ne 1 ]; then
    echo "UNMEASURABLE: scroll-input reference calibration capture is missing" >&2
    exit 2
  fi
  analyze_timing "$OUT_DIR/refcal-frames" "Reference calibration" 1
  if [ "$(cat "$OUT_DIR/ref-frames/.first-change")" -eq 1 ] && [ "$(cat "$OUT_DIR/ref-frames/.last-change")" -eq 1 ]; then
    echo "UNMEASURABLE: reference scroll input produced no visible change" >&2
    exit 2
  fi
elif [[ "${REFCAL_AVAILABLE:-0}" -eq 1 ]]; then
  TIMING_REFCAL_FRAMES="$OUT_DIR/refcal-delta-timing-frames"
  if build_target_roi_timing_delta_frames \
      "$COMPARE_REFCAL_FRAMES" "$TIMING_REFCAL_FRAMES" \
      "$VIDEO_COMPARE_TARGET_TIMING_NOISE_THRESHOLD" "$TARGET_ROI_PADDING" "$TARGET_ROI_PLAN" ref "$TARGET_ROI_REFCAL_RAW"; then
    FRAME_CHANGE_CLUSTER_GAP_FRAMES="$VIDEO_COMPARE_TARGET_TIMING_CLUSTER_GAP_FRAMES" \
      analyze_timing "$TIMING_REFCAL_FRAMES" "Reference calibration" "$REF_TIMING_SEARCH_START"
    cp "$TIMING_REFCAL_FRAMES/.first-change" "$OUT_DIR/refcal-frames/.first-change"
    cp "$TIMING_REFCAL_FRAMES/.last-change" "$OUT_DIR/refcal-frames/.last-change"
  else
    echo -e "${YELLOW}  ⚠ refcal timing normalization failed — continuing without self-calibration (strict verdict)${NC}"
    REFCAL_AVAILABLE=0
  fi
fi

# Selector comparisons must prove that the reference interaction produced a
# visible state change. Otherwise target-local delta frames are all black and
# ref/impl can vacuously score 1.0 even when hover never reached the recorder.
if [ -n "$TARGET_ROI_SELECTOR" ]; then
  TARGET_REF_FC=$(cat "$OUT_DIR/ref-frames/.first-change" 2>/dev/null || echo 1)
  TARGET_REF_LC=$(cat "$OUT_DIR/ref-frames/.last-change" 2>/dev/null || echo 1)
  if [ "$TARGET_REF_FC" -eq 1 ] && [ "$TARGET_REF_LC" -eq 1 ]; then
    echo -e "${RED}UNMEASURABLE: reference selector interaction produced no visible target-local change above the alignment threshold${NC}"
    echo "  Inspect small-area activity in $TIMING_REF_FRAMES/.timing-clusters.json before choosing a tighter target."
    echo "  Selector: $TARGET_ROI_SELECTOR"
    if [ "$TARGET_MEASURE_SELECTOR" != "$TARGET_ROI_SELECTOR" ]; then
      echo "  Measured over: $TARGET_MEASURE_SELECTOR — widening the measured element cannot help when nothing in it changes after the action"
    fi
    echo "  Re-run after confirming the browser hover/click state reaches the recorder."
    exit 2
  fi
fi

if [ -n "$TARGET_ROI_SELECTOR" ]; then
  if ! python3 - \
      "$TARGET_ROI_PLAN" \
      "$TARGET_REF_DELTA_BASELINE_FRAME" \
      "$TARGET_IMPL_DELTA_BASELINE_FRAME" \
      "$TARGET_REF_DELTA_BASELINE_NAME" \
      "$TARGET_IMPL_DELTA_BASELINE_NAME" \
      "$REF_ACTION_ONSET_SECONDS" \
      "$IMPL_ACTION_ONSET_SECONDS" \
      "$REF_ACTION_ONSET_RAW_SECONDS" \
      "$IMPL_ACTION_ONSET_RAW_SECONDS" \
      "$ACTION_ONSET_DERIVED_FROM_RETAINED_TAIL" \
      "$FPS" \
      "$OUT_DIR/ref-frames/.fingerprint" \
      "$OUT_DIR/impl-frames/.fingerprint" <<'PY'
import json
import math
import os
import sys
from pathlib import Path

try:
    (
        plan_path,
        ref_baseline_frame,
        impl_baseline_frame,
        ref_baseline_name,
        impl_baseline_name,
        ref_onset_seconds,
        impl_onset_seconds,
        ref_raw_onset_seconds,
        impl_raw_onset_seconds,
        onset_derived_from_retained_tail,
        fps,
        ref_fingerprint_path,
        impl_fingerprint_path,
    ) = sys.argv[1:]
    path = Path(plan_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    ref_baseline_frame = int(ref_baseline_frame)
    impl_baseline_frame = int(impl_baseline_frame)
    ref_onset_seconds = float(ref_onset_seconds)
    impl_onset_seconds = float(impl_onset_seconds)
    ref_raw_onset_seconds = float(ref_raw_onset_seconds)
    impl_raw_onset_seconds = float(impl_raw_onset_seconds)
    fps = float(fps)
    if (
        not isinstance(payload, dict)
        or payload.get("status") != "pass"
        or ref_baseline_frame < 1
        or impl_baseline_frame < 1
        or not math.isfinite(ref_onset_seconds)
        or ref_onset_seconds < 0
        or not math.isfinite(impl_onset_seconds)
        or impl_onset_seconds < 0
        or not math.isfinite(ref_raw_onset_seconds)
        or ref_raw_onset_seconds <= 0
        or not math.isfinite(impl_raw_onset_seconds)
        or impl_raw_onset_seconds <= 0
        or not math.isfinite(fps)
        or fps <= 0
    ):
        raise ValueError("invalid target normalization provenance")
    payload["normalization"] = {
        "baselineFrame": ref_baseline_frame,
        "baselineFrameName": ref_baseline_name,
        "actionOnsetSeconds": ref_onset_seconds,
        "rawActionOnsetSeconds": {
            "ref": ref_raw_onset_seconds,
            "impl": impl_raw_onset_seconds,
        },
        "onsetDerivedFromRetainedTail": onset_derived_from_retained_tail == "true",
        "baselineFrames": {
            "ref": ref_baseline_frame,
            "impl": impl_baseline_frame,
        },
        "baselineFrameNames": {
            "ref": ref_baseline_name,
            "impl": impl_baseline_name,
        },
        "actionOnsetSecondsBySide": {
            "ref": ref_onset_seconds,
            "impl": impl_onset_seconds,
        },
        "extractedFps": fps,
        "refVideoMd5": Path(ref_fingerprint_path).read_text(encoding="utf-8").strip(),
        "implVideoMd5": Path(impl_fingerprint_path).read_text(encoding="utf-8").strip(),
    }
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
except (OSError, ValueError, TypeError, json.JSONDecodeError):
    raise SystemExit(1)
PY
  then
    echo -e "${RED}UNMEASURABLE: target ROI baseline provenance could not be recorded${NC}"
    exit 2
  fi
fi

# ── Phase 4: SSIM batch comparison (optional) ──
PASS=0
FAIL=0
PIXEL_FAIL=0
# Noise-bound accounting (selector-driven self-calibration only): failing frames
# whose reference scores below the threshold against its OWN second recording and
# whose impl score is within UI_CLONE_VMC_NOISE_BOUND_MARGIN of that self score.
LOOP_FAIL=0
NOISE_BOUND_FRAMES=0
SELF_CAL_RESCUED_COUNT=0
RESULTS=""

if [[ "$SKIP_SSIM" == "true" ]]; then
  echo -e "${YELLOW}▸ SSIM comparison skipped (SKIP_SSIM=true)${NC}"
  echo "  Frames extracted for manual review at:"
  echo "    Ref:  $OUT_DIR/ref-frames/"
  echo "    Impl: $OUT_DIR/impl-frames/"
elif [[ "$TIMING_ONLY" == "true" ]]; then
  echo -e "${YELLOW}▸ Timing-only mode — no pixel comparison${NC}"
else
  echo -e "${BOLD}▸ Running SSIM comparison (threshold=$SSIM_THRESHOLD)...${NC}"

  # First-change alignment (codex review): the live-network ref
  # reaches first paint later than localhost. Selector actions additionally
  # ignore ROI noise before their post-PRE_ACTION_WAIT action floor. Offset each
  # side by its first action-era visual change. Anti-bypass: a side with no
  # post-action change keeps offset 0 (a missing transition cannot self-align),
  # and intra-arc timing drift still fails frame pairs.
  REF_FC=$(cat "$OUT_DIR/ref-frames/.first-change" 2>/dev/null || echo 1)
  IMPL_FC=$(cat "$OUT_DIR/impl-frames/.first-change" 2>/dev/null || echo 1)
  REF_OFF=$((REF_FC - 1))
  IMPL_OFF=$((IMPL_FC - 1))
  ALIGNED_COUNT=$MIN_COUNT
  REF_TOTAL=$(find "$OUT_DIR/ref-frames" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')
  IMPL_TOTAL=$(find "$OUT_DIR/impl-frames" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')

  # Captured-window sanity for splash. A truncated
  # recording (run-5: ref 60 frames of ~300 expected — only the settled
  # tail) produced a vacuous all-PASS; a first-change sitting in the last
  # third of the window means the arc was clipped. Either way the run is
  # UNMEASURABLE (hard error, retry the recording) — never a verdict.
  if [[ "$ACTION" == "splash" ]]; then
    EXPECTED_FRAMES=$(awk -v f="$FPS" -v d="$RECORD_DURATION" 'BEGIN{printf "%d", f*d}')
    MIN_WINDOW=$((EXPECTED_FRAMES / 2))
    if [ "$REF_TOTAL" -lt "$MIN_WINDOW" ] || [ "$IMPL_TOTAL" -lt "$MIN_WINDOW" ]; then
      echo -e "${RED}UNMEASURABLE: captured window too short (ref ${REF_TOTAL} / impl ${IMPL_TOTAL} frames; expected >= ${MIN_WINDOW})${NC}"
      echo "  Recording was truncated — a tail-only capture cannot produce a splash verdict. Re-run the recording."
      exit 2
    fi
    if [ "$REF_FC" -gt $((REF_TOTAL * 2 / 3)) ] || [ "$IMPL_FC" -gt $((IMPL_TOTAL * 2 / 3)) ]; then
      echo -e "${RED}UNMEASURABLE: first visual change sits in the last third of the captured window (ref +$((REF_FC - 1)) / impl +$((IMPL_FC - 1)))${NC}"
      echo "  The splash arc was clipped by recording-start luck. Re-run the recording."
      exit 2
    fi
  fi
  if [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]; then REF_OFF=0; IMPL_OFF=0; fi
  if [[ "$REF_OFF" -gt 0 || "$IMPL_OFF" -gt 0 ]]; then
    ALIGNED_COUNT=$((REF_TOTAL - REF_OFF < IMPL_TOTAL - IMPL_OFF ? REF_TOTAL - REF_OFF : IMPL_TOTAL - IMPL_OFF))
    echo "  First-change alignment: ref offset +${REF_OFF}, impl offset +${IMPL_OFF}, comparing ${ALIGNED_COUNT} aligned frames"
  fi
  # Timing defect detection is ARC-INTERNAL (first-to-last-change duration),
  # not absolute-offset based: the live-network ref's first paint jitters
  # 18-108 frames run-to-run (measured on a live reference), so an absolute offset delta
  # (the former MAX_ALIGN_DELTA=12 hard-fail) failed honest runs on network
  # latency alone. A wrong impl TIMELINE — too-long splash, missing
  # dismissal — shows up as a different arc length regardless of when paint
  # started, and a side with no change points carries arc 0 (anti-bypass:
  # cannot pass against a real arc). The offset delta stays as a note.
  OFF_DELTA=$((REF_OFF > IMPL_OFF ? REF_OFF - IMPL_OFF : IMPL_OFF - REF_OFF))
  echo "  note: first-change offset delta ${OFF_DELTA} frames (load-latency lead-in; informational)"
  REF_LC=$(cat "$OUT_DIR/ref-frames/.last-change" 2>/dev/null || echo 1)
  IMPL_LC=$(cat "$OUT_DIR/impl-frames/.last-change" 2>/dev/null || echo 1)
  # Raw (un-clamped) last-changes for the calibrated arc verdict, which does its
  # own 3-side budget clamp against the refcal recording (below).
  REF_LC_RAW=$REF_LC
  IMPL_LC_RAW=$IMPL_LC

  # Self-calibration (click-state-compare.sh opt-in): the second reference
  # recording's .first-change/.last-change are written by the timing-delta
  # block above (analyze_timing on the SAME delta-normalized basis as ref),
  # so arc_calibrated_verdict (already used by splash) gets a live
  # ref-vs-refcal arc noise floor for this non-splash target too.
  REFCAL_FC=1
  REFCAL_LC=1
  REFCAL_TOTAL=0
  REFCAL_OFF=0
  if [[ "$REFCAL_AVAILABLE" -eq 1 ]]; then
    REFCAL_FC=$(cat "$OUT_DIR/refcal-frames/.first-change" 2>/dev/null || echo 1)
    REFCAL_LC=$(cat "$OUT_DIR/refcal-frames/.last-change" 2>/dev/null || echo 1)
    REFCAL_TOTAL=$(find "$OUT_DIR/refcal-frames" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')
    REFCAL_OFF=$((REFCAL_FC - 1))
  fi
  [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ] || REFCAL_OFF=0
  UI_CLONE_VMC_SELF_CALIBRATE_ARC_MARGIN="${UI_CLONE_VMC_SELF_CALIBRATE_ARC_MARGIN:-10}"
  VIDEO_COMPARE_ARC_DELTA="${VIDEO_COMPARE_ARC_DELTA:-18}"
  ARC_CAL_MARGIN="${UI_CLONE_VMC_SPLASH_ARC_CAL_MARGIN:-20}"
  # Splash arc/SSIM calibration eligibility: a real (browser) splash run with
  # calibration left on. When eligible, a failing strict arc verdict is DEFERRED
  # (not folded into FAIL) so the live ref-vs-refcal noise floor can re-verdict
  # it; non-splash modes and skip-record test runs keep the strict verdict.
  SPLASH_CAL_ELIGIBLE=0
  if [[ "$ACTION" == "splash" && "${UI_CLONE_VMC_SPLASH_CALIBRATE:-1}" == "1" \
        && "${UI_CLONE_VMC_SKIP_RECORD:-0}" != "1" ]]; then
    SPLASH_CAL_ELIGIBLE=1
  fi
  # Looping-video arc bound (observed splash residual): a bg <video loop> that
  # defeats the freeze stub (autoplay remount after the re-pause sweeps)
  # keeps whole-frame change detection alive to the END of each clip, so the
  # measured arc equals the RECORDING length and the verdict compares
  # recorder-stop jitter (ref 486 vs impl 390 frames -> arc delta 96 ==
  # recording-length delta 96). Bound each side's last-change to a COMMON
  # per-side budget measured from ITS OWN first-change (symmetric clamp):
  # the prior absolute-cutoff clamp truncated the side with
  # the later first-change more, so equal real arcs with different load-latency
  # lead-ins false-failed. Gated ONLY on loop:true evidence from BOTH freeze
  # sidecars: a one-sided looping video (impl missing it) keeps the unbounded
  # verdict, an early-settling splash keeps last-change << cutoff, and a side
  # with no motion keeps arc 0 (anti-bypass unchanged).
  if [[ "$ACTION" == "splash" ]] \
     && has_looping_video "$OUT_DIR/media-freeze-ref.json" \
     && has_looping_video "$OUT_DIR/media-freeze-impl.json"; then
    ARC_BUDGET=$(arc_common_budget "$REF_FC" "$REF_TOTAL" "$IMPL_FC" "$IMPL_TOTAL")
    REF_LC=$(clamp_arc_last "$REF_FC" "$REF_LC" $((REF_FC + ARC_BUDGET)))
    IMPL_LC=$(clamp_arc_last "$IMPL_FC" "$IMPL_LC" $((IMPL_FC + ARC_BUDGET)))
    echo "  looping video on both sides — arc bounded symmetrically per side (budget ${ARC_BUDGET} frames from each first-change)"
  fi
  ARC_VERDICT_FAIL=0
  ARC_CAL_RESCUED=0
  ARC_VERDICT_OUTPUT=""
  if ARC_VERDICT_OUTPUT=$(arc_timing_verdict \
      "$REF_FC" "$REF_LC" "$IMPL_FC" "$IMPL_LC" \
      "$VIDEO_COMPARE_ARC_DELTA"); then
    printf '%s\n' "$ARC_VERDICT_OUTPUT"
  else
    ARC_VERDICT_FAIL=1
    # When splash calibration is eligible, DEFER the arc fail: the static
    # max_delta false-fails ref-vs-ref on the phase-noisy splash class (cold ref
    # recording over-detects its last change vs the warm impl recording), so the
    # arc is re-verdicted below against a live ref-vs-refcal noise floor. The
    # one-side-no-motion anti-bypass stays a hard fail there. Non-splash modes
    # and skip-record runs fold the arc fail into FAIL now (strict verdict).
    if [[ "$SPLASH_CAL_ELIGIBLE" -eq 0 && "$SELF_CAL_ELIGIBLE" -eq 1 && "$REFCAL_AVAILABLE" -eq 1 && "${SCROLL_INPUT_ACTIVE:-0}" -eq 0 ]]; then
      # Same live-noise-floor treatment as splash, but re-verdicted
      # immediately (no deferred distribution pass needed for a single
      # short click/hover arc): arc_calibrated_verdict widens the tolerance
      # by the LIVE ref-vs-refcal arc spread instead of a fixed constant.
      if CAL_ARC_OUTPUT=$(arc_calibrated_verdict \
          "$REF_FC" "$REF_LC_RAW" "$REF_TOTAL" \
          "$IMPL_FC" "$IMPL_LC_RAW" "$IMPL_TOTAL" \
          "$REFCAL_FC" "$REFCAL_LC" "$REFCAL_TOTAL" \
          "$VIDEO_COMPARE_ARC_DELTA" "$UI_CLONE_VMC_SELF_CALIBRATE_ARC_MARGIN"); then
        printf '%s\n' "$CAL_ARC_OUTPUT"
        echo "  ✓ arc within the live ref-vs-ref noise floor — arc pass-by-calibration"
        ARC_VERDICT_FAIL=0
        ARC_CAL_RESCUED=1
      else
        printf '%s\n' "$CAL_ARC_OUTPUT"
        FAIL=$((FAIL + 1))
      fi
    elif [[ "$SPLASH_CAL_ELIGIBLE" -eq 0 ]]; then
      printf '%s\n' "$ARC_VERDICT_OUTPUT"
      FAIL=$((FAIL + 1))
    else
      printf '%s\n' "$ARC_VERDICT_OUTPUT" \
        | sed 's/  ❌ arc timing:/  ⚠ provisional arc timing:/'
    fi
  fi

  # Phase-jitter allowance (specific regression fix b): two INDEPENDENT recordings of even
  # an identical page sample fast motion at sub-frame phase offsets — measured:
  # self-compare of the same site failed 15-30 mid-flight frames per run. On a
  # failing frame, _best_frame_ssim retries against the neighboring ±N frames
  # and keeps the best SSIM. Keep the default at ±1 row: widening it globally
  # can shift an interior selector divergence back into the bounded capture-
  # onset window and misclassify a real mismatch as retryable. This is jitter compensation,
  # NOT tolerance widening: the SSIM threshold is unchanged, a real
  # easing/duration defect diverges for many consecutive frames far beyond ±1,
  # and the arc-timing verdict is computed before this loop and unaffected.
  DEFAULT_JITTER_FRAMES=1
  JITTER_FRAMES="${UI_CLONE_VMC_JITTER_FRAMES:-$DEFAULT_JITTER_FRAMES}"
  # Splash records the full impl-vs-ref SSIM series (every compared frame, pass
  # or fail) so the distribution calibration can compare it against a live
  # ref-vs-ref series. Non-splash modes leave SPLASH_SERIES empty (no series).
  SPLASH_SERIES=""
  if [[ "$ACTION" == "splash" ]]; then
    SPLASH_SERIES="$OUT_DIR/diff-frames/splash-ssim-impl.txt"
    : > "$SPLASH_SERIES"
  fi
  TARGET_RAW_SERIES=""
  if [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]; then
    TARGET_RAW_SERIES="$OUT_DIR/diff-frames/scroll-input-ssim.txt"
    : > "$TARGET_RAW_SERIES"
  fi
  if [[ -n "$TARGET_ROI_SELECTOR" ]]; then
    TARGET_RAW_SERIES="$OUT_DIR/diff-frames/target-raw-ssim.txt"
    : > "$TARGET_RAW_SERIES"
  fi
  SELF_CAL_ACTIVE=0
  [[ "$SELF_CAL_ELIGIBLE" -eq 1 && "$REFCAL_AVAILABLE" -eq 1 ]] && SELF_CAL_ACTIVE=1
  SELF_SSIM_SERIES="$OUT_DIR/diff-frames/self-calibration-ssim.txt"
  [[ "$SELF_CAL_ACTIVE" -eq 1 ]] && : > "$SELF_SSIM_SERIES"
  SELF_CAL_WIDENED_COUNT=0
  for k in $(seq 1 "$ALIGNED_COUNT"); do
    i=$(printf "%06d" "$k")
    REF_FRAME=$(printf "$COMPARE_REF_FRAMES/f-%06d.png" $((k + REF_OFF)))
    IMPL_FRAME=$(printf "$COMPARE_IMPL_FRAMES/f-%06d.png" $((k + IMPL_OFF)))

    if [[ ! -f "$REF_FRAME" ]] || [[ ! -f "$IMPL_FRAME" ]]; then
      continue
    fi

    SSIM=$(_best_frame_ssim "$REF_FRAME" "$COMPARE_IMPL_FRAMES" $((k + IMPL_OFF)) "$JITTER_FRAMES" "$SSIM_THRESHOLD")
    [[ -z "$SSIM" ]] && continue
    [[ -n "$SPLASH_SERIES" ]] && printf '%s\n' "$SSIM" >> "$SPLASH_SERIES"
    [[ -n "$TARGET_RAW_SERIES" ]] && printf '%s\n' "$SSIM" >> "$TARGET_RAW_SERIES"

    EFFECTIVE_THRESHOLD="$SSIM_THRESHOLD"
    SELF_SSIM=""
    if [[ "$SELF_CAL_ACTIVE" -eq 1 ]]; then
      SELF_SSIM=$(_best_frame_ssim "$REF_FRAME" "$COMPARE_REFCAL_FRAMES" $((k + REFCAL_OFF)) "$JITTER_FRAMES" "$SSIM_THRESHOLD")
      [[ -n "$SELF_SSIM" ]] && printf '%s\n' "$SELF_SSIM" >> "$SELF_SSIM_SERIES"
      read -r IS_PASS EFFECTIVE_THRESHOLD < <(self_calibrated_pass "$SSIM" "$SSIM_THRESHOLD" "$SELF_SSIM" "$UI_CLONE_VMC_SELF_CALIBRATE_MARGIN")
      if [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]; then
        EFFECTIVE_THRESHOLD="$SSIM_THRESHOLD"
        IS_PASS=$(awk -v a="$SSIM" -v b="$SSIM_THRESHOLD" 'BEGIN{print (a+0 >= b+0) ? 1 : 0}')
      fi
      if [[ "$IS_PASS" -eq 1 ]] \
          && awk -v s="$SSIM" -v t="$SSIM_THRESHOLD" 'BEGIN{exit !(s+0 < t+0)}'; then
        SELF_CAL_RESCUED_COUNT=$((SELF_CAL_RESCUED_COUNT + 1))
      fi
      awk -v e="$EFFECTIVE_THRESHOLD" -v t="$SSIM_THRESHOLD" 'BEGIN{exit !(e+0 < t+0)}' \
        && SELF_CAL_WIDENED_COUNT=$((SELF_CAL_WIDENED_COUNT + 1))
    else
      IS_PASS=$(awk -v a="$SSIM" -v b="$SSIM_THRESHOLD" 'BEGIN{print (a+0 >= b+0) ? 1 : 0}')
    fi

    if [[ "$IS_PASS" -eq 1 ]]; then
      PASS=$((PASS + 1))
    else
      FAIL=$((FAIL + 1))
      PIXEL_FAIL=$((PIXEL_FAIL + 1))
      LOOP_FAIL=$((LOOP_FAIL + 1))
      compare -metric AE "$REF_FRAME" "$IMPL_FRAME" "$OUT_DIR/diff-frames/f-${i}.png" 2>/dev/null || true
      if [[ "$SELF_CAL_ACTIVE" -eq 1 && -n "$SELF_SSIM" ]] \
          && awk -v s="$SSIM" -v r="$SELF_SSIM" -v t="$SSIM_THRESHOLD" -v m="$UI_CLONE_VMC_NOISE_BOUND_MARGIN" \
               'BEGIN{exit !(r+0 < t+0 && s+0 >= r+0 - m+0)}'; then
        NOISE_BOUND_FRAMES=$((NOISE_BOUND_FRAMES + 1))
      fi
      if [[ "$SELF_CAL_ACTIVE" -eq 1 ]]; then
        RESULTS="${RESULTS}| f-${i} | ${SSIM} | ❌ (self-ref=${SELF_SSIM:-n/a}, floor=${EFFECTIVE_THRESHOLD}) |\n"
      else
        RESULTS="${RESULTS}| f-${i} | ${SSIM} | ❌ |\n"
      fi
    fi
  done

  # A comparison that produced ZERO measurement rows
  # (dispatcher timeout truncation, negative aligned window from offsets
  # beyond the frame totals) must be a hard error — falling through to
  # "ALL PASS" on nothing measured is the empty-success failure mode.
  if [ $((PASS + PIXEL_FAIL)) -eq 0 ]; then
    echo -e "${RED}ERROR: comparison produced 0 measurement rows (aligned window ${ALIGNED_COUNT}) — check did not actually run${NC}"
    exit 2
  fi

  # Target-local background-color deltas can differ only at subpixel glyph
  # edges after WebM encoding even when the computed hover styles and temporal
  # arc match exactly. Keep the raw SSIM verdict first. Only when every raw row
  # is within a narrow band below the unchanged threshold, the arc already
  # passed, and ref/impl target dimensions agree within 1px, retry the same
  # aligned series with a 0.3px low-pass. This is reported separately so a
  # rescued anti-aliasing case never looks like an ordinary raw PASS.
  if [[ -n "$TARGET_ROI_SELECTOR" && "$PIXEL_FAIL" -gt 0 \
        && -s "$TARGET_RAW_SERIES" ]]; then
    TARGET_DIMENSIONS_CLOSE=$(target_dimensions_close)
    TARGET_AA_FLOOR=$(awk \
      -v threshold="$SSIM_THRESHOLD" \
      -v band="$VIDEO_COMPARE_TARGET_AA_RESCUE_BAND" \
      'BEGIN { print threshold - band }')
    TARGET_RAW_ROWS=$(wc -l < "$TARGET_RAW_SERIES" | tr -d ' ')
    TARGET_RAW_BELOW_FLOOR=$(awk -v floor="$TARGET_AA_FLOOR" \
      '$1 + 0 < floor + 0 { count++ } END { print count + 0 }' \
      "$TARGET_RAW_SERIES")
    if [[ "$ARC_VERDICT_FAIL" -eq 0 \
          && "$TARGET_DIMENSIONS_CLOSE" -eq 1 \
          && "$TARGET_RAW_ROWS" -gt 0 \
          && "$TARGET_RAW_BELOW_FLOOR" -eq 0 ]]; then
      TARGET_FILTERED_REF="$OUT_DIR/ref-delta-aa-frames"
      TARGET_FILTERED_IMPL="$OUT_DIR/impl-delta-aa-frames"
      TARGET_FILTERED_SERIES="$OUT_DIR/diff-frames/target-aa-ssim.txt"
      if build_target_roi_delta_frames \
          "$OUT_DIR/ref-frames" "$TARGET_FILTERED_REF" \
          "$VIDEO_COMPARE_TARGET_DELTA_BLUR" \
          "$TARGET_REF_DELTA_BASELINE_FRAME" \
        && build_target_roi_delta_frames \
          "$OUT_DIR/impl-frames" "$TARGET_FILTERED_IMPL" \
          "$VIDEO_COMPARE_TARGET_DELTA_BLUR" \
          "$TARGET_IMPL_DELTA_BASELINE_FRAME"; then
        compute_ssim_series \
          "$TARGET_FILTERED_REF" "$REF_OFF" \
          "$TARGET_FILTERED_IMPL" "$IMPL_OFF" \
          "$ALIGNED_COUNT" "$JITTER_FRAMES" "$SSIM_THRESHOLD" \
          > "$TARGET_FILTERED_SERIES"
        TARGET_FILTERED_ROWS=$(wc -l < "$TARGET_FILTERED_SERIES" | tr -d ' ')
        TARGET_FILTERED_FAIL=$(awk -v threshold="$SSIM_THRESHOLD" \
          '$1 + 0 < threshold + 0 { count++ } END { print count + 0 }' \
          "$TARGET_FILTERED_SERIES")
        if [[ "$TARGET_FILTERED_ROWS" -eq "$TARGET_RAW_ROWS" \
              && "$TARGET_FILTERED_FAIL" -eq 0 ]]; then
          TARGET_RAW_FAIL="$PIXEL_FAIL"
          TARGET_RAW_MIN=$(awk 'NR == 1 || $1 + 0 < min { min = $1 } END { print min }' "$TARGET_RAW_SERIES")
          TARGET_FILTERED_MIN=$(awk 'NR == 1 || $1 + 0 < min { min = $1 } END { print min }' "$TARGET_FILTERED_SERIES")
          PASS="$TARGET_RAW_ROWS"
          FAIL=$((FAIL - PIXEL_FAIL))
          PIXEL_FAIL=0
          RESULTS="| target-aa-filter | pass-by-target-aa-filter (raw min ${TARGET_RAW_MIN}; 0x${VIDEO_COMPARE_TARGET_DELTA_BLUR} min ${TARGET_FILTERED_MIN}) | ✅ |\n"
          python3 -c '
import json
import sys

(
    out,
    selector,
    threshold,
    floor,
    blur,
    raw_min,
    filtered_min,
    raw_failures,
    rows,
    ref_arc,
    impl_arc,
) = sys.argv[1:]
payload = {
    "schemaVersion": 1,
    "status": "pass-by-target-aa-filter",
    "selector": selector,
    "threshold": float(threshold),
    "rawFloor": float(floor),
    "blurSigma": float(blur),
    "rawMinSsim": float(raw_min),
    "filteredMinSsim": float(filtered_min),
    "rawFailures": int(raw_failures),
    "rows": int(rows),
    "arcFrames": {"ref": int(ref_arc), "impl": int(impl_arc)},
}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2)
    handle.write("\n")
' \
            "$OUT_DIR/target-aa-filter.json" \
            "$TARGET_ROI_SELECTOR" \
            "$SSIM_THRESHOLD" \
            "$TARGET_AA_FLOOR" \
            "$VIDEO_COMPARE_TARGET_DELTA_BLUR" \
            "$TARGET_RAW_MIN" \
            "$TARGET_FILTERED_MIN" \
            "$TARGET_RAW_FAIL" \
            "$TARGET_RAW_ROWS" \
            "$((REF_LC - REF_FC))" \
            "$((IMPL_LC - IMPL_FC))"
          echo -e "${GREEN}  ✓ target AA rescue: raw min ${TARGET_RAW_MIN}, filtered min ${TARGET_FILTERED_MIN} — pass-by-target-aa-filter${NC}"
        fi
      fi
    fi

    # Static foreground compression residue can survive target-local baseline
    # subtraction as low-amplitude pixels that repeat after the hover settles.
    # Compare a material-delta view only after the raw selector delta failed and
    # arc timing already passed. The mask is the UNION of ref/impl material
    # deltas, so a reference-only icon/text motion stays visible as a mismatch.
    if [[ "$TARGET_DIMENSIONS_CLOSE" -eq 1 \
          && "$PIXEL_FAIL" -gt 0 \
          && "$TARGET_RAW_ROWS" -gt 0 ]]; then
      TARGET_MATERIAL_REF="$OUT_DIR/ref-delta-material-frames"
      TARGET_MATERIAL_IMPL="$OUT_DIR/impl-delta-material-frames"
      TARGET_MATERIAL_SERIES="$OUT_DIR/diff-frames/target-material-ssim.txt"
      TARGET_MATERIAL_REFCAL=""
      TARGET_MATERIAL_SELF_SERIES=""
      if [[ "$SELF_CAL_ACTIVE" -eq 1 ]]; then
        TARGET_MATERIAL_REFCAL="$OUT_DIR/refcal-delta-material-frames"
        TARGET_MATERIAL_SELF_SERIES="$OUT_DIR/diff-frames/target-material-self-ssim.txt"
      fi
      MATERIAL_BUILD_OK=0
      if [[ "$SELF_CAL_ACTIVE" -eq 1 ]]; then
        build_target_roi_material_delta_frames \
            "$COMPARE_REF_FRAMES" "$COMPARE_IMPL_FRAMES" \
            "$TARGET_MATERIAL_REF" "$TARGET_MATERIAL_IMPL" \
            "$VIDEO_COMPARE_TARGET_STATIC_NOISE_THRESHOLD" \
            "$REF_OFF" "$IMPL_OFF" "$ALIGNED_COUNT" \
            "$COMPARE_REFCAL_FRAMES" "$TARGET_MATERIAL_REFCAL" "$REFCAL_OFF" \
          && MATERIAL_BUILD_OK=1
      else
        build_target_roi_material_delta_frames \
            "$COMPARE_REF_FRAMES" "$COMPARE_IMPL_FRAMES" \
            "$TARGET_MATERIAL_REF" "$TARGET_MATERIAL_IMPL" \
            "$VIDEO_COMPARE_TARGET_STATIC_NOISE_THRESHOLD" \
            "$REF_OFF" "$IMPL_OFF" "$ALIGNED_COUNT" \
          && MATERIAL_BUILD_OK=1
      fi
      if [[ "$MATERIAL_BUILD_OK" -eq 1 ]]; then
        compute_ssim_series \
          "$TARGET_MATERIAL_REF" "$REF_OFF" \
          "$TARGET_MATERIAL_IMPL" "$IMPL_OFF" \
          "$ALIGNED_COUNT" "$JITTER_FRAMES" "$SSIM_THRESHOLD" \
          > "$TARGET_MATERIAL_SERIES"
        TARGET_MATERIAL_ROWS=$(wc -l < "$TARGET_MATERIAL_SERIES" | tr -d ' ')
        TARGET_MATERIAL_FAIL=$(awk -v threshold="$SSIM_THRESHOLD" \
          '$1 + 0 < threshold + 0 { count++ } END { print count + 0 }' \
          "$TARGET_MATERIAL_SERIES")
        TARGET_MATERIAL_SELF_MIN=""
        if [[ "$SELF_CAL_ACTIVE" -eq 1 ]]; then
          compute_ssim_series \
            "$TARGET_MATERIAL_REF" "$REF_OFF" \
            "$TARGET_MATERIAL_REFCAL" "$REFCAL_OFF" \
            "$ALIGNED_COUNT" "$JITTER_FRAMES" "$SSIM_THRESHOLD" \
            > "$TARGET_MATERIAL_SELF_SERIES"
          TARGET_MATERIAL_SELF_ROWS=$(wc -l < "$TARGET_MATERIAL_SELF_SERIES" | tr -d ' ')
          if [[ "$TARGET_MATERIAL_SELF_ROWS" -eq "$TARGET_MATERIAL_ROWS" ]]; then
            TARGET_MATERIAL_FAIL=$(paste "$TARGET_MATERIAL_SERIES" "$TARGET_MATERIAL_SELF_SERIES" \
              | awk -v threshold="$SSIM_THRESHOLD" -v margin="$UI_CLONE_VMC_SELF_CALIBRATE_MARGIN" '
                {
                  floor = $2 - margin
                  if (floor > threshold) floor = threshold
                  if ($1 + 0 < floor + 0) count++
                }
                END { print count + 0 }
              ')
            TARGET_MATERIAL_SELF_MIN=$(awk 'NR == 1 || $1 + 0 < min { min = $1 } END { print min }' \
              "$TARGET_MATERIAL_SELF_SERIES")
          else
            TARGET_MATERIAL_FAIL="$TARGET_MATERIAL_ROWS"
          fi
        fi
        ACTUAL_SSIM_ROWS=$((PASS + PIXEL_FAIL))
        MATERIAL_RESCUE_ELIGIBLE=0
        if [[ "$ARC_VERDICT_FAIL" -eq 0 \
              && "$TARGET_MATERIAL_ROWS" -eq "$TARGET_RAW_ROWS" \
              && "$TARGET_MATERIAL_FAIL" -eq 0 ]]; then
          MATERIAL_RESCUE_ELIGIBLE=1
        elif [[ "$ARC_VERDICT_FAIL" -eq 1 ]] \
          && target_material_rescue_eligible \
              "$TARGET_ROI_SELECTOR" \
              "$SSIM_THRESHOLD" \
              "$ACTUAL_SSIM_ROWS" \
              "$TARGET_RAW_ROWS" \
              "$TARGET_MATERIAL_ROWS" \
              "$TARGET_MATERIAL_FAIL" \
              "$REF_FC" "$REF_LC_RAW" \
              "$IMPL_FC" "$IMPL_LC_RAW"; then
          MATERIAL_RESCUE_ELIGIBLE=1
        fi
        if [[ "$MATERIAL_RESCUE_ELIGIBLE" -eq 1 ]]; then
          TARGET_RAW_FAIL="$PIXEL_FAIL"
          TARGET_RAW_MIN=$(awk 'NR == 1 || $1 + 0 < min { min = $1 } END { print min }' "$TARGET_RAW_SERIES")
          TARGET_MATERIAL_MIN=$(awk 'NR == 1 || $1 + 0 < min { min = $1 } END { print min }' "$TARGET_MATERIAL_SERIES")
          PASS="$TARGET_RAW_ROWS"
          FAIL=$((FAIL - PIXEL_FAIL))
          PIXEL_FAIL=0
          if [[ "$ARC_VERDICT_FAIL" -eq 1 ]]; then
            FAIL=$((FAIL - 1))
            ARC_VERDICT_FAIL=0
          fi
          MATERIAL_SELF_NOTE=""
          [[ -n "$TARGET_MATERIAL_SELF_MIN" ]] \
            && MATERIAL_SELF_NOTE="; self-material min ${TARGET_MATERIAL_SELF_MIN}"
          RESULTS="| target-static-foreground-filter | pass-by-target-static-foreground-filter (raw min ${TARGET_RAW_MIN}; material min ${TARGET_MATERIAL_MIN}${MATERIAL_SELF_NOTE}) | ✅ |\n"
          python3 -c '
import json
import sys

(
    out,
    selector,
    threshold,
    material_threshold,
    raw_min,
    filtered_min,
    raw_failures,
    rows,
    ref_arc,
    impl_arc,
) = sys.argv[1:]
payload = {
    "schemaVersion": 1,
    "status": "pass-by-target-static-foreground-filter",
    "selector": selector,
    "threshold": float(threshold),
    "materialThreshold": material_threshold,
    "rawMinSsim": float(raw_min),
    "filteredMinSsim": float(filtered_min),
    "rawFailures": int(raw_failures),
    "rows": int(rows),
    "arcFrames": {"ref": int(ref_arc), "impl": int(impl_arc)},
    "dimensionsClose": True,
}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2)
    handle.write("\n")
' \
            "$OUT_DIR/target-static-foreground-filter.json" \
            "$TARGET_ROI_SELECTOR" \
            "$SSIM_THRESHOLD" \
            "$VIDEO_COMPARE_TARGET_STATIC_NOISE_THRESHOLD" \
            "$TARGET_RAW_MIN" \
            "$TARGET_MATERIAL_MIN" \
            "$TARGET_RAW_FAIL" \
            "$TARGET_RAW_ROWS" \
            "$((REF_LC - REF_FC))" \
            "$((IMPL_LC - IMPL_FC))"
          echo -e "${GREEN}  ✓ target static foreground filter: raw min ${TARGET_RAW_MIN}, material min ${TARGET_MATERIAL_MIN} — pass-by-target-static-foreground-filter${NC}"
        fi
      fi
    fi
  fi

  # ── Splash distribution + arc calibration against a live refcal ──
  # The per-frame SSIM table AND the static arc-delta both false-fail phase-noisy
  # splashes (≈12fps continuous-motion intro) even ref-vs-ref: two independent
  # recordings land mid-flight frames at different phases (SSIM noise), and the
  # cold reference recording over-detects its last change vs the warm impl
  # recording (arc noise up to ~40 frames). A per-frame ref-vs-ref floor CANNOT
  # fix the SSIM (the phase is random per recording-pair, so ref-vs-refcal[k] and
  # impl-vs-ref[k] are uncorrelated), and a static arc max false-fails the cold/
  # warm asymmetry. Record a third reference (refcal) to measure the live
  # ref-vs-ref noise floor — DISTRIBUTION for structural SSIM diagnosis
  # (stable p50 + p75, best of the two reference recordings), and
  # NEARER-of-{ref,refcal} arc delta within the live |ref−refcal| noise floor
  # for timing. Distribution similarity alone does not certify temporal parity
  # after strict frame SSIM fails. Divergence from a consistent baseline is
  # not evidence of capture corruption and is not automatically re-recorded. Neither widens the
  # SSIM threshold (0.90) nor uses a baked constant.
  # A wrong timeline can fail the arc, a missing splash fails the one-side-no-
  # motion rule, and a clean reference keeps the strict SSIM verdict. A noisy
  # reference with a distribution match remains temporally unmeasurable.
  SSIM_FAIL=$PIXEL_FAIL
  ARC_CAL_OK=$((1 - ARC_VERDICT_FAIL))   # 1 = arc already passed strictly
  SSIM_CAL_OK=1; [[ "$SSIM_FAIL" -gt 0 ]] && SSIM_CAL_OK=0
  SPLASH_STRUCTURAL_ONLY=0
  SPLASH_ARC_UNMEASURABLE=0
  if [[ "$SPLASH_CAL_ELIGIBLE" -eq 1 && -n "$SPLASH_SERIES" \
        && ( "$ARC_VERDICT_FAIL" -eq 1 || "$SSIM_FAIL" -gt 0 ) ]]; then
    ARC_STATIC_STATUS=$([[ "$ARC_VERDICT_FAIL" -eq 1 ]] \
      && echo outside-static-bound || echo within-static-bound)
    echo -e "${BOLD}▸ Splash strict comparison pending calibration (arc=${ARC_STATIC_STATUS}, ssimSubthresholdRows=${SSIM_FAIL}) — recording a live refcal baseline...${NC}"
    _VTC_REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
    mkdir -p "$OUT_DIR/refcal-video" "$OUT_DIR/refcal-frames"
    rm -f "$OUT_DIR/refcal-frames/"*.png 2>/dev/null || true
    if _splash_record "${SESSION}-refcal" "$ORIG_URL" "$OUT_DIR/refcal-video/raw.webm" refcal; then
      agent-browser --session "${SESSION}-refcal" close 2>/dev/null
      validate_recording_geometry "${GEOMETRY_SOURCES[@]}" "$OUT_DIR/refcal-video/raw.webm" || exit 2
      _extract_frames "$OUT_DIR/refcal-video/raw.webm" "$OUT_DIR/refcal-frames" refcal
      analyze_timing "$OUT_DIR/refcal-frames" "Refcal (calibration)"
      REFCAL_FC=$(cat "$OUT_DIR/refcal-frames/.first-change" 2>/dev/null || echo 1)
      REFCAL_LC=$(cat "$OUT_DIR/refcal-frames/.last-change" 2>/dev/null || echo 1)
      REFCAL_OFF=$((REFCAL_FC - 1))
      REFCAL_TOTAL=$(find "$OUT_DIR/refcal-frames" -maxdepth 1 -type f -name '*.png' -print | wc -l | tr -d ' ')

      # (1) ARC calibration: re-verdict the deferred arc fail against the live
      # ref-vs-refcal noise floor.
      if [[ "$ARC_VERDICT_FAIL" -eq 1 ]]; then
        if arc_calibrated_verdict \
             "$REF_FC" "$REF_LC_RAW" "$REF_TOTAL" \
             "$IMPL_FC" "$IMPL_LC_RAW" "$IMPL_TOTAL" \
             "$REFCAL_FC" "$REFCAL_LC" "$REFCAL_TOTAL" \
             "$VIDEO_COMPARE_ARC_DELTA" "$ARC_CAL_MARGIN" 1; then
          echo -e "${GREEN}  ✓ arc within the live ref-vs-ref noise floor — arc pass-by-calibration${NC}"
          ARC_CAL_OK=1
          RESULTS="${RESULTS}| arc-timing | pass-by-calibration (live ref-vs-ref arc noise floor) | ✅ |\n"
        else
          ARC_CAL_OK=0
          if [[ "${ARC_CAL_REFERENCE_UNSTABLE:-0}" -eq 1 ]]; then
            SPLASH_ARC_UNMEASURABLE=1
            RESULTS="${RESULTS}| arc-timing | UNMEASURABLE — reference arc unstable; see refcal-frames | ⚠ |\n"
          fi
        fi
      fi

      # (2) SSIM DISTRIBUTION calibration (p50 + p75, best-of-two references):
      # build S_ref (ref-vs-refcal) AND S_impl-vs-refcal, each aligned by its
      # own first-change. The impl is faithful if it matches EITHER reference
      # recording (ref/refcal are two valid captures of a phase-noisy splash).
      if [[ "$SSIM_FAIL" -gt 0 ]]; then
        REFCAL_ALIGNED=$(( REF_TOTAL - REF_OFF < REFCAL_TOTAL - REFCAL_OFF ? REF_TOTAL - REF_OFF : REFCAL_TOTAL - REFCAL_OFF ))
        REF_SERIES="$OUT_DIR/diff-frames/splash-ssim-ref.txt"
        compute_ssim_series "$OUT_DIR/ref-frames" "$REF_OFF" "$OUT_DIR/refcal-frames" "$REFCAL_OFF" "$REFCAL_ALIGNED" "$JITTER_FRAMES" "$SSIM_THRESHOLD" > "$REF_SERIES"
        IMPL_REFCAL_ALIGNED=$(( REFCAL_TOTAL - REFCAL_OFF < IMPL_TOTAL - IMPL_OFF ? REFCAL_TOTAL - REFCAL_OFF : IMPL_TOTAL - IMPL_OFF ))
        IMPL_REFCAL_SERIES="$OUT_DIR/diff-frames/splash-ssim-impl-refcal.txt"
        compute_ssim_series "$OUT_DIR/refcal-frames" "$REFCAL_OFF" "$OUT_DIR/impl-frames" "$IMPL_OFF" "$IMPL_REFCAL_ALIGNED" "$JITTER_FRAMES" "$SSIM_THRESHOLD" > "$IMPL_REFCAL_SERIES"
        DIST_JSON="$OUT_DIR/splash-distribution.json"
        if SSIM_THRESHOLD="$SSIM_THRESHOLD" PYTHONPATH="$_VTC_REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}" \
           python3 -m ui_clone.splash_distribution "$SPLASH_SERIES" "$REF_SERIES" "$IMPL_REFCAL_SERIES" > "$DIST_JSON" 2>/dev/null; then
          echo -e "${YELLOW}  ⚠ impl SSIM distribution resembles reference; frame timing remains unverified${NC}"
          python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("\n".join("    "+r for r in d.get("reasons",[])))' "$DIST_JSON" 2>/dev/null || true
          RESULTS="${RESULTS}| distribution | structural similarity only; temporal SSIM unverified; see splash-distribution.json | ⚠ |\n"
          SSIM_CAL_OK=1
          SPLASH_STRUCTURAL_ONLY=1
        else
          echo -e "${RED}  ✗ impl SSIM distribution materially worse than ref-vs-ref (or baseline not phase-noisy) — strict FAIL stands${NC}"
          python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("    engaged="+str(d.get("engaged"))); print("\n".join("    "+r for r in d.get("reasons",[])))' "$DIST_JSON" 2>/dev/null || true
          SSIM_CAL_OK=0
        fi
      fi
    else
      if [ "${SPLASH_POINTER_PREPARATION_FAILED:-0}" -eq 1 ]; then
        echo "UNMEASURABLE: refcal splash pointer preparation failed" >&2
        exit 2
      fi
      stop_on_resource_receipt
      echo -e "${YELLOW}  ⚠ refcal recording failed — keeping the strict per-frame verdict${NC}"
      ARC_CAL_OK=$((1 - ARC_VERDICT_FAIL))
      SSIM_CAL_OK=1; [[ "$SSIM_FAIL" -gt 0 ]] && SSIM_CAL_OK=0
    fi

    # Recombine FAIL from the calibrated outcomes: arc contributes 1 if it
    # failed calibration, SSIM contributes its sub-threshold count if its
    # distribution failed. A distribution match can clear structural doubt,
    # but cannot certify phase/timing when strict frame comparison failed.
    FAIL=0
    [[ "$ARC_CAL_OK" -eq 0 && "$SPLASH_ARC_UNMEASURABLE" -eq 0 ]] && FAIL=$((FAIL + 1))
    [[ "$SSIM_CAL_OK" -eq 0 ]] && FAIL=$((FAIL + SSIM_FAIL))
    PIXEL_FAIL=0
    [[ "$SSIM_CAL_OK" -eq 0 ]] && PIXEL_FAIL="$SSIM_FAIL"
    if [[ "$FAIL" -eq 0 && "$SPLASH_STRUCTURAL_ONLY" -eq 1 ]]; then
      RESULTS="${RESULTS//| ❌ |/| ⚠ strict temporal SSIM remains unverified |}"
    fi

  fi
fi

# Selector capture-phase noise can be sparse after alignment when a 10fps
# source is duplicated to the canonical 60fps extraction cadence. Preserve
# exact raw evidence and allow one bounded fresh recording only when every
# failure falls inside the observed transition arc (capped at 0.5s) and stable
# passing rows follow it. The normal 0.3s window remains the floor; extending it
# to a longer measured arc handles 0.4s CSS transitions whose four source
# samples land at different phases on ref and impl. Later/interior failures
# remain divergence, and the hover wrapper still requires a fresh retry plus
# reference-self calibration before repeated cross-site failures can become a
# verdict.
# An independent arc mismatch does not promote the run to PASS: when the pixel
# receipt proves that every visible difference is confined to the same bounded
# capture-onset window, retain both arc measurements in the receipt and return
# UNMEASURABLE. The hover wrapper then compares two fresh reference captures;
# only a clean reference-self baseline can turn repeated cross-site failures
# into a hard divergence.
CAPTURE_RETRYABLE=0
if [[ -n "$TARGET_ROI_SELECTOR" \
      && "$PIXEL_FAIL" -gt 0 \
      && -n "${TARGET_RAW_SERIES:-}" \
      && -s "${TARGET_RAW_SERIES:-/dev/null}" \
      && -f "$CAPTURE_RETRY_HELPER" ]]; then
  ACTUAL_SSIM_ROWS=$((PASS + PIXEL_FAIL))
  TARGET_RAW_ROWS=$(awk '
    $1 ~ /^[0-9]+([.][0-9]+)?$/ { count++ }
    END { print count + 0 }
  ' "$TARGET_RAW_SERIES")
  EARLY_RECEIPT_STATUS=0
  if [ "$ACTUAL_SSIM_ROWS" -ne "$ALIGNED_COUNT" ] \
    || [ "$TARGET_RAW_ROWS" -ne "$ALIGNED_COUNT" ]; then
    EARLY_RECEIPT_STATUS=2
    RESULTS="${RESULTS}| capture-phase | not-retryable (sparse-ssim-series) | ❌ |\n"
  else
    REF_ARC_DURATION=$((REF_LC_RAW - REF_FC))
    IMPL_ARC_DURATION=$((IMPL_LC_RAW - IMPL_FC))
    ARC_DURATION_DELTA=$((REF_ARC_DURATION - IMPL_ARC_DURATION))
    [ "$ARC_DURATION_DELTA" -ge 0 ] || ARC_DURATION_DELTA=$((-ARC_DURATION_DELTA))
    ARC_EXTENSION_MAX_DELTA="$(awk -v fps="$FPS" 'BEGIN {
      value = fps * 0.1
      whole = int(value)
      print(value > whole ? whole + 1 : whole)
    }')"
    if [ "$ARC_EXTENSION_MAX_DELTA" -gt "$VIDEO_COMPARE_ARC_DELTA" ]; then
      ARC_EXTENSION_MAX_DELTA="$VIDEO_COMPARE_ARC_DELTA"
    fi
    CAPTURE_RETRY_WINDOW_SECONDS="$VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS"
    # Only extend when BOTH sides contain a real, duration-compatible arc.
    # One-side-static and materially different timelines remain hard evidence;
    # they must not borrow the longer side's duration to widen the noise window.
    if [ "$REF_ARC_DURATION" -gt 0 ] \
      && [ "$IMPL_ARC_DURATION" -gt 0 ] \
      && [ "$ARC_DURATION_DELTA" -le "$ARC_EXTENSION_MAX_DELTA" ]; then
      REF_ARC_FRAMES=$((REF_ARC_DURATION + 1))
      IMPL_ARC_FRAMES=$((IMPL_ARC_DURATION + 1))
      CAPTURE_RETRY_WINDOW_SECONDS="$(awk \
        -v base="$VIDEO_COMPARE_CAPTURE_EARLY_WINDOW_SECONDS" \
        -v ref_frames="$REF_ARC_FRAMES" \
        -v impl_frames="$IMPL_ARC_FRAMES" \
        -v fps="$FPS" '
        BEGIN {
          observed = (ref_frames > impl_frames ? ref_frames : impl_frames) / fps
          if (observed > 0.5) observed = 0.5
          effective = observed > base ? observed : base
          printf "%.6f", effective
        }
      ')"
    fi
    python3 "$CAPTURE_RETRY_HELPER" \
    "$TARGET_RAW_SERIES" \
    "$SSIM_THRESHOLD" \
    "$FPS" \
    "$CAPTURE_RETRY_WINDOW_SECONDS" \
    "$OUT_DIR/capture-retry.json" \
    "$TARGET_ROI_SELECTOR" \
    --ref-first-change "$REF_FC" \
    --ref-last-change "$REF_LC_RAW" \
    --impl-first-change "$IMPL_FC" \
    --impl-last-change "$IMPL_LC_RAW" \
    --arc-max-delta "$VIDEO_COMPARE_ARC_DELTA" \
    || EARLY_RECEIPT_STATUS=$?
    if [[ "$EARLY_RECEIPT_STATUS" -eq 0 ]]; then
      bind_capture_retry_source_metadata "$OUT_DIR/capture-retry.json" || EARLY_RECEIPT_STATUS=2
    fi
  fi
  if [[ "$EARLY_RECEIPT_STATUS" -eq 0 ]]; then
    CAPTURE_RETRYABLE=1
    if [[ "${ARC_VERDICT_FAIL:-0}" -eq 1 ]]; then
      RESULTS="${RESULTS}| capture-phase | retryable-unmeasurable (early-window-capture-phase plus unstable arc); see capture-retry.json | ⚠ |\n"
    else
      RESULTS="${RESULTS}| capture-phase | retryable-unmeasurable (early-window-capture-phase); see capture-retry.json | ⚠ |\n"
    fi
  fi
fi

# A selector run whose pixels all passed but whose independently measured arc
# failed is likewise narrowly retryable capture jitter.
if [[ -n "$TARGET_ROI_SELECTOR" \
      && "${ARC_VERDICT_FAIL:-0}" -eq 1 \
      && "$PIXEL_FAIL" -eq 0 \
      && -n "${TARGET_RAW_SERIES:-}" \
      && -s "${TARGET_RAW_SERIES:-/dev/null}" ]]; then
  ACTUAL_SSIM_ROWS=$((PASS + PIXEL_FAIL))
  TARGET_RAW_ROWS=$(awk '
    $1 ~ /^[0-9]+([.][0-9]+)?$/ { count++ }
    END { print count + 0 }
  ' "$TARGET_RAW_SERIES")
  TARGET_RAW_FAILURES=$(awk -v threshold="$SSIM_THRESHOLD" '
    $1 ~ /^[0-9]+([.][0-9]+)?$/ && $1 + 0 < threshold + 0 { count++ }
    END { print count + 0 }
  ' "$TARGET_RAW_SERIES")
  TARGET_RAW_MIN=$(awk '
    $1 ~ /^[0-9]+([.][0-9]+)?$/ {
      if (!seen || $1 + 0 < min) min = $1
      seen = 1
    }
    END { if (seen) print min }
  ' "$TARGET_RAW_SERIES")
  if [[ "$TARGET_RAW_ROWS" -gt 0 \
        && "$TARGET_RAW_ROWS" -eq "$ACTUAL_SSIM_ROWS" \
        && "$TARGET_RAW_FAILURES" -eq 0 \
        && -n "$TARGET_RAW_MIN" ]] \
     && awk -v minimum="$TARGET_RAW_MIN" -v threshold="$SSIM_THRESHOLD" \
       'BEGIN { exit !(minimum + 0 >= threshold + 0) }'; then
    python3 -c '
import json
import sys

(
    out,
    selector,
    threshold,
    rows,
    failures,
    minimum,
    ref_first,
    ref_last,
    impl_first,
    impl_last,
    arc_max_delta,
) = sys.argv[1:]
ref_first_i = int(ref_first)
ref_last_i = int(ref_last)
impl_first_i = int(impl_first)
impl_last_i = int(impl_last)
ref_duration = max(0, ref_last_i - ref_first_i)
impl_duration = max(0, impl_last_i - impl_first_i)
delta = abs(ref_duration - impl_duration)
max_delta = int(arc_max_delta)
payload = {
    "schemaVersion": 1,
    "status": "retryable-unmeasurable",
    "reason": "arc-only-capture-jitter",
    "selector": selector,
    "threshold": float(threshold),
    "rows": int(rows),
    "failures": int(failures),
    "failureRows": [],
    "firstStablePassingRow": 1,
    "lastFailureRow": 0,
    "minSsim": float(minimum),
    "ref": {"firstChange": ref_first_i, "lastChange": ref_last_i},
    "impl": {"firstChange": impl_first_i, "lastChange": impl_last_i},
    "arc": {
        "ref": {
            "firstChange": ref_first_i,
            "lastChange": ref_last_i,
            "durationFrames": ref_duration,
        },
        "impl": {
            "firstChange": impl_first_i,
            "lastChange": impl_last_i,
            "durationFrames": impl_duration,
        },
        "deltaFrames": delta,
        "maxDeltaFrames": max_delta,
        "withinTolerance": delta <= max_delta,
    },
}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2)
    handle.write("\n")
' \
      "$OUT_DIR/capture-retry.json" \
      "$TARGET_ROI_SELECTOR" \
      "$SSIM_THRESHOLD" \
      "$TARGET_RAW_ROWS" \
      "$TARGET_RAW_FAILURES" \
      "$TARGET_RAW_MIN" \
      "$REF_FC" \
      "$REF_LC" \
      "$IMPL_FC" \
      "$IMPL_LC" \
      "$VIDEO_COMPARE_ARC_DELTA"
    if bind_capture_retry_source_metadata "$OUT_DIR/capture-retry.json"; then
      CAPTURE_RETRYABLE=1
    else
      CAPTURE_RETRYABLE=0
    fi
    RESULTS="${RESULTS}| arc-timing | retryable-unmeasurable (arc-only-capture-jitter); see capture-retry.json | ⚠ |\n"
  fi
fi

# ── Phase 5: Output results ──
echo ""
echo -e "${BOLD}═══ Results ═══${NC}"
echo "Total frames compared: ${ALIGNED_COUNT:-$MIN_COUNT}"
echo -e "Pass: ${GREEN}${PASS}${NC}, Fail: ${RED}${FAIL}${NC}"
echo ""

# Self-calibration summary (opt-in, UI_CLONE_VMC_SELF_CALIBRATE=1): record
# both the per-frame ref-vs-ref noise floor and the ref-vs-ref arc spread
# that were actually measured this run, whether or not calibration ended up
# being needed to pass — so a reviewer can see the two numbers behind any
# widened verdict instead of just the widened result.
if [[ "${SELF_CAL_ACTIVE:-0}" -eq 1 ]]; then
  SELF_SSIM_STATS=$(python3 - "$SELF_SSIM_SERIES" <<'PY'
import sys
try:
    values = [float(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
except OSError:
    values = []
if not values:
    print("n/a n/a n/a")
else:
    values.sort()
    n = len(values)
    median = values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2
    print(f"{min(values):.6f} {median:.6f} {n}")
PY
)
  read -r SELF_SSIM_MIN SELF_SSIM_MEDIAN SELF_SSIM_COUNT <<< "$SELF_SSIM_STATS"
  REFCAL_ARC=$((REFCAL_LC - REFCAL_FC))
  REF_ARC_RAW=$((REF_LC_RAW - REF_FC))
  ARC_SPREAD=$((REF_ARC_RAW - REFCAL_ARC))
  [[ "$ARC_SPREAD" -lt 0 ]] && ARC_SPREAD=$((-ARC_SPREAD))
  echo "Self-calibration (ref recorded twice, same action):"
  echo "  ref-vs-refcal SSIM: min=${SELF_SSIM_MIN} median=${SELF_SSIM_MEDIAN} over ${SELF_SSIM_COUNT} frame(s), margin=${UI_CLONE_VMC_SELF_CALIBRATE_MARGIN}"
  echo "  ref-vs-refcal arc spread: ${ARC_SPREAD} frame(s) (ref arc ${REF_ARC_RAW}, refcal arc ${REFCAL_ARC})"
  echo "  frames whose effective threshold was widened below ${SSIM_THRESHOLD}: ${SELF_CAL_WIDENED_COUNT}/${ALIGNED_COUNT:-$MIN_COUNT}"
  echo ""
fi

if [[ "$FAIL" -gt 0 ]]; then
  echo "| Frame | SSIM | Status |"
  echo "|-------|------|--------|"
  if [[ "${UI_CLONE_VERBOSE_RESULTS:-0}" == "1" ]]; then
    printf '%b' "$RESULTS"
  else
    printf '%b' "$RESULTS" | ui_clone_print_result_excerpt
  fi
  echo ""
  echo "Diff images saved to: $OUT_DIR/diff-frames/"
  echo -e "${YELLOW}Investigate FAIL frames by reading diff images.${NC}"
fi

# Save results without a command-substitution heredoc. Large failure tables can
# fill Bash's internal heredoc pipe before `cat` starts reading it, deadlocking
# the comparison on macOS. A direct printf block has no intermediary pipe.
VERDICT_STATUS=FAIL
NOISE_BOUND_ONLY=0
SELF_CAL_USABLE=n/a
SELF_CAL_UNUSABLE=0
if [[ "${SELF_CAL_ACTIVE:-0}" -eq 1 && "$ACTION" != "splash" ]]; then
  SELF_CAL_UNUSABLE=$(self_calibration_unusable "$SELF_SSIM_SERIES" "$SSIM_THRESHOLD")
  [[ "$SELF_CAL_UNUSABLE" -eq 1 ]] && SELF_CAL_USABLE=no || SELF_CAL_USABLE=yes
fi
# Failures are noise-bound when each one sits within the margin of the
# reference's own second capture, or when that capture is unusable. An
# unusable series also cannot grant a pass through a rescued frame or arc.
if [[ "${SELF_CAL_ACTIVE:-0}" -eq 1 && "$ACTION" != "splash" \
      && "$FAIL" -eq "$LOOP_FAIL" \
      && (( "$FAIL" -gt 0 && ( "$LOOP_FAIL" -eq "$NOISE_BOUND_FRAMES" || "$SELF_CAL_UNUSABLE" -eq 1 ) ) \
          || ( "$SELF_CAL_UNUSABLE" -eq 1 \
               && ( "${SELF_CAL_RESCUED_COUNT:-0}" -gt 0 || "${ARC_CAL_RESCUED:-0}" -eq 1 ) ) ) ]]; then
  NOISE_BOUND_ONLY=1
fi
if [[ "$ACTION" == "splash" && -n "$SPLASH_MASK_SELECTORS" ]] \
    || [[ "$CAPTURE_RETRYABLE" -eq 1 ]] \
    || [[ "${SPLASH_ARC_UNMEASURABLE:-0}" -eq 1 && "$FAIL" -eq 0 ]] \
    || [[ "${SPLASH_STRUCTURAL_ONLY:-0}" -eq 1 && "$FAIL" -eq 0 ]]; then
  VERDICT_STATUS=UNMEASURABLE
elif [[ "$NOISE_BOUND_ONLY" -eq 1 ]]; then
  VERDICT_STATUS=NOISE-BOUND
elif [[ "$FAIL" -eq 0 ]]; then
  VERDICT_STATUS=PASS
fi
{
  printf '%s\n' \
    "Transition Compare Results" \
    "==========================" \
    "Original: $ORIG_URL" \
    "Implementation: $IMPL_URL" \
    "Action: $ACTION" \
    "Total frames: $MIN_COUNT" \
    "Pass: $PASS" \
    "Fail: $FAIL" \
    "Verdict: $VERDICT_STATUS" \
    "Self-calibration usable: $SELF_CAL_USABLE" \
    "Threshold: $SSIM_THRESHOLD" \
    "Splash mask selectors: ${SPLASH_MASK_SELECTORS:-none}" \
    "Splash mask scope: $([[ "$ACTION" == "splash" && -n "$SPLASH_MASK_SELECTORS" ]] && echo diagnostic-only || echo full-frame)" \
    ""
  printf '%b' "$RESULTS"
} > "$OUT_DIR/result.txt"

if [ "${SCROLL_INPUT_ACTIVE:-0}" -eq 1 ]; then
  python3 - "$OUT_DIR" "$VERDICT_STATUS" "${ALIGNED_COUNT:-0}" "$FPS" "${SELF_CAL_ACTIVE:-0}" "$PASS" "$FAIL" "$SSIM_THRESHOLD" <<'PY_SCROLL_RESULT'
import json, sys
from pathlib import Path
out, verdict, frames, fps, calibration, passed, failed, threshold = sys.argv[1:]
p = Path(out)
plan = json.loads((p / "scroll-input-plan.json").read_text())
(p / "scroll-input-comparison.json").write_text(json.dumps({
    "contractHash": plan["contractHash"], "area": "viewport", "masked": False,
    "verdict": verdict, "comparedFrames": int(frames), "fps": float(fps),
    "selfCalibrationActive": calibration == "1", "passFrames": int(passed),
    "failFrames": int(failed), "threshold": float(threshold),
}, indent=2) + "\n")
PY_SCROLL_RESULT
fi

if [[ "$ACTION" == "splash" && -n "$SPLASH_MASK_SELECTORS" ]]; then
  echo -e "${YELLOW}UNMEASURABLE${NC} — explicit splash mask is diagnostic-only; see splash-mask-*.txt"
  exit 2
elif [[ "$CAPTURE_RETRYABLE" -eq 1 ]]; then
  CAPTURE_RETRY_REASON=$(python3 -c '
import json
import sys
try:
    print(json.load(open(sys.argv[1], encoding="utf-8")).get("reason", "capture-jitter"))
except Exception:
    print("capture-jitter")
' "$OUT_DIR/capture-retry.json")
  if [[ "$CAPTURE_RETRY_REASON" == "arc-only-capture-jitter" ]]; then
    CAPTURE_RETRY_LABEL="arc-only capture jitter"
  else
    CAPTURE_RETRY_LABEL="$CAPTURE_RETRY_REASON"
  fi
  echo -e "${YELLOW}UNMEASURABLE${NC} — ${CAPTURE_RETRY_LABEL}; one fresh recording is allowed"
  exit 2
elif [[ "${SPLASH_ARC_UNMEASURABLE:-0}" -eq 1 && "$FAIL" -eq 0 ]]; then
  echo -e "${YELLOW}UNMEASURABLE${NC} — reference arc unstable; implementation timing not attributed"
  exit 2
elif [[ "${SPLASH_STRUCTURAL_ONLY:-0}" -eq 1 && "$FAIL" -eq 0 ]]; then
  echo -e "${YELLOW}UNMEASURABLE${NC} — splash structure resembles the reference, but strict temporal SSIM failed"
  exit 2
elif [[ "$NOISE_BOUND_ONLY" -eq 1 ]]; then
  if [[ "$SELF_CAL_UNUSABLE" -eq 1 ]]; then
    echo -e "${YELLOW}UNMEASURABLE${NC} — noise-bound: the reference does not reproduce itself in this ROI (more than half of ref-vs-refcal rows are below ${SSIM_THRESHOLD}); ${FAIL} failing and ${SELF_CAL_RESCUED_COUNT:-0} rescued frame(s) cannot establish implementation parity; the checker is the limit (never a pass)"
  else
    echo -e "${YELLOW}UNMEASURABLE${NC} — noise-bound: the reference fails against its own second recording in this ROI and all ${FAIL} failing frame(s) are within ${UI_CLONE_VMC_NOISE_BOUND_MARGIN} SSIM of that self score; the checker, not the implementation, is the limit (never a pass)"
  fi
  exit 2
elif [[ "$FAIL" -eq 0 ]]; then
  echo -e "${GREEN}ALL PASS${NC} — transition matches original"
  exit 0
else
  echo -e "${RED}${FAIL} FAIL${NC} — transition differs from original"
  exit 1
fi
