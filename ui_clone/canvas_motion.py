"""canvas_motion.py — reference-vs-impl "motion character" parity for large
WebGL/2D canvas regions.

Motivating gap (see ui_clone.clonability.detect_canvas / ui_clone.section_palette):
the FEConf incident (an animated blue-streak WebGL hero reimplemented as a
static pink 2D gradient) is now caught structurally by section_palette's
palette-parity check, but only when the canvas participates in the normal
section-compare pixel/dssim flow. There was never a reference capture of the
canvas's OWN motion (does it animate at all, how much, what colors) to check
the impl against directly — section_palette only ever compares single
still-frame crops. This module adds that: a compact "motion character"
summary derived from a short frame sequence (dominant palette per frame,
reused from ui_clone.section_palette; mean frame-to-frame grayscale delta;
an animates boolean) plus a verdict comparing an impl's summary+region against
the reference's.

Deliberately NOT a replay/re-render system (no Spector.js, no GL capture) —
this treats the canvas as an opaque pixel region and asks only: does it move,
how much, and what colors does it cycle through. That is enough to catch the
"replaced with something static/wrong-colored" failure class without taking
on frame-accurate WebGL reproduction.
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ui_clone.section_palette import (
    Palette,
    PaletteColor,
    dominant_colors_from_path,
    palette_verdict,
    srgb_to_lab,
)

# ── tunables ─────────────────────────────────────────────────────────────

# Mean frame-to-frame grayscale delta (0-255 scale, on a small thumbnail)
# above which a frame sequence is considered "animating". Calibrated well
# above thumbnail/PNG re-encode noise on a truly static capture (observed
# ~0.1-0.5) and well below a genuine color-cycling shader or moving streak
# (tens of units) — see tests/test_canvas_motion.py for the synthetic
# calibration fixtures.
MOTION_DELTA_ANIMATES_THRESHOLD_DEFAULT = 1.5

# A pixel that changes by more than this (0-255, full resolution) between two
# frames counts as movement. It sits above re-encode noise and still sees a thin
# line that the mean over a thumbnail loses.
PIXEL_CHANGE_THRESHOLD = 16

# Thumbnail size used for the frame-to-frame delta measurement. Independent
# of section_palette's PALETTE_THUMBNAIL_DEFAULT (that one drives color
# quantization quality; this one drives motion-magnitude noise floor) but
# small for the same reason: speed, and antialiasing/compression noise
# averages out at low resolution instead of dominating the signal.
MOTION_DELTA_THUMBNAIL_DEFAULT = 64

# Region placement/size tolerance, as a fraction of viewport width/height,
# when comparing an impl canvas's geometry to the reference's recorded
# region. Generous enough to absorb a few px of layout jitter between
# independent loads, tight enough to still catch "wrong section" placement.
REGION_TOL_FRAC_DEFAULT = 0.15

# Reference capture / clonability area gate: a canvas must cover at least
# this fraction of the 1440x900 reference viewport to be treated as a
# large surface worth a dedicated motion-character capture. Mirrors
# ui_clone.clonability._CANVAS_2D_MIN_AREA_RATIO so "large" means the same
# thing in the clonability report and in this reference-capture path.
CANVAS_LARGE_AREA_RATIO_DEFAULT = 0.25


def frame_delta(
    path_a: str | Path,
    path_b: str | Path,
    *,
    thumbnail: int = MOTION_DELTA_THUMBNAIL_DEFAULT,
) -> float:
    """Mean absolute grayscale delta between two frames, 0-255 scale.

    Local PIL import matches ui_clone.section_palette's style — callers that
    never touch an image pay nothing at import time.
    """
    from PIL import Image, ImageChops, ImageStat

    with Image.open(path_a) as raw_a, Image.open(path_b) as raw_b:
        gray_a = raw_a.convert("L")
        gray_b = raw_b.convert("L")
        gray_a.thumbnail((thumbnail, thumbnail))
        gray_b.thumbnail((thumbnail, thumbnail))
        size = (min(gray_a.width, gray_b.width), min(gray_a.height, gray_b.height))
        if size[0] <= 0 or size[1] <= 0:
            return 0.0
        gray_a = gray_a.resize(size)
        gray_b = gray_b.resize(size)
        diff = ImageChops.difference(gray_a, gray_b)
        (mean,) = ImageStat.Stat(diff).mean
    return float(mean)


def pixels_change(path_a: str | Path, path_b: str | Path) -> bool:
    """Whether any single pixel visibly differs between two frames."""
    from PIL import Image, ImageChops

    with Image.open(path_a) as raw_a, Image.open(path_b) as raw_b:
        gray_a, gray_b = raw_a.convert("L"), raw_b.convert("L")
        if gray_a.size != gray_b.size:
            return True
        histogram = ImageChops.difference(gray_a, gray_b).histogram()
    return any(histogram[PIXEL_CHANGE_THRESHOLD + 1:])


def palette_to_json(palette: Palette) -> list[dict[str, Any]]:
    """Compact JSON-serializable form: rgb + weight only. Lab is recomputed
    on load (srgb_to_lab is cheap and deterministic), so the sidecar file
    doesn't carry redundant derived floats."""
    return [{"rgb": list(color.rgb), "weight": color.weight} for color in palette]


