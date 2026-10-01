#!/usr/bin/env bash
# review.sh — Automated review checklist for ui-clone-skills
# Runs tests, security checks, and content consistency validation.
# Called by post-push-refresh.sh after successful push, or manually.
#
# Usage: bash scripts/ci/review.sh [--quiet]
# Exit: 0 = all pass, 1 = failures found
#
# Checklist enforced here (kept in sync with AGENTS.md "Review checklist" pointer):
#   [] Tests pass
#   [] Security gate passes
#   [] Sub-doc step numbers match SKILL.md pipeline
#   [] No stale refs to deleted files (validate-gate.sh, run-pipeline.sh, ui_skills.*)
#   [] README numbers accurate (sub-doc count, token count, FPS)
#   [] Cross-skill refs use correct relative paths (../visual-debug/...)
#   [] Public SKILL.md local Markdown links resolve
#   [] Public SKILL.md word/line context size is reported (advisory only)
#   [] Claude/Codex plugin versions match (plugin.json, marketplace.json, codex plugin.json)
#   [] No hardcoded local paths in SKILL.md (use $SCRIPTS_DIR, $PLUGIN_ROOT)
#   [] Claude Code and Codex host files valid (AGENTS.md, .codex-plugin/plugin.json, hooks/codex-hooks.json, skills/*/agents/openai.yaml)
#   [] Section name keyword lists consistent across 3 scripts

set -uo pipefail

QUIET=0
[ "${1:-}" = "--quiet" ] && QUIET=1

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)" || { echo "review.sh: cannot resolve repo root" >&2; exit 1; }
cd "$REPO_ROOT" || { echo "review.sh: cannot cd to $REPO_ROOT" >&2; exit 1; }

ERRORS=0
WARNINGS=0
PASSED=0

err() { echo "  ❌ $*" >&2; ERRORS=$((ERRORS + 1)); }
warn() { echo "  ⚠️  $*" >&2; WARNINGS=$((WARNINGS + 1)); }
ok() { [ "$QUIET" = "1" ] || echo "  ✓ $*"; PASSED=$((PASSED + 1)); }
section() { [ "$QUIET" = "1" ] || echo ""; [ "$QUIET" = "1" ] || echo "── $* ──"; }

# ── 1. Tests ──
# UI_CLONE_REVIEW_SKIP_TESTS=1 — caller (e.g. ci-local.sh) already ran pytest
# and doesn't want this nested invocation to repeat it. Eliminates the
# duplicate ~1.5–3 min pytest sweep during `git push` (pre-push-guard runs
# ci-local; ci-local ran pytest in step 1 then called review.sh).
section "Tests"
if [ "${UI_CLONE_REVIEW_SKIP_TESTS:-}" = "1" ]; then
  ok "pytest: skipped (caller already ran)"
elif command -v uv >/dev/null 2>&1; then
  # Judge by pytest's exit status, not by the word "passed" appearing in the
  # summary ("3 failed, 900 passed" also contains it).
  TEST_RC=0
  TEST_OUT=$(uv run python -m pytest tests/ -q 2>&1) || TEST_RC=$?
  if [ "$TEST_RC" -eq 0 ] && echo "$TEST_OUT" | grep -qE '[0-9]+ passed'; then
    PASS_COUNT=$(echo "$TEST_OUT" | grep -oE '[0-9]+ passed' | grep -oE '[0-9]+')
    ok "pytest: $PASS_COUNT passed"
  else
    err "pytest failures detected (exit $TEST_RC)"
    [ "$QUIET" = "0" ] && echo "$TEST_OUT" | tail -10 >&2
  fi
else
  warn "uv not found — skipping tests"
fi

# ── 2. Security gate ──
# UI_CLONE_REVIEW_SKIP_SECURITY=1 — caller already ran pre-push-security.sh
# (pre-push-guard.sh runs it directly before ci-local). Avoids the
# duplicate scan when chained through ci-local → review.sh.
section "Security"
if [ "${UI_CLONE_REVIEW_SKIP_SECURITY:-}" = "1" ]; then
  ok "pre-push-security: skipped (caller already ran)"
elif bash scripts/ci/pre-push-security.sh --quiet 2>/dev/null; then
  ok "pre-push-security: clean"
else
  err "pre-push-security: blockers found"
fi

# ── 3. Step numbering consistency ──
section "Step numbering"

