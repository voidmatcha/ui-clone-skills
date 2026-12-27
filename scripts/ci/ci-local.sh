#!/usr/bin/env bash
# ci-local.sh — Mirror of .github/workflows/ci.yml `test` job for local pre-push runs.
# Runs every check that GitHub Actions runs, in the same order, with the same commands.
#
# Why: local push hooks were missing mypy/ruff/pytest, so type errors and lint failures
# only surfaced on GitHub. This is the single source of truth — if you change CI,
# change this; if you change this, change CI.
#
# Usage: bash scripts/ci/ci-local.sh [--quiet|--motion|--integration]
# Exit:  0 = all pass, non-zero = first failing step
# Bypass (emergency only): UI_RE_SKIP_CI_LOCAL=1

set -uo pipefail

QUIET=0
[ "${1:-}" = "--quiet" ] && QUIET=1

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)" || { echo "ci-local.sh: cannot resolve repo root" >&2; exit 1; }
cd "$REPO_ROOT" || { echo "ci-local.sh: cannot cd to $REPO_ROOT" >&2; exit 1; }

# ci-local owns the pytest invocation in step 1 below. Any nested review.sh
# call (step 5 directly, step 6 transitively via test-parity.sh → review.sh)
# would re-run the same pytest sweep. Export the SKIP flag globally so every
# review.sh in this process tree honors it. ci-local's own step 1 pytest is
# unaffected — the flag only gates review.sh's pytest section.
export UI_CLONE_REVIEW_SKIP_TESTS=1

if [ "${UI_RE_SKIP_CI_LOCAL:-}" = "1" ]; then
  echo "⚠️  ci-local skipped via UI_RE_SKIP_CI_LOCAL=1" >&2
  exit 0
fi

step() { [ "$QUIET" = "1" ] || echo "── $* ──"; }
fail() { echo "❌ ci-local: $1 FAILED" >&2; exit 1; }
run_quiet() {
  local label="$1"
  local log_path
  local status
  shift

  log_path=$(mktemp "${TMPDIR:-/tmp}/ui-clone-ci-${label}.XXXXXX") \
    || fail "$label (cannot create failure log)"
  "$@" >"$log_path" 2>&1
  status=$?
  if [ "$status" -eq 0 ]; then
    rm -f "$log_path"
    return 0
  fi

  cat "$log_path" >&2
  rm -f "$log_path"
  fail "$label"
}

# Resolve a bash 4+ binary and put it FIRST on PATH before anything runs.
# macOS ships bash 3.2 as /bin/bash, which cannot parse a heredoc nested inside
# `$(...)` command substitution (a 3.2 limitation). Tests that shell out via
# subprocess.run(["bash", <script>, ...]) would otherwise pick up that 3.2 and
# false-fail on valid scripts. Project policy is bash 4+ minimum (enforced in
# the shell-syntax step below); pin it for the whole run so pytest subprocesses
# inherit it. On Linux CI `bash` is already 4+, so this is a no-op there.
BASH_BIN=$(command -v bash)
if [ "$("$BASH_BIN" -c 'echo ${BASH_VERSION%%.*}')" -lt 4 ] 2>/dev/null; then
  for cand in /opt/homebrew/bin/bash /usr/local/bin/bash; do
    if [ -x "$cand" ]; then BASH_BIN="$cand"; break; fi
  done
fi
# Always prepend (not "add if absent") so bash 4+ wins even when its dir is
# already on PATH but sits behind /bin (where macOS's 3.2 lives).
PATH="$(dirname "$BASH_BIN"):$PATH"; export PATH

# Bash 5.1+ changed large heredocs from tempfile-backed input to pipes. The
# suite exercises legacy internal check scripts directly, outside the
# dispatcher that normally contains this compatibility setting. Scope the
# Bash 5.0 behavior to pytest's child process tree only: do not change later
# CI shell/review semantics, and honor an explicitly inherited BASH_COMPAT.
# Bash before 4.4 treats an empty array as unbound under set -u. Expand
# the optional prefix only when it contains an argument.
PYTEST_ENV=()
read -r PYTEST_BASH_MAJOR PYTEST_BASH_MINOR < <(
  "$BASH_BIN" -c 'printf "%s %s\n" "${BASH_VERSINFO[0]}" "${BASH_VERSINFO[1]}"'
)
if [ -z "${BASH_COMPAT:-}" ] \
   && { [ "${PYTEST_BASH_MAJOR:-0}" -gt 5 ] \
        || { [ "${PYTEST_BASH_MAJOR:-0}" -eq 5 ] && [ "${PYTEST_BASH_MINOR:-0}" -ge 1 ]; }; }; then
  PYTEST_ENV=(env "BASH_COMPAT=${UI_CLONE_TEST_BASH_COMPAT:-5.0}")
