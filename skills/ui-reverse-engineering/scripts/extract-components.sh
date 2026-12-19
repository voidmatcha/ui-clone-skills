#!/usr/bin/env bash
# Extract settled reference DOM into deterministic per-section React components.
#
# Usage:
#   extract-components.sh <url> <component> <session> <impl-dir> \
#     [--ref-root tmp/ref] [--selector body]

set -euo pipefail

URL="${1:?usage: extract-components.sh <url> <component> <session> <impl-dir> [--ref-root dir] [--selector css]}"
COMPONENT="${2:?}"
SESSION="${3:?}"
IMPL_DIR="${4:?}"
shift 4

REF_ROOT="tmp/ref"
SELECTOR="body"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --ref-root) REF_ROOT="${2:?--ref-root requires a directory}"; shift 2 ;;
    --selector) SELECTOR="${2:?--selector requires CSS}"; shift 2 ;;
    *) echo "extract-components: unexpected argument: $1" >&2; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
VD="$PROJECT_ROOT/skills/visual-debug/scripts"
ASSET_METADATA="$PROJECT_ROOT/scripts/extract/extract-asset-metadata.sh"
REF_DIR="$REF_ROOT/$COMPONENT"

[ -d "$REF_DIR" ] || {
  echo "extract-components: recon directory not found: $REF_DIR" >&2
  exit 2
}
[ -d "$IMPL_DIR" ] || {
  echo "extract-components: implementation directory not found: $IMPL_DIR" >&2
  exit 2
}
command -v agent-browser >/dev/null 2>&1 || {
  echo "extract-components: agent-browser not found" >&2
  exit 2
}
if [ -z "${PYTHON_BIN:-}" ]; then
  if [ -x "$PROJECT_ROOT/.venv/bin/python" ]; then
    PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python)"
  else
    PYTHON_BIN="$(command -v python3)"
  fi
fi
export PYTHON_BIN
BASH_BIN="${UI_CLONE_BASH_BIN:-$(PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" -c 'from ui_clone.shell import bash_bin; print(bash_bin())')}"

cleanup() {
  agent-browser --session "$SESSION" close >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

agent-browser --session "$SESSION" open "$URL" >/dev/null
agent-browser --session "$SESSION" set viewport 1440 900 >/dev/null
agent-browser --session "$SESSION" reload >/dev/null
PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - "$SESSION" "$REF_DIR" <<'PY'
import math
import os
import sys
import time
from pathlib import Path

from ui_clone.fast import qa

session, ref_dir = sys.argv[1], Path(sys.argv[2])
settle_seconds = float(os.environ.get("UI_CLONE_COMPONENT_SETTLE_SECONDS", "2"))
if not math.isfinite(settle_seconds) or not 0 <= settle_seconds <= 15:
    raise SystemExit("extract-components: scroll settle seconds must be between 0 and 15")
intro_ms = qa.resolve_intro_settle_ms(qa.load_recon(ref_dir))
if not qa.wait_intro_settle(session, ref_dir / "_component-settle", intro_ms):
    raise SystemExit("extract-components: intro did not settle; refusing to capture transient DOM")

# These helpers share scroll_driver's native, element, Lenis and Locomotive
# selection. Native window.scrollTo alone cannot settle virtual scrollers.
height = qa._doc_height(session)
if not math.isfinite(height) or height <= 0:
    raise SystemExit("extract-components: could not measure the active scroll driver")
for offset in (max(0, height - qa.DEFAULT_VIEWPORT_HEIGHT), 0):
    qa._scroll_to(session, offset)
    time.sleep(settle_seconds)
    position = qa._unwrap_eval_json(qa._eval_text(session, qa.scroll_driver.position_script()))
    if (
        isinstance(position, bool) or not isinstance(position, (int, float))
        or not math.isfinite(position) or abs(position - offset) > 2
    ):
        raise SystemExit(f"extract-components: scroll driver did not reach {offset}; refusing transient DOM")
PY

# Capture authored stylesheets before scaffold generation. The transpiler uses
# ref/css as proof that responsive and stateful properties are owned by the
# original cascade; without it, computed 1440px values stay baked inline and
# every mobile/band repair has to rediscover the same fact manually.
[ -f "$ASSET_METADATA" ] || {
  echo "extract-components: asset metadata producer not found: $ASSET_METADATA" >&2
  exit 2
}
"$BASH_BIN" "$ASSET_METADATA" "$SESSION" "$REF_DIR" "$URL" >/dev/null

"$BASH_BIN" "$VD/extract-dom.sh" "$REF_DIR" "$SESSION" "$SELECTOR"
"$BASH_BIN" "$VD/extract-section-map.sh" "$REF_DIR" "$SESSION"
"$BASH_BIN" "$VD/extract-styles.sh" "$REF_DIR"
"$BASH_BIN" "$VD/dom-scaffold.sh" "$REF_DIR"
"$BASH_BIN" "$VD/scaffold-to-jsx.sh" "$REF_DIR" "$IMPL_DIR"

echo "extract-components: wrote deterministic section components to $IMPL_DIR/src/components"
