"""ui_clone.fast.qa_slice — Fast QA: capture one scroll slice on both pages and compare it."""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
from PIL import Image

from ui_clone.fast import autoplay, frame_uniformity
from ui_clone.fast.qa_browser import (
    DEFAULT_VIEWPORT_HEIGHT,
    VARIANT_MATCH_DISTANCE,
    _capture_failures,
    _eval_text,
    _screenshot,
    _unwrap_eval_json,
    set_gpu_hidden,
    wait_intro_settle,
)
from ui_clone.fast.qa_compare import (
    _slice_ssim,
    compare_slice,
    gpu_rects_for_slice,
    pixel_diff_fraction,
)
from ui_clone.fast.qa_page_state import (
    _image_observed_screenshot,
    _image_phase_receipt,
    _media_phase_receipt,
    _release_scripted_reels,
    _synced_phase_stable,
    _visible_video_state,
    sync_looping_video_phase,
)

LIVE_CANVAS_MIN_AREA_FRAC = 0.05


def live_canvas_rects(session: str, selectors: list[str]) -> list[tuple[int, int, int, int]] | None:
    """Viewport rects of GPU surfaces as rendered right now.

    Measured at capture time on each side, so fixed stages, pinned sections,
    transform-driven scrolling, and per-width layouts need no geometry model:
    the recon selectors (reference side) plus every canvas covering at least
    LIVE_CANVAS_MIN_AREA_FRAC of the viewport. None when the eval fails.
    """
    script = (
        "(() => { const vw = innerWidth, vh = innerHeight; const sels = " + json.dumps(selectors) + ";"
        " const els = new Set([...document.querySelectorAll('canvas')]);"
        " for (const sel of sels) { try { document.querySelectorAll(sel).forEach((el) => els.add(el)); } catch (_) {} }"
        " const out = []; for (const el of els) { const r = el.getBoundingClientRect();"
        "  const x0 = Math.max(0, r.left), y0 = Math.max(0, r.top), x1 = Math.min(vw, r.right), y1 = Math.min(vh, r.bottom);"
        "  if (x1 <= x0 || y1 <= y0) continue;"
        "  if ((x1 - x0) * (y1 - y0) < " + str(LIVE_CANVAS_MIN_AREA_FRAC) + " * vw * vh) continue;"
        "  if (getComputedStyle(el).visibility === 'hidden') continue;"
        "  out.push([Math.floor(x0), Math.floor(y0), Math.ceil(x1), Math.ceil(y1)]); }"
        " return JSON.stringify(out); })()"
    )
    try:
        data = _unwrap_eval_json(_eval_text(session, script))
    except Exception:  # noqa: BLE001 - fall back to recon geometry
        return None
    if not isinstance(data, list):
        return None
    rects: list[tuple[int, int, int, int]] = []
    for item in data:
        if isinstance(item, list) and len(item) == 4:
            try:
                x0, y0, x1, y1 = (int(v) for v in item)
            except (TypeError, ValueError):
                continue
            rects.append((x0, y0, x1, y1))
    return rects


GPU_SLICE_SSIM_THRESHOLD = 0.70

SLICE_SETTLE_CAP_S = 3.0
SLICE_SETTLE_POLL_S = 0.3
SLICE_STABLE_DIFF = 0.002

_A = TypeVar("_A")
_B = TypeVar("_B")


def _both(ref_work: Callable[[], _A], impl_work: Callable[[], _B]) -> tuple[_A, _B]:
    """Run one step on both pages at once. Declared autoplay waits for the reference first."""
    if os.getenv(autoplay.ENV):
        return ref_work(), impl_work()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        impl = pool.submit(impl_work)
        return ref_work(), impl.result()


def _photograph(
    session: str, side: str, receipt: Path, paths: list[Path], media_before: dict[str, Any] | None = None,
) -> tuple[list[tuple[bool, dict[str, Any], dict[str, Any]]], dict[str, Any], dict[str, Any]]:
    """Take one side's screenshots in order, with its films' state before and after."""
    before = media_before if media_before is not None else _visible_video_state(session)
    with autoplay.bracket(session, side, receipt):
        shots = [_image_observed_screenshot(session, path) for path in paths]
    return shots, before, _visible_video_state(session)


