#!/usr/bin/env bash
# benchmark-browser-guard.sh — enforce an exclusive, healthy browser boundary.
#
# Usage:
#   bash scripts/verify/benchmark-browser-guard.sh before <prefix> --exclusive
#   bash scripts/verify/benchmark-browser-guard.sh after  <prefix> --exclusive
#
# `--exclusive` is deliberately mandatory. The orphan reap closes every
# agent-browser session on the host because detached Chrome processes cannot be
# mapped back to a --session name. Never run this beside another browser batch.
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
if [[ "${UI_CLONE_AB_REAP:-1}" == "0" ]]; then
  echo "benchmark browser guard: UI_CLONE_AB_REAP=0 disables the required exclusive reap" >&2
  exit 2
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

if [[ "$MODE" == "after" ]]; then
  scoped_cleanup_failed=0
  if ! bash "$CLEANUP_SESSIONS" "$PREFIX"; then
    scoped_cleanup_failed=1
    echo "benchmark browser guard: scoped cleanup failed; running exclusive reap" >&2
  fi
  # Scoped close cannot catch a Chrome tree whose session registration already
  # disappeared. The explicit exclusive boundary makes the global fallback
  # safe and prevents that detached tree from poisoning the next run.
  UI_CLONE_AB_REAP=1 ab_reap
  if ! bash "$CLEANUP_SESSIONS" "$PREFIX"; then
    echo "benchmark browser guard: post-reap session verification failed" >&2
    exit 1
  fi
  if [[ "$scoped_cleanup_failed" -eq 1 ]]; then
    echo "benchmark browser guard: exclusive reap recovered failed scoped cleanup"
  fi
  echo "benchmark browser guard: post-run cleanup passed for prefix '$PREFIX'"
  exit 0
fi

# Start each run from a known-empty daemon state. If this or the smoke probe
# fails, the caller must stop the benchmark rather than spending a replicate on
# an invalid environment or switching browser platforms.
UI_CLONE_AB_REAP=1 ab_reap

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ui-clone-browser-health.XXXXXX")"
SHOT="$TMP_DIR/health.png"
cleanup_probe() {
  run_bounded agent-browser --session "$PREFLIGHT_SESSION" close >/dev/null 2>&1 || true
  rm -rf -- "$TMP_DIR"
}
trap cleanup_probe EXIT INT TERM

run_bounded agent-browser --session "$PREFLIGHT_SESSION" open about:blank >/dev/null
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
