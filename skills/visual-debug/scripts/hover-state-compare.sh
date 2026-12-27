#!/usr/bin/env bash
# hover-state-compare.sh — 60fps video compare per hover-driven motion arc.
#
# Why this exists:
#   transition-compare.sh captures idle/hover as two screenshots and AE-diffs
#   the resting frames. The motion arc between them — button-press scale curve,
#   icon-morph easing, color-transition velocity — is invisible to that check.
#   Same bug class as video-motion-compare for scroll/splash motion: an impl
#   with same end state but different easing or duration passes the static
#   check while still feeling wrong to a user.
#
# This script:
#   - Reads regions.json for entries with a hover triggerType.
#   - Schedules every hover entry of a non-placeholder transition-spec.json
#     (live-capture promoted or authored) unconditionally: those are
#     obligations, not candidates, and the cap never drops them.
#   - Caps the remaining speculative targets at MAX_HOVER_TARGETS
#     (capture-transitions.md already dedupes before saving, so first-N in
#     document order is a reasonable sample) and lists what it dropped in the
#     result file.
#   - Runs scripts/verify/video-transition-compare.sh in `hover:<selector>` mode
#     per target — real-mouse hover via agent-browser, recorded at 60fps,
#     frame-by-frame SSIM compare.
#
# Usage:
#   bash hover-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>
#
# Env:
#   MAX_HOVER_TARGETS=5    — cap on SPECULATIVE hover targets evaluated
#                            (default 5). transition-spec.json hover
#                            obligations are exempt and always measured.
#   HOVER_EXIT_CAPTURE=0   — set to 1 to use `hover-and-out:<sel>` mode, which
#                            records entry AND exit arcs in one video (total
#                            duration ≈ 2 × RECORD_DURATION). Off by default
#                            because most hover designs are symmetric (the exit
#                            transition reverses the entry curve), so the extra
#                            recording time rarely surfaces new bugs. Enable
#                            when the site uses Webflow IX2 "On Mouse Leave"
#                            handlers, distinct exit easing in the CSS, or a
#                            group-hover unwind chain that the entry sweep
#                            cannot exercise.
#   VIEWPORTS=""           — comma-separated WxH list (e.g.
#                            "375x812,1280x800,1920x1080"). When set, the
#                            target loop runs once per viewport; results land
#                            in <ref-dir>/transitions/hover-state/<WxH>/<name>/.
#                            Default empty = single-viewport (back-compat); the
#                            inner script's VIEW_W/VIEW_H apply. Comprehensive-
#                            thorough callers should pass all four viewports to catch
#                            responsive hover regressions (mobile has no
#                            :hover; tablet collapses hover-to-tap; desktop
#                            fires the actual arc).
#
# Output: <ref-dir>/transitions/hover-state-result.txt (❌ on any failure)

set -uo pipefail

# W-4 (loop-ebpb-0): the reference follows prefers-color-scheme — a host
# OS theme flip (macOS auto-dark in the evening) silently captured the ref
# in dark mode and poisoned an entire compare cycle (footer dSSIM
# 0.0000065 -> 0.687 reading as catastrophic regression). Pin light unless
# the caller explicitly overrides.
: "${AGENT_BROWSER_COLOR_SCHEME:=light}"
export AGENT_BROWSER_COLOR_SCHEME
export UI_CLONE_VMC_HIDE_CANVAS="${UI_CLONE_VMC_HIDE_CANVAS:-beside}"  # a canvas that the target touches stays

# Source the timeout shim so macOS gets a working `timeout` cmd even when
# coreutils isn't installed. See scripts/lib/timeout-shim.sh.
_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SHIM="$_SCRIPT_DIR/../../../scripts/lib/timeout-shim.sh"
[ -f "$_SHIM" ] && . "$_SHIM" || true

# Navigation watchdog: shadows `agent-browser` so the pre-flight
# `agent-browser --session X open <ref-url>` probe fails fast on a
# dead/unreachable URL (UI_CLONE_AB_OPEN_TIMEOUT, default 30s) instead of
# hanging this gate. See lib/ab-timeout.sh header.
# shellcheck source=lib/ab-timeout.sh
[ -f "$_SCRIPT_DIR/lib/ab-timeout.sh" ] && . "$_SCRIPT_DIR/lib/ab-timeout.sh" || true

# Slow-load navigation recovery for the presence probe's reference open (the
# per-target recordings recover inside video-transition-compare.sh).
# shellcheck source=../../../scripts/lib/nav-recovery.sh
[ -f "$_SCRIPT_DIR/../../../scripts/lib/nav-recovery.sh" ] && . "$_SCRIPT_DIR/../../../scripts/lib/nav-recovery.sh" || true

MAX_HOVER_TARGETS="${MAX_HOVER_TARGETS:-5}"
HOVER_EXIT_CAPTURE="${HOVER_EXIT_CAPTURE:-0}"
VIEWPORTS="${VIEWPORTS:-}"

# Select hover action mode based on opt-in flag. video-transition-compare.sh
# accepts both `hover:<sel>` and `hover-and-out:<sel>`.
if [ "$HOVER_EXIT_CAPTURE" = "1" ]; then
  HOVER_MODE_PREFIX="hover-and-out"
else
  HOVER_MODE_PREFIX="hover"
fi

ORIG_URL="${1:?Usage: hover-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
IMPL_URL="${2:?Usage: hover-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
SESSION="${3:?Usage: hover-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
REF_DIR="${4:?Usage: hover-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"

if [[ "$REF_DIR" != /* ]]; then
  REF_DIR="$(pwd)/$REF_DIR"
fi

PROJECT_ROOT="${PLUGIN_ROOT:-${CODEX_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-${UI_CLONE_ROOT:-}}}}"
if [ -z "$PROJECT_ROOT" ]; then
  PROJECT_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
fi
SCRIPT_PROJECT_ROOT="$(cd "$_SCRIPT_DIR/../../.." && pwd)"
COMPARE="$PROJECT_ROOT/scripts/verify/video-transition-compare.sh"
CLEANUP_SESSIONS="$PROJECT_ROOT/scripts/verify/cleanup-sessions.sh"
FRAME_ALIGN="$PROJECT_ROOT/scripts/verify/lib/frame-align.sh"
REFERENCE_SELF_CALIBRATOR="${HOVER_REFERENCE_SELF_CALIBRATOR:-$PROJECT_ROOT/scripts/verify/lib/reference_self_calibration.py}"

# Keep selector-driven hover recordings focused on the control arc instead of
# a timer/video backdrop phase. The inner comparator applies the same bounded,
# symmetric dynamic mask as scroll-position capture and protects the hover
# target itself when it lives inside a declared dynamic region.
# shellcheck source=../../../scripts/verify/lib/position-compare.sh
POSITION_COMPARE_LIB="$PROJECT_ROOT/scripts/verify/lib/position-compare.sh"
if [ ! -f "$POSITION_COMPARE_LIB" ]; then
  POSITION_COMPARE_LIB="$SCRIPT_PROJECT_ROOT/scripts/verify/lib/position-compare.sh"
fi
if [ -f "$POSITION_COMPARE_LIB" ]; then
  . "$POSITION_COMPARE_LIB"
else
  echo "ERROR: required position-compare library not found: $POSITION_COMPARE_LIB" >&2
  exit 2
fi
VIDEO_COMPARE_DYNAMIC_SELECTORS="$(dynamic_selectors_from_spec "$REF_DIR/transition-spec.json")"
export VIDEO_COMPARE_DYNAMIC_SELECTORS

# Recorder contexts reload the page; pass the measured intro settle through
# so gated intros finish before targets are probed (recon.json introSettleMs).
# shellcheck source=lib/intro-settle.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/intro-settle.sh"
# shellcheck source=../../../scripts/lib/python.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/lib/python.sh"
if [ -z "${UI_CLONE_INTRO_SETTLE_MS:-}" ]; then
  UI_CLONE_INTRO_SETTLE_MS="$(intro_settle_wait_ms "$REF_DIR" 0)"
  export UI_CLONE_INTRO_SETTLE_MS
fi

# Start recording only after the reference has actually settled.
#
# video-transition-compare.sh waits PRE_ACTION_WAIT (default 3s) before the
# action. capture-states.sh MEASURED how long this reference takes to go quiet
# and wrote it to states/splash/summary.json `durationMs`. On
# one observed site that is 6256ms, so a 3s wait records the first
# seconds of an unsettled ref against a settled impl: the per-frame SSIM climbs
# monotonically 0.27 -> 0.899 across the run and the target is reported as
# divergent even though the hover arc itself matches.
#
# Use the measured settle plus a small margin, clamped so a pathological or
# missing measurement cannot stall the sweep. The existing default stays the
# floor, so a fast page is not slowed down.
if [ -z "${PRE_ACTION_WAIT:-}" ] && [ -f "$REF_DIR/states/splash/summary.json" ]; then
  _hs_settle=$(SPLASH_SUMMARY_PATH="$REF_DIR/states/splash/summary.json" python3 -c "
import json, math, os
try:
    d = json.load(open(os.environ['SPLASH_SUMMARY_PATH']))
    ms = d.get('durationMs')
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms <= 0:
        raise ValueError
    if d.get('timedOut'):
        raise ValueError  # capped, not settled — the number means nothing
    print(min(15, max(3, math.ceil(ms / 1000) + 1)))
except Exception:
    print('')
" 2>/dev/null || echo "")
  if [ -n "$_hs_settle" ]; then
    PRE_ACTION_WAIT="$_hs_settle"
    export PRE_ACTION_WAIT
    echo "  ▸ pre-action wait ${PRE_ACTION_WAIT}s (from measured ref settle)"
  fi
  unset _hs_settle
fi

TEMP_FILES=()
ACTIVE_HOVER_SESSION_PREFIXES=()

track_temp_file() {
  TEMP_FILES+=("$1")
}

register_hover_session() {
  local prefix="$1"
  local current
  if [ "${#ACTIVE_HOVER_SESSION_PREFIXES[@]}" -gt 0 ]; then
    for current in "${ACTIVE_HOVER_SESSION_PREFIXES[@]}"; do
      [ "$current" = "$prefix" ] && return 0
    done
  fi
  ACTIVE_HOVER_SESSION_PREFIXES+=("$prefix")
}

unregister_hover_session() {
  local prefix="$1"
  local current
  local remaining=()
  if [ "${#ACTIVE_HOVER_SESSION_PREFIXES[@]}" -gt 0 ]; then
    for current in "${ACTIVE_HOVER_SESSION_PREFIXES[@]}"; do
      [ "$current" = "$prefix" ] || remaining+=("$current")
    done
  fi
  if [ "${#remaining[@]}" -gt 0 ]; then
    ACTIVE_HOVER_SESSION_PREFIXES=("${remaining[@]}")
  else
    ACTIVE_HOVER_SESSION_PREFIXES=()
  fi
}

if [ ! -f "$COMPARE" ]; then
  echo "ERROR: video-transition-compare.sh not found at $COMPARE" >&2
  exit 2
fi

cleanup_hover_sessions() {  # <owned-session-prefix>
  if [ ! -f "$CLEANUP_SESSIONS" ]; then
    echo "hover-state: session cleanup helper not found: $CLEANUP_SESSIONS" >&2
    return 2
  fi
  local cleanup_attempt=1
  local cleanup_status=1
  while [ "$cleanup_attempt" -le 3 ]; do
    if bash "$CLEANUP_SESSIONS" "$1" >/dev/null 2>&1; then
      unregister_hover_session "$1"
      return 0
    else
      cleanup_status=$?
    fi
    cleanup_attempt=$((cleanup_attempt + 1))
    [ "$cleanup_attempt" -le 3 ] && sleep 0.2
  done
  return "$cleanup_status"
}

# shellcheck disable=SC2329  # invoked by the EXIT trap below
cleanup_hover_state_on_exit() {
  local status=$?
  local prefix
  trap - EXIT INT TERM
  if [ "${HOVER_RESULT_STARTED:-0}" -eq 1 ] && [ "${HOVER_RESULT_CLOSED:-0}" -ne 1 ]; then
    printf 'INCOMPLETE: run did not finish (exit %s) — UNMEASURABLE\n' "$status" >> "$RESULT"
  fi
  if [ "${#ACTIVE_HOVER_SESSION_PREFIXES[@]}" -gt 0 ]; then
    for prefix in "${ACTIVE_HOVER_SESSION_PREFIXES[@]}"; do
      cleanup_hover_sessions "$prefix" >/dev/null 2>&1 || true
    done
  fi
  if [ "${#TEMP_FILES[@]}" -gt 0 ]; then
    rm -f -- "${TEMP_FILES[@]}"
  fi
  exit "$status"
}

trap cleanup_hover_state_on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

capture_retry_reason() {  # <attempt-dir>
  python3 - "$1/capture-retry.json" <<'PY'
import json
import sys
try:
    payload = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    raise SystemExit(1)
reason = payload.get("reason")
if payload.get("status") != "retryable-unmeasurable" or not isinstance(reason, str):
    raise SystemExit(1)
print(reason)
PY
}

validate_contiguous_frames() {  # <frame-dir> <offset> <expected-rows>
  local frame_dir="$1"
  local offset="$2"
  local expected_rows="$3"
  local row frame
  for ((row = 1; row <= expected_rows; row++)); do
    frame=$(printf "%s/f-%06d.png" "$frame_dir" $((row + offset)))
    [ -f "$frame" ] || return 1
  done
}

clear_attempt_evidence() {  # <attempt-dir>
  local attempt_dir="$1"
  mkdir -p "$attempt_dir"
  rm -f \
    "$attempt_dir/capture.log" \
    "$attempt_dir/capture-retry.json" \
    "$attempt_dir/result.txt" \
    "$attempt_dir/target-rect-ref.json" \
    "$attempt_dir/target-rect-impl.json" \
    "$attempt_dir/reference-self-calibration.json" \
    "$attempt_dir/reference-self-complementary-calibration.json"
  rm -rf \
    "$attempt_dir/diff-frames" \
    "$attempt_dir/ref-frames" \
    "$attempt_dir/impl-frames" \
    "$attempt_dir/ref-delta-frames" \
    "$attempt_dir/impl-delta-frames" \
    "$attempt_dir/ref-video" \
    "$attempt_dir/impl-video"
}

complementary_provenance_allowed() {  # <trigger-type>
  [ "$1" = "css-hover" ] || [ "$1" = "synth-hover-css" ]
}

run_reference_self_calibration() {  # <first-dir> <retry-dir> [mode] [trigger-type] [provenance]
  local first_dir="$1"
  local retry_dir="$2"
  local mode="${3:-early}"
  local cal_trigger_type="${4:-}"
  local cal_provenance="${5:-$cal_trigger_type}"
  local out="$retry_dir/reference-self-calibration.json"
  local threshold="${SSIM_THRESHOLD:-0.90}"
  if [ "$mode" = "complementary" ]; then
    out="$retry_dir/reference-self-complementary-calibration.json"
  elif [ "$mode" = "static-discrete" ]; then
    out="$retry_dir/static-discrete-hover-state-calibration.json"
  fi
  rm -f "$out"
  [ -f "$FRAME_ALIGN" ] || return 2
  [ -f "$REFERENCE_SELF_CALIBRATOR" ] || return 2
  # shellcheck source=/dev/null
  source "$FRAME_ALIGN"
  local first_ref="$first_dir/ref-delta-frames"
  local retry_ref="$retry_dir/ref-delta-frames"
  local first_timing="$first_dir/ref-frames"
  local retry_timing="$retry_dir/ref-frames"
  local first_fc retry_fc first_total retry_total
  local self_series="$retry_dir/diff-frames/reference-self-ssim.txt"
  local first_cross_series="$first_dir/diff-frames/target-raw-ssim.txt"
  local cross_series="$retry_dir/diff-frames/target-raw-ssim.txt"
  first_fc=$(cat "$first_timing/.first-change" 2>/dev/null) || return 2
  retry_fc=$(cat "$retry_timing/.first-change" 2>/dev/null) || return 2
  [[ "$first_fc" =~ ^[0-9]+$ && "$retry_fc" =~ ^[0-9]+$ ]] || return 2
  CAL_FIRST_OFF=$((first_fc - 1))
  CAL_RETRY_OFF=$((retry_fc - 1))
  first_total=$(find "$first_ref" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')
  retry_total=$(find "$retry_ref" -maxdepth 1 -type f -name 'f-*.png' | wc -l | tr -d ' ')
  CAL_EXPECTED_ROWS=$((first_total - CAL_FIRST_OFF < retry_total - CAL_RETRY_OFF ? first_total - CAL_FIRST_OFF : retry_total - CAL_RETRY_OFF))
  [ "$CAL_EXPECTED_ROWS" -gt 0 ] || return 2
  validate_contiguous_frames "$first_ref" "$CAL_FIRST_OFF" "$CAL_EXPECTED_ROWS" || return 2
  validate_contiguous_frames "$retry_ref" "$CAL_RETRY_OFF" "$CAL_EXPECTED_ROWS" || return 2
  CAL_SELF_SERIES="$self_series"
  CAL_FIRST_CROSS_SERIES="$first_cross_series"
  CAL_CROSS_SERIES="$cross_series"
  CAL_FIRST_CAPTURE="$first_dir/capture-retry.json"
  CAL_RETRY_CAPTURE="$retry_dir/capture-retry.json"
  CAL_FIRST_REF_TARGET="$first_dir/ref-video/target-rect.raw.json"
  CAL_FIRST_IMPL_TARGET="$first_dir/impl-video/target-rect.raw.json"
  CAL_RETRY_REF_TARGET="$retry_dir/ref-video/target-rect.raw.json"
  CAL_RETRY_IMPL_TARGET="$retry_dir/impl-video/target-rect.raw.json"
  CAL_FIRST_REF_ACTION="$first_dir/ref-video/hover-action.raw.json"
  CAL_FIRST_IMPL_ACTION="$first_dir/impl-video/hover-action.raw.json"
  CAL_RETRY_REF_ACTION="$retry_dir/ref-video/hover-action.raw.json"
  CAL_RETRY_IMPL_ACTION="$retry_dir/impl-video/hover-action.raw.json"
  CAL_FIRST_REF_SOURCE="$first_dir/ref-video/source-metadata.json"
  CAL_FIRST_IMPL_SOURCE="$first_dir/impl-video/source-metadata.json"
  CAL_RETRY_REF_SOURCE="$retry_dir/ref-video/source-metadata.json"
  CAL_RETRY_IMPL_SOURCE="$retry_dir/impl-video/source-metadata.json"
  CAL_FIRST_REF_RAW="$first_dir/ref-video/raw.webm"
  CAL_FIRST_IMPL_RAW="$first_dir/impl-video/raw.webm"
  CAL_RETRY_REF_RAW="$retry_dir/ref-video/raw.webm"
  CAL_RETRY_IMPL_RAW="$retry_dir/impl-video/raw.webm"
  CAL_STANDARD_RECEIPT="$retry_dir/reference-self-calibration.json"
  CAL_FIRST_ATTEMPT="${first_dir##*/}"
  CAL_RETRY_ATTEMPT="${retry_dir##*/}"
  CAL_ACTION="${HOVER_MODE_PREFIX}:${SELECTOR}"
  CAL_TRIGGER_TYPE="$cal_trigger_type"
  CAL_PROVENANCE="$cal_provenance"
  mkdir -p "$(dirname "$self_series")"
  compute_ssim_series \
    "$first_ref" "$CAL_FIRST_OFF" \
    "$retry_ref" "$CAL_RETRY_OFF" \
    "$CAL_EXPECTED_ROWS" "${UI_CLONE_VMC_JITTER_FRAMES:-1}" "$threshold" \
    > "$self_series"
  local calibrator_args=(
    --reference-self-series "$self_series"
    --first-cross-series "$first_cross_series"
    --retry-cross-series "$cross_series"
    --threshold "$threshold"
    --expected-rows "$CAL_EXPECTED_ROWS"
    --first-offset "$CAL_FIRST_OFF"
    --retry-offset "$CAL_RETRY_OFF"
    --first-attempt "$CAL_FIRST_ATTEMPT"
    --retry-attempt "$CAL_RETRY_ATTEMPT"
    --action "$CAL_ACTION"
    --first-capture-retry "$first_dir/capture-retry.json"
    --retry-capture-retry "$retry_dir/capture-retry.json"
    --out "$out"
  )
  if [ "$mode" = "complementary" ]; then
    calibrator_args+=(
      --complementary
      --first-ref-target "$CAL_FIRST_REF_TARGET"
      --first-impl-target "$CAL_FIRST_IMPL_TARGET"
      --retry-ref-target "$CAL_RETRY_REF_TARGET"
      --retry-impl-target "$CAL_RETRY_IMPL_TARGET"
      --trigger-type "$CAL_TRIGGER_TYPE"
      --provenance "$CAL_PROVENANCE"
    )
  elif [ "$mode" = "static-discrete" ]; then
    calibrator_args+=(
      --static-discrete
      --first-ref-target "$CAL_FIRST_REF_TARGET"
      --first-impl-target "$CAL_FIRST_IMPL_TARGET"
      --retry-ref-target "$CAL_RETRY_REF_TARGET"
      --retry-impl-target "$CAL_RETRY_IMPL_TARGET"
      --first-ref-action "$CAL_FIRST_REF_ACTION"
      --first-impl-action "$CAL_FIRST_IMPL_ACTION"
      --retry-ref-action "$CAL_RETRY_REF_ACTION"
      --retry-impl-action "$CAL_RETRY_IMPL_ACTION"
      --first-ref-source-metadata "$CAL_FIRST_REF_SOURCE"
      --first-impl-source-metadata "$CAL_FIRST_IMPL_SOURCE"
      --retry-ref-source-metadata "$CAL_RETRY_REF_SOURCE"
      --retry-impl-source-metadata "$CAL_RETRY_IMPL_SOURCE"
      --standard-calibration-receipt "$CAL_STANDARD_RECEIPT"
    )
  fi
  if [ -n "${HOVER_REFERENCE_SELF_CALIBRATOR:-}" ]; then
    "$REFERENCE_SELF_CALIBRATOR" "${calibrator_args[@]}"
  else
    python3 "$REFERENCE_SELF_CALIBRATOR" "${calibrator_args[@]}"
  fi
}