def wait_slice_settled(session: str, tmp_dir: Path, *, hide_gpu: bool) -> float:
    """Wait until the viewport stops changing after a scroll.

    Scroll reveals run for hundreds of milliseconds after an element enters
    the viewport; capturing 0.15s after the scroll caught them mid-animation,
    and a reference-vs-reference run failed a 2024.feconf.kr slice on SSIM
    0.894. Two consecutive screenshots (canvases hidden, so shader motion
    cannot keep it busy) must differ by at most SLICE_STABLE_DIFF of pixels,
    capped at SLICE_SETTLE_CAP_S. Returns the seconds waited.
    """
    tmp_dir.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    if hide_gpu:
        set_gpu_hidden(session, True)
    try:
        previous: np.ndarray | None = None
        index = 0
        while True:
            shot = tmp_dir / f"settle-{index % 2}.png"
            index += 1
            if not _screenshot(session, shot):
                break
            with Image.open(shot) as image:
                current = np.asarray(image.convert("RGB"), dtype=np.int16)
            if previous is not None and previous.shape == current.shape:
                if pixel_diff_fraction(previous, current) <= SLICE_STABLE_DIFF:
                    break
            previous = current
            if time.monotonic() - start >= SLICE_SETTLE_CAP_S:
                break
            time.sleep(SLICE_SETTLE_POLL_S)
    finally:
        if hide_gpu:
            set_gpu_hidden(session, False)
    return time.monotonic() - start


def _guard_reference_frame(
    ref_session: str,
    ref_path: Path,
    refcal_path: Path,
    impl_path: Path,
    *,
    layer: str,
    width: int,
    offset: int,
    intro_settled: bool,
    settle_ms: int | None,
    settle_dir: Path,
    initial_out: Path,
) -> tuple[dict[str, Any] | None, dict[Path, tuple[bool, dict[str, Any], dict[str, Any]]]]:
    """Detect a uniform slice frame and give a uniform reference one bounded recapture.

    Returns the ``frameUniformity`` receipt (None when neither side is flat)
    and the recaptured reference screenshots by path. A flat reference over a
    clone with content waits for the intro/lifecycle to settle and recaptures
    the reference (and its self-calibration frame) once; both attempts stay in
    the receipt. If the frame is still flat, the receipt's reason is
    ``reference-frame-uniform`` and the caller must not compare the pair.
    """
    ref_stats = frame_uniformity.frame_stats(ref_path)
    impl_stats = frame_uniformity.frame_stats(impl_path)
    reason = frame_uniformity.classify(ref_stats, impl_stats, intro_settled=intro_settled)
    if reason != frame_uniformity.REASON_REFERENCE_UNIFORM:
        if reason is None and not (ref_stats["uniform"] and impl_stats["uniform"]):
            return None, {}
        return frame_uniformity.receipt(
            layer=layer, width=width, offset=offset, ref=ref_stats, impl=impl_stats,
            reason=reason, intro_settled=intro_settled,
        ), {}
    initial_out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ref_path, initial_out)
    attempts: list[dict[str, Any]] = [
        {"stage": "initial", "introSettled": intro_settled, "ref": {**ref_stats, "path": str(initial_out)}}
    ]
    started = time.monotonic()
    settled = wait_intro_settle(ref_session, settle_dir / "recapture", settle_ms) is not False
    wait_slice_settled(ref_session, settle_dir / "recapture-slice", hide_gpu=False)
    redo = {path: _image_observed_screenshot(ref_session, path) for path in (ref_path, refcal_path)}
    captured = all(item[0] and item[1].get("ok") is not False for item in redo.values())
    if captured:
        new_stats = frame_uniformity.frame_stats(ref_path)
    else:
        shutil.copyfile(initial_out, ref_path)
        new_stats = {**ref_stats, "path": str(ref_path)}
    attempts.append({
        "stage": "after-settle", "waitedMs": round((time.monotonic() - started) * 1000.0),
        "settleMs": settle_ms, "introSettled": settled, "captured": captured, "ref": new_stats,
    })
    reason = (
        frame_uniformity.classify(new_stats, impl_stats, intro_settled=settled)
        if captured and settled else frame_uniformity.REASON_REFERENCE_UNIFORM
    )
    return frame_uniformity.receipt(
        layer=layer, width=width, offset=offset, ref=new_stats, impl=impl_stats, reason=reason,
        intro_settled=settled, attempts=attempts,
    ), redo


