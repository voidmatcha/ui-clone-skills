#!/usr/bin/env bash
# ui_clone_python <arguments>: run Python for modules that need 3.11.
#
# `python3` on PATH can be older, such as the 3.9 of macOS or the one pyenv
# falls back to. Then use the environment of the hooks. The caller sets
# PYTHONPATH.
ui_clone_python() {
  local home root modern='import sys; raise SystemExit(sys.version_info < (3, 11))'
  if python3 -c "import PIL; $modern" >/dev/null 2>&1; then
    python3 "$@"
    return
  fi
  if ! command -v uv >/dev/null 2>&1; then
    # Some of these modules do not need Pillow.
    if python3 -c "$modern" >/dev/null 2>&1; then
      python3 "$@"
      return
    fi
    echo "ERROR: this check needs Python 3.11 or later, or uv. Found: $(python3 -V 2>&1 || true)" >&2
    return 2
  fi
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)" || return 2
  home=~ # Also known when HOME is not set.
  UV_PROJECT_ENVIRONMENT="${UI_CLONE_HOOK_VENV:-${XDG_CACHE_HOME:-$home/.cache}/ui-clone-skills/hook-venv}" \
    uv run --project "$root" --no-dev --frozen python "$@"
}