valid_reference_self_calibration() {  # <receipt> [pass|clean-divergence]
  local expected="${2:-pass}"
  python3 - \
    "$1" "$expected" "$CAL_SELF_SERIES" "$CAL_CROSS_SERIES" \
    "$CAL_FIRST_CROSS_SERIES" \
    "$CAL_FIRST_CAPTURE" "$CAL_RETRY_CAPTURE" \
    "$CAL_FIRST_REF_TARGET" "$CAL_FIRST_IMPL_TARGET" \
    "$CAL_RETRY_REF_TARGET" "$CAL_RETRY_IMPL_TARGET" \
    "$CAL_FIRST_REF_ACTION" "$CAL_FIRST_IMPL_ACTION" \
    "$CAL_RETRY_REF_ACTION" "$CAL_RETRY_IMPL_ACTION" \
    "$CAL_FIRST_REF_SOURCE" "$CAL_FIRST_IMPL_SOURCE" \
    "$CAL_RETRY_REF_SOURCE" "$CAL_RETRY_IMPL_SOURCE" \
    "$CAL_STANDARD_RECEIPT" \
    "$CAL_FIRST_REF_RAW" "$CAL_FIRST_IMPL_RAW" \
    "$CAL_RETRY_REF_RAW" "$CAL_RETRY_IMPL_RAW" \
    "${SSIM_THRESHOLD:-0.90}" \
    "$CAL_EXPECTED_ROWS" "$CAL_FIRST_OFF" "$CAL_RETRY_OFF" \
    "$CAL_FIRST_ATTEMPT" "$CAL_RETRY_ATTEMPT" "$CAL_ACTION" \
    "${CAL_TRIGGER_TYPE:-}" "${CAL_PROVENANCE:-}" <<'PY'
import hashlib
import json
import math
import sys
from fractions import Fraction

def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def values(path):
    parsed = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                parsed.append(float(line))
    return parsed

def failure_rows(series, threshold):
    return [index + 1 for index, value in enumerate(series) if value < threshold]

try:
    (
        receipt, expected, self_series, cross_series, first_cross_series,
        first_capture, retry_capture, first_ref_target, first_impl_target,
        retry_ref_target, retry_impl_target, first_ref_action, first_impl_action,
        retry_ref_action, retry_impl_action, first_ref_source, first_impl_source,
        retry_ref_source, retry_impl_source, standard_receipt,
        first_ref_raw, first_impl_raw, retry_ref_raw, retry_impl_raw,
        threshold, expected_rows,
        first_offset, retry_offset, first_attempt, retry_attempt, action,
        trigger_type, provenance,
    ) = sys.argv[1:]
    payload = json.load(open(receipt, encoding="utf-8"))
    expected_rows = int(expected_rows)
    first_offset = int(first_offset)
    retry_offset = int(retry_offset)
    threshold = float(threshold)
    selector = action.split(":", 1)[1] if ":" in action else action
    if not selector:
        raise SystemExit(1)
    self_values = values(self_series)
    first_cross_values = values(first_cross_series)
    cross_values = values(cross_series)
    self_rows = len(self_values)
    first_cross_rows = len(first_cross_values)
    cross_rows = len(cross_values)
    first_failure_rows = failure_rows(first_cross_values, threshold)
    retry_failure_rows = failure_rows(cross_values, threshold)
    first_payload = json.load(open(first_capture, encoding="utf-8"))
    retry_payload = json.load(open(retry_capture, encoding="utf-8"))
    target_paths = {
        "firstRef": first_ref_target,
        "firstImpl": first_impl_target,
        "retryRef": retry_ref_target,
        "retryImpl": retry_impl_target,
    }
    target_payloads = {}
    if all(__import__("os").path.exists(path) for path in target_paths.values()):
        target_payloads = {
            name: json.load(open(path, encoding="utf-8"))
            for name, path in target_paths.items()
        }
    action_paths = {
        "firstRef": first_ref_action,
        "firstImpl": first_impl_action,
        "retryRef": retry_ref_action,
        "retryImpl": retry_impl_action,
    }
    source_paths = {
        "first": {"ref": first_ref_source, "impl": first_impl_source},
        "retry": {"ref": retry_ref_source, "impl": retry_impl_source},
    }
    standard_payload = json.load(open(standard_receipt, encoding="utf-8")) if __import__("os").path.exists(standard_receipt) else {}
except Exception:
    raise SystemExit(1)

def unwrap(value):
    for _ in range(4):
        if isinstance(value, dict) and isinstance(value.get("data"), dict) and "result" in value["data"]:
            value = value["data"]["result"]
            continue
        if isinstance(value, str):
            value = json.loads(value)
            continue
        break
    return value

def target_summary(payload):
    payload = unwrap(payload)
    rect = payload.get("rect") if isinstance(payload, dict) else None
    transition = payload.get("transition") if isinstance(payload, dict) else None
    return {
        "found": payload.get("found") if isinstance(payload, dict) else None,
        "selector": payload.get("selector") if isinstance(payload, dict) else None,
        "matchIndex": payload.get("matchIndex") if isinstance(payload, dict) else None,
        "matchCount": payload.get("matchCount") if isinstance(payload, dict) else None,
        "rect": {
            "x": rect.get("x") if isinstance(rect, dict) else None,
            "y": rect.get("y") if isinstance(rect, dict) else None,
            "width": rect.get("width") if isinstance(rect, dict) else None,
            "height": rect.get("height") if isinstance(rect, dict) else None,
        },
        "transition": {
            "property": transition.get("property") if isinstance(transition, dict) else None,
            "duration": transition.get("duration") if isinstance(transition, dict) else None,
            "delay": transition.get("delay") if isinstance(transition, dict) else None,
            "timingFunction": transition.get("timingFunction") if isinstance(transition, dict) else None,
        },
        "state": payload.get("state") if isinstance(payload.get("state"), dict) else None,
    }

def parse_number_list(raw):
    if not isinstance(raw, str) or not raw:
        return None
    values = []
    for part in raw.split(","):
        try:
            value = float(part.strip())
        except ValueError:
            return None
        if not math.isfinite(value):
            return None
        values.append(value)
    return values

def parse_css_list(raw):
    if not isinstance(raw, str) or not raw:
        return None
    parts = []
    depth = 0
    start = 0
    for index, char in enumerate(raw):
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                return None
            depth -= 1
        elif char == "," and depth == 0:
            part = raw[start:index].strip()
            if not part:
                return None
            parts.append(part)
            start = index + 1
    if depth != 0:
        return None
    final = raw[start:].strip()
    if not final:
        return None
    parts.append(final)
    return tuple(parts)

def transition_contract_key(transition):
    if not isinstance(transition, dict):
        return None
    properties = parse_css_list(transition.get("property"))
    durations = parse_number_list(transition.get("duration"))
    delays = parse_number_list(transition.get("delay"))
    timings = parse_css_list(transition.get("timingFunction"))
    if not properties or not durations or not delays or not timings:
        return None
    count = len(properties)
    effective_durations = tuple(
        durations[index % len(durations)] for index in range(count)
    )
    if max(effective_durations) <= 0:
        return None
    return (
        properties,
        effective_durations,
        tuple(delays[index % len(delays)] for index in range(count)),
        tuple(timings[index % len(timings)] for index in range(count)),
    )

def hover_rect_delta(idle_rect, hover_rect):
    rects = []
    for rect in (idle_rect, hover_rect):
        if not isinstance(rect, dict):
            return None
        raw_values = tuple(rect.get(key) for key in ("x", "y", "width", "height"))
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in raw_values
        ):
            return None
        values = tuple(float(value) for value in raw_values)
        if values[2] <= 0 or values[3] <= 0:
            return None
        rects.append(values)
    idle, hover = rects
    epsilon = 1e-6
    if (
        max(idle[2], hover[2]) / min(idle[2], hover[2]) > 1.25 + epsilon
        or max(idle[3], hover[3]) / min(idle[3], hover[3]) > 1.25 + epsilon
        or abs(hover[0] - idle[0]) > max(idle[2], hover[2]) * 0.25 + epsilon
        or abs(hover[1] - idle[1]) > max(idle[3], hover[3]) * 0.25 + epsilon
    ):
        return None
    return tuple(hover[index] - idle[index] for index in range(4))

def hover_rect_deltas_match(deltas):
    if not deltas:
        return False
    expected = deltas[0]
    return all(
        all(abs(value - expected[index]) <= 1e-6 for index, value in enumerate(delta))
        for delta in deltas[1:]
    )

target_block = {}
if target_payloads:
    target_block = {
        name: {"sha256": sha256(path), "payload": target_summary(target_payloads[name])}
        for name, path in target_paths.items()
    }
target_payloads_ok = set(target_block) == {"firstRef", "firstImpl", "retryRef", "retryImpl"}
target_identity = None
target_transition_key = None
target_dimensions = []
for target_item in target_block.values():
    target_payload = target_item.get("payload")
    rect = target_payload.get("rect") if isinstance(target_payload, dict) else None
    transition = target_payload.get("transition") if isinstance(target_payload, dict) else None
    candidate_transition_key = transition_contract_key(transition)
    identity = {
        "selector": target_payload.get("selector") if isinstance(target_payload, dict) else None,
        "matchIndex": target_payload.get("matchIndex") if isinstance(target_payload, dict) else None,
        "matchCount": target_payload.get("matchCount") if isinstance(target_payload, dict) else None,
    }
    width = rect.get("width") if isinstance(rect, dict) else None
    height = rect.get("height") if isinstance(rect, dict) else None
    if (
        not isinstance(target_payload, dict)
        or target_payload.get("found") is not True
        or target_payload.get("selector") != selector
        or not isinstance(rect, dict)
        or isinstance(width, bool)
        or isinstance(height, bool)
        or not isinstance(width, (int, float))
        or not isinstance(height, (int, float))
        or not math.isfinite(float(width))
        or not math.isfinite(float(height))
        or float(width) <= 0
        or float(height) <= 0
        or candidate_transition_key is None
    ):
        target_payloads_ok = False
        break
    target_identity = identity if target_identity is None else target_identity
    target_transition_key = (
        candidate_transition_key
        if target_transition_key is None
        else target_transition_key
    )
    if identity != target_identity or candidate_transition_key != target_transition_key:
        target_payloads_ok = False
        break
    target_dimensions.append((float(width), float(height)))
if target_payloads_ok and target_dimensions:
    target_widths = [item[0] for item in target_dimensions]
    target_heights = [item[1] for item in target_dimensions]
    target_payloads_ok = (
        min(target_widths) > 0
        and min(target_heights) > 0
        and max(target_widths) / min(target_widths) <= 1.25
        and max(target_heights) / min(target_heights) <= 1.25
    )
