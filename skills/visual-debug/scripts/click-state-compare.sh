#!/usr/bin/env bash
# click-state-compare.sh — 60fps video compare per click-driven state transition.
#
# Why this exists:
#   Static hover-compare and section-compare both verify resting frames.
#   Click-driven UI (tabs, accordions, modals, hamburger menus, content swaps)
#   has its own motion arc — open/close timing, panel entry/exit curves,
#   stacking-order swap. None of the existing verification rows exercise it.
#
# Reads regions.json for entries whose triggerType begins with "click-"
# (click-toggle / click-cycle / click-content-swap), and runs
# scripts/verify/video-transition-compare.sh in "click:<selector>" mode
# for each. Caps at MAX_CLICK_TARGETS to keep CI runs bounded — pick the
# first N selectors in document order; capture-transitions.md already
# dedupes/filters before saving, so first-N is a reasonable sample.
#
# Usage:
#   bash click-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>
#
# Env:
#   MAX_CLICK_TARGETS=5    — cap on speculative click comparisons (default 5).
#                            Automatic discovery stops after this many observed
#                            same-page mutations and reports sampled coverage.
#   CLICK_TARGET_IDS=""    — comma-separated manifest ids/names to rerun.
#                            Empty selects the normal first-N sample; a filter
#                            disables discovery early-stop so later ids remain reachable.
#   VIEWPORTS=""           — comma-separated WxH list (e.g.
#                            "375x812,1920x1080"). When set, the target loop
#                            runs once per viewport; results land in
#                            <ref-dir>/transitions/click-state/<WxH>/<name>/.
#                            Empty = single-viewport (back-compat). Modals
#                            and menus often differ across breakpoints (mobile
#                            full-screen sheet vs desktop floating panel) —
#                            comprehensive-tier callers should fan out to
#                            catch the responsive divergence the inner sweep
#                            otherwise misses.
#
# Output: <ref-dir>/transitions/click-state-result.txt (❌ on any failure)
#   A scoped rerun (CLICK_TARGET_IDS or VIEWPORTS set) keeps the complete rows of
#   the previous result for targets it did not rerun, each with its own
#   "# row generated:" time; the closing counts and exit code cover all rows.
#   An unscoped run replaces the file.

set -uo pipefail

# W-4 (loop-ebpb-0): the reference follows prefers-color-scheme — a host
# OS theme flip (macOS auto-dark in the evening) silently captured the ref
# in dark mode and poisoned an entire compare cycle (footer dSSIM
# 0.0000065 -> 0.687 reading as catastrophic regression). Pin light unless
# the caller explicitly overrides.
: "${AGENT_BROWSER_COLOR_SCHEME:=light}"
export AGENT_BROWSER_COLOR_SCHEME

MAX_CLICK_TARGETS="${MAX_CLICK_TARGETS:-5}"
CLICK_TARGET_IDS="${CLICK_TARGET_IDS:-}"
VIEWPORTS="${VIEWPORTS:-}"

# Self-calibration (video-transition-compare.sh, opt-in there): click targets
# can land on a ROI whose content is not perfectly deterministic across two
# independent page loads (background canvas, autoplaying element), which
# false-failed even a ref-vs-ref self-comparison. click-state-compare.sh
# opts every invocation in by default — a caller can still set
# UI_CLONE_VMC_SELF_CALIBRATE=0 beforehand to force the strict, uncalibrated
# verdict. Every OTHER caller of video-transition-compare.sh (hover-state-
# compare.sh, transition-compare.sh) leaves this unset and keeps today's
# behavior unchanged.
UI_CLONE_VMC_SELF_CALIBRATE="${UI_CLONE_VMC_SELF_CALIBRATE:-1}"
export UI_CLONE_VMC_SELF_CALIBRATE

