"""Measure every repeated screenshot pair without choosing a favorable match."""

from __future__ import annotations

import hashlib
import math
import statistics
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from ui_clone.fast.motion_pixels import _read, structural_similarity

KEYS = ("r1", "r2", "r3", "c1", "c2", "c3")


def _summary(rows: list[dict[str, Any]], expected: int) -> dict[str, Any]:
    result: dict[str, Any] = {
        "expected": expected,
        "count": len(rows),
        "eligibleCount": sum(row["eligible"] for row in rows),
    }
    for field in ("ssim", "ae"):
        values = [row[field] for row in rows]
        result[field] = (
            None
            if not values
            else {
                "mean": statistics.mean(values),
                "median": statistics.median(values),
                "min": min(values),
                "max": max(values),
                "worst": min(values) if field == "ssim" else max(values),
            }
        )
    return result


def _metric(left: np.ndarray, right: np.ndarray) -> dict[str, Any]:
    changed = np.any(left != right, axis=-1)
    ae = int(np.count_nonzero(changed))
    if not ae:
        return {"ae": 0, "ssim": 1.0, "bbox": None}
    ys, xs = np.nonzero(changed)
    score = float(structural_similarity(left, right, channel_axis=-1, data_range=255))
    if not math.isfinite(score):
        raise ValueError("SSIM returned a non-finite value")
    return {
        "ae": ae,
        "ssim": score,
        "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
    }


def measure_slot(
    out: Path,
    frames: dict[str, dict[str, Any]],
    *,
    width: int,
    height: int,
    keys: list[str],
    pair_issues: dict[tuple[str, str], list[str]] | None = None,
) -> dict[str, Any]:
    """Keep raw pair scores even when the shutter or repeated evidence is invalid.

    Files are resolved under out and checked against their captured PNG hashes.
    Exactness requires all six nonconstant, eligible frames and all fifteen
    pairs to have zero changed RGB pixels. No threshold or best pair is chosen.
    """
    if keys != list(KEYS):
        raise ValueError("keys must be r1, r2, r3, c1, c2, c3 in that order")
    if any(type(n) is not int or not 7 <= n <= 10000 for n in (width, height)):
        raise ValueError("width and height must be integers in 7..10000")
    if width * height > 40_000_000:
        raise ValueError("screenshot exceeds the 40-megapixel diagnostic limit")
    if not isinstance(frames, dict) or set(frames) - set(keys):
        raise ValueError("frames must contain only the declared keys")
    base = out.resolve()
    images: dict[str, np.ndarray] = {}
    receipts: dict[str, Any] = {}
    issues: list[str] = []
    for key in keys:
        record = frames.get(key)
        receipt: dict[str, Any] = {"available": False, "eligible": False, "issues": []}
        receipts[key] = receipt
        try:
            if not isinstance(record, dict):
                raise ValueError("frame is missing")
            supplied_issues = record.get("issues")
            if not isinstance(supplied_issues, list) or any(
                not isinstance(x, str) for x in supplied_issues
            ):
                raise ValueError("frame issues must be a list of strings")
            receipt["issues"] = list(supplied_issues)
            if type(record.get("eligible")) is not bool:
                receipt["issues"].append("frame eligibility is missing or invalid")
            elif not record["eligible"]:
                receipt["issues"].append("frame shutter or phase is ineligible")
            filename = record.get("file")
            if not isinstance(filename, str) or not filename or "\x00" in filename:
                raise ValueError("frame file is missing or invalid")
            relative = Path(filename)
            path = (base / relative).resolve()
            if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(base):
                raise ValueError("frame file must stay within the evidence directory")
            expected = record.get("sha256")
            if (
                not isinstance(expected, str)
                or len(expected) != 64
                or any(c not in "0123456789abcdef" for c in expected)
            ):
                raise ValueError("frame SHA-256 is missing or invalid")
            image, digest = _read(path, width, height)
            if digest != expected:
                raise ValueError("frame PNG hash does not match its capture receipt")
            receipt.update(
                file=filename,
                sha256=digest,
                rgbSha256=hashlib.sha256(image.tobytes()).hexdigest(),
                available=True,
                flat=bool(np.all(image == image[0, 0])),
            )
            if receipt["flat"]:
                receipt["issues"].append("constant image provides no visual evidence")
            receipt["eligible"] = record.get("eligible") is True and not receipt["issues"]
            images[key] = image
        except (OSError, ValueError) as exc:
            receipt["issues"].append(str(exc))
        issues.extend(f"{key}: {message}" for message in receipt["issues"])

    pairs: list[dict[str, Any]] = []
    cached: dict[tuple[str, str], dict[str, Any]] = {}
    for left, right in combinations(keys, 2):
        if left not in images or right not in images:
            continue
        group = (
            "reference"
            if left[0] == right[0] == "r"
            else "candidate"
            if left[0] == right[0] == "c"
            else "cross"
        )
        cache_key = tuple(sorted((receipts[left]["rgbSha256"], receipts[right]["rgbSha256"])))
        if cache_key not in cached:
            cached[cache_key] = _metric(images[left], images[right])
        problems = (pair_issues or {}).get((left, right), [])
        issues.extend(f"{left}/{right}: {problem}" for problem in problems)
        pairs.append(
            {
                "left": left,
                "right": right,
                "group": group,
                "eligible": receipts[left]["eligible"] and receipts[right]["eligible"] and not problems,
                **({"issues": problems} if problems else {}),
                **cached[cache_key],
            }
        )
    complete = len(pairs) == 15 and all(row["eligible"] for row in pairs)
    return {
        "status": "measured" if complete else "incomplete",
        "exact": complete and all(row["ae"] == 0 for row in pairs),
        "frames": receipts,
        "pairs": pairs,
        "distributions": {
            group: _summary([row for row in pairs if row["group"] == group], expected)
            for group, expected in (("reference", 3), ("candidate", 3), ("cross", 9))
        },
        "issues": issues,
    }