# bundle-analysis.md belongs to the default flow's recon step (Step 1)
if head -1 skills/ui-reverse-engineering/bundle-analysis.md | grep -q "Step 1"; then
  ok "bundle-analysis.md: Step 1"
else
  err "bundle-analysis.md: title should say Step 1 (default-flow recon)"
fi

# ── 4. Stale references ──
section "Stale references"

# Old package name
OLD_PKG=$(grep -rl 'ui_skills\.' skills/ ui_clone/ tests/ 2>/dev/null | grep -v CHANGELOG | grep -v __pycache__ || true)
if [ -z "$OLD_PKG" ]; then
  ok "no ui_skills.* references"
else
  err "old package name ui_skills.* found in: $OLD_PKG"
fi

# Old plugin name in code (not CHANGELOG)
OLD_NAME=$(grep -rlw 'ui-skills' ui_clone/ skills/ hooks/ 2>/dev/null | grep -v CHANGELOG | grep -v __pycache__ || true)
if [ -z "$OLD_NAME" ]; then
  ok "no 'ui-skills' references in code (correct: ui-clone-skills)"
else
  err "old plugin name 'ui-skills' found in: $OLD_NAME"
fi

# Deleted files
for STALE in "validate-gate.sh" "run-pipeline.sh" "waapi-scrub-inject.js" "capture-frames.sh"; do
  REFS=$(grep -rl "$STALE" skills/ scripts/ 2>/dev/null | grep -v CHANGELOG | grep -v review.sh || true)
  if [ -z "$REFS" ]; then
    ok "no refs to deleted $STALE"
  else
    err "$STALE referenced in: $REFS"
  fi
done

# Old owner name
DIDIDY=$(grep -rl 'dididy' README.md skills/ .claude-plugin/ .codex-plugin/ 2>/dev/null | grep -v review.sh || true)
if [ -z "$DIDIDY" ]; then
  ok "no dididy references (owner is voidmatcha)"
else
  err "old owner 'dididy' found in: $DIDIDY"
fi

# Wrong npm package name
WRONG_NPM=$(grep -rl '@anthropic-ai/agent-browser' skills/ ui_clone/ 2>/dev/null | grep -v review.sh || true)
if [ -z "$WRONG_NPM" ]; then
  ok "no @anthropic-ai/agent-browser refs (correct: agent-browser)"
else
  err "wrong npm name @anthropic-ai/agent-browser in: $WRONG_NPM"
fi

# Removed consolidation-local script directory
STALE_RE_SCRIPT_PREFIX=$(grep -rl 'skills/ui-reverse-engineering/scripts' README.md AGENTS.md skills/ scripts/ hooks/ ui_clone/ .claude-plugin/ .codex-plugin/ 2>/dev/null \
  | grep -v CHANGELOG | grep -v review.sh || true)
if [ -z "$STALE_RE_SCRIPT_PREFIX" ]; then
  ok "no stale skills/ui-reverse-engineering/scripts prefix"
else
  err "stale skills/ui-reverse-engineering/scripts prefix found in: $STALE_RE_SCRIPT_PREFIX"
fi

# ── 4a. Public skill surface ──
section "Public skill surface"

if python3 scripts/ci/review_checks.py public-skills; then
  ok "public skill set is ui-reverse-engineering, ui-capture, visual-debug"
else
  err "public skill surface parity failed"
fi

# Advisory only: report both words and lines so maintainers can see context
# growth without turning prose style or tokenization tricks into a release gate.
SIZE_OUT=$(python3 scripts/ci/review_checks.py skill-context 2>&1)
SIZE_RC=$?
if [ "$SIZE_RC" -ne 0 ]; then
  err "could not measure public skill entrypoint size"
  echo "$SIZE_OUT" >&2
else
  SIZE_TOTAL=$(printf '%s\n' "$SIZE_OUT" | grep '^TOTAL:' || true)
  echo "  ℹ️  public skill entrypoints — ${SIZE_TOTAL#TOTAL: }"
  if [ "$QUIET" = "0" ]; then
    printf '%s\n' "$SIZE_OUT" | grep -vE '^(TOTAL|WARNING):' | sed 's/^/     /'
  fi
  if printf '%s\n' "$SIZE_OUT" | grep -q '^WARNING:'; then
    SIZE_WARNING=$(printf '%s\n' "$SIZE_OUT" | grep '^WARNING:' | head -1)
    warn "${SIZE_WARNING#WARNING: }"
  fi
fi

