"""Supplemental, per-selector observations at the fixed scroll samples."""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections import Counter
from typing import Any

from . import scroll_clock

Record = dict[str, Any]
_SIDES = ("ref", "impl", "repeat")
_BOX = {"transparent", "hit", "no-hit"}
_HIDDEN = {"display-none", "visibility-hidden", "zero-size", "offscreen"}
_LOST = {"detached", "selector-lost"}
_UNKNOWN = {"absent", "multiple", "unavailable"}
_ERRORS = (KeyError, TypeError, ValueError, IndexError, OverflowError, AttributeError)


def _finite(value: Any) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def _interval(shot: Record, plan: Record) -> tuple[bool, tuple[float, float]]:
    start, end = shot["before"]["ms"], shot["after"]["ms"]
    if not (_finite(start) and _finite(end) and 0 <= start <= end <= plan["timeoutMs"]):
        raise ValueError("invalid capture interval")
    # Older producers initialized their probe before tracking the targets.
    # Setup time cannot satisfy the post-scroll wait.
    bracket = scroll_clock.command_bracket(shot, plan["waitMs"])
    within = bracket[0] >= max(0, plan["waitMs"] - 5) and end <= plan["waitMs"] + 100
    return within, bracket


def fixed_timing(shots: dict[str, Record], plan: Record) -> Record:
    """Classify the complete screenshot intervals independently of the pixel match."""
    missing, outside = [], []
    brackets = []
    for side in _SIDES:
        try:
            within, bracket = _interval(shots[side], plan)
            brackets.append(bracket)
            if not within:
                outside.append(side)
        except _ERRORS:
            missing.append(side)
    phase = scroll_clock.overlap(brackets)
    status = "unavailable" if missing else "outside-window" if outside else phase["status"]
    return dict(
        status="within-window" if status == "overlap" else status,
        commonMs=phase["commonMs"],
        gapMs=phase["gapMs"],
        windowMs=[max(0, plan["waitMs"] - 5), plan["waitMs"] + 100],
        missing=missing,
        outside=outside,
    )


def _check(shot: Record, plan: Record, y: int, selectors: list[str]) -> None:
    """Allow an exit at a fixed sample even when the strict endpoint is unavailable."""
    before, after = shot["before"], shot["after"]
    for frame in (before, after):
        states = frame["selectorStates"]
        if (
            not _finite(frame["ms"])
            or not _finite(frame["scrollY"])
            or frame["scrollY"] != y
            or any(type(n) is not int for n in frame["viewport"])
            or frame["viewport"] != [plan["viewport"]["width"], plan["viewport"]["height"]]
            or type(frame["frames"]) is not int
            or frame["frames"] < 3
            or not _finite(frame["maxGapMs"])
            or not 0 < frame["maxGapMs"] <= 100
            or not _finite(frame["lastFrameAgeMs"])
            or not 0 <= frame["lastFrameAgeMs"] <= 100
            or frame["issue"] not in (None, "target disappeared", "target replaced")
            or not isinstance(states, list)
            or [item["selector"] for item in states] != selectors
            or not isinstance(frame["missing"], list)
            or not isinstance(frame["elements"], list)
        ):
            raise ValueError("invalid or missing selector sample")
    if not (
        _interval(shot, plan)[0]
        and before["frames"] <= after["frames"]
        and before["maxGapMs"] <= after["maxGapMs"]
    ):
        raise ValueError("unreliable fixed interval")


