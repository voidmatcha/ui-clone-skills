#!/usr/bin/env bash
# bundle-grep.sh — ref-source grep across bundles + html + css subdirectories.
#
# Why this exists:
#   When a post-implement / transition-compare gate fails and the agent's
#   fix iterations stall, the next-action goal-card now points the agent at
#   this helper instead of leaving them to invent a fix. The helper greps
#   the ref's actual source (downloaded bundles, captured HTML/CSS) for the
#   relevant selector or animation hook so the agent can ground its fix in
#   the ref instead of guessing.
#
# Usage:
#   bundle-grep.sh <ref-dir> <pattern> [--limit 20] [--context 120]
#
# Output: stdout lists bounded literal matches as `file:line:column:snippet`.
# Counts and truncation status go to stderr. Empty stdout means
# the pattern is not present in the captured ref artifacts (which is itself
# a signal — maybe the ref imports the pattern from a chunk we missed at
# capture time, or the pattern is wrong).
#
# Exit:
#   0 — search completed (matches may be 0; an empty result is not an error)
#   2 — usage error
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -ge 2 ]]; then
  REF_DIR="$1"
  PATTERN="$2"
  shift 2
  exec python3 "$SCRIPT_DIR/bundle_grep.py" "$@" -- "$REF_DIR" "$PATTERN"
fi
exec python3 "$SCRIPT_DIR/bundle_grep.py" "$@"
