#!/usr/bin/env bash
# transition-envelope.sh — distribution-level timing check for RANDOM or
# time-varying transitions. Opt-in only; default flows never call it.
#
# Usage:
#   transition-envelope.sh [--repeats N] [--session-prefix P] \
#       (--source-root DIR | --assume-stochastic) \
#       <orig-url> <impl-url> <out-root> <action>
#
# <orig-url> <impl-url> <action> are exactly the arguments of an already-working
#   scripts/verify/video-transition-compare.sh invocation (action is "click:<sel>",
#   "hover:<sel>", "splash", ...). FPS, RECORD_DURATION, VIEW_W, VIEW_H and the
#   other env knobs pass through unchanged.
# --repeats N        independent recordings per side, N >= 3 (default 3)
# --source-root DIR  reference source root; must contain randomness primitives
#                    (ui_clone.fast.stochastic.scan_random_sources). Without
#                    that evidence the run is refused.
# --assume-stochastic  explicit user assertion that the transition is random;
#                    recorded in the receipt instead of source evidence.
#
# Reuse: each repeat is ONE video-transition-compare.sh run in its own output
# dir <out-root>/repeat-NN (it records ref + impl, trims, extracts, and writes
# ref-frames/.first-change|.last-change and the impl twins), so the N repeats give
# N independent reference and N independent clone recordings. Its per-repeat
# verdict (a single-pair judgement, meaningless for random content) is ignored;
# only the markers are consumed. Not reusable: its refcal recording runs every
# repeat (extra disk/time) and the wrappers click-state-compare.sh and
# hover-state-compare.sh cannot be repeated by this driver; call this driver
# with the action they would pass.
#
# Output: <out-root>/envelope.json and envelope-result.txt (one summary line,
# "range-consistent, not frame-equal, not a pass"). Exit: 0 envelope-consistent,
# 1 envelope-exceeded, 2 unmeasurable / INCOMPLETE_RESOURCE_BLOCKED / usage.
# Never a pass. Sessions are <prefix>-rNN-{orig,impl,refcal}; only those are closed.

set -euo pipefail

REPEATS=3
PREFIX="tenv-$$"
SOURCE_ROOT=""
ASSUME=0
while [ $# -gt 0 ]; do
  case "$1" in
    --repeats) REPEATS="${2:?--repeats needs N}"; shift 2 ;;
    --session-prefix) PREFIX="${2:?--session-prefix needs a name}"; shift 2 ;;
    --source-root) SOURCE_ROOT="${2:?--source-root needs a dir}"; shift 2 ;;
    --assume-stochastic) ASSUME=1; shift ;;
    --) shift; break ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
ORIG_URL="${1:?Usage: transition-envelope.sh [opts] <orig-url> <impl-url> <out-root> <action>}"
IMPL_URL="${2:?}"
OUT_ROOT="${3:?}"
ACTION="${4:?}"

case "$REPEATS" in
  '' | *[!0-9]*) echo "INCOMPLETE: --repeats must be an integer" >&2; exit 2 ;;
esac
if [ "$REPEATS" -lt 3 ]; then
  echo "INCOMPLETE: --repeats must be >= 3 (a spread needs 3 recordings per side)" >&2
  exit 2
fi
case "$PREFIX" in
  *[!A-Za-z0-9_-]*) echo "INCOMPLETE: --session-prefix allows [A-Za-z0-9_-]" >&2; exit 2 ;;
esac

PROJECT_ROOT="${PLUGIN_ROOT:-${CODEX_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT:-${UI_CLONE_ROOT:-}}}}"
if [ -z "$PROJECT_ROOT" ]; then
  PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
fi
COMPARE="${TRANSITION_ENVELOPE_COMPARE:-$PROJECT_ROOT/scripts/verify/video-transition-compare.sh}"
[ -f "$COMPARE" ] || { echo "ERROR: compare script not found: $COMPARE" >&2; exit 2; }
export PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
FPS="${FPS:-60}"
export FPS
mkdir -p "$OUT_ROOT"

# Source evidence: the only cheap hook for "randomness is in the source".
EVIDENCE="assumed-by-caller"
if [ "$ASSUME" -ne 1 ]; then
  if [ -z "$SOURCE_ROOT" ]; then
    echo "INCOMPLETE: pass --source-root <dir> (random primitives found) or --assume-stochastic;" \
      "use the default per-frame verdict for deterministic transitions" >&2
    exit 2
  fi
  count="$(python3 - "$SOURCE_ROOT" <<'PY'
