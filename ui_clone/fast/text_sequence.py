"""Compare sampled text transitions without aligning clocks or certifying playback."""

from __future__ import annotations

from typing import Any

Row = dict[str, Any]


def _dwell(runs: list[Row], i: int) -> list[float]:
    """Bound a possible continuous dwell, assuming no changes between like samples."""
    # The preceding and following samples have a different rendered state.
    return [
        runs[i]["lastSeenMs"] - runs[i]["firstSeenMs"],
        runs[i + 1]["firstSeenMs"] - runs[i - 1]["lastSeenMs"],
    ]


def _transitions(ids: list[int]) -> dict[tuple[int, int], int]:
    # Index the first sampled transition for each directed pair.
    edges: dict[tuple[int, int], int] = {}
    for index, pair in enumerate(zip(ids, ids[1:], strict=False)):
        edges.setdefault(pair, index)
    return edges


def _edge_example(runs: list[Row], index: int) -> Row:
    return {
        "fromSample": runs[index]["endSample"],
        "toSample": runs[index + 1]["startSample"],
        "fromState": runs[index]["state"],
        "toState": runs[index + 1]["state"],
    }


def diagnose_sequence(ref: Row, impl: Row) -> Row:
    """Use complete normalized text tuples, never page-local state numbers or previews."""
    result: Row = dict(
        diagnosticOnly=True,
        acceptanceEligible=False,
        status="insufficient-evidence",
        dwell="not-compared",
        review=False,
    )
    if any(not w["valid"] or w["truncated"] for w in (ref, impl)):
        return result
    a, b = ref["runs"], impl["runs"]
    if len(a) == len(b) == 1:
        return dict(result, status="no-observed-transition")
    if set(ref["states"]) != set(impl["states"]):
        return dict(result, status="different-observed-states")

    # These IDs are local to this comparison. The returned evidence always
    # points to each side's own sample and state indices.
    ids = {state: i for i, state in enumerate(ref["states"])}
    left = [row["state"] for row in a]
    right = [ids[impl["states"][row["state"]]] for row in b]
    if left != right:
        original, copy = _transitions(left), _transitions(right)
        result.update(status="different-run-window")
        for side, edges, other, runs in (
            ("ref", original, copy, a), ("impl", copy, original, b)
        ):
            # A visit may begin or end mid-cycle. Require a competing
            # predecessor or successor in the other window.
            starts = {x for x, _ in other}
            ends = {y for _, y in other}
            missing = [
                i for pair, i in edges.items()
                if pair not in other and (pair[0] in starts or pair[1] in ends)
            ]
            if missing:
                result.update(status="unpaired-transitions", review=True)
                result[side + "OnlyCount"] = len(missing)
                result[side + "OnlyExample"] = _edge_example(runs, missing[0])
        return result

    result.update(status="same-observed-runs")
    if not ref["timed"] or not impl["timed"] or len(a) < 3:
        return result
    # Visits have distinct time origins. Only compare bounds within each
    # document, never starts, endpoints or absolute timestamps.
    result.update(dwell="overlapping-windows", comparedRuns=len(a) - 2, separatedRuns=0)
    for index in range(1, len(a) - 1):
        ref_ms, impl_ms = _dwell(a, index), _dwell(b, index)
        if max(ref_ms[0], impl_ms[0]) > min(ref_ms[1], impl_ms[1]):
            result.update(dwell="separate-windows", review=True)
            result["separatedRuns"] += 1
            result.setdefault(
                "firstSeparated",
                dict(run=index, refWindowMs=ref_ms, implWindowMs=impl_ms),
            )
    return result
