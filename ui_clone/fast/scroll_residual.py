"""Describe screenshot residuals and independently measured element geometry."""

from __future__ import annotations

import hashlib
import math
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

_SIDES = ("ref", "impl", "repeat")
_PAIRS = (("ref", "impl"), ("ref", "repeat"), ("repeat", "impl"))
_MAX_PIXELS = 16_000_000
_MAX_ELEMENTS = 512
_RUN_NAMES = ("leading", "preceding")


def _run(row: dict[str, Any], name: str) -> tuple[str, list[int]] | None:
    """Compare only complete, bounded runs. Missing evidence is distinct from empty text."""
    runs = row.get("textRuns")
    run = runs.get(name) if isinstance(runs, dict) else None
    if not isinstance(run, dict):
        return None
    digest, lengths = run.get("hash"), run.get("lengths")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
        or not isinstance(lengths, list)
        or len(lengths) > 64
        or any(type(n) is not int or n < 0 for n in lengths)
        or sum(lengths) > 8192
    ):
        return None
    return digest, lengths


def _text_boundaries(item: dict[str, Any], observations: dict[str, dict[str, Any]]) -> None:
    if not any("textRuns" in row for row in observations.values()):
        return
    item["textRuns"] = {}
    for name in _RUN_NAMES:
        runs = {side: _run(row, name) for side, row in observations.items()}
        lengths = {side: run[1] if run else None for side, run in runs.items()}
        item["textRuns"][name] = lengths
        if not runs["ref"] or runs["ref"] != runs["repeat"]:
            item["referenceStable"] = False
        if None in runs.values():
            item["findings"].append(f"{name} text boundaries unavailable")
        for left, right in _PAIRS:
            a, b = runs[left], runs[right]
            if a and b and a[0] == b[0] and sum(a[1]) == sum(b[1]) and a[1] != b[1]:
                item["findings"].append(
                    f"{left}:{right}: identical {name} text, different node lengths {a[1]} vs {b[1]}"
                )


def _elements(raw: Any) -> tuple[dict[tuple[str, int], dict[str, Any]], set[tuple[str, int]]]:
    if not isinstance(raw, list) or len(raw) > _MAX_ELEMENTS:
        raise ValueError("missing element list or element limit exceeded")
    result: dict[tuple[str, int], dict[str, Any]] = {}
    duplicate: set[tuple[str, int]] = set()
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("element must be an object")
        selector, index, text = row.get("selector"), row.get("index"), row.get("textHash")
        box, style = row.get("box"), row.get("style")
        if (
            not isinstance(selector, str)
            or not selector.strip()
            or len(selector) > 512
            or type(index) is not int
            or not 0 <= index <= 100_000
            or not isinstance(text, str)
            or len(text) > 128
            or not isinstance(box, list)
            or len(box) != 4
            or any(type(v) not in (int, float) or abs(v) > 1e8 or not math.isfinite(v) for v in box)
            or box[2] <= 0
            or box[3] <= 0
            or not isinstance(style, dict)
            or len(style) > 64
            or any(
                not isinstance(k, str)
                or not k
                or len(k) > 128
                or not isinstance(v, str)
                or len(v) > 4096
                for k, v in style.items()
            )
        ):
            raise ValueError("invalid element identity, box or style")
        key = (selector, index)
        if key in result:
            duplicate.add(key)
        result[key] = row
    return result, duplicate


def _dominant_pixels(image: Image.Image, pixels: Any) -> int | None:
    """Count an exact RGB color occupying at least 90%, with bounded working space."""
    # A majority RGB triple must also be the mode in each channel. Check the
    # joint count because different pixels can provide the three marginal modes.
    hist = image.histogram()
    required = (image.width * image.height * 9 + 9) // 10
    rgb = []
    for start in (0, 256, 512):
        channel = hist[start:start + 256]
        peak = max(channel)
        if peak < required:
            return None
        rgb.append(channel.index(peak))
    count = int(np.count_nonzero(np.all(pixels == np.asarray(rgb, dtype=np.int16), axis=2)))
    return count if count >= required else None


def _pixels(
    path: Path, viewport: tuple[int, int], *, count_color: bool = False
) -> tuple[Any, str, int | None]:
    if (
        not isinstance(path, Path)
        or path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > 64_000_000
    ):
        raise ValueError("invalid screenshot path or screenshot byte limit exceeded")
    with path.open("rb") as stream:
        content = stream.read(64_000_001)
    if len(content) > 64_000_000:
        raise ValueError("screenshot byte limit exceeded")
    with Image.open(BytesIO(content)) as image:
        if image.size != viewport or image.mode != "RGB":
            raise ValueError("screenshot must have the requested RGB viewport")
        pixels = np.asarray(image, dtype=np.int16)
        return pixels, hashlib.sha256(content).hexdigest(), _dominant_pixels(image, pixels) if count_color else None


def image_digest(path: Path, viewport: tuple[int, int]) -> str | None:
    """Verify an isolated frame with the same decoder and bounds as a comparison."""
    try:
        return _pixels(path, viewport)[1]
    except (OSError, ValueError, TypeError, Image.DecompressionBombError):
        return None