action_block = {}
if all(__import__("os").path.exists(path) for path in action_paths.values()):
    action_block = {
        name: {
            "sha256": sha256(path),
            "payload": target_summary(json.load(open(path, encoding="utf-8"))),
        }
        for name, path in action_paths.items()
    }
source_block = {}
if all(__import__("os").path.exists(path) for sides in source_paths.values() for path in sides.values()):
    source_block = {
        attempt: {
            side: {
                "sha256": sha256(path),
                "payload": json.load(open(path, encoding="utf-8")),
            }
            for side, path in sides.items()
        }
        for attempt, sides in source_paths.items()
    }
raw_paths = {
    "first": {"ref": first_ref_raw, "impl": first_impl_raw},
    "retry": {"ref": retry_ref_raw, "impl": retry_impl_raw},
}

WATCHED = (
    "color", "backgroundColor", "borderTopColor", "borderRightColor",
    "borderBottomColor", "borderLeftColor", "opacity", "transform", "filter",
    "boxShadow", "textDecorationLine", "textDecorationColor", "fontWeight",
    "letterSpacing",
)
CSS_MAP = {
    "color": ("color",),
    "background": ("backgroundColor",),
    "background-color": ("backgroundColor",),
    "border": ("borderTopColor", "borderRightColor", "borderBottomColor", "borderLeftColor"),
    "border-top-color": ("borderTopColor",),
    "border-right-color": ("borderRightColor",),
    "border-bottom-color": ("borderBottomColor",),
    "border-left-color": ("borderLeftColor",),
    "border-color": ("borderTopColor", "borderRightColor", "borderBottomColor", "borderLeftColor"),
    "opacity": ("opacity",),
    "transform": ("transform",),
    "filter": ("filter",),
    "box-shadow": ("boxShadow",),
    "text-decoration-line": ("textDecorationLine",),
    "text-decoration-color": ("textDecorationColor",),
    "font-weight": ("fontWeight",),
    "letter-spacing": ("letterSpacing",),
}

def declared_transition_duration_ms(transition, changed_keys, idle_style, hover_style):
    transition_key = transition_contract_key(transition)
    if transition_key is None or not changed_keys:
        return None
    properties, durations, delays, _ = transition_key
    effective = []
    covered_changed_keys = set()
    for prop, duration, delay in zip(properties, durations, delays):
        prop = prop.lower()
        if prop == "all":
            mapped = set(WATCHED)
        elif prop in CSS_MAP:
            mapped = set(CSS_MAP[prop])
        else:
            return None
        if prop == "color":
            for key in (
                "borderTopColor", "borderRightColor", "borderBottomColor",
                "borderLeftColor", "textDecorationColor",
            ):
                if idle_style[key] == idle_style["color"] and hover_style[key] == hover_style["color"]:
                    mapped.add(key)
        changed_for_property = changed_keys.intersection(mapped)
        if duration <= 0 or not changed_for_property:
            continue
        effective_ms = max(0.0, duration + delay) * 1000.0
        if effective_ms <= 0:
            return None
        effective.append(effective_ms)
        covered_changed_keys.update(changed_for_property)
    if covered_changed_keys != changed_keys or not effective:
        return None
    return max(effective)

