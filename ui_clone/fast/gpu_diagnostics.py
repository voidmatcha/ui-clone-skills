"""Bounded spatial and temporal diagnostics for saved surface frames."""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

GRID = 32
MAX_FRAMES = 12


def _frames(paths: Sequence[Path], side: str) -> tuple[np.ndarray[Any, Any], tuple[int, int]]:
    frames = []
    size = None
    for index, path in enumerate(paths):
        with Image.open(path) as image:
            if size is not None and image.size != size:
                raise ValueError(
                    f"{side} frame index {index} changed from {size[0]}x{size[1]} to {image.width}x{image.height}"
                )
            size = image.size
            frames.append(np.asarray(image.convert("RGB").resize((GRID, GRID)), dtype=np.float64) / 255.0)
    assert size is not None
    return np.stack(frames), size


def _activity(frames: np.ndarray[Any, Any]) -> dict[str, Any]:
    # Signed changes retain direction and color changes that mean motion loses.
    changes = np.diff(frames, axis=0)
    energy = np.abs(changes).mean(axis=3)
    xs = np.arange(GRID, dtype=np.float64) / (GRID - 1)
    centers: list[list[float] | None] = []
    for field in energy:
        total = float(field.sum())
        centers.append([float((field.sum(axis=0) * xs).sum() / total),
                        float((field.sum(axis=1) * xs).sum() / total)] if total > 0 else None)
    return {"meanAbsoluteChange": float(energy.mean()),
            "changeByInterval": [float(v) for v in energy.mean(axis=(1, 2))],
            "changeCenters": centers}


