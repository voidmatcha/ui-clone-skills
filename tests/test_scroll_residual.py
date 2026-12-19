"""Independent RGB and geometry evidence for residual diagnostics."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast.scroll_residual import analyze


def _inputs(tmp_path: Path) -> tuple[dict[str, Path], dict[str, list[dict[str, Any]]]]:
    frames = {}
    for side in ("ref", "impl", "repeat"):
        path = tmp_path / (side + ".png")
        Image.new("RGB", (8, 6), (20, 30, 40)).save(path)
        frames[side] = path
    row = {
        "selector": ".label",
        "index": 0,
        "textHash": "a" * 64,
        "box": [1, 1, 4, 3],
        "style": {"color": "rgb(20, 30, 40)", "font-size": "12px"},
    }
    return frames, {side: [copy.deepcopy(row)] for side in frames}


def test_exact_rgb_and_signed_subpixel_geometry_are_independent(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    elements["impl"][0]["box"][0] -= 1 / 64
    report = analyze(frames, elements, viewport=(8, 6))
    assert report["status"] == "measured" and report["referenceStable"] is True
    assert report["pairs"]["ref:impl"] == {
        "status": "measured",
        "exact": True,
        "changedPixels": 0,
        "totalPixels": 48,
        "maxChannelDelta": 0,
        "bbox": None,
    }
    row = report["elements"][0]
    assert row["boxDeltas"]["ref:impl"] == [-1 / 64, 0, 0, 0]
    assert "ref:impl: subpixel geometry" in row["findings"]
    assert row["referenceStable"]
    assert report["diagnosticOnly"] and not report["acceptanceEligible"]
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("name", ["preceding", "leading"])
def test_node_boundaries_are_distinct_from_text_and_pixel_identity(
    tmp_path: Path, name: str
) -> None:
    frames, elements = _inputs(tmp_path)
    for side, rows in elements.items():
        rows[0]["textRuns"] = {
            key: {"hash": "b" * 64, "lengths": [7] if side == "impl" and key == name else [6, 1]}
            for key in ("preceding", "leading")
        }
    result = analyze(frames, elements, viewport=(8, 6))
    row = result["elements"][0]
    assert row["referenceStable"] and result["pairs"]["ref:impl"]["exact"]
    assert row["textRuns"][name]["ref"] == [6, 1]
    assert row["textRuns"][name]["impl"] == [7]
    assert (
        f"ref:impl: identical {name} text, different node lengths [6, 1] vs [7]" in row["findings"]
    )
    elements["repeat"][0]["textRuns"][name]["hash"] = "d" * 64
    changed = analyze(frames, elements, viewport=(8, 6))["elements"][0]
    assert not changed["referenceStable"]
    assert not any(note.startswith("repeat:impl: identical") for note in changed["findings"])


@pytest.mark.parametrize("lengths", [None, [-1, 4], [True, 1], [8192, 1], [2] * 65, ["2"]])
def test_incomplete_node_runs_do_not_imply_a_spacing_mismatch(tmp_path: Path, lengths: Any) -> None:
    frames, elements = _inputs(tmp_path)
    for side, rows in elements.items():
        rows[0]["textRuns"] = {
            "leading": {"hash": "f" * 64, "lengths": lengths if side == "ref" else [1, 1]}
        }
    row = analyze(frames, elements, viewport=(8, 6))["elements"][0]
    assert not row["referenceStable"]
    assert "leading text boundaries unavailable" in row["findings"]
    assert not any("different node lengths" in note for note in row["findings"])


def test_rgb_extrema_bbox_and_union_count_are_exact(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    with Image.open(frames["impl"]) as image:
        image.putpixel((1, 1), (255, 30, 40))
        image.putpixel((4, 3), (20, 30, 41))
        image.putpixel((7, 5), (20, 30, 44))
        image.save(frames["impl"])
    elements["impl"][0]["box"] = [2, 1, 3, 3]
    report = analyze(frames, elements, viewport=(8, 6))
    pair = report["pairs"]["ref:impl"]
    assert (pair["changedPixels"], pair["maxChannelDelta"], pair["bbox"]) == (3, 235, [1, 1, 8, 6])
    assert report["elements"][0]["pixelChanges"]["ref:impl"] == {
        "changedPixels": 2,
        "regionPixels": 12,
    }
    assert report["pairs"]["repeat:impl"] == pair


def test_reference_pixels_and_geometry_are_reported_separately(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    with Image.open(frames["repeat"]) as image:
        image.putpixel((0, 0), (21, 30, 40))
        image.save(frames["repeat"])
    elements["repeat"][0]["box"][0] += 0.25
    report = analyze(frames, elements, viewport=(8, 6))
    assert report["referenceStable"] is False
    row = report["elements"][0]
    assert row["referenceStable"] is False
    assert row["pixelChanges"]["ref:repeat"]["changedPixels"] == 0
    assert row["boxDeltas"]["ref:repeat"] == [0.25, 0, 0, 0]
    assert "reference instability or unavailable repeat capture" in row["findings"]


def test_overlapping_shifted_boxes_count_each_pixel_once(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    with Image.open(frames["impl"]) as image:
        image.putpixel((2, 1), (21, 30, 40))
        image.putpixel((7, 5), (21, 30, 40))
        image.save(frames["impl"])
    assert analyze(frames, elements, viewport=(8, 6))["geometryOverlap"] == {
        "inside": 0,
        "outside": 2,
    }
    elements["impl"][0]["box"][0] += 1 / 64
    for rows in elements.values():
        rows.append({**rows[0], "selector": ".parent"})
    report = analyze(frames, elements, viewport=(8, 6))
    assert report["geometryOverlap"] == {"inside": 1, "outside": 1}
    assert all(row["pixelChanges"]["ref:impl"]["changedPixels"] == 1 for row in report["elements"])


def test_style_values_and_text_content_are_not_copied(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    elements["impl"][0]["style"]["color"] = "private-example-value"
    elements["impl"][0]["textHash"] = "b" * 64
    row = analyze(frames, elements, viewport=(8, 6))["elements"][0]
    assert row["styleDifferences"]["ref:impl"] == ["color"]
    assert "private-example-value" not in json.dumps(row)
    assert "ref:impl: text identity differs" in row["findings"]


@pytest.mark.parametrize("mode", ["missing", "duplicate", "reordered"])
def test_element_identity_requires_matching_selector_index(tmp_path: Path, mode: str) -> None:
    frames, elements = _inputs(tmp_path)
    if mode == "missing":
        elements["impl"] = []
    elif mode == "duplicate":
        elements["impl"] *= 2
    else:
        elements["impl"][0]["index"] = 1
    report = analyze(frames, elements, viewport=(8, 6))
    assert report["status"] == "partial"
    assert all(row["status"] == "unmeasurable" for row in report["elements"])
    assert report["pairs"]["ref:impl"]["exact"]


@pytest.mark.parametrize(
    "mode", ["nan", "negative", "string", "boolean", "huge", "overflow", "style", "list"]
)
def test_invalid_observation_cannot_produce_geometry(tmp_path: Path, mode: str) -> None:
    frames, elements = _inputs(tmp_path)
    row = elements["impl"][0]
    if mode == "style":
        row["style"] = {"x": 2}
    elif mode == "list":
        elements["impl"] *= 513
    else:
        row["box"][2] = {
            "nan": float("nan"),
            "negative": -1,
            "string": "4",
            "boolean": True,
            "huge": 1e9,
            "overflow": 10**1000,
        }[mode]
    report = analyze(frames, elements, viewport=(8, 6))
    assert report["status"] == "partial" and report["issues"]
    assert report["elements"][0]["status"] == "unmeasurable"
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("mode", ["size", "rgba", "corrupt", "missing", "symlink"])
def test_invalid_screenshot_keeps_other_pair_available(tmp_path: Path, mode: str) -> None:
    frames, elements = _inputs(tmp_path)
    if mode == "size":
        Image.new("RGB", (7, 6)).save(frames["impl"])
    elif mode == "rgba":
        Image.new("RGBA", (8, 6)).save(frames["impl"])
    elif mode == "corrupt":
        frames["impl"].write_text("broken")
    elif mode == "missing":
        frames["impl"].unlink()
    else:
        frames["impl"].unlink()
        frames["impl"].symlink_to(frames["ref"])
    report = analyze(frames, elements, viewport=(8, 6))
    assert report["status"] == "partial"
    assert report["pairs"]["ref:impl"] == {"status": "unmeasurable"}
    assert report["pairs"]["ref:repeat"]["exact"]
    assert "ref:impl" not in report["elements"][0]["pixelChanges"]


def test_clipped_fractional_boxes_do_not_count_outside_pixels(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    for rows in elements.values():
        rows[0]["box"] = [-2.2, -0.1, 4.2, 2.1]
    row = analyze(frames, elements, viewport=(8, 6))["elements"][0]
    assert row["pixelChanges"]["ref:impl"]["regionPixels"] == 4


@pytest.mark.parametrize("viewport", [(0, 6), (8, -1), (10000, 10000), (True, 6)])
def test_invalid_viewport_never_decodes(tmp_path: Path, viewport: tuple[int, int]) -> None:
    report = analyze({}, {}, viewport=viewport)
    assert report["status"] == "unmeasurable" and not report["pairs"]


def test_rgb_agreement_accounts_for_every_pixel_without_rescoring(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    for side, colors in (("repeat", [20, 21, 22, 23]), ("impl", [21, 20, 22, 24])):
        image = Image.new("RGB", (8, 6), (20, 30, 40))
        for x, red in enumerate(colors):
            image.putpixel((x, 2), (red, 30, 40))
        image.save(frames[side])
    result = analyze(frames, elements, viewport=(8, 6))
    assert result["pixelAgreement"] == {
        "allEqual": 44,
        "referenceAgreesCloneDiffers": 1,
        "referenceAgreesDiffBbox": [0, 2, 1, 3],
        "matchesFirstOnly": 1,
        "matchesRevisitOnly": 1,
        "allDifferent": 1,
    }
    assert result["pairs"]["ref:impl"]["changedPixels"] == 3
    assert result["pairs"]["repeat:impl"]["changedPixels"] == 3
    assert result["referenceStable"] is False and result["acceptanceEligible"] is False
    frames.pop("repeat")
    assert "pixelAgreement" not in analyze(frames, elements, viewport=(8, 6))


def test_uniform_rgb_is_a_per_image_observation_without_rescoring(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    for path in frames.values():
        Image.new("RGB", (8, 6), (118, 0, 0)).save(path)
    result = analyze(frames, elements, viewport=(8, 6))
    assert result["uniformRGB"] == {"ref": True, "repeat": True, "impl": True}
    assert result["localDifference"] is None
    assert result["status"] == "measured" and not result["issues"]
    assert all(pair["exact"] for pair in result["pairs"].values())
    assert result["acceptanceEligible"] is False
    image = Image.new("RGB", (8, 6), (118, 0, 0))
    image.putpixel((7, 5), (118, 0, 1))
    image.save(frames["impl"])
    result = analyze(frames, elements, viewport=(8, 6))
    assert not result["uniformRGB"]["impl"] and result["uniformRGB"]["ref"]
    assert result["localDifference"] == {
        "x": 0,
        "y": 0,
        "width": 8,
        "height": 6,
        "changedPixels": 1,
        "referenceVaried": 0,
    }
    frames.pop("ref")
    missing = analyze(frames, elements, viewport=(8, 6))
    assert missing["uniformRGB"] == {"repeat": True, "impl": False}
    assert "localDifference" not in missing


def test_sliding_region_counts_only_mismatches_where_the_originals_agree(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    size = (640, 640)
    original = Image.new("RGB", size)
    original.save(frames["ref"])
    clone = original.copy()
    clone.paste((100, 10, 100), (503, 503, 521, 521))
    clone.paste((255, 255, 255), (0, 0, 96, 96))
    clone.save(frames["impl"])
    original.paste((1, 1, 1), (0, 0, 96, 96))
    original.putpixel((502, 502), (1, 0, 0))
    original.save(frames["repeat"])
    result = analyze(frames, elements, viewport=size)
    assert result["localDifference"] == {
        "x": 449,
        "y": 461,
        "width": 72,
        "height": 60,
        "changedPixels": 324,
        "referenceVaried": 1,
    }
    assert result["pixelAgreement"]["referenceAgreesCloneDiffers"] == 324
    assert result["pairs"]["ref:impl"]["changedPixels"] == 96 * 96 + 324
    original.save(frames["impl"])
    assert analyze(frames, elements, viewport=size)["localDifference"] is None


@pytest.mark.parametrize("size", [(1, 1), (24, 120), (150, 36), (576, 574), (600, 600)])
def test_densest_region_uses_first_maximum_and_full_area(
    tmp_path: Path, size: tuple[int, int]
) -> None:
    frames, elements = _inputs(tmp_path)
    for side, path in frames.items():
        Image.new("RGB", size, "white" if side == "impl" else "black").save(path)
    result = analyze(frames, elements, viewport=size)
    region = result["localDifference"]
    assert (region["x"], region["y"]) == (0, 0)
    assert region["changedPixels"] == min(72, size[0]) * min(60, size[1])
    assert not result["pairs"]["ref:impl"]["exact"]


def test_small_spinner_over_flat_color_needs_two_detailed_originals(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    content = Image.new("RGB", (100, 100), "white")
    content.paste("teal", (0, 0, 50, 100))
    for side in ("ref", "repeat"):
        content.save(frames[side])
    cover = Image.new("RGB", (100, 100), "white")
    cover.paste("black", (0, 0, 10, 10))
    cover.save(frames["impl"])
    result = analyze(frames, elements, viewport=(100, 100))
    assert result["revealCheck"] == {"dominantPixels": 9900, "totalPixels": 10000}
    assert result["uniformRGB"]["impl"] is False
    assert result["pairs"]["ref:impl"]["changedPixels"] == 5000
    assert not result["acceptanceEligible"] and not result["issues"]

    cover.save(frames["repeat"])
    assert "revealCheck" not in analyze(frames, elements, viewport=(100, 100))
    frames["repeat"].unlink()
    assert "revealCheck" not in analyze(frames, elements, viewport=(100, 100))
    content.save(frames["repeat"])
    cover.putpixel((99, 99), (0, 0, 0))
    cover.save(frames["impl"])
    assert "revealCheck" not in analyze(frames, elements, viewport=(100, 100))


def test_reveal_requires_joint_rgb_counts(tmp_path: Path) -> None:
    frames, elements = _inputs(tmp_path)
    content = Image.new("RGB", (100, 100), "black")
    # Channel modes individually cover 96% but joint black covers only 88%.
    for i, color in enumerate(("red", "green", "blue")):
        content.paste(color, (4 * i, 0, 4 * i + 4, 100))
    for side in ("ref", "repeat"):
        content.save(frames[side])
    Image.new("RGB", (100, 100), "black").save(frames["impl"])
    result = analyze(frames, elements, viewport=(100, 100))
    assert result["revealCheck"]["dominantPixels"] == 10000
    assert result["uniformRGB"]["impl"]
