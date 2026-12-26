"""ui_clone.fast.qa_calibration — Fast QA: grade failed slices against independent reloads of the reference.

Holds the noise-bound margins and the reload samples for the stochastic envelope.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ui_clone.fast import checker_limits, frame_uniformity
from ui_clone.fast.checker_limits import (
    failed_reference_calibration as failed_reference_calibration,
)
from ui_clone.fast.qa_browser import (
    VARIANT_MATCH_DISTANCE,
    _reload,
    _scroll_to,
    install_gpu_toggle,
    set_gpu_hidden,
    wait_intro_settle,
)
from ui_clone.fast.qa_compare import (
    SELF_CAL_DIFF_MARGIN,
    SELF_CAL_MAX_DIFF,
    SELF_CAL_MIN_SSIM,
    SELF_CAL_SSIM_MARGIN,
    _slice_ssim,
    paint_mask,
    pixel_diff_fraction,
)
from ui_clone.fast.qa_page_state import (
    _geometry_delta,
    _geometry_only_pairs,
    _image_observed_screenshot,
    geometry_only_delta,
)
from ui_clone.fast.qa_slice import GPU_SLICE_SSIM_THRESHOLD, wait_slice_settled

# Same-session self-calibration cannot see per-load randomness (random tilt or
# scatter, time-based animation): both frames come from one page load. A row
# that fails while that calibration left the thresholds untouched is re-judged
# against a frame from an independent reload of the reference. The row becomes
# "noise-bound" (neither pass nor fail) only when the clone differs from the
# reference NO MORE than the reference differs from its own reload, within
# these margins; anything worse stays a FAIL.
# Independent reloads per width; rows are judged against the worst sample.
RELOAD_SAMPLES_DEFAULT = 3
NOISE_BOUND_DIFF_MARGIN = SELF_CAL_DIFF_MARGIN
NOISE_BOUND_SSIM_MARGIN = SELF_CAL_SSIM_MARGIN
NOISE_BOUND_PALETTE_MARGIN = 2.0
# Stochastic widths (reference reload variance comparable to clone-vs-ref on a
# clear majority of reload-measured rows) get a separate aggregate envelope
# verdict. All its constants (active-slice floor, comparable ratio, majority,
# quantiles, relative margin, exceed-share cap) live in ui_clone.fast.stochastic.
# envelope-consistent is range-consistent, NOT frame-equal and NOT a pass.
# Envelope reloads cover every non-candidate slice, capped per width.
ENVELOPE_MAX_EXTRA_SLICES = 40
# The envelope verdict is OFF by default: on four real runs of one clone its
# status flipped between runs for the same width, so it is not stable enough to
# gate or inform decisions. Detection and source evidence are always on.
ENVELOPE_ENV = "UI_CLONE_QA_ENVELOPE"


def envelope_enabled() -> bool:
    return os.environ.get(ENVELOPE_ENV, "").strip().lower() in ("1", "true", "yes", "on")


# Geometry-only image-state differences (same asset names, bounds off by a few
# px) are graded against the reload's own geometry variation. Bounds are
# rounded to integer px per frame, so the margin covers one rounding step on
# each edge; the reload must itself move at least the minimum, otherwise the
# site shows no per-load geometry noise and the difference stays a FAIL.
NOISE_BOUND_GEOMETRY_MARGIN_PX = 2.0
NOISE_BOUND_GEOMETRY_MIN_VARIATION_PX = 2.0


def needs_independent_calibration(row: dict[str, Any], slice_threshold: float, ssim_threshold: float) -> bool:
    """True for a failing pixel-layer row whose same-session calibration was blind.

    Blind means the calibration frame did not widen either threshold, so it saw
    no per-load variance. Rows that fail for other reasons (capture failure,
    unstable reference, rendered/GPU layer, unverified media or image phase)
    are never eligible: noise-bound must not hide them.
    """
    if row.get("pass") is not False or row.get("diffFraction") is None or row.get("reason"):
        return False
    if (row.get("frameUniformity") or {}).get("reason") == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
        return False  # a flat clone slice over a reference with content is a clone failure candidate
    calibration = row.get("selfCalibration")
    if not isinstance(calibration, dict) or calibration.get("pass") is not True:
        return False
    if (row.get("rendered") or {}).get("pass") is False:
        return False
    if (row.get("mediaPhase") or {}).get("status") in ("visible-video-phase-unverified", "synced"):
        return False
    if (row.get("imagePhase") or {}).get("status") == "attribution-unverified" \
            and geometry_only_delta(row) is None:
        return False
    if not (Path(str(row.get("refPath"))).is_file() and Path(str(row.get("implPath"))).is_file()):
        return False
    widened = (
        float(row.get("effectiveSliceThreshold", slice_threshold)) > slice_threshold
        or float(row.get("effectiveSsimThreshold", ssim_threshold)) < ssim_threshold
    )
    return not widened


def reload_sample_count() -> int:
    """Independent reloads per width (UI_CLONE_QA_RELOAD_SAMPLES, default 3, minimum 1)."""
    try:
        return max(1, int(os.environ.get("UI_CLONE_QA_RELOAD_SAMPLES", str(RELOAD_SAMPLES_DEFAULT))))
    except ValueError:
        return RELOAD_SAMPLES_DEFAULT


def apply_independent_calibration(
    row: dict[str, Any],
    reload_image: Image.Image,
    *,
    slice_threshold: float,
    ssim_threshold: float,
    reload_images: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Single-sample form of apply_independent_calibration_samples."""
    return apply_independent_calibration_samples(
        row, [(reload_image, reload_images)], slice_threshold=slice_threshold,
        ssim_threshold=ssim_threshold,
    )


