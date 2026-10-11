#!/usr/bin/env bash
# download-chunks.sh — Download ALL JS chunks and produce initial analysis
# Usage: bash scripts/extract/download-chunks.sh <component-dir> <url-list-file>
#   url-list-file: newline URLs, a JSON array, or a browser-encoded JSON array
# Or pipe URLs:
#   echo '["https://...js","https://...js"]' | bash scripts/extract/download-chunks.sh <component-dir> -
#
# Output:
#   <component-dir>/bundles/*.js          — downloaded chunks
#   <component-dir>/bundle-analysis.json  — per-chunk analysis (libraries, selectors, transitions)
#   <component-dir>/bundle-map.json       — skeleton chunk → feature mapping

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$SCRIPT_DIR/../lib/time-ms.sh"

START_TIME=$(ui_clone_now_ms)

DIR="${1:?Usage: download-chunks.sh <component-dir> <url-list-file>}"
INPUT="${2:--}"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

mkdir -p "$DIR/bundles"

ui_clone_download_url() {
  local url="$1"
  local dest="$2"
  UI_CLONE_EXTRACT_SCRIPT_DIR="$SCRIPT_DIR" "${PYTHON_BIN:-python3}" - "$url" "$dest" <<'PY'
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ["UI_CLONE_EXTRACT_SCRIPT_DIR"])
from _resource_mirror import SsrfBlocked, download_url_to_path  # noqa: E402

try:
    download_url_to_path(sys.argv[1], Path(sys.argv[2]), timeout=30.0, max_bytes=10_485_760)
except SsrfBlocked as exc:
    print(f"ssrf-blocked: {exc.reason}", file=sys.stderr)
    raise SystemExit(1)
except Exception as exc:
    print(str(exc), file=sys.stderr)
    raise SystemExit(1)
PY
}

# ─────────────────────────────────────────────
# 1. Parse URL list (JSON array or newline-separated)
# ─────────────────────────────────────────────
NORMALIZED_URLS="$(mktemp)"
FILTERED_URLS="$(mktemp)"
FAILED_URLS="$(mktemp)"
trap 'rm -f -- "$NORMALIZED_URLS" "$FILTERED_URLS" "$FAILED_URLS"' EXIT
if ! "${PYTHON_BIN:-python3}" "$SCRIPT_DIR/parse_chunk_urls.py" "$INPUT" > "$NORMALIZED_URLS"; then
  jq -n '{status:"error",phase:"bundle",data:{files:[],libraries:[]},defects:[],errors:["invalid-url-list"]}'
  exit 2
fi
URL_COUNT=$(wc -l < "$NORMALIZED_URLS" | tr -d ' ')
if [ "$URL_COUNT" -eq 0 ]; then
  jq -n '{status:"error",phase:"bundle",data:{files:[],libraries:[]},defects:[],errors:["empty-url-list"]}'
  exit 2
fi

# Filter out analytics/tracking
FILTERED_COUNT=0
while IFS= read -r url; do
  if [[ "$url" =~ (cloudflare|iubenda|analytics|gtag|gtm|hotjar|facebook|sentry) ]]; then
    continue
  fi
  printf '%s\n' "$url" >> "$FILTERED_URLS"
  FILTERED_COUNT=$((FILTERED_COUNT + 1))
done < "$NORMALIZED_URLS"

echo -e "${GREEN}Found $FILTERED_COUNT JS chunks to download${NC}"
if [ "$FILTERED_COUNT" -eq 0 ]; then
  jq -n '{status:"error",phase:"bundle",data:{files:[],libraries:[]},defects:[],errors:["all-urls-filtered"]}'
  exit 2
fi

# Keep each attempt's input and derived evidence together. Existing bundles may
# belong to another capture, so they cannot contribute to this run's verdict.
mkdir -p "$DIR/bundle-attempts"
ATTEMPT_DIR="$(mktemp -d "$DIR/bundle-attempts/attempt-XXXXXX")"
mkdir -p "$ATTEMPT_DIR/bundles"

