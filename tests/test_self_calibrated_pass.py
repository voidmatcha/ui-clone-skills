"""self_calibrated_pass — frame-level self-calibration noise floor.

click-state-compare.sh ref-vs-ref self-tests were failing even after the
UNMEASURABLE fix (see tests/test_target_roi_forced_scroll_retry.py) because
some click targets' ROI is not perfectly deterministic across two independent
page loads (e.g. a background canvas or autoplaying element bleeding into a
small crop). scripts/verify/lib/frame-align.sh's new self_calibrated_pass
judges a frame against min(threshold, self_ssim - margin), where self_ssim is
that SAME frame's ref-vs-refcal SSIM (the reference recorded twice) — the
reference's own measured noise floor. This can only widen the effective
threshold, never narrow it, and only engages when a real self_ssim was
measured.

This is a pure bash function (no browser/ffmpeg I/O beyond awk), tested the
same way tests/test_splash_arc_and_series.py tests arc_calibrated_verdict:
source frame-align.sh and invoke the function directly.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ALIGN_LIB = REPO / "scripts" / "verify" / "lib" / "frame-align.sh"


def _bash(snippet: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", snippet], capture_output=True, text=True, timeout=30
    )


def _self_pass(ssim: float, threshold: float, self_ssim: str, margin: float = 0.03) -> tuple[int, float]:
    self_ssim_arg = f'"{self_ssim}"' if self_ssim else '""'
    r = _bash(
        f'source "{ALIGN_LIB}"; self_calibrated_pass "{ssim}" "{threshold}" '
        f"{self_ssim_arg} \"{margin}\""
    )
    assert r.returncode == 0, r.stdout + r.stderr
    is_pass_str, effective_str = r.stdout.strip().split("\t")
    return int(is_pass_str), float(effective_str)


def test_no_self_ssim_falls_back_to_static_threshold() -> None:
    is_pass, effective = _self_pass(0.85, 0.90, self_ssim="")
    assert effective == 0.90
    assert is_pass == 0


def test_reproducible_reference_keeps_static_threshold() -> None:
    # self_ssim ~1.0, margin 0.03 -> floor 0.97, which is ABOVE the static
    # 0.90 threshold, so the static (tighter) threshold applies unchanged.
    is_pass, effective = _self_pass(0.92, 0.90, self_ssim="0.999")
    assert effective == 0.90
    assert is_pass == 1


def test_noisy_reference_widens_the_effective_floor() -> None:
    # ref-vs-ref itself only scores 0.80 at this frame -> floor = 0.80-0.03 = 0.77,
    # below the static 0.90, so the impl only has to clear 0.77 here.
    is_pass, effective = _self_pass(0.78, 0.90, self_ssim="0.80")
    assert abs(effective - 0.77) < 1e-9
    assert is_pass == 1


def test_impl_still_fails_below_the_widened_floor() -> None:
    # Same noisy-reference frame, but the impl is genuinely worse than even
    # the noise floor allows.
    is_pass, effective = _self_pass(0.60, 0.90, self_ssim="0.80")
    assert abs(effective - 0.77) < 1e-9
    assert is_pass == 0


def test_margin_is_configurable() -> None:
    is_pass, effective = _self_pass(0.87, 0.90, self_ssim="0.95", margin=0.1)
    assert abs(effective - 0.85) < 1e-9
    assert is_pass == 1


def test_effective_threshold_never_exceeds_static_threshold() -> None:
    # A reference that is MORE consistent than the static bar demands must
    # never tighten the bar past the static threshold.
    for self_ssim in ("1.0", "0.999999", "0.95"):
        _is_pass, effective = _self_pass(0.5, 0.90, self_ssim=self_ssim, margin=0.0)
        assert effective <= 0.90


def test_zero_motion_refcal_cannot_widen_selector_arc() -> None:
    result = _bash(
        f'source "{ALIGN_LIB}"; '
        'arc_calibrated_verdict 1 41 100 1 65 100 1 1 100 18 20'
    )
    assert result.returncode == 1
    assert "second reference has no detected motion" in result.stdout
