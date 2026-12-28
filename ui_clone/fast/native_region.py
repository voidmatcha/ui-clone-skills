"""Guard native repair proposals with visible, reference-bound target pixels."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .motion_pixels import compare_rgb
from .native_trace import _curve

Row = dict[str, Any]
Box = tuple[int, int, int, int]
Scores = dict[str, float]
Curves = list[list[list[float]]]


def continuous_step(plan: Row, step: Row) -> tuple[Row | None, list[int]]:
    """Keep raw coordinates. Unwrap a viewport-sized jump only with a reviewed period."""
    axis = plan["axis"]
    if axis not in ("left", "top"):
        return step, []
    extent = plan["width" if axis == "left" else "height"]
    period = plan.get("wrapPx")
    previous = step["before"][axis]
    shift = 0
    frames = []
    jumps = []
    for f in step["frames"]:
        position = f[axis]
        delta = position - previous
        if abs(delta) >= extent:
            direction = 1 if delta > 0 else -1
            jumps.append(direction)
            if not period or abs(delta - direction * period) >= extent:
                return None, jumps
            shift += direction * period
        frames.append({**f, axis: position - shift})
        previous = position
    return {**step, "frames": frames}, jumps


def _visible(frame: Row) -> bool:
    return bool(frame["visibleBox"] and frame["displayed"] and frame["effectiveOpacity"] > 0)


def _bounds(plan: Row, steps: dict[str, Row]) -> Box | None:
    boxes = [f for s in "ab" for f in [steps[s]["before"], *steps[s]["frames"]] if _visible(f)]
    if not boxes:
        return None
    left = max(0, math.floor(min(f["left"] for f in boxes)))
    top = max(0, math.floor(min(f["top"] for f in boxes)))
    right = min(plan["width"], math.ceil(max(f["left"] + f["width"] for f in boxes)))
    bottom = min(plan["height"], math.ceil(max(f["top"] + f["height"] for f in boxes)))
    if right - left < 7 or bottom - top < 7:
        return None
    return left, top, right, bottom


def _image(folder: Path, side: str, label: str, box: Box) -> np.ndarray:
    with Image.open(folder / f"{side}-{label}.png") as image:
        return np.asarray(image.crop(box).convert("RGB"))


def _footprint(frame: Row, box: Box) -> np.ndarray:
    """Clip to the subject at exposure, excluding empty space along the path."""
    x, y, right, bottom = box
    mask = np.zeros((bottom - y, right - x), dtype=bool)
    if not _visible(frame):
        return mask
    x0 = max(0, math.floor(frame["left"]) - x)
    y0 = max(0, math.floor(frame["top"]) - y)
    x1 = max(0, math.ceil(frame["left"] + frame["width"]) - x)
    y1 = max(0, math.ceil(frame["top"] + frame["height"]) - y)
    mask[y0:y1, x0:x1] = True
    return mask


def _paint(
    folder: Path,
    fixed: Path,
    probes: dict[str, Row],
    index: int,
    box: Box,
    detail: Row,
    scores: Scores,
    reference_hits: dict[str, int],
) -> str | None:
    # Use the same crop and source images for every proposal. Other parts of
    # the viewport can keep animating even when this subject never appears.
    prior = "idle" if index == 0 else f"{index - 1}-end"
    idle = {s: _image(folder, s, prior, box) for s in "abc"}
    changed = {s: 0 for s in "abc"}
    detail.update(rect=box, changedPixels={}, responseOverlap={}, visible={})
    missing = False
    footprints: dict[str, np.ndarray] = {}
    detail["probe"] = {}
    for phase, label in (("idle", prior), ("active", f"{index}-active"), ("end", f"{index}-end")):
        visible = {}
        images = {}
        exposure = {}
        detail["probe"][phase] = {}
        for side in "abc":
            images[side] = idle[side] if phase == "idle" else _image(folder, side, label, box)
            frame = probes[side].get(label)
            if isinstance(frame, dict) and (
                frame.get("paint", False) is None or frame.get("overlappingCanvas", False) is None
            ):
                detail["paintLimit"] = dict(phase=phase, side=side)
                return "incomplete"
            if (
                not isinstance(frame, dict)
                or type(frame.get("hits")) is not int
                or type(frame.get("hitMask")) is not int
                or not 0 <= frame["hitMask"] < 32
                or frame["hitMask"].bit_count() != frame["hits"]
                or type(frame.get("paint")) is not bool
            ):
                return "incomplete"
            detail["probe"][phase][side] = dict(
                hits=frame["hits"],
                hitMask=frame["hitMask"],
                paint=frame["paint"],
                overlappingCanvas=frame.get("overlappingCanvas", False),
                pointerEvents=frame.get("pointerEvents"),
            )
            if _visible(frame) and (
                (not frame["hits"] and frame.get("pointerEvents") == "none")
                or (not frame["paint"] and frame.get("overlappingCanvas"))
            ):
                return (
                    "reference-unresolved"
                    if side in "ab" or folder == fixed
                    else "candidate-unresolved"
                )
            if _visible(frame) and (not frame["hits"] or not frame["paint"]):
                if side in "ab" or folder == fixed:
                    return "reference-inactive"
                missing = True
            visible[side] = _visible(frame)
            if phase == "idle":
                footprints[side] = _footprint(frame, box)
            else:
                exposure[side] = footprints[side] | _footprint(frame, box)
        detail["visible"][phase] = visible
        if visible["a"] != visible["b"]:
            return "reference-varies"
        # Comparing counts alone lets a different part of the target replace
        # the one that received input on all three original visits.
        masks = {s: probes[s][label]["hitMask"] if visible[s] else 0 for s in "abc"}
        expected = reference_hits.setdefault(label, masks["a"])
        if any(masks[s] != expected for s in ("abc" if folder == fixed else "ab")):
            return "reference-varies"
        if masks["c"] and expected & ~masks["c"]:
            detail.setdefault("lostHitMask", {})[phase] = expected & ~masks["c"]
        if visible["a"] and not visible["c"]:
            missing = True
        if phase != "idle":
            diff = {s: np.any(images[s] != idle[s], axis=2) for s in "abc"}
            counts = {s: int(np.count_nonzero(diff[s])) for s in "abc"}
            local = {s: diff[s] & exposure[s] for s in "abc"}
            common = local["a"] & local["b"]
            overlap = int(np.count_nonzero(common & local["c"]))
            detail["responseOverlap"][phase] = dict(
                reference=int(np.count_nonzero(common)), candidate=overlap
            )
            if counts["a"] or counts["b"]:
                if not np.any(common):
                    return "reference-varies"
                if not overlap:
                    missing = True
            detail["changedPixels"][phase] = counts
            for side, n in counts.items():
                changed[side] += n
        pairs = [compare_rgb(_image(fixed, s, label, box), images["c"]) for s in "abc"]
        scores[f"{index}/{phase}/ae"] = max(p["ae"] for p in pairs)
        scores[f"{index}/{phase}/ssimLoss"] = 1 - min(p["ssim"] for p in pairs)
    shown = {s: any(v[s] for v in detail["visible"].values()) for s in "abc"}
    if any(not shown[s] or not changed[s] for s in "ab"):
        return "reference-inactive"
    if missing or not changed["c"] or not shown["c"]:
        return "reference-inactive" if folder == fixed else "candidate-inactive"
    if detail.get("lostHitMask"):
        return "candidate-unresolved"
    return None


def inspect_steps(
    plan: Row, rows: dict[str, Row], control: Row
) -> tuple[str | None, Curves, Scores]:
    folder = Path(plan["out"])
    fixed = control.setdefault("sourceDir", folder)
    regions = control.setdefault("regions", {})
    details: list[Row] = []
    control["lastRegions"] = details
    curves: Curves = []
    scores: Scores = {}
    rejected = None
    for index in range(len(rows["a"]["steps"])):
        steps = {s: rows[s]["steps"][index] for s in "abc"}
        detail: Row = dict(index=index, jumps={})
        details.append(detail)
        group = []
        for side, step in steps.items():
            sample, jumps = continuous_step(plan, step)
            detail["jumps"][side] = jumps
            if sample is None or (side != "a" and jumps != detail["jumps"]["a"]):
                reason = "reference-wrap" if side != "c" or folder == fixed else "candidate-wrap"
                return reason, [], {}
            group.append(_curve(sample, plan["durationMs"], plan["axis"])[1].tolist())
        curves.append(group)
        if index not in regions:
            regions[index] = _bounds(plan, steps)
        box = regions[index]
        if box is None:
            return "reference-inactive", [], {}
        probes = {s: rows[s].get("probes", {}) for s in "abc"}
        state = _paint(
            folder,
            fixed,
            probes,
            index,
            box,
            detail,
            scores,
            control.setdefault("referenceHits", {}),
        )
        if state == "incomplete":
            return state, [], {}
        if state and state.startswith("reference-"):
            return state, [], {}
        rejected = rejected or state
    return rejected, curves, scores