def apply_independent_calibration_samples(
    row: dict[str, Any],
    samples: list[tuple[Image.Image, dict[str, Any] | None]],
    *,
    slice_threshold: float,
    ssim_threshold: float,
    requested: int | None = None,
) -> dict[str, Any]:
    """Grade a failing row against the WORST of several independently reloaded ref frames.

    The row stays a fail unless every sample is measurable, the worst sample
    measurably varies from the first reference frame, AND the clone is within
    the margins of the worst variation on both diff and SSIM, in which case
    ``status`` becomes ``noise-bound``. A geometry-only unverified row
    additionally needs every sample's image pairing to be unambiguous, the
    largest sample geometry delta to reach the minimum variation, and the
    clone's delta to stay within it plus NOISE_BOUND_GEOMETRY_MARGIN_PX.
    ``pass`` is never set True here. ``requested`` records the intended sample
    count so a shortfall is auditable; grading needs at least one sample.
    """
    ref_path = Path(str(row["refPath"]))
    rects = [tuple(int(v) for v in rect) for rect in row.get("maskRects") or []]
    impl_diff = float(row["diffFraction"])
    impl_ssim = float(row["ssim"])
    impl_delta = geometry_only_delta(row)
    items: list[dict[str, Any]] = []
    paths: list[Path] = []
    for index, (reload_image, reload_images) in enumerate(samples):
        with Image.open(ref_path) as ref_masked:
            reload_masked = paint_mask(reload_image, rects)  # type: ignore[arg-type]
            if reload_masked.size != ref_masked.size:
                reload_masked = reload_masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
            ref_arr = np.asarray(ref_masked.convert("RGB"), dtype=np.float32) / 255.0
            reload_arr = np.asarray(reload_masked.convert("RGB"), dtype=np.float32) / 255.0
            cal_diff = pixel_diff_fraction(ref_arr, reload_arr)
        cal_path = ref_path.with_name(ref_path.stem + ("-reloadcal.png" if index == 0 else f"-reloadcal{index + 1}.png"))
        reload_masked.save(cal_path)
        paths.append(cal_path)
        item: dict[str, Any] = {"diffFraction": round(cal_diff, 4), "ssim": round(_slice_ssim(ref_path, cal_path), 4)}
        impl_path = Path(str(row.get("implPath")))
        if impl_path.is_file():
            with Image.open(impl_path) as impl_masked:
                impl_arr = np.asarray(impl_masked.convert("RGB"), dtype=np.float32) / 255.0
            if impl_arr.shape == reload_arr.shape:
                item["cloneDiff"] = round(pixel_diff_fraction(impl_arr, reload_arr), 4)
                item["cloneSsim"] = round(_slice_ssim(impl_path, cal_path), 4)
        if impl_delta is not None:
            reload_delta = None
            try:
                before = (reload_images or {})["before"]
                after = (reload_images or {})["after"]
                usable = (before.get("status") == "captured" and after.get("status") == "captured"
                          and not before.get("truncated") and before["images"] == after["images"])
                pairs = _geometry_only_pairs(row["imagePhase"]["ref"]["before"]["images"],
                                             before["images"]) if usable else None
            except (KeyError, TypeError, AttributeError):
                pairs = None
            if pairs:
                reload_delta = _geometry_delta(pairs)
            item["reloadDelta"] = reload_delta
        items.append(item)
    count = len(items)
    asked = max(requested or count, count)
    worst_diff = max((i["diffFraction"] for i in items), default=1.0)
    worst_ssim = min((i["ssim"] for i in items), default=0.0)
    worst = max(range(count), key=lambda i: items[i]["diffFraction"]) if count else 0
    measurable = count >= 1 and all(
        i["diffFraction"] <= SELF_CAL_MAX_DIFF and i["ssim"] >= SELF_CAL_MIN_SSIM for i in items)
    informative = worst_diff > slice_threshold or worst_ssim < ssim_threshold
    within_diff = impl_diff <= worst_diff + NOISE_BOUND_DIFF_MARGIN
    within_ssim = impl_ssim >= worst_ssim - NOISE_BOUND_SSIM_MARGIN
    geometry: dict[str, Any] | None = None
    geometry_ok = True
    if impl_delta is not None:
        deltas = [i.get("reloadDelta") for i in items]
        geometry = {"implDelta": impl_delta, "reloadDelta": None, "margin": NOISE_BOUND_GEOMETRY_MARGIN_PX,
                    "minVariation": NOISE_BOUND_GEOMETRY_MIN_VARIATION_PX,
                    "measurable": bool(deltas) and all(d is not None for d in deltas)}
        if geometry["measurable"]:
            geometry["reloadDelta"] = max(d for d in deltas if d is not None)
        geometry_ok = bool(
            geometry["measurable"]
            and geometry["reloadDelta"] >= NOISE_BOUND_GEOMETRY_MIN_VARIATION_PX
            and impl_delta <= geometry["reloadDelta"] + NOISE_BOUND_GEOMETRY_MARGIN_PX
        )
    noise_bound = measurable and informative and within_diff and within_ssim and geometry_ok
    outlier = checker_limits.baseline_outlier_receipt(
        [{"cloneDiff": i.get("cloneDiff"), "cloneSsim": i.get("cloneSsim"),
          "baselineDiff": i["diffFraction"], "baselineSsim": i["ssim"]} for i in items],
        requested=asked, slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
    ) if impl_delta is None else None
    row["independentCalibration"] = {
        "source": "independentReload",
        "diffFraction": worst_diff,
        "ssim": worst_ssim,
        "measurable": measurable,
        "informative": informative,
        "diffMargin": NOISE_BOUND_DIFF_MARGIN,
        "ssimMargin": NOISE_BOUND_SSIM_MARGIN,
        "path": str(paths[worst]) if paths else None,
        "samples": {"count": count, "requested": asked, "shortfall": asked - count, "items": items},
        **({"geometry": geometry} if geometry is not None else {}),
    }
    if outlier is not None:
        # The clone matches every independent reload; only the first capture disagrees.
        row["status"] = "noise-bound"
        row["checkerLimit"] = {"reason": checker_limits.REASON_BASELINE_OUTLIER, "receipt": outlier}
        row["noiseBoundReason"] = (
            f"first reference capture (diff={impl_diff:.4f} ssim={impl_ssim:.4f} against the clone) differs from all "
            f"{count} independent reload(s) of the reference, while the clone matches every reload within "
            f"{slice_threshold}/{ssim_threshold}; the reference baseline is the outlier, the checker is the limit"
        )
    elif noise_bound:
        row["status"] = "noise-bound"
        row["noiseBoundReason"] = (
            f"clone differs from reference (diff={impl_diff:.4f} ssim={impl_ssim:.4f}) no more than "
            f"the reference differs from the worst of {count} independent reload(s) of itself "
            f"(diff={worst_diff:.4f} ssim={worst_ssim:.4f}); the checker, not the implementation, is the limit"
        )
    return row


