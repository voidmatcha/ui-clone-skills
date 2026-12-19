"""Compare WebGL submissions at fixed wheel times and directed scroll positions."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
from pathlib import Path
from typing import Any

from .scene_compare import _number, _rotation

Row = dict[str, Any]
LABELS = ("forward", "return")
METRICS = ("scrollPx", "rotationDegrees", "projectionMax", "drawCount")
CONTRACT = ("plan", "driverSha256", "observerSha256", "playwrightVersion", "browserVersion")


def dispatch_valid(plan: Row, leg: Row) -> bool:
    """The callback witnesses scheduling only. It cannot replace the input clock."""
    mode = plan.get("dispatch", "timer")
    mark = leg.get("dispatchFrame")
    if mode == "timer":
        return mark is None
    return (
        mode == "raf"
        and isinstance(mark, dict)
        and all(_number(mark.get(k)) for k in ("stampMs", "callbackMs"))
        and 0 <= mark["stampMs"] <= mark["callbackMs"]
        and leg["startMs"] <= mark["callbackMs"] <= leg["events"][0]["atMs"]
    )


def _load(path: Path) -> Row:
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Excessive wheel trace")
    raw = path.read_bytes()
    data = json.loads(raw)
    if (
        not isinstance(data, dict)
        or data.get("schemaVersion") != 1
        or data.get("kind") != "wheel-scene"
        or data.get("acceptanceEligible") is not False
        or data.get("wholeCloneCertified") is not False
        or not isinstance(data.get("legs"), list)
        or len(data["legs"]) > 2
        or not all(data.get(k) for k in CONTRACT)
    ):
        raise ValueError("Expected a wheel scene visit")
    plan = data["plan"]
    if (
        any(
            type(plan.get(k)) is not int or not low <= plan[k] <= high
            for k, low, high in (
                ("durationMs", 500, 8000),
                ("startPx", 0, 100000),
                ("delta", 1, 50000),
                ("initialWaitMs", 0, 20000),
            )
        )
        or not isinstance(plan.get("selector"), str)
        or not plan["selector"].strip()
        or not re.fullmatch(
            r"draw(?:Arrays|Elements)(?:Instanced)?:[0-6]:[1-9][0-9]{0,8}", plan.get("group", "")
        )
        or plan.get("viewport") != {"width": 1440, "height": 900, "deviceScaleFactor": 1}
        or plan.get("stream") not in ("png", "off")
        or plan.get("dispatch", "timer") not in ("timer", "raf")
    ):
        raise ValueError("Invalid wheel plan")
    data["sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def _issues(visit: Row, index: int) -> list[str]:
    plan = visit["plan"]
    if index >= len(visit["legs"]):
        return ["Missing leg"]
    leg = visit["legs"][index]
    problems = [*visit["issues"], *leg["issues"]]
    if leg["label"] != LABELS[index] or len(leg["events"]) != 1:
        return [*problems, "Expected one event in the declared direction"]
    event = leg["events"][0]
    if (
        event["trusted"] is not True
        or event["deltaMode"] != 0
        or event["deltaX"] != 0
        or event["deltaY"] != plan["delta"] * (1 if index == 0 else -1)
    ):
        problems.append("Untrusted or different wheel input")
    if not all(
        _number(v)
        for v in (
            event["atMs"],
            event["observedMs"],
            leg["startMs"],
            leg["endMs"],
            leg["startY"],
            leg["endY"],
            event["y"],
        )
    ):
        return [*problems, "Invalid input time or scroll"]
    if not dispatch_valid(plan, leg):
        problems.append("Invalid wheel dispatch clock")
    if (
        not leg["startMs"] <= event["atMs"] <= event["observedMs"] <= leg["endMs"]
        or leg["endMs"] - event["atMs"] < plan["durationMs"]
    ):
        problems.append("Incomplete wheel window")
    if index == 0 and abs(leg["startY"] - plan["startPx"]) > 1:
        problems.append("Incorrect initial position")
    if index and (
        abs(leg["startY"] - visit["legs"][0]["endY"]) > 1
        or leg["startMs"] < visit["legs"][0]["endMs"]
        or leg["origin"] != visit["legs"][0]["origin"]
    ):
        problems.append("Discontinuous input history")
    if leg["hidden"] or leg.get("invalid") or not 1 <= len(leg["frames"]) <= 2400:
        return [*problems, "Missing or excessive draw samples or hidden document"]
    if leg["context"]["kind"] not in ("webgl", "webgl2", "experimental-webgl") or any(
        not _number(leg["canvas"][k]) or leg["canvas"][k] <= 0 for k in ("width", "height")
    ):
        problems.append("Missing WebGL context or canvas size")
    previous = leg["startMs"]
    last_frame = -1
    for row in leg["frames"]:
        if (
            type(row["frame"]) is not int
            or row["frame"] <= last_frame
            or type(row["draws"]) is not int
            or row["draws"] < 1
            or not all(_number(row[k]) for k in ("y", "atMs", "lastMs"))
            or not previous <= row["atMs"] <= row["lastMs"] <= leg["endMs"]
        ):
            return [*problems, "Invalid or unordered draw groups"]
        previous, last_frame = row["lastMs"], row["frame"]
    if sum(r["draws"] for r in leg["frames"]) > leg["drawCount"]:
        problems.append("Inconsistent draw counts")
    # A passive wheel listener can observe the result of native scrolling.
    # Only draws strictly before the browser timestamp prove pre-input drift.
    baseline = [r for r in leg["frames"] if r["lastMs"] < event["atMs"]]
    if not baseline:
        problems.append("Missing pre-input WebGL baseline")
    elif any(abs(r["y"] - leg["startY"]) > 1 for r in baseline):
        problems.append("Motion before input")
    if not any(
        event["atMs"] <= r["atMs"] <= event["atMs"] + plan["durationMs"]
        and (r["y"] - leg["startY"]) * (1 if index == 0 else -1) > 1
        for r in leg["frames"]
    ):
        problems.append("No directed travel observed in the wheel window")
    return problems


def _summary(leg: Row) -> Row:
    event = leg["events"][0]
    previous = 0.0
    onset = None
    for row in leg["frames"]:
        if row["atMs"] < event["atMs"]:
            continue
        if abs(row["y"] - leg["startY"]) > 1:
            onset = [previous, row["atMs"] - event["atMs"]]
            break
        previous = row["atMs"] - event["atMs"]
    return dict(
        startY=leg["startY"],
        endY=leg["endY"],
        travelPx=leg["endY"] - leg["startY"],
        travelAtDeliveryPx=event["y"] - leg["startY"],
        deliveryMs=event["observedMs"] - event["atMs"],
        callbackToEventMs=event["atMs"] - leg["dispatchFrame"]["callbackMs"]
        if leg.get("dispatchFrame")
        else None,
        firstMovedDrawMs=onset,
        sampledFrames=len(leg["frames"]),
        documentHeight=leg["documentHeight"],
        canvasRect=leg["rect"],
        mixedGroups=sum(bool(r["mixed"]) for r in leg["frames"]),
    )


def _select(leg: Row, mode: str, targets: list[int], duration: int) -> list[Row | None]:
    event = leg["events"][0]
    origin = event["observedMs" if mode == "delivery" else "atMs"]
    frames = [r for r in leg["frames"] if origin <= r["atMs"] and r["lastMs"] <= origin + duration]
    selected: list[Row | None] = []
    used = set()
    for t in targets:
        if mode == "position":
            # Only the first crossing can supply a pose. No later settled substitution.
            sign = 1 if leg["label"] == "forward" else -1
            row = next((r for r in frames if sign * (r["y"] - t) >= 0), None)
            if sign * (t - leg["startY"]) <= 0 or not row or abs(row["y"] - t) > 20:
                row = None
        else:
            row = min(frames, key=lambda r: abs(r["atMs"] - origin - t)) if frames else None
            if row and max(abs(row["atMs"] - origin - t), abs(row["lastMs"] - origin - t)) > 25:
                row = None
        if not row or row["frame"] in used:
            selected.append(None)
            continue
        used.add(row["frame"])
        selected.append(dict(row, ms=row["atMs"] - origin, endMs=row["lastMs"] - origin))
    return selected


def _basis(row: Row) -> tuple[float, ...] | None:
    if row.get("mixed") is not False:
        return None
    viewport = row.get("viewport")
    if (
        not isinstance(viewport, list)
        or len(viewport) != 4
        or not all(map(_number, viewport))
        or min(viewport[2:]) <= 0
    ):
        return None
    for k in ("modelView", "projection"):
        if not isinstance(row.get(k), list) or len(row[k]) != 16 or not all(map(_number, row[k])):
            return None
    return _rotation(tuple(row["modelView"]))


def _measure(a: Row | None, b: Row | None, position: bool) -> Row:
    if not a or not b:
        return dict(issue="Missing sample")
    span = max(a["endMs"], b["endMs"]) - min(a["ms"], b["ms"])
    if not position and span > 25:
        return dict(issue="Pair spans more than 25 ms")
    if position and abs(a["y"] - b["y"]) > 20:
        return dict(issue="Different scroll positions")
    metrics: Row = dict(
        scrollPx=abs(b["y"] - a["y"]), timeSpanMs=span, drawCount=abs(a["draws"] - b["draws"])
    )
    left, right = _basis(a), _basis(b)
    if not left or not right or a["viewport"] != b["viewport"]:
        return dict(**metrics, issue="Inconsistent matrix group or viewport")
    cosine = (sum(x * y for x, y in zip(left, right)) - 1) / 2
    return dict(
        **metrics,
        rotationDegrees=math.degrees(math.acos(min(1, max(-1, cosine)))),
        projectionMax=max(abs(x - y) for x, y in zip(a["projection"], b["projection"])),
    )


def _averages(rows: list[Row]) -> Row:
    return dict(
        measured=len(rows),
        **{k: statistics.fmean(r[k] for r in rows) if rows else None for k in METRICS},
    )


def compare_wheel(
    reference: Path,
    implementation: Path,
    repeat: Path,
    *,
    baseline: Path | None = None,
    positions: tuple[int, ...] = (),
) -> Row:
    visits = {
        "reference": _load(reference),
        "implementation": _load(implementation),
        "repeat": _load(repeat),
    }
    pairs = [("reference", "implementation"), ("reference", "repeat"), ("repeat", "implementation")]
    if baseline:
        visits["baseline"] = _load(baseline)
        pairs.extend([("reference", "baseline"), ("repeat", "baseline")])
    if (
        len(positions) > 500
        or list(positions) != sorted(set(positions))
        or any(type(y) is not int or not 0 <= y <= 100000 for y in positions)
    ):
        raise ValueError("Use up to 500 increasing scroll positions")
    plan = visits["reference"]["plan"]
    duration = plan["durationMs"]
    views = {
        "event": list(range(0, duration + 1, 50)),
        "shifted": list(range(25, duration + 1, 50)),
        "delivery": list(range(0, duration + 1, 50)),
    }
    if positions:
        views["position"] = list(positions)
    issues = {
        name: [k + " differs from reference" for k in CONTRACT if v[k] != visits["reference"][k]]
        for name, v in visits.items()
    }
    legs = []
    for idx, label in enumerate(LABELS):
        active = {}
        summaries: Row = {}
        for name, v in visits.items():
            issues[name].extend(_issues(v, idx))
            summaries[name] = dict(issues=list(issues[name]))
            if not issues[name]:
                active[name] = v["legs"][idx]
                summaries[name].update(_summary(active[name]))
        reports: Row = {}
        for mode, grid in views.items():
            targets = grid[::-1] if mode == "position" and idx else grid
            frames = {k: _select(v, mode, targets, duration) for k, v in active.items()}
            rows: list[Row] = []
            for i, target in enumerate(targets):
                picks = {k: frames[k][i] if k in frames else None for k in visits}
                comparisons = {}
                for left, right in pairs:
                    pair = left + ":" + right
                    a, b = picks[left], picks[right]
                    metric = _measure(a, b, mode == "position")
                    if a and b:
                        lhs, rhs = active[left], active[right]
                        if (
                            any(
                                lhs["canvas"][key] != rhs["canvas"][key]
                                for key in ("width", "height")
                            )
                            or lhs["context"]["kind"] != rhs["context"]["kind"]
                        ):
                            metric = dict(issue="Different canvas or context")
                    comparisons[pair] = metric
                samples = {
                    k: None
                    if not v
                    else {key: v[key] for key in ("frame", "y", "ms", "endMs", "draws")}
                    for k, v in picks.items()
                }
                rows.append(dict(target=target, samples=samples, comparisons=comparisons))
            common = [r for r in rows if all("issue" not in m for m in r["comparisons"].values())]
            reports[mode] = dict(
                requested=len(rows),
                shared=len(common),
                samples=rows,
                pairs={
                    k: _averages(
                        [r["comparisons"][k] for r in rows if "issue" not in r["comparisons"][k]]
                    )
                    for k in rows[0]["comparisons"]
                },
                sharedMeans={
                    k: _averages([r["comparisons"][k] for r in common])
                    for k in rows[0]["comparisons"]
                },
            )
        legs.append(dict(label=label, observations=summaries, views=reports))
    return dict(
        schemaVersion=1,
        scope="Wheel-driven WebGL submissions",
        acceptanceEligible=False,
        wholeCloneCertified=False,
        plan=plan,
        legs=legs,
        sources={k: {f: v[f] for f in (*CONTRACT, "sha256")} for k, v in visits.items()},
        limitations=[
            "An observed draw is not a displayed frame. Model-view rotation includes the object and camera.",
            "The event clock includes input delivery latency. Shifted and listener clocks are separate diagnostics.",
            "Position samples use the first directed crossing within 20 CSS px. Missing slots stay empty.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("reference", "implementation", "repeat"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--positions", default="")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        positions = tuple(map(int, args.positions.split(","))) if args.positions else ()
        report = compare_wheel(
            args.reference,
            args.implementation,
            args.repeat,
            baseline=args.baseline,
            positions=positions,
        )
        encoded = json.dumps(report, allow_nan=False, indent=2)
        with args.out.open("x", encoding="utf-8") as f:
            f.write(encoded + "\n")
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        OverflowError,
        AttributeError,
        IndexError,
    ) as exc:
        parser.error(str(exc))
    counts = [leg["views"]["event"]["shared"] for leg in report["legs"]]
    print("Shared wheel points by leg", counts)
    return 0 if all(counts) else 2


if __name__ == "__main__":
    raise SystemExit(main())