import sys
from pathlib import Path
from ui_clone.fast.stochastic import scan_random_sources
print(scan_random_sources(Path(sys.argv[1]))["count"])
PY
)"
  if [ "${count:-0}" -lt 1 ]; then
    echo "INCOMPLETE: no randomness primitives under $SOURCE_ROOT; refusing (default verdict applies)" >&2
    exit 2
  fi
  EVIDENCE="source-primitives:$count"
fi

# Frame budget: the compare script estimates ONE run; N repeats multiply it.
python3 - "$OUT_ROOT" "$REPEATS" "${UI_CLONE_VMC_MIN_FREE_BYTES:-536870912}" \
  "$FPS" "${RECORD_DURATION:-5}" "${VIEW_W:-1440}" "${VIEW_H:-900}" <<'PY' || exit 2
import json
import shutil
import sys
from pathlib import Path

from ui_clone.frame_budget import estimate_extraction_bytes

root, repeats, reserve = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
fps, duration, width, height = (float(sys.argv[4]), float(sys.argv[5]),
                                int(sys.argv[6]), int(sys.argv[7]))
est = estimate_extraction_bytes(fps, duration, width, height)
needed = est["totalBytes"] * repeats + reserve
free = shutil.disk_usage(root).free
if free < needed:
    (root / "resource-status.json").write_text(json.dumps({
        "schemaVersion": 1, "status": "INCOMPLETE_RESOURCE_BLOCKED", "phase": "envelope-initial",
        "repeats": repeats, "availableBytes": free, "requiredFreeBytes": needed,
        "projectedAdditionalBytes": est["totalBytes"] * repeats, "recordingStarted": False,
    }, indent=2) + "\n")
    print(f"INCOMPLETE_RESOURCE_BLOCKED: {repeats} repeats need {needed} bytes free, have {free}; "
          "lower --repeats/FPS/RECORD_DURATION or free space "
          "(transition-frames-clean.sh --apply)", file=sys.stderr)
    raise SystemExit(2)
PY

cleanup_sessions() {
  local i s
  for i in $(seq 1 "$REPEATS"); do
    for s in orig impl refcal; do
      agent-browser --session "$(printf '%s-r%02d-%s' "$PREFIX" "$i" "$s")" close >/dev/null 2>&1 || true
    done
  done
}
trap cleanup_sessions EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

REF_ARGS=()
CLONE_ARGS=()
for i in $(seq 1 "$REPEATS"); do
  dir="$OUT_ROOT/repeat-$(printf '%02d' "$i")"
  if [ -e "$dir" ]; then
    echo "INCOMPLETE: $dir exists; refusing to overwrite earlier evidence" >&2
    exit 2
  fi
  echo "▸ envelope repeat $i/$REPEATS -> $dir"
  # Exit 1 is a measured per-pair FAIL, expected for random content; only 2+ is a hard stop.
  rc=0
  bash "$COMPARE" "$(printf '%s-r%02d' "$PREFIX" "$i")" "$ORIG_URL" "$IMPL_URL" "$dir" "$ACTION" \
    >"$dir.log" 2>&1 || rc=$?
  if [ "$rc" -ge 2 ] || [ ! -f "$dir/ref-frames/.first-change" ] || [ ! -f "$dir/impl-frames/.last-change" ]; then
    echo "INCOMPLETE: repeat $i stopped (exit $rc, markers missing?); see $dir.log" >&2
    exit 2
  fi
  REF_ARGS+=(--ref "$dir/ref-frames")
  CLONE_ARGS+=(--clone "$dir/impl-frames")
done

rc=0
python3 -m ui_clone.transition_envelope "${REF_ARGS[@]}" "${CLONE_ARGS[@]}" --fps "$FPS" \
  --json-out "$OUT_ROOT/envelope.json" --summary-out "$OUT_ROOT/envelope-result.txt" || rc=$?
python3 - "$OUT_ROOT/envelope.json" "$EVIDENCE" "$ACTION" <<'PY'
import json
import sys
from pathlib import Path

p = Path(sys.argv[1])
d = json.loads(p.read_text())
d["stochasticEvidence"], d["action"] = sys.argv[2], sys.argv[3]
p.write_text(json.dumps(d, indent=2) + "\n")
PY
exit "$rc"