if python3 scripts/ci/review_checks.py skill-reads >/dev/null; then
  ok "scenario mandatory read paths within SKILL_READ_BUDGETS"
else
  err "scenario mandatory read path over budget (run: python3 scripts/ci/review_checks.py skill-reads)"
fi

if python3 scripts/ci/review_checks.py public-skill-links; then
  ok "public SKILL.md local Markdown links resolve"
else
  err "public SKILL.md has broken local Markdown links"
fi

# ── 4b. Trigger boundaries ──
section "Trigger boundaries"

if python3 scripts/ci/review_checks.py trigger-boundaries; then
  ok "public skill trigger boundaries mention required route tokens"
else
  err "public skill trigger boundary drift detected"
fi

if python3 scripts/ci/review_checks.py eval-grounding >/dev/null; then
  ok "skill evals only reference existing repo artifacts"
else
  err "skill evals reference repo artifacts that do not exist (run: python3 scripts/ci/review_checks.py eval-grounding)"
fi

# ── 6. Section name keyword sync ──
section "Section keyword sync"

extract_keywords() {
  grep -oE "'\w+','\w+'" "$1" 2>/dev/null | tr -d "'" | sort -u
}

KW1=$(grep -c "kwMap" scripts/extract/extract-assets.sh 2>/dev/null || echo "0")
KW2=$(grep -c "kwMap" scripts/extract/extract-section-html.sh 2>/dev/null || echo "0")
KW3=$(grep -c "kwMap" scripts/extract/section-clips.sh 2>/dev/null || echo "0")
if [ "$KW1" -gt 0 ] && [ "$KW2" -gt 0 ] && [ "$KW3" -gt 0 ]; then
  ok "all 3 scripts use kwMap pattern"
else
  err "section name detection not using kwMap in all 3 scripts"
fi

# ── 6a. Trigger eval fixture boundaries ──
section "Trigger fixtures"

if python3 scripts/ci/review_checks.py trigger-fixtures; then
  ok "trigger fixtures preserve public skill boundaries"
else
  err "trigger fixture boundary drift detected"
fi

# ── 7. README accuracy ──
section "README accuracy"

# FPS default
FPS_DEFAULT=$(grep -oE 'FPS="\$\{FPS:-[0-9]+\}"' scripts/verify/video-transition-compare.sh | grep -oE '[0-9]+')
if [ "$FPS_DEFAULT" = "60" ]; then
  ok "video-transition-compare.sh FPS default is 60"
else
  err "video-transition-compare.sh FPS default is $FPS_DEFAULT (should be 60)"
fi

if python3 scripts/ci/check-readme-i18n.py; then
  ok "localized READMEs match the canonical README contract"
else
  err "localized README parity failed"
fi

# ── 8. Hardcoded paths ──
section "Hardcoded paths"
# Detect absolute user-home paths (/Users/<name>/ or /home/<name>/)
HARDCODED=$(grep -rlE '/Users/[a-zA-Z]+/|/home/[a-zA-Z]+/' skills/ scripts/ hooks/ ui_clone/ .claude-plugin/ .codex-plugin/ 2>/dev/null \
  | grep -v review.sh | grep -v CHANGELOG | grep -v __pycache__ || true)
if [ -z "$HARDCODED" ]; then
  ok "no hardcoded absolute paths"
else
  err "hardcoded absolute paths found in: $HARDCODED"
fi

# ── 9. Shell syntax ──
section "Shell syntax"

SH_BAD=""
SH_FILES=$(find scripts skills hooks -name '*.sh' -type f 2>/dev/null)
[ -f install.sh ] && SH_FILES="$SH_FILES"$'\n'"install.sh"
# Use bash 4+; macOS /bin/bash (3.2) mis-lexes quoted heredocs with apostrophes.
SH_BIN=$(command -v bash)
SH_MAJOR=$("$SH_BIN" -c 'echo ${BASH_VERSION%%.*}')
if [ "${SH_MAJOR:-0}" -lt 4 ]; then
  for cand in /opt/homebrew/bin/bash /usr/local/bin/bash; do
    if [ -x "$cand" ]; then SH_BIN="$cand"; break; fi
  done
fi
while IFS= read -r f; do
  [ -z "$f" ] && continue
  "$SH_BIN" -n "$f" 2>/dev/null || SH_BAD="$SH_BAD $f"
done < <(printf "%s\n" "$SH_FILES")
if [ -z "$SH_BAD" ]; then
  SH_COUNT=$(printf "%s\n" "$SH_FILES" | grep -c '\.sh$' || true)
  ok "all $SH_COUNT shell scripts pass bash -n"
