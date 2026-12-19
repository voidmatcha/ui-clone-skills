"""Compare input-relative traces and retain bounded alignment as a diagnostic."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from typing import Any

Record = dict[str, Any]
MAX_GAP_MS = 100.0
GRID_MS = 16
MAX_CELLS = 500_000


def _number(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("trace times and values must be finite numbers")
    return float(value)


def _trace(rows: list[Record]) -> list[Record]:
    if not isinstance(rows, list) or not 2 <= len(rows) <= 10000:
        raise ValueError("trace requires 2..10000 samples")
    result = []
    previous = -1.0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("trace sample must be an object")
        ms, value = (_number(row.get(k)) for k in ("ms", "value"))
        if ms < 0 or ms <= previous or not isinstance(row.get("state"), str):
            raise ValueError("trace times must increase and state must be a string")
        result.append({"ms": ms, "value": value, "state": row["state"]})
        previous = ms
    if result[0]["ms"] != 0:
        raise ValueError("trace must include the input-zero baseline")
    return result


def _gap_exceeds_limit(start: float, end: float) -> bool:
    # Subtracting decimal timestamps can put an exact 100 ms interval one
    # representable step beyond the boundary. Do not relax the sampling limit.
    return (end - start) - MAX_GAP_MS > max(math.ulp(start), math.ulp(end))


def _timing(rows: list[Record], duration: int) -> Record:
    observed = [r for r in rows if r["ms"] <= duration]
    changes = [
        (p["ms"], r["ms"])
        for p, r in zip(observed, observed[1:])
        if r["value"] != p["value"] or r["state"] != p["state"]
    ]
    gaps = [r["ms"] - p["ms"] for p, r in zip(observed, observed[1:])]
    sequence: list[str] = []
    for row in observed:
        if not sequence or sequence[-1] != row["state"]:
            sequence.append(row["state"])
    onset = list(changes[0]) if changes else None
    last = changes[-1][1] if changes else None
    return {
        "samples": len(observed),
        "motionObserved": bool(changes),
        "firstChangeBracketMs": onset,
        "lastObservedChangeMs": last,
        "activeDurationBoundsMs": [last - onset[1], last - onset[0]] if onset else None,
        "maxFrameGapMs": max(gaps, default=0.0),
        "gapsOver100Ms": sum(_gap_exceeds_limit(a["ms"], b["ms"]) for a, b in zip(observed, observed[1:])),
        "observedUntilMs": observed[-1]["ms"],
        "stateSequence": sequence,
        "stateTransitions": [
            {"from": p["state"], "to": r["state"],
             "bracketMs": [p["ms"], r["ms"]],
             "supported": bool(p["state"] and r["state"] and not _gap_exceeds_limit(p["ms"], r["ms"]))}
            for p, r in zip(observed, observed[1:]) if p["state"] != r["state"]
        ],
    }


def _sample(rows: list[Record], times: list[float], at: float) -> Record | None:
    i = bisect_left(times, at)
    if i < len(rows) and times[i] == at:
        return rows[i]
    if i == 0 or i == len(rows):
        return None
    left, right = rows[i - 1], rows[i]
    gap = right["ms"] - left["ms"]
    if _gap_exceeds_limit(left["ms"], right["ms"]):
        return None
    ratio = (at - left["ms"]) / gap
    return {
        "ms": at,
        "value": left["value"] + ratio * (right["value"] - left["value"]),
        "state": left["state"],
    }


def _state_comparison(
    samples: dict[str, list[Record | None]], grid: list[int], traces: dict[str, list[Record]],
) -> Record:
    """Keep grid counts separate from duration supported by raw observations.

    Duration holds the preceding label between observed boundaries, provided
    both bounding labels exist and their gap is at most 100 ms. Changed-label
    brackets retain timestamp uncertainty; they are not exact change times.
    """
    pairs = list(zip(samples["a"], samples["b"]))
    valid = [x is not None and y is not None and bool(x["state"] and y["state"])
             for x, y in pairs]
    mismatch = [bool(ok and x and y and x["state"] != y["state"])
                for ok, (x, y) in zip(valid, pairs)]
    duration = grid[-1] - grid[0]
    boundaries = sorted({0.0, float(duration)} | {
        row["ms"] for rows in traces.values() for row in rows if row["ms"] <= duration
    })
    times = {key: [row["ms"] for row in rows] for key, rows in traces.items()}
    covered = missing = different = uncertain = 0.0
    for start, end in zip(boundaries, boundaries[1:]):
        labels = []
        transition = False
        for key, rows in traces.items():
            right = bisect_right(times[key], start)
            if right == len(rows):
                break
            left_row, right_row = rows[right - 1], rows[right]
            if (not left_row["state"] or not right_row["state"]
                    or _gap_exceeds_limit(left_row["ms"], right_row["ms"])):
                break
            labels.append(left_row["state"])
            transition |= left_row["state"] != right_row["state"]
        if len(labels) == 2:
            covered += end - start
            if labels[0] != labels[1]:
                different += end - start
            if transition:
                uncertain += end - start
        else:
            missing += end - start
    compared = sum(valid)
    return {
        "status": "measured" if compared == len(grid) and missing == 0
                  else "incomplete" if compared or covered else "unavailable",
        "requestedSamples": len(grid), "comparedSamples": compared,
        "matchedSamples": compared - sum(mismatch), "mismatchedSamples": sum(mismatch),
        "missingSamples": len(grid) - compared,
        "coveredDurationMs": covered, "missingDurationMs": missing,
        "mismatchedDurationMs": different, "gridMs": GRID_MS,
        "transitionUncertaintyDurationMs": uncertain,
        "durationMethod": "previous-observed-label-at-raw-boundaries",
    }


def _transition_timing(timing: Record, same_sequence: bool, coverage: str) -> Record:
    """Only pair changes by occurrence when both observed sequences agree."""
    if coverage != "measured":
        return {"status": coverage, "changes": []}
    if not same_sequence:
        return {"status": "different-sequence", "changes": []}
    changes = []
    left, right = (timing[key]["stateTransitions"] for key in ("a", "b"))
    for a, b in zip(left, right, strict=True):
        a0, a1 = a["bracketMs"]
        b0, b1 = b["bracketMs"]
        low, high = b0 - a1, b1 - a0
        direction = "later" if low > 0 else "earlier" if high < 0 else "overlap"
        changes.append({"from": a["from"], "to": a["to"], "lagBoundsMs": [low, high], "direction": direction})
    directions = {change["direction"] for change in changes}
    status = "mixed" if len(directions) > 1 else next(iter(directions), "unchanged")
    return {"status": status, "changes": changes}


def _aligned(a: list[Record], b: list[Record], window: int) -> Record:
    result: Record = {"kind": "bounded-dtw-diagnostic", "status": "unavailable"}
    times = [r["ms"] for r in b]
    costs: dict[tuple[int, int], float] = {}
    parents: dict[tuple[int, int], tuple[int, int]] = {}
    count = 0
    for i, x in enumerate(a):
        first = bisect_left(times, x["ms"] - window)
        for j in range(first, len(b)):
            y = b[j]
            if y["ms"] > x["ms"] + window:
                break
            count += 1
            if count > MAX_CELLS:
                return {**result, "reason": "alignment cell budget exceeded"}
            if x["state"] != y["state"]:
                continue
            error = abs(x["value"] - y["value"])
            if i == j == 0:
                costs[i, j] = error
                continue
            previous = [(i - 1, j - 1), (i - 1, j), (i, j - 1)]
            available = [p for p in previous if p in costs]
            if available:
                parent = min(available, key=lambda p: costs[p])
                parents[i, j] = parent
                costs[i, j] = costs[parent] + error
    point = (len(a) - 1, len(b) - 1)
    if point not in costs:
        return {**result, "reason": "no endpoint-preserving state-compatible path in band"}
    path = [point]
    while point != (0, 0):
        point = parents[point]
        path.append(point)
    errors = [abs(a[i]["value"] - b[j]["value"]) for i, j in path]
    lags = [b[j]["ms"] - a[i]["ms"] for i, j in path]
    return {
        **result,
        "status": "measured",
        "pathLength": len(path),
        "meanAbsoluteError": sum(errors) / len(errors),
        "maxAbsoluteError": max(errors),
        "maxLagMs": max(abs(lag) for lag in lags),
        "lagRangeMs": [min(lags), max(lags)],
        "windowMs": window,
        "endpointsPreserved": True,
    }


def _fixed_shift(a: list[Record], b: list[Record], window: int, issues: list[str]) -> Record:
    """Fit a single delay on identical support for every candidate, including zero."""
    result: Record = {"kind": "fixed-shift-diagnostic", "status": "unavailable"}
    if issues:
        return {**result, "reason": "; ".join(issues)}
    # The final endpoint may be off the regular grid. Keep it in the raw comparison only.
    x, y = ([r["value"] for r in rows if r["ms"] % GRID_MS == 0] for rows in (a, b))
    radius = min(window, 96) // GRID_MS
    if radius == 0 or len(x) < 2 * radius + 3:
        return {**result, "reason": "insufficient uniform support for a nonzero shift"}
    stop = len(x) - radius
    support = range(radius, stop)
    if min(x[radius:stop]) == max(x[radius:stop]) or min(y) == max(y):
        return {**result, "reason": "no observable numeric variation on fit support"}
    scores = {
        k: math.hypot(*(x[i] - y[i + k] for i in support)) / math.sqrt(len(support))
        for k in range(-radius, radius + 1)
    }
    best = min(scores, key=lambda k: scores[k])
    if not all(map(math.isfinite, scores.values())) or sum(
        math.isclose(score, scores[best], rel_tol=1e-12) for score in scores.values()
    ) != 1:
        return {**result, "reason": "numeric shift is ambiguous or outside finite range"}
    return {
        **result,
        "status": "measured",
        "shiftMs": best * GRID_MS,
        "rawRms": scores[0],
        "residualRms": scores[best],
        "boundaryHit": abs(best) == radius,
        "supportMs": [radius * GRID_MS, (stop - 1) * GRID_MS],
        "gridMs": GRID_MS,
        "limitMs": radius * GRID_MS,
        "samples": len(support),
    }


def compare_traces(a: list[Record], b: list[Record], *, duration_ms: int, window_ms: int) -> Record:
    """Keep raw timing and missing support visible beside a bounded DTW diagnostic.

    Values use the observer's original units. The fixed 16 ms grid is evaluated
    at common input times. Interpolation never bridges gaps above 100 ms.
    State labels use the last preceding observation. No acceptance is derived.
    """
    if type(duration_ms) is not int or not 16 <= duration_ms <= 30000:
        raise ValueError("duration_ms must be an integer in 16..30000")
    if type(window_ms) is not int or not 0 <= window_ms <= duration_ms:
        raise ValueError("window_ms must be an integer in 0..duration_ms")
    traces = {"a": _trace(a), "b": _trace(b)}
    timing = {k: _timing(v, duration_ms) for k, v in traces.items()}
    grid = sorted(set(range(0, duration_ms + 1, GRID_MS)) | {duration_ms})
    samples: dict[str, list[Record | None]] = {}
    holes: list[tuple[float, float]] = []
    for k, rows in traces.items():
        times = [r["ms"] for r in rows]
        samples[k] = [_sample(rows, times, t) for t in grid]
        holes.extend(
            (left["ms"], right["ms"])
            for left, right in zip(rows, rows[1:])
            if _gap_exceeds_limit(left["ms"], right["ms"])
        )
    errors = [
        abs(x["value"] - y["value"])
        for x, y in zip(samples["a"], samples["b"])
        if x is not None and y is not None
    ]
    covered: int = sum(
        end - start
        for i, (start, end) in enumerate(zip(grid, grid[1:]))
        if all(samples[k][i] is not None and samples[k][i + 1] is not None for k in samples)
        and not any(left < end and right > start for left, right in holes)
    )
    issues = []
    if covered < duration_ms:
        issues.append("trace has missing support or a frame gap above 100 ms")
    same_sequence = timing["a"]["stateSequence"] == timing["b"]["stateSequence"]
    if not same_sequence:
        issues.append("observed state sequences differ")
    if not all(t["motionObserved"] for t in timing.values()):
        issues.append("one or both traces have no observed motion")
    onset_a, onset_b = (timing[k]["firstChangeBracketMs"] for k in ("a", "b"))
    onset_lag = [onset_b[0] - onset_a[1], onset_b[1] - onset_a[0]] if onset_a and onset_b else None
    last_a, last_b = (timing[k]["lastObservedChangeMs"] for k in ("a", "b"))
    alignment = (
        {"kind": "bounded-dtw-diagnostic", "status": "unavailable", "reason": "; ".join(issues)}
        if issues
        else _aligned([r for r in samples["a"] if r], [r for r in samples["b"] if r], window_ms)
    )
    state_support = _state_comparison(samples, grid, traces)
    labels_observed = any(any(t["stateSequence"]) for t in timing.values())
    return {
        "timing": {**timing, "onsetLagMs": onset_lag, "lastChangeLagMs": last_b - last_a if last_a is not None and last_b is not None else None},
        "trajectory": {
            "status": "measured" if covered == duration_ms else "incomplete",
            "samples": len(errors),
            "meanAbsoluteError": sum(errors) / len(errors) if errors else None,
            "maxAbsoluteError": max(errors) if errors else None,
            "coveredDurationMs": covered,
            "missingDurationMs": duration_ms - covered,
            "gridMs": GRID_MS,
        },
        "state": {"a": timing["a"]["stateSequence"], "b": timing["b"]["stateSequence"],
                  "sameSequence": same_sequence if labels_observed else None,
                  "sameTime": state_support,
                  "transitionTiming": _transition_timing(timing, same_sequence, state_support["status"])},
        "alignment": alignment,
        "fixedShift": _fixed_shift(
            [r for r in samples["a"] if r], [r for r in samples["b"] if r], window_ms, issues
        ),
        "issues": issues,
    }