def _bbox(mask: Any) -> list[int] | None:
    y = np.flatnonzero(mask.any(axis=1))
    x = np.flatnonzero(mask.any(axis=0))
    return [int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1] if len(x) else None


def _overlap(mask: Any, boxes: list[list[float]], viewport: tuple[int, int]) -> dict[str, Any]:
    """Count changed pixels inside the union of the supplied clipped rectangles."""
    rectangles: list[tuple[int, int, int, int]] = []
    for x, y, width, height in boxes:
        left, top = max(0, math.floor(x)), max(0, math.floor(y))
        right, bottom = (
            min(viewport[0], math.ceil(x + width)),
            min(viewport[1], math.ceil(y + height)),
        )
        if left < right and top < bottom:
            rectangles.append((left, top, right, bottom))
    if not rectangles:
        return {"changedPixels": 0, "regionPixels": 0}
    left, top = min(r[0] for r in rectangles), min(r[1] for r in rectangles)
    right, bottom = max(r[2] for r in rectangles), max(r[3] for r in rectangles)
    region = np.zeros((bottom - top, right - left), dtype=bool)
    for x0, y0, x1, y1 in rectangles:
        region[y0 - top : y1 - top, x0 - left : x1 - left] = True
    return {
        "changedPixels": int(np.count_nonzero(mask[top:bottom, left:right] & region)),
        "regionPixels": int(np.count_nonzero(region)),
    }


def _local_difference(changed: Any, varied: Any) -> dict[str, int] | None:
    """Locate a dense mismatch without assigning a severity or choosing another frame."""
    if not changed.any():
        return None
    rows, cols = changed.shape
    h, w = min(60, rows), min(72, cols)
    # Evaluate every integer placement, including windows crossing block boundaries.
    # Bounded prefix sums keep extra memory independent of the size of the viewport.
    best = (0, 0, 0)
    for y in range(0, rows - h + 1, 512):
        for x in range(0, cols - w + 1, 512):
            block = changed[y : y + 511 + h, x : x + 511 + w]
            if not block.any():
                continue
            sums = np.zeros((block.shape[0] + 1, block.shape[1] + 1), dtype=np.int32)
            body = sums[1:, 1:]
            np.cumsum(block, axis=0, dtype=np.int32, out=body)
            np.cumsum(body, axis=1, dtype=np.int32, out=body)
            scores = sums[h:, w:] - sums[:-h, w:] - sums[h:, :-w] + sums[:-h, :-w]
            dy, dx = divmod(int(scores.argmax()), scores.shape[1])
            # On ties use the topmost, then leftmost placement across all blocks.
            best = max(best, (int(scores[dy, dx]), -y - dy, -x - dx))
    count, neg_y, neg_x = best
    y, x = -neg_y, -neg_x
    return dict(
        x=x,
        y=y,
        width=w,
        height=h,
        changedPixels=count,
        referenceVaried=int(varied[y : y + h, x : x + w].sum()),
    )


def _agreement(masks: dict[str, Any], changed: Any) -> dict[str, Any]:
    """Partition RGB positions from three captures, keeping every raw pair intact."""
    first, revisit, varied = masks["ref:impl"], masks["repeat:impl"], masks["ref:repeat"]
    return {
        "allEqual": int(np.count_nonzero(~(first | varied))),
        "referenceAgreesCloneDiffers": int(np.count_nonzero(changed)),
        "referenceAgreesDiffBbox": _bbox(changed),
        "matchesFirstOnly": int(np.count_nonzero(varied & ~first)),
        "matchesRevisitOnly": int(np.count_nonzero(varied & ~revisit)),
        "allDifferent": int(np.count_nonzero(varied & first & revisit)),
    }