# Canvas hiding (video-transition-compare.sh, opt-in there): the fast-QA
# approach to the same noise source (ui_clone/fast/qa_browser.py's
# install_gpu_toggle hides canvas for its DOM layer the same way) — a live
# GPU/WebGL canvas bleeding into an unrelated click target's ROI can be
# non-deterministic enough that self-calibration's margin cannot absorb it
# (measured ref-vs-ref SSIM as low as 0.42 on one such target). GPU surfaces
# are verified separately by fast QA's live-context and motion checks, so
# hiding canvas here trades no coverage away. Opt-in, same pattern as
# self-calibration; a caller can set UI_CLONE_VMC_HIDE_CANVAS=0 beforehand
# to disable it.
UI_CLONE_VMC_HIDE_CANVAS="${UI_CLONE_VMC_HIDE_CANVAS:-1}"
export UI_CLONE_VMC_HIDE_CANVAS

ORIG_URL="${1:?Usage: click-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
IMPL_URL="${2:?Usage: click-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
SESSION="${3:?Usage: click-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"
REF_DIR="${4:?Usage: click-state-compare.sh <orig-url> <impl-url> <session> <ref-dir>}"

if [[ "$REF_DIR" != /* ]]; then
  REF_DIR="$(pwd)/$REF_DIR"
fi

PROJECT_ROOT="${PLUGIN_ROOT:-${CODEX_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-${UI_CLONE_ROOT:-}}}}"
if [ -z "$PROJECT_ROOT" ]; then
  PROJECT_ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
fi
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

COMPARE="$PROJECT_ROOT/scripts/verify/video-transition-compare.sh"

if [ ! -f "$COMPARE" ]; then
  echo "ERROR: video-transition-compare.sh not found at $COMPARE" >&2
  exit 2
fi

REGIONS="$REF_DIR/regions.json"
CLICK_MANIFEST="$REF_DIR/states/click/manifest.json"
TRANSITION_SPEC="$REF_DIR/transition-spec.json"
OUT_DIR="$REF_DIR/transitions/click-state"
mkdir -p "$OUT_DIR"
RESULT="$REF_DIR/transitions/click-state-result.txt"

# A scoped rerun must not erase the rows it did not rerun: keep the previous
# result for the merge at the end. The file itself is still truncated below, so
# an interrupted run never inherits an earlier closing verdict.
PRIOR_RESULT=""
if [ -n "$CLICK_TARGET_IDS" ] || [ -n "$VIEWPORTS" ]; then
  if [ -f "$RESULT" ]; then
    PRIOR_RESULT="$(mktemp "${TMPDIR:-/tmp}/click-state-prior.XXXXXX")" || PRIOR_RESULT=""
    [ -n "$PRIOR_RESULT" ] && { cp "$RESULT" "$PRIOR_RESULT" || PRIOR_RESULT=""; }
  fi
fi

EXPERIENCE_BINDING=""
if [ -f "$REF_DIR/fast-qa.json" ] && [ -f "$REF_DIR/transition-spec.json" ]; then
  EXPERIENCE_BINDING="$(PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" ui_clone_python -m ui_clone.fast.experience \
    "$REF_DIR" click "$ORIG_URL" "$IMPL_URL")"
fi
NOW=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
{
  echo "# click-state-compare"
  echo "# generated: $NOW"
  if [ -n "$EXPERIENCE_BINDING" ]; then echo "$EXPERIENCE_BINDING"; fi
  echo "# max targets: $MAX_CLICK_TARGETS"
  echo "# target ids: ${CLICK_TARGET_IDS:-<sample>}"
  echo
} > "$RESULT"
DISCOVERY_INCOMPLETE=0

# An explicitly scoped run with zero speculative targets needs no automatic
# discovery. This also lets declared controls remain measurable when broad
# discovery times out on an unrelated candidate. Validate the spec below;
# malformed or empty declarations never turn missing evidence into a pass.
DECLARED_ONLY=0
if [ "$MAX_CLICK_TARGETS" = "0" ] && [ -f "$TRANSITION_SPEC" ] && command -v jq >/dev/null 2>&1 &&
   jq -e '(.transitions | type == "array") and any(.transitions[]; (.trigger? | type) == "string" and (.trigger | test("^click($|[- :])")))' "$TRANSITION_SPEC" >/dev/null 2>&1; then
  DECLARED_ONLY=1
  echo "# discovery: skipped (declared click targets only)" >> "$RESULT"
fi

DISCOVERY_REFRESH=0
if [ "$DECLARED_ONLY" -ne 1 ] && [ -f "$CLICK_MANIFEST" ] && command -v jq >/dev/null 2>&1 &&
   jq -e '.sampling.stoppedEarly == true' "$CLICK_MANIFEST" >/dev/null 2>&1; then
  if [ -n "$CLICK_TARGET_IDS" ]; then
    DECLARED_IDS_JSON='[]'
    if [ -f "$TRANSITION_SPEC" ]; then
      DECLARED_IDS_JSON="$(jq -c '[.transitions[]? | select((.trigger? | type) == "string")
        | select(.trigger | test("^click($|[- :])")) | (.id // .name // .selector)]' \
        "$TRANSITION_SPEC" 2>/dev/null)" || DECLARED_IDS_JSON='[]'
    fi
    if ! jq -e --arg wanted "$CLICK_TARGET_IDS" --argjson declared "$DECLARED_IDS_JSON" '
      ((.entries // [] | map(.id)) + $declared) as $known
      | ($wanted | split(",") | map(select(length > 0))
         | all(.[]; . as $id | $known | index($id) != null))
    ' "$CLICK_MANIFEST" >/dev/null 2>&1; then
      DISCOVERY_REFRESH=1
    fi
  elif [[ "$MAX_CLICK_TARGETS" =~ ^[1-9][0-9]*$ ]] &&
       [ "$MAX_CLICK_TARGETS" -gt "$(jq -r '.sampling.observedMutations // 0' "$CLICK_MANIFEST")" ]; then
    DISCOVERY_REFRESH=1
  fi
fi

# Fast recon ref dirs do not produce regions.json; it is a legacy capture
# artifact that may still exist in older evidence directories.
# (scripts/extract/capture-region-artifacts.py). Bootstrap
# states/click/manifest.json instead by running the standalone click-discovery
# extractor (scripts/extract/capture-click.sh) live against the reference URL:
# it walks button/[role=button]/[aria-expanded]/summary/etc. candidates,
# clicks each in an isolated session, and records whether the DOM actually
# changed — no legacy capture artifact required.
if [ ! -f "$REGIONS" ] && { [ ! -f "$CLICK_MANIFEST" ] || [ "$DISCOVERY_REFRESH" -eq 1 ]; } &&
   [ "$DECLARED_ONLY" -ne 1 ]; then
  CAPTURE_CLICK="$PROJECT_ROOT/scripts/extract/capture-click.sh"
  if [ -f "$CAPTURE_CLICK" ]; then
    DISCOVERY_RC=0
    DISCOVERY_LOG="$OUT_DIR/click-discovery.log"
    if [ "$DISCOVERY_REFRESH" -eq 1 ]; then
      ARCHIVE_DIR="$REF_DIR/states/click-attempts/$(date -u +%Y%m%dT%H%M%S)-$$"
      mkdir -p "$ARCHIVE_DIR"
      cp -R "$REF_DIR/states/click/." "$ARCHIVE_DIR/" || {
        echo "⚠️ UNMEASURABLE: could not archive sampled click evidence" >> "$RESULT"
        echo "Wrote $RESULT"
        exit 2
      }
      if [ -f "$DISCOVERY_LOG" ]; then
        cp "$DISCOVERY_LOG" "$ARCHIVE_DIR/discovery.log" || {
          echo "⚠️ UNMEASURABLE: could not archive click discovery log" >> "$RESULT"
          echo "Wrote $RESULT"
          exit 2
        }
      fi
      echo "# discovery: prior sampled evidence archived at $ARCHIVE_DIR" >> "$RESULT"
    fi
    DISCOVERY_MUTATION_BUDGET=0
    if [ -z "$CLICK_TARGET_IDS" ] && [[ "$MAX_CLICK_TARGETS" =~ ^[1-9][0-9]*$ ]]; then
      DISCOVERY_MUTATION_BUDGET="$MAX_CLICK_TARGETS"
    fi
    UI_CLONE_CLICK_DISCOVERY_MUTATIONS="$DISCOVERY_MUTATION_BUDGET" \
      bash "$CAPTURE_CLICK" "$ORIG_URL" "$SESSION-click-bootstrap" "$REF_DIR" \
      >"$DISCOVERY_LOG" 2>&1 || DISCOVERY_RC=$?
    agent-browser --session "$SESSION-click-bootstrap" close >/dev/null 2>&1 || true
    if [ "$DISCOVERY_RC" -ne 0 ]; then
      echo "⚠️ UNMEASURABLE: click discovery failed (exit $DISCOVERY_RC); diagnostic log: $DISCOVERY_LOG" >> "$RESULT"
      DISCOVERY_INCOMPLETE=1
    fi
  fi
fi

if [ ! -f "$REGIONS" ] && [ ! -f "$CLICK_MANIFEST" ] && [ "$DECLARED_ONLY" -ne 1 ]; then
  echo "⚠️ UNMEASURABLE: click discovery produced no evidence" >> "$RESULT"
  DISCOVERY_INCOMPLETE=1
  if [ ! -f "$TRANSITION_SPEC" ]; then
    echo "Wrote $RESULT"
    exit 2
  fi
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "⚠️ UNMEASURABLE: jq is required to read click evidence" >> "$RESULT"
  exit 2
fi
if { [ "$DECLARED_ONLY" -ne 1 ] && [ -f "$REGIONS" ] && ! jq -e 'type == "object" or type == "array"' "$REGIONS" >/dev/null 2>&1; } ||
   { [ "$DECLARED_ONLY" -ne 1 ] && [ -f "$CLICK_MANIFEST" ] && ! jq -e 'type == "object" and (.entries | type == "array")' "$CLICK_MANIFEST" >/dev/null 2>&1; } ||
   { [ -f "$TRANSITION_SPEC" ] && ! jq -e 'type == "object" and (.transitions | type == "array")' "$TRANSITION_SPEC" >/dev/null 2>&1; }; then
  echo "⚠️ UNMEASURABLE: malformed click evidence" >> "$RESULT"
  exit 2
fi
if [ "$DECLARED_ONLY" -ne 1 ] && [ -f "$CLICK_MANIFEST" ] && jq -e '.status == "incomplete"' "$CLICK_MANIFEST" >/dev/null; then
  echo "⚠️ UNMEASURABLE: click discovery manifest is incomplete" >> "$RESULT"
  DISCOVERY_INCOMPLETE=1
fi
if [ "$DECLARED_ONLY" -ne 1 ] && [ -f "$CLICK_MANIFEST" ] && jq -e '.sampling.stoppedEarly == true' "$CLICK_MANIFEST" >/dev/null; then
  jq -r '"# discovery: sampled after \(.sampling.observedMutations) same-page mutations; \(.sampling.remainingCandidates) candidate(s) unprobed"' "$CLICK_MANIFEST" >> "$RESULT"
fi

# Extract (name, selector) pairs whose triggerType starts with "click-".
# Walk both top-level bucket arrays and a generic top-level array — regions.json
# uses typed buckets for hover/scroll/etc. but click captures may land under a
# `click` key or under the merged set, so we use a tolerant jq path.
TARGETS_FILE="$(mktemp)"
DECLARED_TARGETS_FILE="$(mktemp)"
DISCOVERED_TARGETS_FILE="$(mktemp)"
trap 'rm -f "$TARGETS_FILE" "$DECLARED_TARGETS_FILE" "$DISCOVERED_TARGETS_FILE" "$PRIOR_RESULT"' EXIT

# An observed click control is an acceptance obligation, not part of the
# first-N speculative discovery sample. The existing transition-spec format
# carries these selectors, including non-semantic div and canvas controls that
# button-only discovery cannot find. A missing selector remains UNMEASURABLE.
if [ -f "$TRANSITION_SPEC" ]; then
  jq -r --arg wanted "$CLICK_TARGET_IDS" '
    ($wanted | split(",") | map(select(length > 0))) as $ids
    | [.transitions[] | select((.trigger? | type) == "string")
        | select(.trigger | test("^click($|[- :])"))]
    | map(select(($ids | length) == 0 or ((.id // .name // .selector) as $id | $ids | index($id))))
    | .[]
    | "\(.id // .name // .selector)\t\(.name // .id // .selector)\t\(.trigger)\t\(.selector // "")"
  ' "$TRANSITION_SPEC" > "$DECLARED_TARGETS_FILE" 2>/dev/null || {
    echo "⚠️ UNMEASURABLE: cannot extract declared click targets" >> "$RESULT"
    exit 2
  }
  if [ -s "$DECLARED_TARGETS_FILE" ] && awk -F '\t' 'NF < 4 || $4 == "" { bad = 1 } END { exit !bad }' "$DECLARED_TARGETS_FILE"; then
    echo "⚠️ UNMEASURABLE: declared click target has no selector" >> "$RESULT"
    exit 2
  fi
fi

if [ "$DECLARED_ONLY" -ne 1 ]; then
  if [ -f "$REGIONS" ]; then
    jq -r --arg wanted "$CLICK_TARGET_IDS" '
      ($wanted | split(",") | map(select(length > 0))) as $ids
      |
      [.. | objects | select(.triggerType? | type == "string") | select(.triggerType | startswith("click-"))]
      | unique_by(.selector)
      | map(select(($ids | length) == 0 or ((.id // .name // .triggerType) as $id | $ids | index($id))))
      | .[0:'"$MAX_CLICK_TARGETS"']
      | .[]
      | "\(.id // .name // .triggerType)\t\(.name // .triggerType)\t\(.triggerType)\t\(.selector)"
    ' "$REGIONS" > "$DISCOVERED_TARGETS_FILE" 2>/dev/null || {
      echo "⚠️ UNMEASURABLE: cannot extract click regions" >> "$RESULT"
      exit 2
    }
  fi
  if [ ! -s "$DISCOVERED_TARGETS_FILE" ] && [ -f "$CLICK_MANIFEST" ]; then
    # Live-discovered candidates carry no click-toggle/click-cycle/
    # click-content-swap classification — only whether clicking them changed
    # the DOM on the reference (changedCount>0) and whether the click merely
    # navigated (navigationOnly). A same-page DOM mutation from a click is
    # exactly the class this gate exists to catch a missing/mistimed motion
    # arc for, so it is scheduled the same way a regions.json click-* entry
    # would be.
    jq -r --arg wanted "$CLICK_TARGET_IDS" '
      ($wanted | split(",") | map(select(length > 0))) as $ids
      |
      (.entries // [])
      | map(select(.navigationOnly != true and (.changedCount // 0) > 0))
      | unique_by(.selector)
      | map(select(($ids | length) == 0 or (.id as $id | $ids | index($id))))
      | .[0:'"$MAX_CLICK_TARGETS"']
      | .[]
      | "\(.id // .triggerType)\t\(.id // .triggerType)\t\(.triggerType // "click-action")\t\(.selector)"
    ' "$CLICK_MANIFEST" > "$DISCOVERED_TARGETS_FILE" 2>/dev/null || {
      echo "⚠️ UNMEASURABLE: cannot extract click manifest targets" >> "$RESULT"
      exit 2
    }
  fi
fi

# Declared states may share a selector but use different setup sequences.
# Keep every uniquely named obligation; only discovery deduplicates selectors.
if ! awk -F '\t' 'NF >= 4 && seen[$1]++ { bad = 1 } END { exit bad }' "$DECLARED_TARGETS_FILE"; then
  echo "UNMEASURABLE: declared click states require unique ids" >> "$RESULT"
  exit 2
fi
awk -F '\t' 'NF >= 4 && $4 != "" { if (FILENAME == ARGV[1] || !seen[$4]) print; seen[$4] = 1 }' \
  "$DECLARED_TARGETS_FILE" "$DISCOVERED_TARGETS_FILE" > "$TARGETS_FILE"

if [ ! -s "$TARGETS_FILE" ]; then
  if [ -n "$CLICK_TARGET_IDS" ]; then
    echo "⚠️ requested click target ids were not found: $CLICK_TARGET_IDS" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 2
  fi
  if [ "$DISCOVERY_INCOMPLETE" -gt 0 ]; then
    echo "⚠️ UNMEASURABLE: no comparable click targets; discovery coverage is incomplete" >> "$RESULT"
    echo "Wrote $RESULT"
    exit 2
  fi
  echo "✅ no click-* regions/manifest entries found — nothing to compare" >> "$RESULT"
  echo "Wrote $RESULT"
  exit 0
fi

FAIL_COUNT=0
UNMEASURABLE_COUNT=0
RECORDER_LIMIT=""  # set once the installed recorder cannot reach the frame rate, or cannot keep up
ENCODER_BEHIND=0  # targets in a row that could not be recorded because the encoder fell behind
FRAMES_LOST=0  # targets in a row without a usable recording, for that reason or for missing frames
RUN_COUNT=0

# Build viewport list. Empty VIEWPORTS = single iteration (back-compat).
# Non-empty = comma-separated WxH; one outer-loop pass per entry.
VP_LIST=()
if [ -n "$VIEWPORTS" ]; then
  IFS=',' read -ra VP_LIST <<< "$VIEWPORTS"
else
  VP_LIST=("")
fi

echo "# viewports: ${VIEWPORTS:-<single (caller VIEW_W/VIEW_H)>}" >> "$RESULT"
echo >> "$RESULT"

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

  # Read targets from fd 3: a child that reads stdin (ffmpeg, a browser CLI) would
  # otherwise consume the next target line and cut its name.
  while IFS=$'\t' read -r TARGET_ID NAME TTYPE SELECTOR <&3; do
    [ -z "$SELECTOR" ] && continue
    RUN_COUNT=$((RUN_COUNT + 1))
    if [ -n "$RECORDER_LIMIT" ]; then
      echo "⚠️ $TARGET_ID UNMEASURABLE [$VP_LABEL] — label: $NAME; not recorded: $RECORDER_LIMIT; never a pass" >> "$RESULT"
      UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
      continue
    fi
    SAFE_NAME="${TARGET_ID//[^A-Za-z0-9_-]/_}"
    TARGET_DIR="$VP_OUT_DIR/$SAFE_NAME"
    mkdir -p "$TARGET_DIR"
    echo "$(date +%T) recording click $RUN_COUNT: $NAME [$VP_LABEL]" >&2
    {
      echo "## $NAME ($TTYPE) [$VP_LABEL] — id: $TARGET_ID"
      echo "selector: $SELECTOR"
      if [ -n "$EXPERIENCE_BINDING" ]; then echo "# row ${EXPERIENCE_BINDING#\# }"; fi
      echo "# row generated: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
      echo
    } >> "$RESULT"

    COMPARE_LOG="$(mktemp "${TMPDIR:-/tmp}/click-state-compare.XXXXXX")"
    VIDEO_COMPARE_TRANSITION_SPEC=""
    [ ! -f "$TRANSITION_SPEC" ] || VIDEO_COMPARE_TRANSITION_SPEC="$TRANSITION_SPEC"
    export VIDEO_COMPARE_TRANSITION_SPEC
    SETUP_TARGET_ID=""
    if awk -F '\t' -v id="$TARGET_ID" -v selector="$SELECTOR" \
        '$1 == id && $4 == selector { found = 1 } END { exit !found }' "$DECLARED_TARGETS_FILE"; then
      SETUP_TARGET_ID="$TARGET_ID"
    fi
    VIDEO_COMPARE_TARGET_ID="$SETUP_TARGET_ID" bash "$COMPARE" "$SESSION-cs${VP_SESSION_SUFFIX}-$RUN_COUNT" "$ORIG_URL" "$IMPL_URL" \
         "$TARGET_DIR" "click:$SELECTOR" </dev/null > "$COMPARE_LOG" 2>&1
    COMPARE_STATUS=$?
    cat "$COMPARE_LOG" >> "$RESULT"
    # The last "UNMEASURABLE: <cause>" line the compare printed (ANSI colour stripped).
    COMPARE_CAUSE="$(sed $'s/\x1b\\[[0-9;]*m//g' "$COMPARE_LOG" | sed -n 's/^[[:space:]]*UNMEASURABLE: //p' | tail -n 1)"
    rm -f "$COMPARE_LOG"
    case "$COMPARE_CAUSE" in
      *"has no record --fps option"*) RECORDER_LIMIT="$COMPARE_CAUSE" ;;
      *"encoder fell behind"*) ENCODER_BEHIND=$((ENCODER_BEHIND + 1)); FRAMES_LOST=$((FRAMES_LOST + 1)) ;;
      *"no usable source cadence"*) ENCODER_BEHIND=0; FRAMES_LOST=$((FRAMES_LOST + 1)) ;;
      *) ENCODER_BEHIND=0; FRAMES_LOST=0 ;;
    esac
    [ "$FRAMES_LOST" -lt 3 ] || RECORDER_LIMIT="recordings of three targets in a row lacked frames; compare them with held --press, or run this again when the computer is less busy"
    [ "$ENCODER_BEHIND" -lt 2 ] || RECORDER_LIMIT="the recording encoder fell behind on two targets in a row; run it again when the computer is less busy"
    # video-transition-compare.sh's exit-code contract: 0=clean, 1=measured
    # SSIM divergence, 2=UNMEASURABLE (ROI/setup/recording failure — no
    # measurement was ever taken). Collapsing both non-zero cases into
    # "divergence" mislabeled a target that was never actually compared
    # (e.g. a selector that resolved on the reference side but the ROI
    # capture failed on the implementation side) as if the implementation
    # had been measured and found wrong.
    if [ "$COMPARE_STATUS" -eq 0 ]; then
      echo "✅ $TARGET_ID clean [$VP_LABEL] — label: $NAME" >> "$RESULT"
    elif [ "$COMPARE_STATUS" -eq 2 ] && grep -q '^Verdict: NOISE-BOUND' "$TARGET_DIR/result.txt" 2>/dev/null; then
      echo "⚠️ $TARGET_ID UNMEASURABLE [$VP_LABEL] — label: $NAME; unmeasurable-by-noise: the reference ROI fails against its own second recording (noise-bound), not an implementation fail and never a pass; see $TARGET_DIR/result.txt" >> "$RESULT"
      UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
    elif [ "$COMPARE_STATUS" -eq 2 ]; then
      if [ -n "$COMPARE_CAUSE" ]; then
        echo "⚠️ $TARGET_ID UNMEASURABLE [$VP_LABEL] — label: $NAME; $COMPARE_CAUSE (exit 2); never a pass" >> "$RESULT"
      else
        echo "⚠️ $TARGET_ID UNMEASURABLE [$VP_LABEL] — label: $NAME; ROI/setup capture failed before any comparison (exit 2); re-run to measure, never a pass" >> "$RESULT"
      fi
      UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
    else
      echo "❌ $TARGET_ID divergence [$VP_LABEL] — label: $NAME; inspect $TARGET_DIR/diff-frames/" >> "$RESULT"
      FAIL_COUNT=$((FAIL_COUNT + 1))
    fi
    # Metrics and reference calibration have finished; retain failures and samples.
    PYTHONPATH="$(cd "$(dirname "$0")/../../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}" \
      python3 -m ui_clone.interaction_frame_retention "$TARGET_DIR" \
      --jitter "${UI_CLONE_VMC_JITTER_FRAMES:-1}" >> "$RESULT" 2>&1
    rm -f "$TARGET_DIR/checker-limit.json" "$TARGET_DIR/network-probe.json"
    if [ "$COMPARE_STATUS" -eq 1 ] && python3 - "$TARGET_DIR/selector-setup.json" <<'PY_SETUP'
import json, sys
try:
    plan = json.load(open(sys.argv[1]))
except FileNotFoundError:
    plan = {"enabled": False}  # Legacy comparator output.
except (OSError, ValueError):
    raise SystemExit(1)
raise SystemExit(0 if plan.get("enabled") is False else 1)
PY_SETUP
    then
      # Setup-dependent targets cannot be diagnosed from an idle-page click.
      # Skipping this optional probe leaves the original divergence unresolved.
      # A diverging click may be a lazily fetched asset arriving over the network on one side only.
      # Record both sides' first-fetch timing, bytes and settled open state; the receipt is written only
      # when all hold, and is never a pass.
      PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -m ui_clone.fast.click_probe \
        "$ORIG_URL" "$IMPL_URL" "$SELECTOR" "$SESSION-cp${VP_SESSION_SUFFIX}-$RUN_COUNT" \
        "$TARGET_DIR/network-probe.json" >> "$RESULT" 2>&1 \
        && PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" ui_clone_python -m ui_clone.fast.motion_receipts click \
          "$TARGET_DIR" "$TARGET_DIR/network-probe.json" "$RESULT" "$TARGET_ID" "$VP_LABEL" >> "$RESULT" 2>&1 || true
    elif [ "$COMPARE_STATUS" -eq 1 ]; then
      echo "# Idle-page network diagnostic skipped: selector setup required or unavailable; measured divergence remains unresolved." >> "$RESULT"
    fi
    echo >> "$RESULT"
  done 3< "$TARGETS_FILE"
done

{
  echo
  if [ "$FAIL_COUNT" -eq 0 ] && [ "$UNMEASURABLE_COUNT" -eq 0 ] && [ "$DISCOVERY_INCOMPLETE" -eq 0 ]; then
    echo "✅ all $RUN_COUNT click target-run(s) within SSIM threshold"
  else
    echo "❌ $FAIL_COUNT/$RUN_COUNT click target-run(s) diverged, $UNMEASURABLE_COUNT/$RUN_COUNT UNMEASURABLE; discovery incomplete=$DISCOVERY_INCOMPLETE"
  fi
} >> "$RESULT"

# Fold the previous result's rows for targets this scoped run did not rerun back in;
# the closing counts, and so the exit code below, then cover every row.
if [ -n "$PRIOR_RESULT" ]; then
  MERGE_RC=0
  MERGE_OUT="$(PYTHONPATH="$(cd "$(dirname "$0")/../../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}" \
    ui_clone_python -m ui_clone.fast.motion_receipts merge-click "$PRIOR_RESULT" "$RESULT" 2>&1)" || MERGE_RC=$?
  MERGE_LINE="$(printf '%s\n' "$MERGE_OUT" | sed -n 's/^merged: //p')"
  if [ "$MERGE_RC" -ne 0 ] || { [ -n "$MERGE_OUT" ] && [ -z "$MERGE_LINE" ] && ! printf '%s' "$MERGE_OUT" | grep -q '^click result merge: none'; }; then
    # Earlier rows may now be missing from the result: say so, never leave it looking complete.
    echo "⚠️ UNMEASURABLE: could not merge the earlier click rows into this result; rerun the targets that are missing from it" >> "$RESULT"
    UNMEASURABLE_COUNT=$((UNMEASURABLE_COUNT + 1))
  elif [ -n "$MERGE_LINE" ]; then
    FAIL_COUNT="$(printf '%s\n' "$MERGE_LINE" | sed -n 's/.*fail=\([0-9]*\).*/\1/p')"
    UNMEASURABLE_COUNT="$(printf '%s\n' "$MERGE_LINE" | sed -n 's/.*unmeasurable=\([0-9]*\).*/\1/p')"
  fi
fi

echo "Wrote $RESULT"
# severity=block: a diverging click target-run must fail the gate so the
# dispatcher (which trusts the exit code) blocks. Exiting 0 unconditionally
# made click-state a gate that could never fail. Exit code mirrors
# video-transition-compare.sh's own contract (0=clean, 1=measured
# divergence, 2=unmeasurable) so a caller distinguishing "the implementation
# is wrong" from "this run proved nothing" can key on it the same way.
# Divergence outranks unmeasurable when both occurred in one run.
if [ "$FAIL_COUNT" -gt 0 ]; then
  exit 1
fi
if [ "$UNMEASURABLE_COUNT" -gt 0 ] || [ "$DISCOVERY_INCOMPLETE" -gt 0 ]; then
  exit 2
fi
exit 0
