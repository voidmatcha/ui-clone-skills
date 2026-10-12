"""Wiring locks for click-state self-calibration (ref-vs-ref noise floor).

click-state-compare.sh ref-vs-ref self-tests still failed after the
UNMEASURABLE fix (tests/test_target_roi_forced_scroll_retry.py) because some
click ROIs are not perfectly deterministic across two independent page loads
(background canvas, autoplaying element). video-transition-compare.sh now
supports an opt-in self-calibration mode: record the reference a second time
(refcal, same forced target as ref1), and judge each impl frame against
min(SSIM_THRESHOLD, ref-vs-refcal SSIM at that frame - margin) instead of the
static threshold alone, plus a live ref-vs-refcal arc-timing noise floor via
the existing arc_calibrated_verdict (already used by splash mode).

These are structural wiring locks in the style of
tests/test_splash_arc_and_series.py's "script wiring locks" section — the
actual math is unit-tested directly in tests/test_self_calibrated_pass.py and
tests/gates already covering arc_calibrated_verdict.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "verify" / "video-transition-compare.sh"
ALIGN_LIB = REPO / "scripts" / "verify" / "lib" / "frame-align.sh"
CLICK_STATE = REPO / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh"


def test_self_calibrate_flag_defaults_on_for_selector_checks() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'UI_CLONE_VMC_SELF_CALIBRATE="${UI_CLONE_VMC_SELF_CALIBRATE:-1}"' in body
    # the static threshold itself is never changed by this feature
    assert 'SSIM_THRESHOLD="${SSIM_THRESHOLD:-0.90}"' in body


def test_self_cal_eligibility_excludes_splash_and_skip_record() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    eligibility = body.split("SELF_CAL_ELIGIBLE=0", 1)[1].split("fi\n", 1)[0]
    assert '"$UI_CLONE_VMC_SELF_CALIBRATE" == "1"' in eligibility
    assert '"$ACTION" != "splash"' in eligibility
    assert '-n "$TARGET_ROI_SELECTOR"' in eligibility
    assert '"${UI_CLONE_VMC_SKIP_RECORD:-0}" != "1"' in eligibility


def test_refcal_recording_replays_the_exact_forced_target() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    phase = body.split("Phase 2.5: Record reference calibration", 1)[1].split(
        "fi  # UI_CLONE_VMC_SKIP_RECORD", 1
    )[0]
    assert '"$TARGET_ROI_FORCED_MATCH_INDEX" "$TARGET_ROI_FORCED_SCROLL_Y"' in phase
    assert "SELF_CAL_ELIGIBLE=0" in phase, "a failed refcal capture must fall back, not abort"


def test_extract_frames_crops_refcal_like_ref() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    extract = body.split("_extract_frames() {", 1)[1].split("\n}\n", 1)[0]
    assert '[ "$side" = "ref" ] || [ "$side" = "refcal" ]' in extract


def test_refcal_delta_normalized_against_refs_own_baseline() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    delta_block = body.split("COMPARE_REFCAL_FRAMES=", 1)[1].split("\nfi\n", 1)[0]
    assert '"$OUT_DIR/refcal-frames" "$COMPARE_REFCAL_FRAMES"' in delta_block
    assert '"0" "$TARGET_REF_DELTA_BASELINE_FRAME"' in delta_block
    assert "REFCAL_AVAILABLE=0" in delta_block, "a failed normalization must disable calibration"


def test_arc_verdict_defers_to_arc_calibrated_verdict_for_non_splash() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    branch = body.split(
        'if [[ "$SPLASH_CAL_ELIGIBLE" -eq 0 && "$SELF_CAL_ELIGIBLE" -eq 1', 1
    )[1].split("elif", 1)[0]
    assert "arc_calibrated_verdict" in branch
    assert '"$REFCAL_FC" "$REFCAL_LC" "$REFCAL_TOTAL"' in branch
    assert "ARC_VERDICT_FAIL=0" in branch


def test_per_frame_loop_uses_self_calibrated_pass_only_when_active() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    loop = body.split("for k in $(seq 1 \"$ALIGNED_COUNT\"); do", 1)[1].split(
        "\n  done\n", 1
    )[0]
    assert "self_calibrated_pass" in loop
    assert '"$SELF_CAL_ACTIVE" -eq 1' in loop
    # the strict, unwidened comparison remains the else branch
    assert (
        'IS_PASS=$(awk -v a="$SSIM" -v b="$SSIM_THRESHOLD" \'BEGIN{print (a+0 >= b+0) ? 1 : 0}\')'
        in loop
    )


def test_result_file_records_both_self_calibration_numbers() -> None:
    body = SCRIPT.read_text(encoding="utf-8")
    summary = body.split("Self-calibration summary", 1)[1].split("\nfi\n", 1)[0]
    assert "ref-vs-refcal SSIM" in summary
    assert "ref-vs-refcal arc spread" in summary


def test_self_calibrated_pass_helper_is_sourced_from_frame_align() -> None:
    assert "self_calibrated_pass()" in ALIGN_LIB.read_text(encoding="utf-8")
    assert "source" in SCRIPT.read_text(encoding="utf-8")


def test_click_state_compare_opts_in_by_default() -> None:
    body = CLICK_STATE.read_text(encoding="utf-8")
    assert 'UI_CLONE_VMC_SELF_CALIBRATE="${UI_CLONE_VMC_SELF_CALIBRATE:-1}"' in body
    assert "export UI_CLONE_VMC_SELF_CALIBRATE" in body


def test_other_selector_scripts_inherit_global_self_calibration_default() -> None:
    """Hover and transition wrappers inherit the comparator's default."""
    hover = (REPO / "skills" / "visual-debug" / "scripts" / "hover-state-compare.sh").read_text(
        encoding="utf-8"
    )
    transition = (
        REPO / "skills" / "visual-debug" / "scripts" / "transition-compare.sh"
    ).read_text(encoding="utf-8")
    assert "UI_CLONE_VMC_SELF_CALIBRATE" not in hover
    assert "UI_CLONE_VMC_SELF_CALIBRATE" not in transition


def test_noise_bound_verdict_is_only_a_downgrade_to_unmeasurable() -> None:
    """Noise-bound needs every failing frame to be reference-noise limited, exits 2, and is never PASS."""
    body = SCRIPT.read_text(encoding="utf-8")
    assert 'UI_CLONE_VMC_NOISE_BOUND_MARGIN="${UI_CLONE_VMC_NOISE_BOUND_MARGIN:-0.10}"' in body
    qualify = body.split("NOISE_BOUND_FRAMES=$((NOISE_BOUND_FRAMES + 1))", 1)[0].rsplit("compare -metric AE", 1)[1]
    assert 'r+0 < t+0' in qualify, "the reference must fail against its own second recording"
    gate = body.split("NOISE_BOUND_ONLY=0", 1)[1].split("NOISE_BOUND_ONLY=1\nfi", 1)[0]
    assert '"$FAIL" -eq "$LOOP_FAIL"' in gate, "arc/material changes to FAIL must disqualify"
    assert '"$LOOP_FAIL" -eq "$NOISE_BOUND_FRAMES"' in gate
    assert '"$ACTION" != "splash"' in gate
    exit_branch = body.split('elif [[ "$NOISE_BOUND_ONLY" -eq 1 ]]; then\n  if', 1)[1].split("exit", 1)[1]
    assert exit_branch.lstrip().startswith("2")
