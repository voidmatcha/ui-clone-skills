"""Explain a missed endpoint and flag unequal animation observations before a matched one."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, TypeGuard

Record = dict[str, Any]
Signature = tuple[Any, ...]
Inventory = dict[Signature, list[Record]]
_SIDES = ("ref", "impl", "repeat")


def blockers(visits: Record) -> list[Record]:
    """Describe final samples only. A blocked sibling cannot validate another target."""
    rows = []
    for side, visit in visits.items():
        if not visit.get("issue"):
            continue
        for element in visit.get("targets", []):
            if element["stable"]:
                continue
            reasons = []
            if element["opacity"] == 0:
                reasons.append("zero combined opacity")
            elif not element["passive"] and not element["hit"]:
                reasons.append("no sampled hit on required target")
            if element["pending"]:
                reasons.append("animation still active or pending")
            if not reasons:
                reasons.append("quiet window unconfirmed")
            rows.append(
                dict(
                    side=side, selector=element["selector"], index=element["index"], reasons=reasons
                )
            )
    return rows


def _number(value: Any) -> TypeGuard[int | float]:
    return type(value) in (float, int) and -1e100 < value < 1e100 and math.isfinite(value)


def _word(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and 0 < len(value) <= 128


def _signature(item: Record) -> Signature | None:
    timing = item.get("timing")
    name, delay, duration = item["name"], item.get("delayMs"), item.get("durationMs")
    if (
        not _number(delay)
        or not _number(duration)
        or duration < 0
        or item.get("finite") is not True
        or item.get("timingStable") is not True
        or not isinstance(timing, dict)
    ):
        return None
    segments = timing.get("segments")
    if (
        not _word(timing.get("easing"))
        or timing.get("direction") not in ("normal", "reverse", "alternate", "alternate-reverse")
        or timing.get("fill") not in ("none", "forwards", "backwards", "both", "auto")
        or not all(
            _number(timing.get(k))
            for k in ("endDelayMs", "iterations", "iterationStart", "playbackRate")
        )
        or timing["iterations"] < 0
        or timing["iterationStart"] < 0
        or not isinstance(segments, list)
        or not 1 <= len(segments) <= 32
    ):
        return None
    last = 0.0
    for pair in segments:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not _number(pair[0])
            or not last <= pair[0] <= 1
            or not _word(pair[1])
        ):
            return None
        last = pair[0]
    return (
        name,
        delay,
        duration,
        timing["easing"],
        timing["direction"],
        timing["fill"],
        timing["endDelayMs"],
        timing["iterations"],
        timing["iterationStart"],
        timing["playbackRate"],
        tuple(map(tuple, segments)),
    )


def _observed(visit: Record, target: Record) -> list[Record] | None:
    ids = target.get("animationIds")
    animations = visit.get("animations")
    if (
        not isinstance(ids, list)
        or len(ids) > 256
        or not isinstance(animations, list)
        or len(animations) > 256
    ):
        return None
    lookup = {}
    for item in animations:
        if not isinstance(item, dict):
            return None
        key = item.get("id")
        if type(key) is not int or key < 1 or key in lookup:
            return None
        lookup[key] = item
    if any(type(key) is not int or key not in lookup for key in ids) or len(set(ids)) != len(ids):
        return None
    records = [lookup[key] for key in ids]
    if any(not _word(item.get("name")) or len(item["name"]) >= 128 for item in records):
        return None
    return records


def _by_name(records: dict[str, list[Record]]) -> list[Record]:
    """Do not let variable delays hide a difference in the number of sampled effects."""
    counts = {side: Counter(item["name"] for item in records[side]) for side in _SIDES}
    findings = []
    for name in sorted(set().union(*counts.values())):
        values = {side: counts[side][name] for side in _SIDES}
        if values["ref"] != values["repeat"]:
            status = "reference-varied"
        elif values["ref"] > values["impl"]:
            status = "fewer"
        elif values["ref"] < values["impl"]:
            status = "more"
        else:
            continue
        findings.append(dict(name=name, status=status, counts=values))
    return findings


def _inventory(records: list[Record]) -> Inventory | None:
    signatures: Inventory = {}
    for item in records:
        signature = _signature(item)
        if signature is None:
            return None
        signatures.setdefault(signature, []).append(item)
    return signatures


def _counts(items: Inventory) -> dict[Signature, int]:
    return {key: len(rows) for key, rows in items.items()}


def _separation(windows: Record) -> str | None:
    a, b, c = (windows[side] for side in _SIDES)
    if a[1] < c[0] or c[1] < a[0]:
        return "reference-varied"
    if b[0] > max(a[1], c[1]):
        return "later"
    if b[1] < min(a[0], c[0]):
        return "earlier"
    return None


def _windows(ref: Inventory, impl: Inventory, repeat: Inventory) -> list[Record]:
    """Compare first sightings of unique effects, without inferring their actual onset."""
    findings = []
    for key, entries in ref.items():
        if len(entries) != 1:
            continue
        windows = {}
        for side, items in zip(_SIDES, (ref, impl, repeat), strict=True):
            item = items[key][0]
            start = item.get("previousSampleMs")
            end = item.get("firstObservedMs")
            if not (
                _number(start)
                and _number(end)
                and 0 <= start <= end <= 15000
                and end - start <= 100
            ):
                break
            windows[side] = [start, end]
        if len(windows) != 3:
            continue
        status = _separation(windows)
        if not status:
            continue
        findings.append(dict(name=key[0], status=status, windowsMs=windows))
    return findings


def _targets(visits: Record) -> dict[tuple[str, int], Record]:
    by_target: dict[tuple[str, int], Record] = {}
    for side in _SIDES:
        for target in visits[side]["targets"]:
            by_target.setdefault((target["selector"], target["index"]), {})[side] = target
    return by_target


def _comparable(group: Record, point: Record) -> bool:
    visits = point["visits"]
    return not (
        len(group) != 3
        or any(
            not _word(t.get("tag"))
            or not isinstance(t.get("textHash"), str)
            or len(t["textHash"]) > 64
            for t in group.values()
        )
        or len({(t["tag"], t["textHash"]) for t in group.values()}) != 1
        or any(
            not _number(v.get("maxGapMs"))
            or not 0 <= v["maxGapMs"] <= 100
            or not _number(v.get("scrollY"))
            or v["scrollY"] != point["position"]
            for v in visits.values()
        )
    )


def box_arrivals(point: Record) -> list[Record]:
    """Bound first box sightings, including insertions after the three early callbacks."""
    if point["status"] != "observed":
        return []
    visits = point["visits"]
    result = []
    for (selector, index), group in _targets(visits).items():
        if not _comparable(group, point):
            continue
        windows = {}
        for side in _SIDES:
            end = group[side].get("firstObservedMs")
            gap = visits[side]["maxGapMs"]
            if not _number(end) or not 0 <= end <= 15000 or gap <= 0:
                break
            # The preceding frame time is unknown. Use the widest measured
            # frame interval for this visit, even for a synchronous read.
            windows[side] = [max(0, end - gap), end]
        if len(windows) == 3 and (status := _separation(windows)):
            result.append(dict(selector=selector, index=index, status=status, windowsMs=windows))
    return result


def compare(point: Record) -> list[Record]:
    """Compare sampled effect multisets on a target, its ancestors and descendants.

    Animation IDs only connect records within the same visit. Suppress matching
    observations because even identical declarations cannot prove the same frames.
    """
    if point["status"] != "observed":
        return []
    visits = point["visits"]
    result = []
    for (selector, index), group in _targets(visits).items():
        if all(t.get("animationIds") == [] for t in group.values()):
            continue
        row = dict(selector=selector, index=index, status="unresolved")
        if not _comparable(group, point):
            result.append(row)
            continue
        records = {}
        for side in _SIDES:
            effects = _observed(visits[side], group[side])
            if effects is None:
                break
            records[side] = effects
        if len(records) != len(_SIDES):
            result.append(row)
            continue
        differences = _by_name(records)
        if differences:
            row["countDifferences"] = differences
        ref, impl, repeat = (_inventory(records[s]) for s in _SIDES)
        if ref is not None and impl is not None and repeat is not None:
            if _counts(ref) != _counts(repeat):
                row["status"] = "reference-varied"
            elif _counts(ref) != _counts(impl):
                row["status"] = "different"
            else:
                windows = _windows(ref, impl, repeat)
                if not windows:
                    continue
                row.update(status="first-observation", effects=windows)
        result.append(row)
    return result


def _early_counts(visit: Record, position: int, selectors: int) -> list[list[int]] | None:
    frames = visit.get("earlyFrames")
    if not isinstance(frames, list) or len(frames) != 3:
        return None
    if visit.get("issue") in ("page changed", "target sampling failed"):
        return None
    counts = []
    previous = 0.0
    for frame in frames:
        if not isinstance(frame, dict):
            return None
        elapsed, values = frame.get("ms"), frame.get("counts")
        if (
            not _number(elapsed)
            or not 0 < elapsed - previous <= 100
            or not _number(frame.get("scrollY"))
            or frame["scrollY"] != position
            or not isinstance(values, list)
            or len(values) != selectors
            or any(type(v) is not int or v < 0 for v in values)
            or sum(values) > 48
        ):
            return None
        previous = elapsed
        counts.append(values)
    return counts


def early_presence(point: Record, selectors: list[str]) -> Record:
    """Report sampled box counts even if the target leaves before a quiet endpoint."""
    result: Record = dict(status="unresolved", differences=[])
    series = {}
    for side in _SIDES:
        counts = _early_counts(point["visits"].get(side, {}), point["position"], len(selectors))
        if counts is None:
            return result
        series[side] = counts
    result["status"] = "sampled"
    for index, selector in enumerate(selectors):
        values = {side: [frame[index] for frame in series[side]] for side in _SIDES}
        if values["ref"] == values["repeat"] == values["impl"]:
            continue
        status = "reference-varied" if values["ref"] != values["repeat"] else "different"
        result["differences"].append(dict(selector=selector, status=status, counts=values))
    return result