def source_bins(rows, ratio, offset=0):
    return sorted({((offset + row - 1) // ratio) + 1 for row in rows})

def attempt_extracted_fps(attempt):
    sides = source_block.get(attempt, {})
    values = []
    for side in ("ref", "impl"):
        item = sides.get(side)
        payload = item.get("payload") if isinstance(item, dict) else None
        if not isinstance(payload, dict):
            return None
        value = payload.get("extractedFps")
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
            or float(value) <= 0
            or not float(value).is_integer()
        ):
            return None
        values.append(float(value))
    return values[0] if values[0] == values[1] else None

def normalize_ancestor_class_path(path):
    if (
        not isinstance(path, list)
        or not path
        or len(path) > 6
        or any(not isinstance(raw, str) or not raw for raw in path)
    ):
        return None
    normalized = []
    for raw in path:
        if raw.startswith("."):
            return None
        if "#" in raw:
            normalized.append(raw)
            continue
        tag, *classes = raw.split(".")
        if not tag:
            return None
        kept = [
            token
            for token in classes
            if not (token.startswith("h_") and token[2:].isdigit())
        ]
        normalized.append(".".join([tag, *kept]) if kept else tag)
    return normalized

def state_of(path):
    payload = unwrap(json.load(open(path, encoding="utf-8")))
    state = payload.get("state") if isinstance(payload, dict) else None
    watched = state.get("watchedStyle") if isinstance(state, dict) else None
    ancestors = normalize_ancestor_class_path(
        state.get("ancestorClassPath") if isinstance(state, dict) else None
    )
    if not isinstance(watched, dict) or ancestors is None:
        return None
    bounded = {key: watched.get(key) for key in WATCHED}
    if any(not isinstance(value, str) for value in bounded.values()):
        return None
    return {"watchedStyle": bounded, "ancestorClassPath": ancestors}

def static_validator_ok():
    if not source_block or not action_block or not target_payloads_ok:
        return False
    source_ratio = None
    for attempt, sides in source_block.items():
        for side, item in sides.items():
            source_payload = item.get("payload")
            if not isinstance(source_payload, dict):
                return False
            if source_payload.get("rawWebmSha256") != sha256(raw_paths[attempt][side]):
                return False
            ratio = source_payload.get("sourceToExtractedRatio")
            source_fps = source_payload.get("sourceFps")
            extracted_fps = source_payload.get("extractedFps")
            extracted_fps_number = (
                float(extracted_fps)
                if isinstance(extracted_fps, (int, float))
                and not isinstance(extracted_fps, bool)
                and math.isfinite(float(extracted_fps))
                and float(extracted_fps) > 0
                and float(extracted_fps).is_integer()
                else None
            )
            try:
                r_rate = Fraction(source_payload.get("rFrameRate"))
                avg_rate = Fraction(source_payload.get("avgFrameRate"))
            except Exception:
                return False
            if (
                source_payload.get("cfr") is not True
                or r_rate <= 0
                or avg_rate <= 0
                or r_rate != avg_rate
                or not isinstance(source_fps, (int, float))
                or isinstance(source_fps, bool)
                or not math.isfinite(float(source_fps))
                or abs(float(source_fps) - float(r_rate)) > 1e-6
                or not isinstance(ratio, int)
                or isinstance(ratio, bool)
                or ratio <= 0
                or extracted_fps_number is None
                or Fraction(int(extracted_fps_number), 1) / r_rate != ratio
            ):
                return False
            source_ratio = ratio if source_ratio is None else source_ratio
            if source_ratio != ratio:
                return False
    self_failure_rows = failure_rows(self_values, threshold)
    if any(row > expected_rows for row in self_failure_rows):
        return False
    self_clean_or_failures_inside_window = (
        not self_failure_rows
        or all(row <= expected_rows for row in self_failure_rows)
    )
    first_self_bins = source_bins(self_failure_rows, source_ratio, first_offset)
    retry_self_bins = source_bins(self_failure_rows, source_ratio, retry_offset)
    if self_failure_rows:
        if not first_self_bins or not retry_self_bins:
            return False
        if first_self_bins != list(range(first_self_bins[0], first_self_bins[-1] + 1)):
            return False
        if retry_self_bins != list(range(retry_self_bins[0], retry_self_bins[-1] + 1)):
            return False
    first_bins = source_bins(first_failure_rows, source_ratio, first_offset)
    retry_bins = source_bins(retry_failure_rows, source_ratio, retry_offset)
    if not first_bins or not retry_bins:
        return False
    source_subset_ok = set(first_bins).issubset(set(first_self_bins)) and set(retry_bins).issubset(set(retry_self_bins))
    tail_ok = True
    for index, value in enumerate(first_cross_values, start=1):
        if ((first_offset + index - 1) // source_ratio) + 1 not in first_self_bins and value < threshold:
            tail_ok = False
            break
    for index, value in enumerate(cross_values, start=1):
        if ((retry_offset + index - 1) // source_ratio) + 1 not in retry_self_bins and value < threshold:
            tail_ok = False
            break
    early_tail_ok = (
        isinstance(first_payload.get("earlyWindowRows"), int)
        and isinstance(retry_payload.get("earlyWindowRows"), int)
        and all(
            value >= threshold
            for index, value in enumerate(first_cross_values, start=1)
            if index > first_payload["earlyWindowRows"]
        )
        and all(
            value >= threshold
            for index, value in enumerate(cross_values, start=1)
            if index > retry_payload["earlyWindowRows"]
        )
    )
    def runtime_receipt_ok(receipt, values, rows, attempt):
        failures = failure_rows(values, threshold)
        early = receipt.get("earlyWindowRows")
        seconds = receipt.get("earlyWindowSeconds")
        fps = receipt.get("extractedFps")
        source_fps = attempt_extracted_fps(attempt)
        if (
            not isinstance(seconds, (int, float))
            or isinstance(seconds, bool)
            or not math.isfinite(float(seconds))
            or float(seconds) <= 0
            or float(seconds) > 0.5
            or not isinstance(fps, (int, float))
            or isinstance(fps, bool)
            or not math.isfinite(float(fps))
            or float(fps) <= 0
            or not float(fps).is_integer()
            or float(source_fps) != float(fps)
        ):
            return False
        expected_early = max(1, math.ceil(float(seconds) * float(fps)))
        return (
            receipt.get("schemaVersion") == 1
            and receipt.get("status") == "retryable-unmeasurable"
            and receipt.get("reason") == "early-window-capture-phase"
            and receipt.get("selector") == selector
            and receipt.get("threshold") == threshold
            and receipt.get("rows") == rows
            and receipt.get("failureRows") == failures
            and receipt.get("failures") == len(failures)
            and bool(failures)
            and receipt.get("lastFailureRow") == max(failures)
            and receipt.get("firstStablePassingRow") == max(failures) + 1
            and isinstance(early, int)
            and not isinstance(early, bool)
            and early == expected_early
            and rows > early
            and receipt.get("firstStablePassingRow") <= rows
            and max(failures) <= early
        )
    runtime_receipts_ok = runtime_receipt_ok(first_payload, first_cross_values, first_cross_rows, "first") and runtime_receipt_ok(retry_payload, cross_values, cross_rows, "retry")
    runtime_row_count_drift_ok = (
        isinstance(source_ratio, int)
        and not isinstance(source_ratio, bool)
        and source_ratio > 0
        and isinstance(first_payload.get("earlyWindowRows"), int)
        and not isinstance(first_payload.get("earlyWindowRows"), bool)
        and isinstance(retry_payload.get("earlyWindowRows"), int)
        and not isinstance(retry_payload.get("earlyWindowRows"), bool)
        and self_rows == expected_rows
        and first_cross_rows >= first_payload["earlyWindowRows"]
        and cross_rows >= retry_payload["earlyWindowRows"]
        and abs(first_cross_rows - expected_rows) <= source_ratio
        and abs(cross_rows - expected_rows) <= source_ratio
        and abs(first_cross_rows - cross_rows) <= 2 * source_ratio
    )
    idle_states = {name: state_of(path) for name, path in target_paths.items()}
    hover_states = {name: state_of(path) for name, path in action_paths.items()}
    if any(value is None for value in idle_states.values()) or any(value is None for value in hover_states.values()):
        return False
    if any(value != idle_states["firstRef"] for value in idle_states.values()):
        return False
    if any(value != hover_states["firstRef"] for value in hover_states.values()):
        return False
    idle_style = idle_states["firstRef"]["watchedStyle"]
    hover_style = hover_states["firstRef"]["watchedStyle"]
    delta = {key for key in WATCHED if idle_style[key] != hover_style[key]}
    if not delta:
        return False
    def runtime_proof_ok(state_change_mode):
        if state_change_mode not in {"static-discrete", "declared-transition"}:
            return False
        runtime_latencies = []
        for name in action_paths:
            raw_action = unwrap(json.load(open(action_paths[name], encoding="utf-8")))
            proof = raw_action.get("hoverProof") if isinstance(raw_action, dict) else None
            target_payload = target_block[name]["payload"]
            if not isinstance(proof, dict):
                return False
            times = [
                proof.get("armedAt"),
                proof.get("moveAt"),
                proof.get("firstPointerEvent"),
                proof.get("firstCommitRaf"),
                proof.get("firstHoverRaf"),
                proof.get("stableAt"),
            ]
            if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)) for value in times):
                return False
            armed, move, pointer, first_commit, first_hover, stable = [float(value) for value in times]
            if not (armed < move <= pointer <= first_hover <= first_commit <= stable):
                return False
            latency = first_commit - pointer
            stable_count = proof.get("stableHoverRafCount")
            max_active_animation_count = proof.get("maxActiveAnimationCount")
            if (
                proof.get("schemaVersion") != 1
                or proof.get("selector") != target_payload.get("selector")
                or proof.get("matchIndex") != target_payload.get("matchIndex")
                or proof.get("matchCount") != target_payload.get("matchCount")
                or proof.get("pointerObserved") is not True
                or proof.get("rafObserved") is not True
                or proof.get("done") is not True
                or not isinstance(stable_count, int)
                or isinstance(stable_count, bool)
                or stable_count < 2
                or not isinstance(max_active_animation_count, int)
                or isinstance(max_active_animation_count, bool)
            ):
                return False
            initial = proof.get("initial")
            commit = proof.get("commit")
            final = proof.get("final")
            if not isinstance(initial, dict) or not isinstance(commit, dict) or not isinstance(final, dict):
                return False
            if (
                initial.get("watchedStyle") != idle_states[name]["watchedStyle"]
                or normalize_ancestor_class_path(initial.get("ancestorClassPath")) != idle_states[name]["ancestorClassPath"]
                or initial.get("activeAnimationCount") != 0
                or commit.get("watchedStyle") != hover_states[name]["watchedStyle"]
                or normalize_ancestor_class_path(commit.get("ancestorClassPath")) != hover_states[name]["ancestorClassPath"]
                or commit.get("hovered") is not True
                or final.get("watchedStyle") != hover_states[name]["watchedStyle"]
                or normalize_ancestor_class_path(final.get("ancestorClassPath")) != hover_states[name]["ancestorClassPath"]
                or final.get("hovered") is not True
                or sorted(proof.get("changedStyleKeys", [])) != sorted(delta)
            ):
                return False
            mutation_value = proof.get("firstMutation")
            mutation = (
                float(mutation_value)
                if isinstance(mutation_value, (int, float))
                and not isinstance(mutation_value, bool)
                and math.isfinite(float(mutation_value))
                else None
            )
            mutation_snapshot = proof.get("mutation")
            if state_change_mode == "static-discrete":
                if (
                    mutation is None
                    or not (pointer <= mutation <= first_commit)
                    or latency > 50
                    or proof.get("mutationObserved") is not True
                    or max_active_animation_count != 0
                    or not isinstance(mutation_snapshot, dict)
                    or mutation_snapshot.get("time") != proof.get("firstMutation")
                    or normalize_ancestor_class_path(mutation_snapshot.get("ancestorClassPath")) != hover_states[name]["ancestorClassPath"]
                ):
                    return False
            elif state_change_mode == "declared-transition":
                expected_duration_ms = declared_transition_duration_ms(
                    target_payload.get("transition"),
                    set(delta),
                    idle_states[name]["watchedStyle"],
                    hover_states[name]["watchedStyle"],
                )
                if (
                    max_active_animation_count < 1
                    or first_hover - pointer > 50
                    or expected_duration_ms is None
                    or abs(latency - expected_duration_ms) > 50
                ):
                    return False
                if mutation is None:
                    if proof.get("mutationObserved") is not False or mutation_snapshot is not None:
                        return False
                elif (
                    proof.get("mutationObserved") is not True
                    or not isinstance(mutation_snapshot, dict)
                    or not (pointer <= mutation <= first_commit)
                    or mutation_snapshot.get("time") != proof.get("firstMutation")
                    or normalize_ancestor_class_path(mutation_snapshot.get("ancestorClassPath")) != hover_states[name]["ancestorClassPath"]
                ):
                    return False
            runtime_latencies.append(latency)
        return bool(runtime_latencies) and max(runtime_latencies) - min(runtime_latencies) <= 25
    ancestor_delta = (
        idle_states["firstRef"]["ancestorClassPath"],
        hover_states["firstRef"]["ancestorClassPath"],
    )
    if any((idle_states[name]["ancestorClassPath"], hover_states[name]["ancestorClassPath"]) != ancestor_delta for name in idle_states):
        return False
    transition = target_block["firstRef"]["payload"].get("transition")
    target_identity = None
    static_target_transition_key = None
    hover_rect_deltas = []
    for name in target_paths:
        target_payload = target_block[name]["payload"]
        identity = (
            target_payload.get("found"),
            target_payload.get("selector"),
            target_payload.get("matchIndex"),
            target_payload.get("matchCount"),
        )
        candidate_transition_key = transition_contract_key(target_payload.get("transition"))
        if target_identity is None:
            target_identity = identity
            static_target_transition_key = candidate_transition_key
        if (
            identity != target_identity
            or candidate_transition_key is None
            or candidate_transition_key != static_target_transition_key
        ):
            return False
        action_payload = action_block[name]["payload"]
        raw_action = unwrap(json.load(open(action_paths[name], encoding="utf-8")))
        action_rect_delta = hover_rect_delta(
            target_payload.get("rect"),
            action_payload.get("rect"),
        )
        action_transition_key = transition_contract_key(action_payload.get("transition"))
        target_action_transition_key = transition_contract_key(target_payload.get("transition"))
        if (
            action_payload.get("found") is not True
            or raw_action.get("hovered") is not True
            or raw_action.get("pointerReachable") is not True
            or action_payload.get("selector") != target_payload.get("selector")
            or action_payload.get("matchIndex") != target_payload.get("matchIndex")
            or action_payload.get("matchCount") != target_payload.get("matchCount")
            or action_rect_delta is None
            or action_transition_key is None
            or action_transition_key != target_action_transition_key
        ):
            return False
        hover_rect_deltas.append(action_rect_delta)
    if not hover_rect_deltas_match(hover_rect_deltas):
        return False
    prop_raw = transition.get("property") if isinstance(transition, dict) else None
    if not isinstance(prop_raw, str) or not prop_raw.strip():
        return False
    transition_key = transition_contract_key(transition)
    if transition_key is None:
        return False
    declared = set()
    positive_duration_declared = set()
    properties = [part.strip().lower() for part in prop_raw.split(",") if part.strip()]
    for prop, duration in zip(properties, transition_key[1]):
        if prop in {"", "none"}:
            return False
        if prop == "all":
            mapped = WATCHED
        elif prop in CSS_MAP:
            mapped = CSS_MAP[prop]
        else:
            return False
        declared.update(mapped)
        if duration > 0:
            positive_duration_declared.update(mapped)
    if "all" in properties and delta.intersection(declared):
        return False
    covered = set(positive_duration_declared)
    if "color" in positive_duration_declared:
        for key in (
            "borderTopColor", "borderRightColor", "borderBottomColor",
            "borderLeftColor", "textDecorationColor",
        ):
            if idle_style[key] == idle_style["color"] and hover_style[key] == hover_style["color"]:
                covered.add(key)
    changed_declared = delta.intersection(covered)
    if changed_declared and not delta.issubset(covered):
        return False
    state_change_mode = "declared-transition" if changed_declared else "static-discrete"
    runtime_ok = runtime_proof_ok(state_change_mode)
    if standard_payload.get("status") != "reference-self-calibration-failed":
        return False
    metrics_ref = standard_payload.get("metrics", {}).get("referenceSelf", {})
    if metrics_ref.get("failureRows") != self_failure_rows:
        return False
    for receipt_payload in (first_payload, retry_payload):
        if receipt_payload.get("reason") != "early-window-capture-phase":
            return False
    first_ref_arc = first_payload.get("arc", {}).get("ref", {})
    retry_ref_arc = retry_payload.get("arc", {}).get("ref", {})
    if not isinstance(first_ref_arc.get("durationFrames"), int) or not isinstance(retry_ref_arc.get("durationFrames"), int):
        return False
    drift = abs(first_ref_arc["durationFrames"] - retry_ref_arc["durationFrames"])
    arc_ok = True
    for receipt_payload in (first_payload, retry_payload):
        arc = receipt_payload.get("arc", {})
        ref_duration = arc.get("ref", {}).get("durationFrames")
        impl_duration = arc.get("impl", {}).get("durationFrames")
        delta_frames = arc.get("deltaFrames")
        max_delta_frames = arc.get("maxDeltaFrames")
        if not isinstance(ref_duration, int) or not isinstance(impl_duration, int):
            return False
        if not isinstance(delta_frames, int) or not isinstance(max_delta_frames, int):
            return False
        if ref_duration <= 0 or impl_duration <= 0:
            arc_ok = False
            break
        if delta_frames != abs(ref_duration - impl_duration):
            return False
        if arc.get("withinTolerance") != (delta_frames <= max_delta_frames):
            arc_ok = False
            break
        if arc.get("withinTolerance") is not True and delta_frames > drift:
            arc_ok = False
            break
    metrics = payload.get("metrics", {})
    runtime_used = metrics.get("runtimeTimingRelaxationUsed") is True
    if metrics.get("state", {}).get("stateChangeMode") != state_change_mode:
        return False
    if metrics.get("runtimeTimingProofValid") is not runtime_ok:
        return False
    if metrics.get("sourceBinSubsetOfReferenceSelf") is not source_subset_ok:
        return False
    if metrics.get("tailRowsPassingOutsideReferenceSelfBins") is not tail_ok:
        return False
    if metrics.get("earlyWindowTailRowsPassing") is not early_tail_ok:
        return False
    if metrics.get("runtimeCaptureReceiptsValid") is not runtime_receipts_ok:
        return False
    if metrics.get("runtimeRowCountDriftValid") is not runtime_row_count_drift_ok:
        return False
    if metrics.get("referenceSelfCleanOrFailuresInsideExpectedWindow") is not self_clean_or_failures_inside_window:
        return False
    strict_ok = source_subset_ok and tail_ok and arc_ok
    runtime_expected = (
        self_clean_or_failures_inside_window
        and runtime_ok
        and not strict_ok
        and early_tail_ok
        and runtime_receipts_ok
        and runtime_row_count_drift_ok
    )
    if runtime_used != runtime_expected:
        return False
    return strict_ok or runtime_used
row_window_ok = (
    self_rows == expected_rows
    and first_cross_rows >= expected_rows
    and cross_rows >= expected_rows
    and all(row <= expected_rows for row in first_failure_rows)
    and all(row <= expected_rows for row in retry_failure_rows)
)
receipt_series_binding_ok = (
    first_payload.get("rows") == first_cross_rows
    and first_payload.get("failures") == len(first_failure_rows)
    and first_payload.get("failureRows") == first_failure_rows
    and retry_payload.get("rows") == cross_rows
    and retry_payload.get("failures") == len(retry_failure_rows)
    and retry_payload.get("failureRows") == retry_failure_rows
)
bound = (
    payload.get("schemaVersion") == 4
    and payload.get("rule") in {
        "retry-cross-early-window-subset-of-reference-self-capture-phase",
        "mixed-early-window-and-arc-only-capture-phase",
        "static-discrete-hover-state-source-bin-proof",
    }
    and payload.get("threshold") == threshold
    and payload.get("expectedRows") == expected_rows
    and payload.get("attempts") == {
        "first": {"id": first_attempt, "offset": first_offset},
        "retry": {"id": retry_attempt, "offset": retry_offset},
    }
    and payload.get("action") == action
    and payload.get("series") == {
        "referenceSelf": {"sha256": sha256(self_series), "rows": self_rows},
        "firstCross": {
            "sha256": sha256(first_cross_series),
            "rows": first_cross_rows,
        },
        "retryCross": {"sha256": sha256(cross_series), "rows": cross_rows},
    }
    and payload.get("receipts", {}).get("firstCaptureRetry") == {
        "sha256": sha256(first_capture),
        "payload": {
            "schemaVersion": first_payload.get("schemaVersion"),
            "status": first_payload.get("status"),
            "reason": first_payload.get("reason"),
            "selector": first_payload.get("selector"),
            "threshold": first_payload.get("threshold"),
            "rows": first_payload.get("rows"),
            "failures": first_payload.get("failures"),
            "failureRows": first_payload.get("failureRows"),
            "firstStablePassingRow": first_payload.get("firstStablePassingRow"),
            "lastFailureRow": first_payload.get("lastFailureRow"),
            "earlyWindowRows": first_payload.get("earlyWindowRows"),
            "earlyWindowSeconds": first_payload.get("earlyWindowSeconds"),
            "extractedFps": first_payload.get("extractedFps"),
            "arc": first_payload.get("arc"),
            "sourceMetadata": first_payload.get("sourceMetadata"),
        },
    }
    and payload.get("receipts", {}).get("retryCaptureRetry") == {
        "sha256": sha256(retry_capture),
        "payload": {
            "schemaVersion": retry_payload.get("schemaVersion"),
            "status": retry_payload.get("status"),
            "reason": retry_payload.get("reason"),
            "selector": retry_payload.get("selector"),
            "threshold": retry_payload.get("threshold"),
            "rows": retry_payload.get("rows"),
            "failures": retry_payload.get("failures"),
            "failureRows": retry_payload.get("failureRows"),
            "firstStablePassingRow": retry_payload.get("firstStablePassingRow"),
            "lastFailureRow": retry_payload.get("lastFailureRow"),
            "earlyWindowRows": retry_payload.get("earlyWindowRows"),
            "earlyWindowSeconds": retry_payload.get("earlyWindowSeconds"),
            "extractedFps": retry_payload.get("extractedFps"),
            "arc": retry_payload.get("arc"),
            "sourceMetadata": retry_payload.get("sourceMetadata"),
        },
    }
    and (
        payload.get("rule")
        not in {
            "mixed-early-window-and-arc-only-capture-phase",
            "static-discrete-hover-state-source-bin-proof",
        }
        or target_payloads_ok
    )
    and (
        payload.get("rule") != "mixed-early-window-and-arc-only-capture-phase"
        or payload.get("targets") == target_block
    )
    and (
        payload.get("rule") != "mixed-early-window-and-arc-only-capture-phase"
        or payload.get("provenance") == {
            "triggerType": trigger_type,
            "provenance": provenance or trigger_type,
        }
    )
    and (
        payload.get("rule") != "static-discrete-hover-state-source-bin-proof"
        or (
            payload.get("targets") == target_block
            and payload.get("actions") == action_block
            and payload.get("sourceMetadata") == source_block
            and payload.get("receipts", {}).get("referenceSelf") == {
                "sha256": sha256(standard_receipt),
                "status": standard_payload.get("status"),
                "rule": standard_payload.get("rule"),
            }
        )
    )
    and receipt_series_binding_ok
    and (
        payload.get("rule") != "static-discrete-hover-state-source-bin-proof"
        or payload.get("metrics", {}).get("rowCountsCoverExpectedWindow") is True
        or payload.get("metrics", {}).get("runtimeRowCountDriftValid") is True
    )
    and (
        payload.get("rule") == "static-discrete-hover-state-source-bin-proof"
        or (
            row_window_ok
            and payload.get("metrics", {}).get("rowCountsCoverExpectedWindow") is True
        )
    )
)
metrics = payload.get("metrics", {})
reference_self = metrics.get("referenceSelf", {})
retry_cross = metrics.get("retryCross", {})
if (
    bound
    and expected == "pass"
    and payload.get("rule") == "retry-cross-early-window-subset-of-reference-self-capture-phase"
    and payload.get("status") == "pass-after-reference-self-calibration"
    and metrics.get("rowCountsCoverExpectedWindow") is True
    and metrics.get("captureReceiptsValid") is True
):
    raise SystemExit(0)
if (
    bound
    and expected == "complementary"
    and payload.get("rule") == "mixed-early-window-and-arc-only-capture-phase"
    and payload.get("status") == "pass-after-complementary-reference-self-calibration"
    and metrics.get("rowCountsCoverExpectedWindow") is True
    and metrics.get("captureReceiptsValid") is True
    and metrics.get("targetPayloadsValid") is True
    and metrics.get("arcDriftWithinBounds") is True
    and metrics.get("earlyFailureRowsSubsetOfReferenceSelf") is True
    and metrics.get("earlyPostReferenceSelfBlockPassing") is True
    and metrics.get("exactlyMixedReceipts") is True
    and metrics.get("arcOnlyPixelsPassing") is True
    and metrics.get("arcTimingComplementary") is True
    and metrics.get("provenanceValid") is True
):
    raise SystemExit(0)
if (
    bound
    and expected == "static-discrete"
    and payload.get("rule") == "static-discrete-hover-state-source-bin-proof"
    and payload.get("status") == "pass-after-static-discrete-hover-state-calibration"
    and metrics.get("earlyWindowRowsBoundFailureRows") is True
    and metrics.get("earlyWindowTailRowsPassing") is True
    and metrics.get("sourceMetadataValid") is True
    and metrics.get("statePayloadsValid") is True
    and metrics.get("referenceSelfStandardFailed") is True
    and (
        (
            metrics.get("rowCountsCoverExpectedWindow") is True
            and metrics.get("captureReceiptsValid") is True
            and
            metrics.get("sourceBinSubsetOfReferenceSelf") is True
            and metrics.get("tailRowsPassingOutsideReferenceSelfBins") is True
            and metrics.get("arcExplained") is True
        )
        or (
            metrics.get("runtimeTimingRelaxationUsed") is True
            and metrics.get("runtimeCaptureReceiptsValid") is True
            and metrics.get("runtimeRowCountDriftValid") is True
        )
    )
    and static_validator_ok()
):
    raise SystemExit(0)
if (
    bound
    and expected == "clean-divergence"
    and payload.get("rule") == "retry-cross-early-window-subset-of-reference-self-capture-phase"
    and payload.get("status") == "reference-self-calibration-failed"
    and reference_self.get("failures") == 0
    and isinstance(retry_cross.get("failures"), int)
    and retry_cross.get("failures") > 0
    and metrics.get("captureReceiptsValid") is True
):
    raise SystemExit(0)
raise SystemExit(1)
PY
}

REGIONS="$REF_DIR/regions.json"
OUT_DIR="$REF_DIR/transitions/hover-state"
mkdir -p "$OUT_DIR"
RESULT="$REF_DIR/transitions/hover-state-result.txt"

# Scheduling-signal artifacts. On a Lenis-driven site the regions.json producer
# may emit a single full-page region with no triggerType, so the triggerType jq
# below finds nothing. These artifacts independently prove hover exists and
# carry real selectors from which targets can be synthesized.
HOVER_CSS="$REF_DIR/hover-css-rules.json"
HOVER_CAND="$REF_DIR/hover-candidates.json"
HOVER_MANIFEST="$REF_DIR/states/hover/manifest.json"

# hover_expected — true when any non-empty hover artifact says hover is present,
# so an empty target list is a real failure
# rather than a legitimate "nothing to compare" skip. On hosts without jq we
# cannot read the JSON, so we return non-zero (no FAIL) — the gate's own
# measurement-row guard is the backstop there.
hover_expected() {
  command -v jq >/dev/null 2>&1 || return 1
  if [ -f "$HOVER_CSS" ]; then
    [ "$(jq -r 'if type=="array" then length else (.rules // [] | length) end' "$HOVER_CSS" 2>/dev/null || echo 0)" -gt 0 ] 2>/dev/null && return 0
  fi
  if [ -f "$HOVER_CAND" ]; then
    [ "$(jq -r 'if type=="array" then length else (.candidates // [] | length) end' "$HOVER_CAND" 2>/dev/null || echo 0)" -gt 0 ] 2>/dev/null && return 0
  fi
  if [ -f "$HOVER_MANIFEST" ]; then
    [ "$(jq -r '.entries // [] | length' "$HOVER_MANIFEST" 2>/dev/null || echo 0)" -gt 0 ] 2>/dev/null && return 0
  fi
  return 1
}

affected_selector_for_hover() {  # <activation-selector>
  python3 - "$REF_DIR/transition-spec.json" "$HOVER_CSS" "$1" <<'PY'
import json
import hashlib
import re
import sys
from pathlib import Path

spec_path, hover_css_path, activation = sys.argv[1:4]

def load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}

def selectors(raw):
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]