def _persist_uniform_frames(
    receipt: dict[str, Any], ref_src: Path, impl_src: Path, ref_out: Path, impl_out: Path,
) -> None:
    """Copy the compared frames to their kept evidence paths and point the receipt at them."""
    for src, out in ((ref_src, ref_out), (impl_src, impl_out)):
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
    receipt["ref"]["path"] = str(ref_out)
    receipt["impl"]["path"] = str(impl_out)
    if receipt["attempts"]:
        receipt["attempts"][-1]["ref"]["path"] = str(ref_out)


def _uniform_reference_row(receipt: dict[str, Any], ref_out: Path, impl_out: Path) -> dict[str, Any]:
    """UNMEASURABLE row for a flat reference frame: no pixel metric is computed or kept."""
    return {
        "diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
        "reason": frame_uniformity.REASON_REFERENCE_UNIFORM, "layer": receipt["layer"],
        "frameUniformity": receipt, "refPath": str(ref_out), "implPath": str(impl_out), "maskRects": [],
    }


def _visible_diagnostic(ref: Path, repeat: Path, impl: Path) -> dict[str, Any]:
    """Keep the GPU-visible round when only the hidden DOM failed the flat-frame guard."""
    result: dict[str, Any] = {
        "diagnosticOnly": True, "acceptanceEligible": False, "ssim": None, "referenceRepeatSsim": None,
    }
    sizes = set()
    try:
        for name, path in (("ref", ref), ("repeat", repeat), ("impl", impl)):
            with Image.open(path) as image:
                sizes.add(image.size)
                result[name] = frame_uniformity.frame_stats(image, str(path))
        if len(sizes) != 1:
            return {**result, "reason": "size-mismatch"}
        if result["ref"]["uniform"] or result["repeat"]["uniform"]:
            return {**result, "reason": "visible reference or repeat is uniform"}
        return {**result, "ssim": _slice_ssim(ref, impl), "referenceRepeatSsim": _slice_ssim(ref, repeat)}
    except (OSError, ValueError) as exc:
        return {**result, "reason": str(exc)}


def capture_and_compare_slice(ref_session: str, impl_session: str, offset: int, **options: Any) -> dict[str, Any]:
    """Compare one viewport slice, then let any held reels play on."""
    try:
        return _capture_and_compare_slice(ref_session, impl_session, offset, **options)
    finally:
        for session in (ref_session, impl_session):
            _release_scripted_reels(session)