def _state(frame: Record, index: int) -> Record:
    item: Record = frame["selectorStates"][index]
    selector, count, state = item["selector"], item["count"], item["state"]
    if (
        type(item["ambiguous"]) is not bool
        or type(item["replaced"]) is not bool
        or type(count) is not int
        or not 0 <= count <= 1024
        or (state != "unavailable" and (count > 1) != (state == "multiple"))
        or (state in (_LOST | {"absent"}) and count != 0)
        or (state in (_BOX | _HIDDEN) and count != 1)
        or state not in (_UNKNOWN | _BOX | _LOST | _HIDDEN)
    ):
        raise ValueError("invalid selector state")
    if state in _UNKNOWN:
        return item
    if (
        type(item["nodeId"]) is not int
        or item["nodeId"] < 1
        or not isinstance(item["tag"], str)
        or not item["tag"]
        or not re.fullmatch(r"(?:[a-f0-9]{64})?", item["textHash"])
    ):
        raise ValueError("invalid node identity")
    elements = [e for e in frame["elements"] if e["selector"] == selector]
    if len(elements) != int(state in _BOX) or frame["missing"].count(selector) != int(not elements):
        raise ValueError("inconsistent box sample")
    if elements:
        el = elements[0]
        if (
            type(el["index"]) is not int
            or el["index"] != 0
            or type(el["nodeId"]) is not int
            or any(el[key] != item[key] for key in ("nodeId", "tag", "textHash"))
            or not _finite(el["opacity"])
            or not 0 <= el["opacity"] <= 1
            or type(el["hit"]) is not bool
            or state != ("transparent" if not el["opacity"] else "hit" if el["hit"] else "no-hit")
        ):
            raise ValueError("inconsistent visible state")
    return item


def _verdict(values: Record) -> str:
    if values["ref"] != values["repeat"]:
        return "reference-varied"
    return "same" if values["ref"] == values["impl"] else "different"


def identity_issue(items: dict[str, Record]) -> str:
    """Explain which identity fields disagree without disclosing text or hashes."""
    reasons = []
    for key, field in (("tag", "tag"), ("textHash", "text")):
        if items["ref"][key] != items["repeat"][key]:
            reasons.append(f"Reference {field} varied between visits.")
        elif items["ref"][key] != items["impl"][key]:
            reasons.append(f"Implementation {field} differs from both references.")
    return " ".join(reasons)


def compare(shots: dict[str, Record], plan: Record, y: int) -> list[Record]:
    """Compare only digest-checked brackets. Never infer absence from missing data."""
    disjoint = fixed_timing(shots, plan)["status"] == "disjoint"
    selectors = [*plan["selectors"], *plan.get("inspect", [])]
    valid: dict[str, Record] = {}
    for side in _SIDES:
        try:
            _check(shots[side], plan, y, selectors)
            valid[side] = shots[side]
        except _ERRORS:
            continue
    rows = []
    for index, selector in enumerate(selectors):
        values: Record = {side: "unavailable" for side in _SIDES}
        row: Record = dict(selector=selector, status="unresolved", values=values)
        rows.append(row)
        samples = {}
        for side, shot in valid.items():
            try:
                item = _state(shot["before"], index)
                after = _state(shot["after"], index)
                # Playback advances independently of the video element's visibility.
                if {k: v for k, v in item.items() if k != "media"} != {
                    k: v for k, v in after.items() if k != "media"
                }:
                    row["reason"] = "State or identity changed during the fixed screenshot."
                    continue
                samples[side] = item
                values[side] = item["state"]
            except _ERRORS:
                continue
        if any(
            item.get("reason")
            in ("target text limit exceeded", "target text traversal limit exceeded")
            and item["state"] == "unavailable"
            for item in samples.values()
        ):
            row["reason"] = "Target text exceeded the capture limit."
        elif len(samples) != len(_SIDES):
            row.setdefault("reason", "Missing or unreliable fixed sample.")
        elif disjoint:
            row["reason"] = "No shared time across the three fixed screenshot intervals."
        elif any(item["ambiguous"] or item["replaced"] for item in samples.values()):
            row["reason"] = "Multiple matches or a replacement in this visit."
        elif any(s in _UNKNOWN for s in values.values()):
            row["reason"] = "Target not identified in all visits."
        elif reason := identity_issue(samples):
            row["reason"] = reason
        else:
            # Compare these IDs only within each visit, never between documents.
            row.update(
                status=_verdict(values),
                nodeIds={side: item["nodeId"] for side, item in samples.items()},
                tag=samples["ref"]["tag"],
                textHash=samples["ref"]["textHash"],
            )
    return rows