fi

# Run timing-sensitive Chromium fixtures without xdist peers. The Actions
# integration job installs npm dependencies and requires this lane explicitly.
MOTION_TESTS=(
  tests/test_timed_viewport.py tests/test_input_wheel.py tests/test_interaction_probe.py
  tests/test_scroll_settle_browser.py tests/test_native_reveal.py tests/test_state_check_browser.py
  tests/test_scene_trace.py::test_native_browser_matrix_pairing_and_draw_noninterference
  tests/test_paint_owner_browser.py tests/test_reveal_split_words.py::test_probe_marks_div_words_but_not_stacked_labels tests/test_adjacent_text.py tests/test_input_clock.py tests/test_hero_gpu.py
  tests/test_load_lifecycle_browser.py tests/test_keyframe_browser.py
  tests/test_motion_omission_controls.py tests/test_scene_order_capture.py
  tests/test_observe_state_events.py::test_drag_baseline_release_settle_and_uncertain_controls
  tests/test_canvas2d_rebuild.py::test_live_vector_text_layer_and_image_rebuild
  tests/test_canvas2d_rebuild.py::test_gradient_snapshots_transforms_and_native_validation
  tests/test_canvas2d_rebuild.py::test_fractional_clear_and_grain_controls
  tests/test_clock_face.py::test_live_digits_rollover_and_cleanup
  tests/test_captured_layout.py::test_nonvisual_slots_prevent_empty_and_sibling_regressions
  tests/test_captured_layout.py::test_round_trip_captured_block_in_paragraph
  tests/test_event_timing.py::test_browser_probe_keeps_native_repeats_and_trusted_input
  tests/test_event_timing.py::test_browser_producer_distinguishes_instant_easing_and_return
  tests/test_event_timing.py::test_browser_css_event_filters_preserve_other_starts_and_repeated_ambiguity
  tests/test_event_timing.py::test_css_event_filter_cli_records_only_selected_start
  tests/test_gpu_surface_audit.py::test_real_canvas_visit_contexts_and_different_pixels_stay_diagnostic
  tests/test_gpu_surface_audit.py::test_ancestor_clipping_overlay_and_pointer_passthrough_keep_region_only
  tests/test_gpu_surface_audit.py::test_empty_webgl_context_is_not_a_renderer
  tests/test_hero_film.py::test_film_records_local_png_stream_and_refuses_overwrite
  tests/test_hover_discovery.py::test_browser_disclosure_requires_a_unique_safe_hittable_control
  tests/test_native_frame_capture.py::test_browser_delivers_real_frames_and_preserves_them
  tests/test_scene_clock_capture.py::test_trusted_wheel_clock_repeats_stable_moving_pixels
  tests/test_scene_wheel.py::test_browser_uses_trusted_wheel_and_real_draws
  tests/test_scroll_entry.py::test_live_entry_probe_rejects_unsafe_or_invisible_controls
  'tests/test_capture_ready.py::test_capture_diagnostics[capture-ready.browser.mjs]'
  tests/test_capture_ready.py::test_recorded_failure_reaches_the_report_without_retry
  'tests/test_curve_fit.py::test_curve_library_node_regressions[browser]'
  tests/test_transition_property_observation.py::test_settled_hover_and_reset_observe_declared_layout_and_svg_properties
  tests/test_fast_qa_text.py::test_sweep_ends_where_the_page_can_scroll
)
MOTION_IGNORE=()
for target in "${MOTION_TESTS[@]}"; do
  # Keep the Node-only cases in mixed modules in the npm-free test job.
  case "$target" in
    *::*) MOTION_IGNORE+=("--deselect=$target") ;;
    *)    MOTION_IGNORE+=("--ignore=$target") ;;
  esac
