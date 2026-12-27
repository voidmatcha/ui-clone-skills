#!/usr/bin/env bash
# video-motion-compare.sh — motion comparison entry point.
#
# Why this wrapper:
#   scripts/verify/video-transition-compare.sh is signature
#   <session> <orig> <impl> <out-dir> <action>. Final QA uses
#   <orig-url> <impl-url> <session> <ref-dir>. This wrapper adapts arg
#   shape and runs video-transition-compare.sh in whichever motion modes the
#   site's signals demand (splash / scroll). Aggregates results into a single
#   text artifact gate_post_implement can scan for ❌.
#
# Staged motion check:
#   `transition-trajectory-compare.sh` runs a cheap settled-position AE check
#   at document quartiles plus discovered pin/sticky and target-local points.
#   It catches missing, reversed, or phase-shifted scroll effects. The scroll
#   mode that follows compares 25 settled positions; it does not claim elapsed-
#   time easing or velocity parity. Splash mode remains a time-based video
#   comparison.
#
#   Order:
#     1. trajectory-compare (cheap) → if FAIL: skip dense scroll comparison.
#     2. video-transition-compare → settled scroll positions or splash video;
#        requested splash comparison still runs after a scroll pre-filter fail.
#
#   Skip the pre-filter via PRE_FILTER=0 when you specifically want the full
#   video pass (e.g., regression debugging the video pipeline itself).
#
# Usage:
#   bash video-motion-compare.sh <orig-url> <impl-url> <session> <ref-dir>
#
# Reads <ref-dir>/motion.json signals; runs:
#   - "splash" if hasSplash=true
#   - "scroll" if hasScrollScrub=true OR hasIOReveal=true
# Output: <ref-dir>/transitions/video-motion-result.txt (❌ on any failure).

set -uo pipefail

# Pin the color scheme so a host OS theme change cannot invalidate a paired
# capture. Callers may override it explicitly.
: "${AGENT_BROWSER_COLOR_SCHEME:=light}"
export AGENT_BROWSER_COLOR_SCHEME

# Source the timeout shim so macOS gets a working `timeout` cmd even when
# coreutils isn't installed. See scripts/lib/timeout-shim.sh.
_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_SHIM="$_SCRIPT_DIR/../../../scripts/lib/timeout-shim.sh"
[ -f "$_SHIM" ] && . "$_SHIM" || true

ORIG_URL="${1:?Usage: video-motion-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
IMPL_URL="${2:?Usage: video-motion-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
SESSION="${3:?Usage: video-motion-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
REF_DIR="${4:?Usage: video-motion-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"

