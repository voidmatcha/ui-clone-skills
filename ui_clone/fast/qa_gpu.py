"""ui_clone.fast.qa_gpu — Fast QA: check GPU surfaces by behavior (renders, animates, matching palette).

Also pairs each reference surface with a live canvas on the clone.
"""

from __future__ import annotations

import json
import math
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import tempfile
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ui_clone import canvas_motion
from ui_clone.fast import gpu_track, scroll_driver
from ui_clone.fast.gpu_diagnostics import surface_sequence_diagnostics
from ui_clone.fast.qa_browser import (
    DEFAULT_VIEWPORT_HEIGHT,
    _eval_text,
    _open_at_width,
    _reload,
    _run_agent_browser,
    _screenshot,
    _scroll_to,
    _set_viewport,
    _unwrap_eval_json,
    align_reference_variant,
    wait_intro_settle,
)
from ui_clone.fast.qa_compare import REFERENCE_BBOX_WIDTH
from ui_clone.fast.qa_slice import _both

GPU_FRAME_COUNT = 6
GPU_FRAME_WINDOW_S = 2.0
GPU_LIVENESS_CONTEXT_WAIT_S = 12.0
GPU_ORIGIN_TOLERANCE_MIN_PX = 80.0
GPU_ORIGIN_TOLERANCE_FRAC = 0.1


# --------------------------------------------------------------------------
# GPU surface verification (reuses ui_clone.canvas_motion)
# --------------------------------------------------------------------------


def capture_motion_frames(session: str, out_dir: Path, *, count: int, window_s: float) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    interval = window_s / max(count - 1, 1)
    frames: list[Path] = []
    timestamps: list[dict[str, Any]] = []
    for i in range(count):
        path = out_dir / f"frame-{i:02d}.png"
        started = time.monotonic()
        if _screenshot(session, path):
            frames.append(path)
            timestamps.append({"index": i, "startedMonotonicSeconds": started,
                               "endedMonotonicSeconds": time.monotonic()})
        if i < count - 1:
            time.sleep(interval)
    try:
        (out_dir / "frame-times.json").write_text(json.dumps(timestamps), encoding="utf-8")
    except OSError:
        pass  # Optional timing evidence cannot interrupt the official capture.
    return frames



def gpu_sample_context(session: str) -> dict[str, Any]:
    """Observe sample conditions; document age is not experience-ready age."""
    started = time.monotonic()
    result: dict[str, Any] = {
        "hostMonotonicSeconds": started,
        "hostWallTime": datetime.now(UTC).isoformat(),
    }
    script = """(() => {
      const now = performance.now();
      const navigation = performance.getEntriesByType('navigation')[0];
      return {schema: 'gpu-sample-context-v1', hidden: document.hidden,
        visibilityState: document.visibilityState, readyState: document.readyState,
        documentAgeMs: now, timeOriginMs: performance.timeOrigin, wallTimeMs: Date.now(),
        loadEventAgeMs: navigation?.loadEventEnd > 0 ? now - navigation.loadEventEnd : null,
        viewport: {width: innerWidth, height: innerHeight, devicePixelRatio},
        scroll: {x: scrollX, y: scrollY}};
    })()"""
    try:
        data = _unwrap_eval_json(_eval_text(session, script))
        if not isinstance(data, dict):
            raise ValueError("sampling context is not an object")
        # Retain a known hidden observation even when another field is malformed.
        if type(data.get("hidden")) is bool:
            result["hidden"] = data["hidden"]
        if data.get("visibilityState") in {"visible", "hidden", "prerender"}:
            result["visibilityState"] = data["visibilityState"]
        if (type(data.get("hidden")) is not bool
                or data.get("visibilityState") not in {"visible", "hidden", "prerender"}
                or data.get("readyState") not in {"loading", "interactive", "complete"}):
            raise ValueError("sampling visibility or document readiness is unavailable")
        for key in ("documentAgeMs", "timeOriginMs", "wallTimeMs"):
            if type(data.get(key)) not in (int, float) or not math.isfinite(data[key]) or data[key] < 0:
                raise ValueError(f"invalid sampling {key}")
        for key, names in (("viewport", ("width", "height", "devicePixelRatio")), ("scroll", ("x", "y"))):
            values = data.get(key)
            if not isinstance(values, dict) or any(
                type(values.get(name)) not in (int, float) or not math.isfinite(values[name])
                or (key == "viewport" and values[name] <= 0) for name in names
            ):
                raise ValueError(f"invalid sampling {key}")
        age = data.get("loadEventAgeMs")
        if age is not None and (type(age) not in (int, float) or not math.isfinite(age) or age < 0):
            raise ValueError("invalid sampling loadEventAgeMs")
        result.update({key: data[key] for key in (
            "hidden", "visibilityState", "readyState", "documentAgeMs", "timeOriginMs", "wallTimeMs",
        )})
        result.update(viewport={key: data["viewport"][key] for key in ("width", "height", "devicePixelRatio")},
                      scroll={key: data["scroll"][key] for key in ("x", "y")}, loadEventAgeMs=age,
                      status="observed")
    except Exception as exc:  # noqa: BLE001 - unavailable context must remain explicit
        result.update(status="unavailable", error=str(exc)[:500])
    result["probeDurationMs"] = round((time.monotonic() - started) * 1000, 3)
    return result


