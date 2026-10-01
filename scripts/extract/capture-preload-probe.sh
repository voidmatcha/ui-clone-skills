#!/usr/bin/env bash
# capture-preload-probe.sh — pre-navigation runtime instrumentation capture.
#
# Registers scripts/extract/preload-probe.js as an agent-browser
# `--init-script` so it runs BEFORE the reference page's own scripts (CDP
# `Page.addScriptToEvaluateOnNewDocument`). This is what lets the probe
# OBSERVE IntersectionObserver options/targets, requestAnimationFrame call
# volume, and scroll/resize/pointer listener registrations at the moment the
# page installs them, instead of inferring reveal thresholds and rAF-driven
# motion from post-hoc computed-style diffs the way
# extract-animation-runtime.sh (Phase 0, post-load one-shot eval) does.
#
# Opens its OWN derived session by default (`${session}-preload`) with a
# fresh navigation, because init scripts only take effect from a page's
# first navigation onward — by the time the main capture session has already
# loaded the reference page (Phase A/B/C, Phase 0), it is too late to install
# instrumentation for that load. Pass --reuse-session only when the caller's
# session has not navigated yet (e.g. immediately after `agent-browser open`
# with no URL).
#
# Usage:
#   capture-preload-probe.sh <url> <session> <ref_dir> [--reuse-session]
#
# Output: <ref_dir>/preload-probe.json
#   { captureStatus: "ok"|"error", captureError,
#     intersectionObservers: [{root,rootMargin,threshold,targets[],firstIntersections[]}],
#     rafCallsPerSecond: [{second,count,origins:[{origin,count}]}],
#     listeners: [{type,passive,capture,targetKind}],
#     startedAt, generatedAt }
#
# Exit codes:
#   0  capture completed (captureStatus may still be "error" — evidence-only,
#      never blocks the caller)
#   1  bad usage
#   2  agent-browser / helper files missing

set -euo pipefail

if [ "$#" -lt 3 ]; then
  echo "Usage: $0 <url> <session> <ref_dir> [--reuse-session]" >&2
  exit 1
fi

URL="$1"
SESSION="$2"
REF_DIR="$3"
REUSE_SESSION="false"
if [ "${4:-}" = "--reuse-session" ]; then
  REUSE_SESSION="true"
fi

if ! command -v agent-browser >/dev/null 2>&1; then
  echo "ERROR: agent-browser CLI not on PATH" >&2
  exit 2
fi

PROBE_SESSION="${SESSION}-preload"
if [ "$REUSE_SESSION" = "true" ]; then
  PROBE_SESSION="$SESSION"
fi

if [ "$REUSE_SESSION" = "false" ] && [ -z "${AGENT_BROWSER_NAMESPACE:-}" ]; then
  CAPTURE_NAMESPACE_ID="$(printf '%s' "$SESSION" | cksum | awk '{print $1}')"
  AGENT_BROWSER_NAMESPACE="ui-clone-${CAPTURE_NAMESPACE_ID}"
  export AGENT_BROWSER_NAMESPACE
fi

mkdir -p "$REF_DIR"
OUT="$REF_DIR/preload-probe.json"
TMP_OUT="$(mktemp "$REF_DIR/.preload-probe.XXXXXX")"
STDOUT_TMP="$(mktemp "$REF_DIR/.preload-probe-stdout.XXXXXX")"
STDERR_TMP="$(mktemp "$REF_DIR/.preload-probe-stderr.XXXXXX")"
cleanup() {
  rm -f "$TMP_OUT" "$STDOUT_TMP" "$STDERR_TMP"
  if [ "$REUSE_SESSION" = "false" ]; then
    agent-browser --session "$PROBE_SESSION" close >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

write_error_artifact() {
  local kind="$1"
  local message="$2"
  python3 - "$kind" "$message" > "$TMP_OUT" <<'PY'
import json
import sys
from datetime import datetime, timezone

kind, message = sys.argv[1:3]
payload = {
    "captureStatus": "error",
    "captureError": {"kind": kind, "message": message},
    "intersectionObservers": None,
    "rafCallsPerSecond": None,
    "listeners": None,
    "startedAt": None,
    "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
}
json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
sys.stdout.write("\n")
PY
  mv "$TMP_OUT" "$OUT"
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INIT_JS="$SCRIPT_DIR/preload-probe.js"
READ_JS="$SCRIPT_DIR/preload-probe-read.js"
if [ ! -r "$INIT_JS" ] || [ ! -r "$READ_JS" ]; then
  echo "ERROR: preload probe helper(s) not found under $SCRIPT_DIR" >&2
  exit 2
fi

# How long to let the page run before reading back the probe. Long enough for
# above-the-fold IntersectionObservers to fire and a handful of rAF ticks;
# short enough to stay cheap (this is evidence-gathering, not a video pass).
SETTLE_WAIT_MS="${CAPTURE_PRELOAD_PROBE_WAIT_MS:-4000}"

set +e
if [ "$REUSE_SESSION" = "true" ]; then
  agent-browser --session "$PROBE_SESSION" open "$URL" > "$STDOUT_TMP" 2> "$STDERR_TMP"
else
  agent-browser --session "$PROBE_SESSION" --init-script "$INIT_JS" open "$URL" > "$STDOUT_TMP" 2> "$STDERR_TMP"
fi
OPEN_RC=$?
set -e
if [ "$OPEN_RC" -ne 0 ]; then
  write_error_artifact "open-failed" "agent-browser open exited with status $OPEN_RC: $(head -c 4000 "$STDERR_TMP")"
  echo "ERROR: agent-browser open failed; wrote $OUT" >&2
  exit 0
fi

agent-browser --session "$PROBE_SESSION" wait "$SETTLE_WAIT_MS" >/dev/null 2>&1 || true

set +e
agent-browser --session "$PROBE_SESSION" eval --stdin < "$READ_JS" > "$STDOUT_TMP" 2> "$STDERR_TMP"
EVAL_RC=$?
set -e
RESULT="$(cat "$STDOUT_TMP")"
if [ "$EVAL_RC" -ne 0 ]; then
  write_error_artifact "agent-browser-failed" "agent-browser eval exited with status $EVAL_RC: $(head -c 4000 "$STDERR_TMP")"
  echo "ERROR: agent-browser eval failed; wrote $OUT" >&2
  exit 0
fi
if [ -z "$RESULT" ]; then
  write_error_artifact "empty-output" "agent-browser eval returned empty"
  echo "ERROR: agent-browser eval returned empty; wrote $OUT" >&2
  exit 0
fi

set +e
printf '%s' "$RESULT" | python3 -c "
import json, sys
raw = sys.stdin.read().strip()
try:
    payload = json.loads(raw)
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict):
        raise TypeError(f'expected JSON object, got {type(payload).__name__}')
    json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write('\n')
except Exception as e:
    sys.stderr.write(f'capture-preload-probe: JSON parse failed: {e}\n')
    sys.exit(2)
" > "$TMP_OUT"
PARSE_RC=$?
set -e
if [ "$PARSE_RC" -ne 0 ]; then
  PARSE_ERROR="$(printf '%s' "$RESULT" | head -c 200)"
  write_error_artifact "invalid-json" "agent-browser eval returned invalid JSON: $PARSE_ERROR"
  echo "ERROR: preload probe returned invalid JSON; wrote $OUT" >&2
  exit 0
fi
mv "$TMP_OUT" "$OUT"

echo "Wrote $OUT"
exit 0