def candidate_key(row):
    if not isinstance(row, dict):
        return None
    trigger = str(row.get("triggerType") or "").strip().lower()
    selector = " ".join(str(row.get("selector") or "").split())
    if trigger != "hover" or not selector:
        return None
    return trigger, selector

def input_fingerprint(ref_dir):
    inputs = (
        "hover-css-rules.json",
        "structure.json",
        "states/hover/summary.json",
        "states/hover/manifest.json",
    )
    digest = hashlib.sha256()
    for relative in inputs:
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        path = ref_dir / relative
        if not path.is_file():
            return "", inputs
        try:
            payload = path.read_bytes()
        except OSError:
            return "", inputs
        digest.update(b"present\0")
        digest.update(payload)
        digest.update(b"\0")
    return f"sha256:{digest.hexdigest()}", inputs

def has_fresh_measured_absence(ref_dir, selector):
    """Trust only the producer's freshness-bound negative receipt.

    This suppresses re-deriving a nonexistent affected descendant. It does
    not remove the activation from hover measurement.
    """
    regions = load(ref_dir / "regions.json")
    summary = load(ref_dir / "capture-region-artifacts-summary.json")
    fingerprint, inputs = input_fingerprint(ref_dir)
    if not fingerprint or not isinstance(regions, dict) or not isinstance(summary, dict):
        return False
    if not (
        regions.get("source") == "scripts/extract/capture-region-artifacts.py"
        and set(regions.get("derivedFrom") or []) == set(inputs)
        and regions.get("autoCandidateInputFingerprint") == fingerprint
        and summary.get("status") == "pass"
        and summary.get("autoSpec") is True
        and summary.get("autoCandidateInputFingerprint") == fingerprint
    ):
        return False

    key = ("hover", " ".join(selector.split()))
    resolved = regions.get("resolvedAutoCandidates")
    attempted = summary.get("attempted")
    skipped = summary.get("skipped")
    captured = summary.get("captured")
    unsupported = summary.get("unsupported")
    counts = summary.get("counts")
    if not all(isinstance(rows, list) for rows in (resolved, attempted, skipped, captured, unsupported)):
        return False
    if not isinstance(counts, dict) or any(
        counts.get(name) != len(rows)
        for name, rows in (
            ("attempted", attempted),
            ("captured", captured),
            ("skipped", skipped),
            ("unsupported", unsupported),
        )
    ):
        return False
    if key not in {candidate_key(row) for row in resolved}:
        return False
    if key not in {candidate_key(row) for row in attempted}:
        return False
    if key in {candidate_key(row) for row in captured + unsupported}:
        return False
    return any(
        candidate_key(row) == key
        and row.get("resolution") == "absence-measured"
        and row.get("autoCandidateInputFingerprint") == fingerprint
        and candidate_key(row.get("candidateKey")) == key
        for row in skipped
        if isinstance(row, dict)
    )

def derived_affected(raw, marker, activation):
    """Derive a measurable affected selector from a CSSOM hover rule.

    Returns "" when the rule cannot name a measurable element, so the caller
    moves on to the next rule or measures the activation itself:
    - `:not(:hover)` rules style the idle siblings. After the pointer moves the
      hovered element no longer matches, so the target is never found.
    - A marker inside `:has()/:is()/:where()/:not()` is a condition on the
      activation, not the selector path; rewriting it drops the hover
      condition and changes what the selector matches.
    - A pseudo-element target is not reachable through querySelectorAll, so
      the measurement set is always empty.
    """
    if re.search(r":not\([^)]*:hover", raw):
        return ""
    position = raw.index(marker)
    if raw.count("(", 0, position) > raw.count(")", 0, position):
        return ""
    affected = raw.replace(marker, activation, 1).strip()
    if re.search(r"::[a-zA-Z-]+|:(?:before|after|first-line|first-letter)\b", affected):
        return ""
    return affected

spec = load(spec_path)
spec_claims_activation = False
for item in spec.get("transitions") or []:
    if not isinstance(item, dict):
        continue
    if activation not in selectors(item.get("target") or item.get("selector")):
        continue
    spec_claims_activation = True
    if str(item.get("affectedTargetAbsent") or "").strip():
        # The bridge measured this rule's descendant as rendered nowhere and
        # observed the activation in its own right. Falling through to
        # hover-css-rules.json would re-derive that absent descendant and
        # compare a target that is not in the document: the activation is
        # the measurement scope.
        raise SystemExit(0)
    affected = str(item.get("affectedTarget") or "").strip()
    if affected and affected != activation:
        print(affected)
        raise SystemExit(0)

# A later authored/promoted positive transition is authoritative. Only use a
# negative receipt when transition-spec has no positive activation obligation.
if not spec_claims_activation and has_fresh_measured_absence(Path(spec_path).parent, activation):
    raise SystemExit(0)

hover_css = load(hover_css_path)
rules = hover_css if isinstance(hover_css, list) else hover_css.get("rules") or []
for item in rules:
    if not isinstance(item, dict):
        continue
    affected = str(item.get("affected") or "").strip()
    if str(item.get("activation") or "").strip() == activation and affected and affected != activation:
        print(affected)
        raise SystemExit(0)

for item in rules:
    if not isinstance(item, dict):
        continue
    marker = f"{activation}:hover"
    raw = next((part.strip() for part in str(item.get("selector") or "").split(",") if marker in part), "")
    if raw:
        affected = derived_affected(raw, marker, activation)
        if affected and affected != activation:
            print(affected)
            raise SystemExit(0)
PY
}

NOW=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
{
  echo "# hover-state-compare"
  echo "# generated: $NOW"
  if [ -f "$REF_DIR/fast-qa.json" ] && [ -f "$REF_DIR/transition-spec.json" ]; then
    PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" ui_clone_python -m ui_clone.fast.experience \
      "$REF_DIR" hover "$ORIG_URL" "$IMPL_URL"
  fi
  echo "# max targets: $MAX_HOVER_TARGETS"
  echo "# exit capture: $HOVER_EXIT_CAPTURE (mode: $HOVER_MODE_PREFIX:<sel>)"
  echo
} > "$RESULT"
HOVER_RESULT_STARTED=1

# Fast recon ref dirs do not produce regions.json; it is a legacy capture
# artifact that may still exist in older evidence directories.
# (scripts/extract/capture-region-artifacts.py). The old gate here treated
# a missing regions.json as proof there was nothing to check and skipped
# unconditionally once hover_expected() also came back empty, which it
# always does in default mode (PLAN/HOVER_CSS/HOVER_CAND/HOVER_MANIFEST are
# all legacy capture artifacts too) — hover motion went completely
# unverified. Bootstrap a live hover-css-rules.json against the reference
# URL first (the same probe strict extraction runs, decoupled from the
# pipeline it was written for) so the target-resolution pass below has real
# data to work with instead of silently no-opping.
if [ ! -f "$REGIONS" ] && [ ! -f "$HOVER_CSS" ] && [ ! -f "$HOVER_CAND" ] \
  && [ ! -f "$HOVER_MANIFEST" ]; then
  EXTRACT_HOVER_CSS="$PROJECT_ROOT/scripts/extract/extract-hover-css-rules.sh"
  DISCOVERY_LOG="$OUT_DIR/hover-discovery.log"
  if [ -f "$EXTRACT_HOVER_CSS" ]; then
    DISCOVERY_RC=0
    bash "$EXTRACT_HOVER_CSS" "$SESSION-hover-bootstrap" "$REF_DIR" "$ORIG_URL" \
      >"$DISCOVERY_LOG" 2>&1 || DISCOVERY_RC=$?
    # The extractor leaves its session open; a leaked Chrome per run slowed a
    # CI run into timeouts.
    agent-browser --session "$SESSION-hover-bootstrap" close >/dev/null 2>&1 || true
    if [ "$DISCOVERY_RC" -ne 0 ] || [ ! -f "$HOVER_CSS" ]; then
      echo "⚠️ UNMEASURABLE: hover discovery failed or produced no artifact (exit $DISCOVERY_RC); diagnostic log: $DISCOVERY_LOG" >> "$RESULT"
      echo "Wrote $RESULT"
      exit 2
    fi
  else
    echo "⚠️ UNMEASURABLE: hover discovery extractor is unavailable: $EXTRACT_HOVER_CSS" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 2
  fi
fi

# Existing artifacts suppress live discovery. Reject malformed or failed
# artifacts before treating an empty target list as evidence of no hover.
if ! python3 - "$REGIONS" "$HOVER_CSS" "$HOVER_CAND" "$HOVER_MANIFEST" <<'PY'
import json
import sys

from pathlib import Path

for kind, name in zip(("regions", "css", "candidates", "manifest"), sys.argv[1:]):
    path = Path(name)
    if not path.is_file():
        continue
    try:
        with path.open(encoding="utf-8") as handle:
            artifact = json.load(handle)
    except (OSError, ValueError):
        print(path)
        raise SystemExit(1)
    if isinstance(artifact, dict) and artifact.get("status", "pass") != "pass":
        print(path)
        raise SystemExit(1)
    if kind == "regions":
        valid = isinstance(artifact, (dict, list))
    elif kind == "manifest":
        valid = isinstance(artifact, dict) and isinstance(artifact.get("entries"), list)
    else:
        field = "rules" if kind == "css" else "candidates"
        valid = isinstance(artifact, list) or (
            isinstance(artifact, dict)
            and isinstance(artifact.get(field), list)
            and artifact.get("status", "pass") == "pass"
        )
    if not valid:
        print(path)
        raise SystemExit(1)
PY
then
  echo "⚠️ UNMEASURABLE: hover discovery artifact is invalid or failed; check regions/hover CSS/candidates/manifest in $REF_DIR" >> "$RESULT"
  echo "Wrote $RESULT"
  exit 2
fi

# Extract (name, triggerType, selector) tuples where triggerType matches the
# hover family. Prefer live CSSOM hover activations because they are the actual
# pointer targets for :hover rules; regions.json can contain synthesized
# decoration targets that are present in the DOM but not reliably hoverable.
TARGETS_FILE="$(mktemp)"
track_temp_file "$TARGETS_FILE"

