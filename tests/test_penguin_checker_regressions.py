"""Focused attribution and source classification regressions from the penguin run."""

from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import qa, qa_calibration, qa_compare


@pytest.mark.parametrize(
    ("clone_ssim", "reload_ssim", "clone_palette", "reload_palette", "expected"),
    [
        (0.4202, 0.4204, 16.8, 30.1, True),
        (0.4087, 0.4001, 15.5, 27.7, True),
        (0.20, 0.40, 15.5, 27.7, False),
        (0.4087, 0.4001, 40.0, 10.0, False),
    ],
)
def test_rendered_reload_bounds_failure_without_passing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    clone_ssim: float, reload_ssim: float, clone_palette: float, reload_palette: float, expected: bool,
) -> None:
    ref = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), "black").save(ref)
    monkeypatch.setattr(qa_compare, "multiscale_ssim", lambda _ref, _reload: reload_ssim)
    from ui_clone import section_palette
    monkeypatch.setattr(section_palette, "dominant_colors_from_path", lambda path: [str(path)])
    monkeypatch.setattr(section_palette, "palette_distance", lambda _ref, _reload: reload_palette)
    row: dict[str, Any] = {"offset": 0, "pass": False, "domPass": True,
           "rendered": {"pass": False, "ssim": clone_ssim, "paletteDistance": clone_palette,
                        "paletteChecked": True, "refPath": str(ref)}}
    qa_calibration.apply_rendered_reload_calibration(row, [(Image.new("RGB", (16, 16), "white"), None)],
                                         slice_dir=tmp_path, requested=3)
    assert (row.get("status") == "noise-bound") is expected
    assert row["pass"] is False and row["rendered"]["pass"] is False
    assert row["rendered"]["independentCalibration"]["samples"]["shortfall"] == 2


def test_rendered_noise_does_not_hide_dom_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref = tmp_path / "ref.png"
    Image.new("RGB", (16, 16)).save(ref)
    monkeypatch.setattr(qa_compare, "multiscale_ssim", lambda _ref, _reload: 0.3)
    row: dict[str, Any] = {"offset": 0, "pass": False, "domPass": False,
           "rendered": {"pass": False, "ssim": 0.4, "paletteChecked": False, "refPath": str(ref)}}
    qa_calibration.apply_rendered_reload_calibration(row, [(Image.new("RGB", (16, 16)), None)],
                                         slice_dir=tmp_path, requested=1)
    assert row["rendered"]["status"] == "noise-bound"
    assert row.get("status") is None and row["pass"] is False


def test_rendered_reload_skips_unverified_video_phase(tmp_path: Path) -> None:
    ref = tmp_path / "ref.png"
    Image.new("RGB", (16, 16)).save(ref)
    row: dict[str, Any] = {"offset": 0, "rendered": {"pass": False, "refPath": str(ref),
                            "mediaPhase": {"status": "visible-video-phase-unverified"}}}
    stats: dict[str, Any] = {}
    qa.run_rendered_reload_calibration(
        "unused", [row], width=1440, slice_dir=tmp_path, ref_root=tmp_path,
        gpu_selectors=[], hidden=False, intro_settle_ms=None, stats=stats,
    )
    assert stats == {"renderedRows": 0, "renderedReloads": 0}
    assert "independentCalibration" not in row["rendered"]


def test_dom_strategy_allows_static_svg_inner_html_but_not_page_markup(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    code = src / "icon.ts"
    code.write_text("icon.innerHTML = `<svg viewBox=\"0 0 2 2\"><path d=\"M0 0\"/></svg>`;\n")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}
    code.write_text('icon.innerHTML = "<svg viewBox=\\"0 0 2 2\\"><path/></svg>";\n')
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}
    code.write_text("app.innerHTML = '';\n")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}
    code.write_text(code.read_text() + "app.innerHTML = pageMarkup;\n")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "unknown", "injectedBy": ["src/icon.ts"]}
