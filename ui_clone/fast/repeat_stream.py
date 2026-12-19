"""Select compositor frames by declared time or first observed phase only."""

from __future__ import annotations

import math
from bisect import bisect_left
from typing import Any

Record = dict[str, Any]
WINDOW_MS = 50.0


def _finite(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def select_frame(
    rows: list[Record],
    *,
    epoch_ms: float,
    samples: list[Record],
    duration_ms: int,
    target_ms: int | None = None,
    phase: Record | None = None,
) -> Record:
    """Keep the chosen frame even when corroborating observations invalidate it.

    PNG similarity never participates in selection. The returned window brackets
    the frame timestamp with observations. It is observation uncertainty rather
    than a measured compositor exposure interval.
    """
    if (
        not _finite(epoch_ms)
        or epoch_ms < 0
        or type(duration_ms) is not int
        or not 1 <= duration_ms <= 30000
        or (target_ms is None) == (phase is None)
    ):
        return {"issues": ["Invalid input origin, duration or selection mode"]}
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        return {"issues": ["Missing or excessive compositor frames"]}
    frames = []
    previous = -math.inf
    for expected, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            return {"issues": ["Malformed compositor frame"]}
        metadata = row.get("metadata")
        timestamp: Any = metadata.get("timestamp") if isinstance(metadata, dict) else None
        if (
            type(row.get("index")) is not int
            or row["index"] != expected
            or not _finite(timestamp)
            or timestamp < 0
            or timestamp <= previous
        ):
            return {"issues": ["Missing, duplicate or regressing frame timestamp or index"]}
        previous = timestamp
        frames.append((row["index"], timestamp * 1000 - epoch_ms))
    if not isinstance(samples, list) or not 2 <= len(samples) <= 10000:
        return {"issues": ["Missing or excessive observations"]}
    previous = -1.0
    for sample in samples:
        if (
            not isinstance(sample, dict)
            or not _finite(sample.get("ms"))
            or sample["ms"] <= previous
            or sample["ms"] < 0
            or not _finite(sample.get("value"))
            or not isinstance(sample.get("state"), str)
        ):
            return {"issues": ["Malformed or regressing observations"]}
        previous = sample["ms"]
    if samples[0]["ms"] != 0:
        return {"issues": ["Missing input-zero observation"]}
    crossing = None
    if target_ms is not None:
        if type(target_ms) is not int or not 0 <= target_ms <= duration_ms:
            return {"issues": ["Invalid declared target time"]}
        target = float(target_ms)
        available = [f for f in frames if 0 <= f[1] <= duration_ms]
        if not available:
            return {"issues": ["No compositor frame within the action"]}
        chosen = min(available, key=lambda f: (abs(f[1] - target), f[1]))
    else:
        if (
            not isinstance(phase, dict)
            or phase.get("direction") not in ("up", "down")
            or not _finite(phase.get("value"))
            or not _finite(phase.get("tolerance"))
            or phase["tolerance"] < 0
        ):
            return {"issues": ["Invalid declared phase"]}
        up = phase["direction"] == "up"
        crossing = next(
            (
                i
                for i, s in enumerate(samples)
                if (s["value"] >= phase["value"] if up else s["value"] <= phase["value"])
            ),
            -1,
        )
        if crossing <= 0 or samples[crossing]["ms"] > duration_ms:
            return {"issues": ["Missing first directed crossing"]}
        target = samples[crossing]["ms"]
        available = [f for f in frames if target <= f[1] <= duration_ms]
        if not available:
            return {"issues": ["No compositor frame after the first crossing"]}
        chosen = available[0]
    index, at = chosen
    issues = []
    if abs(at - target) > WINDOW_MS:
        issues.append("Selected frame is outside the declared time window")
    times = [s["ms"] for s in samples]
    right = bisect_left(times, at)
    if right == 0 or right == len(samples):
        return {
            "index": index,
            "ms": at,
            "issues": [*issues, "Frame lacks bracketing observations"],
        }
    left, end = samples[right - 1], samples[right]
    result: Record = dict(
        index=index,
        ms=at,
        window=[left["ms"], end["ms"]],
        state=left["state"],
        values=[left["value"], end["value"]],
        issues=issues,
    )
    if end["ms"] - left["ms"] > WINDOW_MS:
        issues.append("Observation gap exceeds 50 ms")
    if left["state"] != end["state"]:
        issues.append("Discrete state changed around the selected frame")
    if target_ms is not None:
        if max(abs(s["ms"] - target) for s in (left, end)) > WINDOW_MS:
            issues.append("Bracketing observations exceed the declared time window")
    else:
        assert phase is not None and crossing is not None
        corroboration = [left, end, *samples[crossing : right + 1]]
        if any(
            abs(s["value"] - phase["value"]) > phase["tolerance"]
            or s["state"] != samples[crossing]["state"]
            for s in corroboration
        ):
            issues.append("Phase skipped or drifted after its first crossing")
    return result