if command -v jq >/dev/null 2>&1; then
  if [ -f "$HOVER_CSS" ]; then
    jq -r '(if type=="array" then . else (.rules // []) end)
      | map((.activation // (.selector | split(",")[0] | split(":hover")[0] | gsub("^\\s+|\\s+$";""))) as $activation
        | select($activation | type == "string" and length > 0)
        | {name:$activation, triggerType:"synth-hover-css", selector:$activation})
      | .[]
      | "\(.name | gsub("[\\t\\n]";" "))\t\(.triggerType)\t\(.selector)"' \
      "$HOVER_CSS" 2>/dev/null >> "$TARGETS_FILE" || true
  fi
  jq -r '
    def region_entries:
      if type == "object" then
        (if (.triggerType? | type == "string") then . else empty end),
        (to_entries[] | select(.key != "resolvedAutoCandidates") | .value | region_entries)
      elif type == "array" then .[] | region_entries
      else empty
      end;
    [region_entries | select(.triggerType | test("[Hh]over"))]
    | .[]
    | "\(.name // .triggerType)\t\(.triggerType)\t\(.selector)"
  ' "$REGIONS" >> "$TARGETS_FILE" 2>/dev/null || true
fi

# regions.json and hover-css-rules carried no target. Try hover-candidates and
# states/hover/manifest before deciding this is a skip. The cap is applied
# once, below, so a truncation here is reported like every other one.
if [ ! -s "$TARGETS_FILE" ] && command -v jq >/dev/null 2>&1; then
  if [ ! -s "$TARGETS_FILE" ] && [ -f "$HOVER_CAND" ]; then
    jq -r '(if type=="array" then . else (.candidates // []) end)
      | map(select(.selector!=null)) | unique_by(.selector)
      | .[]
      | "\((.text // .selector)|gsub("[\\t\\n]";" "))\tsynth-hover-candidate\t\(.selector)"' \
      "$HOVER_CAND" 2>/dev/null >> "$TARGETS_FILE" || true
  fi
  if [ ! -s "$TARGETS_FILE" ] && [ -f "$HOVER_MANIFEST" ]; then
    jq -r '(.entries // []) | map(select(.selector!=null)) | unique_by(.selector)
      | .[]
      | "\(.selector)\tsynth-hover-manifest\t\(.selector)"' "$HOVER_MANIFEST" 2>/dev/null >> "$TARGETS_FILE" || true
  fi
fi

# Did regions.json / hover-css-rules.json / hover-candidates.json / the
# states/hover manifest resolve ANY hover target? The cap block below injects
# transition-spec obligations into TARGETS_FILE, so once it has run a non-empty
# file no longer proves the reference resolved a hoverable target. The
# `hover expected but nothing resolvable` hard FAIL keys on THIS pre-injection
# pool — the rows that check was always meant to consider — so a non-empty
# non-placeholder transition-spec.json can never suppress it.
RESOLVED_POOL_EMPTY=0
[ -s "$TARGETS_FILE" ] || RESOLVED_POOL_EMPTY=1

# ── Spec obligations and the MAX_HOVER_TARGETS cap ──
# The cap bounds the SPECULATIVE pool: hover-css-rules.json activations,
# regions.json entries, hover-candidates, the states/hover manifest. Those are
# guesses about what might be hoverable, and first-N in document order is a
# fair sample of them. A hover entry in a non-placeholder transition-spec.json
# is not a guess: the live-capture bridge measured it (or the author declared
# it) and the implementation is obliged to reproduce it. Letting the cap drop
# such an entry made this gate self-certify while a measured hover rule went
# uncompared — on one observed site the deduped activation order
# put `.header .nav__link` at index 8 against a cap of 5, so the
# `affectedTargetAbsent` handling in affected_selector_for_hover never ran and
# `.header .nav__link:hover{font-weight:600}` was never compared; four of the
# nine promoted spec entries were dropped the same way, and the fallback probe
# does not plan a `font-weight` channel, so nothing downstream caught it.
#
# Spec obligations are therefore EXEMPT from the cap (not merely ordered
# first: ordering first would still truncate obligations whenever the spec
# carries more than MAX_HOVER_TARGETS of them, and would push the speculative
# sample out — looser than before on that path). The cap applies to the
# remaining speculative rows exactly as before, so the measured set is a
# superset of the pre-fix set on every input. Whatever the cap drops is
# written to the result file by selector; a truncation is never silent.
# Placeholder specs (`placeholder: true` or the extraction auto-stub source)
# carry no obligation and stay in the speculative pool.
CAPPED_TARGETS="$(mktemp)"
track_temp_file "$CAPPED_TARGETS"
DECLARED_HOVER_FILE="$(mktemp)"
track_temp_file "$DECLARED_HOVER_FILE"
HOVER_POOL_RECEIPT="$OUT_DIR/hover-pool.json"
python3 - "$TARGETS_FILE" "$MAX_HOVER_TARGETS" "$REF_DIR/transition-spec.json" "$RESULT" "$DECLARED_HOVER_FILE" "$HOVER_POOL_RECEIPT" > "$CAPPED_TARGETS" <<'PY'
import json
import sys

targets_path, limit_raw, spec_path, result_path = sys.argv[1:5]
declared_path = sys.argv[5] if len(sys.argv) > 5 else None
try:
    limit = int(limit_raw)
except Exception:
    limit = 5
limit = max(0, limit)

AUTO_SOURCE = "ui_clone.extraction_artifacts"


def load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def hover_trigger(value):
    if isinstance(value, dict):
        value = value.get("type")
    return "hover" in str(value or "").strip().lower()


def selectors(raw):
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


spec = load(spec_path)
spec = spec if isinstance(spec, dict) else {}
spec_is_obligation = not (
    bool(spec.get("placeholder")) or str(spec.get("source") or "") == AUTO_SOURCE
)

protected = []  # (name, triggerType, selector) in spec order
protected_seen = set()
if spec_is_obligation:
    for item in spec.get("transitions") or []:
        if not isinstance(item, dict) or not hover_trigger(item.get("trigger")):
            continue
        for sel in selectors(item.get("target") or item.get("selector")):
            if sel in protected_seen:
                continue
            protected_seen.add(sel)
            name = str(item.get("id") or sel).replace("\t", " ").replace("\n", " ")
            protected.append((name, "spec-hover", sel))

if declared_path:
    with open(declared_path, "w", encoding="utf-8") as handle:
        json.dump(protected, handle)

candidates = []
seen = set()
try:
    lines = list(open(targets_path, encoding="utf-8", errors="ignore"))
except OSError:
    lines = []
for line in lines:
    parts = line.rstrip("\n").split("\t")
    if len(parts) != 3 or not parts[2] or parts[2] in seen:
        continue
    seen.add(parts[2])
    candidates.append(tuple(parts))

# A speculative row that is also a spec obligation keeps its own provenance
# label (the calibration paths key on it) but is scheduled as the obligation.
rows = []
for name, ttype, sel in protected:
    match = next((c for c in candidates if c[2] == sel), None)
    rows.append(match if match else (name, ttype, sel))
speculative = [c for c in candidates if c[2] not in protected_seen]
kept = speculative[:limit]
dropped = speculative[limit:]
rows.extend(kept)

if len(sys.argv) > 6 and sys.argv[6]:
    with open(sys.argv[6], "w", encoding="utf-8") as handle:
        json.dump({"total": len(candidates), "dropped": len(dropped),
                   "selected": rows, "declared": protected}, handle)

notes = []
if protected:
    notes.append(
        f"# spec obligations: {len(protected)} hover target(s) from transition-spec.json "
        f"exempt from MAX_HOVER_TARGETS: " + " | ".join(sel for _, _, sel in protected)
    )
if dropped:
    notes.append(
        f"# cap: MAX_HOVER_TARGETS={limit} kept {len(kept)} of {len(speculative)} "
        f"speculative candidate(s); NOT measured by this gate: "
        + " | ".join(sel for _, _, sel in dropped)
    )
if notes:
    try:
        with open(result_path, "a", encoding="utf-8") as handle:
            for note in notes:
                handle.write(note + "\n")
            handle.write("\n")
    except OSError:
        pass
    for note in notes:
        print(note, file=sys.stderr)

if rows:
    print("\n".join("\t".join(row) for row in rows))
PY
mv "$CAPPED_TARGETS" "$TARGETS_FILE"

if [ ! -s "$TARGETS_FILE" ] || [ "$RESOLVED_POOL_EMPTY" = 1 ]; then
  if hover_expected; then
    echo "❌ hover expected (signals.hasHover=true / non-empty hover-css-rules.json / hover-candidates.json) but no hover targets resolvable from regions.json or hover artifacts — hover motion UNVERIFIED" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 1
  fi
  if ! python3 - "$REF_DIR/states/hover/summary.json" "$HOVER_MANIFEST" "$HOVER_CSS" <<'PY'
import json
import sys
from pathlib import Path

summary_path, manifest_path, css_path = map(Path, sys.argv[1:])
try:
    css = json.loads(css_path.read_text(encoding="utf-8")) if css_path.is_file() else None
    capture_produced = isinstance(css, dict) and css.get("source") == "scripts/extract/capture-hover.sh"
    if not manifest_path.is_file() and not capture_produced:
        sys.exit(0)
    if not manifest_path.is_file():
        sys.exit(2)
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    counts = [summary[key] for key in (
        "candidatesFound", "candidatesProcessed", "candidatesWithAnySignal"
    )]
    complete = (
        summary.get("checked") is True
        and all(type(value) is int and value >= 0 for value in counts)
        and counts[0] == counts[1]
        and counts[2] == 0
    )
except (OSError, ValueError, KeyError, TypeError):
    complete = False
sys.exit(0 if complete else 2)
PY
  then
    echo "⚠️ UNMEASURABLE: hover discovery was incomplete or its companion artifacts are missing/invalid; no-hover is unverified" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 2
  fi
  echo "✅ no hover regions found and no hasHover signal — nothing to compare" >> "$RESULT"
  echo "Wrote $RESULT"
  HOVER_RESULT_CLOSED=1
  exit 0
fi

# ── Documented overlay-gated skips (observed on overlay-heavy sites; codex review) ──
# A hover target that exists only after opening an overlay (lightbox controls,
# mobile-nav menu items) reads "Element not found" on the REF side and
# false-fails as divergence. transition-fires already honors these documented
# skips; consult the SAME narrow evidence here: ONLY exact selectors derived
# from transition-spec entries whose ids appear in asset-substitution.json
# skips[] with a conditionally-mounted reason. No wildcards, no broad
# substitution/origin-lock reuse (bypass risk). Skipped rows are recorded as
# known-skip verdicts, never silently dropped.
SKIP_SELECTORS_FILE="$(mktemp)"
track_temp_file "$SKIP_SELECTORS_FILE"
python3 - "$REF_DIR/transition-spec.json" "$REF_DIR/asset-substitution.json" > "$SKIP_SELECTORS_FILE" 2>/dev/null <<'PY' || true
import json, sys

def load(p):
    try:
        return json.load(open(p))
    except Exception:
        return {}

spec = load(sys.argv[1])
sub = load(sys.argv[2])
skip_ids = set()
for item in sub.get("skips") or []:
    if not isinstance(item, dict):
        continue
    reason = str(item.get("reason") or "").lower()
    if "mount" in reason or "element not found" in reason or "element-not-found" in reason:
        if item.get("id"):
            skip_ids.add(str(item["id"]))
for t in spec.get("transitions") or []:
    if not isinstance(t, dict) or "setupScript" in t or str(t.get("id", "")) not in skip_ids:
        continue
    for sel in str(t.get("target") or t.get("selector") or "").split(","):
        sel = sel.strip()
        if sel and "*" not in sel:
            print(sel)
PY
if [ -s "$SKIP_SELECTORS_FILE" ] && [ -s "$TARGETS_FILE" ]; then
  FILTERED_TARGETS="$(mktemp)"
  track_temp_file "$FILTERED_TARGETS"
  while IFS=$'\t' read -r T_NAME T_TYPE T_SEL; do
    if grep -Fxq "$T_SEL" "$SKIP_SELECTORS_FILE"; then
      echo "## $T_SEL ($T_TYPE) — known-skip: documented conditionally-mounted overlay target (asset-substitution skips[])" >> "$RESULT"
    else
      printf '%s\t%s\t%s\n' "$T_NAME" "$T_TYPE" "$T_SEL" >> "$FILTERED_TARGETS"
    fi
  done < "$TARGETS_FILE"
  mv "$FILTERED_TARGETS" "$TARGETS_FILE"
  if [ ! -s "$TARGETS_FILE" ]; then
    # Review-1 honesty pattern: an all-known-skip run measured NOTHING —
    # that is absence of evidence, not a pass (observed failure mode: 5/5
    # targets overlay-gated, 0 measured runs, gate passed while a bundle-
    # declared hover expansion was missing entirely). Every hoverable entry
    # gets a fallback probe verdict instead.
    echo "# coverage: 0 measured target-runs — all selected targets are documented known-skips" >> "$RESULT"
    echo "▸ all selected hover targets are known-skips — running per-entry fallback probe"
    _known_skip_fallback_status=0
    register_hover_session "${SESSION}-hfb"
    bash "$_SCRIPT_DIR/hover-fallback-probe.sh" "${SESSION}-hfb" "$IMPL_URL" "$REF_DIR" \
      >> "$RESULT" 2>&1 || _known_skip_fallback_status=$?
    _known_skip_cleanup_status=0
    cleanup_hover_sessions "${SESSION}-hfb" || _known_skip_cleanup_status=$?
    if [ "$_known_skip_cleanup_status" -ne 0 ]; then
      echo "⚠️ UNMEASURABLE: fallback session cleanup failed; no pass can be reported" >> "$RESULT"
      echo "Wrote $RESULT"
      exit 2
    fi
    if [ "$_known_skip_fallback_status" -eq 0 ]; then
      _known_skip_verified=$(python3 - "$REF_DIR/hover-fallback.json" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        report = json.load(handle)
    entries = report.get("entries", []) if report.get("runtimeScanned") is True else []
    print(sum(entry.get("status") in {"verified", "static-verified"}
              for entry in entries if isinstance(entry, dict)))
except (OSError, ValueError, AttributeError):
    print(0)
PY
)
      if [ "$_known_skip_verified" -eq 0 ]; then
        echo "INCOMPLETE: no selected hover target was measured and fallback verified none; all selected targets were known-skips" >> "$RESULT"
        echo "Wrote $RESULT"
        exit 2
      fi
      echo "✅ fallback probe verified $_known_skip_verified hoverable entry(s) (hover-fallback.json)" >> "$RESULT"
      echo "Wrote $RESULT"
      HOVER_RESULT_CLOSED=1
      exit 0
    elif [ "$_known_skip_fallback_status" -eq 1 ]; then
      echo "❌ fallback probe FAILED for at least one hoverable entry (hover-fallback.json)" >> "$RESULT"
      echo "Wrote $RESULT"
      exit 1
    fi
    echo "⚠️ UNMEASURABLE: fallback probe returned status $_known_skip_fallback_status" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 2
  fi
fi

FAIL_COUNT=0
UNMEASURABLE_COUNT=0
RECORDER_LIMIT=""  # set once the installed recorder cannot reach the frame rate, or cannot keep up
ENCODER_BEHIND=0  # targets in a row whose recording and retry both lacked frames
DISCRETE_COUNT=0
RUN_COUNT=0
# Review-2 finding 2: per-entry coverage accounting. Every measured
# target-run records its selector; the fallback probe afterwards covers
# every PLANNED hover entry that got no measured run — one measured run
# must never suppress probing of the rest.
MEASURED_SEL_FILE="$(mktemp "${TMPDIR:-/tmp}/hover-measured.XXXXXX")"
track_temp_file "$MEASURED_SEL_FILE"

# Build viewport list. Empty VIEWPORTS = single iteration with no overrides
# (back-compat: VIEW_W/VIEW_H from caller environment, or video-transition-
# compare.sh defaults). Non-empty = comma-separated WxH; one outer-loop pass
# per entry with VIEW_W/VIEW_H exported so the inner compare uses it.
VP_LIST=()
if [ -n "$VIEWPORTS" ]; then
  IFS=',' read -ra VP_LIST <<< "$VIEWPORTS"
else
  VP_LIST=("")
fi

echo "# viewports: ${VIEWPORTS:-<single (caller VIEW_W/VIEW_H)>}" >> "$RESULT"
echo >> "$RESULT"

HOVER_INVENTORY_FILE="$OUT_DIR/hover-runtime-inventory.jsonl"
: > "$HOVER_INVENTORY_FILE"
for VP in "${VP_LIST[@]}"; do
  VP_LABEL="single"
  VP_OUT_DIR="$OUT_DIR"
  VP_SESSION_SUFFIX=""
  if [ -n "$VP" ]; then
    VP_LABEL="$VP"
    VP_W="${VP%x*}"
    VP_H="${VP#*x}"
    if ! [[ "$VP_W" =~ ^[0-9]+$ ]] || ! [[ "$VP_H" =~ ^[0-9]+$ ]]; then
      echo "ERROR: malformed VIEWPORTS entry '$VP' (expected WxH)" >&2
      exit 2
    fi
    export VIEW_W="$VP_W" VIEW_H="$VP_H"
    VP_OUT_DIR="$OUT_DIR/$VP"
    VP_SESSION_SUFFIX="-${VP_W}x${VP_H}"
    mkdir -p "$VP_OUT_DIR"
    {
      echo "### viewport: ${VP_W}x${VP_H}"
      echo
    } >> "$RESULT"
  fi

  # ── Both-absent / both-hidden parity pre-filter ──
  # A hover target whose selector matches NOTHING on ref AND impl at idle is
  # mount-gated UI shipped in the ref's CSS (overlay controls, third-party
  # autocomplete rows). Recording it false-fails as "Element not found" on
  # both sides. Absence parity is parity — the mounted-state behavior is
  # covered by the click-state probes. One-sided absence (ref has it, impl
  # doesn't, or vice versa) is still a real divergence and stays in the run
  # list. Likewise, selectors whose matches are all CSS-hidden on both sides
  # cannot produce a valid pixel ROI; record them as known-skips and leave
  # their behavioral coverage to the unconditional per-entry fallback probe.
  VP_PROBE_JSON="$(mktemp)"
  track_temp_file "$VP_PROBE_JSON"
  python3 - "$TARGETS_FILE" <<'PY' > "$VP_PROBE_JSON" 2>/dev/null || printf '[]' > "$VP_PROBE_JSON"
import json, sys
sels = []
for line in open(sys.argv[1]):
    parts = line.rstrip("\n").split("\t")
    if len(parts) == 3 and parts[2]:
        sels.append(parts[2])
print(json.dumps(sels))
PY
  PROBE_B64=$(base64 < "$VP_PROBE_JSON" | tr -d '\n')
  PROBE_JS="$(cat <<'JS'
(() => {
  const sels = JSON.parse(atob('__SELECTORS_B64__'));
  const out = {};
  const errors = [];
  const rendered = el => {
    const style = getComputedStyle(el), rect = el.getBoundingClientRect();
    if (typeof el.checkVisibility !== 'function') { errors.push('visibility-api-unavailable'); return true; }
    return el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) &&
      style.display !== 'none' && !['hidden', 'collapse'].includes(style.visibility) &&
      Number.parseFloat(style.opacity || '1') > 0 && rect.width > 0 && rect.height > 0;
  };
  for (const s of sels) {
    try {
      const matches = Array.from(document.querySelectorAll(s));
      out[s] = matches.length === 0 ? false :
        (matches.some(el => rendered(el) && getComputedStyle(el).pointerEvents !== 'none') ? 'rendered' : 'hidden');
    } catch (_) { out[s] = null; }
  }
  // This inventory only proves an empty, fully observed idle surface. Any
  // actionable element, deferred scroll surface, or opaque subtree blocks N/A.
  const candidates = new Set();
  const nodes = Array.from(document.querySelectorAll('*'));
  const events = ['onmouseover', 'onmouseenter', 'onmousemove', 'onpointerover',
    'onpointerenter', 'onpointermove'];
  const reactEvents = ['onMouseOver', 'onMouseEnter', 'onMouseMove', 'onPointerOver',
    'onPointerEnter', 'onPointerMove'];
  const activationEvents = ['onclick', 'onmousedown', 'onpointerdown'];
  const reactActivationEvents = ['onClick', 'onMouseDown', 'onPointerDown'];
  if (document.readyState !== 'complete' || document.fonts?.status !== 'loaded') errors.push('not-ready');
  if (Math.max(document.documentElement.scrollHeight, document.body?.scrollHeight || 0) > innerHeight + 1 ||
      Math.max(document.documentElement.scrollWidth, document.body?.scrollWidth || 0) > innerWidth + 1)
    errors.push('scroll-surface-unobserved');
  if ([window, document].some(el => events.some(key => typeof el[key] === 'function')))
    errors.push('global-hover-handler');
  for (const el of nodes) {
    // An unregistered hyphenated tag is ordinary inspectable light DOM.
    // Registered elements may hide a closed shadow root; keep those unknown.
    const customName = el.getAttribute('is') || el.localName;
    const registry = window.customElements;
    const opaqueCustom = customName.includes('-') &&
      (typeof registry?.get !== 'function' || Boolean(registry.get(customName)));
    if (el.shadowRoot || opaqueCustom || ['iframe', 'object', 'embed'].includes(el.localName))
      errors.push('opaque-subtree');
    if (!rendered(el)) continue;
    const style = getComputedStyle(el);
    const propsKey = Object.keys(el).find(key => key.startsWith('__reactProps$'));
    const props = propsKey ? el[propsKey] : null;
    if (el.matches('a[href],button,input:not([type="hidden"]),select,textarea,summary,[role="button"],[role="link"],[tabindex],[contenteditable="true"],canvas,video,audio') ||
        style.cursor === 'pointer' || [...events, ...activationEvents].some(key => typeof el[key] === 'function') ||
        (props && [...reactEvents, ...reactActivationEvents].some(key => typeof props[key] === 'function')))
      candidates.add(el);
  }
  let ruleCount = 0;
  const visit = rules => {
    for (const rule of rules) {
      if (rule.selectorText) {
        // Escaped Tailwind variant colons are not pseudo-classes. Unsupported
        // selector groups fail closed instead of silently omitting activators.
        for (const part of rule.selectorText.split(',')) {
          const match = /(?<!\\):hover\b/.exec(part);
          if (!match) continue;
          ruleCount++;
          const activation = part.slice(0, match.index).trim();
          try {
            for (const el of document.querySelectorAll(activation)) if (rendered(el)) candidates.add(el);
          } catch (_) { errors.push('hover-selector-unresolved'); }
        }
      }
      if (rule.styleSheet) visit(rule.styleSheet.cssRules);
      if (rule.cssRules?.length) visit(rule.cssRules);
    }
  };
  const sheets = [...document.styleSheets, ...(document.adoptedStyleSheets || [])];
  for (const sheet of sheets) {
    try { visit(sheet.cssRules); } catch (_) { errors.push('cssom-unreadable'); }
  }
  if (!sheets.length) errors.push('no-stylesheet-evidence');
  out.__hoverInventory = {scope: 'visible-dom-css-and-declared-hover',
    complete: errors.length === 0, errors: [...new Set(errors)],
    scannedElements: nodes.length, stylesheetCount: sheets.length,
    hoverRuleCount: ruleCount, visibleCandidates: candidates.size};
  return JSON.stringify(out);
})()
JS
)"
  PROBE_JS="${PROBE_JS/__SELECTORS_B64__/$PROBE_B64}"
  PROBE_SESSION="$SESSION-hsprobe${VP_SESSION_SUFFIX}"
  # A target still covered by the intro reads as hidden, so wait out the measured intro.
  PROBE_WAIT=$(( ($(intro_settle_wait_ms "$REF_DIR" 4000) + 999) / 1000 ))
  register_hover_session "$PROBE_SESSION"
  REF_PRESENT="{}"
  IMPL_PRESENT="{}"
  # Recovery lines (and any unrecovered timeout) go to the result file.
  if UI_CLONE_NAV_EVENTS="$REF_DIR/transitions/hover-presence-navigation-recovery.json" \
      ab_open_recover "$PROBE_SESSION" "$ORIG_URL" "hover-presence-ref${VP_LABEL:+ $VP_LABEL}" --quiet >> "$RESULT" 2>&1; then
    [ -n "$VP" ] && agent-browser --session "$PROBE_SESSION" set viewport "$VP_W" "$VP_H" >/dev/null 2>&1
    sleep "$PROBE_WAIT"
    REF_PRESENT=$(agent-browser --session "$PROBE_SESSION" eval "$PROBE_JS" 2>/dev/null | python3 -c 'import sys,json
raw=sys.stdin.read().strip()
try:
    v=json.loads(raw)
    if isinstance(v,str): v=json.loads(v)
    print(json.dumps(v))
except Exception:
    print("{}")')
    agent-browser --session "$PROBE_SESSION" open "$IMPL_URL" >/dev/null 2>&1
    sleep "$PROBE_WAIT"
    IMPL_PRESENT=$(agent-browser --session "$PROBE_SESSION" eval "$PROBE_JS" 2>/dev/null | python3 -c 'import sys,json
raw=sys.stdin.read().strip()
try:
    v=json.loads(raw)
    if isinstance(v,str): v=json.loads(v)
    print(json.dumps(v))
except Exception:
    print("{}")')
  fi
  PROBE_CLEANUP_STATUS=0
  cleanup_hover_sessions "$PROBE_SESSION" || PROBE_CLEANUP_STATUS=$?
  if [ "$PROBE_CLEANUP_STATUS" -ne 0 ]; then
    echo "⚠️ UNMEASURABLE: presence-probe session cleanup failed [$VP_LABEL]; stopping before target capture" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 2
  fi
  VP_TARGETS="$(mktemp)"
  track_temp_file "$VP_TARGETS"
  python3 - "$TARGETS_FILE" "$REF_PRESENT" "$IMPL_PRESENT" "$RESULT" "$VP_LABEL" "$DECLARED_HOVER_FILE" "$HOVER_INVENTORY_FILE" "$REF_DIR/transition-spec.json" > "$VP_TARGETS" <<'PY'
import json, sys
targets_path, ref_raw, impl_raw, result_path, vp_label = sys.argv[1:6]
def parse(raw):
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}
ref_p, impl_p = parse(ref_raw), parse(impl_raw)
if len(sys.argv) > 7 and sys.argv[7]:
    with open(sys.argv[7], "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"viewport": vp_label, "ref": ref_p, "impl": impl_p}) + "\n")
try:
    declared = {row[2] for row in json.load(open(sys.argv[6], encoding="utf-8"))}
except (OSError, ValueError, IndexError, TypeError):
    declared = None  # Missing obligation evidence must not suppress a target.
setup_selectors = set()
try:
    spec = json.load(open(sys.argv[8], encoding="utf-8")) if len(sys.argv) > 8 else {}
    for row in spec.get("transitions", []):
        if isinstance(row, dict) and "setupScript" in row:
            raw = row.get("selector") or row.get("target") or ""
            setup_selectors.update([raw] + [part.strip() for part in raw.split(",")])
except (OSError, ValueError, TypeError, AttributeError):
    # Malformed setup evidence cannot justify skipping a declared obligation.
    setup_selectors.update(declared or [])
kept, skipped = [], []
for line in open(targets_path):
    line = line.rstrip("\n")
    parts = line.split("\t")
    if len(parts) != 3 or not parts[2]:
        continue
    sel = parts[2]
    # Hidden reference guesses are not visible obligations. Declared targets
    # still require parity; probe errors keep every target in the run list.
    if sel in setup_selectors:
        kept.append(line)
    elif ref_p.get(sel) == "hidden" and declared is not None and sel not in declared:
        skipped.append((parts[0], parts[1], sel, "hidden speculative target on ref at idle; no visible hover obligation observed"))
    elif ref_p.get(sel) is False and impl_p.get(sel) is False:
        skipped.append((parts[0], parts[1], sel, "selector absent on BOTH ref and impl at idle (mount-gated UI; absence parity verified by live probe)"))
    elif ref_p.get(sel) == "hidden" and impl_p.get(sel) == "hidden":
        skipped.append((parts[0], parts[1], sel, "all selector matches hidden on BOTH ref and impl at idle; delegated to per-entry fallback probe"))
    else:
        kept.append(line)
with open(result_path, "a") as r:
    for name, ttype, sel, reason in skipped:
        r.write(f"## {sel} ({ttype}) [{vp_label}] — known-skip: {reason}\n")
print("\n".join(kept))
PY
  # Read targets from fd 3: a child that reads stdin (ffmpeg, a browser CLI) would
  # otherwise consume the next target line and cut its name.
  while IFS=$'\t' read -r NAME TTYPE SELECTOR <&3; do
    [ -z "$SELECTOR" ] && continue
    if [ -n "$RECORDER_LIMIT" ]; then
      RUN_COUNT=$((RUN_COUNT + 1)); UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
      echo "⚠️ $NAME unmeasurable [$VP_LABEL] — not recorded: $RECORDER_LIMIT; never a pass" >> "$RESULT"
      continue
    fi
    AFFECTED_SELECTOR="$(affected_selector_for_hover "$SELECTOR" 2>/dev/null || true)"
    RUN_COUNT=$((RUN_COUNT + 1))
    printf '%s\n' "$SELECTOR" >> "$MEASURED_SEL_FILE"
    echo "$(date +%T) recording hover $RUN_COUNT: $NAME [$VP_LABEL]" >&2
    SAFE_NAME="${NAME//[^A-Za-z0-9_-]/_}"
    TARGET_DIR="$VP_OUT_DIR/$SAFE_NAME"
    clear_attempt_evidence "$TARGET_DIR"
    {
      echo "## $NAME ($TTYPE) [$VP_LABEL]"
      echo "selector: $SELECTOR"
      [ -n "$AFFECTED_SELECTOR" ] && echo "affected-selector: $AFFECTED_SELECTOR"
      echo
    } >> "$RESULT"

    VIDEO_COMPARE_TRANSITION_SPEC=""
    [ ! -f "$REF_DIR/transition-spec.json" ] || VIDEO_COMPARE_TRANSITION_SPEC="$REF_DIR/transition-spec.json"
    export VIDEO_COMPARE_TRANSITION_SPEC
    MEASURE_SESSION="$SESSION-hs${VP_SESSION_SUFFIX}-$RUN_COUNT"
    register_hover_session "$MEASURE_SESSION"
    MEASURE_STATUS=0
    RETRY_DIR=""
    if [ -n "$AFFECTED_SELECTOR" ]; then
      VIDEO_COMPARE_AFFECTED_SELECTOR="$AFFECTED_SELECTOR" \
        bash "$COMPARE" "$MEASURE_SESSION" "$ORIG_URL" "$IMPL_URL" \
        "$TARGET_DIR" "${HOVER_MODE_PREFIX}:$SELECTOR" \
        > "$TARGET_DIR/capture.log" 2>&1 || MEASURE_STATUS=$?
    else
      bash "$COMPARE" "$MEASURE_SESSION" "$ORIG_URL" "$IMPL_URL" \
        "$TARGET_DIR" "${HOVER_MODE_PREFIX}:$SELECTOR" \
        > "$TARGET_DIR/capture.log" 2>&1 || MEASURE_STATUS=$?
    fi
    cat "$TARGET_DIR/capture.log" >> "$RESULT"
    MEASURE_CLEANUP_STATUS=0
    cleanup_hover_sessions "$MEASURE_SESSION" || MEASURE_CLEANUP_STATUS=$?
    if [ "$MEASURE_CLEANUP_STATUS" -ne 0 ]; then
      echo "⚠️ $NAME unmeasurable [$VP_LABEL] — first-attempt session cleanup failed; stopping before any further capture" >> "$RESULT"
      echo "Wrote $RESULT"
      exit 2
    fi
    case "$MEASURE_STATUS" in
      0)
        echo "✅ $NAME clean [$VP_LABEL]" >> "$RESULT"
        ;;
      1)
        echo "❌ $NAME divergence [$VP_LABEL] — inspect $TARGET_DIR/diff-frames/; no capture retry allowed" >> "$RESULT"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        ;;
      2)
        RECORDER_LIMIT="$(sed -n 's/^UNMEASURABLE: \(.*has no record --fps option.*\)$/\1/p' "$TARGET_DIR/capture.log" | tail -n 1)"
        if [ -n "$RECORDER_LIMIT" ]; then
          echo "⚠️ $NAME unmeasurable [$VP_LABEL] — $RECORDER_LIMIT; no retry, never a pass" >> "$RESULT"
          UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
        elif grep -q '^Verdict: NOISE-BOUND' "$TARGET_DIR/result.txt" 2>/dev/null \
            && grep -q '^Self-calibration usable: no' "$TARGET_DIR/result.txt" 2>/dev/null; then
          # A fresh session cannot make the reference reproduce itself; the
          # second full capture only repeats the same noise-bound verdict.
          echo "⚠️ $NAME unmeasurable [$VP_LABEL] — noise-bound: the reference does not reproduce itself in this ROI (unusable ref-vs-refcal calibration); no retry, never a pass; see $TARGET_DIR/result.txt" >> "$RESULT"
          UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
        else
        RETRY_SESSION="${MEASURE_SESSION}-retry1"
        RETRY_DIR="${TARGET_DIR}-retry-1"
        RETRY_STATUS=0
        clear_attempt_evidence "$RETRY_DIR"
        echo "↻ $NAME retryable-unmeasurable [$VP_LABEL] — confirming once with a fresh session" >> "$RESULT"
        register_hover_session "$RETRY_SESSION"
        if [ -n "$AFFECTED_SELECTOR" ]; then
          VIDEO_COMPARE_AFFECTED_SELECTOR="$AFFECTED_SELECTOR" \
            bash "$COMPARE" "$RETRY_SESSION" "$ORIG_URL" "$IMPL_URL" \
            "$RETRY_DIR" "${HOVER_MODE_PREFIX}:$SELECTOR" \
            > "$RETRY_DIR/capture.log" 2>&1 || RETRY_STATUS=$?
        else
          bash "$COMPARE" "$RETRY_SESSION" "$ORIG_URL" "$IMPL_URL" \
            "$RETRY_DIR" "${HOVER_MODE_PREFIX}:$SELECTOR" \
            > "$RETRY_DIR/capture.log" 2>&1 || RETRY_STATUS=$?
        fi
        cat "$RETRY_DIR/capture.log" >> "$RESULT"
        RETRY_CLEANUP_STATUS=0
        cleanup_hover_sessions "$RETRY_SESSION" || RETRY_CLEANUP_STATUS=$?
        if [ "$RETRY_CLEANUP_STATUS" -ne 0 ]; then
          echo "⚠️ $NAME unmeasurable-after-retry [$VP_LABEL] — retry session cleanup failed; stopping before any further capture" >> "$RESULT"
          echo "Wrote $RESULT"
          exit 2
        fi
        case "$RETRY_STATUS" in
          0)
            echo "✅ $NAME pass-after-retry [$VP_LABEL] — capture-flake-confirmed; inspect $TARGET_DIR and $RETRY_DIR" >> "$RESULT"
            ;;
          1)
            echo "❌ $NAME divergence-after-retry [$VP_LABEL] — attempts: $TARGET_DIR and $RETRY_DIR" >> "$RESULT"
            FAIL_COUNT=$((FAIL_COUNT + 1))
            ;;
          *)
            FIRST_REASON=$(capture_retry_reason "$TARGET_DIR" 2>/dev/null || true)
            RETRY_REASON=$(capture_retry_reason "$RETRY_DIR" 2>/dev/null || true)
            CALIBRATION_RECEIPT="$RETRY_DIR/reference-self-calibration.json"
            COMPLEMENTARY_RECEIPT="$RETRY_DIR/reference-self-complementary-calibration.json"
            STATIC_DISCRETE_RECEIPT="$RETRY_DIR/static-discrete-hover-state-calibration.json"
            CALIBRATION_STATUS=2
            COMPLEMENTARY_STATUS=2
            STATIC_DISCRETE_STATUS=2
            if [ "$RETRY_STATUS" -eq 2 ] \
              && [ "$FIRST_REASON" = "early-window-capture-phase" ] \
              && [ "$RETRY_REASON" = "early-window-capture-phase" ]; then
              CALIBRATION_STATUS=0
              run_reference_self_calibration "$TARGET_DIR" "$RETRY_DIR" \
                || CALIBRATION_STATUS=$?
              if [ "$CALIBRATION_STATUS" -ne 0 ] \
                && [ -f "$CALIBRATION_RECEIPT" ]; then
                STATIC_DISCRETE_STATUS=0
                run_reference_self_calibration "$TARGET_DIR" "$RETRY_DIR" \
                  static-discrete \
                  || STATIC_DISCRETE_STATUS=$?
              fi
            elif [ "$RETRY_STATUS" -eq 2 ] \
              && { { [ "$FIRST_REASON" = "early-window-capture-phase" ] \
                     && [ "$RETRY_REASON" = "arc-only-capture-jitter" ]; } \
                   || { [ "$FIRST_REASON" = "arc-only-capture-jitter" ] \
                        && [ "$RETRY_REASON" = "early-window-capture-phase" ]; }; }; then
              if complementary_provenance_allowed "$TTYPE"; then
                COMPLEMENTARY_STATUS=0
                run_reference_self_calibration "$TARGET_DIR" "$RETRY_DIR" \
                  complementary "$TTYPE" "$TTYPE" \
                  || COMPLEMENTARY_STATUS=$?
              fi
            fi
            if [ "$CALIBRATION_STATUS" -eq 0 ] \
              && valid_reference_self_calibration "$CALIBRATION_RECEIPT"; then
              echo "✅ $NAME pass-after-reference-self-calibration [$VP_LABEL] — duplicate early capture phase confirmed; inspect $CALIBRATION_RECEIPT" >> "$RESULT"
            elif [ "$STATIC_DISCRETE_STATUS" -eq 0 ] \
              && valid_reference_self_calibration "$STATIC_DISCRETE_RECEIPT" static-discrete; then
              echo "✅ $NAME pass-after-static-discrete-hover-state-calibration [$VP_LABEL] — static discrete hover state proved against source-frame phase; inspect $STATIC_DISCRETE_RECEIPT" >> "$RESULT"
            elif [ "$COMPLEMENTARY_STATUS" -eq 0 ] \
              && valid_reference_self_calibration "$COMPLEMENTARY_RECEIPT" complementary; then
              echo "✅ $NAME pass-after-complementary-reference-self-calibration [$VP_LABEL] — early pixel noise and arc-only retry complement each other; inspect $COMPLEMENTARY_RECEIPT" >> "$RESULT"
            elif [ "$CALIBRATION_STATUS" -eq 1 ] \
              && valid_reference_self_calibration "$CALIBRATION_RECEIPT" clean-divergence; then
              echo "❌ $NAME divergence-after-clean-reference-self [$VP_LABEL] — both captures diverge while ref-vs-ref is clean; inspect $CALIBRATION_RECEIPT" >> "$RESULT"
              FAIL_COUNT=$((FAIL_COUNT + 1))
            else
              # Video compression can miss an instantaneous one-pixel underline.
              # Only that no-reference-delta failure is eligible; endpoint proof
              # must never replace a measurable animation arc or a hard failure.
              DISCRETE_STATUS=2
              if [ "$RETRY_STATUS" -eq 2 ] && [ -z "$AFFECTED_SELECTOR" ] \
                && grep -q 'reference selector interaction produced no visible target-local change' "$TARGET_DIR/capture.log" \
                && grep -q 'reference selector interaction produced no visible target-local change' "$RETRY_DIR/capture.log"; then
                DISCRETE_SESSION="${MEASURE_SESSION}-discrete"
                register_hover_session "$DISCRETE_SESSION"
                DISCRETE_STATUS=0
                python3 "$_SCRIPT_DIR/discrete-hover-compare.py" \
                  "$ORIG_URL" "$IMPL_URL" "$DISCRETE_SESSION" "$SELECTOR" \
                  "$RETRY_DIR/discrete-state" --width "${VIEW_W:-1440}" --height "${VIEW_H:-900}" \
                  >> "$RESULT" 2>&1 || DISCRETE_STATUS=$?
                cleanup_hover_sessions "$DISCRETE_SESSION" || DISCRETE_STATUS=2
              fi
              if [ "$DISCRETE_STATUS" -eq 0 ]; then
                DISCRETE_COUNT=$((DISCRETE_COUNT + 1))
                echo "✅ $NAME discrete-state-proof [$VP_LABEL] — instantaneous painted text underline verified by target-local screenshots and computed styles, including leave; video arc not applicable; inspect $RETRY_DIR/discrete-state/receipt.json" >> "$RESULT"
              elif [ "$DISCRETE_STATUS" -eq 1 ]; then
                echo "❌ $NAME discrete-state-divergence [$VP_LABEL] — inspect $RETRY_DIR/discrete-state/receipt.json" >> "$RESULT"
                FAIL_COUNT=$((FAIL_COUNT + 1))
              else
                echo "⚠️ $NAME unmeasurable-after-retry [$VP_LABEL] — status $RETRY_STATUS; attempts: $TARGET_DIR and $RETRY_DIR" >> "$RESULT"
                UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
              fi
            fi
            # Two sub-threshold captures pass only when both retry receipts and
            # ref-vs-ref prove the same bounded early capture phase. Calibration
            # can also prove a hard divergence when ref-vs-ref is clean.
            ;;
        esac
        fi
        ;;
      *)
        echo "⚠️ $NAME unmeasurable [$VP_LABEL] — hard comparator status $MEASURE_STATUS; no retry" >> "$RESULT"
        UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
        ;;
    esac
    # The retry failed for the same reason, so further targets would only take the same minutes again.
    if [ -n "$RETRY_DIR" ] && grep -qE 'encoder fell behind|no usable source cadence' "$TARGET_DIR/capture.log" \
        && grep -qE 'encoder fell behind|no usable source cadence' "$RETRY_DIR/capture.log"; then
      ENCODER_BEHIND=$((ENCODER_BEHIND + 1))
    else
      ENCODER_BEHIND=0
    fi
    [ "$ENCODER_BEHIND" -lt 2 ] || RECORDER_LIMIT="recordings of two targets in a row lacked frames, on the retry too; compare them with held --hover, or run this again when the computer is less busy"
    # Calibration needs the full sequences; prune only after the final verdict.
    for RETENTION_DIR in "$TARGET_DIR" "$RETRY_DIR"; do
      [ -d "$RETENTION_DIR" ] || continue
      PYTHONPATH="$SCRIPT_PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" \
        python3 -m ui_clone.interaction_frame_retention "$RETENTION_DIR" \
        --jitter "${UI_CLONE_VMC_JITTER_FRAMES:-1}" >> "$RESULT" 2>&1
    done
    echo >> "$RESULT"
  done 3< "$VP_TARGETS"
