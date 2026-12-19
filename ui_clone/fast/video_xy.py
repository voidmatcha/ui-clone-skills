"""Bounded simultaneous XY template tracking with no temporal prediction."""

from __future__ import annotations

from typing import Any

import numpy as np
from skimage.feature import match_template

MAX_XY_FRAME_PIXELS = 160_000
MAX_XY_TOTAL_PIXELS = 24_000_000


def track_xy(
    frames: np.ndarray,
    times: list[float],
    box: tuple[int, ...],
    dpr: float,
    min_correlation: float = 0.85,
    min_margin: float = 0.08,
) -> list[dict[str, Any]]:
    """Locate one unchanged textured patch in each complete encoded frame."""
    if frames.ndim != 3 or len(frames) != len(times) or len(frames) < 3:
        raise ValueError("Expected at least three aligned grayscale frames and timestamps")
    if frames.shape[1] * frames.shape[2] > MAX_XY_FRAME_PIXELS or frames.size > MAX_XY_TOTAL_PIXELS:
        raise ValueError("XY tracking exceeds 160000 pixels per frame or 24000000 total pixels")
    x, y, w, h = box
    if min(x, y) < 0 or min(w, h) < 4 or x + w > frames.shape[2] or y + h > frames.shape[1]:
        raise ValueError("XY patch must be at least 4x4 and inside the encoded frame")
    if not 0.1 <= dpr <= 10:
        raise ValueError("Expected DPR in 0.1..10")
    template = frames[0, y : y + h, x : x + w].astype(np.float32)
    flat = float(template.std()) < 5
    rows: list[dict[str, Any]] = []
    for frame, ms in zip(frames, times, strict=True):
        row: dict[str, Any] = {"ms": ms, "xPx": None, "yPx": None, "reason": None}
        rows.append(row)
        if flat:
            row["reason"] = "low-contrast-template"
            continue
        scores = match_template(frame.astype(np.float32), template)
        py, px = (int(value) for value in np.unravel_index(scores.argmax(), scores.shape))
        score = float(scores[py, px])
        # Exclude only neighbours of this same peak. A remote identical copy is ambiguous.
        outside = np.ones(scores.shape, dtype=bool)
        outside[max(0, py - 2) : py + 3, max(0, px - 2) : px + 3] = False
        runner = float(scores[outside].max()) if outside.any() else -1.0
        row.update(correlation=round(score, 5), runnerUp=round(runner, 5))
        if score < min_correlation:
            row["reason"] = "weak-match"
        elif score - runner < min_margin:
            row["reason"] = "ambiguous-match"
        elif ms == 0 and (px, py) != (x, y):
            row["reason"] = "initial-target-mismatch"
        else:
            row.update(xPx=(px - x) / dpr, yPx=(py - y) / dpr)
    return rows


def project_axis(rows: list[dict[str, Any]], axis: str) -> list[dict[str, Any]]:
    """Expose the unchanged one-axis row contract for diagnostic consumers."""
    if axis not in ("x", "y"):
        raise ValueError("Expected axis x or y")
    return [
        {
            **{key: value for key, value in row.items() if key not in ("xPx", "yPx")},
            "px": row[f"{axis}Px"],
        }
        for row in rows
    ]
