"""Repeated visual evidence cannot pass through a favorable or invalid pair."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast.repeat_frames import KEYS, measure_slot


def captures(tmp_path: Path) -> dict:
    data = np.random.default_rng(42).integers(0, 256, (24, 32, 3), dtype=np.uint8)
    rows = {}
    for key in KEYS:
        file = tmp_path / (key + ".png")
        Image.fromarray(data).save(file)
        rows[key] = {
            "file": file.name,
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            "eligible": True,
            "issues": [],
        }
    return rows


def measure(tmp_path: Path, frames: dict) -> dict:
    return measure_slot(tmp_path, frames, width=32, height=24, keys=list(KEYS))


def replace(tmp_path: Path, rows: dict, key: str, pixels: np.ndarray) -> None:
    file = tmp_path / rows[key]["file"]
    Image.fromarray(pixels).save(file)
    rows[key]["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()


def test_every_pair_including_repeat_distributions(tmp_path: Path) -> None:
    result = measure(tmp_path, captures(tmp_path))
    assert result["status"] == "measured" and result["exact"]
    assert len(result["pairs"]) == 15
    for group, expected in (("reference", 3), ("candidate", 3), ("cross", 9)):
        stat = result["distributions"][group]
        assert stat["count"] == stat["eligibleCount"] == stat["expected"] == expected
        assert stat["ssim"]["mean"] == stat["ssim"]["median"] == stat["ssim"]["worst"] == 1
    json.dumps(result, allow_nan=False)


def test_candidate_repeat_differs_even_with_nine_near_perfect_pairs(tmp_path: Path) -> None:
    rows = captures(tmp_path)
    arr = np.array(Image.open(tmp_path / "c3.png"))
    arr[10, 12, 0] ^= 1
    replace(tmp_path, rows, "c3", arr)
    result = measure(tmp_path, rows)
    assert result["status"] == "measured" and not result["exact"]
    assert sum(r["ae"] == 1 for r in result["pairs"]) == 5
    assert result["distributions"]["cross"]["ae"]["max"] == 1
    assert result["distributions"]["cross"]["ssim"]["worst"] < 1
    assert next(r for r in result["pairs"] if r["left"] == "r1" and r["right"] == "c1")["ae"] == 0


def test_ineligible_shutter_preserves_raw_metrics(tmp_path: Path) -> None:
    rows = captures(tmp_path)
    rows["c1"].update(eligible=False, issues=["capture crossed phases"])
    result = measure(tmp_path, rows)
    assert result["status"] == "incomplete" and not result["exact"]
    assert len(result["pairs"]) == 15 and all(r["ae"] == 0 for r in result["pairs"])
    assert result["distributions"]["cross"]["eligibleCount"] == 6
    assert any("crossed phases" in i for i in result["issues"])


@pytest.mark.parametrize("change", ["missing", "hash", "flat", "issues", "eligibility"])
def test_invalid_frame_cannot_establish_exactness(tmp_path: Path, change: str) -> None:
    rows = captures(tmp_path)
    if change == "missing":
        del rows["r2"]
    elif change == "hash":
        rows["r2"]["sha256"] = "0" * 64
    elif change == "flat":
        replace(tmp_path, rows, "r2", np.full((24, 32, 3), 255, np.uint8))
    elif change == "issues":
        rows["r2"]["issues"] = "unknown"
    else:
        del rows["r2"]["eligible"]
    result = measure(tmp_path, rows)
    assert result["status"] == "incomplete" and not result["exact"] and result["issues"]
    assert len(result["pairs"]) == (15 if change in ("flat", "eligibility") else 10)
    if change == "flat":
        assert result["frames"]["r2"]["available"]
        assert any(r["ae"] > 0 for r in result["pairs"])


@pytest.mark.parametrize("name", ["../escape.png", "/tmp/escape.png", "a/../../escape.png"])
def test_outside_paths_are_rejected(tmp_path: Path, name: str) -> None:
    rows = captures(tmp_path)
    rows["c1"]["file"] = name
    result = measure(tmp_path, rows)
    assert not result["frames"]["c1"]["available"]
    assert any("within the evidence" in issue for issue in result["issues"])


def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    rows = captures(tmp_path)
    (tmp_path / "link.png").symlink_to(tmp_path.parent / "elsewhere.png")
    rows["r1"]["file"] = "link.png"
    assert not measure(tmp_path, rows)["frames"]["r1"]["available"]


def test_duplicate_pixel_pairs_are_measured_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ui_clone.fast.repeat_frames as module

    rows = captures(tmp_path)
    pixels = np.array(Image.open(tmp_path / "c3.png"))
    pixels[0, 0] ^= 1
    replace(tmp_path, rows, "c3", pixels)
    original = module._metric
    count = []

    def observed(a: np.ndarray, b: np.ndarray) -> dict:
        count.append(1)
        return original(a, b)

    monkeypatch.setattr(module, "_metric", observed)
    assert len(measure(tmp_path, rows)["pairs"]) == 15
    assert len(count) == 2
