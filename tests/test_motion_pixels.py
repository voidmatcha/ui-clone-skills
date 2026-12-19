"""Raw motion frames retain small differences and invalid evidence fails closed."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast.motion_pixels import compare_triplet


def triplet(tmp_path: Path, candidate: np.ndarray | None = None) -> dict[str, Path]:
    pixels = np.random.default_rng(42).integers(0, 256, (24, 32, 3), dtype=np.uint8)
    paths = {side: tmp_path / f"{side}.png" for side in "abc"}
    for side, file in paths.items():
        Image.fromarray(candidate if side == "c" and candidate is not None else pixels).save(file)
    return paths


def test_identical_triplet_preserves_raw_files_and_exactness(tmp_path: Path) -> None:
    paths = triplet(tmp_path)
    before = {k: f.read_bytes() for k, f in paths.items()}
    result = compare_triplet(paths, 32, 24, (4, 5, 19, 20))
    assert result["exact"] and result["crop"]["exact"]
    assert result["crop"]["rect"] == [4, 5, 19, 20]
    for pair in result["pairs"].values():
        assert pair == {"ae": 0, "ssim": 1.0, "bbox": None}
    for k, f in paths.items():
        assert result["sha256"][k] == hashlib.sha256(before[k]).hexdigest()
        assert f.read_bytes() == before[k]
    json.dumps(result, allow_nan=False)


def test_one_channel_unit_is_retained_without_rounding(tmp_path: Path) -> None:
    paths = triplet(tmp_path)
    arr = np.array(Image.open(paths["c"]))
    arr[10, 12, 0] ^= 1
    Image.fromarray(arr).save(paths["c"])
    result = compare_triplet(paths, 32, 24, (4, 5, 19, 20))
    assert not result["exact"] and not result["crop"]["exact"]
    assert result["pairs"]["ab"]["ae"] == 0
    for pair in ("ac", "bc"):
        assert result["pairs"][pair]["ae"] == 1
        assert result["pairs"][pair]["bbox"] == [12, 10, 13, 11]
        assert result["crop"]["pairs"][pair]["bbox"] == [8, 5, 9, 6]
        assert 0.999 < result["pairs"][pair]["ssim"] < 1


def test_repeat_disagreement_prevents_exact_candidate_match(tmp_path: Path) -> None:
    paths = triplet(tmp_path)
    arr = np.array(Image.open(paths["b"]))
    arr[4, 5] = 0
    Image.fromarray(arr).save(paths["b"])
    result = compare_triplet(paths, 32, 24)
    assert not result["exact"]
    assert result["pairs"]["ac"]["ae"] == 0
    assert result["pairs"]["ab"]["ae"] == result["pairs"]["bc"]["ae"] == 1


def test_one_pixel_shift_of_textured_target_fails(tmp_path: Path) -> None:
    paths = triplet(tmp_path)
    Image.fromarray(np.roll(np.array(Image.open(paths["c"])), 1, axis=1)).save(paths["c"])
    result = compare_triplet(paths, 32, 24)
    assert not result["exact"] and result["pairs"]["ac"]["ae"] == 32 * 24
    assert result["pairs"]["ac"]["ssim"] < 0.5


@pytest.mark.parametrize("side", ["a", "b"])
def test_flat_reference_cannot_certify_blank_region(tmp_path: Path, side: str) -> None:
    paths = triplet(tmp_path)
    Image.new("RGB", (32, 24), "white").save(paths[side])
    with pytest.raises(ValueError, match="constant"):
        compare_triplet(paths, 32, 24)


def test_flat_crop_is_unmeasurable_even_when_viewport_has_detail(tmp_path: Path) -> None:
    paths = triplet(tmp_path)
    for file in paths.values():
        arr = np.array(Image.open(file))
        arr[4:16, 5:17] = 200
        Image.fromarray(arr).save(file)
    with pytest.raises(ValueError, match="constant"):
        compare_triplet(paths, 32, 24, (5, 4, 17, 16))


def test_blank_candidate_is_a_measured_failure(tmp_path: Path) -> None:
    paths = triplet(tmp_path, np.zeros((24, 32, 3), dtype=np.uint8))
    result = compare_triplet(paths, 32, 24)
    assert not result["exact"] and result["pairs"]["ac"]["ae"] == 32 * 24


@pytest.mark.parametrize(
    "crop",
    [
        (-1, 0, 8, 8),
        (0, 0, 33, 8),
        (0, 0, 8, 25),
        (8, 0, 8, 8),
        (0, 0, 6, 8),
        (0, 0, 8, 6),
        (False, 0, 8, 8),
        (0.5, 0, 8, 8),
    ],
)
def test_invalid_crop_fails_before_measurement(tmp_path: Path, crop: tuple) -> None:
    with pytest.raises(ValueError, match="crop"):
        compare_triplet(triplet(tmp_path), 32, 24, crop)


@pytest.mark.parametrize("size", [(True, 24), (6, 24), (32, 0), (10001, 24), (10000, 10000)])
def test_unsupported_dimensions_are_bounded(tmp_path: Path, size: tuple) -> None:
    with pytest.raises(ValueError):
        compare_triplet(triplet(tmp_path), *size)


@pytest.mark.parametrize("defect", ["size", "transparent", "gray", "invalid", "jpeg", "animated"])
def test_invalid_screenshot_cannot_return_a_score(tmp_path: Path, defect: str) -> None:
    paths = triplet(tmp_path)
    file = paths["c"]
    if defect == "size":
        Image.new("RGB", (30, 24)).save(file)
    elif defect == "transparent":
        Image.new("RGBA", (32, 24), (1, 2, 3, 254)).save(file)
    elif defect == "gray":
        Image.new("L", (32, 24)).save(file)
    elif defect == "invalid":
        file.write_bytes(b"not a PNG")
    elif defect == "jpeg":
        Image.new("RGB", (32, 24)).save(file, format="JPEG")
    else:
        Image.new("RGB", (32, 24), "red").save(
            file,
            save_all=True,
            append_images=[Image.new("RGB", (32, 24), "blue")],
            duration=100,
        )
    with pytest.raises(ValueError):
        compare_triplet(paths, 32, 24)


def test_missing_or_extra_side_is_invalid(tmp_path: Path) -> None:
    paths = triplet(tmp_path)
    with pytest.raises(ValueError, match="exactly"):
        compare_triplet({"a": paths["a"], "b": paths["b"]}, 32, 24)
    with pytest.raises(ValueError, match="exactly"):
        compare_triplet({**paths, "d": paths["a"]}, 32, 24)


def test_nonfinite_ssim_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = triplet(tmp_path, np.zeros((24, 32, 3), dtype=np.uint8))
    monkeypatch.setattr(
        "ui_clone.fast.motion_pixels.structural_similarity", lambda *_a, **_k: float("nan")
    )
    with pytest.raises(ValueError, match="non-finite"):
        compare_triplet(paths, 32, 24)


def test_unexpected_ssim_tuple_is_unmeasurable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = triplet(tmp_path, np.zeros((24, 32, 3), dtype=np.uint8))
    monkeypatch.setattr(
        "ui_clone.fast.motion_pixels.structural_similarity", lambda *_a, **_k: (1.0, None)
    )
    with pytest.raises(ValueError, match="scalar SSIM"):
        compare_triplet(paths, 32, 24)
