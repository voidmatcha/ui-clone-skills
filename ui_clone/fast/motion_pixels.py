"""Measure unchanged screenshot triplets without deriving motion acceptance."""

from __future__ import annotations

import hashlib
import math
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity


def _read(path: Path, width: int, height: int) -> tuple[np.ndarray, str]:
    raw = path.read_bytes()
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format != "PNG" or image.size != (width, height):
                raise ValueError(f"{path.name}: expected PNG at {width} x {height}")
            if getattr(image, "n_frames", 1) != 1 or image.mode not in ("RGB", "RGBA"):
                raise ValueError(f"{path.name}: expected static RGB or opaque RGBA")
            pixels = np.array(image)
            if image.mode == "RGBA" and np.any(pixels[:, :, 3] != 255):
                raise ValueError(f"{path.name}: transparent pixels cannot be compared")
            return pixels[:, :, :3].copy(), hashlib.sha256(raw).hexdigest()
    except OSError as exc:
        raise ValueError(f"{path.name}: invalid PNG screenshot") from exc


def _pairs(pixels: dict[str, np.ndarray]) -> dict[str, Any]:
    for side in ("a", "b"):
        if np.all(pixels[side] == pixels[side][0, 0]):
            raise ValueError(f"reference {side}: constant image provides no visual evidence")
    result: dict[str, Any] = {}
    for first, second in (("a", "b"), ("a", "c"), ("b", "c")):
        left, right = pixels[first], pixels[second]
        changed = np.any(left != right, axis=-1)
        ae = int(np.count_nonzero(changed))
        if not ae:
            result[first + second] = {"ae": 0, "ssim": 1.0, "bbox": None}
            continue
        ys, xs = np.nonzero(changed)
        score = structural_similarity(left, right, channel_axis=-1, data_range=255)
        if not isinstance(score, float | np.floating):
            raise ValueError("Expected a scalar SSIM without an image or gradient")
        ssim = float(score)
        if not math.isfinite(ssim):
            raise ValueError("SSIM returned a non-finite value")
        result[first + second] = {
            "ae": ae,
            "ssim": ssim,
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
        }
    return result


def compare_triplet(
    paths: dict[str, Path],
    width: int,
    height: int,
    crop: tuple[int, int, int, int] | None = None,
) -> dict[str, Any]:
    """Compare two references and one candidate at original RGB resolution.

    The caller supplies an observed geometric crop, with exclusive right and
    bottom bounds. Crop difference boxes are relative to that crop. SSIM uses
    its standard 7-pixel window. References and crops must contain variation.
    PNG byte hashes bind each measurement to the original screenshot file.
    Exactness requires zero changed pixels in every pair, including repeats.
    """
    if set(paths) != {"a", "b", "c"}:
        raise ValueError("expected exactly reference a, reference b and candidate c")
    if any(type(n) is not int or n < 7 or n > 10000 for n in (width, height)):
        raise ValueError("width and height must be integers in 7..10000")
    if width * height > 40_000_000:
        raise ValueError("screenshot exceeds the 40-megapixel diagnostic limit")
    if crop is not None:
        if not isinstance(crop, tuple) or len(crop) != 4 or any(type(n) is not int for n in crop):
            raise ValueError("crop must contain four integer bounds")
        x, y, right, bottom = crop
        if not (0 <= x < right <= width and 0 <= y < bottom <= height):
            raise ValueError("crop must be nonempty and within the screenshot")
        if right - x < 7 or bottom - y < 7:
            raise ValueError("crop must be at least 7 x 7 for SSIM")
    pixels: dict[str, np.ndarray] = {}
    hashes = {}
    for side in ("a", "b", "c"):
        pixels[side], hashes[side] = _read(paths[side], width, height)
    pairs = _pairs(pixels)
    crop_result = None
    if crop is not None:
        x, y, right, bottom = crop
        regions = {side: image[y:bottom, x:right] for side, image in pixels.items()}
        crop_pairs = _pairs(regions)
        crop_result = {
            "rect": list(crop),
            "pairs": crop_pairs,
            "rgbSha256": {k: hashlib.sha256(v.tobytes()).hexdigest() for k, v in regions.items()},
            "exact": all(pair["ae"] == 0 for pair in crop_pairs.values()),
        }
    return {
        "pairs": pairs,
        "sha256": hashes,
        "rgbSha256": {k: hashlib.sha256(v.tobytes()).hexdigest() for k, v in pixels.items()},
        "exact": all(pair["ae"] == 0 for pair in pairs.values()),
        "crop": crop_result,
    }
