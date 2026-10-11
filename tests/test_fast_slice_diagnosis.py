from pathlib import Path

import numpy as np
from PIL import Image

from ui_clone.fast.slice_diagnosis import diagnose_pair


def _save(path: Path, pixels: np.ndarray) -> Path:
    Image.fromarray(pixels.astype(np.uint8)).save(path)
    return path


def test_subtle_background_difference_is_visible_without_displacement(tmp_path: Path) -> None:
    ref = np.full((120, 120, 3), (14, 20, 22), dtype=np.uint8)
    impl = np.zeros_like(ref)
    ref[40:60, 40:70] = impl[40:60, 40:70] = 255
    result = diagnose_pair(_save(tmp_path / "ref.png", ref), _save(tmp_path / "impl.png", impl))
    assert result["backgroundMismatchHint"] is True
    assert result["dominantColors"]["reference"]["rgb"] == [14, 20, 22]
    assert result["verticalAlignment"]["status"] == "no-strong-hint"
    assert result["verticalAlignment"]["referenceCropTop"] == 0
    assert result["diagnosticOnly"] is True
    assert "pass" not in result


def test_foreground_translation_recovers_offset_but_never_accepts_crop(tmp_path: Path) -> None:
    ref = np.full((120, 120, 3), 255, dtype=np.uint8)
    ref[40:50, 20:80] = (10, 40, 80)
    ref[65:90, 70:100] = (180, 30, 10)
    impl = np.full_like(ref, 255)
    impl[:-19] = ref[19:]
    result = diagnose_pair(_save(tmp_path / "ref.png", ref), _save(tmp_path / "impl.png", impl))
    alignment = result["verticalAlignment"]
    assert alignment["status"] == "displacement-hint"
    assert alignment["referenceCropTop"] == 19
    assert alignment["foregroundMatchAligned"] == 1
    assert alignment["foregroundMatchBefore"] < 0.7


def test_blank_overlap_cannot_establish_alignment(tmp_path: Path) -> None:
    pixels = np.zeros((100, 100, 3), dtype=np.uint8)
    ref = _save(tmp_path / "ref.png", pixels)
    impl = _save(tmp_path / "impl.png", pixels)
    assert diagnose_pair(ref, impl)["verticalAlignment"]["status"] == "insufficient-foreground"
    assert ref.read_bytes() == impl.read_bytes()


def test_dimensions_are_not_resized_for_diagnosis(tmp_path: Path) -> None:
    ref = _save(tmp_path / "ref.png", np.zeros((100, 100, 3)))
    impl = _save(tmp_path / "impl.png", np.zeros((101, 100, 3)))
    assert diagnose_pair(ref, impl)["status"] == "incompatible-dimensions"