def surface_sequence_diagnostics(
    ref: Sequence[Path], impl: Sequence[Path], *, sampling_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe same-index differences without declaring phase or native motion parity.

    Capture windows are sequential. Differences can come from phase, random
    content, readiness or implementation. Zero errors certify these thumbnails
    only and cannot resolve an existing QA failure or missing coverage.
    """
    result: dict[str, Any] = {
        "schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
        "phaseAligned": False, "comparison": "same-index saved cropped frames",
        "grid": [GRID, GRID], "maxFrames": MAX_FRAMES,
        "frameCounts": {"ref": len(ref), "impl": len(impl)},
        "limitation": "Sequential windows are not time-aligned. Thumbnail similarity cannot certify content or trajectory parity.",
    }
    if len(ref) != len(impl) or not 2 <= len(ref) <= MAX_FRAMES:
        return {**result, "status": "unavailable", "reason": "equal sequences of 2 to 12 frames required"}
    try:
        (reference, ref_size), (implementation, impl_size) = _frames(ref, "reference"), _frames(impl, "implementation")
        result["sourceSizes"] = {"ref": list(ref_size), "impl": list(impl_size)}
        if ref_size != impl_size:
            return {**result, "status": "unavailable", "reason": "reference and implementation crop dimensions differ"}
    except (OSError, ValueError) as exc:
        return {**result, "status": "unavailable", "reason": str(exc)}
    spatial_error = np.abs(reference - implementation).mean(axis=3)
    error = spatial_error.mean(axis=(1, 2))
    ref_activity, impl_activity = _activity(reference), _activity(implementation)
    stationary = {side: activity["meanAbsoluteChange"] == 0
                  for side, activity in (("ref", ref_activity), ("impl", impl_activity))}
    worst_frame, worst_y, worst_x = (int(v) for v in np.unravel_index(np.argmax(spatial_error), spatial_error.shape))
    cadence = {side: _frame_timing(paths) for side, paths in (("ref", ref), ("impl", impl))}
    paired_timing = paired_frame_timing(cadence, sampling_context)
    for side, activity in (("ref", ref_activity), ("impl", impl_activity)):
        brackets = cadence[side].get("captureBracketsSeconds")
        if brackets:
            bounds = [[b[0]-a[1], b[1]-a[0]] for a, b in zip(brackets, brackets[1:])]
            activity["frameChangeRatePerSecondBounds"] = [
                [change/upper, change/lower if lower > 0 else None]
                for change, (lower, upper) in zip(activity["changeByInterval"], bounds)
            ]
            activity["rateMeaning"] = "Absolute thumbnail change per elapsed second, bounded by screenshot exposure uncertainty; this is not physical velocity."

    follow_up = [
        "Compare the same declared wheel or pointer input on both pages, retaining target, relative pointer coordinates and input times.",
        "Retain native reference repeats before attributing same-index spatial or temporal differences to implementation.",
    ]
    if any(stationary.values()):
        follow_up.append("No thumbnail change was observed on at least one side. Check trigger, target visibility, actual sample cadence and a bounded native input recording before calling the scene static.")
    if not all(v["status"] == "observed" for v in cadence.values()):
        follow_up.append("Per-frame timing is missing. Requested capture intervals do not establish actual sample cadence or synchronized phase.")
    rd, id_ = np.diff(reference, axis=0), np.diff(implementation, axis=0)
    norm = float(np.linalg.norm(rd) * np.linalg.norm(id_))
    return {
        **result, "status": "observed", "refActivity": ref_activity, "implActivity": impl_activity,
        "stationaryAtSampledResolution": stationary, "cadence": cadence,
        "inputCoverage": "not-observed", "followUp": follow_up,
        "samplingContext": sampling_context, "pairedTiming": paired_timing,
        "worstSpatialCell": {"frameIndex": worst_frame, "gridXY": [worst_x, worst_y],
            "sourceBounds": [worst_x*ref_size[0]/GRID, worst_y*ref_size[1]/GRID,
                             (worst_x+1)*ref_size[0]/GRID, (worst_y+1)*ref_size[1]/GRID],
            "meanAbsoluteError": float(spatial_error[worst_frame, worst_y, worst_x])},
        "rgbMeanAbsoluteErrorByFrame": [float(v) for v in error],
        "worstFrameIndex": int(np.argmax(error)), "worstFrameError": float(error.max()),
        "signedChangeCosine": float(np.clip(np.sum(rd * id_) / norm, -1, 1)) if norm > 0 else None,
        "temporalMeanAbsoluteError": float(np.abs(rd - id_).mean()),
        "worstTemporalIntervalIndex": int(np.argmax(np.abs(rd-id_).mean(axis=(1, 2, 3)))),
        "temporalMeanAbsoluteErrorByInterval": [float(v) for v in np.abs(rd-id_).mean(axis=(1, 2, 3))],
    }


def _number(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("timing value must be a finite number")
    return float(value)


def _frame_timing(paths: Sequence[Path]) -> dict[str, Any]:
    path = paths[0].parent / "frame-times.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list) or len(rows) != len(paths):
            raise ValueError("timing count does not match saved frames")
        starts = [_number(row["startedMonotonicSeconds"]) for row in rows]
        if any(b <= a for a, b in zip(starts, starts[1:])):
            raise ValueError("frame timestamps are not increasing")
        result: dict[str, Any] = {
            "status": "observed", "path": str(path),
            "intervalsMs": [(b-a)*1000 for a, b in zip(starts, starts[1:])],
        }
        try:
            ends = [_number(row["endedMonotonicSeconds"]) for row in rows]
            if any(end < start for start, end in zip(starts, ends)):
                raise ValueError("screenshot end precedes its start")
            if any(b < a for a, b in zip(ends, starts[1:])):
                raise ValueError("screenshot brackets overlap")
            result["captureBracketsSeconds"] = list(map(list, zip(starts, ends)))
            result["captureDurationsMs"] = [(b-a)*1000 for a, b in zip(starts, ends)]
        except (ValueError, KeyError, TypeError) as exc:
            result["bracketStatus"] = "unavailable"
            result["bracketReason"] = str(exc)
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"status": "unavailable", "reason": str(exc)[:200]}


def _document_ages(context: Any, brackets: list[list[float]]) -> list[list[float]]:
    if not isinstance(context, dict):
        raise ValueError("browser sampling context is absent")
    anchors = []
    origins = []
    for key in ("before", "after"):
        row = context[key]
        if not isinstance(row, dict) or row.get("status") != "observed":
            raise ValueError(f"{key} browser context is not observed")
        host = _number(row["hostMonotonicSeconds"])
        duration = _number(row["probeDurationMs"]) / 1000
        age = _number(row["documentAgeMs"])
        origin = _number(row["timeOriginMs"])
        if duration < 0 or age < 0:
            raise ValueError("browser age or probe duration is negative")
        # JS was evaluated somewhere inside the host probe bracket.
        anchors.append((age - (host+duration)*1000, age-host*1000))
        origins.append(origin)
    if origins[0] != origins[1]:
        raise ValueError("document time origin changed during capture")
    if not brackets or brackets[0][0] < _number(context['before']['hostMonotonicSeconds']):
        raise ValueError("frame precedes browser context")
    after = context['after']
    if brackets[-1][1] > _number(after['hostMonotonicSeconds']) + _number(after['probeDurationMs'])/1000:
        raise ValueError("frame follows browser context")
    lower = max(v[0] for v in anchors)
    upper = min(v[1] for v in anchors)
    if lower > upper:
        raise ValueError("browser probes have inconsistent clock mappings")
    return [[a*1000+lower, b*1000+upper] for a, b in brackets]


def paired_frame_timing(cadence: dict[str, Any], contexts: dict[str, Any] | None) -> dict[str, Any]:
    """Bound same-index time differences using screenshot and browser probe brackets.

    The screenshot's exposure time is unknown inside its host call bracket.
    Document age is measured from navigation, not from scene readiness or input.
    All pairs retain their original index. No offset search or score selection.
    """
    result: dict[str, Any] = {
        "diagnosticOnly": True, "acceptanceEligible": False, "phaseAligned": False,
        "pairing": "original-index", "offsetSearch": False,
        "limitation": "Document age is not scene-ready age. Equal age or overlapping capture brackets cannot establish equal animation or input phase.",
    }
    try:
        brackets = {side: cadence[side]['captureBracketsSeconds'] for side in ('ref', 'impl')}
        if len(brackets['ref']) != len(brackets['impl']):
            raise ValueError("frame bracket counts differ")
        pairs = [{"index": i, "refCaptureBracketSeconds": a, "implCaptureBracketSeconds": b,
                  "hostDeltaMsBounds": [(b[0]-a[1])*1000, (b[1]-a[0])*1000]}
                 for i, (a, b) in enumerate(zip(brackets['ref'], brackets['impl']))]
    except (ValueError, KeyError, TypeError) as exc:
        return {**result, "status": "unavailable", "reason": str(exc)}
    try:
        if not isinstance(contexts, dict):
            raise ValueError("browser sampling contexts are not a mapping")
        ages = {side: _document_ages(contexts.get(side), brackets[side]) for side in ('ref', 'impl')}
        for row, a, b in zip(pairs, ages['ref'], ages['impl']):
            row.update(refDocumentAgeMsBounds=a, implDocumentAgeMsBounds=b,
                       documentAgeDeltaMsBounds=[b[0]-a[1], b[1]-a[0]])
        result['documentAgeStatus'] = 'observed'
        age_bounds = [p['documentAgeDeltaMsBounds'] for p in pairs]
        result['documentAgeSeparationObserved'] = any(a > 0 or b < 0 for a, b in age_bounds)
        result['documentAgeDeltaMsEnvelope'] = [min(a for a, _ in age_bounds), max(b for _, b in age_bounds)]
    except (ValueError, KeyError, TypeError) as exc:
        result.update(documentAgeStatus='unavailable', documentAgeReason=str(exc))
    return {**result, "status": "observed", "pairs": pairs}
