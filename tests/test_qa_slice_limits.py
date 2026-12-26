"""Limits that keep an unstable reference or a one-sided mask from passing a clone."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast import qa, qa_compare


def judge(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, clone: tuple[float, float],
          itself: tuple[float, float]) -> dict[str, Any]:
    """Judge a clone from (changed share, ssim) for the clone and for the reference against itself."""
    changed, scores = iter((clone[0], itself[0])), iter((clone[1], itself[1]))
    monkeypatch.setattr(qa_compare, "pixel_diff_fraction", lambda *_a, **_k: next(changed))
    monkeypatch.setattr(qa_compare, "_slice_ssim", lambda *_a: next(scores))
    image = Image.new("RGB", (8, 8))
    return qa.compare_slice(
        image, image, calibration_image=image, gpu_rects=[], slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, ref_out=tmp_path / "ref.png",
        impl_out=tmp_path / "impl.png", diff_out=tmp_path / "diff.png",
    )


@pytest.mark.parametrize("itself", [(0.0, 0.69), (0.26, 1.0)], ids=["ssim", "pixels"])
def test_an_unstable_reference_is_unmeasurable_even_for_an_equal_clone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, itself: tuple[float, float],
) -> None:
    row = judge(monkeypatch, tmp_path, clone=(0.0, 1.0), itself=itself)
    assert row["pass"] is False
    assert row["selfCalibration"]["pass"] is False


def test_a_slightly_moving_reference_widens_the_limits_by_its_own_change_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    itself = (0.10, 0.80)
    inside = judge(monkeypatch, tmp_path, clone=(0.105, 0.79), itself=itself)
    assert inside["pass"] is True
    assert inside["widened"] is True
    assert judge(monkeypatch, tmp_path, clone=(0.11, 0.80), itself=itself)["pass"] is False
    assert judge(monkeypatch, tmp_path, clone=(0.10, 0.78), itself=itself)["pass"] is False


def test_a_masked_canvas_is_hidden_on_both_pages(tmp_path: Path) -> None:
    reference, clone = Image.new("RGB", (200, 200), "white"), Image.new("RGB", (200, 200), "white")
    reference.paste("red", (50, 50, 150, 150))
    clone.paste("blue", (50, 50, 150, 150))

    def compare(rects: list[tuple[int, int, int, int]]) -> dict[str, Any]:
        return qa.compare_slice(
            reference, clone, gpu_rects=rects, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
            ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, ref_out=tmp_path / "ref.png",
            impl_out=tmp_path / "impl.png", diff_out=tmp_path / "diff.png",
        )

    assert compare([])["pass"] is False
    masked = compare([(50, 50, 150, 150)])
    assert (masked["pass"], masked["diffFraction"]) == (True, 0.0)


@pytest.mark.parametrize("channel", range(3))
def test_a_change_in_any_one_color_channel_is_counted(channel: int) -> None:
    before = np.zeros((4, 4, 3), dtype=np.float32)
    after = before.copy()
    after[:2, :, channel] = 1.0
    assert qa_compare.pixel_diff_fraction(before, after) == 0.5