def run_independent_calibration(
    ref_session: str,
    slices: list[dict[str, Any]],
    *,
    width: int,
    slice_dir: Path,
    ref_root: Path,
    gpu_selectors: list[str],
    hidden: bool,
    intro_settle_ms: int | None,
    slice_threshold: float,
    ssim_threshold: float,
    stats: dict[str, Any] | None = None,
    entry: dict[str, Any] | None = None,
) -> int:
    """Reload the reference K times for this width and grade eligible failing rows.

    Cost is bounded: no reload when no row needs it; otherwise K reloads
    (reload_sample_count()), each cached for every failing offset at this
    width. Rows are judged against the worst sample. Returns the number of rows
    graded noise-bound; ``stats`` receives the reload count.
    """
    candidates = [row for row in slices if needs_independent_calibration(row, slice_threshold, ssim_threshold)]
    if stats is not None:
        stats.update({"reloads": 0, "requested": 0, "rows": len(candidates)})
    if not candidates:
        return 0
    requested = reload_sample_count()
    captured = capture_reload_frames(
        ref_session, candidates, requested=requested, width=width, slice_dir=slice_dir, ref_root=ref_root,
        gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms, stats=stats, entry=entry,
    )
    graded = 0
    for row, shots in zip(candidates, captured):
        if not shots:
            row["independentCalibration"] = {"source": "independentReload", "measurable": False,
                                             "reason": "reload capture failed",
                                             "samples": {"count": 0, "requested": requested,
                                                         "shortfall": requested, "items": []}}
            continue
        apply_independent_calibration_samples(
            row, shots, slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
            requested=requested,
        )
        graded += row.get("status") == "noise-bound"
    return graded


