"""RGB identity is stronger than a similarity score on a processed pair."""

from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import checker_limits, qa, qa_compare


def compare(tmp_path: Path, candidate: Image.Image, *, mask: bool = False) -> dict[str, Any]:
    ref = Image.new("RGB", (64, 64), "black")
    return qa.compare_slice(
        ref, candidate, calibration_image=ref.copy(), gpu_rects=[(0, 0, 5, 5)] if mask else [],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png", impl_out=tmp_path / "impl.png", diff_out=tmp_path / "diff.png",
    )


def test_small_rgb_change_survives_grayscale_and_fuzz(tmp_path: Path) -> None:
    candidate = Image.new("RGB", (64, 64), "black")
    candidate.putpixel((0, 0), (0, 0, 1))
    row = compare(tmp_path, candidate)
    assert row["pass"] and row["diffFraction"] == 0
    assert row["rgbComparison"] == {
        "status": "compared", "identical": False, "changedPixels": 1,
        "totalPixels": 4096, "maxChannelDelta": 1,
    }
    assert row["selfCalibration"]["rgbComparison"]["identical"] is True


def test_near_perfect_score_keeps_precision(tmp_path: Path) -> None:
    candidate = Image.new("RGB", (64, 64), "black")
    candidate.putpixel((32, 32), (1, 1, 1))
    row = compare(tmp_path, candidate)
    assert 0.99995 < row["ssim"] < 1.0


@pytest.mark.parametrize("bad", [1.00000000038, -1.01, float("nan"), float("inf")])
@pytest.mark.parametrize("selfcal", [False, True])
def test_slice_rejects_invalid_similarity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: float, selfcal: bool,
) -> None:
    values = iter((1.0, bad) if selfcal else (bad, 1.0))
    monkeypatch.setattr(qa_compare, "multiscale_ssim", lambda *_: next(values))
    with pytest.raises(ValueError, match="SSIM"):
        compare(tmp_path, Image.new("RGB", (64, 64), "black"))


def test_passing_slice_rechecks_recorded_calibration(tmp_path: Path) -> None:
    row = compare(tmp_path, Image.new("RGB", (64, 64), "black"))
    assert checker_limits.passing_slice_agrees(row, require_metrics=True)
    row["selfCalibration"]["ssim"] = 1.00000000038
    assert not checker_limits.passing_slice_agrees(row, require_metrics=True)


def test_calibrated_threshold_preserves_boundary_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rounding this calibrated bound to 0.9 would contradict the original verdict.
    values = iter((0.89998, 0.90996))
    monkeypatch.setattr(qa_compare, "multiscale_ssim", lambda *_: next(values))
    row = compare(tmp_path, Image.new("RGB", (64, 64), "black"))
    assert row["pass"] and row["widened"]
    assert row["effectiveSsimThreshold"] == pytest.approx(0.89996)
    assert checker_limits.passing_slice_agrees(row, require_metrics=True)


def test_rgb_comparison_precedes_mask_and_resize(tmp_path: Path) -> None:
    candidate = Image.new("RGB", (64, 64), "black")
    candidate.putpixel((3, 3), (255, 255, 255))
    masked = compare(tmp_path, candidate, mask=True)
    assert masked["ssim"] == 1.0 and masked["rgbComparison"]["changedPixels"] == 1
    resized = compare(tmp_path, Image.new("RGB", (32, 32), "black"))
    assert resized["ssim"] == 1.0
    assert resized["rgbComparison"]["status"] == "size-mismatch"
    assert resized["rgbComparison"]["identical"] is False
    assert resized["rgbComparison"]["changedPixels"] is None


def test_report_counts_rendered_pairs_and_missing_observations() -> None:
    same = {"status": "compared", "identical": True}
    diff = {"status": "compared", "identical": False}
    width = {"docHeightRef": 123, "docHeightImpl": 123, "slices": [
        {"rgbComparison": same}, {"rgbComparison": same, "rendered": {"rgbComparison": diff}}, {},
    ]}
    text = qa.build_markdown({"widths": {"1440": width}})
    assert "RGB-identical capture pairs: 1/3 (2 same-size comparisons" in text
