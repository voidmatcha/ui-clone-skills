#!/usr/bin/env bash
# Lightweight host adapter for the default clone-flow hooks.
# Usage: bash hooks/shim.sh <python.module.name> [args...]
# Must remain compatible with macOS Bash 3.2.

_payload="$(cat 2>/dev/null || true)"
_module="${1:-}"

# Avoid starting Python for unrelated work. The first fast recon command must
# pass before tmp/ref exists; after that the project-local ref directory is the
# activation signal. DevTools checks additionally require an agent-browser
# session in the command payload.
_root="${CLAUDE_PROJECT_DIR:-}"
if [[ -z "$_root" || ! -d "$_root" ]]; then
  _root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
fi
[[ -n "$_root" ]] || _root="$PWD"

case "$_module" in
  ui_clone.hooks.pre_bash)
    case "$_payload" in
      *ui_clone.fast*|*bin/ui-clone*|*ui-clone-cli*|*"ui-clone "*) ;;
      *) [[ -d "$_root/tmp/ref" ]] || exit 0 ;;
    esac
    ;;
  ui_clone.hooks.default_done)
    [[ -d "$_root/tmp/ref" ]] || exit 0
    ;;
  ui_clone.hooks.devtools_errors)
    [[ -d "$_root/tmp/ref" && "$_payload" == *"--session"* ]] || exit 0
    ;;
  *)
    exit 0
    ;;
esac

if ! command -v uv >/dev/null 2>&1; then
  # shellcheck disable=SC2016
  echo 'ui-clone-skills: uv not found. Install: uv_tmp=$(mktemp) && curl -LsSf -o "$uv_tmp" https://astral.sh/uv/install.sh && sh "$uv_tmp" && rm -f "$uv_tmp"' >&2
  exit 0
fi

script_path="${BASH_SOURCE[0]:-$0}"
if command -v realpath >/dev/null 2>&1; then
  script_path="$(realpath "$script_path" 2>/dev/null || printf '%s' "$script_path")"
fi
project_root="$(cd "$(dirname "$script_path")/.." && pwd)"
UV_PROJECT_ENVIRONMENT="${UI_CLONE_HOOK_VENV:-${XDG_CACHE_HOME:-$HOME/.cache}/ui-clone-skills/hook-venv}"
export UV_PROJECT_ENVIRONMENT

# The project itself is intentionally absent from the shared venv; PYTHONPATH
# pins imports to the plugin copy that owns this shim. Hook failures stay
# fail-open at the adapter boundary; blocking outcomes are JSON on stdout.
if [[ -n "$_payload" ]]; then
  PYTHONSAFEPATH=1 PYTHONPATH="$project_root" \
    uv run --project "$project_root" --no-dev --frozen python -m "$@" <<< "$_payload" || true
  exit 0
fi
PYTHONSAFEPATH=1 PYTHONPATH="$project_root" \
  uv run --project "$project_root" --no-dev --frozen python -m "$@" || true
exit 0