def apply_rendered_reload_calibration(
    row: dict[str, Any], samples: list[tuple[Image.Image, dict[str, Any] | None]],
    *, slice_dir: Path, requested: int,
) -> None:
    """Mark a rendered failure unmeasurable when independent reference loads bound it.

    The rendered comparison uses SSIM and, when variant matching was possible,
    palette distance. Both signals must be within reference reload variation.
    This only changes attribution; neither the rendered nor width pass bit flips.
    """
    rendered = row.get("rendered") or {}
    if rendered.get("pass") is not False or not samples:
        return
    from ui_clone.section_palette import dominant_colors_from_path, palette_distance

    ref_path = Path(str(rendered["refPath"]))
    ref_palette = dominant_colors_from_path(ref_path) if rendered.get("paletteChecked") else None
    items: list[dict[str, Any]] = []
    for index, (frame, _images) in enumerate(samples):
        path = slice_dir / f"rendered-{int(row['offset']):06d}-reloadcal{index + 1}.png"
        frame.save(path)
        item: dict[str, Any] = {"path": str(path), "ssim": round(_slice_ssim(ref_path, path), 4)}
        if ref_palette is not None:
            item["paletteDistance"] = round(palette_distance(ref_palette, dominant_colors_from_path(path)), 1)
        items.append(item)
    worst_ssim = min(item["ssim"] for item in items)
    worst_palette = max((item.get("paletteDistance", 0.0) for item in items), default=0.0)
    informative = worst_ssim < GPU_SLICE_SSIM_THRESHOLD or (
        ref_palette is not None and worst_palette > VARIANT_MATCH_DISTANCE
    )
    bounded = (
        informative
        and float(rendered["ssim"]) >= worst_ssim - NOISE_BOUND_SSIM_MARGIN
        and (ref_palette is None or float(rendered["paletteDistance"]) <= worst_palette + NOISE_BOUND_PALETTE_MARGIN)
    )
    rendered["independentCalibration"] = {
        "source": "independentReload", "samples": {"count": len(items), "requested": requested,
                                                     "shortfall": max(0, requested - len(items)), "items": items},
        "worstSsim": worst_ssim, "worstPaletteDistance": worst_palette,
        "informative": informative, "bounded": bounded,
    }
    if bounded:
        rendered["status"] = "noise-bound"
        rendered["noiseBoundReason"] = "rendered difference is within independent reference reload variation"
        if row.get("domPass") is True:
            row["status"] = "noise-bound"
            row["noiseBoundReason"] = rendered["noiseBoundReason"]