def _capture_and_compare_slice(
    ref_session: str,
    impl_session: str,
    offset: int,
    *,
    width: int,
    slice_dir: Path,
    toggle: bool,
    gpu_selectors: list[str],
    gpu_surfaces: list[dict[str, Any]],
    slice_threshold: float,
    ssim_threshold: float,
    palette_check: bool = True,
    rendered_check: bool = True,
    intro_settled: bool = True,
    recapture_settle_ms: int | None = None,
) -> dict[str, Any]:
    """Compare one viewport slice.

    With the GPU toggle: the DOM layer (canvases hidden) against the strict
    thresholds, and, when a canvas is on screen, the full rendered slice
    against GPU_SLICE_SSIM_THRESHOLD — canvas-drawn content (FEConf's hero
    letters are WebGL) would otherwise go unchecked, and animation keeps two
    captures from matching exactly. Without it: painted masks, as before.

    A flat reference frame over a clone with content is recaptured once after
    the intro settles; if still flat the row is UNMEASURABLE
    (``frame_uniformity``), never compared.
    """
    ref_vis = slice_dir / f"raw-{offset:06d}-ref.png"
    refcal_vis = slice_dir / f"raw-{offset:06d}-refcal.png"
    impl_vis = slice_dir / f"raw-{offset:06d}-impl.png"
    ref_media_before = _visible_video_state(ref_session)
    impl_media_before = _visible_video_state(impl_session)
    sync_receipt = sync_looping_video_phase(ref_session, impl_session, ref_media_before, impl_media_before)
    if sync_receipt["status"] == "unmeasurable":
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": sync_receipt["reason"], "videoPhaseSync": sync_receipt}
    if sync_receipt["status"] == "synced":
        ref_media_before = _visible_video_state(ref_session)
        impl_media_before = _visible_video_state(impl_session)
    normalization: dict[str, dict[str, Any]] = {}
    try:
        (ref_shots, _, ref_media_after), (impl_shots, _, impl_media_after) = _both(
            lambda: _photograph(ref_session, "ref", slice_dir / f"raw-{offset:06d}.ref.json", [ref_vis, refcal_vis], ref_media_before),
            lambda: _photograph(impl_session, "impl", slice_dir / f"raw-{offset:06d}.impl.json", [impl_vis], impl_media_before))
        ref_captured, normalization["ref"], ref_images = ref_shots[0]
        refcal_captured, normalization["refSelfcal"], refcal_images = ref_shots[1]
        impl_captured, normalization["impl"], impl_images = impl_shots[0]
    except autoplay.ObservationError as exc:
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": f"autoplay observation: {exc}"}
    if not _synced_phase_stable(sync_receipt, ref_media_after, impl_media_after):
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": "looping-video phase changed during capture", "videoPhaseSync": sync_receipt}
    raw_media_phase = _media_phase_receipt(ref_media_before, ref_media_after, impl_media_before, impl_media_after)
    if sync_receipt["status"] == "synced":
        raw_media_phase = {**raw_media_phase, "status": "synced", "videoPhaseSync": sync_receipt}
    raw_image_phase = _image_phase_receipt(ref_images, refcal_images, impl_images)
    normalization_ok = all(result.get("ok") is not False for result in normalization.values())
    if not (ref_captured and refcal_captured and impl_captured):
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "screenshot capture failed",
            "captureFailures": _capture_failures({
                "ref": (ref_captured, ref_vis),
                "refSelfcal": (refcal_captured, refcal_vis),
                "impl": (impl_captured, impl_vis),
            }),
            "animationNormalization": normalization,
            "mediaPhase": raw_media_phase,
            "imagePhase": raw_image_phase,
        }
    if not normalization_ok:
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "failed to normalize all perpetual DOM animations",
            "animationNormalization": normalization,
            "mediaPhase": raw_media_phase,
            "imagePhase": raw_image_phase,
        }
    uniform_receipt: dict[str, Any] | None = None
    if not toggle:
        masked_ref_out = slice_dir / f"masked-{offset:06d}-ref.png"
        masked_impl_out = slice_dir / f"masked-{offset:06d}-impl.png"
        uniform_receipt, redo = _guard_reference_frame(
            ref_session, ref_vis, refcal_vis, impl_vis, layer="slice", width=width, offset=offset,
            intro_settled=intro_settled, settle_ms=recapture_settle_ms,
            settle_dir=slice_dir / "_settle", initial_out=slice_dir / f"masked-{offset:06d}-ref-initial.png",
        )
        if redo:
            normalization["ref"], ref_images = redo[ref_vis][1], redo[ref_vis][2]
            normalization["refSelfcal"], refcal_images = redo[refcal_vis][1], redo[refcal_vis][2]
            raw_image_phase = _image_phase_receipt(ref_images, refcal_images, impl_images)
            ref_media_after = _visible_video_state(ref_session)
            raw_media_phase = _media_phase_receipt(ref_media_after, ref_media_after, impl_media_before, impl_media_after)
        if uniform_receipt is not None:
            _persist_uniform_frames(uniform_receipt, ref_vis, impl_vis, masked_ref_out, masked_impl_out)
            if uniform_receipt["reason"] == frame_uniformity.REASON_REFERENCE_UNIFORM:
                row = _uniform_reference_row(uniform_receipt, masked_ref_out, masked_impl_out)
                for path in (ref_vis, refcal_vis, impl_vis):
                    path.unlink(missing_ok=True)
                return row
        live_ref = live_canvas_rects(ref_session, gpu_selectors)
        live_impl = live_canvas_rects(impl_session, [])
        if live_ref is None and live_impl is None:
            rects = gpu_rects_for_slice(
                gpu_surfaces, width=width, scroll_offset=offset, viewport_height=DEFAULT_VIEWPORT_HEIGHT
            )
        else:
            rects = (live_ref or []) + (live_impl or [])
        with (
            Image.open(ref_vis) as ref_image,
            Image.open(refcal_vis) as refcal_image,
            Image.open(impl_vis) as impl_image,
        ):
            row = compare_slice(
                ref_image, impl_image, calibration_image=refcal_image, gpu_rects=rects,
                slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
                ref_out=slice_dir / f"masked-{offset:06d}-ref.png",
                impl_out=slice_dir / f"masked-{offset:06d}-impl.png",
                diff_out=slice_dir / f"diff-{offset:06d}.png",
            )
        ref_vis.unlink(missing_ok=True)
        refcal_vis.unlink(missing_ok=True)
        impl_vis.unlink(missing_ok=True)
        row["animationNormalization"] = normalization
        row["mediaPhase"] = raw_media_phase
        row["videoPhaseSync"] = sync_receipt
        row["imagePhase"] = raw_image_phase
        row["maskRects"] = [list(rect) for rect in rects]
        if uniform_receipt is not None:
            row["frameUniformity"] = uniform_receipt
            if uniform_receipt["reason"] == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
                row.update({"pass": False, "status": "fail"})
        return row

    canvases_on_screen = rendered_check and bool(
        live_canvas_rects(ref_session, gpu_selectors) or live_canvas_rects(impl_session, [])
    )
    set_gpu_hidden(ref_session, True)
    set_gpu_hidden(impl_session, True)
    ref_dom = slice_dir / f"raw-{offset:06d}-ref-dom.png"
    refcal_dom = slice_dir / f"raw-{offset:06d}-refcal-dom.png"
    impl_dom = slice_dir / f"raw-{offset:06d}-impl-dom.png"
    try:
        (ref_shots, ref_dom_media_before, ref_dom_media_after), (impl_shots, impl_dom_media_before, impl_dom_media_after) = _both(
            lambda: _photograph(ref_session, "ref", slice_dir / f"dom-{offset:06d}.ref.json", [ref_dom, refcal_dom]),
            lambda: _photograph(impl_session, "impl", slice_dir / f"dom-{offset:06d}.impl.json", [impl_dom]))
        ref_dom_captured, normalization["refDom"], ref_dom_images = ref_shots[0]
        refcal_dom_captured, normalization["refSelfcalDom"], refcal_dom_images = ref_shots[1]
        impl_dom_captured, normalization["implDom"], impl_dom_images = impl_shots[0]
    except autoplay.ObservationError as exc:
        set_gpu_hidden(ref_session, False)
        set_gpu_hidden(impl_session, False)
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": f"autoplay observation: {exc}"}
    dom_uniform: dict[str, Any] | None = None
    dom_redo: dict[Path, tuple[bool, dict[str, Any], dict[str, Any]]] = {}
    if (
        ref_dom_captured and refcal_dom_captured and impl_dom_captured
        and all(result.get("ok") is not False for result in normalization.values())
    ):
        dom_uniform, dom_redo = _guard_reference_frame(
            ref_session, ref_dom, refcal_dom, impl_dom, layer="dom", width=width, offset=offset,
            intro_settled=intro_settled, settle_ms=recapture_settle_ms, settle_dir=slice_dir / "_settle",
            initial_out=slice_dir / f"dom-{offset:06d}-ref-initial.png",
        )
    if dom_redo:
        normalization["refDom"], ref_dom_images = dom_redo[ref_dom][1], dom_redo[ref_dom][2]
        normalization["refSelfcalDom"], refcal_dom_images = dom_redo[refcal_dom][1], dom_redo[refcal_dom][2]
        ref_dom_media_before = ref_dom_media_after = _visible_video_state(ref_session)
    if not _synced_phase_stable(sync_receipt, ref_dom_media_after, impl_dom_media_after):
        set_gpu_hidden(ref_session, False)
        set_gpu_hidden(impl_session, False)
        return {"diffFraction": None, "ssim": None, "pass": False, "status": "unmeasurable",
                "reason": "looping-video phase changed during DOM capture", "videoPhaseSync": sync_receipt}
    dom_media_phase = _media_phase_receipt(
        ref_dom_media_before, ref_dom_media_after, impl_dom_media_before, impl_dom_media_after,
    )
    if sync_receipt["status"] == "synced":
        dom_media_phase = {**dom_media_phase, "status": "synced", "videoPhaseSync": sync_receipt}
    dom_image_phase = _image_phase_receipt(ref_dom_images, refcal_dom_images, impl_dom_images)
    captured = ref_dom_captured and refcal_dom_captured and impl_dom_captured
    set_gpu_hidden(ref_session, False)
    set_gpu_hidden(impl_session, False)
    if not captured:
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "screenshot capture failed",
            "captureFailures": _capture_failures({
                "refDom": (ref_dom_captured, ref_dom),
                "refSelfcalDom": (refcal_dom_captured, refcal_dom),
                "implDom": (impl_dom_captured, impl_dom),
            }),
            "animationNormalization": normalization,
            "mediaPhase": dom_media_phase,
            "imagePhase": dom_image_phase,
        }
    if any(result.get("ok") is False for result in normalization.values()):
        return {
            "diffFraction": None,
            "ssim": None,
            "pass": False,
            "reason": "failed to normalize all perpetual DOM animations",
            "animationNormalization": normalization,
            "mediaPhase": dom_media_phase,
            "imagePhase": dom_image_phase,
        }
    dom_ref_out = slice_dir / f"dom-{offset:06d}-ref.png"
    dom_impl_out = slice_dir / f"dom-{offset:06d}-impl.png"
    if dom_uniform is not None:
        _persist_uniform_frames(dom_uniform, ref_dom, impl_dom, dom_ref_out, dom_impl_out)
        if dom_uniform["reason"] == frame_uniformity.REASON_REFERENCE_UNIFORM:
            row = _uniform_reference_row(dom_uniform, dom_ref_out, dom_impl_out)
            row.update(animationNormalization=normalization, mediaPhase=dom_media_phase,
                       videoPhaseSync=sync_receipt, imagePhase=dom_image_phase)
            if canvases_on_screen:
                row["visibleCompositeDiagnostic"] = {
                    **_visible_diagnostic(ref_vis, refcal_vis, impl_vis),
                    "mediaPhase": raw_media_phase, "imagePhase": raw_image_phase,
                }
            else:
                for path in (ref_vis, refcal_vis, impl_vis):
                    path.unlink(missing_ok=True)
            for path in (ref_dom, refcal_dom, impl_dom):
                path.unlink(missing_ok=True)
            return row
    if dom_redo and canvases_on_screen:
        vis_redo = {path: _image_observed_screenshot(ref_session, path) for path in (ref_vis, refcal_vis)}
        if not all(item[0] and item[1].get("ok") is not False for item in vis_redo.values()):
            return {
                "diffFraction": None, "ssim": None, "pass": False, "reason": "screenshot capture failed",
                "captureFailures": _capture_failures({
                    "ref": (vis_redo[ref_vis][0], ref_vis), "refSelfcal": (vis_redo[refcal_vis][0], refcal_vis),
                }),
                "animationNormalization": normalization, "mediaPhase": dom_media_phase,
                "imagePhase": dom_image_phase,
            }
        normalization["ref"], ref_images = vis_redo[ref_vis][1], vis_redo[ref_vis][2]
        normalization["refSelfcal"], refcal_images = vis_redo[refcal_vis][1], vis_redo[refcal_vis][2]
        raw_image_phase = _image_phase_receipt(ref_images, refcal_images, impl_images)
        ref_media_after = _visible_video_state(ref_session)
        raw_media_phase = _media_phase_receipt(ref_media_after, ref_media_after, impl_media_before, impl_media_after)
    with (
        Image.open(ref_dom) as ref_image,
        Image.open(refcal_dom) as refcal_image,
        Image.open(impl_dom) as impl_image,
    ):
        row = compare_slice(
            ref_image, impl_image, calibration_image=refcal_image, gpu_rects=[],
            slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
            ref_out=slice_dir / f"dom-{offset:06d}-ref.png",
            impl_out=slice_dir / f"dom-{offset:06d}-impl.png",
            diff_out=slice_dir / f"diff-{offset:06d}.png",
        )
    row["layer"] = "dom"
    row["maskRects"] = []
    row["animationNormalization"] = normalization
    row["mediaPhase"] = dom_media_phase
    row["videoPhaseSync"] = sync_receipt
    row["imagePhase"] = dom_image_phase
    row["domPass"] = row["pass"]
    if dom_uniform is not None:
        row["frameUniformity"] = dom_uniform
        if dom_uniform["reason"] == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
            row.update({"pass": False, "domPass": False, "status": "fail"})
    if canvases_on_screen:
        with (
            Image.open(ref_vis) as ref_image,
            Image.open(refcal_vis) as refcal_image,
            Image.open(impl_vis) as impl_image,
        ):
            rendered = compare_slice(
                ref_image, impl_image, calibration_image=refcal_image, gpu_rects=[],
                slice_threshold=1.0, ssim_threshold=GPU_SLICE_SSIM_THRESHOLD,
                ref_out=slice_dir / f"rendered-{offset:06d}-ref.png",
                impl_out=slice_dir / f"rendered-{offset:06d}-impl.png",
                diff_out=slice_dir / f"rendered-diff-{offset:06d}.png",
            )
        from ui_clone.section_palette import dominant_colors_from_path, palette_distance

        # SSIM sees structure, not hue: an orange canvas and a black one with
        # the same shapes score alike, so the rendered check also needs the
        # palette to match (the reference variant was aligned beforehand).
        distance = palette_distance(
            dominant_colors_from_path(Path(rendered["refPath"])),
            dominant_colors_from_path(Path(rendered["implPath"])),
        )
        rendered_pass = bool(rendered["pass"]) and (not palette_check or distance <= VARIANT_MATCH_DISTANCE)
        row["rendered"] = {"ssim": rendered["ssim"], "paletteDistance": round(distance, 1),
                           "diffFraction": rendered["diffFraction"],
                           "effectiveSliceThreshold": rendered["effectiveSliceThreshold"],
                           "rgbComparison": rendered.get("rgbComparison"),
                           "paletteChecked": palette_check, "pass": rendered_pass,
                           "mediaPhase": raw_media_phase,
                           "imagePhase": raw_image_phase,
                           "selfCalibration": rendered["selfCalibration"],
                           "effectiveSsimThreshold": rendered["effectiveSsimThreshold"],
                           "refPath": rendered["refPath"], "implPath": rendered["implPath"]}
        row["pass"] = bool(row["pass"] and rendered_pass)
    for path in (ref_vis, refcal_vis, impl_vis, ref_dom, refcal_dom, impl_dom):
        path.unlink(missing_ok=True)
    return row