# ─────────────────────────────────────────────
# 2. Download all chunks
# ─────────────────────────────────────────────
DOWNLOADED=0
FAILED=0
while IFS= read -r url; do
  BASENAME=$(basename "${url%%[?#]*}")
  FILENAME="$BASENAME"
  # Two different URLs can share a basename (/a/main.js vs /b/main.js). Keep the
  # plain name for the first one; later collisions get a URL-hash prefix so no
  # bundle is silently overwritten. Queries identify distinct resources; the
  # retry suffix also protects against hash collisions and hashed source names.
  if [ -e "$ATTEMPT_DIR/bundles/$FILENAME" ]; then
    _url_hash=$(printf '%s' "${url%%#*}" | shasum 2>/dev/null | cut -c1-8)
    FILENAME="${_url_hash:-dup}-$BASENAME"
    _collision=1
    while [ -e "$ATTEMPT_DIR/bundles/$FILENAME" ]; do
      _collision=$((_collision + 1))
      FILENAME="${_url_hash:-dup}-$_collision-$BASENAME"
    done
  fi
  if ui_clone_download_url "$url" "$ATTEMPT_DIR/bundles/$FILENAME"; then
    SIZE=$(wc -c < "$ATTEMPT_DIR/bundles/$FILENAME" | tr -d ' ')
    if [ "$SIZE" -lt 100 ]; then
      echo -e "${YELLOW}⚠️  $FILENAME — ${SIZE}B (suspiciously small)${NC}"
    else
      echo -e "${GREEN}✅${NC} $FILENAME (${SIZE}B)"
    fi
    DOWNLOADED=$((DOWNLOADED + 1))
  else
    echo -e "${RED}❌${NC} Failed: $FILENAME"
    printf '%s\n' "$url" >> "$FAILED_URLS"
    FAILED=$((FAILED + 1))
  fi
done < "$FILTERED_URLS"

echo ""
echo -e "Downloaded: $DOWNLOADED | Failed: $FAILED"

if [ "$DOWNLOADED" -eq 0 ]; then
  END_TIME=$(ui_clone_now_ms)
  jq -n --arg attempt "$ATTEMPT_DIR" --argjson requested "$FILTERED_COUNT" \
    --argjson failed "$FAILED" --rawfile failed_urls "$FAILED_URLS" \
    --argjson duration "$(( END_TIME - START_TIME ))" \
    '{status:"error",phase:"bundle",data:{files:[],libraries:[],attemptDir:$attempt,requested:$requested,succeeded:0,failed:$failed,failedUrls:($failed_urls | split("\n") | map(select(length > 0))),unavailableArtifacts:["bundle-analysis.json","bundle-map.json","signature-effects-candidates.json","bundle-extraction.json"]},defects:[],errors:["download-failed"],duration_ms:$duration}'
  exit 2
fi

# Count actual retained resources before analysis or canonical promotion. A
# successful request count cannot certify bundles that were lost or overwritten.
SAVED_COUNT=$(find "$ATTEMPT_DIR/bundles" -type f | wc -l | tr -d ' ')
if [ "$SAVED_COUNT" -ne "$DOWNLOADED" ]; then
  END_TIME=$(ui_clone_now_ms)
  jq -n --arg attempt "$ATTEMPT_DIR" --argjson requested "$FILTERED_COUNT" \
    --argjson succeeded "$DOWNLOADED" --argjson saved "$SAVED_COUNT" \
    --argjson failed "$FAILED" --rawfile failed_urls "$FAILED_URLS" \
    --argjson duration "$(( END_TIME - START_TIME ))" \
    '{status:"error",phase:"bundle",data:{files:[],libraries:[],attemptDir:$attempt,requested:$requested,succeeded:$succeeded,saved:$saved,failed:$failed,failedUrls:($failed_urls | split("\n") | map(select(length > 0))),unavailableArtifacts:["bundle-analysis.json","bundle-map.json","signature-effects-candidates.json","bundle-extraction.json"]},defects:[],errors:["bundle-count-mismatch"],duration_ms:$duration}'
  exit 2
fi

# ─────────────────────────────────────────────
# 3. Analyze each chunk for animation libraries + transition selectors
# ─────────────────────────────────────────────
echo ""
echo "═══ Analyzing chunks ═══"

# Animation library patterns
LIBS="gsap|ScrollTrigger|ScrollSmoother|Lenis|locomotive|Flip|SplitText|motion\.|framer-motion|anime\."
# Transition-related patterns
TRANS="clipPath|xPercent|yPercent|autoAlpha|stagger|fromTo|scrollTrigger|\.to\(|\.from\("
ANALYSIS="[]"

