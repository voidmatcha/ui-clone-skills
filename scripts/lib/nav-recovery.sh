#!/usr/bin/env bash
# Shared navigation-recovery helper for the shell wrappers.
#
# `agent-browser open` waits a fixed ~25s for the page `load` event, and no flag
# or env var changes that. A page that fires `load` later fails the command
# while its document is already committed and readable. `ab_open_recover` runs
# the open through ui_clone.fast.navigation_recovery, the logic recon and the
# click probe already use: continue when a document exists, else one bounded
# retry, else fail with a reason. A timeout is never hidden: the CLI's own text
# is printed, a "navigation-recovery" line follows, and the event is appended to
# $UI_CLONE_NAV_EVENTS (a JSON file) when the caller set it.
#
# ab_open_recover <session> <url> [label] [--quiet]
#   --quiet drops the success line of a clean first-try open (recovery lines always print).
#   0 opened or recovered, 1 failed without a timeout, 2 timed out with no document.
#   Non-timeout failures are never retried; blocked-page checks stay the caller's.

ab_open_recover() {
  local session="$1" url="$2" label="${3:-$1}" quiet="${4:-}"
  local root
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
  PYTHONPATH="$root${PYTHONPATH:+:$PYTHONPATH}" python3 -m ui_clone.fast.navigation_recovery open \
    "$session" "$url" --label "$label" ${quiet:+"$quiet"} ${UI_CLONE_NAV_EVENTS:+--events "$UI_CLONE_NAV_EVENTS"}
}