def _aligned(
    before: Record, rows: list[Record], side: str, y: int, ticks: range
) -> dict[int, list[str]]:
    """Read consecutive samples on either side of each preselected time."""
    frames, targets = before["frameSamples"], before["frameTargets"]
    if (
        not isinstance(frames, list)
        or not 3 <= len(frames) <= min(240, before["frames"])
        or (before["ms"] <= 2100 and len(frames) != min(240, before["frames"]))
        or not isinstance(targets, list)
        or [t["selector"] for t in targets] != [row["selector"] for row in rows]
    ):
        raise ValueError("missing frame sequence")
    usable = [
        row["status"] != "unresolved"
        and target["changed"] is False
        and type(target["nodeId"]) is int
        and target["nodeId"] == row["nodeIds"][side]
        for row, target in zip(rows, targets, strict=True)
    ]
    times = [0.0]
    for frame in frames:
        ms, boxes = frame["ms"], frame["boxes"]
        if (
            not _finite(ms)
            or not 0 < ms - times[-1] <= 100
            or ms > min(2100, before["ms"])
            or not _finite(frame["scrollY"])
            or not isinstance(boxes, list)
            or len(boxes) != len(rows)
            or any(v not in ("positive", "transparent", "no-box", "unknown") for v in boxes)
        ):
            raise ValueError("invalid frame sequence")
        times.append(ms)
    samples = {}
    for tick in ticks:
        index = bisect_left(times, tick) - 1
        if not 1 <= index < len(frames):
            continue
        left, right = frames[index - 1], frames[index]
        if left["scrollY"] == right["scrollY"] == y:
            samples[tick] = [
                a if ok and a == b else "unknown"
                for ok, a, b in zip(usable, left["boxes"], right["boxes"], strict=True)
            ]
    return samples


def time_grid(shots: dict[str, Record], rows: list[Record], y: int, wait_ms: int) -> Record:
    """Keep uncertain ticks in the denominator. No nearest or best-looking frame search."""
    ticks = range(50, min(2001, wait_ms), 50)
    grid: dict[str, dict[int, list[str]]] = {}
    for side in _SIDES:
        try:
            grid[side] = _aligned(shots[side]["before"], rows, side, y, ticks)
        except _ERRORS:
            grid[side] = {}
    runs: list[Record] = []
    counts: Counter[str] = Counter()
    unknown = ["unknown"] * len(rows)
    for index, row in enumerate(rows):
        for tick in ticks:
            values = {s: grid[s].get(tick, unknown)[index] for s in _SIDES}
            status = "unresolved" if "unknown" in values.values() else _verdict(values)
            counts[status] += 1
            if tick > 50 and runs[-1]["values"] == values:
                runs[-1]["endMs"] = tick
            else:
                runs.append(
                    dict(
                        selector=row["selector"],
                        startMs=tick,
                        endMs=tick,
                        values=values,
                        status=status,
                    )
                )
    return dict(
        intervalMs=50, diagnosticOnly=True, acceptanceEligible=False, counts=dict(counts), runs=runs
    )


def transitions(points: list[Record], issues: list[str]) -> Record:
    """Compare adjacent steps and complete excursions, including every interior stop."""
    events: list[Record] = []
    previous: dict[int, int] = {}
    for end, point in enumerate(points):
        if issues:
            grid = point.get("timeGrid")
            if grid and grid["runs"]:
                for run in grid["runs"]:
                    run["status"] = "unresolved"
                grid["counts"] = {"unresolved": sum(grid["counts"].values())}
            for row in point["selectorStates"]:
                row.update(status="unresolved", reason="Visit or capture integrity issue.")
        last = previous.get(point["position"])
        previous[point["position"]] = end
        if not end:
            continue
        starts = [end - 1]
        if last is not None and last < end - 1:
            starts.append(last)
        for start in starts:
            for index, current in enumerate(point["selectorStates"]):
                path = [step["selectorStates"][index] for step in points[start : end + 1]]
                values = {side: [r["values"][side] for r in path] for side in _SIDES}
                event: Record = dict(
                    kind="step" if start == end - 1 else "return",
                    selector=current["selector"],
                    start=start,
                    end=end,
                    values=values,
                    status="unresolved",
                )
                events.append(event)
                if any(r["status"] == "unresolved" for r in path):
                    event["reason"] = "Unresolved sample on this path."
                elif any(
                    r[k] != current[k]
                    for r in path
                    for k in ("selector", "nodeIds", "tag", "textHash")
                ):
                    event["reason"] = "Target identity changed along this path."
                else:
                    event["status"] = _verdict(values)
    return dict(
        diagnosticOnly=True,
        acceptanceEligible=False,
        counts=dict(Counter(e["status"] for e in events)),
        events=events,
    )