for f in "$ATTEMPT_DIR"/bundles/*.js; do
  [ -f "$f" ] || continue
  FNAME=$(basename "$f")
  SIZE=$(wc -c < "$f" | tr -d ' ')

  # Skip tiny files
  [ "$SIZE" -lt 500 ] && continue

  # Detect libraries
  FOUND_LIBS=$(grep -oE "$LIBS" "$f" 2>/dev/null | sort -u | tr '\n' ',' | sed 's/,$//' || true)

  # Detect transition patterns
  FOUND_TRANS=$(grep -oE "$TRANS" "$f" 2>/dev/null | sort -u | tr '\n' ',' | sed 's/,$//' || true)

  # Extract selectors near animation calls (first 20)
  FOUND_SELS=$(grep -oE "\"[.#][a-zA-Z][^\"]*\"[^;]{0,100}(duration|ease|stagger|clipPath|yPercent|opacity)" "$f" 2>/dev/null | head -20 | grep -oE '"[.#][^"]*"' | sort -u | tr '\n' ',' | sed 's/,$//' || true)

  # Sanitization check
  SUSPICIOUS="$(grep -ciE 'eval\(atob|document\.cookie' "$f" 2>/dev/null)" || SUSPICIOUS="0"

  if [ -n "$FOUND_LIBS" ] || [ -n "$FOUND_TRANS" ]; then
    echo -e "${GREEN}📦 $FNAME${NC}"
    [ -n "$FOUND_LIBS" ] && echo "   Libraries: $FOUND_LIBS"
    [ -n "$FOUND_TRANS" ] && echo "   Transitions: $FOUND_TRANS"
    [ -n "$FOUND_SELS" ] && echo "   Selectors: $FOUND_SELS"
    [ "$SUSPICIOUS" -gt 0 ] && echo -e "   ${RED}⚠️  Suspicious patterns: $SUSPICIOUS${NC}"
  fi

  # Build JSON entry
  ENTRY=$(jq -n \
    --arg file "$FNAME" \
    --arg size "$SIZE" \
    --arg libs "$FOUND_LIBS" \
    --arg trans "$FOUND_TRANS" \
    --arg sels "$FOUND_SELS" \
    --arg suspicious "$SUSPICIOUS" \
    '{file: $file, size: ($size | tonumber), libraries: ($libs | split(",") | map(select(. != ""))), transitions: ($trans | split(",") | map(select(. != ""))), selectors: ($sels | split(",") | map(select(. != ""))), suspicious: ($suspicious | tonumber)}')

  ANALYSIS=$(echo "$ANALYSIS" | jq --argjson entry "$ENTRY" '. + [$entry]')
done

echo "$ANALYSIS" | jq '.' > "$ATTEMPT_DIR/bundle-analysis.json"
echo ""
echo -e "${GREEN}✅ Saved bundle-analysis.json${NC}"

# ─────────────────────────────────────────────
# 4. Generate skeleton bundle-map.json
# ─────────────────────────────────────────────
CHUNKS=$(echo "$ANALYSIS" | jq '[.[] | select((.libraries | type == "array" and length > 0) or (.transitions | type == "array" and length > 0)) | {file, contains: (.libraries + .transitions), key_selectors: .selectors}]')

jq -n --argjson chunks "$CHUNKS" '{chunks: $chunks}' > "$ATTEMPT_DIR/bundle-map.json"
echo -e "${GREEN}✅ Saved bundle-map.json (skeleton — review and enrich manually)${NC}"

# Deterministic signature-effect candidates (e.g. per-character scroll-scrub).
# Elevates high-signal scroll effects into a structured artifact that
# generation-plan.sh populates signatureEffects[] from. Best-effort.
SIGNATURE_READY=0
if "${PYTHON_BIN:-python3}" "$(dirname "$0")/_signature_effects.py" "$ATTEMPT_DIR" "$ATTEMPT_DIR/signature-effects-candidates.json" 2>/dev/null \
  && [ -f "$ATTEMPT_DIR/signature-effects-candidates.json" ] \
  && jq -e 'type == "object"' "$ATTEMPT_DIR/signature-effects-candidates.json" >/dev/null 2>&1; then
  SIGNATURE_READY=1
  echo -e "${GREEN}✅ Saved signature-effects-candidates.json${NC}"
fi

# Deterministic bundle-parameter extraction (Lenis/GSAP/Framer scroll-scrub
# tables, etc.). generation-plan.sh reads bundle-extraction.json to surface the
# scrollScrub contract (the scroll-driven background scale/zoom). Produced here
# unconditionally so the artifact always exists when bundles are present — the
# Phase-5d bundle-analyzer subagent (conditional) only enriches on top. Best-effort.
EXTRACTION_READY=0
if "${PYTHON_BIN:-python3}" "$(dirname "$0")/_bundle_extraction.py" "$ATTEMPT_DIR" "$ATTEMPT_DIR/bundle-extraction.json" 2>/dev/null \
  && [ -f "$ATTEMPT_DIR/bundle-extraction.json" ] \
  && jq -e 'type == "object"' "$ATTEMPT_DIR/bundle-extraction.json" >/dev/null 2>&1; then
  EXTRACTION_READY=1
  echo -e "${GREEN}✅ Saved bundle-extraction.json${NC}"
fi

echo "" >&2
echo "Next: Review bundle-map.json and create transition-spec.json" >&2

# ── JSON output ──
if [ "$FAILED" -eq 0 ]; then
  # Archive the old canonical set before publishing. Downstream scanners read
  # bundles/ directly, so a successful rerun must not leave stale files there.
  PREVIOUS_DIR="$(mktemp -d "$DIR/bundle-attempts/previous-XXXXXX")"
  NEW_BUNDLES="$(mktemp -d "$DIR/bundles-next-XXXXXX")"
  cp -R "$ATTEMPT_DIR/bundles/." "$NEW_BUNDLES/"
  mv "$DIR/bundles" "$PREVIOUS_DIR/bundles"
  if ! mv "$NEW_BUNDLES" "$DIR/bundles"; then
    mv "$PREVIOUS_DIR/bundles" "$DIR/bundles"
    exit 2
  fi
  for name in bundle-analysis.json bundle-map.json signature-effects-candidates.json bundle-extraction.json; do
    [ -f "$DIR/$name" ] && mv "$DIR/$name" "$PREVIOUS_DIR/$name"
    if [ "$name" = signature-effects-candidates.json ] && [ "$SIGNATURE_READY" -ne 1 ]; then
      continue
    fi
    if [ "$name" = bundle-extraction.json ] && [ "$EXTRACTION_READY" -ne 1 ]; then
      continue
    fi
    [ -f "$ATTEMPT_DIR/$name" ] && cp "$ATTEMPT_DIR/$name" "$DIR/$name"
  done
fi

END_TIME=$(ui_clone_now_ms)
OUTPUT_BUNDLES_DIR="$ATTEMPT_DIR/bundles"
[ "$FAILED" -eq 0 ] && OUTPUT_BUNDLES_DIR="$DIR/bundles"
FILES_JSON=$(find "$OUTPUT_BUNDLES_DIR" -type f -name "*.js" | sort | "${PYTHON_BIN:-python3}" -c 'import json,sys; print(json.dumps([line.strip() for line in sys.stdin]))')
LIBS_JSON=$(jq '[.[].libraries[]] | unique' "$ATTEMPT_DIR/bundle-analysis.json")
UNAVAILABLE_JSON='[]'
for name in signature-effects-candidates.json bundle-extraction.json; do
  if { [ "$name" = signature-effects-candidates.json ] && [ "$SIGNATURE_READY" -ne 1 ]; } \
    || { [ "$name" = bundle-extraction.json ] && [ "$EXTRACTION_READY" -ne 1 ]; }; then
    UNAVAILABLE_JSON=$(jq -n --argjson prior "$UNAVAILABLE_JSON" --arg name "$name" '$prior + [$name]')
  fi
done
STATUS="pass"
ERRORS_JSON='[]'
EXIT_CODE=0
if [ "$FAILED" -gt 0 ]; then
  STATUS="error"
  ERRORS_JSON='["download-failed"]'
  EXIT_CODE=2
fi
jq -n --arg status "$STATUS" --arg attempt "$ATTEMPT_DIR" \
  --argjson files "$FILES_JSON" --argjson libraries "$LIBS_JSON" \
  --argjson unavailable "$UNAVAILABLE_JSON" \
  --argjson requested "$FILTERED_COUNT" --argjson succeeded "$DOWNLOADED" \
  --argjson failed "$FAILED" --rawfile failed_urls "$FAILED_URLS" \
  --argjson errors "$ERRORS_JSON" --argjson duration "$(( END_TIME - START_TIME ))" \
  '{status:$status,phase:"bundle",data:{files:$files,libraries:$libraries,attemptDir:$attempt,requested:$requested,succeeded:$succeeded,failed:$failed,failedUrls:($failed_urls | split("\n") | map(select(length > 0))),unavailableArtifacts:$unavailable},defects:[],errors:$errors,duration_ms:$duration}'
exit "$EXIT_CODE"