if [[ "$REF_DIR" != /* ]]; then
  REF_DIR="$(pwd)/$REF_DIR"
fi

# Resolve project root through standard envs, fall back to script's own location.
PROJECT_ROOT="${PLUGIN_ROOT:-${CODEX_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-${UI_CLONE_ROOT:-}}}}"
if [ -z "$PROJECT_ROOT" ]; then
  PROJECT_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
fi
COMPARE="${UI_CLONE_VMC_COMPARE_SCRIPT:-$PROJECT_ROOT/scripts/verify/video-transition-compare.sh}"

# Spec-declared dynamic regions (transition-spec dynamic:true targets) are
# masked identically on both sides during scroll-position capture — the
# position-compare analogue of section-compare's EXCLUDE_DYNAMIC. The
# selector list rides an env var because video-transition-compare.sh only
# receives an out-dir, not the ref dir.
# shellcheck source=../../../scripts/verify/lib/position-compare.sh
. "$PROJECT_ROOT/scripts/verify/lib/position-compare.sh"
# shellcheck source=lib/intro-settle.sh
. "$_SCRIPT_DIR/lib/intro-settle.sh"
# shellcheck source=../../../scripts/lib/python.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/lib/python.sh"
VIDEO_COMPARE_DYNAMIC_SELECTORS="$(dynamic_selectors_from_spec "$REF_DIR/transition-spec.json")"
export VIDEO_COMPARE_DYNAMIC_SELECTORS

if [ ! -x "$COMPARE" ] && [ ! -f "$COMPARE" ]; then
  echo "ERROR: video-transition-compare.sh not found at $COMPARE" >&2
  exit 2
fi

HAS_SCROLL="false"
HAS_SPLASH="false"
HAS_IO_CANDIDATE="false"
HAS_WAAPI_CANDIDATE="false"
MOTION_EVIDENCE_STATUS="missing"
if [ -f "$REF_DIR/motion.json" ]; then
  # motion.json is produced by `ui_clone.fast recon` and carries the raw
  # instrumentation. IO may only prefetch/play video; getAnimations() also
  # returns CSS transitions and perpetual decorations. Neither alone proves
  # a reveal or intro. Keep such signals unresolved until observed/classified.
  read -r MOTION_EVIDENCE_STATUS HAS_SCROLL HAS_SPLASH HAS_IO_CANDIDATE HAS_WAAPI_CANDIDATE < <(python3 - "$REF_DIR/motion.json" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("invalid false false false false")
    raise SystemExit(0)
if not isinstance(d, dict):
    print("invalid false false false false")
    raise SystemExit(0)
if isinstance(d.get("loadLifecycle"), dict) and d["loadLifecycle"].get("status") == "unknown":
    print("invalid false false false false")
    raise SystemExit(0)


def truthy_list(key):
    v = d.get(key)
    return isinstance(v, list) and len(v) > 0


has_io_candidate = truthy_list("intersectionObservers") or bool(
    (d.get("summary") or {}).get("ioCount") or 0
) if isinstance(d.get("summary"), dict) else truthy_list("intersectionObservers")
has_scroll = (
    truthy_list("scrollTrigger")
    or truthy_list("scrollTimelines")
    or bool(d.get("lenis"))
)
load_lifecycle = d.get("loadLifecycle")
has_splash = (
    isinstance(load_lifecycle, dict)
    and load_lifecycle.get("hasTransientOverlay") is True
)
print(
    "valid",
    "true" if has_scroll else "false",
    "true" if has_splash else "false",
    "true" if has_io_candidate else "false",
    "true" if truthy_list("waapi") else "false",
)
PY
)
  MOTION_EVIDENCE_STATUS="${MOTION_EVIDENCE_STATUS:-invalid}"
  HAS_SCROLL="${HAS_SCROLL:-false}"; HAS_SPLASH="${HAS_SPLASH:-false}"
  HAS_IO_CANDIDATE="${HAS_IO_CANDIDATE:-false}"
  HAS_WAAPI_CANDIDATE="${HAS_WAAPI_CANDIDATE:-false}"
fi

# The interaction sweep can observe native/class/CSS-variable scroll motion
# that registry-based recon cannot name. Keep that evidence on the existing
# plan instead of silently converting "unregistered" into "no motion".
if [ "${UI_CLONE_OBSERVED_SCROLL:-0}" = "1" ]; then
  HAS_SCROLL="true"
fi
if [ "${UI_CLONE_OBSERVED_SPLASH:-0}" = "1" ]; then
  HAS_SPLASH="true"
fi
HAS_NATIVE_SCROLL="$HAS_SCROLL"
UI_CLONE_SCROLL_QA=""
if [ -f "$REF_DIR/fast-qa.json" ]; then
  UI_CLONE_SCROLL_QA="$REF_DIR/fast-qa.json"
fi
export UI_CLONE_SCROLL_QA
SCROLL_INPUT_IDS=""
SCROLL_INPUT_DECLARATION_ERROR=0
SCROLL_INPUT_HELPER="$_SCRIPT_DIR/../../../ui_clone/fast/scroll_input.py"
if [ -f "$REF_DIR/transition-spec.json" ] && grep -q '"scroll-input"' "$REF_DIR/transition-spec.json"; then
  SCROLL_INPUT_IDS=$(python3 "$SCROLL_INPUT_HELPER" list "$REF_DIR/transition-spec.json") || SCROLL_INPUT_DECLARATION_ERROR=1
  HAS_SCROLL=true
fi
UNRESOLVED_MOTION=false
if [ "$HAS_IO_CANDIDATE" = "true" ] && [ "$HAS_SCROLL" != "true" ] && \
   [ "${UI_CLONE_CLASSIFIED_IO:-}" != "non-reveal" ]; then
  UNRESOLVED_MOTION=true
fi
if [ "$HAS_WAAPI_CANDIDATE" = "true" ] && [ "$HAS_SPLASH" != "true" ] && \
   [ "${UI_CLONE_CLASSIFIED_WAAPI:-}" != "non-splash" ]; then
  UNRESOLVED_MOTION=true
fi

OUT_DIR="$REF_DIR/transitions/video-motion"
mkdir -p "$OUT_DIR"
LOCK_HELPER="$PROJECT_ROOT/scripts/lib/exclusive-lock.sh"
if [ ! -f "$LOCK_HELPER" ]; then
  echo "ERROR: exclusive lock helper not found at $LOCK_HELPER" >&2
  exit 2
fi
# shellcheck source=../../../scripts/lib/exclusive-lock.sh
source "$LOCK_HELPER"
MOTION_LOCK_DIR="$OUT_DIR/.compare.lock"
MOTION_LOCK_TOKEN="$$-$(date +%s%N | tail -c 8)"
if ! ui_clone_exclusive_lock_acquire \
  "$MOTION_LOCK_DIR" "$MOTION_LOCK_TOKEN" \
  "motion artifact dir $OUT_DIR" "$SESSION"; then
  exit 2
fi
release_motion_lock() {
  ui_clone_exclusive_lock_release "$MOTION_LOCK_DIR" "$MOTION_LOCK_TOKEN"
}
trap release_motion_lock EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
RESULT="$REF_DIR/transitions/video-motion-result.txt"
# Keep the preceding report alongside the retained mode evidence. The stable
# result below is truncated before work starts, so an interrupted invocation
# cannot inherit a preceding COMPLETE sentinel.
if [ -f "$RESULT" ]; then
  REPORT_HISTORY="$OUT_DIR/attempts"
  mkdir -p "$REPORT_HISTORY"
  PREVIOUS_REPORT="$(mktemp "$REPORT_HISTORY/prior-result.XXXXXX")" || exit 2
  cp "$RESULT" "$PREVIOUS_REPORT" || exit 2
fi
if [ "$MOTION_EVIDENCE_STATUS" != "valid" ]; then
  {
    echo "# video-motion-compare"
    echo "❌ motion evidence is $MOTION_EVIDENCE_STATUS: run fast recon again before motion QA"
    echo "# video-motion-compare: INCOMPLETE"
  } > "$RESULT"
  echo "Wrote $RESULT (motion evidence $MOTION_EVIDENCE_STATUS)" >&2
  exit 2
fi

structural_only_mode() {
  python3 - "$REF_DIR" <<'PY'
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

STRUCTURAL_ONLY_MODE="${STRUCTURAL_TRAJECTORY_MODE:-$(structural_only_mode)}"

target_local_scroll_state_only_mode() {
  python3 - "$REF_DIR" "$HAS_IO_CANDIDATE" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

ref_dir = Path(sys.argv[1])
has_io = sys.argv[2] == "true"
if has_io:
    print("false")
    raise SystemExit(0)

spec_path = ref_dir / "transition-spec.json"
regions_path = ref_dir / "regions.json"
if not spec_path.exists() or not regions_path.exists():
    print("false")
    raise SystemExit(0)

try:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    regions = json.loads(regions_path.read_text(encoding="utf-8"))
except Exception:
    print("false")
    raise SystemExit(0)

dispatch_selectors = {
    str(region.get("selector"))
    for region in regions.get("regions", [])
    if isinstance(region, dict)
    and region.get("dispatchOnly") is True
    and region.get("selector")
}
if not dispatch_selectors:
    print("false")
    raise SystemExit(0)

scroll_state_targets: list[str] = []
for transition in spec.get("transitions", []):
    if not isinstance(transition, dict):
        print("false")
        raise SystemExit(0)
    trigger = str(transition.get("trigger") or "")
    animation = transition.get("animation")
    animation_type = (
        str(animation.get("type") or "") if isinstance(animation, dict) else ""
    )
    is_scroll_state = (
        trigger == "scroll-state-machine"
        or animation_type == "scroll-state-machine"
    )
    mentions_scroll = "scroll" in trigger or "scroll" in animation_type
    if mentions_scroll and not is_scroll_state:
        print("false")
        raise SystemExit(0)
    if not is_scroll_state:
        continue
    if transition.get("dynamic") is True:
        print("false")
        raise SystemExit(0)
    target = transition.get("target")
    if not isinstance(target, str) or not target.strip():
        print("false")
        raise SystemExit(0)
    measurement = (
        str(animation.get("measurement") or "")
        if isinstance(animation, dict)
        else ""
    )
    if measurement and measurement not in {
        "target",
        "target-and-descendants",
        "selector",
        "element",
    }:
        print("false")
        raise SystemExit(0)
    scroll_state_targets.append(target)

if not scroll_state_targets:
    print("false")
    raise SystemExit(0)
if all(target in dispatch_selectors for target in scroll_state_targets):
    print("true")
else:
    print("false")
PY
}

TARGET_LOCAL_SCROLL_STATE_ONLY="$(
  target_local_scroll_state_only_mode 2>/dev/null || echo false
)"

NOW=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
{
  echo "# video-motion-compare"
  echo "# generated: $NOW"
  if [ -f "$REF_DIR/fast-qa.json" ] && [ -f "$REF_DIR/transition-spec.json" ]; then
    PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" ui_clone_python -m ui_clone.fast.experience \
      "$REF_DIR" video "$ORIG_URL" "$IMPL_URL"
  fi
  echo "# signals: scrollScrub=$HAS_SCROLL splash=$HAS_SPLASH ioCandidate=$HAS_IO_CANDIDATE waapiCandidate=$HAS_WAAPI_CANDIDATE"
  echo
} > "$RESULT"

if [ "$SCROLL_INPUT_DECLARATION_ERROR" -ne 0 ]; then
  echo "❌ Scroll-driven motion UNMEASURABLE: malformed scroll-input declarations" >> "$RESULT"
  echo "# video-motion-compare: INCOMPLETE" >> "$RESULT"
  exit 2
fi
if [ "$UNRESOLVED_MOTION" = "true" ]; then
  {
    echo "⚠️ unclassified motion candidates: IO=$HAS_IO_CANDIDATE WAAPI=$HAS_WAAPI_CANDIDATE"
    echo "   Inspect raw observer targets, animation type/timing, and visible behavior."
    echo "   Record observed scroll/splash with UI_CLONE_OBSERVED_SCROLL=1 or UI_CLONE_OBSERVED_SPLASH=1;"
    echo "   only evidence-backed non-reveal/non-splash classification may use"
    echo "   UI_CLONE_CLASSIFIED_IO=non-reveal or UI_CLONE_CLASSIFIED_WAAPI=non-splash."
    echo "# video-motion-compare: INCOMPLETE"
  } >> "$RESULT"
  echo "Wrote $RESULT (unclassified motion candidates)"
  exit 2
fi

# ── Stage 1: cheap trajectory pre-filter ──
# Only run when scroll-driven motion is on the verification plan — splash
# intros are time-driven, not scroll-driven, and trajectory-compare doesn't
# apply. Skippable via PRE_FILTER=0 for video-pipeline debugging.
PRE_FILTER="${PRE_FILTER:-1}"
TRAJ_SCRIPT="${UI_CLONE_VMC_TRAJECTORY_SCRIPT:-$_SCRIPT_DIR/transition-trajectory-compare.sh}"
TRAJECTORY_PREFILTER_PASSED=0
TRAJECTORY_PREFILTER_FAILED=0
INCOMPLETE_COUNT=0
# A completed wrapper can contain a measured divergence or an unmeasurable
# mode. Keep the two counts independent of the wrapper completion sentinel.
UNMEASURABLE_COUNT=0
if [ "$PRE_FILTER" = "1" ] \
   && [ "$HAS_NATIVE_SCROLL" = "true" ] \
   && [ -f "$TRAJ_SCRIPT" ]; then
  {
    echo "## pre-filter: settled-position trajectory probe"
    echo
  } >> "$RESULT"
  bash "$TRAJ_SCRIPT" "$ORIG_URL" "$IMPL_URL" "$SESSION-traj" "$REF_DIR" >> "$RESULT" 2>&1
  TRAJECTORY_EXIT=$?
  if [ "$TRAJECTORY_EXIT" -eq 0 ]; then
    if [ -f "$REF_DIR/transitions/trajectory-result.txt" ] \
      && grep -q '^# trajectory-compare: no-scroll page$' "$REF_DIR/transitions/trajectory-result.txt"; then
      {
        echo "↷ trajectory pre-filter N/A — no physical scroll range sampled; virtual input and story states remain unverified"
        echo
      } >> "$RESULT"
    else
      TRAJECTORY_PREFILTER_PASSED=1
      {
        echo "✓ trajectory pre-filter passed"
        echo
      } >> "$RESULT"
    fi
    if [ "$STRUCTURAL_ONLY_MODE" = "true" ] && [ "$TRAJECTORY_PREFILTER_PASSED" = "1" ] \
       && [ "$HAS_SPLASH" != "true" ]; then
      {
        echo "✅ structural motion trajectory passed — skipping full-frame SSIM because section-compare is STRUCTURAL_ONLY"
        echo
        echo "✅ all 1 mode(s) within structural trajectory threshold"
        echo "# video-motion-compare: COMPLETE"
      } >> "$RESULT"
      echo "Wrote $RESULT (structural trajectory closeout)"
      exit 0
    fi
  elif [ "$TRAJECTORY_EXIT" -eq 3 ]; then
    {
      echo "⚪ trajectory pre-filter: the reference differs from itself at some positions, the others match — the dense scroll comparison follows"
      echo
    } >> "$RESULT"
  else
    if [ "$TRAJECTORY_EXIT" -eq 124 ] || [ "$TRAJECTORY_EXIT" -ge 128 ]; then
      {
        echo "❌ trajectory pre-filter interrupted (exit $TRAJECTORY_EXIT) — retained evidence is incomplete"
        echo "# video-motion-compare: INCOMPLETE"
      } >> "$RESULT"
      exit "$TRAJECTORY_EXIT"
    fi
    TRAJECTORY_PREFILTER_FAILED=1
    if [ "$TRAJECTORY_EXIT" -ne 1 ]; then
      INCOMPLETE_COUNT=$((INCOMPLETE_COUNT + 1))
      UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
      echo "❌ trajectory pre-filter UNMEASURABLE (exit $TRAJECTORY_EXIT) — scroll evidence is incomplete" >> "$RESULT"
    fi
    {
      echo
      echo "❌ trajectory pre-filter FAILED — skipping dense scroll comparison; requested splash remains independent"
      echo "Re-run with \`PRE_FILTER=0 bash video-motion-compare.sh ...\` to bypass."
      echo
    } >> "$RESULT"
  fi
fi

FAIL_COUNT=0
RUN_COUNT=0

run_mode() {
  local mode="$1"
  local label="$2"
  local action="${3:-$mode}"
  local mode_dir="$OUT_DIR/$mode"
  mkdir -p "$mode_dir"
  rm -f "$mode_dir/checker-limit.json"  # a receipt belongs to the run that wrote it
  RUN_COUNT=$((RUN_COUNT + 1))
  echo "$(date +%T) recording $label" >&2
  {
    echo "## $label ($mode)"
    echo
  } >> "$RESULT"
  local mode_log
  mode_log="$(mktemp "${TMPDIR:-/tmp}/video-motion-mode.XXXXXX")"
  # Chunked-resume aggregation: a scroll sweep captured under
  # UI_CLONE_VMC_SCROLL_CHUNK exits cleanly after one chunk with a
  # scroll-resume.json and no verdict. Re-invoke until the recorder produces a
  # verdict (resume.json gone). Each invocation captures one foreground-safe
  # chunk and resumes from the persisted manifest, so a lost wake-up costs at
  # most one chunk. The default (full-sweep chunk) completes in one pass, so
  # this loop runs exactly once and the verdict is identical to the monolithic
  # run.
  local code invocation_id attempt=0 max_resume="${UI_CLONE_VMC_MAX_RESUME:-500}"
  # The first scroll positions belong to the settled page. A copy from a local
  # server loads sooner, so a short wait caught it inside its intro while the
  # reference was already past it. Give both the wait of the trajectory probe,
  # or the measured intro when that is longer.
  local pre_action_wait="${PRE_ACTION_WAIT:-}"
  if [ -z "$pre_action_wait" ] && [ "$action" = scroll ]; then
    pre_action_wait=$(( ($(intro_settle_wait_ms "$REF_DIR" 8000) + 999) / 1000 ))
  fi
  while :; do
    invocation_id="$$-${mode}-${attempt}-$(date +%s%N)"
    PRE_ACTION_WAIT="$pre_action_wait" UI_CLONE_VMC_INVOCATION_ID="$invocation_id" bash "$COMPARE" "$SESSION-vm-${mode//\//-}" "$ORIG_URL" "$IMPL_URL" "$mode_dir" "$action" > "$mode_log" 2>&1
    code=$?
    if [ "$code" -eq 0 ] && [ -f "$mode_dir/scroll-resume.json" ]; then
      attempt=$((attempt + 1))
      echo "↻ $label resume $attempt — captured a chunk, continuing" >> "$RESULT"
      if [ "$attempt" -ge "$max_resume" ]; then
        echo "❌ $label did not converge after $attempt resume invocations — aborting" >> "$RESULT"
          UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
        FAIL_COUNT=$((FAIL_COUNT + 1))
        rm -f "$mode_log"
        echo >> "$RESULT"
        return
      fi
      continue
    fi
    break
  done
  if [[ "$action" == scroll-input:* ]]; then
    python3 "$SCROLL_INPUT_HELPER" finalize "$mode_dir/scroll-input-plan.json" "$mode_dir" "$code" >> "$mode_log" 2>&1
    code=$?
  fi
  cat "$mode_log" >> "$RESULT"
  if [ "$code" -eq 124 ] || [ "$code" -ge 128 ]; then
    echo "❌ $label interrupted — retained evidence is incomplete" >> "$RESULT"
    echo "# video-motion-compare: INCOMPLETE" >> "$RESULT"
    rm -f "$mode_log"
    exit "$code"
  fi
  if [ "$code" -eq 0 ]; then
    # Exit 0 must include measurement evidence; a truncated or empty run is not
    # a successful comparison.
    if ! grep -qE "^(Pass|Total frames compared):" "$mode_log"; then
      echo "❌ $label produced no measurement rows despite a clean exit — treating as hard failure (truncation/empty-success class)" >> "$RESULT"
      UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
      FAIL_COUNT=$((FAIL_COUNT + 1))
    else
      echo "✅ $label clean" >> "$RESULT"
    fi
  elif [ "$code" -eq 2 ]; then
    UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
    [[ "$action" != scroll-input:* ]] || INCOMPLETE_COUNT=$((INCOMPLETE_COUNT + 1))
    if [ -f "$mode_dir/resource-status.json" ] && python3 - "$mode_dir/resource-status.json" "$invocation_id" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        receipt = json.load(handle)
    blocked = (receipt.get("status") == "INCOMPLETE_RESOURCE_BLOCKED"
               and receipt.get("invocationId") == sys.argv[2])
except (OSError, ValueError, AttributeError):
    blocked = False
raise SystemExit(0 if blocked else 1)
PY
    then
      echo "⚠ $label INCOMPLETE_RESOURCE_BLOCKED — retained recording needs more free disk" >> "$RESULT"
      cat "$mode_dir/resource-status.json" >> "$RESULT"
      echo "# video-motion-compare: INCOMPLETE" >> "$RESULT"
      rm -f "$mode_log"
      exit 2
    fi
    # Exit 2 has several causes (strict temporal SSIM not certifiable, noise-bound reference,
    # setup/extraction/window errors); name the one the compare printed, as its last
    # "UNMEASURABLE — <cause>" / "UNMEASURABLE: <cause>" line (ANSI colour stripped).
    cause="$(sed $'s/\x1b\\[[0-9;]*m//g' "$mode_log" | sed -n -E 's/^[[:space:]]*UNMEASURABLE[[:space:]]*(—|:)[[:space:]]*//p' | tail -n 1)"
    if [ -n "$cause" ]; then
      echo "❌ $label UNMEASURABLE ($cause; exit 2) — this is never a pass" >> "$RESULT"
    else
      echo "❌ $label UNMEASURABLE (setup/extraction/window error, exit 2) — the recording must be re-run; this is never a pass" >> "$RESULT"
    fi
    # A current, hash-bound cadence failure can also justify separate PNG visits.
    # Their metrics remain outside the canonical verdict and require explicit opt-in.
    if [ "$mode" = splash ]; then
      local native_eligible=0
      if PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -m ui_clone.fast.capture_delivery \
          "$mode_dir" "$invocation_id" --out "$mode_dir/capture-delivery-$invocation_id.json" >> "$RESULT"; then
        native_eligible=1
      fi
      if [[ "$cause" =~ recorder[[:space:]](start|stop)[[:space:]]failed ]]; then
        native_eligible=1
      fi
      if [ "$native_eligible" -eq 1 ]; then
        if [ "${UI_CLONE_NATIVE_FALLBACK:-0}" = 1 ]; then
          local native_dir="$mode_dir/native-$invocation_id" native_code
          node "$PROJECT_ROOT/scripts/extract/native-frames.mjs" --url "$ORIG_URL" --against "$IMPL_URL" \
            --width "${VIEW_W:-1440}" --height "${VIEW_H:-900}" \
            --out "$native_dir" > "$native_dir.log" 2>&1
          native_code=$?
          echo "   Native frame diagnostic (exit $native_code, canonical result unchanged) $native_dir.log" >> "$RESULT"
        else
          echo "   Set UI_CLONE_NATIVE_FALLBACK=1 for separate browser PNG diagnostics after a recorder failure." >> "$RESULT"
        fi
      fi
    fi
    FAIL_COUNT=$((FAIL_COUNT + 1))
  else
    echo "❌ $label divergence — inspect $mode_dir/diff-frames/" >> "$RESULT"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    if [ "$mode" = "splash" ]; then
      # Receipt when load latency explains the failure (never a pass); the clone's lifecycle
      # summary comes from UI_CLONE_IMPL_LIFECYCLE or <ref-root>/../impl-recon/<component>-impl.
      PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" ui_clone_python -m ui_clone.fast.motion_receipts splash \
        "$REF_DIR" "$mode_dir" "$mode_log" ${UI_CLONE_IMPL_LIFECYCLE:+"$UI_CLONE_IMPL_LIFECYCLE"} >> "$RESULT" 2>&1 || true
    fi
  fi
  # The frames of one intro take hundreds of megabytes. Keep the failing ones and a sample, as for clicks and hovers.
  if [ "$mode" = "splash" ]; then
    PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" ui_clone_python -m ui_clone.interaction_frame_retention "$mode_dir" >/dev/null 2>&1 || true
  fi
  rm -f "$mode_log"
  echo >> "$RESULT"
}

if [ "$HAS_SPLASH" = "true" ]; then
  run_mode splash "Splash / intro"
fi

if [ "$HAS_NATIVE_SCROLL" = "true" ]; then
  if [ "$TRAJECTORY_PREFILTER_FAILED" = "1" ]; then
    RUN_COUNT=$((RUN_COUNT + 1))
    FAIL_COUNT=$((FAIL_COUNT + 1))
    {
      echo "## Scroll-driven motion (scroll)"
      echo
      if [ "$TRAJECTORY_EXIT" -eq 1 ]; then
        echo "❌ Scroll-driven motion failed trajectory pre-filter — dense scroll comparison skipped"
      else
        echo "❌ Scroll-driven motion UNMEASURABLE — dense scroll comparison skipped"
      fi
      echo "   evidence: $REF_DIR/transitions/trajectory-result.txt"
      echo
    } >> "$RESULT"
  elif [ "$STRUCTURAL_ONLY_MODE" = "true" ] && [ "$TRAJECTORY_PREFILTER_PASSED" = "1" ]; then
    RUN_COUNT=$((RUN_COUNT + 1))
    {
      echo "## Scroll-driven motion (scroll)"
      echo
      echo "✅ structural motion trajectory passed — skipping full-frame SSIM because section-compare is STRUCTURAL_ONLY"
      echo
    } >> "$RESULT"
  elif [ "$TARGET_LOCAL_SCROLL_STATE_ONLY" = "true" ] && [ "$TRAJECTORY_PREFILTER_PASSED" = "1" ]; then
    RUN_COUNT=$((RUN_COUNT + 1))
    {
      echo "## Scroll-driven motion (scroll)"
      echo
      echo "✅ target-local scroll state-machine trajectory passed — skipping full-frame SSIM"
      echo "   reason: all scroll-state-machine targets are dispatchOnly regions; target trajectory covers the declared moving regions"
      echo
    } >> "$RESULT"
  else
    run_mode scroll "Scroll-driven motion"
  fi
fi

if [ -n "$SCROLL_INPUT_IDS" ]; then
  export VIDEO_COMPARE_SCROLL_SPEC="$REF_DIR/transition-spec.json"
  while IFS= read -r scroll_input_id; do
    [ -n "$scroll_input_id" ] || continue
    run_mode "scroll-input/$scroll_input_id" "Scroll-driven motion" "scroll-input:$scroll_input_id"
  done <<< "$SCROLL_INPUT_IDS"
fi

if [ "$RUN_COUNT" -eq 0 ]; then
  if [ "$UNRESOLVED_MOTION" = "false" ]; then
    echo "✅ valid recon and interaction sweep report no confirmed motion signals — compare skipped" >> "$RESULT"
  fi
fi

{
  echo
  if [ "$UNMEASURABLE_COUNT" -gt 0 ]; then
    echo "❌ $UNMEASURABLE_COUNT/$RUN_COUNT mode(s) unmeasurable — motion evidence is incomplete"
  fi
  if [ "$FAIL_COUNT" -eq 0 ]; then
    echo "✅ all $RUN_COUNT mode(s) within SSIM threshold"
  elif [ "$FAIL_COUNT" -gt "$UNMEASURABLE_COUNT" ]; then
    echo "❌ $((FAIL_COUNT - UNMEASURABLE_COUNT))/$RUN_COUNT mode(s) diverged — inspect source timing and rendered differences; preserve acceptance thresholds"
  fi
  # Completion sentinel: a result file WITHOUT this line was truncated by a
  # dispatcher timeout/kill — consumers must treat its absence as
  # "check did not finish", never as a clean run.
  if [ "$INCOMPLETE_COUNT" -gt 0 ]; then
    echo "# video-motion-compare: INCOMPLETE"
  else
    echo "# video-motion-compare: COMPLETE"
  fi
} >> "$RESULT"

echo "Wrote $RESULT"
# Exit-code tooling must see divergence as failure.
if [ "$INCOMPLETE_COUNT" -gt 0 ]; then
  exit 2
fi
if [ "$FAIL_COUNT" -gt 0 ]; then
  exit 1
fi
exit 0