def capture_gpu_sample(session: str, out_dir: Path) -> tuple[list[Path], dict[str, Any]]:
    """Keep the frame API intact and bracket each side's own sampling window."""
    before = gpu_sample_context(session)
    started = time.monotonic()
    started_wall = datetime.now(UTC).isoformat()
    frames = capture_motion_frames(session, out_dir, count=GPU_FRAME_COUNT, window_s=GPU_FRAME_WINDOW_S)
    ended = time.monotonic()
    ended_wall = datetime.now(UTC).isoformat()
    after = gpu_sample_context(session)
    observations = (before, after)
    if any(row.get("hidden") is True or row.get("visibilityState") in {"hidden", "prerender"}
           for row in observations):
        visibility = "hidden"
    elif all(row.get("status") == "observed" and row.get("hidden") is False
             and row.get("visibilityState") == "visible" for row in observations):
        visibility = "visible-at-boundaries"
    else:
        visibility = "unverified"
    receipt = {
        "schemaVersion": 1, "visibility": visibility, "before": before, "after": after,
        "sampleStartedMonotonicSeconds": started, "sampleEndedMonotonicSeconds": ended,
        "sampleStartedWallTime": started_wall, "sampleEndedWallTime": ended_wall,
        "sampleDurationMs": round((ended - started) * 1000, 3),
        "requestedFrameCount": GPU_FRAME_COUNT, "capturedFrameCount": len(frames),
        "requestedWindowSeconds": GPU_FRAME_WINDOW_S,
        "frameTimesPath": str(out_dir / "frame-times.json"),
        "durationOverRequestedMs": (ended-started)*1000-GPU_FRAME_WINDOW_S*1000,
        "cadenceBasis": "Screenshot call start/end brackets; exposure time inside each bracket is unknown.",
        "coverage": "Boundary observations only; intermediate visibility is not verified.",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "sampling-context.json"
    path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return frames, {**receipt, "path": str(path)}


def crop_frames(frames: list[Path], region: tuple[int, int, int, int]) -> list[Path]:
    """Crop each frame to ``region`` (x0, y0, x1, y1), writing `<name>-crop.png`
    next to it, so motion and palette are judged on the surface alone.

    An invalid crop returns no frames, never the unrelated full viewport.
    """
    cropped: list[Path] = []
    for frame in frames:
        out = frame.with_name(frame.stem + "-crop.png")
        with Image.open(frame) as image:
            box = (
                max(0, min(region[0], image.width)), max(0, min(region[1], image.height)),
                max(0, min(region[2], image.width)), max(0, min(region[3], image.height)),
            )
            if box[2] <= box[0] or box[3] <= box[1]:
                return []
            image.crop(box).save(out)
        cropped.append(out)
    return cropped


def surface_viewport_rect(
    session: str, selector: str, semantic_aliases: list[str] | None = None,
) -> dict[str, Any]:
    """Measure a uniquely identified reference surface after scroll activation."""
    script = (
        "(() => { const nodes = document.querySelectorAll(" + json.dumps(selector) + ");"
        " if (nodes.length !== 1) return {count: nodes.length};"
        " const aliases = " + json.dumps(semantic_aliases or []) + ";"
        " const validatedAliases = aliases.filter(alias => { try {"
        " const matches = document.querySelectorAll(alias);"
        " return matches.length === 1 && matches[0] === nodes[0]; } catch (_) { return false; } });"
        " const r = nodes[0].getBoundingClientRect();"
        " return {count: 1, validatedAliases, rect: {x: r.x, y: r.y, width: r.width, height: r.height}}; })()"
    )
    data = _unwrap_eval_json(_eval_text(session, script))
    if not isinstance(data, dict) or data.get("count") != 1 or not isinstance(data.get("rect"), dict):
        raise ValueError("reference surface selector is missing, ambiguous, or unmeasurable")
    rect = dict(data["rect"])
    if semantic_aliases is not None:
        validated = data.get("validatedAliases")
        if not isinstance(validated, list) or any(not isinstance(alias, str) or alias not in semantic_aliases for alias in validated):
            raise ValueError("reference semantic alias validation is unavailable or malformed")
        rect["validatedAliases"] = validated
    return rect


def scroll_reachability(session: str, requested_offset: float) -> dict[str, Any]:
    """Retain scroll-driver evidence without treating a request as progress."""
    result: dict[str, Any] = {"requestedOffset": requested_offset}
    try:
        data = _unwrap_eval_json(_eval_text(session, scroll_driver.diagnostic_script()))
    except Exception:  # noqa: BLE001 - crop verdict remains authoritative
        return result
    if isinstance(data, dict):
        if data.get("driver") in {"lenis", "locomotive", "element", "native"}:
            result["selectedDriver"] = data["driver"]
        if isinstance(data.get("offset"), int | float) and math.isfinite(float(data["offset"])):
            result["observedOffset"] = float(data["offset"])
    return result


def _surface_shown(session: str, selectors: list[str]) -> bool | None:
    """True when a selector finds one visible node, False when it is hidden, None when no selector finds one."""
    script = (
        "(() => { for (const selector of " + json.dumps(selectors) + ") {"
        " const nodes = document.querySelectorAll(selector); if (nodes.length !== 1) continue;"
        " const r = nodes[0].getBoundingClientRect(); let shown = getComputedStyle(nodes[0]).visibility === 'visible' &&"
        " r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;"
        " for (let n = nodes[0]; n; n = n.parentElement) shown = shown && Number(getComputedStyle(n).opacity) > 0.01;"
        " return {shown}; } return {}; })()"
    )
    data = _unwrap_eval_json(_eval_text(session, script))
    return data.get("shown") is True if isinstance(data, dict) and "shown" in data else None


LATE_SURFACE_MIN_DRAWN = 0.5
# A thin line across the window changes about 0.2 levels on average.
LINE_MIN_DRAWN = 0.1


def _surface_drawn(session: str, selector: str, folder: Path) -> float:
    """Mean change of the picture, in levels of 255, when this node alone is hidden. Other motion is taken off.

    A layer can be mounted and opaque under a section that covers it. Two pictures of the cover prove nothing.
    """
    hide = ("(() => { const node = document.querySelector(" + json.dumps(selector) + "); if (!node) return false;"
            " %s return true; })()")
    shots = [folder / name for name in ("shown.png", "again.png", "hidden.png")]
    taken = _screenshot(session, shots[0]) and _screenshot(session, shots[1])
    _eval_text(session, hide % "node.dataset.uiCloneVisibility = node.style.visibility; node.style.visibility = 'hidden';")
    try:
        taken = _screenshot(session, shots[2]) and taken
    finally:
        _eval_text(session, hide % "node.style.visibility = node.dataset.uiCloneVisibility || ''; delete node.dataset.uiCloneVisibility;")
    if not taken:
        return 0.0
    shown, again, hidden = (np.asarray(Image.open(path).convert("RGB"), dtype=np.int16) for path in shots)
    if not shown.shape == again.shape == hidden.shape:
        return 0.0
    return float(np.abs(hidden - again).mean() - np.abs(again - shown).mean())


def _late_surface_offset(session: str, selectors: list[str], bottom: float, folder: Path,
                         start: float = DEFAULT_VIEWPORT_HEIGHT, least: float = LATE_SURFACE_MIN_DRAWN) -> tuple[float, str] | None:
    """Scroll down to where a fixed surface that mounts late, or a sticky one, draws most, and return that offset and its selector."""
    best: tuple[float, float, str] | None = None
    offset = float(start)
    while offset <= bottom - DEFAULT_VIEWPORT_HEIGHT:
        _scroll_to(session, offset)
        time.sleep(0.3)
        name = next((name for name in selectors if _surface_shown(session, [name])), None)
        if name is not None:
            drawn = _surface_drawn(session, name, folder / f"{offset:06.0f}")
            if drawn >= least and (best is None or drawn > best[0]):
                best = (drawn, offset, name)
        offset += DEFAULT_VIEWPORT_HEIGHT
    return best[1:] if best else None


def _sticky_offset(session: str, selector: str, names: list[str], offset: float, bottom: float) -> float | None:
    """The offset that brings a surface to the top of the window when less than half of it shows at `offset`."""
    try:
        rect = surface_viewport_rect(session, selector, names) if names else surface_viewport_rect(session, selector)
        y, height = float(rect["y"]), float(rect["height"])
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        return None  # The measurement below reports the reason.
    if not (math.isfinite(y) and math.isfinite(height)) or height <= 0:
        return None
    shown = min(y + height, DEFAULT_VIEWPORT_HEIGHT) - max(y, 0.0)
    if y <= 0 or shown >= min(height, DEFAULT_VIEWPORT_HEIGHT) / 2 or offset + y >= bottom:
        return None
    return offset + y


def check_gpu_surface(
    ref_session: str,
    impl_session: str,
    surface: dict[str, Any],
    out_root: Path,
    *,
    ref_url: str,
    impl_url: str,
    intro_settle_ms: int | None = None,
    align_variants: bool = False,
    reference_width: int = REFERENCE_BBOX_WIDTH,
    surface_index: int = 0,
) -> dict[str, Any]:
    selector = surface.get("selector") if isinstance(surface.get("selector"), str) else None
    bbox_raw = surface.get("bbox")
    bbox: dict[str, Any] = bbox_raw if isinstance(bbox_raw, dict) else {}
    # Selectors can repeat (especially "canvas"); index survives slug truncation.
    slug = f"{_slug(selector or 'gpu-surface')}-{surface_index}"
    result: dict[str, Any] = {"selector": selector, "surfaceIndex": surface_index,
                              "artifactDir": str(out_root / "gpu" / slug)}

    if not selector:
        result["verdict"] = "incomplete"
        result["reason"] = "recon gpuSurfaces entry missing a selector"
        return result

    # Compare the same screen region on both sides: a clone rarely keeps the
    # original's selector path, so selector matching would fail good clones.
    span: dict[str, Any] = surface["range"] if isinstance(surface.get("range"), dict) else {}
    try:
        bbox_x, bbox_y, bbox_w, bbox_h = (float(bbox.get(key, 0.0)) for key in ("x", "y", "width", "height"))
        scroll_y = max(0.0, float(span.get("top", 0.0))) if surface.get("fixed") else max(0.0, bbox_y - 150.0)
        if not all(math.isfinite(value) for value in (bbox_x, bbox_y, bbox_w, bbox_h, scroll_y)) or bbox_w <= 0 or bbox_h <= 0:
            raise ValueError("surface geometry must be finite with positive dimensions")
    except (TypeError, ValueError, OverflowError) as exc:
        result.update(verdict="incomplete", reason=f"invalid surface capture geometry: {exc}")
        return result
    result["captureScrollY"] = scroll_y
    _open_at_width(ref_session, ref_url, reference_width)
    _open_at_width(impl_session, impl_url, reference_width)
    readiness = {
        "ref": wait_intro_settle(ref_session, out_root / "gpu" / slug / "settle-ref", intro_settle_ms) is not False,
        "impl": wait_intro_settle(impl_session, out_root / "gpu" / slug / "settle-impl", intro_settle_ms) is not False,
    }
    result["introReadiness"] = readiness
    if not all(readiness.values()):
        result.update(verdict="incomplete", reason="UNMEASURABLE: intro readiness not established")
        return result
    if align_variants:
        result["referenceVariant"] = align_reference_variant(
            ref_session, impl_session, out_root / "gpu" / slug / "variant", intro_settle_ms
        )
        if result["referenceVariant"].get("unmeasurable"):
            result.update(verdict="incomplete", reason="UNMEASURABLE: variant reload intro not ready")
            return result
    aliases = surface.get("semanticAliases")
    names = [alias for alias in aliases if isinstance(alias, str)] if isinstance(aliases, list) else []
    bottom = span.get("bottom")
    if surface.get("fixed") and names and isinstance(bottom, int | float) and math.isfinite(bottom):
        # Recon scrolls the whole page first, so it can record a layer that a new visit has not mounted yet.
        _scroll_to(ref_session, scroll_y)
        time.sleep(0.3)
        if _surface_shown(ref_session, names) is None:
            late = _late_surface_offset(ref_session, names, float(bottom), out_root / "gpu" / slug / "late")
            if late is not None:
                scroll_y, selector = late
                result.update(captureScrollY=scroll_y, mountsOnScroll=True)
                for offset in range(DEFAULT_VIEWPORT_HEIGHT, int(scroll_y), DEFAULT_VIEWPORT_HEIGHT):
                    _scroll_to(impl_session, offset)
                    time.sleep(0.3)
    if surface.get("fixed") and isinstance(bottom, int | float) and math.isfinite(bottom):
        # A sticky surface can start far below the top of its section, so the section's top does not show it.
        _scroll_to(ref_session, scroll_y)
        time.sleep(0.3)
        lower = _sticky_offset(ref_session, selector, names, scroll_y, float(bottom))
        if lower is not None:
            # It can arrive empty and draw only further down.
            drawing = _late_surface_offset(ref_session, names or [selector], float(bottom), out_root / "gpu" / slug / "sticky", lower, LINE_MIN_DRAWN)
            result.update(captureScrollY=drawing[0] if drawing else lower, belowSectionTop=True)
            if drawing is None:
                result.update(verdict="incomplete", reason="UNMEASURABLE: the surface was not seen to draw at any offset of its section")
                return result
            scroll_y, selector = drawing
            for offset in range(DEFAULT_VIEWPORT_HEIGHT, int(scroll_y), DEFAULT_VIEWPORT_HEIGHT):
                _scroll_to(impl_session, offset)
                time.sleep(0.3)
    # Both pages arrive and are photographed together: an entrance that has ended on one side is not a difference.
    _both(partial(_scroll_to, ref_session, scroll_y), partial(_scroll_to, impl_session, scroll_y))
    time.sleep(0.3)
    result["scrollReachability"] = scroll_reachability(ref_session, scroll_y)

    try:
        if isinstance(aliases, list):
            live_rect = surface_viewport_rect(ref_session, selector, names)
            if not isinstance(live_rect.get("validatedAliases"), list):
                raise ValueError("reference semantic alias validation is unavailable")
            result["validatedReferenceAliases"] = live_rect.pop("validatedAliases")
        else:
            live_rect = surface_viewport_rect(ref_session, selector)
        x, y, width, height = (float(live_rect[key]) for key in ("x", "y", "width", "height"))
        if not all(math.isfinite(value) for value in (x, y, width, height)) or width <= 0 or height <= 0:
            raise ValueError("live surface geometry must be finite with positive dimensions")
        region = (
            int(max(0.0, x)), int(max(0.0, y)),
            int(min(float(reference_width), x + width)),
            int(min(float(DEFAULT_VIEWPORT_HEIGHT), y + height)),
        )
        result.update(liveReferenceRect=live_rect, captureRegion=list(region))
        result["scrollReachability"]["liveReferenceRect"] = live_rect
        if region[2] <= region[0] or region[3] <= region[1]:
            raise ValueError("reference target not reached: intended surface region is outside the capture viewport or has an invalid crop")
    except (KeyError, TypeError, ValueError, OverflowError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        result.update(verdict="incomplete", reason=f"surface crop is unmeasurable: {exc}")
        return result

    (ref_frames, ref_context), (impl_frames, impl_context) = _both(
        partial(capture_gpu_sample, ref_session, out_root / "gpu" / slug / "ref"),
        partial(capture_gpu_sample, impl_session, out_root / "gpu" / slug / "impl"),
    )
    result["samplingContext"] = {"ref": ref_context, "impl": impl_context}
    context_problems = [f"{side} sampling visibility {context['visibility']}"
                        for side, context in result["samplingContext"].items()
                        if context["visibility"] != "visible-at-boundaries"]
    context_reason = "UNMEASURABLE: " + "; ".join(context_problems) if context_problems else None
    if not ref_frames or not impl_frames:
        result["verdict"] = "incomplete" if context_reason else "fail"
        result["reason"] = context_reason or "failed to capture motion frames for one or both sides"
        return result

    try:
        ref_frames = crop_frames(ref_frames, region)
        impl_frames = crop_frames(impl_frames, region)
    except (OSError, ValueError) as exc:
        result.update(verdict="incomplete", reason=f"surface frame crop failed: {exc}")
        return result
    if not ref_frames or not impl_frames:
        result.update(verdict="incomplete", reason="intended surface crop is invalid for one or more captured frames")
        return result

    try:
        result["sequenceDiagnostics"] = surface_sequence_diagnostics(
            ref_frames, impl_frames, sampling_context=result["samplingContext"],
        )
    except Exception as exc:  # noqa: BLE001 - optional diagnostics cannot interrupt canonical QA
        result["sequenceDiagnostics"] = {
            "status": "unavailable", "diagnosticOnly": True, "acceptanceEligible": False,
            "phaseAligned": False, "reason": f"{type(exc).__name__}: {str(exc)[:500]}",
        }
    ref_summary = canvas_motion.motion_summary_from_paths(ref_frames)
    impl_summary = canvas_motion.motion_summary_from_paths(impl_frames)
    result["motionSummaries"] = {
        side: {key: summary.get(key) for key in ("frameCount", "meanFrameDelta", "animates", "changes")}
        for side, summary in (("ref", ref_summary), ("impl", impl_summary))
    }
    result["refAnimates"] = ref_summary.get("animates")
    result["implAnimates"] = impl_summary.get("animates")
    if context_reason:
        result.update(verdict="incomplete", reason=context_reason)
    else:
        status, reason = canvas_motion.motion_verdict(ref_summary, impl_summary)
        result.update(verdict=status, reason=reason)
    return result


def _slug(text: str) -> str:
    out = "".join(c if c.isalnum() else "-" for c in text).strip("-")
    return out[:60] or "surface"


LIVE_GPU_TYPES = gpu_track.LIVE_CONTEXTS
GPU_OVERLAP_MIN = 0.3
STACKED_CANVASES = "ambiguous implementation surface geometry: multiple canvases overlap the reference region"


def _add_live_aliases(session: str, rows: list[dict[str, Any]], aliases: list[str]) -> None:
    """Ask the page which canvas a reference alias finds. The surface map names a canvas with a class by that class only."""
    locators = [row.get("selector") for row in rows]
    script = (
        "(() => { const one = selector => { try { const nodes = document.querySelectorAll(selector);"
        " return {count: nodes.length, node: nodes.length === 1 ? nodes[0] : null}; } catch (_) { return {count: 0, node: null}; } };"
        " const own = " + json.dumps(locators) + ".map(selector => selector ? one(selector).node : null);"
        " return " + json.dumps(aliases) + ".map(alias => { const found = one(alias);"
        " return {alias, count: found.count, row: found.node ? own.indexOf(found.node) : -1}; }); })()"
    )
    found = _unwrap_eval_json(_eval_text(session, script))
    for item in found if isinstance(found, list) else []:
        at = item.get("row") if isinstance(item, dict) else None
        if type(at) is not int or not 0 <= at < len(rows) or item.get("count") != 1 or item.get("alias") not in aliases:
            continue
        known = rows[at].get("semanticAliases")
        rows[at]["semanticAliases"] = sorted({*(known if isinstance(known, list) else []), item["alias"]})


def impl_gpu_surfaces(
    session: str, impl_url: str, init_wrapper: Path, settle_ms: int | None,
    *, scroll_y: float = 0.0, target_rect: dict[str, Any] | None = None,
    viewport_width: int = REFERENCE_BBOX_WIDTH, aliases: list[str] | None = None,
) -> list[dict[str, Any]] | None:
    """Surface map of the clone at the reference capture offset.

    The init script records which context each canvas actually requested, so
    a captured `<canvas>` with nothing drawing into it (CANVAS_UNKNOWN) is told
    apart from a live WebGL/WebGPU renderer. None when the probe cannot run.
    """
    try:
        _run_agent_browser(
            ["agent-browser", "--session", session, "--init-script", str(init_wrapper), "open", impl_url]
        )
        _set_viewport(session, viewport_width, DEFAULT_VIEWPORT_HEIGHT)
        _reload(session)
        # Inside the recon folder, so that readiness finds the loader history there.
        with tempfile.TemporaryDirectory(prefix="ui-clone-gpu-ready-", dir=init_wrapper.parent) as settle_dir:
            if wait_intro_settle(session, Path(settle_dir), settle_ms) is False:
                return None
        _scroll_to(session, scroll_y)
        time.sleep(0.3)
        deadline = time.monotonic() + GPU_LIVENESS_CONTEXT_WAIT_S
        while True:
            data = _unwrap_eval_json(_eval_text(session, "(() => JSON.stringify(surfaceMap()))()"))
            surfaces = data.get("surfaces") if isinstance(data, dict) else None
            rows = [row for row in surfaces if isinstance(row, dict)] if isinstance(surfaces, list) else []
            if isinstance(data, dict) and isinstance(data.get("captureState"), dict):
                for row in rows:
                    row["captureState"] = data["captureState"]
            if aliases:
                _add_live_aliases(session, rows, aliases)
            if target_rect is None or gpu_liveness(
                {"contextType": "WEBGL2"}, rows, live_reference_rect=target_rect,
            )[0] or time.monotonic() >= deadline:
                return rows
            time.sleep(0.5)
    except Exception:  # noqa: BLE001 - liveness is skipped, not failed, when the probe cannot run
        return None
    finally:
        _run_agent_browser(["agent-browser", "--session", session, "close"])


Rect = tuple[float, float, float, float]


def _overlap_fraction(a: Rect, b: Rect) -> float:
    """Intersection area over the smaller rect's area; rects are (x, y, w, h)."""
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    smaller = min(a[2] * a[3], b[2] * b[3])
    return (ix * iy) / smaller if smaller > 0 else 0.0


def _covers_region(ref_rect: Rect, rect: Rect) -> bool:
    """Whether two boxes start at about the same place and share enough area."""
    return (
        abs(ref_rect[0] - rect[0]) <= max(GPU_ORIGIN_TOLERANCE_MIN_PX, GPU_ORIGIN_TOLERANCE_FRAC * min(ref_rect[2], rect[2]))
        and abs(ref_rect[1] - rect[1]) <= max(GPU_ORIGIN_TOLERANCE_MIN_PX, GPU_ORIGIN_TOLERANCE_FRAC * min(ref_rect[3], rect[3]))
        and _overlap_fraction(ref_rect, rect) >= GPU_OVERLAP_MIN
    )


def _row_rect(row: dict[str, Any]) -> Rect:
    rect = row["rect"] if isinstance(row.get("rect"), dict) else {}
    return float(rect.get("x", 0)), float(rect.get("y", 0)), float(rect.get("w", 0)), float(rect.get("h", 0))


def pair_stacked_canvases(
    ref_surface: dict[str, Any], ref_surfaces: list[dict[str, Any]] | None,
    impl_surfaces: list[dict[str, Any]], live_reference_rect: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Pair canvases that the reference stacks too, by their kind and document order.

    Both pages must stack the same number of canvases over the region, with the
    same known kinds in the same order and each pair in the same place. Any
    difference keeps the refusal. The pair says which canvas to require, not
    that it draws the same thing: motion and pixels are still compared.
    """
    x, y, width, height = (float(live_reference_rect.get(key, 0)) for key in ("x", "y", "width", "height"))
    region = (x, y, width, height)
    record: dict[str, Any] = {"basis": "kind-and-document-order", "paired": False}
    if ref_surfaces is None:
        return None, {**record, "reason": "reference canvases could not be read"}
    ref_stack = [row for row in ref_surfaces if _covers_region(region, _row_rect(row))]
    impl_stack = [row for row in impl_surfaces if _covers_region(region, _row_rect(row))]
    ref_kinds, impl_kinds = ([str(row.get("surface")) for row in stack] for stack in (ref_stack, impl_stack))
    record.update(referenceKinds=ref_kinds, implementationKinds=impl_kinds)
    if len(ref_stack) < 2 or ref_kinds != impl_kinds:
        return None, {**record, "reason": "the reference does not stack the same kinds of canvas in the same order"}
    if any(kind not in LIVE_GPU_TYPES and kind != "CANVAS2D" for kind in ref_kinds):
        return None, {**record, "reason": "a stacked surface has no known canvas context"}
    if not all(_covers_region(_row_rect(a), _row_rect(b)) for a, b in zip(ref_stack, impl_stack, strict=True)):
        return None, {**record, "reason": "a stacked canvas is in another place than its counterpart"}
    ranks = [i for i, row in enumerate(ref_stack) if row.get("selector") and row["selector"] == ref_surface.get("selector")]
    if len(ranks) != 1 or ref_kinds[ranks[0]] != ref_surface.get("contextType"):
        return None, {**record, "reason": "the reference surface is not one identified canvas of its stack"}
    if ref_kinds[ranks[0]] not in LIVE_GPU_TYPES:
        return None, {**record, "reason": "the reference surface is not a WebGL/WebGPU context"}
    return impl_stack[ranks[0]], {**record, "paired": True, "position": ranks[0] + 1, "count": len(ref_stack)}


def _gpu_liveness_match(
    ref_surface: dict[str, Any], impl_surfaces: list[dict[str, Any]],
    *, live_reference_rect: dict[str, Any] | None = None,
    validated_reference_aliases: list[str] | None = None,
) -> tuple[bool, str, dict[str, Any] | None]:
    """Does the clone run a live WebGL/WebGPU context where the reference does?

    A static image, CSS gradient, or dead captured canvas can pass frame
    comparisons when the original shader moves slowly (2024.feconf.kr's sun
    sphere), so a live-context surface needs a live context in the clone.
    """
    if ref_surface.get("contextType") not in LIVE_GPU_TYPES:
        return True, "reference surface is not a WebGL/WebGPU context", None
    bbox = live_reference_rect if live_reference_rect is not None else (
        ref_surface["bbox"] if isinstance(ref_surface.get("bbox"), dict) else {}
    )
    ref_rect = (
        float(bbox.get("x", 0)), float(bbox.get("y", 0)), float(bbox.get("width", 0)), float(bbox.get("height", 0))
    )
    selector = ref_surface.get("selector")
    identified = [row for row in impl_surfaces if selector and row.get("selector") == selector]
    if len(identified) > 1:
        return False, "ambiguous implementation surface identity: multiple canvases have the reference selector", None
    # Structural paths locate within one document, not across independently
    # authored DOM trees. Stored recon aliases are never considered validated.
    structural = isinstance(selector, str) and (selector == "canvas" or ">" in selector or ":nth-" in selector)
    if structural or validated_reference_aliases is not None:
        identified = []
    if validated_reference_aliases:
        aliases = set(validated_reference_aliases)
        for row in impl_surfaces:
            observations = row.get("semanticAliasMatches")
            observations = observations if isinstance(observations, list) else []
            matching = [entry for entry in observations if isinstance(entry, dict) and entry.get("selector") in aliases]
            if any(entry.get("count") != 1 for entry in matching):
                return False, "ambiguous implementation semantic alias: selector has multiple matches", None
            row_aliases = row.get("semanticAliases")
            row_aliases = row_aliases if isinstance(row_aliases, list) else []
            if matching or any(isinstance(alias, str) and alias in aliases for alias in row_aliases):
                identified.append(row)
        if len(identified) > 1:
            return False, "ambiguous implementation semantic aliases: conflicting aliases identify different canvases", None
        if not identified:
            return False, "validated reference semantic aliases do not identify an implementation canvas", None
    candidates = identified or impl_surfaces
    seen: list[str] = []
    overlapping: list[dict[str, Any]] = []
    live_elsewhere: list[tuple[float, float, str]] = []
    for surface in candidates:
        rect = surface["rect"] if isinstance(surface.get("rect"), dict) else {}
        impl_rect = (float(rect.get("x", 0)), float(rect.get("y", 0)), float(rect.get("w", 0)), float(rect.get("h", 0)))
        kind = str(surface.get("surface"))
        if not _covers_region(ref_rect, impl_rect):
            if kind in LIVE_GPU_TYPES and impl_rect[2] > 0 and impl_rect[3] > 0:
                live_elsewhere.append((impl_rect[0] - ref_rect[0], impl_rect[1] - ref_rect[1], kind))
            continue
        seen.append(kind)
        overlapping.append(surface)
    # A region shared by several canvases cannot identify which renderer owns
    # the reference effect. Do not choose whichever candidate happens to be live.
    if len(seen) > 1:
        return False, STACKED_CANVASES, None
    if len(seen) == 1 and seen[0] in LIVE_GPU_TYPES:
        return True, f"clone renders {seen[0]} over this region", overlapping[0]
    if live_elsewhere and not seen:
        dx, dy, kind = min(live_elsewhere, key=lambda row: abs(row[0]) + abs(row[1]))
        return False, (
            f"clone has a live {kind} canvas, but none overlaps the reference region at the matched scroll "
            f"position (nearest viewport origin offset x={dx:+.0f}px, y={dy:+.0f}px); check layout and pin state"
        ), None
    found = ", ".join(sorted(set(seen))) or "no canvas"
    return False, (
        f"clone has {found} over this region but no live WebGL/WebGPU context: a static image, CSS "
        "gradient, or dead captured canvas stands in for the reference shader; rebuild it on the GPU "
        "track or report it as an approximation"
    ), None


def gpu_liveness(
    ref_surface: dict[str, Any], impl_surfaces: list[dict[str, Any]],
    *, live_reference_rect: dict[str, Any] | None = None,
    validated_reference_aliases: list[str] | None = None,
) -> tuple[bool, str]:
    live, reason, _ = _gpu_liveness_match(
        ref_surface, impl_surfaces, live_reference_rect=live_reference_rect,
        validated_reference_aliases=validated_reference_aliases,
    )
    return live, reason


def _record_gpu_assignment(
    result: dict[str, Any], candidate: dict[str, Any], *, viewport_width: int,
    capture_scroll_y: float, assignments: dict[tuple[Any, ...], dict[str, Any]],
) -> None:
    """Reject many-to-one correspondence at the same physical capture state."""
    locator = candidate.get("selector")
    result["matchedImplementation"] = {
        "id": candidate.get("id"), "selector": locator, "contextType": candidate.get("surface"),
        "rect": candidate.get("rect"), "viewportWidth": viewport_width, "captureScrollY": capture_scroll_y,
    }
    if not isinstance(locator, str) or not locator:
        result.update(verdict="incomplete", implLive=None, reason="matched implementation canvas lacks a unique locator")
        return
    state = candidate.get("captureState")
    state = state if isinstance(state, dict) else {}
    physical = [state.get(name) for name in ("width", "height", "scrollX", "scrollY")]
    if not all(isinstance(value, int | float) and math.isfinite(float(value)) for value in physical):
        result.update(verdict="incomplete", implLive=None, reason="implementation capture state unavailable for GPU correspondence")
        return
    result["matchedImplementation"]["captureState"] = state
    key = (viewport_width, capture_scroll_y, *physical, locator)
    prior = assignments.get(key)
    if prior is not None and prior is not result:
        for row in (prior, result):
            row.update(verdict="incomplete", implLive=None,
                       reason="ambiguous GPU correspondence: distinct reference surfaces map to one implementation canvas at the same capture state")
    else:
        assignments[key] = result
