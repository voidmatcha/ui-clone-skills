"""Conservative sampled timeline alignment for held-clock diagnostics."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from itertools import combinations
from pathlib import Path
from typing import Any

Compare = Callable[[Path, Path], dict[str, Any]]
VISITS = ("ref-1", "ref-2", "impl-1", "impl-2")


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _match(pair: dict[str, Any]) -> bool:
    return (
        _finite(pair.get("ssim"))
        and _finite(pair.get("diffFraction"))
        and 0.99 <= pair["ssim"] <= 1
        and 0 <= pair["diffFraction"] <= 0.005
    )


def diagnose(rows: list[dict[str, Any]], same_random: bool, compare: Compare) -> dict[str, Any]:
    """Require one unique constant time offset across stable, visibly changing samples.

    The sign of the offset is implementation time minus reference time. Positive
    values mean the implementation reached the sampled states later. A result
    describes only the recorded times and never changes their causes or grades.
    """
    base = {"diagnosticOnly": True, "acceptanceEligible": False, "status": "unresolved"}
    if not same_random:
        return {**base, "reason": "same random numbers were not requested"}
    timeline: dict[int, dict[str, Any]] = {}
    for row in rows:
        moment = re.fullmatch(r"intro (\d+) ms", str(row.get("moment", "")))
        if not moment:
            continue
        at = int(moment[1])
        if at in timeline:
            return {**base, "reason": "duplicate intro moment"}
        timeline[at] = row
    if not 5 <= len(timeline) <= 8:
        return {**base, "reason": "requires five through eight intro moments"}
    for row in timeline.values():
        visits = row.get("visits") or {}
        same = row.get("samePage") or {}
        if (
            row.get("problems") != []
            or not all((visits.get(name) or {}).get("file") for name in VISITS)
            or not all(_match(same.get(side) or {}) for side in ("reference", "implementation"))
        ):
            return {
                **base,
                "reason": "an intro moment has unreliable repeat visits or capture conditions",
            }
    times = sorted(timeline)
    cache: dict[tuple[str, str], dict[str, Any]] = {}

    def measure(left: int, lname: str, right: int, rname: str) -> dict[str, Any]:
        a = str(timeline[left]["visits"][lname]["file"])
        b = str(timeline[right]["visits"][rname]["file"])
        key = (a, b) if a <= b else (b, a)
        if key not in cache:
            cache[key] = compare(Path(a), Path(b))
        return cache[key]

    try:
        # Repeated pictures or a two-state cycle cannot identify a unique phase.
        def distinct_states(sample: list[int], side: str) -> bool:
            # A midpoint can resemble both endpoints even when they differ.
            def distinct(left: int, right: int) -> bool:
                item = measure(left, side, right, side)
                return (
                    _finite(item.get("ssim"))
                    and _finite(item.get("diffFraction"))
                    and -1 <= item["ssim"] < 0.97
                    and 0.02 < item["diffFraction"] <= 1
                    and _finite(item.get("changedPixels"))
                    and item["changedPixels"] > 0
                )

            return any(
                all(distinct(a, b) for a, b in combinations(triple, 2))
                for triple in combinations(sample, 3)
            )

        if not all(distinct_states(times, side) for side in ("ref-1", "impl-1")):
            return {**base, "reason": "fewer than three visibly distinct states on each side"}
        offsets = sorted({right - left for left in times for right in times})
        candidates = []
        for delta in offsets:
            pairs = [(at, at + delta) for at in times if at + delta in timeline]
            if len(pairs) < max(3, math.ceil(0.6 * len(times))):
                continue
            if not (
                distinct_states([left for left, _right in pairs], "ref-1")
                and distinct_states([right for _left, right in pairs], "impl-1")
            ):
                continue
            if all(
                _match(measure(left, lname, right, rname))
                for left, right in pairs
                for lname in VISITS[:2]
                for rname in VISITS[2:]
            ):
                candidates.append((delta, pairs))
    except (OSError, ValueError, TypeError) as exc:
        return {**base, "reason": "could not compare timeline images", "error": str(exc)}
    if not candidates:
        return {**base, "reason": "no constant offset explains all overlapping sampled moments"}
    if len(candidates) != 1:
        return {
            **base,
            "status": "ambiguous",
            "reason": "several constant offsets fit the sampled moments",
            "candidateOffsetsMs": [offset for offset, _pairs in candidates],
        }
    delta, pairs = candidates[0]
    return {
        **base,
        "status": "constant-offset" if delta else "aligned-at-sampled-times",
        "implementationOffsetMs": delta,
        "matchedSamples": len(pairs),
        "totalSamples": len(times),
        "matchedMoments": [
            {"referenceMs": left, "implementationMs": right} for left, right in pairs
        ],
        "reason": "one constant offset fits every overlapping sampled moment across both repeat visits",
    }


def random_activity(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare sampled call counts. Neither counts nor deltas identify random values."""
    base = {"diagnosticOnly": True, "acceptanceEligible": False, "status": "unavailable"}
    samples: dict[int, list[int]] = {}
    for row in rows:
        match = re.fullmatch(r"intro (\d+) ms", str(row.get("moment", "")))
        if not match:
            continue
        at = int(match[1])
        visits = row.get("visits") or {}
        if at in samples or row.get("problems") != []:
            return base
        counts: list[int] = []
        for name in VISITS:
            count = (visits.get(name) or {}).get("randomCalls")
            if type(count) is not int or count < 0:
                return base
            counts.append(count)
        samples[at] = counts
    if len(samples) < 2:
        return base
    times = sorted(samples)
    if any(a != b or c != d for a, b, c, d in samples.values()):
        return {**base, "status": "unstable-repeats"}
    first = {}
    deltas = {}
    for side, index in (("reference", 0), ("implementation", 2)):
        counters = [samples[t][index] for t in times]
        first[side] = counters[0]
        increments = [b - a for a, b in zip(counters, counters[1:], strict=False)]
        if min(increments) < 0:
            return base
        deltas[side] = increments
    status = "equal-counts"
    if deltas["reference"] != deltas["implementation"]:
        status = "different-increments"
    elif first["reference"] != first["implementation"]:
        status = "different-start-counts"
    return {**base, "status": status, "timesMs": times, "firstCounts": first, "deltas": deltas}


