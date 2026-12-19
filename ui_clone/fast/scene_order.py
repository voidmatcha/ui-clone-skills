"""Audit scroll writes and WebGL callback order, one instrumented visit at a time."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from itertools import groupby
from pathlib import Path
from typing import Any
from uuid import UUID

from .scene_compare import _number

Row = dict[str, Any]
FIELDS = ["stampMs", "requestId", "callbackId", "parentId", "queuedMs"]
HASHES = ("driverSha256", "observerSha256", "parserSha256")


def _require(valid: bool, reason: str) -> None:
    if not valid:
        raise ValueError(reason)


def _check_plan(plan: Row) -> None:
    for key, low, high in (
        ("delta", 1, 50000),
        ("durationMs", 500, 8000),
        ("initialWaitMs", 0, 20000),
        ("startPx", 0, 100000),
    ):
        _require(type(plan[key]) is int and low <= plan[key] <= high, f"Invalid {key}")
    _require(
        plan["clock"] in ("controlled", "native")
        and plan["viewport"] == dict(width=1440, height=900, deviceScaleFactor=1)
        and isinstance(plan["selector"], str)
        and bool(plan["selector"].strip())
        and bool(
            re.fullmatch(
                r"draw(?:Arrays|Elements)(?:Instanced)?:[0-6]:[1-9][0-9]{0,8}", plan["group"]
            )
        ),
        "Invalid capture plan",
    )
    if plan["clock"] == "controlled":
        duration = plan["durationMs"]
        _require(800 <= duration <= 4800 and duration % 400 == 0, "Invalid clock interval")


def _order(tick: list[Row]) -> tuple[str, tuple[int, int] | None]:
    movers = [i for i, row in enumerate(tick) if row["enterY"] != row["exitY"]]
    draws = [i for i, row in enumerate(tick) if row["draws"]]
    if not movers:
        return "stationary", None
    if len(movers) != 1 or len(draws) != 1:
        return "unresolved", None
    i, j = movers[0], draws[0]
    writer, renderer = tick[i], tick[j]
    pair = (writer["callbackId"], renderer["callbackId"])
    positions = {draw["y"] for draw in renderer["draws"]}
    if j <= i and positions == {writer["enterY"]}:
        return ("combined-draw-first" if i == j else "draw-first"), pair
    if i <= j and positions == {writer["exitY"]}:
        return ("combined-scroll-first" if i == j else "scroll-first"), pair
    return "unresolved", None


def _leg(leg: Row, plan: Row, label: str) -> Row:
    callbacks = leg["callbacks"]
    delta = plan["delta"] if label == "forward" else -plan["delta"]
    _require(
        leg["label"] == label and leg["issues"] == [] and leg["unboundDraws"] == 0,
        f"{label} trace has issues",
    )
    (event,) = leg["events"]
    n = event["afterCallbacks"]
    _require(
        event["trusted"] is True
        and event["deltaMode"] == event["deltaX"] == 0
        and event["deltaY"] == delta
        and type(n) is int
        and 0 <= n < len(callbacks)
        and all(
            _number(x) for x in (leg["startMs"], leg["endMs"], event["observedMs"], event["atMs"])
        )
        and leg["startMs"] <= event["observedMs"] < leg["endMs"]
        and event["y"] == leg["startY"]
        and (leg["endY"] - event["y"]) * delta > 0,
        f"{label} wheel or motion mismatch",
    )
    last = leg["startY"]
    count = 0
    for index, row in enumerate(callbacks):
        _require(
            _number(row["enterY"]) and _number(row["exitY"]) and row["enterY"] == last,
            "Scroll changed outside a callback",
        )
        last = row["exitY"]
        _require(index >= n or last == leg["startY"], "Motion before wheel")
        for draw in row["draws"]:
            _require(
                type(draw["count"]) is int and draw["count"] > 0 and _number(draw["y"]),
                "Invalid draw",
            )
            count += draw["count"]
            _require(draw["y"] in (row["enterY"], row["exitY"]), "Unexplained draw position")
    _require(
        last == leg["endY"] and count == leg["drawCount"] and count > 0,
        "Unobserved final position or missing draws",
    )
    counts: Counter[str] = Counter()
    pairs = set()
    first = None
    for stamp, rows in groupby(callbacks[n:], key=lambda row: row["stampMs"]):
        order, pair = _order(list(rows))
        if order == "stationary":
            continue
        if first is None:
            first = stamp
        counts[order] += 1
        if pair:
            pairs.add(pair)
    _require(first is not None, "No moving callback observed")
    # The driver waits for a trusted event before starting the planned observation.
    # Callback stamps can precede JS entry, so never use them as the wheel clock.
    observed = leg["endMs"] - event["observedMs"]
    tail = leg["endMs"] - callbacks[-1]["stampMs"]
    _require(tail >= 0, "Callback after observation window")
    return dict(
        label=label,
        observedAfterWheelMs=observed,
        windowShortfallMs=max(0, plan["durationMs"] - observed),
        lastCallbackToEndMs=tail,
        order="unresolved"
        if "unresolved" in counts
        else next(iter(counts))
        if len(counts) == 1
        else "mixed",
        firstMovingStampMs=first,
        movingTicks=sum(counts.values()),
        orders=dict(counts),
        writerRendererIds=sorted(pairs),
    )


def examine(visit: Row) -> Row:
    _require(
        visit["kind"] == "wheel-callback-order"
        and visit["schemaVersion"] == 1
        and visit["issues"] == []
        and visit["acceptanceEligible"] is False
        and visit["wholeCloneCertified"] is False
        and visit["historyFields"] == FIELDS
        and all(
            isinstance(visit[key], str) and visit[key].strip()
            for key in ("url", "browserVersion", "playwrightVersion")
        )
        and str(UUID(visit["visitId"])) == visit["visitId"]
        and all(re.fullmatch("[a-f0-9]{64}", visit[k]) for k in HASHES),
        "Invalid diagnostic visit",
    )
    plan = visit["plan"]
    _check_plan(plan)
    history = visit["history"]
    positions: dict[int, int] = {}
    previous_stamp = -1.0
    for ix, (stamp, request, callback, parent, queued) in enumerate(history):
        _require(
            _number(stamp)
            and stamp >= previous_stamp
            and _number(queued)
            and type(request) is int
            and request > 0
            and request not in positions
            and type(callback) is int
            and callback > 0
            and (
                parent is None or (type(parent) is int and parent in positions and parent < request)
            ),
            "Invalid callback history",
        )
        previous_stamp = stamp
        positions[request] = ix
    forward, reverse = visit["legs"]
    _require(
        abs(forward["startY"] - plan["startPx"]) <= 1 and forward["endMs"] <= reverse["startMs"],
        "Unreachable start or overlapping legs",
    )
    legs = []
    cursor = 0
    for leg, label in ((forward, "forward"), (reverse, "return")):
        rows = [[row[field] for field in FIELDS] for row in leg["callbacks"]]
        start = positions[rows[0][1]]
        _require(
            start >= cursor and rows == history[start : start + len(rows)],
            "Callback history mismatch",
        )
        cursor = start + len(rows)
        legs.append(_leg(leg, plan, label))
    window_covered = all(leg["windowShortfallMs"] == 0 for leg in legs)
    return dict(
        visitId=visit["visitId"],
        url=visit["url"],
        plan=plan,
        browserVersion=visit["browserVersion"],
        playwrightVersion=visit["playwrightVersion"],
        **{name: visit[name] for name in HASHES},
        legs=legs,
        windowCovered=window_covered,
        unresolved=not window_covered or any("unresolved" in leg["orders"] for leg in legs),
    )


def _clock_summary(visits: list[Row]) -> Row:
    """Give each visit one observation per leg, regardless of its callback rate."""
    directions = {
        label: dict(Counter(visit["legs"][index]["order"] for visit in visits))
        for index, label in enumerate(("forward", "return"))
    }
    unresolved = sum(visit["unresolved"] for visit in visits)
    if unresolved:
        status = "incomplete"
    elif any(len(orders) > 1 or "mixed" in orders for orders in directions.values()):
        status = "mixed"
    elif len(visits) == 1:
        status = "single-visit"
    else:
        status = "consistent"
    return dict(
        status=status,
        visits=len(visits),
        visitIds=[v["visitId"] for v in visits],
        directions=directions,
        unresolvedVisits=unresolved,
    )


def _groups(visits: list[Row]) -> list[Row]:
    """Compare clocks only within a target, plan, instrument and browser version."""
    grouped: dict[str, dict[str, list[Row]]] = {}
    for visit in visits:
        target = {
            key: visit[key] for key in ("url", "browserVersion", "playwrightVersion", *HASHES)
        }
        target["plan"] = {k: v for k, v in visit["plan"].items() if k != "clock"}
        key = json.dumps(target, sort_keys=True, allow_nan=False)
        grouped.setdefault(key, {}).setdefault(visit["plan"]["clock"], []).append(visit)
    result = []
    for key, members in grouped.items():
        clocks = {name: _clock_summary(rows) for name, rows in members.items()}
        comparison = "insufficient"
        if all(clocks.get(k, {}).get("status") == "consistent" for k in ("native", "controlled")):
            agrees = all(
                clocks["native"]["directions"][label].keys()
                == clocks["controlled"]["directions"][label].keys()
                for label in ("forward", "return")
            )
            comparison = "same" if agrees else "different"
        result.append(dict(target=json.loads(key), clocks=clocks, comparison=comparison))
    return result


def summarize(paths: list[Path]) -> Row:
    visits, issues = [], []
    seen = set()
    for path in paths:
        try:
            raw = path.read_bytes()
            data = json.loads(raw)
            json.dumps(data, allow_nan=False)
            visit = examine(data)
            _require(visit["visitId"] not in seen, "Duplicate visit")
            seen.add(visit["visitId"])
            visits.append(dict(source=str(path), sha256=hashlib.sha256(raw).hexdigest(), **visit))
            if not visit["windowCovered"]:
                issues.append(f"{path}: truncated observation after wheel")
            if any(leg["order"] == "unresolved" for leg in visit["legs"]):
                issues.append(f"{path}: unresolved moving ticks")
        except (
            OSError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
            OverflowError,
        ) as exc:
            issues.append(f"{path}: {exc}")
    return dict(
        kind="wheel-callback-diagnostic",
        visits=visits,
        groups=_groups(visits),
        issues=issues,
        acceptanceEligible=False,
        wholeCloneCertified=False,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("visits", nargs="+", type=Path, help="One or more order.json files")
    parser.add_argument("--out", required=True, type=Path, help="New JSON summary file")
    args = parser.parse_args(argv)
    result = summarize(args.visits)
    try:
        with args.out.open("x") as output:
            json.dump(result, output, indent=2, allow_nan=False)
            output.write("\n")
    except OSError as exc:
        parser.error(str(exc))
    print(json.dumps(dict(visits=len(result["visits"]), issues=result["issues"])))
    return 2 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