done
motion_browser="${UI_CLONE_CHROMIUM_PATH:-${AGENT_BROWSER_EXECUTABLE_PATH:-}}"
if [ -z "$motion_browser" ]; then
  motion_browser="$(command -v google-chrome || command -v chromium || true)"
  if [ -z "$motion_browser" ] && [ -x "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ]; then
    motion_browser="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  fi
fi
motion_ready() {
  [ -f "$motion_browser" ] && [ -x "$motion_browser" ] &&
    node -e 'require("playwright-core")' >/dev/null 2>&1
}
run_motion_tests() {
  motion_ready || fail "motion requires Chrome or Chromium and npm ci"
  UI_CLONE_CHROMIUM_PATH="$motion_browser" ${PYTEST_ENV[@]+"${PYTEST_ENV[@]}"} uv run python -m pytest \
    "${MOTION_TESTS[@]}" -n 0 -q -rs || fail "motion"
}
if [ "${1:-}" = "--motion" ]; then
  run_motion_tests
  exit 0
fi
if [ "${1:-}" = "--integration" ]; then
  motion_ready || fail "integration requires Chrome or Chromium and npm ci"
  [ -x "$REPO_ROOT/node_modules/.bin/agent-browser" ] || fail "integration requires npm ci with dev dependencies"
  PATH="$REPO_ROOT/node_modules/.bin:$PATH" UI_CLONE_INTEGRATION=1 \
    UI_CLONE_CHROMIUM_PATH="$motion_browser" AGENT_BROWSER_EXECUTABLE_PATH="$motion_browser" \
    ${PYTEST_ENV[@]+"${PYTEST_ENV[@]}"} uv run python -m pytest -n 0 -q -rs \
    tests/integration/ tests/test_hero_readiness.py::test_readiness_media_and_stop_without_decode \
    || fail "integration"
  exit 0
fi

# 1. Tests
# Parallelised with xdist. `--dist loadfile` keeps every test in a file on ONE
# worker, which removes intra-file ordering and shared-fixture races without
# anyone having to enumerate which files those are. Cap the shared-host default
# at four workers: many tests launch shell/browser subprocesses with deliberate
# wall-clock bounds, and `auto` can oversubscribe developer machines enough to
# turn those bounds into false failures. NOTHING is subset or skipped.
# The drift smoke test (step 6, test-parity.sh) is a separate shell step that
# xdist never sees, so it is unaffected by worker count.
# Override with UI_CLONE_PYTEST_WORKERS=auto on a dedicated machine or 1 to
# bisect a suspected isolation bug.
DEFAULT_PYTEST_WORKERS=$(python3 -c 'import os; print(min(os.cpu_count() or 1, 4))')
PYTEST_WORKERS="${UI_CLONE_PYTEST_WORKERS:-$DEFAULT_PYTEST_WORKERS}"
step "Tests"
if [ "$QUIET" = "1" ]; then
  # tests/ mirrors pyproject testpaths (GHA runs bare pytest).
  run_quiet "tests" ${PYTEST_ENV[@]+"${PYTEST_ENV[@]}"} uv run python -m pytest tests/ -q \
    -n "$PYTEST_WORKERS" --dist loadfile "${MOTION_IGNORE[@]}"
else
  ${PYTEST_ENV[@]+"${PYTEST_ENV[@]}"} uv run python -m pytest tests/ -q \
    -n "$PYTEST_WORKERS" --dist loadfile "${MOTION_IGNORE[@]}" || fail "tests"
fi
if motion_ready; then
  step "Serial Chromium motion"
  run_motion_tests
else
  echo "Serial Chromium motion unavailable here. CI requires the separate --motion job."
fi

# 2. Type check (mypy)
step "Type check"
if [ "$QUIET" = "1" ]; then
  run_quiet "mypy" uv run python -m mypy ui_clone/ tests/ \
    skills/visual-debug/scripts/replay-track-compare.py
else
  uv run python -m mypy ui_clone/ tests/ \
    skills/visual-debug/scripts/replay-track-compare.py || fail "mypy"
fi

# 3. Lint check (ruff)
step "Lint check"
if [ "$QUIET" = "1" ]; then
  run_quiet "ruff" uv run python -m ruff check ui_clone/ tests/ \
    skills/visual-debug/scripts/replay-track-compare.py
else
  uv run python -m ruff check ui_clone/ tests/ \
    skills/visual-debug/scripts/replay-track-compare.py || fail "ruff"
fi

# 3b. JavaScript lint (oxlint, definite errors only; rules in .oxlintrc.json)
# The version is pinned here and fetched by npx, so the test job needs no install.
if [ "$QUIET" = "1" ]; then
  run_quiet "oxlint" npx --yes oxlint@1.99.0 --quiet
else
  npx --yes oxlint@1.99.0 --quiet || fail "oxlint"
fi

# 4. Shell syntax check
# Use bash 4+ explicitly. macOS ships bash 3.2 as /bin/bash, which mis-lexes
# quoted heredocs containing apostrophes (a known 3.2 bug). All target hosts
# (GitHub Actions Ubuntu, Linux installs, macOS users with `brew install bash`)
# run bash 4+, so we enforce that minimum here.
step "Shell syntax check"
BASH_BIN=$(command -v bash)
BASH_MAJOR=$("$BASH_BIN" -c 'echo ${BASH_VERSION%%.*}')
if [ "${BASH_MAJOR:-0}" -lt 4 ]; then
  for cand in /opt/homebrew/bin/bash /usr/local/bin/bash; do
    if [ -x "$cand" ]; then BASH_BIN="$cand"; break; fi
  done
  BASH_MAJOR=$("$BASH_BIN" -c 'echo ${BASH_VERSION%%.*}')
fi
if [ "${BASH_MAJOR:-0}" -lt 4 ]; then
  fail "shell syntax: bash 4+ required (found $($BASH_BIN --version | head -1)). On macOS: brew install bash"
fi
_shell_files=$( { find scripts skills hooks -name '*.sh' -type f 2>/dev/null; [ -f install.sh ] && printf '%s\n' install.sh; } | sort)
while IFS= read -r f; do
  [ -n "$f" ] || continue
  "$BASH_BIN" -n "$f" || fail "shell syntax: $f"
done <<< "$_shell_files"
[ "$QUIET" = "1" ] || echo "  ✓ all shell scripts parse (bash $BASH_MAJOR.x at $BASH_BIN)"

# Shellcheck (error severity) over every shipped shell script, mirroring
# scripts/ci/pre-push-security.sh. Skipped when shellcheck is not installed.
if command -v shellcheck >/dev/null 2>&1; then
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    shellcheck -S error "$f" >/dev/null 2>&1 || fail "shellcheck: $f"
  done <<< "$_shell_files"
  [ "$QUIET" = "1" ] || echo "  ✓ shellcheck error-level clean"
fi

# 5. Review checks
# UI_CLONE_REVIEW_SKIP_TESTS=1 is exported globally at the top of this file,
# so review.sh here AND review.sh inside test-parity.sh (step 6) both skip
# the duplicate pytest sweep. Security is NOT skipped here because ci-local
# doesn't run pre-push-security directly; pre-push-guard.sh exports
# UI_CLONE_REVIEW_SKIP_SECURITY=1 when IT already ran pre-push-security
# ahead of calling ci-local.
step "Review checks"
if [ "$QUIET" = "1" ]; then
  run_quiet "review.sh" bash scripts/ci/review.sh --quiet
else
  bash scripts/ci/review.sh || fail "review.sh"
fi

# 5b. Universality gate — blocks maintainer-bias drift (loop-N attribution,
# benchmark site names, brand leakage, personal paths, Hangul in production
# source). See scripts/ci/check-universality.sh header for the full set.
step "Universality (no maintainer-bias drift)"
if [ "$QUIET" = "1" ]; then
  run_quiet "check-universality.sh" bash scripts/ci/check-universality.sh
else
  bash scripts/ci/check-universality.sh || fail "check-universality.sh"
fi

# 6. Drift smoke test — verifies review.sh + pre-push-security.sh still catch
# known-bad mutations. Prevents the guards rotting silently (regex breaking,
# denylist entry getting dropped, language scanner no-opping on a platform).
step "Drift smoke test"
if [ "$QUIET" = "1" ]; then
  run_quiet "test-parity.sh" bash scripts/ci/test-parity.sh
else
  bash scripts/ci/test-parity.sh || fail "test-parity.sh"
fi

[ "$QUIET" = "1" ] || {
  echo
  echo "════════════════════════════════════════"
  echo "  ci-local: all checks passed"
  echo "════════════════════════════════════════"
}
exit 0
