"""Compare ordered endpoint observations without assigning a cause or certifying motion."""

from __future__ import annotations

from typing import Any

Record = dict[str, Any]
Key = tuple[str, int]
Targets = dict[Key, dict[str, Record]]
_SIDES = ("ref", "impl", "repeat")
_BOX = ("x", "y", "width", "height")


def _targets(point: Record) -> Targets:
    """Only the validated endpoint of an observed step can enter a comparison."""
    if point["status"] != "observed":
        return {}
    table: Targets = {}
    for side in _SIDES:
        visit = point["visits"][side]
        # The screenshot check permits a 1px approach error. That is too large
        # for comparing the same position or identifying a one-pixel shift.
        if visit["scrollY"] != point["position"] or visit["endpointStable"] is not True:
            return {}
        for target in visit["targets"]:
            item = table.setdefault((target["selector"], target["index"]), {})
            if side in item:
                return {}
            item[side] = target
    return table


def _identity(before: dict[str, Record], after: dict[str, Record]) -> str:
    for side in _SIDES:
        if side not in before or side not in after:
            return "Target missing from a visit."
        a, b = before[side], after[side]
        node = a.get("nodeId")
        if (
            type(node) is not int
            or node < 1
            or type(b.get("nodeId")) is not int
            or node != b["nodeId"]
        ):
            return "Node replaced, reordered or unidentified during the " + side + " visit."
    # IDs belong to one document. Never use their numeric equality across visits.
    items = [*before.values(), *after.values()]
    if len({item["tag"] for item in items}) != 1 or len({item["textHash"] for item in items}) != 1:
        return "Tag or text identity differs across visits or steps."
    return ""


def _event(base: Record, prop: str, values: Record, reason: str) -> Record:
    if values["ref"] != values["repeat"]:
        status = "reference-varied"
        reason = "Original visits disagree on this property."
    else:
        status = "same" if values["ref"] == values["impl"] else "different"
    return {**base, "property": prop, "status": status, "values": values, "reason": reason}


def _motion(base: Record, values: Record, distance: int) -> Record:
    """Compare displacement independently from a constant position offset."""
    event = _event(base, "y", values, "")
    if event["status"] == "reference-varied":
        return event
    ref, impl = (values[s][1] - values[s][0] for s in ("ref", "impl"))
    event["status"] = "same" if ref == impl else "different"
    event["deltaY"] = {"ref": ref, "impl": impl}
    if ref == -distance and impl == 0:
        event["reason"] = "Original moved with the document. Clone stayed at the same screen Y."
    elif ref == 0 and impl == -distance:
        event["reason"] = "Original stayed at the same screen Y. Clone moved with the document."
    else:
        event["reason"] = "Compared vertical displacement only. Check absolute offsets separately."
    return event


def _compare_target(
    tables: list[Targets], key: Key, start: int, end: int, y0: int, y1: int
) -> list[Record]:
    before, after = tables[start][key], tables[end][key]
    gaps = [
        i
        for i in range(start + 1, end)
        if key not in tables[i] or _identity(before, tables[i][key])
    ]
    same_position = y0 == y1
    base: Record = dict(
        kind="return-state" if same_position else "scroll-motion",
        selector=key[0],
        index=key[1],
        passive=any(t["passive"] for t in before.values()),
        start=start,
        end=end,
        positionsPx=[y0, y1],
        gaps=gaps,
    )
    problem = _identity(before, after)
    if problem:
        return [
            {
                **base,
                "property": "identity",
                "values": {},
                "status": "unresolved",
                "reason": problem,
            }
        ]
    events = []
    if same_position:
        reason = "Same offset after an excursion. State may also depend on elapsed time."
        for n, prop in enumerate(_BOX):
            values = {s: [before[s]["box"][n], after[s]["box"][n]] for s in _SIDES}
            if any(a != b for a, b in values.values()):
                events.append(_event(base, prop, values, reason))
    else:
        reason = "Observed between adjacent stops. The exact trigger remains unknown."
        values = {s: [before[s]["box"][1], after[s]["box"][1]] for s in _SIDES}
        events.append(_motion(base, values, y1 - y0))

    attrs = sorted({k for item in (*before.values(), *after.values()) for k in item["attributes"]})
    for prop in ("opacity", *attrs):
        values = {
            s: [
                item["opacity"] if prop == "opacity" else item["attributes"].get(prop, "absent")
                for item in (before[s], after[s])
            ]
            for s in _SIDES
        }
        if not any(a != b for a, b in values.values()):
            continue
        event = _event(base, prop, values, reason)
        if not same_position:
            event["kind"] = "opacity-change" if prop == "opacity" else "attribute-change"
        events.append(event)
    return events


def compare(points: list[Record], issues: list[str]) -> Record:
    """Pair adjacent stops and distinct visits to the same Y in acquisition order."""
    result: Record = dict(
        status="insufficient",
        diagnosticOnly=True,
        acceptanceEligible=False,
        steps=[],
        events=[],
        issues=list(issues),
        returnPairs=[],
    )
    tables = [_targets(p) for p in points]
    previous: dict[int, int] = {}
    for i, point in enumerate(points):
        y = point["position"]
        prev = points[i - 1]["position"] if i else y
        leg = "start" if i == 0 else "down" if y > prev else "up" if y < prev else "hold"
        result["steps"].append(
            dict(
                index=i,
                position=y,
                leg=leg,
                status="observed" if tables[i] else "incomplete",
                referenceStable=point["endpoint"].get("referenceStable"),
            )
        )
        if not tables[i]:
            result["issues"].append(
                f"Step {i} has no usable endpoint at the exact requested position."
            )
        if i and y != prev and not issues:
            pairs = [i - 1]
            if y in previous:
                pairs.append(previous[y])
                result["returnPairs"].append([previous[y], i])
            for start in pairs:
                shared = tables[start].keys() & tables[i].keys()
                if not shared and tables[start] and tables[i]:
                    result["issues"].append(f"Steps {start} and {i} have no common target.")
                for key in sorted(shared):
                    result["events"].extend(
                        _compare_target(tables, key, start, i, points[start]["position"], y)
                    )
        previous[y] = i
    if result["issues"] or any(e["status"] == "unresolved" or e["gaps"] for e in result["events"]):
        result["status"] = "partial"
    elif result["events"]:
        result["status"] = "observed"
    return result
