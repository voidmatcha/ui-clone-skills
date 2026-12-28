"""ui_clone.fast.qa — one final QA pass for the fast (unified) clone flow.

Uses the repository's compact measured-comparison method: compare
section/document HEIGHT first, then diff per-viewport
SLICES with GPU regions masked out (never diffed pixel-for-pixel), and verify
GPU surfaces separately by behavior (renders? animates? matching palette?)
using ``ui_clone.canvas_motion`` rather than re-implementing motion
detection.

Known measurement trap this module guards against: capturing a page's first
slice while an intro overlay is still up produces a large false diff (a prior
benchmark run measured ~92% on exactly this). Both ref and impl are held
until observed loader/document readiness follows ``recon.json``'s minimum
``introSettleMs`` delay. Stable pixels alone cannot prove that a loader exited.

Degrades gracefully with no ``recon.json``: falls back to default widths,
skips section-height parity and GPU verification, and observes intro readiness
without a precomputed delay.

CLI:
    python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> \\
        [--ref-root tmp/ref] [--scope desktop|responsive|custom] [--widths 1440] \\
        [--slice-threshold 0.03] [--ssim-threshold 0.90]

Exit codes: 0 all checks passed, 1 some check failed, 2 usage/environment
error (bad args, agent-browser missing, image unreadable).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import sys
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
from PIL import Image

from ui_clone import build_stamp
from ui_clone.fast import (
    autoplay,
    capture_block,
    entry_survey,
    fidelity,
    frame_uniformity,
    gpu_track,
    held_recheck,
    machine,
    motion_inventory,
    reference_quality,
    scroll_driver,
    stochastic,
)
from ui_clone.fast import (
    scroll_coverage as reachable_coverage,
)
from ui_clone.fast.qa_browser import (
    _GPU_TOGGLE_SELECTORS,
    DEFAULT_VIEWPORT_HEIGHT,
    DEFAULT_WIDTHS,
    GPU_TOGGLE_LOSSES,
    NAVIGATION_EVENTS,
    _align_pointer,
    _color_scheme,
    _doc_height,
    _element_height,
    _eval_text,
    _inner_width,
    _open_at_width,
    _run_agent_browser,
    _scroll_driver,
    _scroll_position,
    _scroll_to,
    _selector_exists,
    _unwrap_eval_json,
    align_reference_variant,
    has_reference_variants,
    install_gpu_toggle,
    wait_intro_settle,
)
from ui_clone.fast.qa_browser import _reload as _reload
from ui_clone.fast.qa_browser import _screenshot as _screenshot
from ui_clone.fast.qa_calibration import (
    capture_reload_frames,
    envelope_candidates,
    envelope_enabled,
    record_clone_reloads,
    record_envelope_reloads,
    reload_sample_count,
    run_independent_calibration,
    run_rendered_reload_calibration,
)
from ui_clone.fast.qa_compare import (
    DEFAULT_SLICE_THRESHOLD,
    DEFAULT_SSIM_THRESHOLD,
    REFERENCE_BBOX_WIDTH,
)
from ui_clone.fast.qa_compare import compare_slice as compare_slice
from ui_clone.fast.qa_dom_strategy import detect_dom_strategy
from ui_clone.fast.qa_gpu import (
    LIVE_GPU_TYPES,
    STACKED_CANVASES,
    _gpu_liveness_match,
    _record_gpu_assignment,
    check_gpu_surface,
    impl_gpu_surfaces,
    pair_stacked_canvases,
)
from ui_clone.fast.qa_health import run_health
from ui_clone.fast.qa_report import (
    apply_completion_scope,
    build_markdown,
    build_report,
    refresh_completion,
    section_quick_results,
    source_compare_line,
)
from ui_clone.fast.qa_slice import _both, capture_and_compare_slice, wait_slice_settled
from ui_clone.fast.recon import validate_component
from ui_clone.impl_inputs import snapshot_impl_inputs

# The names imported as themselves above are not used in this file. Other checks receive this
# module as an argument and call them on it (qa_motion's checks, hover_routes, entry_step,
# extract-components.sh), and some of those calls sit inside a broad except: do not remove them.


RESPONSIVE_WIDTHS: tuple[int, ...] = (1440, 768, 390)
# Desktop-band widths between the three main ones: fluid layouts often break
# between breakpoints. Checked for heights and the DOM layer only.
DEFAULT_BAND_WIDTHS: tuple[int, ...] = (1024, 1280, 1600)

# Relative tolerance for document/section height parity. Below this, a
# height delta is treated as layout jitter (fonts, lazy images); at/above,
# it is a real structural mismatch worth flagging before pixels are diffed.
HEIGHT_TOLERANCE_FRAC = 0.05
HEIGHT_TOLERANCE_MIN_PX = 24

USAGE = """python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> \\
    [--ref-root tmp/ref] [--scope desktop|responsive|custom] [--widths 1440] \\
    [--slice-threshold 0.03] [--ssim-threshold 0.90]"""


# --------------------------------------------------------------------------
# recon.json loading (degrades gracefully when absent)
# --------------------------------------------------------------------------


def load_recon(ref_root: Path) -> dict[str, Any] | None:
    recon_path = ref_root / "recon.json"
    if not recon_path.is_file():
        return None
    try:
        data = json.loads(recon_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def resolve_widths(recon: dict[str, Any] | None, override: list[int] | None) -> list[int]:
    # Recon may be a targeted capture. Only an explicit QA override may narrow
    # the final sweep; recon metadata cannot replace its canonical widths.
    if override:
        return override
    return list(DEFAULT_WIDTHS)


def resolve_intro_settle_ms(recon: dict[str, Any] | None) -> int | None:
    if not recon:
        return None
    value = recon.get("introSettleMs")
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return int(value)
    return None


# --------------------------------------------------------------------------
# height parity
# --------------------------------------------------------------------------


def heights_match(ref_h: float, impl_h: float) -> bool:
    # A 0 or non-finite height is a failed measurement, never a match.
    if not (math.isfinite(ref_h) and math.isfinite(impl_h)) or ref_h <= 0 or impl_h <= 0:
        return False
    tol = max(HEIGHT_TOLERANCE_MIN_PX, ref_h * HEIGHT_TOLERANCE_FRAC)
    return abs(ref_h - impl_h) <= tol


def section_height_report(
    ref_session: str, impl_session: str, sections: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        selector = section.get("selector")
        slug = section.get("slug") or section.get("index")
        row: dict[str, Any] = {"slug": slug, "selector": selector}
        if not isinstance(selector, str) or not selector:
            row["status"] = "skip"
            row["reason"] = "no selector recorded"
            rows.append(row)
            continue
        if not _selector_exists(impl_session, selector):
            row["status"] = "missing"
            row["reason"] = f"selector {selector!r} not found in impl"
            rows.append(row)
            continue
        ref_height = _element_height(ref_session, selector)
        impl_height = _element_height(impl_session, selector)
        row["refHeight"] = ref_height
        row["implHeight"] = impl_height
        if ref_height is None or impl_height is None:
            row["status"] = "error"
            row["reason"] = "could not measure height on one or both sides"
        else:
            ok = heights_match(ref_height, impl_height)
            row["status"] = "pass" if ok else "fail"
            if not ok:
                row["reason"] = f"height delta {abs(ref_height - impl_height):.0f}px exceeds tolerance"
        rows.append(row)
    return rows


def observed_section_extent(
    session: str, sections: list[dict[str, Any]], driver_height: float,
) -> dict[str, Any] | None:
    """Find recorded content sections beyond a driver's reachable viewport.

    This is a coverage check, not a replacement scroll driver. A large fixed
    decoration alone cannot establish that a virtual page is scrollable.
    """
    selectors = [
        section.get("selector") for section in sections
        if isinstance(section, dict) and isinstance(section.get("selector"), str)
    ]
    if not selectors:
        return None
    script = (
        "(() => { const selectors = " + json.dumps(selectors) + "; const rows = [];"
        " for (const selector of selectors) { let el; try { el = document.querySelector(selector); } catch (_) { continue; }"
        " if (!el) continue; const style = getComputedStyle(el), rect = el.getBoundingClientRect();"
        " let hidden = false; for (let node = el; node; node = node.parentElement) {"
        "  const state = getComputedStyle(node);"
        "  if (state.display === 'none' || (node === el && state.visibility === 'hidden') || Number(state.opacity) === 0"
        "   || node.hidden) { hidden = true; break; }"
        " }"
        " if (hidden"
        " || style.position === 'fixed' || style.position === 'sticky' || rect.width <= 0 || rect.height <= 0"
        " || rect.right <= 0 || rect.left >= innerWidth) continue;"
        " const tag = el.tagName.toLowerCase();"
        " if (['canvas','img','video','svg','picture'].includes(tag)) continue;"
        " const meaningful = ['section','main','article','form'].includes(tag)"
        " || !!el.querySelector('h1,h2,h3,p,button,a,form');"
        " if (!meaningful) continue;"
        " rows.push({selector, top: rect.top, bottom: rect.bottom}); }"
        " return JSON.stringify(rows); })()"
    )
    try:
        rows = _unwrap_eval_json(_eval_text(session, script))
    except Exception:  # noqa: BLE001 - absence of geometry does not invent coverage
        return None
    if not isinstance(rows, list):
        return None
    lower = [
        row for row in rows
        if isinstance(row, dict)
        and isinstance(row.get("top"), int | float)
        and isinstance(row.get("bottom"), int | float)
        and float(row["top"]) > driver_height + 16
        and float(row["bottom"]) > float(row["top"])
    ]
    lower.sort(key=lambda row: float(row["top"]))
    if len(lower) < 2 or float(lower[-1]["top"]) - float(lower[0]["top"]) < 100:
        return None
    return {
        "driverHeight": driver_height,
        "observedContentExtent": max(float(row["bottom"]) for row in lower),
        "uncoveredSelectors": [str(row["selector"]) for row in lower],
    }


# --------------------------------------------------------------------------
# per-width run
# --------------------------------------------------------------------------


def run_page_checks(
    ref_session: str, impl_session: str, *, width: int, ref_root: Path, recon: dict[str, Any] | None,
    source_root: Path | None = None,
    primary_width: int = REFERENCE_BBOX_WIDTH,
    entry: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Motion checks (keyframes, scroll reveals, transitions that fire) at the
    reference width, then content checks (typography, images, text) at every main
    width. Motion runs first on the freshly loaded pages: the image check
    scrolls the whole page, which fires every scroll reveal, and a later
    reveal check then saw the reference itself "visible at load" (a 2024
    reference-vs-reference run failed 24/44 reveals). A crash in one module is
    recorded as a failed row, not a QA abort."""
    from ui_clone.fast.qa_content import run_content_checks
    from ui_clone.fast.qa_motion import run_motion_checks

    out_dir = ref_root / "checks" / str(width)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    if width == primary_width:
        motion_path = (source_root or ref_root) / "motion.json"
        try:
            motion_present = motion_path.is_file()
            motion = json.loads(motion_path.read_text(encoding="utf-8")) if motion_present else None
            if motion_present and not isinstance(motion, dict):
                raise ValueError("motion.json must contain an object")
        except (OSError, ValueError):
            rows.append({"name": "transition-fires", "pass": False, "status": "unmeasurable",
                         "detail": "motion.json is unreadable; reference transitions are unmeasurable"})
            motion = None
        try:
            # Caller-authored observers are separate from captured site metadata.
            observer_path = (source_root or ref_root) / "reveal-state-observers.json"
            observer_options: dict[str, Any] = {}
            if observer_path.exists():
                try:
                    observers = json.loads(observer_path.read_text(encoding="utf-8"))
                    if not isinstance(observers, dict):
                        raise ValueError("observer configuration must contain an object")
                except (OSError, ValueError) as exc:
                    observers = {"_loadError": str(exc)}
                observer_options["reveal_state_observers"] = observers
                observer_options["reveal_state_observer_root"] = observer_path.parent
            motion_rows = run_motion_checks(
                ref_session, impl_session, width=width, out_dir=out_dir, recon=recon, motion=motion,
                **observer_options,
            )
            rows += [row for row in motion_rows if not (
                row.get("name") == "transition-fires"
                and any(item.get("name") == "transition-fires" for item in rows)
            )]
        except Exception as exc:  # noqa: BLE001 - reported as a failing row
            rows.append({"name": "motion-checks", "pass": False, "detail": f"crashed: {exc}"})
    try:
        rows += run_content_checks(ref_session, impl_session, width=width, out_dir=out_dir,
                                   recon=recon, entry=entry)
    except Exception as exc:  # noqa: BLE001 - reported as a failing row
        rows.append({"name": "content-checks", "pass": False, "detail": f"crashed: {exc}"})
    return rows


