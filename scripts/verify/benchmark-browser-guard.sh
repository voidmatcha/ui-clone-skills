#!/usr/bin/env bash
# benchmark-browser-guard.sh — probe and clean up one owned browser run.
#
# Usage:
#   bash scripts/verify/benchmark-browser-guard.sh before <prefix> --exclusive
#   bash scripts/verify/benchmark-browser-guard.sh after  <prefix> --exclusive
#
# --exclusive remains accepted for compatibility. Cleanup uses run ownership.
set -euo pipefail

MODE="${1:-}"
PREFIX="${2:-}"
EXCLUSIVE="${3:-}"

if [[ "$MODE" != "before" && "$MODE" != "after" ]] \
  || [[ -z "$PREFIX" || "${#PREFIX}" -lt 3 ]] \
  || [[ "$EXCLUSIVE" != "--exclusive" ]]; then
  echo "usage: $0 <before|after> <prefix-of-3+chars> --exclusive" >&2
  echo "--exclusive confirms that no other agent-browser batch is running" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
RUN_WITH_TIMEOUT="$REPO_ROOT/scripts/lib/run_with_timeout.py"
CLEANUP_SESSIONS="$REPO_ROOT/scripts/verify/cleanup-sessions.sh"
PREFLIGHT_LIB="$REPO_ROOT/skills/visual-debug/scripts/lib/agent-browser-preflight.sh"
COMMAND_TIMEOUT="${UI_CLONE_BROWSER_GUARD_TIMEOUT_SEC:-15}"
PREFLIGHT_SESSION="${PREFIX}-browser-health"

if ! command -v agent-browser >/dev/null 2>&1; then
  echo "benchmark browser guard: agent-browser not on PATH" >&2
  exit 1
fi

validate_timeout() {
  python3 -c 'import math,sys; v=float(sys.argv[1]); raise SystemExit(0 if math.isfinite(v) and v > 0 else 1)' "$1" \
    >/dev/null 2>&1
}
if ! validate_timeout "$COMMAND_TIMEOUT"; then
  echo "UI_CLONE_BROWSER_GUARD_TIMEOUT_SEC must be a positive finite number" >&2
  exit 2
fi

# shellcheck source=../../skills/visual-debug/scripts/lib/agent-browser-preflight.sh
. "$PREFLIGHT_LIB"

run_bounded() {
  python3 "$RUN_WITH_TIMEOUT" "$COMMAND_TIMEOUT" "$@"
}

# An explicit manifest permits callers to retain ownership across invocations.
# Reject path characters so a run prefix cannot escape the state directory.
if [[ "$PREFIX" == *[!A-Za-z0-9._-]* ]]; then
  echo "benchmark browser guard: invalid prefix" >&2
  exit 2
fi
export UI_CLONE_AB_OWNERSHIP_FILE="${UI_CLONE_AB_OWNERSHIP_FILE:-${AGENT_BROWSER_HOME:-$HOME/.agent-browser}/ui-clone-owned/$PREFIX.json}"

if [[ "$MODE" == "after" ]]; then
  ab_record_prefix "$PREFIX"
  cleanup_rc=0
  bash "$CLEANUP_SESSIONS" "$PREFIX" || cleanup_rc=$?
  UI_CLONE_AB_REAP=1 ab_reap
  bash "$CLEANUP_SESSIONS" "$PREFIX"
  if [[ "$cleanup_rc" -ne 0 ]]; then
    echo "benchmark browser guard: owned cleanup recovered failed scoped cleanup"
  fi
  rm -f -- "$UI_CLONE_AB_OWNERSHIP_FILE"
  echo "benchmark browser guard: post-run cleanup passed for prefix '$PREFIX'"
  exit 0
fi

# Preflight does not reap or close existing run sessions.
if [[ -e "$UI_CLONE_AB_OWNERSHIP_FILE" ]]; then
  echo "benchmark browser guard: ownership manifest exists; use after before reusing this prefix" >&2
  exit 2
fi
ab_record_prefix "$PREFIX"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ui-clone-browser-health.XXXXXX")"
SHOT="$TMP_DIR/health.png"
cleanup_probe() {
  run_bounded agent-browser --session "$PREFLIGHT_SESSION" close >/dev/null 2>&1 || true
  rm -rf -- "$TMP_DIR"
}
trap cleanup_probe EXIT INT TERM

run_bounded agent-browser --session "$PREFLIGHT_SESSION" open about:blank >/dev/null
ab_record_prefix "$PREFLIGHT_SESSION"
run_bounded agent-browser --session "$PREFLIGHT_SESSION" set viewport 1440 900 >/dev/null
run_bounded agent-browser --session "$PREFLIGHT_SESSION" screenshot "$SHOT" >/dev/null
if [[ ! -s "$SHOT" ]]; then
  echo "benchmark browser guard: screenshot probe produced no bytes" >&2
  exit 1
fi
run_bounded agent-browser --session "$PREFLIGHT_SESSION" close >/dev/null

trap - EXIT INT TERM
rm -rf -- "$TMP_DIR"
echo "benchmark browser guard: preflight passed for prefix '$PREFIX'"