done

# Review-2 finding 2: the fallback probe runs when there are unmeasured
# planned hover entries. Entries covered by a measured run do not need a
# second probe; every other planned entry still gets a probe verdict. The old
# RUN_COUNT==0 gating let one unrelated measured run suppress probing of all
# remaining entries (the nav-pill width-0 defect survived behind partial
# coverage).
hover_fallback_has_unmeasured_entries() {
  [ -s "$MEASURED_SEL_FILE" ] || return 0
  PLAN_FILE="$(mktemp "${TMPDIR:-/tmp}/hover-fallback-plan.XXXXXX")"
  track_temp_file "$PLAN_FILE"
  if ! PYTHONPATH="$SCRIPT_PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" \
      python3 -m ui_clone.hover_probe plan "$REF_DIR" > "$PLAN_FILE" 2>/dev/null; then
    return 0
  fi
  python3 - "$PLAN_FILE" "$MEASURED_SEL_FILE" <<'PY'
import json
import sys

plan_path, measured_path = sys.argv[1:3]
try:
    plans = json.load(open(plan_path, encoding="utf-8"))
except Exception:
    raise SystemExit(0)
try:
    measured = {
        line.strip()
        for line in open(measured_path, encoding="utf-8")
        if line.strip()
    }
except OSError:
    measured = set()
if not plans:
    raise SystemExit(1)
for entry in plans:
    selectors = entry.get("selectors") if isinstance(entry, dict) else []
    if not any(selector in measured for selector in selectors or []):
        raise SystemExit(0)
raise SystemExit(1)
PY
}