def analyze(
    frames: dict[str, Path], elements: dict[str, list[dict[str, Any]]], *, viewport: tuple[int, int]
) -> dict[str, Any]:
    """Report observations without assigning causality or certifying a clone."""
    report: dict[str, Any] = {
        "schemaVersion": 1,
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "status": "unmeasurable",
        "viewport": list(viewport),
        "issues": [],
        "pairs": {},
        "elements": [],
        "referenceStable": None,
        "limitations": [
            "Element rectangles can overlap. Their pixel counts are not additive.",
            "Geometry and style differences do not establish the cause of pixel errors.",
            "Capture timing and provenance require separate verification.",
        ],
    }
    if (
        len(viewport) != 2
        or any(type(v) is not int or v <= 0 for v in viewport)
        or viewport[0] * viewport[1] > _MAX_PIXELS
    ):
        report["issues"].append("invalid viewport or pixel limit exceeded")
        return report
    pixels: dict[str, Any] = {}
    tables: dict[str, dict[tuple[str, int], dict[str, Any]]] = {}
    ambiguous: dict[str, set[tuple[str, int]]] = {}
    total = viewport[0] * viewport[1]
    dominant: dict[str, int | None] = {}
    for side in _SIDES:
        try:
            pixels[side], digest, dominant[side] = _pixels(frames[side], viewport, count_color=True)
            report.setdefault("screenshotSha256", {})[side] = digest
            # Solid colors can be intentional. Preserve their exact RGB result.
            report.setdefault("uniformRGB", {})[side] = dominant[side] == total
        except (OSError, ValueError, KeyError, TypeError, Image.DecompressionBombError):
            report["issues"].append(side + ": invalid or missing screenshot")
        try:
            tables[side], ambiguous[side] = _elements(elements.get(side))
        except (ValueError, AttributeError, TypeError):
            report["issues"].append(side + ": invalid or missing element observations")
    masks: dict[str, Any] = {}
    for left, right in _PAIRS:
        pair_key = left + ":" + right
        if left not in pixels or right not in pixels:
            report["pairs"][pair_key] = {"status": "unmeasurable"}
            continue
        delta = np.abs(pixels[left] - pixels[right])
        mask = np.any(delta != 0, axis=2)
        masks[pair_key] = mask
        changed = int(np.count_nonzero(mask))
        report["pairs"][pair_key] = {
            "status": "measured",
            "exact": changed == 0,
            "changedPixels": changed,
            "totalPixels": viewport[0] * viewport[1],
            "maxChannelDelta": int(delta.max()),
            "bbox": _bbox(mask),
        }
    repeat = report["pairs"]["ref:repeat"]
    if repeat["status"] == "measured":
        report["referenceStable"] = repeat["exact"]
    if len(masks) == len(_PAIRS):
        # A small spinner breaks exact uniformity. Never infer a loader from
        # geometry alone or treat two equally sparse originals as a defect.
        count = dominant["impl"]
        if count is not None and count * 100 >= 99 * total and dominant["ref"] is None and dominant["repeat"] is None:
            report["revealCheck"] = {"dominantPixels": count, "totalPixels": total}
        changed = masks["ref:impl"] & ~masks["ref:repeat"]
        report["pixelAgreement"] = _agreement(masks, changed)
        report["localDifference"] = _local_difference(changed, masks["ref:repeat"])
    keys = sorted({key for table in tables.values() for key in table})
    for key in keys:
        observations = {side: table[key] for side, table in tables.items() if key in table}
        item: dict[str, Any] = {
            "selector": key[0],
            "index": key[1],
            "status": "measured",
            "findings": [],
            "boxDeltas": {},
            "styleDifferences": {},
            "pixelChanges": {},
        }
        missing = [side for side in _SIDES if side not in observations]
        duplicates = [side for side in _SIDES if key in ambiguous.get(side, set())]
        if missing or duplicates:
            item.update(status="unmeasurable", missing=missing, ambiguous=duplicates)
            report["elements"].append(item)
            continue
        for left, right in _PAIRS:
            pair = left + ":" + right
            one, two = observations[left], observations[right]
            box_delta = [float(b - a) for a, b in zip(one["box"], two["box"])]
            item["boxDeltas"][pair] = box_delta
            styles = sorted(set(one["style"]) | set(two["style"]))
            item["styleDifferences"][pair] = [
                p for p in styles if one["style"].get(p) != two["style"].get(p)
            ]
            if one["textHash"] != two["textHash"]:
                item["findings"].append(pair + ": text identity differs")
            if any(box_delta):
                label = "subpixel geometry" if max(abs(v) for v in box_delta) < 1 else "geometry"
                item["findings"].append(pair + ": " + label)
            if pair in masks:
                item["pixelChanges"][pair] = _overlap(
                    masks[pair], [one["box"], two["box"]], viewport
                )
        item["referenceStable"] = (
            report["referenceStable"] is True
            and not any(item["boxDeltas"]["ref:repeat"])
            and not item["styleDifferences"]["ref:repeat"]
            and observations["ref"]["textHash"] == observations["repeat"]["textHash"]
        )
        _text_boundaries(item, observations)
        if not item["referenceStable"]:
            item["findings"].append("reference instability or unavailable repeat capture")
        item["textHash"] = observations["ref"]["textHash"]
        item["textIdentityKnown"] = all(observations[side]["textHash"] for side in _SIDES)
        report["elements"].append(item)
    complete = not report["issues"] and all(i["status"] == "measured" for i in report["elements"])
    if complete and keys:
        # Account for nested and overlapping targets once. The region is a spatial
        # bound only. A delta inside it need not be caused by the measured box.
        changed_boxes = [
            table[key]["box"]
            for key in keys
            if tables["ref"][key]["box"] != tables["impl"][key]["box"]
            for table in (tables["ref"], tables["impl"])
        ]
        inside = _overlap(masks["ref:impl"], changed_boxes, viewport)["changedPixels"]
        report["geometryOverlap"] = {
            "inside": inside,
            "outside": report["pairs"]["ref:impl"]["changedPixels"] - inside,
        }
    report["status"] = "measured" if complete else "partial" if masks else "unmeasurable"
    return report