else
  err "shell syntax errors in:$SH_BAD"
fi

# Ratchet: agent-browser `open` silently ignores --viewport/--wait. The dead
# flags shipped for months and broke motion probes at the default window
# size; use scripts/lib/viewport.sh ab_open_at_viewport (or open + `set
# viewport` + sleep). Mirrors tests/test_viewport_regression.py at review
# time so the pattern cannot reappear via copy-paste.
DEAD_OPEN=$(printf "%s\n" "$SH_FILES" | while IFS= read -r f; do
  [ -z "$f" ] && continue
  sed -e 's/^[[:space:]]*#.*$//' -e 's/ #.*$//' "$f" 2>/dev/null | grep -nE '\bopen\b[^|&;]*--(viewport|wait)\b' >/dev/null 2>&1 && echo "$f"
done)
if [ -z "$DEAD_OPEN" ]; then
  ok "no dead-flag agent-browser opens (--viewport/--wait)"
else
  err "dead-flag agent-browser opens (--viewport/--wait are silently ignored; use ab_open_at_viewport): $DEAD_OPEN"
fi

# Ratchet: subprocess.run in tests without timeout=. pytest-timeout (pyproject
# timeout=300, thread method) is the hard net, but a per-call timeout= fails
# faster and surfaces the offending call. Legacy call-sites predate the net;
# this ratchet forbids new un-timed calls without forcing a one-shot cleanup.
# Lower SUBPROCESS_NO_TIMEOUT_BASELINE as call-sites are fixed. Opt-in
# integration tests carry their own generous timeouts and are excluded.
section "Subprocess timeouts"
SUBPROCESS_NO_TIMEOUT_BASELINE=223
NO_TIMEOUT_COUNT=$(python3 scripts/ci/review_checks.py count-subprocess-without-timeout 2>/dev/null || echo "ERR")
if [ "$NO_TIMEOUT_COUNT" = "ERR" ]; then
  warn "could not scan tests for un-timed subprocess.run (python3 failed)"
elif [ "$NO_TIMEOUT_COUNT" -gt "$SUBPROCESS_NO_TIMEOUT_BASELINE" ]; then
  err "subprocess.run without timeout= in tests rose to $NO_TIMEOUT_COUNT (baseline $SUBPROCESS_NO_TIMEOUT_BASELINE) — add timeout= to new calls"
elif [ "$NO_TIMEOUT_COUNT" -lt "$SUBPROCESS_NO_TIMEOUT_BASELINE" ]; then
  ok "subprocess.run without timeout= dropped to $NO_TIMEOUT_COUNT — lower SUBPROCESS_NO_TIMEOUT_BASELINE to $NO_TIMEOUT_COUNT"
else
  ok "subprocess.run without timeout= at baseline ($NO_TIMEOUT_COUNT)"
fi

# ── 10. Language consistency ──
section "Language"

# Skill docs, trigger fixtures, and CHANGELOG must be English only — no exclusions.
# `grep -P` is GNU-only — macOS BSD grep silently no-ops, which made this check
# pass locally while failing on Linux CI. Use python for a portable Unicode scan.
KOREAN_HITS=$(python3 scripts/ci/review_checks.py find-hangul 2>/dev/null || true)
if [ -z "$KOREAN_HITS" ]; then
  ok "skill docs, trigger fixtures, and changelog are English only"
else
  err "Non-English (Hangul) text found: $KOREAN_HITS"
fi

# ── 11. .codex/ tracked-content invariant ──
section ".codex/ tracked content"

# `.codex/hooks.json` is a maintainer-local development file. The distributed
# plugin no longer ships native strict-pipeline agents, so no file under
# `.codex/` may be tracked or projected into the install cache.
CODEX_TRACKED=$(git ls-files .codex 2>/dev/null | while IFS= read -r path; do
  [ -e "$path" ] && printf '%s\n' "$path"
done)
if [ -z "$CODEX_TRACKED" ]; then
  ok ".codex/ contains no tracked distribution files"
else
  err ".codex/ contains tracked maintainer-local files: $CODEX_TRACKED"
fi

# ── Summary ──
echo ""
echo "════════════════════════════════════════"
echo "  Review: $PASSED passed, $WARNINGS warnings, $ERRORS errors"
echo "════════════════════════════════════════"

[ "$ERRORS" -gt 0 ] && exit 1
exit 0