def run_rendered_reload_calibration(
    ref_session: str, slices: list[dict[str, Any]], *, width: int, slice_dir: Path,
    ref_root: Path, gpu_selectors: list[str], hidden: bool, intro_settle_ms: int | None,
    stats: dict[str, Any],
    entry: dict[str, Any] | None = None,
) -> None:
    """Capture independent loads with the canvas visible for failed rendered rows."""
    candidates = [row for row in slices if (row.get("rendered") or {}).get("pass") is False
                  and (row.get("rendered") or {}).get("refPath")
                  and (row["rendered"].get("mediaPhase") or {}).get("status")
                  not in ("visible-video-phase-unverified", "synced")
                  and (row["rendered"].get("imagePhase") or {}).get("status") != "attribution-unverified"
                  and Path(str(row["rendered"]["refPath"])).is_file()]
    stats.update({"renderedRows": len(candidates), "renderedReloads": 0})
    if not candidates:
        return
    requested = reload_sample_count()
    capture_stats: dict[str, Any] = {"reloads": 0}
    captured = capture_reload_frames(
        ref_session, candidates, requested=requested, width=width, slice_dir=slice_dir,
        ref_root=ref_root, gpu_selectors=gpu_selectors, hidden=False,
        intro_settle_ms=intro_settle_ms, stats=capture_stats, tag_prefix="rendered-reload", entry=entry,
    )
    stats["renderedReloads"] = capture_stats["reloads"]
    for row, frames in zip(candidates, captured, strict=True):
        if frames:
            apply_rendered_reload_calibration(row, frames, slice_dir=slice_dir, requested=requested)
        else:
            row["rendered"]["independentCalibration"] = {
                "source": "independentReload", "measurable": False, "reason": "reload capture failed",
                "samples": {"count": 0, "requested": requested, "shortfall": requested, "items": []},
            }