def palette_from_json(data: Any) -> Palette:
    out: Palette = []
    if not isinstance(data, list):
        return out
    for item in data:
        if not isinstance(item, dict):
            continue
        rgb_raw = item.get("rgb")
        if not isinstance(rgb_raw, list) or len(rgb_raw) != 3:
            continue
        rgb = (int(rgb_raw[0]), int(rgb_raw[1]), int(rgb_raw[2]))
        weight = float(item.get("weight", 0.0) or 0.0)
        out.append(PaletteColor(rgb=rgb, lab=srgb_to_lab(rgb), weight=weight))
    return out


def motion_summary_from_paths(
    paths: Sequence[str | Path],
    *,
    k: int = 6,
    palette_thumbnail: int = 128,
    delta_thumbnail: int = MOTION_DELTA_THUMBNAIL_DEFAULT,
    animate_threshold: float = MOTION_DELTA_ANIMATES_THRESHOLD_DEFAULT,
) -> dict[str, Any]:
    """Build a compact motion-character summary from a frame sequence on
    disk (ordered oldest-to-newest). Returns a JSON-serializable dict:
    ``{frameCount, meanFrameDelta, animates, changes, palettes: [...]}``.
    ``changes`` is true when any pixel moved, even too little for ``animates``.
    """
    frames = [Path(p) for p in paths if Path(p).is_file()]
    palettes = [
        dominant_colors_from_path(p, k=k, thumbnail=palette_thumbnail) for p in frames
    ]
    deltas = [
        frame_delta(frames[i], frames[i + 1], thumbnail=delta_thumbnail)
        for i in range(len(frames) - 1)
    ]
    mean_delta = sum(deltas) / len(deltas) if deltas else 0.0
    return {
        "frameCount": len(frames),
        "meanFrameDelta": mean_delta,
        "animates": mean_delta > animate_threshold,
        "changes": any(pixels_change(a, b) for a, b in zip(frames, frames[1:], strict=False)),
        "palettes": [palette_to_json(p) for p in palettes],
    }


def region_matches(
    ref_region: dict[str, Any],
    impl_region: dict[str, Any] | None,
    *,
    tol: float = REGION_TOL_FRAC_DEFAULT,
) -> tuple[bool, str]:
    """Compare canvas placement/size, expressed as fractions of viewport
    width/height so a differently-sized impl viewport is still comparable."""
    if impl_region is None:
        return False, "impl canvas region missing — no qualifying canvas found in impl"
    keys = ("xFrac", "yFrac", "wFrac", "hFrac")
    try:
        deltas = {key: abs(float(ref_region[key]) - float(impl_region[key])) for key in keys}
    except (KeyError, TypeError, ValueError):
        return False, "impl canvas region malformed — missing xFrac/yFrac/wFrac/hFrac"
    worst_key = max(deltas, key=lambda key: deltas[key])
    if deltas[worst_key] > tol:
        return False, (
            "impl canvas region placement/size mismatch: "
            f"ref={_fmt_region(ref_region)} impl={_fmt_region(impl_region)} "
            f"({worst_key} delta {deltas[worst_key]:.3f} > tol {tol:g})"
        )
    return True, f"region within tolerance ({worst_key} delta {deltas[worst_key]:.3f} <= {tol:g})"


