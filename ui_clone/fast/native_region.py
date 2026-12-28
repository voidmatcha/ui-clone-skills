"""Guard native repair proposals with visible, reference-bound target pixels."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .motion_pixels import compare_rgb
from .native_scroll import pre_input_frame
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


def _paint(
    folder: Path,
    fixed: Path,
    steps: dict[str, Row],
    index: int,
    box: Box,
    detail: Row,
    scores: Scores,
) -> str | None:
    # Use the same crop and source images for every proposal. Other parts of
    # the viewport can keep animating even when this subject never appears.
    prior = "idle" if index == 0 else f"{index - 1}-end"
    idle = {s: _image(folder, s, prior, box) for s in "abc"}
    changed = {s: 0 for s in "abc"}
    detail.update(rect=box, changedPixels={}, responseOverlap={}, visible={})
    missing = False
    for phase, label in (("idle", prior), ("active", f"{index}-active"), ("end", f"{index}-end")):
        visible = {}
        images = {}
        for side, step in steps.items():
            if phase == "idle":
                frame = pre_input_frame(step)
                images[side] = idle[side]
            else:
                start = step["shots"][phase][0]
                frame = min(step["frames"], key=lambda f: abs(f["t"] - start))
                images[side] = _image(folder, side, label, box)
            visible[side] = _visible(frame)
        detail["visible"][phase] = visible
        if visible["a"] != visible["b"]:
            return "reference-varies"
        if visible["a"] and not visible["c"]:
            missing = True
        if phase != "idle":
            masks = {s: np.any(images[s] != idle[s], axis=2) for s in "abc"}
            counts = {s: int(np.count_nonzero(masks[s])) for s in "abc"}
            common = masks["a"] & masks["b"]
            overlap = int(np.count_nonzero(common & masks["c"]))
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
        state = _paint(folder, fixed, steps, index, box, detail, scores)
        if state and state.startswith("reference-"):
            return state, [], {}
        rejected = rejected or state
    return rejected, curves, scores
