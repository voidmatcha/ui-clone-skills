"""Tests for ui_clone.comparative_bench.scorer — tiny in-memory/on-disk
fixtures only. No browser is launched; capture_impl_screenshots is not
exercised here (see its docstring)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ui_clone.comparative_bench import scorer

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _save_rgb(arr: np.ndarray, path: Path) -> Path:
    """Save a float [0,1] HxWx3 array as an RGB PNG; return the path."""
    img = Image.fromarray((arr * 255).astype(np.uint8), mode="RGB")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def _solid(h: int, w: int, rgb: tuple[float, float, float]) -> np.ndarray:
    arr = np.zeros((h, w, 3), dtype=np.float32)
    arr[:, :, 0] = rgb[0]
    arr[:, :, 1] = rgb[1]
    arr[:, :, 2] = rgb[2]
    return arr


# ---------------------------------------------------------------------------
# pixelmatch_fraction
# ---------------------------------------------------------------------------


def test_pixelmatch_fraction_identical_is_zero() -> None:
    a = _solid(4, 4, (0.5, 0.5, 0.5))
    b = a.copy()
    assert scorer.pixelmatch_fraction(a, b) == 0.0


def test_pixelmatch_fraction_fully_different_is_one() -> None:
    a = _solid(4, 4, (0.0, 0.0, 0.0))
    b = _solid(4, 4, (1.0, 1.0, 1.0))
    assert scorer.pixelmatch_fraction(a, b) == 1.0


def test_pixelmatch_fraction_partial_difference() -> None:
    a = _solid(4, 4, (0.0, 0.0, 0.0))
    b = a.copy()
    b[0, 0] = (1.0, 1.0, 1.0)  # 1 of 16 pixels differs
    assert scorer.pixelmatch_fraction(a, b) == pytest.approx(1.0 / 16.0)


def test_pixelmatch_fraction_shape_mismatch_raises() -> None:
    a = _solid(4, 4, (0.0, 0.0, 0.0))
    b = _solid(2, 2, (0.0, 0.0, 0.0))
    with pytest.raises(ValueError):
        scorer.pixelmatch_fraction(a, b)


def test_pixelmatch_fraction_threshold_ignores_subtle_diff() -> None:
    a = _solid(4, 4, (0.5, 0.5, 0.5))
    b = _solid(4, 4, (0.51, 0.51, 0.51))
    assert scorer.pixelmatch_fraction(a, b, threshold=0.1) == 0.0


# ---------------------------------------------------------------------------
# pixel_diff_report
# ---------------------------------------------------------------------------


def test_pixel_diff_report_identical_images(tmp_path: Path) -> None:
    arr = _solid(1800, 1440, (0.2, 0.4, 0.6))
    ref = _save_rgb(arr, tmp_path / "ref.png")
    impl = _save_rgb(arr.copy(), tmp_path / "impl.png")

    report = scorer.pixel_diff_report(ref, impl, widths=(1440,), slice_height=900)

    assert report["1440"]["slice_count"] == 2
    assert report["1440"]["mean_diff_fraction"] == pytest.approx(0.0)
    assert report["1440"]["worst_slice_diff_fraction"] == pytest.approx(0.0)


def test_pixel_diff_report_detects_difference_in_one_slice(tmp_path: Path) -> None:
    ref_arr = _solid(1800, 1440, (0.0, 0.0, 0.0))
    impl_arr = ref_arr.copy()
    # Make the second 900px slice (rows 900-1799) fully white in impl.
    impl_arr[900:, :, :] = 1.0
    ref = _save_rgb(ref_arr, tmp_path / "ref.png")
    impl = _save_rgb(impl_arr, tmp_path / "impl.png")

    report = scorer.pixel_diff_report(ref, impl, widths=(1440,), slice_height=900)
    fractions = report["1440"]["per_slice_diff_fraction"]

    assert fractions[0] == pytest.approx(0.0)
    assert fractions[1] == pytest.approx(1.0)
    assert report["1440"]["worst_slice_diff_fraction"] == pytest.approx(1.0)


def test_pixel_diff_report_pads_last_short_slice(tmp_path: Path) -> None:
    # 1000px tall at 1440 wide → slices at [0:900] and [900:1000] (padded to 900).
    arr = _solid(1000, 1440, (0.3, 0.3, 0.3))
    ref = _save_rgb(arr, tmp_path / "ref.png")
    impl = _save_rgb(arr.copy(), tmp_path / "impl.png")

    report = scorer.pixel_diff_report(ref, impl, widths=(1440,), slice_height=900)

    assert report["1440"]["slice_count"] == 2
    # Solid color means the padded slice still matches perfectly.
    assert report["1440"]["mean_diff_fraction"] == pytest.approx(0.0)


def test_pixel_diff_report_multiple_widths(tmp_path: Path) -> None:
    ref_arr = _solid(900, 1440, (0.1, 0.2, 0.3))
    impl_arr = _solid(900, 1440, (0.9, 0.8, 0.7))
    ref = _save_rgb(ref_arr, tmp_path / "ref.png")
    impl = _save_rgb(impl_arr, tmp_path / "impl.png")

    report = scorer.pixel_diff_report(ref, impl, widths=(1440, 768, 390))

    assert set(report.keys()) == {"1440", "768", "390"}
    for width_key in report:
        assert report[width_key]["mean_diff_fraction"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# ssim_trajectory
# ---------------------------------------------------------------------------


def _make_gray_frame(value: float, path: Path, size: int = 32) -> Path:
    arr = np.full((size, size), value, dtype=np.float32)
    img = Image.fromarray((arr * 255).astype(np.uint8), mode="L")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def test_ssim_trajectory_identical_frames_score_high(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref_frames"
    impl_dir = tmp_path / "impl_frames"
    for i in range(3):
        _make_gray_frame(0.3 + 0.1 * i, ref_dir / f"frame_{i:03d}.png")
        _make_gray_frame(0.3 + 0.1 * i, impl_dir / f"frame_{i:03d}.png")

    result = scorer.ssim_trajectory(ref_dir, impl_dir)

    assert result["matched_frame_count"] == 3
    assert result["mean_ssim"] is not None
    assert result["mean_ssim"] > 0.99
    assert result["min_ssim"] > 0.99


def test_ssim_trajectory_mismatched_frame_counts(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref_frames"
    impl_dir = tmp_path / "impl_frames"
    for i in range(5):
        _make_gray_frame(0.5, ref_dir / f"frame_{i:03d}.png")
    for i in range(2):
        _make_gray_frame(0.5, impl_dir / f"frame_{i:03d}.png")

    result = scorer.ssim_trajectory(ref_dir, impl_dir)

    assert result["ref_frame_count"] == 5
    assert result["impl_frame_count"] == 2
    assert result["matched_frame_count"] == 2


def test_ssim_trajectory_empty_dirs_returns_none_scores(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref_frames"
    impl_dir = tmp_path / "impl_frames"
    ref_dir.mkdir()
    impl_dir.mkdir()

    result = scorer.ssim_trajectory(ref_dir, impl_dir)

    assert result["matched_frame_count"] == 0
    assert result["mean_ssim"] is None
    assert result["min_ssim"] is None


# ---------------------------------------------------------------------------
# byte_identical_report (legacy source-purity check, kept for continuity)
# ---------------------------------------------------------------------------


def test_byte_identical_report_all_identical(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "style.css").write_text("body { color: red; }")
    (impl_dir / "style.css").write_text("body { color: red; }")
    (ref_dir / "index.html").write_text("<html></html>")
    (impl_dir / "index.html").write_text("<html></html>")

    result = scorer.byte_identical_report(ref_dir, impl_dir)

    assert result["impl_file_count"] == 2
    assert result["identical_count"] == 2
    assert result["identical_fraction"] == pytest.approx(1.0)


def test_byte_identical_report_partial_match(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "style.css").write_text("body { color: red; }")
    (impl_dir / "style.css").write_text("body { color: blue; }")  # rewritten, not verbatim
    (ref_dir / "index.html").write_text("<html></html>")
    (impl_dir / "index.html").write_text("<html></html>")  # verbatim

    result = scorer.byte_identical_report(ref_dir, impl_dir)

    assert result["impl_file_count"] == 2
    assert result["identical_count"] == 1
    assert result["identical_fraction"] == pytest.approx(0.5)


def test_byte_identical_report_ignores_non_css_html_files(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (impl_dir / "app.js").write_text("console.log(1)")

    result = scorer.byte_identical_report(ref_dir, impl_dir)

    assert result["impl_file_count"] == 0
    assert result["identical_fraction"] is None


def test_byte_identical_report_missing_ref_file(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (impl_dir / "generated.css").write_text("body {}")  # no ref counterpart

    result = scorer.byte_identical_report(ref_dir, impl_dir)

    assert result["impl_file_count"] == 1
    assert result["identical_count"] == 0
    assert result["per_file"][0]["ref_exists"] is False


# ---------------------------------------------------------------------------
# parse_css_rules
# ---------------------------------------------------------------------------


def test_parse_css_rules_normalizes_whitespace_and_order() -> None:
    a = scorer.parse_css_rules("body{color:red;  margin :  0px ; }")
    b = scorer.parse_css_rules("body {\n  margin: 0px;\n  color: red;\n}\n")
    assert a == b


def test_parse_css_rules_strips_comments() -> None:
    rules = scorer.parse_css_rules("/* comment */ a { color: red; } /* trailing */")
    assert rules == [("a", (("color", "red"),))]


def test_parse_css_rules_lowercases_property_not_value() -> None:
    rules = scorer.parse_css_rules("a { COLOR: Red; }")
    assert rules == [("a", (("color", "Red"),))]


def test_parse_css_rules_recurses_into_media_container() -> None:
    css = "@media (min-width: 600px) { .x { color: red; } }"
    rules = scorer.parse_css_rules(css)
    assert rules == [(".x", (("color", "red"),))]


def test_parse_css_rules_keeps_font_face_as_single_rule() -> None:
    css = "@font-face { font-family: X; src: url(x.woff); }"
    rules = scorer.parse_css_rules(css)
    assert rules == [("@font-face", (("font-family", "X"), ("src", "url(x.woff)")))]


# ---------------------------------------------------------------------------
# css_rule_overlap_report
# ---------------------------------------------------------------------------


def test_css_rule_overlap_rebundled_minified_css_scores_high(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "sheet.css").write_text(
        """
        .hero {
          color: red;
          margin: 0px;
        }
        .nav {
          display: flex;
        }
        """
    )
    # Re-bundled: minified, rule order swapped, different filename — new hash,
    # same rules.
    (impl_dir / "app.a1b2c3.css").write_text(".nav{display:flex}.hero{margin:0px;color:red}")

    result = scorer.css_rule_overlap_report(ref_dir, impl_dir)

    assert result["impl_rule_count"] == 2
    assert result["matched_rule_count"] == 2
    assert result["overlap_fraction"] == pytest.approx(1.0)


def test_css_rule_overlap_independent_css_scores_low(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "sheet.css").write_text(".hero { color: red; margin: 0px; }")
    # Independently written CSS for a similar look, no shared rule text.
    (impl_dir / "styles.css").write_text(".header { background-color: crimson; padding: 4px; }")

    result = scorer.css_rule_overlap_report(ref_dir, impl_dir)

    assert result["impl_rule_count"] == 1
    assert result["matched_rule_count"] == 0
    assert result["overlap_fraction"] == pytest.approx(0.0)


def test_css_rule_overlap_reads_style_blocks_from_html(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "index.html").write_text("<html><style>.a{color:red}</style></html>")
    (impl_dir / "index.html").write_text("<html><style>.a { color: red; }</style></html>")

    result = scorer.css_rule_overlap_report(ref_dir, impl_dir)

    assert result["impl_rule_count"] == 1
    assert result["matched_rule_count"] == 1


def test_css_rule_overlap_no_impl_css_is_none(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "sheet.css").write_text(".a { color: red; }")

    result = scorer.css_rule_overlap_report(ref_dir, impl_dir)

    assert result["impl_rule_count"] == 0
    assert result["overlap_fraction"] is None


# ---------------------------------------------------------------------------
# html_structure_overlap_report
# ---------------------------------------------------------------------------


def _repeat_markup(n: int, class_name: str) -> str:
    items = "".join(f'<li class="{class_name}"><span>Item {i}</span></li>' for i in range(n))
    return f"<html><body><ul>{items}</ul></body></html>"


def test_html_structure_overlap_whitespace_copy_scores_high(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    markup = _repeat_markup(12, "card")
    (ref_dir / "index.html").write_text(markup)
    # Same structure, reformatted with extra whitespace/newlines.
    reformatted = markup.replace("><", ">\n  <")
    (impl_dir / "index.html").write_text(reformatted)

    result = scorer.html_structure_overlap_report(ref_dir, impl_dir, shingle_size=4)

    assert result["jaccard_overlap"] == pytest.approx(1.0)


def test_html_structure_overlap_different_dom_scores_low(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "index.html").write_text(_repeat_markup(12, "card"))
    # Generated JSX-rendered markup: different tag shape and class names.
    impl_markup = "".join(
        f'<div class="jsx-item-{i}"><p class="jsx-text-{i}">Thing {i}</p></div>' for i in range(12)
    )
    (impl_dir / "index.html").write_text(f"<html><body><section>{impl_markup}</section></html>")

    result = scorer.html_structure_overlap_report(ref_dir, impl_dir, shingle_size=4)

    assert result["jaccard_overlap"] is not None
    assert result["jaccard_overlap"] < 0.1


def test_html_structure_overlap_skips_style_and_script_content(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    markup = "<html><head></head><body><div class='a'>x</div></body></html>"
    (ref_dir / "index.html").write_text(markup)
    (impl_dir / "index.html").write_text(
        "<html><head><style>div{color:red}</style>"
        "<script>var div = 1;</script></head>"
        "<body><div class='a'>x</div></body></html>"
    )

    result = scorer.html_structure_overlap_report(ref_dir, impl_dir, shingle_size=2)

    # style/script content must not be tokenized as markup tags.
    assert result["ref_tag_count"] == 4
    assert result["impl_tag_count"] == 4


# ---------------------------------------------------------------------------
# source_purity_report
# ---------------------------------------------------------------------------


def test_source_purity_is_css_overlap_not_structure(tmp_path: Path) -> None:
    # A faithful clone reproduces the reference's markup structure with its
    # own CSS: high structural similarity must not read as source reuse.
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    (ref_dir / "sheet.css").write_text(".a { color: red; }")
    (impl_dir / "sheet.css").write_text(".b { color: blue; }")
    (ref_dir / "index.html").write_text(_repeat_markup(12, "card"))
    (impl_dir / "index.html").write_text(_repeat_markup(12, "card"))

    result = scorer.source_purity_report(ref_dir, impl_dir, shingle_size=4)

    assert result["html_structure_overlap"]["jaccard_overlap"] == pytest.approx(1.0)
    assert result["source_purity"] == pytest.approx(0.0)


def test_source_purity_reflects_reused_css(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    # CSS reused verbatim-after-normalization; HTML completely different.
    (ref_dir / "sheet.css").write_text(".a { color: red; }")
    (impl_dir / "sheet.css").write_text(".a{color:red}")
    (ref_dir / "index.html").write_text(_repeat_markup(12, "card"))
    (impl_dir / "index.html").write_text("<html><body><main>different</main></body></html>")

    result = scorer.source_purity_report(ref_dir, impl_dir, shingle_size=4)

    assert result["css_rule_overlap"]["overlap_fraction"] == pytest.approx(1.0)
    assert result["html_structure_overlap"]["jaccard_overlap"] is not None
    assert result["html_structure_overlap"]["jaccard_overlap"] < 1.0
    assert result["source_purity"] == pytest.approx(1.0)
    assert "byte_identical" in result


# ---------------------------------------------------------------------------
# score_run (end-to-end over tiny on-disk fixtures)
# ---------------------------------------------------------------------------


def test_score_run_full(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()

    arr = _solid(900, 1440, (0.4, 0.4, 0.4))
    _save_rgb(arr, ref_dir / "full.png")
    _save_rgb(arr.copy(), impl_dir / "full.png")
    (ref_dir / "style.css").write_text("a{}")
    (impl_dir / "style.css").write_text("a{}")

    result = scorer.score_run(ref_dir, impl_dir, widths=(1440,))

    assert result["pixel_diff"]["1440"]["mean_diff_fraction"] == pytest.approx(0.0)
    assert result["motion_ssim"] is None
    assert result["source_purity"]["byte_identical"]["identical_fraction"] == pytest.approx(1.0)
    assert result["source_purity"]["source_purity"] == pytest.approx(1.0)


def test_score_run_missing_full_png(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()

    result = scorer.score_run(ref_dir, impl_dir)

    assert result["pixel_diff"] is None


def test_score_run_with_frames(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_frames = tmp_path / "ref_frames"
    impl_frames = tmp_path / "impl_frames"
    ref_dir.mkdir()
    impl_dir.mkdir()
    for i in range(2):
        _make_gray_frame(0.5, ref_frames / f"frame_{i}.png")
        _make_gray_frame(0.5, impl_frames / f"frame_{i}.png")

    result = scorer.score_run(
        ref_dir, impl_dir, ref_frames_dir=ref_frames, impl_frames_dir=impl_frames
    )

    assert result["motion_ssim"] is not None
    assert result["motion_ssim"]["matched_frame_count"] == 2


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_main_writes_result_json(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    impl_dir = tmp_path / "impl"
    ref_dir.mkdir()
    impl_dir.mkdir()
    arr = _solid(900, 1440, (0.6, 0.6, 0.6))
    _save_rgb(arr, ref_dir / "full.png")
    _save_rgb(arr.copy(), impl_dir / "full.png")
    out_path = tmp_path / "out" / "result.json"

    exit_code = scorer.main(
        ["--ref-dir", str(ref_dir), "--impl-dir", str(impl_dir), "--out", str(out_path)]
    )

    assert exit_code == 0
    assert out_path.is_file()
    data = json.loads(out_path.read_text())
    assert "pixel_diff" in data


@pytest.mark.parametrize("ref_height,impl_height", [(30, 10), (10, 30)])
def test_pixel_diff_report_penalizes_missing_bands(
    tmp_path: Path, ref_height: int, impl_height: int
) -> None:
    ref = _save_rgb(_solid(ref_height, 10, (0.5, 0.5, 0.5)), tmp_path / "ref.png")
    impl = _save_rgb(_solid(impl_height, 10, (0.5, 0.5, 0.5)), tmp_path / "impl.png")
    report = scorer.pixel_diff_report(ref, impl, widths=(10,), slice_height=10)["10"]
    assert report["height_mismatch"] is True
    assert report["slice_count"] == 3
    assert report["per_slice_diff_fraction"] == [0.0, 1.0, 1.0]
    assert report["mean_diff_fraction"] == pytest.approx(2 / 3)


def test_pixel_diff_report_flags_height_mismatch_within_one_band(tmp_path: Path) -> None:
    ref = _save_rgb(_solid(10, 10, (0.5, 0.5, 0.5)), tmp_path / "ref.png")
    impl = _save_rgb(_solid(9, 10, (0.5, 0.5, 0.5)), tmp_path / "impl.png")
    report = scorer.pixel_diff_report(ref, impl, widths=(10,), slice_height=10)["10"]
    assert report["height_mismatch"] is True


@pytest.mark.parametrize("ref_count,impl_count", [(3, 1), (1, 3)])
def test_partial_identical_motion_is_diagnostic_only(
    tmp_path: Path, ref_count: int, impl_count: int,
) -> None:
    for folder, count in (("ref", ref_count), ("impl", impl_count)):
        for index in range(count):
            _make_gray_frame(0.5, tmp_path / folder / f"{index:03}.png")
    result = scorer.ssim_trajectory(tmp_path / "ref", tmp_path / "impl")
    assert result["status"] == "incomplete"
    assert result["comparable"] is False
    assert result["coverage"] == pytest.approx(1 / 3)
    assert result["matched_mean_ssim"] > 0.99
    assert result["mean_ssim"] is None
    assert result["min_ssim"] is None
    assert result["missing_frame_count"] == max(0, ref_count - impl_count)
    assert result["extra_frame_count"] == max(0, impl_count - ref_count)


def test_motion_rejects_resized_and_corrupt_pairs_retains_valid_scores(tmp_path: Path) -> None:
    for folder in ("ref", "impl"):
        for index in range(3):
            _make_gray_frame(0.5, tmp_path / folder / f"{index}.png")
    _make_gray_frame(0.5, tmp_path / "impl" / "1.png", size=64)
    (tmp_path / "impl" / "2.png").write_bytes(b"broken")
    (tmp_path / "ref" / "metadata.json").write_text("{}")
    result = scorer.ssim_trajectory(tmp_path / "ref", tmp_path / "impl")
    assert result["status"] == "incomplete"
    assert result["invalid_pair_count"] == 2
    assert result["matched_frame_count"] == 1
    assert result["ref_frame_count"] == 3
    assert result["mean_ssim"] is None
    assert result["matched_mean_ssim"] > 0.99