def repeated_slice_issue(slices: list[dict[str, Any]], ref_height: float) -> tuple[str | None, str | None]:
    """Flag a whole-page sweep that only photographed the same fixed surface."""
    if (len(slices) < 3 or len({row.get("offset") for row in slices}) < 3
            or ref_height <= 2 * DEFAULT_VIEWPORT_HEIGHT):
        return None, None
    hashes: dict[str, set[str]] = {"refPath": set(), "implPath": set()}
    baselines: dict[str, np.ndarray] = {}
    near_identical = {"refPath": True, "implPath": True}
    for row in slices:
        for key in hashes:
            path = row.get(key)
            if not isinstance(path, str):
                return "slice-evidence-unreadable", f"no picture of scroll slice {row.get('offset')}: {row.get('reason') or f'missing {key}'}"
            try:
                with Image.open(path) as source:
                    image = source.convert("RGB")
                    digest = hashlib.sha256(image.size[0].to_bytes(4, "big")
                                            + image.size[1].to_bytes(4, "big") + image.tobytes()).hexdigest()
                    if digest not in hashes[key] and near_identical[key]:
                        pixels = np.asarray(image)
                    else:
                        pixels = None
            except (OSError, ValueError):
                return "slice-evidence-unreadable", f"unreadable {key} for scroll slice {row.get('offset')}"
            hashes[key].add(digest)
            if pixels is None:
                continue
            baseline = baselines.get(key)
            if baseline is None:
                baselines[key] = pixels
            elif near_identical[key]:
                if pixels.shape != baseline.shape:
                    near_identical[key] = False
                    continue
                changed = np.any(pixels != baseline, axis=2)
                count = int(np.count_nonzero(changed))
                # Permit only sparse, low-amplitude pixel noise. Distinct content
                # and even a full-frame one-level colour change remain measurable.
                if count > max(1, pixels.shape[0] * pixels.shape[1] // 1000):
                    near_identical[key] = False
                elif count:
                    delta = np.abs(pixels[changed].astype(np.int16) - baseline[changed].astype(np.int16))
                    near_identical[key] = bool(np.max(delta) <= 2)
    if all(len(values) == 1 for values in hashes.values()):
        return "repeated-slices", (
            f"all {len(slices)} slices are pixel-identical (fixed overlay or non-scrolling document)"
        )
    if all(near_identical.values()):
        return "repeated-slices", (
            f"all {len(slices)} slices are perceptually identical (fixed overlay or non-scrolling document)"
        )
    return None, None


def scroll_takeover(landed: dict[str, float], again: dict[str, float], expected: float, last: float) -> bool:
    """True when both pages moved the same scroll on to the same resting place.

    A page can take over the scroll and carry the visitor to its next stop. A driver
    that does not move the page never gets further down, so it is not one.
    """
    ref, impl = landed["reference"], landed["implementation"]
    return (all(math.isfinite(value) for value in (ref, impl, *again.values()))
            and abs(ref - impl) <= 2 and all(abs(again[side] - landed[side]) <= 2 for side in landed)
            and ref > last + 2 and abs(ref - expected) < DEFAULT_VIEWPORT_HEIGHT)


def _keep_progress(slice_dir: Path, width: int, offsets: list[int], rows: list[dict[str, Any]]) -> None:
    """Keep measured rows on disk, so a stopped run does not lose them. This is never a verdict."""
    last = rows[-1]
    ssim, layer = last.get("ssim"), ""
    rendered = last.get("rendered") or {}
    if not last.get("pass") and last.get("domPass") and isinstance(rendered.get("ssim"), float):
        ssim, layer = rendered["ssim"], "rendered "  # the layer that failed
    print(f"qa {width}px: screen {len(rows)}/{len(offsets)} at {last['offset']} "
          f"{'pass' if last.get('pass') else last.get('status') or 'fail'}"
          f"{f' {layer}ssim {ssim:.3f}' if isinstance(ssim, float) else ''}", file=sys.stderr, flush=True)
    slice_dir.mkdir(parents=True, exist_ok=True)
    (slice_dir / "progress.json").write_text(json.dumps({
        "status": "incomplete", "note": "Rows measured so far, before reload calibration. Not a verdict.",
        "notMeasured": offsets[len(rows):], "slices": rows}, indent=1, default=str) + "\n", encoding="utf-8")


def run_width(
    ref_session: str,
    impl_session: str,
    width: int,
    *,
    ref_url: str,
    impl_url: str,
    ref_root: Path,
    recon: dict[str, Any] | None,
    intro_settle_ms: int | None,
    slice_threshold: float,
    ssim_threshold: float,
    band: bool = False,
    source_root: Path | None = None,
    stochastic_source: dict[str, Any] | None = None,
    offsets_override: list[int] | None = None,
    primary_width: int = REFERENCE_BBOX_WIDTH,
    entry_selector: str | None = None,
    entry_target: str | None = None,
) -> dict[str, Any]:
    if offsets_override is not None and (
        not offsets_override or any(type(offset) is not int or offset < 0 for offset in offsets_override)
    ):
        raise ValueError("slice offsets must be a nonempty list of nonnegative integers")
    if offsets_override is not None and len(set(offsets_override)) != len(offsets_override):
        raise ValueError("duplicate slice offsets require separate attempts to preserve visit artifacts")
    _open_at_width(ref_session, ref_url, width)
    _open_at_width(impl_session, impl_url, width)
    viewport_widths = {"ref": _inner_width(ref_session), "impl": _inner_width(impl_session)}
    if any(w and w != width for w in viewport_widths.values()):
        raise RuntimeError(f"viewport did not apply at width {width}: {viewport_widths}")
    intro_settled = (
        wait_intro_settle(ref_session, ref_root / "_settle" / str(width) / "ref", intro_settle_ms) is not False
    )
    impl_intro_settled = wait_intro_settle(impl_session, ref_root / "_settle" / str(width) / "impl", intro_settle_ms) is not False
    recapture_settle_ms = frame_uniformity.recapture_wait_ms(source_root or ref_root, intro_settle_ms)
    variant: dict[str, Any] | None = None
    if intro_settled and impl_intro_settled and has_reference_variants(recon):
        variant = align_reference_variant(
            ref_session,
            impl_session,
            ref_root / "_variant" / str(width),
            intro_settle_ms,
            known_palettes=(recon or {}).get("referenceVariants", {}).get("palettes"),
        )
    # Recon proved the reference randomizes its theme. If no reload showed
    # the clone's theme, palette parity is unprovable either way: record it as
    # inconclusive and keep the structural (SSIM) check instead of failing.
    palette_check = not (variant and not variant.get("aligned"))
    if variant is not None and not palette_check:
        variant["paletteInconclusive"] = True

    required_entry = entry_survey.required(recon, width)
    entry = None

    def unresolved(code: str, message: str) -> dict[str, Any]:
        reason = f"UNMEASURABLE: {message}"
        return {"width": width, "pass": False, "heightPass": False,
                "docHeightRef": 0, "docHeightImpl": 0, "sections": [], "checks": [entry] if entry else [],
                "entryRequired": required_entry,
                "scrollStatus": "unmeasurable", "scrollIssue": reason, "scrollIssueCode": code,
                "referenceVariant": variant, "introReadiness": {"ref": intro_settled, "impl": impl_intro_settled},
                "evidenceDir": str(ref_root / "_settle" / str(width)),
                "slices": [{"offset": 0, "pass": False, "status": "unmeasurable", "reason": reason,
                            "diffFraction": None, "ssim": None}]}

    if not intro_settled or not impl_intro_settled or (variant and variant.get("unmeasurable")):
        return unresolved("intro-not-ready", "intro readiness not established")
    if required_entry and not (entry_selector and entry_target):
        return unresolved("entry-unverified", "survey found a cover; verify --entry-selector and --entry-target")
    if entry_selector is not None:
        from .entry_step import measure

        entry = measure(ref_session, impl_session, entry_selector, ref_root / "_entry" / str(width),
                        slice_threshold, ssim_threshold, target=entry_target)
        if entry_survey.entry_state({"checks": [entry]}, {}, blocking=required_entry) == "unresolved":
            return unresolved("entry-unverified", "entry did not establish comparable content on both pages")

    ref_h = _doc_height(ref_session)
    impl_h = _doc_height(impl_session)
    height_ok = heights_match(ref_h, impl_h)
    measurement_issues: list[str] = []
    for label, value in (("reference", ref_h), ("implementation", impl_h)):
        if not (math.isfinite(value) and value > 0):
            measurement_issues.append(f"{label} document height is unmeasurable ({value!r})")
    for label, value in viewport_widths.items():
        if not value:
            measurement_issues.append(f"{label} inner width is unmeasurable ({value!r})")
    scroll_drivers = {"ref": _scroll_driver(ref_session), "impl": _scroll_driver(impl_session)}
    driver_issue = scroll_driver.driver_mismatch(scroll_drivers["ref"], scroll_drivers["impl"])
    if driver_issue:
        measurement_issues.append(driver_issue)

    scroll_coverage = (
        observed_section_extent(ref_session, recon["sections"], ref_h)
        if recon and isinstance(recon.get("sections"), list) else None
    )

    sections: list[dict[str, Any]] = []
    if recon and width == REFERENCE_BBOX_WIDTH and isinstance(recon.get("sections"), list):
        sections = section_height_report(ref_session, impl_session, recon["sections"])

    gpu_surfaces = recon.get("gpuSurfaces") if recon else None
    gpu_surfaces = gpu_surfaces if isinstance(gpu_surfaces, list) else []
    gpu_selectors = [
        str(surface["selector"]) for surface in gpu_surfaces
        if isinstance(surface, dict) and isinstance(surface.get("selector"), str)
    ]

    hidden = install_gpu_toggle(ref_session, gpu_selectors) and install_gpu_toggle(impl_session, [])
    checks = [] if band or offsets_override is not None else run_page_checks(
        ref_session, impl_session, width=width, ref_root=ref_root, recon=recon,
        source_root=source_root,
        primary_width=primary_width, entry=entry,
    )
    # Those checks send each page to different places. A scene that remembers how
    # it was reached would then be captured in two states, so start both again.
    # An entry step or an aligned random theme would not survive a new visit.
    fresh_visit: str | None = None
    if checks and entry is None and variant is None:
        fresh_visit = "settled"
        for label, session_name in (("ref", ref_session), ("impl", impl_session)):
            _reload(session_name)
            if wait_intro_settle(session_name, ref_root / "_settle" / str(width) / f"{label}-slices",
                                 intro_settle_ms) is False:
                fresh_visit = "not-settled"
                measurement_issues.append(f"{label} intro did not settle again before the slices")
    if entry is not None:
        checks.append(entry)
    total_h = max(ref_h, impl_h)
    if offsets_override is not None:
        offsets = list(offsets_override)
    elif measurement_issues or not math.isfinite(total_h):
        offsets = [0]
    else:
        offsets = list(range(0, max(int(total_h), 1), DEFAULT_VIEWPORT_HEIGHT)) or [0]
    slices: list[dict[str, Any]] = []
    scroll_issue: str | None = "; ".join(measurement_issues) or None
    scroll_issue_code: str | None = None
    aligned_stop: tuple[int, float, float] | None = None
    slice_dir = ref_root / "slices" / str(width)
    scroll_observations: list[dict[str, Any]] = []
    whole_page = offsets_override is None and not os.getenv(autoplay.ENV) and not measurement_issues and math.isfinite(total_h)
    grown_heights: dict[str, float] = {}
    final_heights: dict[str, float] | None = None
    planned_end = offsets[-1] if offsets else None
    pointer_aligned = _align_pointer(ref_session, impl_session)
    last_landed = 0.0
    for offset in offsets:  # a page that grew while scrolling adds its new end below
        _scroll_to(ref_session, offset)
        _scroll_to(impl_session, offset)
        time.sleep(0.15)
        settle_dir = slice_dir / "_settle"
        waited = max(_both(
            partial(wait_slice_settled, ref_session, settle_dir / "ref", hide_gpu=hidden),
            partial(wait_slice_settled, impl_session, settle_dir / "impl", hide_gpu=hidden),
        ))
        actual_offsets: dict[str, float] = {}
        settled_heights: dict[str, float] = {}
        anchored_offsets: dict[str, float] = {}
        if offsets_override is not None or os.getenv(autoplay.ENV):
            for label, session_name, height in (
                ("ref", ref_session, ref_h), ("impl", impl_session, impl_h),
            ):
                actual = _scroll_position(session_name)
                # Scroll anchoring can move an already-settled page when a
                # lazy region grows. Revisit once only for measured reflow.
                live_height = _doc_height(session_name)
                expected = min(offset, max(0.0, live_height - DEFAULT_VIEWPORT_HEIGHT))
                if (math.isfinite(live_height) and live_height > 0 and math.isfinite(actual)
                        and abs(live_height - height) > 2 and abs(actual - expected) > 2):
                    anchored_offsets[label] = actual
                    _scroll_to(session_name, offset)
                    waited += wait_slice_settled(session_name, settle_dir / label, hide_gpu=hidden)
                    actual = _scroll_position(session_name)
                    live_height = _doc_height(session_name)
                    expected = min(offset, max(0.0, live_height - DEFAULT_VIEWPORT_HEIGHT))
                actual_offsets[label] = actual
                settled_heights[label] = live_height
                if not math.isfinite(actual) or abs(actual - expected) > 2:
                    scroll_issue = f"{label} requested offset {offset}, expected {expected}, observed {actual}"
            if not all(math.isfinite(h) and h > 0 for h in settled_heights.values()):
                scroll_issue = f"unavailable settled document height at {offset}"
            elif not heights_match(settled_heights["ref"], settled_heights["impl"]):
                scroll_issue = f"settled document heights differ at {offset}: {settled_heights}"
            if scroll_issue:
                break
        taken_over: dict[str, float] | None = None
        if offsets_override is None and not os.getenv(autoplay.ENV):
            landed: dict[str, float] = {}
            for label, session_name, height in (("reference", ref_session, ref_h), ("implementation", impl_session, impl_h)):
                expected = min(offset, max(0.0, height - DEFAULT_VIEWPORT_HEIGHT))
                observed = landed[label] = _scroll_position(session_name)
                readable = math.isfinite(observed)
                if readable and abs(observed - expected) > 2:
                    # Pinned and lazy sections can lengthen the page after its height was read.
                    live_height = _doc_height(session_name)
                    if math.isfinite(live_height) and live_height > height + 2:
                        expected = min(offset, max(0.0, live_height - DEFAULT_VIEWPORT_HEIGHT))
                scroll_observations.append({
                    "side": label, "requestedOffset": offset, "expectedOffset": expected,
                    "observedOffset": observed if readable else None,
                })
                if scroll_issue is not None:
                    continue
                if not readable:
                    scroll_issue = f"{label} scroll offset unavailable for request {offset}, expected {expected}"
                elif abs(observed - expected) > 2:
                    scroll_issue = (
                        f"{label} did not reach requested scroll offset {offset}, "
                        f"expected {expected}, observed {observed}; "
                        "whole-page slices are unmeasurable with this scroll driver"
                    )
            if scroll_issue and scroll_takeover(landed, {
                "reference": _scroll_position(ref_session), "implementation": _scroll_position(impl_session),
            }, min(offset, max(0.0, ref_h - DEFAULT_VIEWPORT_HEIGHT)), last_landed):
                scroll_issue, taken_over = None, landed
            if scroll_issue and len(landed) == 2 and all(map(math.isfinite, landed.values())) \
                    and abs(landed["reference"] - offset) > 2 >= abs(landed["implementation"] - offset):
                scroll_issue += (f". Only the reference moved on from {offset} to {landed['reference']:.0f}: "
                                 "it snaps or takes over the scroll there and the clone does not")
            if scroll_issue:
                # Continue only from a shared landing. A one-sided miss or an
                # unreadable driver cannot identify a comparable snap position.
                left, right = scroll_observations[-2:]
                a, b = left["observedOffset"], right["observedOffset"]
                if (a is not None and b is not None and min(a, b) >= 0 and abs(a - b) <= 2
                        and abs(a - left["expectedOffset"]) > 2 and abs(b - right["expectedOffset"]) > 2):
                    aligned_stop = (offset, a, b)
                break
            last_landed = landed["reference"]
        row = capture_and_compare_slice(
            ref_session,
            impl_session,
            offset,
            width=width,
            slice_dir=slice_dir,
            toggle=hidden,
            gpu_selectors=gpu_selectors,
            gpu_surfaces=gpu_surfaces,
            slice_threshold=slice_threshold,
            ssim_threshold=ssim_threshold,
            palette_check=palette_check,
            rendered_check=not band,
            intro_settled=intro_settled,
            recapture_settle_ms=recapture_settle_ms,
        )
        row["offset"] = offset
        if taken_over:
            row["scrollTakenOver"] = taken_over
        if os.getenv(autoplay.ENV):
            row["autoplay"] = {
                path.name: json.loads(path.read_text(encoding="utf-8"))
                for layer in ("raw", "dom")
                for path in sorted(slice_dir.glob(f"{layer}-{offset:06d}.*.json"))
                if path.name.endswith((".ref.json", ".impl.json"))
            }
        if actual_offsets:
            row["actualOffsets"] = actual_offsets
            row["settledDocHeights"] = settled_heights
            if anchored_offsets:
                row["beforeReflowCorrection"] = anchored_offsets
        row["settleSeconds"] = round(waited, 2)
        slices.append(row)
        _keep_progress(slice_dir, width, offsets, slices)
        if whole_page and offset == planned_end:
            live = {"ref": _doc_height(ref_session), "impl": _doc_height(impl_session)}
            if live["ref"] > ref_h + 2 or live["impl"] > impl_h + 2:
                grown_heights = live
                if not heights_match(live["ref"], live["impl"]):
                    scroll_issue = f"document heights differ after scrolling: {live}"
                    break
                # Once only: a feed without an end would never finish.
                offsets.extend(range(offset + DEFAULT_VIEWPORT_HEIGHT, int(max(live.values())), DEFAULT_VIEWPORT_HEIGHT))

    # Check the extended sweep once, without chasing a feed or changing the QA verdict.
    if whole_page and not band and grown_heights and not scroll_issue and offsets[-1] != planned_end:
        final_heights = {"ref": _doc_height(ref_session), "impl": _doc_height(impl_session)}

    if scroll_issue is None and offsets_override is None:
        scroll_issue_code, scroll_issue = repeated_slice_issue(slices, ref_h)

    # One slice without a picture, such as a film that cannot be sought, does not make the others less random.
    gradable = scroll_issue is None or scroll_issue_code == "slice-evidence-unreadable"
    held_receipt = held_recheck.recheck(
        slices, ref_url=ref_url, impl_url=impl_url, width=width, slice_dir=slice_dir,
        slice_threshold=slice_threshold, ssim_threshold=ssim_threshold, compare_slice=compare_slice,
    ) if gradable and variant is None and entry is None and not required_entry and not band else None

    # Per-load randomness and time-based animation are invisible to the
    # same-session calibration. Reference variants already re-roll on reload
    # and are aligned separately, so they never take this path.
    reload_stats: dict[str, Any] = {}
    if gradable and variant is None:
        run_independent_calibration(
            ref_session, slices, stats=reload_stats, entry=entry, width=width, slice_dir=slice_dir, ref_root=ref_root,
            gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms,
            slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
        )
    if gradable:
        run_rendered_reload_calibration(
            ref_session, slices, width=width, slice_dir=slice_dir, ref_root=ref_root,
            gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms,
            stats=reload_stats, entry=entry,
        )

    # Stochastic widths: reload ALL remaining slices once more and judge the
    # clone against the reference's own reload variation in aggregate.
    detection = stochastic.detect_stochastic(slices)
    envelope: dict[str, Any] | None = None
    if gradable and variant is None and detection["stochastic"] and envelope_enabled():
        started = time.monotonic()
        extra_stats: dict[str, Any] = {"reloads": 0, "requested": 0}
        extra = envelope_candidates(slices)
        if extra:
            for row, frames in zip(extra, capture_reload_frames(
                ref_session, extra, requested=reload_sample_count(), width=width, slice_dir=slice_dir,
                ref_root=ref_root, gpu_selectors=gpu_selectors, hidden=hidden, intro_settle_ms=intro_settle_ms,
                stats=extra_stats, tag_prefix="ref-envelope", entry=entry,
            ), strict=True):
                if frames:
                    record_envelope_reloads(row, frames)
        # The clone randomizes too: reload it at the same slices so its own
        # per-load spread enters the judgement (clone-vs-clone).
        clone_rows = [
            r for r in slices
            if (r.get("independentCalibration") or r.get("reloadEnvelope"))
            and Path(str(r.get("implPath"))).is_file()
        ]
        clone_stats: dict[str, Any] = {"reloads": 0, "requested": 0}
        if clone_rows:
            for row, frames in zip(clone_rows, capture_reload_frames(
                impl_session, clone_rows, requested=reload_sample_count(), width=width, slice_dir=slice_dir,
                ref_root=ref_root, gpu_selectors=[], hidden=hidden, intro_settle_ms=intro_settle_ms,
                stats=clone_stats, tag_prefix="impl-envelope", entry=entry,
            ), strict=True):
                if frames:
                    record_clone_reloads(row, frames)
        envelope = stochastic.envelope_verdict(slices, requested=reload_sample_count())
        envelope.update({
            "source": stochastic_source, "extraSlices": len(extra),
            "reloads": reload_stats.get("reloads", 0) + extra_stats["reloads"],
            "cloneReloads": clone_stats["reloads"], "cloneSlices": len(clone_rows),
            "envelopeWallSeconds": round(time.monotonic() - started, 1),
        })

    if scroll_coverage is not None:
        scroll_coverage["measuredOffsets"] = [row["offset"] for row in slices]

    if scroll_issue is None and scroll_coverage is not None:
        scroll_issue = (
            "recorded content sections extend beyond the reachable reference scroll driver; "
            "whole-page coverage is unmeasurable"
        )

    slices_pass = scroll_issue is None and all(row.get("pass") for row in slices)
    section_quick = (
        section_quick_results(recon.get("sections", []), slices)
        if recon and width == REFERENCE_BBOX_WIDTH
        else []
    )
    # A reference selector absent from the clone is reported, not failed: a
    # clone rarely keeps the original's class paths, and a missing section
    # still shows up in document height and in the slices.
    sections_pass = all(row.get("status") in ("pass", "skip", "missing") for row in sections)
    checks_pass = all(row.get("pass") for row in checks)
    width_pass = height_ok and not measurement_issues and slices_pass and sections_pass and checks_pass
    noise_offsets = [row["offset"] for row in slices if row.get("status") == "noise-bound"]
    only_noise_bound = bool(
        noise_offsets and not width_pass and height_ok and not measurement_issues and scroll_issue is None
        and sections_pass and checks_pass
        and all(row.get("pass") or row.get("status") == "noise-bound" for row in slices)
    )
    reachable_diagnostics: dict[str, Any] | None = None
    if aligned_stop is not None and not measurement_issues:
        (slice_dir / "reachable-diagnostic").mkdir(parents=True, exist_ok=True)

        def move_diagnostic(requested: int) -> None:
            if aligned_stop and requested == aligned_stop[0]:
                return  # Never retry a failed request. The sampler checks the original landing.
            _scroll_to(ref_session, requested)
            _scroll_to(impl_session, requested)
            _both(
                partial(wait_slice_settled, ref_session, slice_dir / "_settle" / "ref", hide_gpu=hidden),
                partial(wait_slice_settled, impl_session, slice_dir / "_settle" / "impl", hide_gpu=hidden),
            )

        reachable_diagnostics = reachable_coverage.reachable_samples(
            offsets[len(slices):], move=move_diagnostic, initial_landing=aligned_stop,
            already_sampled=[float(row.get("scrollTakenOver", {}).get("reference", row["offset"])) for row in slices],
            positions=lambda: (_scroll_position(ref_session), _scroll_position(impl_session)),
            capture=lambda requested: capture_and_compare_slice(
                ref_session, impl_session, requested, width=width,
                slice_dir=slice_dir / "reachable-diagnostic", toggle=hidden,
                gpu_selectors=gpu_selectors, gpu_surfaces=gpu_surfaces,
                slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
                palette_check=palette_check, rendered_check=not band,
                intro_settled=intro_settled, recapture_settle_ms=recapture_settle_ms,
            ),
        )

    return {
        "noiseBound": {"offsets": noise_offsets, "count": len(noise_offsets), "only": only_noise_bound},
        "independentReloads": reload_stats,
        "heldRecheck": held_receipt,
        "stochastic": {
            **detection,
            "source": {k: v for k, v in stochastic_source.items() if k != "sourceCompare"} if stochastic_source else None,
            "sourceCompare": (stochastic_source or {}).get("sourceCompare"),
        },
        "envelope": envelope,
        "width": width,
        "colorScheme": _color_scheme(impl_session),
        "sliceVisit": fresh_visit or "after-page-checks" if checks else "first",
        "docHeightRef": ref_h,
        "docHeightImpl": impl_h,
        "heightPass": height_ok,
        "referenceVariant": variant,
        "referenceImageSets": int(((recon or {}).get("referenceVariants") or {}).get("imageSets") or 0),
        "gpuLayersHidden": hidden,
        "sections": sections,
        "checks": checks,
        "slices": slices,
        "scrollStatus": "unmeasurable" if scroll_issue else "measured",
        "entryRequired": required_entry,
        "scrollIssue": scroll_issue,
        "scrollIssueCode": scroll_issue_code,
        "scrollDriver": scroll_drivers,
        "scrollObservations": scroll_observations,
        "reachableDiagnostics": reachable_diagnostics,
        "grownDocHeights": grown_heights or None,
        "finalDocHeights": final_heights,
        "pointerAligned": pointer_aligned,
        "scrollCoverage": scroll_coverage,
        "sectionQuick": section_quick,
        "pass": width_pass,
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def unmet_checks(report: dict[str, Any]) -> str:
    """Name the checks that keep a width from passing, for a verdict line whose screens and heights may all agree."""
    names = [str(check.get("name")) for check in report.get("checks", []) if check.get("pass") is False]
    return f" notPassing={','.join(names)}" if names else ""


def _parse_widths(raw: str | None) -> list[int] | None:
    if not raw:
        return None
    return [int(part.strip()) for part in raw.split(",") if part.strip()]


def acceptance_widths(scope: str, required_widths: list[int] | None = None) -> tuple[list[int], list[int]]:
    """Resolve the declared completion contract independently of iteration widths."""
    if scope == "desktop":
        if required_widths is not None:
            raise ValueError("--required-widths requires --scope custom")
        return list(DEFAULT_WIDTHS), []
    if scope == "responsive":
        if required_widths is not None:
            raise ValueError("--required-widths requires --scope custom")
        return list(RESPONSIVE_WIDTHS), list(DEFAULT_BAND_WIDTHS)
    if scope == "custom" and required_widths and all(w > 0 for w in required_widths):
        return list(dict.fromkeys(required_widths)), []
    raise ValueError("--scope custom requires positive --required-widths")


def _resolve_band_widths(
    raw: str | None, widths_raw: str | None, scope: str = "desktop",
) -> list[int] | None:
    """Only responsive acceptance adds implicit DOM-only desktop bands."""
    if raw is None:
        if scope != "responsive":
            return None
        if widths_raw and set(_parse_widths(widths_raw) or []) != set(RESPONSIVE_WIDTHS):
            return None
        return list(DEFAULT_BAND_WIDTHS)
    if raw in ("", "none"):
        return None
    return _parse_widths(raw)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ui_clone.fast qa", usage=USAGE, add_help=True)
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--entry-selector", help="CSS selector of a safe, non-submitting entry button on both pages")
    parser.add_argument("--entry-target", help="unique CSS landmark revealed by the entry action on both pages")
    parser.add_argument("--scope", choices=("desktop", "responsive", "custom"), default="desktop",
                        help="completion scope (default: desktop at 1440px); responsive requires all six widths")
    parser.add_argument("--required-widths", default=None,
                        help="comma-separated fully rendered acceptance widths for --scope custom")
    parser.add_argument("--widths", default=None, help="iteration widths; cannot narrow the declared completion scope")
    parser.add_argument(
        "--band-widths",
        default=None,
        help=(
            "extra desktop-band widths checked for heights and the DOM layer only; "
            "defaults to 1024,1280,1600 for --scope responsive and none for desktop or targeted iterations"
        ),
    )
    parser.add_argument("--slice-threshold", type=float, default=DEFAULT_SLICE_THRESHOLD)
    parser.add_argument("--ssim-threshold", type=float, default=DEFAULT_SSIM_THRESHOLD)
    parser.add_argument(
        "--jobs",
        type=int,
        default=2,
        help="parallel width workers (default: 2; use 1 for constrained machines)",
    )
    parser.add_argument(
        "--impl-root", default=None, help="implementation source root; labels the DOM strategy in the report"
    )
    return parser


def run_qa(
    ref_url: str,
    impl_url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    widths_override: list[int] | None,
    slice_threshold: float,
    ssim_threshold: float,
    impl_root: Path | None = None,
    band_widths: list[int] | None = None,
    jobs: int = 2,
    scope: str = "desktop",
    required_widths: list[int] | None = None,
    diagnostic_only: bool = False,
    entry_selector: str | None = None,
    entry_target: str | None = None,
) -> int:
    validate_component(component)
    if entry_selector is not None and (not entry_selector.strip() or entry_selector.startswith("-")
                                       or len(entry_selector) > 512):
        raise ValueError("expected an explicit entry button CSS selector")
    if entry_target is not None and (not entry_selector or not entry_target.strip()
                                     or entry_target.lstrip().startswith("-") or len(entry_target) > 512):
        raise ValueError("--entry-target requires --entry-selector and a nonempty CSS target")
    required_rendered, required_bands = acceptance_widths(scope, required_widths)
    NAVIGATION_EVENTS.clear()
    GPU_TOGGLE_LOSSES.clear()
    _GPU_TOGGLE_SELECTORS.clear()
    out_root = ref_root / component
    out_root.mkdir(parents=True, exist_ok=True)
    # Canonical report filenames are the latest-run entrypoints, but their
    # screenshots must not be overwritten by a later targeted or failed run.
    attempt_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
    artifact_root = out_root / "qa-attempts" / attempt_id
    artifact_root.mkdir(parents=True)
    recon = load_recon(out_root)
    widths = resolve_widths(recon, widths_override or required_rendered)
    if any(width <= 0 for width in widths + list(band_widths or [])):
        raise ValueError("QA widths must be positive")
    sweep_widths = set(widths) | set(band_widths or [])
    # Optional additional pointer input must never overwrite a canonical run.
    replay_skips = os.environ.get("UI_CLONE_HOVER_REPLAY") == "1"
    acceptance_eligible = (
        not replay_skips and not diagnostic_only and set(required_rendered).issubset(widths) and set(required_bands).issubset(sweep_widths)
    )
    stem = "fast-qa" if acceptance_eligible else "fast-qa-iteration"
    # Invalidate the previous report for this stem so a crashed run can never
    # leave a stale PASS behind.
    for suffix in ("json", "md"):
        try:
            (out_root / f"{stem}.{suffix}").unlink(missing_ok=True)
        except OSError:
            pass
    crash_error: list[str] = []
    machine_start = machine.snapshot()
    checker_stamp = build_stamp.checker_stamp()  # the code this run loaded, taken before any capture
    intro_settle_ms = resolve_intro_settle_ms(recon)
    implementation_inputs = snapshot_impl_inputs(impl_root, (out_root,)) if impl_root is not None else None

    ref_session = f"{session}-ref"
    impl_session = f"{session}-impl"

    width_reports: dict[str, dict[str, Any]] = {}
    gpu_results: list[dict[str, Any]] = []
    health: dict[str, Any] = {"checks": [], "pass": True}

    def record_crash(exc: BaseException) -> None:
        nonlocal health
        message = f"{type(exc).__name__}: {exc}"
        crash_error.append(message)
        checks = list(health.get("checks") or [])
        checks.append({"name": "qa-run", "pass": False, "detail": f"QA sweep crashed: {message}"})
        health = {**health, "checks": checks, "pass": False}

    def save_report() -> dict[str, Any]:
        unchanged = False
        if implementation_inputs is not None:
            current_inputs = snapshot_impl_inputs(impl_root, (out_root,)) if impl_root is not None else None
            unchanged = not implementation_inputs.get("error") and current_inputs == implementation_inputs
            checks = [check for check in health["checks"] if check.get("name") != "implementation-inputs"]
            checks.append({
                "name": "implementation-inputs", "pass": unchanged,
                "detail": "implementation inputs unchanged" if unchanged else
                "implementation inputs changed during QA or could not be read; re-run fast qa",
            })
            health["checks"] = checks
            health["pass"] = health["pass"] and unchanged
        unrecovered = [e for e in NAVIGATION_EVENTS if e.get("recovery") == "failed"]
        if unrecovered and isinstance(health, dict):
            health["checks"] = [*health.get("checks", []), {
                "name": "page-navigation", "pass": False, "unmeasurable": True,
                "detail": "; ".join(f"{e['session']} {e['command']} {e.get('url') or ''}: timed out, no document"
                                    for e in unrecovered) + " (the page never committed; re-run QA)",
            }]
            health["pass"] = False
        if GPU_TOGGLE_LOSSES and isinstance(health, dict):
            health["checks"] = [*health.get("checks", []), {
                "name": "gpu-layer-hide", "pass": False, "unmeasurable": True,
                "detail": "; ".join(f"{e['session']} {e['command']}" for e in GPU_TOGGLE_LOSSES)
                + ": canvas-hide style could not be reinstalled after reload; DOM-layer frames are not comparable (re-run QA)",
            }]
            health["pass"] = False
        report = build_report(component, ref_url, impl_url, width_reports, gpu_results, health, recon, out_root)
        if NAVIGATION_EVENTS:
            report["navigationTimeouts"] = list(NAVIGATION_EVENTS)
        report["machine"] = machine.summary(machine_start, machine.snapshot())
        report["checker"], graded_by = build_stamp.run_stamps(checker_stamp)
        if implementation_inputs is not None:
            report["implementationInputs"] = implementation_inputs
        report["visualInputsCurrent"] = unchanged and bool(implementation_inputs and implementation_inputs.get("files"))
        report["domStrategy"] = detect_dom_strategy(impl_root)
        report["scope"] = {
            "mode": "final" if acceptance_eligible else "iteration",
            "acceptanceScope": scope,
            "requiredWidths": required_rendered + required_bands,
            "requiredRenderedWidths": required_rendered,
            "requiredBandWidths": required_bands,
            "primaryWidth": required_rendered[0],
            "acceptanceEligible": acceptance_eligible,
            **({"diagnosticOnly": True} if diagnostic_only or replay_skips else {}),
            **({"hoverReplay": True} if replay_skips else {}),
            "wholeCloneCertified": False,
            "requiresSeparateChecks": ["full-motion", "interaction", "routes"],
            "requestedWidths": widths,
            "executedWidths": [int(width) for width in width_reports],
            "bandWidths": list(band_widths or []),
            "artifactRoot": str(artifact_root),
            **({"entrySelector": entry_selector} if entry_selector is not None else {}),
            **({"entryTarget": entry_target} if entry_target is not None else {}),
        }
        refresh_completion(report, out_root, impl_root, graded_by)
        apply_completion_scope(report)
        if crash_error:
            report["scope"]["error"] = crash_error[0]
        report["fidelity"] = fidelity.summarize(report)
        report_json = json.dumps(report, indent=2) + "\n"
        report_md = build_markdown(report)
        for report_root in (artifact_root, out_root):
            (report_root / f"{stem}.json").write_text(report_json, encoding="utf-8")
            (report_root / f"{stem}.md").write_text(report_md, encoding="utf-8")
        return report

    try:
        blocked_reference = capture_block.blocked_recon_problem(recon)
        if blocked_reference:
            # Comparing a clone against a block/error page measures nothing.
            health = {"checks": [{
                "name": "reference-capture", "pass": False, "unmeasurable": True, "detail": blocked_reference,
            }], "pass": False}
            print(f"health FAIL: reference-capture=FAIL ({blocked_reference})")
            save_report()
            return 1
        health = run_health(
            ref_session,
            impl_session,
            ref_url,
            impl_url,
            artifact_root,
            impl_root=impl_root,
            intro_settle_ms=intro_settle_ms,
            required_widths=required_rendered,
        )
        status = "PASS" if health["pass"] else "FAIL"
        print(f"health {status}: " + ", ".join(f"{c['name']}={'ok' if c['pass'] else 'FAIL'}" for c in health["checks"]))

        # Health owns the base sessions. Width workers use isolated session
        # names so independent viewports can run concurrently.
        for owned in (ref_session, impl_session):
            _run_agent_browser(["agent-browser", "--session", owned, "close"])

        if not health["pass"]:
            save_report()
            return 1

        source_evidence = stochastic.stochastic_source(out_root, impl_root)
        sweep = [(w, False) for w in widths] + [(w, True) for w in (band_widths or []) if w not in widths]
        def run_one(item: tuple[int, bool]) -> tuple[int, dict[str, Any]]:
            width, band = item
            worker_ref = f"{session}-w{width}-ref"
            worker_impl = f"{session}-w{width}-impl"
            try:
                width_report = run_width(
                    worker_ref,
                    worker_impl,
                    width,
                    ref_url=ref_url,
                    impl_url=impl_url,
                    ref_root=artifact_root,
                    recon=recon,
                    intro_settle_ms=intro_settle_ms,
                    slice_threshold=slice_threshold,
                    ssim_threshold=ssim_threshold,
                    band=band,
                    source_root=out_root,
                    stochastic_source=source_evidence,
                    primary_width=required_rendered[0],
                    entry_selector=entry_selector,
                    entry_target=entry_target,
                )
                width_report["band"] = band
                try:
                    width_report["referenceQuality"] = reference_quality.reference_quality(width_report, recon)
                except Exception as exc:  # Diagnostics cannot discard a graded width.
                    width_report["referenceQuality"] = {
                        "status": "unavailable", "diagnosticOnly": True, "acceptanceEligible": False,
                        "error": type(exc).__name__, "findings": [],
                    }
                return width, width_report
            finally:
                for owned in (worker_ref, worker_impl):
                    _run_agent_browser(["agent-browser", "--session", owned, "close"])

        worker_count = max(1, min(int(jobs), len(sweep) or 1))
        if worker_count == 1:
            completed = [run_one(item) for item in sweep]
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
                completed = list(executor.map(run_one, sweep))
        width_reports.update({str(width): report for width, report in completed})
        if entry_selector is not None and not any(
            check.get("name") == "entry-button" and check.get("activated") is True
            for report in width_reports.values() for check in report.get("checks", [])
        ):
            health["checks"].append({"name": "entry-button", "pass": False, "unmeasurable": True,
                                     "detail": "declared entry button was never activated on both pages"})
            health["pass"] = False
        for width, _band in sweep:
            width_report = width_reports[str(width)]
            status = (
                "PASS" if width_report["pass"]
                else "NOISE-BOUND(not a pass)" if width_report.get("noiseBound", {}).get("only")
                else "FAIL"
            )
            measured = [
                value for row in width_report["slices"]
                if isinstance(value := row.get("diffFraction"), int | float)
            ]
            worst = f"{max(measured):.4f}" if measured else "unmeasured"
            print(
                f"width={width} {status} docHeight ref={width_report['docHeightRef']:.0f} "
                f"impl={width_report['docHeightImpl']:.0f} worstSliceDiff={worst}{unmet_checks(width_report)}"
            )

        liveness_problem: str | None = None
        # recon records artifact paths relative to the run's working directory;
        # fall back to the copy inside the ref dir when QA runs elsewhere.
        wrapper = Path(str((recon or {}).get("artifacts", {}).get("initWrapper") or ""))
        if not wrapper.is_file():
            wrapper = out_root / "init-wrapper.js"
        if recon and recon.get("gpuSurfaces") and not wrapper.is_file():
            liveness_problem = f"clone GPU liveness probe is unavailable: init wrapper missing at {wrapper}"
        if recon and isinstance(recon.get("gpuSurfaces"), list):
            for surface_index, surface in enumerate(recon["gpuSurfaces"]):
                if not isinstance(surface, dict):
                    continue
                gpu_results.append(
                    check_gpu_surface(
                        ref_session,
                        impl_session,
                        surface,
                        artifact_root,
                        ref_url=ref_url,
                        impl_url=impl_url,
                        intro_settle_ms=intro_settle_ms,
                        align_variants=has_reference_variants(recon),
                        surface_index=surface_index,
                        reference_width=required_rendered[0],
                    )
                )
            ref_surfaces = [row for row in recon["gpuSurfaces"] if isinstance(row, dict)]
            assignments: dict[tuple[Any, ...], dict[str, Any]] = {}
            for surface_index, (surface, result) in enumerate(zip(ref_surfaces, gpu_results, strict=True)):
                context = surface.get("contextType")
                required = isinstance(context, str) and context in LIVE_GPU_TYPES
                raster = isinstance(context, str) and context in gpu_track.RASTER_CONTEXTS
                result["implLiveRequired"] = True if required else False if raster else None
                result["implLive"] = None
                if result.get("verdict") == "incomplete":
                    continue
                live_rect = result.get("liveReferenceRect")
                capture_scroll_y = result.get("captureScrollY")
                if not isinstance(live_rect, dict) or not isinstance(capture_scroll_y, int | float):
                    if result.get("verdict") != "fail":
                        result["verdict"] = "incomplete"
                        result["reason"] = "reference GPU capture position was not measured"
                    continue
                # A 2D/video frame comparison cannot establish a live GL context.
                # Keep its measured verdict without opening a redundant browser.
                if not required:
                    if not raster and result.get("verdict") == "pass":
                        result.update(verdict="incomplete", reason="reference GPU context type unknown")
                    continue
                if wrapper.is_file():
                    impl_surfaces = impl_gpu_surfaces(
                        f"{session}-impl-gpu-{surface_index}", impl_url, wrapper, intro_settle_ms,
                        scroll_y=float(capture_scroll_y), target_rect=live_rect,
                        viewport_width=required_rendered[0], aliases=result.get("validatedReferenceAliases"),
                    )
                    if impl_surfaces is None:
                        liveness_problem = "clone GPU liveness probe failed or returned unusable data"
                else:
                    impl_surfaces = None
                if impl_surfaces is not None:
                    live, why, candidate = _gpu_liveness_match(
                        surface, impl_surfaces, live_reference_rect=live_rect,
                        validated_reference_aliases=result.get("validatedReferenceAliases"),
                    )
                    if not live and why == STACKED_CANVASES:
                        candidate, pairing = pair_stacked_canvases(
                            surface, impl_gpu_surfaces(
                                f"{session}-ref-gpu-{surface_index}", ref_url, wrapper, intro_settle_ms,
                                scroll_y=float(capture_scroll_y), target_rect=live_rect,
                                viewport_width=required_rendered[0],
                            ), impl_surfaces, live_rect,
                        )
                        result["stackPairing"] = pairing
                        live = candidate is not None
                        if live:
                            result["reason"] = (
                                f"{result.get('reason')} (canvas {pairing['position']} of {pairing['count']} "
                                "stacked here, paired by kind and order)"
                            )
                    result["implLive"] = live
                    if not live:
                        result["verdict"] = "fail"
                        result["reason"] = why
                    elif candidate is not None:
                        _record_gpu_assignment(
                            result, candidate, viewport_width=required_rendered[0],
                            capture_scroll_y=float(capture_scroll_y), assignments=assignments,
                        )
                else:
                    result["implLive"] = False
                    result["verdict"] = "fail"
                    result["reason"] = liveness_problem or "clone GPU liveness was not measured"
    except BaseException as exc:  # noqa: BLE001 - always persist a failing report
        record_crash(exc)
        if not isinstance(exc, Exception):
            save_report()
            raise
    finally:
        # Every open leaves a Chrome behind; leaked QA sessions slowed a later
        # CI run into timeouts.
        for owned in (ref_session, impl_session):
            _run_agent_browser(["agent-browser", "--session", owned, "close"])

    report = save_report()
    if crash_error:
        print(f"qa: sweep crashed: {crash_error[0]}", file=sys.stderr)
        return 1
    for line in fidelity.visual_lines(report["fidelity"]):
        print(line)
    if report["noiseBound"]["rows"]:
        print(
            f"qa: {report['verdict']}: {report['noiseBound']['rows']} slice row(s) are noise-bound "
            f"(widths {report['noiseBound']['widths']}); checker-limited, not frame-verified, "
            "not a pass" + ("" if report["scope"]["acceptanceEligible"] else ", not acceptance-eligible"),
            file=sys.stderr,
        )
    if replay_skips:
        print("qa: extra hover replay, iteration only. Unset UI_CLONE_HOVER_REPLAY for final QA.", file=sys.stderr)
    elif diagnostic_only:
        print("qa: URL-only diagnostic. Completion requires --impl-root and separate checks.", file=sys.stderr)
    else:
        print(f"qa: completion {report['completion']['tier']}", file=sys.stderr)
        print(motion_inventory.disclosure(report), file=sys.stderr)

    if report["stochastic"]["widths"]:
        print(
            f"qa: stochastic widths {report['stochastic']['widths']}: "
            f"{ {k: v for k, v in report['stochastic'].items() if k.startswith('envelope') or k == 'unmeasurable'} }; "
            "range-consistent, not frame-equal, not a pass, not acceptance-eligible",
            file=sys.stderr,
        )
        if isinstance(report["stochastic"].get("sourceCompare"), dict):
            print(f"qa: {source_compare_line(report['stochastic']['sourceCompare'])}", file=sys.stderr)

    try:  # evidence from a prior `routes` run; printed only, never affects the report or exit code
        routes_summary = json.loads((out_root / "routes.json").read_text(encoding="utf-8")).get("summary")
        if isinstance(routes_summary, str):
            print(f"qa: {routes_summary}", file=sys.stderr)
    except (OSError, ValueError, AttributeError):
        pass

    return 0 if report["pass"] else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        parsed = parser.parse_args(args)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        return run_qa(
            parsed.ref_url,
            parsed.impl_url,
            parsed.component,
            parsed.session,
            ref_root=Path(parsed.ref_root),
            widths_override=_parse_widths(parsed.widths),
            slice_threshold=parsed.slice_threshold,
            ssim_threshold=parsed.ssim_threshold,
            impl_root=Path(parsed.impl_root) if parsed.impl_root else None,
            band_widths=_resolve_band_widths(parsed.band_widths, parsed.widths, parsed.scope),
            scope=parsed.scope,
            required_widths=_parse_widths(parsed.required_widths),
            jobs=parsed.jobs,
            entry_selector=parsed.entry_selector,
            entry_target=parsed.entry_target,
        )
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"qa: environment error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
