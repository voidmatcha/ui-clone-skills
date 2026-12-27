"""ui_clone.fast.qa_compare — Fast QA: pixel and SSIM comparison of two saved slices, with GPU regions masked.

Nothing here talks to a browser.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from ui_clone.metrics import multiscale_ssim

DEFAULT_SLICE_THRESHOLD = 0.03
DEFAULT_SSIM_THRESHOLD = 0.90
SELF_CAL_DIFF_MARGIN = 0.005
SELF_CAL_SSIM_MARGIN = 0.01
# A wildly unstable reference is unmeasurable, not a license to widen the
# clone threshold without bound.
SELF_CAL_MAX_DIFF = 0.25
SELF_CAL_MIN_SSIM = 0.70

# pixelmatch-style per-pixel normalized-RGB-distance threshold (0-1 scale);
# matches ui_clone.comparative_bench.scorer's DEFAULT_PIXEL_THRESHOLD (~10%
# fuzz) so anti-aliasing/subpixel-font noise doesn't register as a diff.
PIXEL_FUZZ = 0.10

# Reference bbox/section coordinates in recon.json are captured at this
# width (see recon's own docstring/contract) — section-height parity by
# selector is therefore only meaningful at this width.
REFERENCE_BBOX_WIDTH = 1440
MASK_COLOR = (0, 0, 0)


# --------------------------------------------------------------------------
# GPU-region masking
# --------------------------------------------------------------------------


def gpu_rects_for_slice(
    gpu_surfaces: list[dict[str, Any]],
    *,
    width: int,
    scroll_offset: float,
    viewport_height: int,
    reference_width: int = REFERENCE_BBOX_WIDTH,
) -> list[tuple[int, int, int, int]]:
    """Project recon's 1440px-document-coordinate GPU bboxes into this
    width/scroll-offset slice's pixel space, clipped to the viewport.
    Returns (x0, y0, x1, y1) pixel rects ready for ImageDraw."""
    scale = width / float(reference_width or REFERENCE_BBOX_WIDTH)
    rects: list[tuple[int, int, int, int]] = []
    for surface in gpu_surfaces:
        bbox = surface.get("bbox") if isinstance(surface, dict) else None
        if not isinstance(bbox, dict):
            continue
        try:
            x = float(bbox.get("x", 0.0)) * scale
            y = float(bbox.get("y", 0.0)) * scale
            w = float(bbox.get("width", 0.0)) * scale
            h = float(bbox.get("height", 0.0)) * scale
        except (TypeError, ValueError):
            continue
        if surface.get("fixed"):
            # A fixed/sticky surface stays at its viewport position while its
            # section scrolls: mask it in every slice inside that section.
            span = surface.get("range") if isinstance(surface.get("range"), dict) else None
            if span is None:
                continue
            try:
                top = float(span.get("top", 0.0)) * scale
                bottom = float(span.get("bottom", 0.0)) * scale
            except (TypeError, ValueError):
                continue
            if not (top <= scroll_offset < bottom):
                continue
            y0 = y
        else:
            y0 = y - scroll_offset
        y1 = y0 + h
        cy0 = max(0.0, y0)
        cy1 = min(float(viewport_height), y1)
        if cy1 <= cy0 or w <= 0:
            continue
        cx0 = max(0.0, x)
        cx1 = min(float(width), x + w)
        if cx1 <= cx0:
            continue
        rects.append((int(cx0), int(cy0), int(cx1), int(cy1)))
    return rects


def paint_mask(image: Image.Image, rects: list[tuple[int, int, int, int]], color: tuple[int, int, int] = MASK_COLOR) -> Image.Image:
    """Paint solid rects (GPU regions) onto a COPY of ``image`` so masked
    regions never contribute to the pixel/SSIM diff. Both sides must be
    painted identically or the mask itself becomes a false diff."""
    out = image.convert("RGB").copy()
    if rects:
        draw = ImageDraw.Draw(out)
        for x0, y0, x1, y1 in rects:
            draw.rectangle([x0, y0, max(x0, x1 - 1), max(y0, y1 - 1)], fill=color)
    return out


# --------------------------------------------------------------------------
# slice diff
# --------------------------------------------------------------------------


def pixel_diff_fraction(a: np.ndarray, b: np.ndarray, threshold: float = PIXEL_FUZZ) -> float:
    """pixelmatch-style per-pixel normalized-RGB-distance fraction. Shapes
    must match (both slices are captured at the same viewport size)."""
    if a.shape != b.shape:
        raise ValueError(f"shape mismatch: {a.shape} vs {b.shape}")
    diff = a.astype(np.float64) - b.astype(np.float64)
    dist = np.sqrt(np.sum(diff * diff, axis=-1)) / np.sqrt(3.0)
    different = dist > threshold
    return float(np.count_nonzero(different)) / float(different.size)


def _rgb_comparison(ref: Image.Image, other: Image.Image) -> dict[str, Any]:
    """Compare native RGB values in the supplied pair before masking or resizing."""
    if ref.size != other.size:
        return {"status": "size-mismatch", "identical": False, "changedPixels": None,
                "refSize": list(ref.size), "otherSize": list(other.size)}
    # Subtract in signed space so a one-level change cannot wrap to 255.
    delta = np.asarray(ref.convert("RGB"), dtype=np.int16) - np.asarray(other.convert("RGB"))
    np.abs(delta, out=delta)
    maximum = int(delta.max())
    changed = int(np.count_nonzero(delta.any(axis=2))) if maximum else 0
    return {"status": "compared", "identical": changed == 0, "changedPixels": changed,
            "totalPixels": ref.width * ref.height, "maxChannelDelta": maximum}


def _slice_ssim(ref: Path, other: Path) -> float:
    """Reject invalid evidence before calibration, thresholding or display rounding."""
    score = multiscale_ssim(ref, other)
    if not -1.0 <= score <= 1.0:
        raise ValueError(f"Invalid slice SSIM: {score}")
    return score


def compare_slice(
    ref_image: Image.Image,
    impl_image: Image.Image,
    *,
    calibration_image: Image.Image | None = None,
    gpu_rects: list[tuple[int, int, int, int]],
    slice_threshold: float,
    ssim_threshold: float,
    ref_out: Path,
    impl_out: Path,
    diff_out: Path,
) -> dict[str, Any]:
    """Mask GPU regions identically on both sides, diff the rest, and
    persist the masked ref/impl/diff PNGs (worst-slice evidence)."""
    ref_masked = paint_mask(ref_image, gpu_rects)
    impl_masked = paint_mask(impl_image, gpu_rects)
    if ref_masked.size != impl_masked.size:
        impl_masked = impl_masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
    ref_arr = np.asarray(ref_masked, dtype=np.float32) / 255.0
    impl_arr = np.asarray(impl_masked, dtype=np.float32) / 255.0
    diff_fraction = pixel_diff_fraction(ref_arr, impl_arr)

    ref_out.parent.mkdir(parents=True, exist_ok=True)
    impl_out.parent.mkdir(parents=True, exist_ok=True)
    diff_out.parent.mkdir(parents=True, exist_ok=True)
    ref_masked.save(ref_out)
    impl_masked.save(impl_out)
    diff_img = Image.fromarray((np.abs(ref_arr - impl_arr) * 255.0).astype(np.uint8))
    diff_img.save(diff_out)

    ssim = _slice_ssim(ref_out, impl_out)
    effective_slice_threshold = slice_threshold
    effective_ssim_threshold = ssim_threshold
    calibration: dict[str, Any] | None = None
    if calibration_image is not None:
        calibration_masked = paint_mask(calibration_image, gpu_rects)
        if calibration_masked.size != ref_masked.size:
            calibration_masked = calibration_masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
        calibration_arr = np.asarray(calibration_masked, dtype=np.float32) / 255.0
        calibration_diff = pixel_diff_fraction(ref_arr, calibration_arr)
        calibration_path = ref_out.with_name(ref_out.stem + "-selfcal.png")
        calibration_masked.save(calibration_path)
        calibration_ssim = _slice_ssim(ref_out, calibration_path)
        measurable = calibration_diff <= SELF_CAL_MAX_DIFF and calibration_ssim >= SELF_CAL_MIN_SSIM
        effective_slice_threshold = max(slice_threshold, calibration_diff + SELF_CAL_DIFF_MARGIN)
        effective_ssim_threshold = min(ssim_threshold, calibration_ssim - SELF_CAL_SSIM_MARGIN)
        calibration = {
            "diffFraction": round(calibration_diff, 4),
            "ssim": calibration_ssim,
            "rgbComparison": _rgb_comparison(ref_image, calibration_image),
            "pass": measurable,
            "source": "sameSession",
            "path": str(calibration_path),
        }
    else:
        # Low-level callers may use compare_slice for deterministic fixture
        # math. The production capture path always supplies a second reference
        # image and records the calibration block.
        measurable = True
    passed = (
        measurable
        and diff_fraction <= effective_slice_threshold
        and ssim >= effective_ssim_threshold
    )
    widened = passed and (diff_fraction > slice_threshold or ssim < ssim_threshold)
    return {
        "diffFraction": round(diff_fraction, 4),
        "ssim": ssim,
        "rgbComparison": _rgb_comparison(ref_image, impl_image),
        "pass": passed,
        "widened": widened,
        "selfCalibration": calibration,
        "effectiveSliceThreshold": round(effective_slice_threshold, 4),
        "effectiveSsimThreshold": effective_ssim_threshold,
        "refPath": str(ref_out),
        "implPath": str(impl_out),
        "diffPath": str(diff_out),
    }
