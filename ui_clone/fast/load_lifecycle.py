"""Compact, diagnostic reading of bounded loading-order observations."""
from __future__ import annotations

import math
from typing import Any

MAX_ROWS = 24
MAX_STRING = 512


def summarize_post_exit(value: Any, exit_ms: Any) -> dict[str, Any]:
    """Retain bounded same-node returns. A returning box does not establish readiness."""
    result: dict[str, Any] = {
        "schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
        "status": "invalid",
    }

    def time_ms(number: Any) -> bool:
        return type(number) in (int, float) and 0 <= number < 1e12

    if (not isinstance(value, dict) or type(value.get("schemaVersion")) is not int
            or value["schemaVersion"] != 1 or not time_ms(exit_ms)
            or value.get("diagnosticOnly") is not True or value.get("acceptanceEligible") is not False
            or type(value.get("truncated")) is not bool or type(value.get("visibleAtStop")) is not bool):
        return result
    events = value.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= 12:
        return result
    rows: list[dict[str, Any]] = []
    reasons = {"visible", "display", "visibility", "opacity", "detached", "viewport"}
    for i, event in enumerate(events):
        if (not isinstance(event, dict) or not time_ms(event.get("ms"))
                or not isinstance(event.get("reason"), str) or event["reason"] not in reasons
                or type(event.get("visible")) is not bool
                or (not i and event["visible"])
                or (i and event["reason"] == rows[-1]["reason"])
                or (event["reason"] == "visible") != event["visible"]
                or (event["ms"] < rows[-1]["ms"] if i else event["ms"] != exit_ms)):
            return result
        rows.append({key: event[key] for key in ("ms", "visible", "reason")})
    count, samples = value.get("returnCount"), value.get("visibleSamples")
    last, gap = value.get("lastSampleMs"), value.get("maxGapMs")
    if (type(count) is not int or not 0 <= count <= 10**6
            or type(samples) is not int or not 0 <= samples <= 10**6
            or last is None or not time_ms(last) or not time_ms(gap) or last < rows[-1]["ms"]):
        return result
    first_return, last_return = value.get("firstReturnMs"), value.get("lastReturnMs")
    returns = [event["ms"] for event in rows if event["visible"]]
    if count:
        if (not returns or last_return is None or not time_ms(first_return) or not time_ms(last_return)
                or first_return != returns[0] or not returns[-1] <= last_return <= last):
            return result
    elif first_return is not None or last_return is not None:
        return result
    if (count < len(returns) or (samples > 0) != value["visibleAtStop"]
            or (value["truncated"] and len(rows) != 12)
            or (not value["truncated"] and (
                count != len(returns) or last_return != (returns[-1] if returns else None)
                or value["visibleAtStop"] != rows[-1]["visible"]))):
        return result
    result.update(
        status="truncated" if value["truncated"] else "captured",
        events=rows, truncated=value["truncated"], returnCount=count,
        visibleAtStop=value["visibleAtStop"], visibleSamples=samples,
        firstReturnMs=first_return, lastReturnMs=last_return, lastSampleMs=last, maxGapMs=gap,
    )
    return result


def summarize_timeline(value: Any) -> dict[str, Any]:
    """Preserve unavailable and truncated observations without a fidelity verdict."""
    result: dict[str, Any] = {
        "diagnosticOnly": True, "acceptanceEligible": False,
        "status": "not-recorded" if value is None else "captured",
        "limits": {"rowsPerCollection": MAX_ROWS, "stringCharacters": MAX_STRING},
    }
    if value is None:
        return result
    if not isinstance(value, dict) or value.get("schemaVersion") != 1:
        result.update(status="invalid", invalidFields=["lifecycleTimeline"])
        return result

    def scalar(item: Any) -> bool:
        return item is None or isinstance(item, str | bool | int) or (
            isinstance(item, float) and math.isfinite(item)
        )

    def compact(item: Any, depth: int = 0) -> Any:
        if isinstance(item, str):
            return item[:MAX_STRING]
        if scalar(item):
            return item
        if depth >= 5:
            return {"truncated": True}
        if isinstance(item, dict):
            row = {key: compact(val, depth + 1) for key, val in list(item.items())[:32]}
            if len(item) > 32:
                row["fieldsTruncated"] = True
            return row
        if isinstance(item, list):
            return [compact(val, depth + 1) for val in item[:MAX_ROWS]]
        return {"invalidValue": True}

    def truncated(item: Any, depth: int = 0) -> bool:
        if isinstance(item, str):
            return len(item) > MAX_STRING
        if depth >= 5 and isinstance(item, dict | list):
            return True
        if isinstance(item, dict):
            return len(item) > 32 or any(truncated(v, depth + 1) for v in item.values())
        if isinstance(item, list):
            return len(item) > MAX_ROWS or any(truncated(v, depth + 1) for v in item)
        return False

    for key in ("observedUntilMs", "sampleIntervalMs", "coordinateSpace", "selfStopped",
                "layoutShiftStatus", "schemaVersion"):
        if key not in value:
            result.setdefault("missingFields", []).append(key)
        elif not scalar(value[key]):
            result.setdefault("invalidFields", []).append(key)
        else:
            result[key] = compact(value[key])
    if "sampling" in value:
        result["sampling"] = compact(value["sampling"])
    if value.get("selfStopped") is True:
        result["status"] = "partial"
    for key in ("nodes", "insertions", "geometryChanges", "milestones", "layoutShifts"):
        rows = value.get(key)
        if not isinstance(rows, list):
            result.setdefault("missingFields" if key not in value else "invalidFields", []).append(key)
            continue
        result[key + "Count"] = len(rows)
        result[key + "Truncated"] = len(rows) > MAX_ROWS
        result[key] = []
        for index, item in enumerate(rows[:MAX_ROWS]):
            if not isinstance(item, dict):
                result[key].append({"rawIndex": index, "invalidEntry": True})
                continue
            row = compact(item)
            row["rawIndex"] = index
            if truncated(item):
                row["valuesTruncated"] = True
            result[key].append(row)
    for key in ("truncated", "limits"):
        if key not in value:
            result.setdefault("missingFields", []).append(key)
        elif not isinstance(value[key], list if key == "truncated" else dict):
            result.setdefault("invalidFields", []).append(key)
        else:
            result["probe" + key[0].upper() + key[1:]] = compact(value[key])
    return result