def capture_reload_frames(
    ref_session: str,
    rows: list[dict[str, Any]],
    *,
    requested: int,
    width: int,
    slice_dir: Path,
    ref_root: Path,
    gpu_selectors: list[str],
    hidden: bool,
    intro_settle_ms: int | None,
    stats: dict[str, Any] | None,
    tag_prefix: str = "ref-reload",
    entry: dict[str, Any] | None = None,
) -> list[list[tuple[Image.Image, dict[str, Any] | None]]]:
    """Reload the reference ``requested`` times; capture each row's offset per reload."""
    captured: list[list[tuple[Path, dict[str, Any] | None]]] = [[] for _ in rows]
    for k in range(requested):
        _reload(ref_session)
        if stats is not None:
            stats["reloads"] += 1
            stats["requested"] = requested
        tag = f"{tag_prefix}{k + 1}"
        if wait_intro_settle(ref_session, ref_root / "_settle" / str(width) / tag, intro_settle_ms) is False:
            if stats is not None:
                stats.setdefault("unreadyReloads", []).append(tag)
            continue
        if entry is not None:
            from .entry_step import resume_after_reload

            side = "impl" if tag_prefix == "impl-envelope" else "ref"
            if not resume_after_reload(ref_session, entry, side, ref_root / "_entry" / str(width) / tag):
                if stats is not None:
                    stats.setdefault("unreadyEntries", []).append(tag)
                continue
        reload_hidden = install_gpu_toggle(ref_session, gpu_selectors)
        for index, row in enumerate(rows):
            offset = int(row["offset"])
            _scroll_to(ref_session, offset)
            time.sleep(0.15)
            wait_slice_settled(ref_session, slice_dir / "_settle" / tag, hide_gpu=reload_hidden)
            shot = slice_dir / f"raw-{offset:06d}-reload{k + 1}.png"
            if hidden:
                set_gpu_hidden(ref_session, True)
            ok, normalization, reload_images = _image_observed_screenshot(ref_session, shot)
            if hidden:
                set_gpu_hidden(ref_session, False)
            if ok and normalization.get("ok") is not False:
                captured[index].append((shot, reload_images))
            else:
                shot.unlink(missing_ok=True)
    frames_by_row: list[list[tuple[Image.Image, dict[str, Any] | None]]] = []
    for shots in captured:
        frames: list[tuple[Image.Image, dict[str, Any] | None]] = []
        for shot, shot_images in shots:
            with Image.open(shot) as opened:
                frames.append((opened.copy(), shot_images))
            shot.unlink(missing_ok=True)
        frames_by_row.append(frames)
    return frames_by_row


def record_envelope_reloads(row: dict[str, Any], frames: list[tuple[Image.Image, dict[str, Any] | None]]) -> None:
    """Store ref-vs-reload diffs for a row that is not otherwise graded (evidence only)."""
    rects = [tuple(int(v) for v in rect) for rect in row.get("maskRects") or []]
    items: list[dict[str, float]] = []
    with Image.open(Path(str(row["refPath"]))) as ref_masked:
        ref_arr = np.asarray(ref_masked.convert("RGB"), dtype=np.float32) / 255.0
        for frame, _images in frames:
            masked = paint_mask(frame, rects)  # type: ignore[arg-type]
            if masked.size != ref_masked.size:
                masked = masked.resize(ref_masked.size, Image.Resampling.BICUBIC)
            arr = np.asarray(masked.convert("RGB"), dtype=np.float32) / 255.0
            items.append({"diffFraction": round(pixel_diff_fraction(ref_arr, arr), 4)})
    row["reloadEnvelope"] = {"samples": {"count": len(items), "items": items}}


def record_clone_reloads(row: dict[str, Any], frames: list[tuple[Image.Image, dict[str, Any] | None]]) -> None:
    """Store clone-vs-clone diffs (original masked clone frame vs each clone reload)."""
    rects = [tuple(int(v) for v in rect) for rect in row.get("maskRects") or []]
    items: list[dict[str, float]] = []
    with Image.open(Path(str(row["implPath"]))) as impl_masked:
        impl_arr = np.asarray(impl_masked.convert("RGB"), dtype=np.float32) / 255.0
        for frame, _images in frames:
            masked = paint_mask(frame, rects)  # type: ignore[arg-type]
            if masked.size != impl_masked.size:
                masked = masked.resize(impl_masked.size, Image.Resampling.BICUBIC)
            arr = np.asarray(masked.convert("RGB"), dtype=np.float32) / 255.0
            items.append({"diffFraction": round(pixel_diff_fraction(impl_arr, arr), 4)})
    row["cloneReload"] = {"samples": {"count": len(items), "items": items}}


def envelope_candidates(slices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Slices with no reload data yet whose reference frame is usable."""
    return [
        row for row in slices
        if not row.get("independentCalibration") and row.get("diffFraction") is not None
        and not row.get("reason") and failed_reference_calibration(row) is None
        and Path(str(row.get("refPath"))).is_file()
    ][:ENVELOPE_MAX_EXTRA_SLICES]
