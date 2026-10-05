#!/usr/bin/env bash
# transition-frames-clean.sh — opt-in cleanup of recomputable delta frame PNGs.
#
# Usage: transition-frames-clean.sh --root <root> [--dry-run|--apply] <transitions-dir>
#
# Deletes only PNGs inside <name>-delta-frames and <name>-delta-timing-frames
# directories whose sibling <name>-frames source directory exists and holds at
# least one file. Source frame sets, .first-change/.last-change markers, and all
# JSON/log/verdict files are never touched. Default is --dry-run.
# <transitions-dir> must resolve inside --root.
#
# Exit: 0 ok, 2 usage/path error

set -euo pipefail

ROOT=""
APPLY=0
TARGET=""
while [ $# -gt 0 ]; do
  case "$1" in
    --root) ROOT="${2:?--root needs a path}"; shift 2 ;;
    --apply) APPLY=1; shift ;;
    --dry-run) APPLY=0; shift ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) TARGET="$1"; shift ;;
  esac
done
[ -n "$ROOT" ] && [ -n "$TARGET" ] || {
  echo "Usage: transition-frames-clean.sh --root <root> [--dry-run|--apply] <transitions-dir>" >&2
  exit 2
}
[ -d "$ROOT" ] || { echo "root not found: $ROOT" >&2; exit 2; }
[ -d "$TARGET" ] || { echo "transitions dir not found: $TARGET" >&2; exit 2; }
ROOT_REAL="$(cd -P -- "$ROOT" && pwd)"
TARGET_REAL="$(cd -P -- "$TARGET" && pwd)"
case "$TARGET_REAL/" in
  "$ROOT_REAL"/*) ;;
  *) echo "refusing: $TARGET_REAL is outside root $ROOT_REAL" >&2; exit 2 ;;
esac

freed=0
count=0
while IFS= read -r -d '' dir; do
  base="$(basename "$dir")"
  case "$base" in
    *-delta-timing-frames) prefix="${base%-delta-timing-frames}" ;;
    *) prefix="${base%-delta-frames}" ;;
  esac
  src="$(dirname "$dir")/${prefix}-frames"
  [ -d "$src" ] && [ ! -L "$src" ] || continue
  [ -n "$(find "$src" -mindepth 1 -maxdepth 1 -print -quit)" ] || continue
  while IFS= read -r -d '' png; do
    size="$(wc -c < "$png" | tr -d ' ')"
    freed=$((freed + size))
    count=$((count + 1))
    [ "$APPLY" -eq 1 ] && rm -f -- "$png"
  done < <(find "$dir" -maxdepth 1 -type f -name '*.png' -print0)
done < <(find "$TARGET_REAL" -type d \( -name '*-delta-frames' -o -name '*-delta-timing-frames' \) -print0)

mode="dry-run (nothing deleted; pass --apply)"
[ "$APPLY" -eq 1 ] && mode="applied"
echo "transition-frames-clean: $mode — $count PNG(s), $freed bytes reclaimable (deleted only with --apply)"