FALLBACK_FAILED=0
FALLBACK_RAN=0
if hover_fallback_has_unmeasured_entries; then
  FALLBACK_RAN=1
  if [ -z "${PLAN_FILE:-}" ]; then
    PLAN_FILE="$(mktemp)"
    track_temp_file "$PLAN_FILE"
    PYTHONPATH="$SCRIPT_PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" \
      python3 -m ui_clone.hover_probe plan "$REF_DIR" > "$PLAN_FILE" 2>/dev/null || true
  fi
  echo "▸ per-entry fallback probe (measured runs: $RUN_COUNT)"
  _fallback_status=0
  register_hover_session "${SESSION}-hfb"
  UI_CLONE_HOVER_MEASURED_FILE="$MEASURED_SEL_FILE" \
    bash "$_SCRIPT_DIR/hover-fallback-probe.sh" "${SESSION}-hfb" "$IMPL_URL" "$REF_DIR" \
    >> "$RESULT" 2>&1 || _fallback_status=$?
  _fallback_cleanup_status=0
  cleanup_hover_sessions "${SESSION}-hfb" || _fallback_cleanup_status=$?
  if [ "$_fallback_cleanup_status" -ne 0 ]; then
    echo "⚠️ UNMEASURABLE: fallback session cleanup failed; no pass can be reported" >> "$RESULT"
    UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
  elif [ "$_fallback_status" -eq 1 ]; then
    FALLBACK_FAILED=1
  elif [ "$_fallback_status" -ne 0 ]; then
    echo "⚠️ UNMEASURABLE: fallback probe returned status $_fallback_status" >> "$RESULT"
    UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
  fi
else
  echo "▸ per-entry fallback probe skipped — planner has no unmeasured entries; declared coverage reconciled below" >> "$RESULT"
fi

# Reconcile declared selectors independently of the fallback planner: a
# dropped obligation cannot be made complete by an empty or reduced plan.
DECLARED_COVERAGE_STATUS=0
python3 - "$DECLARED_HOVER_FILE" "$MEASURED_SEL_FILE" "$RESULT" \
    "${PLAN_FILE:-}" "$REF_DIR/hover-fallback.json" "$FALLBACK_RAN" <<'PY' || DECLARED_COVERAGE_STATUS=$?
import json
import sys

declared_path, measured_path, result_path, plan_path, fallback_path, fallback_ran = sys.argv[1:]

def load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return default

declared = load(declared_path, None)
if not isinstance(declared, list):
    with open(result_path, "a", encoding="utf-8") as handle:
        handle.write("INCOMPLETE: declared hover coverage snapshot is unavailable\n")
    raise SystemExit(2)
measured = set(open(measured_path, encoding="utf-8").read().splitlines())
report = open(result_path, encoding="utf-8").read().splitlines()
covered = set(measured)
for _, _, selector in declared:
    if any(line.startswith(f"## {selector} (") and " — known-skip: " in line for line in report):
        covered.add(selector)

fallback = load(fallback_path, {}) if fallback_ran == "1" else {}
if isinstance(fallback, dict) and fallback.get("runtimeScanned") is True:
    verdicts = {
        str(entry.get("id")): entry.get("status")
        for entry in fallback.get("entries", []) if isinstance(entry, dict)
    }
    for entry in load(plan_path, []):
        if isinstance(entry, dict) and verdicts.get(str(entry.get("id"))) in {"verified", "static-verified", "skip", "fail"}:
            covered.update(entry.get("selectors") or [])

missing = [selector for _, _, selector in declared if selector not in covered]
with open(result_path, "a", encoding="utf-8") as handle:
    handle.write(f"# declared coverage: {len(declared) - len(missing)}/{len(declared)} protected selector(s) accounted for\n")
    for selector in missing:
        handle.write(f"INCOMPLETE: declared hover selector has no measured run, known-skip, or fallback verdict: {selector}\n")
raise SystemExit(2 if missing else 0)
PY

# A capped speculative sample can contain only absent nodes while a visible
# hover candidate remains later in the list. A fallback made solely of skips
# does not turn zero actual measurements into a verified hover result.
ZERO_MEASURED_COVERAGE=0
HOVER_NOT_APPLICABLE=0
if [ "$RUN_COUNT" -eq 0 ]; then
  VERIFIED_FALLBACK=0
  if [ "$FALLBACK_RAN" -eq 1 ] && [ -f "$REF_DIR/hover-fallback.json" ]; then
    VERIFIED_FALLBACK=$(python3 - "$REF_DIR/hover-fallback.json" <<'PY'
import json
import sys
try:
    report = json.load(open(sys.argv[1], encoding="utf-8"))
    entries = report.get("entries", []) if report.get("runtimeScanned") is True else []
    print(sum(entry.get("status") in {"verified", "static-verified"} for entry in entries if isinstance(entry, dict)))
except (OSError, ValueError, AttributeError):
    print(0)
PY
)
  fi
  if [ "$VERIFIED_FALLBACK" -eq 0 ]; then
    if [ "${FAIL_COUNT:-0}" -eq 0 ] && [ "${UNMEASURABLE_COUNT:-0}" -eq 0 ] && \
        [ "${FALLBACK_FAILED:-0}" -eq 0 ] && \
        python3 - "${HOVER_POOL_RECEIPT:-}" "${HOVER_INVENTORY_FILE:-}" \
          "${DECLARED_HOVER_FILE:-}" "${PLAN_FILE:-}" "${SKIP_SELECTORS_FILE:-}" \
          "${VIEWPORTS:-single}" "$REF_DIR" <<'PY'
import json
import sys
from pathlib import Path

try:
    pool_path, inventory_path, declared_path, plan_path, skip_path, viewports, ref_dir = sys.argv[1:]
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))
    pool = read(pool_path)
    rows = pool["selected"]
    assert pool["dropped"] == 0 and pool["declared"] == []
    assert rows and pool["total"] == len(rows)
    assert all(len(row) == 3 and row[1] == "synth-hover-css" and row[2] for row in rows)
    assert read(declared_path) == [] and read(plan_path) == []
    assert not Path(skip_path).read_text(encoding="utf-8").strip()
    # A malformed declaration or a secondary discovery channel cannot be
    # erased by the CSS-first target resolver and then called inapplicable.
    root = Path(ref_dir)
    spec = read(root / "transition-spec.json") if (root / "transition-spec.json").exists() else {}
    assert isinstance(spec, dict)
    assert isinstance(spec.get("transitions", []), list)
    assert not any("hover" in str(item.get("trigger", "")).lower() for item in spec.get("transitions", []))
    bundle_path = root / "bundle-extraction.json"
    if bundle_path.exists():
        bundle = read(bundle_path)
        assert isinstance(bundle, dict) and bundle.get("status", "pass") == "pass"
        assert isinstance(bundle.get("extractions", {}), dict)
    for relative, field in (("hover-candidates.json", "candidates"),
                            ("states/hover/manifest.json", "entries"),
                            ("regions.json", "regions")):
        path = root / relative
        if path.exists():
            artifact = read(path)
            values = artifact if isinstance(artifact, list) else artifact[field]
            assert values == []
            assert not isinstance(artifact, dict) or artifact.get("status", "pass") == "pass"
    css = read(root / "hover-css-rules.json")
    assert css["status"] == "pass" and isinstance(css["rules"], list) and css["rules"]
    receipts = [json.loads(line) for line in Path(inventory_path).read_text(encoding="utf-8").splitlines()]
    assert [item["viewport"] for item in receipts] == viewports.split(",")
    for receipt in receipts:
        for side in ("ref", "impl"):
            sample = receipt[side]
            inventory = sample["__hoverInventory"]
            assert inventory["complete"] is True and inventory["errors"] == []
            assert inventory["scannedElements"] > 0 and inventory["stylesheetCount"] > 0
            assert inventory["visibleCandidates"] == 0
            assert all(sample[row[2]] is False or sample[row[2]] == "hidden" for row in rows)
except (OSError, ValueError, KeyError, TypeError, AttributeError, AssertionError):
    raise SystemExit(1)
PY
    then
      HOVER_NOT_APPLICABLE=1
      echo "# applicability: N/A; no applicable targets found in full scoped discovery (uncapped CSS, declared/planned targets, visible DOM); receipt: $HOVER_INVENTORY_FILE" >> "$RESULT"
    else
      ZERO_MEASURED_COVERAGE=1
      echo "INCOMPLETE: no selected hover target was measured and fallback verified none; capped or absent candidates remain unproven" >> "$RESULT"
    fi
  fi
fi

{
  echo
  echo "# coverage: measured=$RUN_COUNT failed=$FAIL_COUNT unmeasurable=$UNMEASURABLE_COUNT fallbackFailed=$FALLBACK_FAILED"
  if [ "$DECLARED_COVERAGE_STATUS" -ne 0 ] || [ "$ZERO_MEASURED_COVERAGE" -eq 1 ]; then
    echo "INCOMPLETE: declared hover coverage is unresolved"
  elif [ "$FALLBACK_FAILED" -eq 1 ]; then
    echo "❌ fallback probe FAILED for at least one unmeasured hoverable entry (hover-fallback.json)"
  elif [ "$FAIL_COUNT" -gt 0 ]; then
    echo "❌ $FAIL_COUNT/$RUN_COUNT hover target-run(s) diverged"
  elif [ "$UNMEASURABLE_COUNT" -gt 0 ]; then
    echo "⚠️ $UNMEASURABLE_COUNT/$RUN_COUNT hover target-run(s) unmeasurable"
  elif [ "$HOVER_NOT_APPLICABLE" -eq 1 ]; then
    echo "✅ no hover targets applicable (N/A): no applicable targets found in full scoped discovery at every requested viewport; no measured-hover PASS claimed"
  elif [ "$DISCRETE_COUNT" -gt 0 ]; then
    echo "✅ all $RUN_COUNT measured hover target-run(s) verified; discrete-state proofs=$DISCRETE_COUNT, remaining runs within video SSIM threshold; fallback probe covered the rest"
  else
    echo "✅ all $RUN_COUNT measured hover target-run(s) within SSIM threshold; fallback probe covered the rest"
  fi
} >> "$RESULT"
HOVER_RESULT_CLOSED=1

echo "Wrote $RESULT"
# Exit-code contract (mirror video-motion-compare / click-state-compare): a
# diverging MEASURED run must fail the gate too, not just a fallback-probe
# failure. Exiting 0 on FAIL_COUNT>0 left every exit-code consumer (the
# dispatcher) reporting clean while ❌ rows sat in the result text.
if [ "$DECLARED_COVERAGE_STATUS" -ne 0 ]; then
  exit 2
elif [ "$ZERO_MEASURED_COVERAGE" -eq 1 ]; then
  exit 2
elif [ "$FALLBACK_FAILED" -eq 1 ] || [ "$FAIL_COUNT" -gt 0 ]; then
  exit 1
elif [ "$UNMEASURABLE_COUNT" -gt 0 ]; then
  exit 2
fi
exit 0