def _fmt_region(region: dict[str, Any]) -> str:
    return (
        f"(x={region.get('xFrac', 0):.2f},y={region.get('yFrac', 0):.2f},"
        f"w={region.get('wFrac', 0):.2f},h={region.get('hFrac', 0):.2f})"
    )


def motion_verdict(
    ref_summary: dict[str, Any],
    impl_summary: dict[str, Any],
    *,
    ref_region: dict[str, Any] | None = None,
    impl_region: dict[str, Any] | None = None,
    region_tol: float = REGION_TOL_FRAC_DEFAULT,
    palette_margin_mult: float | None = None,
    palette_floor: float | None = None,
    palette_join_distance: float | None = None,
) -> tuple[str, str]:
    """Verdict for an impl canvas region against the reference's recorded
    motion character. Returns ``(status, reason)``, status in
    {"pass", "fail"}. Checks, in order (first failure wins):

    1. Region placement/size (only when both regions are supplied).
    2. Animates-or-not parity (static ref + animating impl, or vice versa).
    3. Palette parity — reuses ui_clone.section_palette.palette_verdict, so
       an impl frame matching ANY ref frame's palette (not just the first)
       passes, same tolerance semantics as the section-compare palette gate.
    """
    if ref_region is not None or impl_region is not None:
        ok, reason = region_matches(ref_region or {}, impl_region, tol=region_tol)
        if not ok:
            return "fail", reason

    ref_animates = bool(ref_summary.get("animates"))
    impl_animates = bool(impl_summary.get("animates"))
    if ref_animates != impl_animates:
        return "fail", (
            "motion-character mismatch: "
            f"ref animates={ref_animates} (meanFrameDelta="
            f"{ref_summary.get('meanFrameDelta', 0):.2f}) vs impl animates={impl_animates} "
            f"(meanFrameDelta={impl_summary.get('meanFrameDelta', 0):.2f})"
        )

    ref_palettes = [palette_from_json(p) for p in ref_summary.get("palettes") or []]
    ref_palettes = [p for p in ref_palettes if p]
    impl_palettes = [palette_from_json(p) for p in impl_summary.get("palettes") or []]
    impl_palettes = [p for p in impl_palettes if p]
    if not ref_palettes:
        return "fail", "no ref canvas frames captured — cannot verify motion character"
    if not impl_palettes:
        return "fail", "no impl canvas frames captured — cannot verify motion character"

    kwargs: dict[str, Any] = {}
    if palette_margin_mult is not None:
        kwargs["margin_mult"] = palette_margin_mult
    if palette_floor is not None:
        kwargs["floor"] = palette_floor
    if palette_join_distance is not None:
        kwargs["join_distance"] = palette_join_distance
    for impl_palette in impl_palettes:
        status, reason = palette_verdict(ref_palettes, impl_palette, **kwargs)
        if status == "fail":
            return "fail", reason
    if ref_summary.get("changes") is True and impl_summary.get("changes") is False:
        return "incomplete", (
            "UNMEASURABLE: the reference canvas changes by too little to compare and the "
            "implementation did not change at all, so a frozen canvas cannot be ruled out"
        )
    return "pass", (
        f"canvas motion character matches: animates={ref_animates}, "
        f"{len(impl_palettes)} impl frame(s) within palette parity of "
        f"{len(ref_palettes)} ref frame(s)"
    )


def region_fraction(
    rect: dict[str, Any], *, viewport_w: float, viewport_h: float
) -> dict[str, float]:
    """Convert a pixel {x,y,width,height} rect to viewport-fraction form."""
    vw = float(viewport_w) or 1.0
    vh = float(viewport_h) or 1.0
    return {
        "xFrac": float(rect.get("x", 0.0)) / vw,
        "yFrac": float(rect.get("y", 0.0)) / vh,
        "wFrac": float(rect.get("width", 0.0)) / vw,
        "hFrac": float(rect.get("height", 0.0)) / vh,
    }