def initial_counts(selectors: list[str], visits: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare DOM populations before the first clock advance, without inferring visibility."""
    result = []
    for i, selector in enumerate(selectors):
        counts = {}
        for name in VISITS:
            sample = visits.get(name)
            if (
                isinstance(sample, list)
                and len(sample) == len(selectors)
                and type(sample[i]) is int
                and sample[i] >= 0
            ):
                counts[name] = sample[i]
        status = "unavailable"
        if len(counts) == 4:
            a, b, c, d = (counts[name] for name in VISITS)
            if a != b or c != d:
                status = "unstable-repeats"
            elif a != c:
                status = "different"
            else:
                status = "same-count" if a else "absent"
        result.append({"selector": selector, "status": status, "counts": counts})
    return result


def stream_activity(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare active per-call-site counters as multisets, without logging stacks."""
    base = {"diagnosticOnly": True, "acceptanceEligible": False, "status": "unavailable"}
    timeline = {}
    for row in rows:
        match = re.fullmatch(r"intro (\d+) ms", str(row.get("moment", "")))
        if match:
            at = int(match[1])
            if at in timeline or row.get("problems") != []:
                return base
            timeline[at] = row.get("visits") or {}
    if len(timeline) < 2:
        return base
    times = sorted(timeline)
    profiles = {}
    for name in VISITS:
        samples: list[list[int]] = []
        for at in times:
            shot = timeline[at].get(name) or {}
            counters = shot.get("randomStreams")
            if (
                not isinstance(counters, list)
                or len(counters) > 256
                or any(type(n) is not int or n < 1 for n in counters)
                or type(shot.get("randomCalls")) is not int
                or sum(counters) != shot["randomCalls"]
                or (samples and len(counters) < len(samples[-1]))
            ):
                return base
            samples.append(counters)
        active = []
        for i in range(len(samples[-1])):
            counts = [s[i] if i < len(s) else 0 for s in samples]
            changes = [b - a for a, b in zip(counts, counts[1:], strict=False)]
            if min(changes) < 0:
                return base
            if any(changes):
                active.append((changes, counts[0]))
        profiles[name] = sorted(active)
    a, b, c, d = (profiles[name] for name in VISITS)
    if a != b or c != d:
        return {**base, "status": "unstable-repeats"}
    if [delta for delta, _ in a] != [delta for delta, _ in c]:
        status = "different-increments"
    elif a != c:
        status = "different-start-counts"
    else:
        status = "same-profile" if a else "no-activity"
    return {
        **base,
        "status": status,
        "timesMs": times,
        "activeStreams": {
            side: [{"firstCount": count, "deltas": delta} for delta, count in profiles[name]]
            for side, name in (("reference", "ref-1"), ("implementation", "impl-1"))
        },
    }
