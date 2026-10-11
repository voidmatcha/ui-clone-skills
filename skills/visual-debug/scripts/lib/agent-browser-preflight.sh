# shellcheck shell=bash
# agent-browser-preflight.sh — sourceable helpers for agent-browser daemon
# hygiene and readiness, split from the navigation watchdog (ab-timeout.sh).
#
# Why this exists (evidence, not theory):
#   - "Failed to read: Resource temporarily unavailable (os error 35)" is a
#     macOS EAGAIN on agent-browser's CDP read path. It is UNREPRODUCIBLE under
#     synthetic load (a fresh session works 100%; 90 concurrent evals and an
#     8000px full-page screenshot never triggered it) and only surfaces under
#     sustained heavy real load (live sites + 60fps video record + many
#     concurrent agents). It is a daemon-health / load condition, NOT a
#     per-operation defect — so it is handled at the SESSION/BATCH layer here,
#     never by retrying individual (often state-mutating) evals.
#   - agent-browser spawns one Chrome per --session under a temp user-data-dir
#     (agent-browser-chrome-<uuid>). `close` does not always reap the Chrome
#     Helper (Renderer) children, and ~/.agent-browser/*.engine session files
#     are never pruned, so both accumulate across loop iterations. That
#     accumulation IS the reproducible problem.
#
# Ownership is recorded while the session daemon still parents its browser.
# Reaping checks both the recorded PID and exact user-data-dir token; it never
# closes another session, kills by process name, or prunes global registrations.
# UI_CLONE_AB_OWNERSHIP_FILE must name this run's private ownership manifest.
ab_record_prefix() {
  local _prefix="$1" _lib_dir _repo_root
  [ -n "${UI_CLONE_AB_OWNERSHIP_FILE:-}" ] || return 2
  [ "${#_prefix}" -ge 3 ] || return 2
  _lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  _repo_root="$(cd "$_lib_dir/../../../.." && pwd)"
  python3 "$_repo_root/scripts/lib/agent_browser_owned.py" record \
    "$UI_CLONE_AB_OWNERSHIP_FILE" "${AGENT_BROWSER_HOME:-$HOME/.agent-browser}" "$_prefix"
}

ab_reap() {
  [ "${UI_CLONE_AB_REAP:-0}" = "1" ] || return 0
  if [ -z "${UI_CLONE_AB_OWNERSHIP_FILE:-}" ]; then
    echo "agent-browser reap: missing run ownership manifest; refusing cleanup" >&2
    return 2
  fi
  local _lib_dir _repo_root
  _lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  _repo_root="$(cd "$_lib_dir/../../../.." && pwd)"
  python3 "$_repo_root/scripts/lib/agent_browser_owned.py" reap "$UI_CLONE_AB_OWNERSHIP_FILE"
}

# _ab_health_verdict <output> — return 0 iff `output` is a document.readyState
# value (loading|interactive|complete, possibly JSON-quoted), non-zero for empty
# output or an error string. Pure string logic, unit-testable without a browser.
_ab_health_verdict() {
  case "$1" in
    *complete*|*interactive*|*loading*) return 0 ;;
    *) return 1 ;;
  esac
}

# ab_health <session> — return 0 iff the daemon answers a read-only
# document.readyState eval for `session`, non-zero otherwise (2 on empty arg).
# This is a DAEMON-responsiveness probe, not a "my page is still loaded" check:
# agent-browser lazily creates a blank session on eval, so a healthy daemon
# always answers (a blank page is "complete"). The failure mode it DOES catch is
# the one that matters — a wedged/overloaded daemon whose CDP read fails or
# hangs (the os error 35 condition) makes the eval error out or time out. Pure
# read: no scroll/click/animation side effects, so its failure can safely drive
# a session reset without corrupting a capture. Bounded so a hang cannot stall.
ab_health() {
  local _session="$1"
  local _timeout="${UI_CLONE_AB_HEALTH_TIMEOUT:-6}"
  [ -n "$_session" ] || return 2

  local _out="" _tmp _lib_dir _repo_root _timeout_runner
  _lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  _repo_root="$(cd "$_lib_dir/../../../.." && pwd)"
  _timeout_runner="$_repo_root/scripts/lib/run_with_timeout.py"
  _tmp="$(mktemp -t ab-health.XXXXXX)"
  if ! python3 "$_timeout_runner" "$_timeout" agent-browser --session "$_session" \
      eval '(() => document.readyState)()' >"$_tmp" 2>/dev/null; then
    rm -f "$_tmp"
    return 1
  fi
  _out="$(cat "$_tmp" 2>/dev/null)"
  rm -f "$_tmp"

  _ab_health_verdict "$_out"
}
