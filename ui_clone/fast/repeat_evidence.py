"""Validate repeat observations independently of their pixel similarity."""

from __future__ import annotations

import math
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from ui_clone.fast.motion_pixels import _read
from ui_clone.fast.repeat_frames import KEYS, measure_slot
from ui_clone.fast.repeat_trace import compare_traces

Record = dict[str, Any]
TIME_TOLERANCE_MS = 50
DTW_BAND_MS = 200
EVENTS = {"press": "pointerdown", "release": "pointerup", "click": "click", "wheel": "wheel"}


def _finite(n: Any) -> bool:
    return type(n) in (int, float) and math.isfinite(n)


def _point(s: Record) -> bool:
    return (
        _finite(s.get("ms"))
        and s["ms"] >= 0
        and _finite(s.get("value"))
        and isinstance(s.get("state"), str)
    )


def _wheel_matches(event: Record, action: Record) -> bool:
    # Older vertical-only recorders omitted deltaX. Horizontal receipts need both axes.
    dx = event.get("deltaX", None if "deltaX" in action else 0)
    dy, mode = event.get("deltaY"), event.get("deltaMode")
    return (
        all(_finite(n) for n in (dx, dy, mode))
        and mode == 0
        and dx == action.get("deltaX", 0)
        and dy == action.get("deltaY", 0)
    )


def _validate_input(row: Record, action: Record, state_required: bool) -> list[str]:
    issues = list(row.get("issues", []))
    events = row.get("events", [])
    if len(events) != 1:
        return [*issues, "Expected exactly one input receipt"]
    event = events[0]
    if (
        event.get("trusted") is not True
        or event.get("type") != EVENTS[action["type"]]
        or not _finite(event.get("at"))
        or event["at"] < 0
        or any(event.get(k) != action[k] for k in ("x", "y"))
        or (action["type"] == "wheel" and not _wheel_matches(event, action))
    ):
        issues.append("Input receipt differs from plan or is untrusted")
    samples = row.get("samples", [])
    final = row.get("final", {})
    if (
        len(samples) < 2
        or not all(_point(s) for s in [*samples, final])
        or samples[0]["ms"] != 0
        or any(a["ms"] >= b["ms"] for a, b in zip(samples, samples[1:]))
        or final["ms"] < max(action["durationMs"], samples[-1]["ms"])
    ):
        issues.append("Missing or malformed observations")
    elif state_required and not all(s["state"] for s in [*samples, final]):
        issues.append("Missing discrete state")
    elif action["type"] == "wheel" and action["metric"] in ("scrollTop", "scrollLeft", "scrollY"):
        before = row.get("preInput")
        baseline = samples[0]["value"]
        if before is None and action["metric"] == "scrollLeft":
            return [*issues, "Missing pre-input horizontal scroll observation"]
        if before is not None:
            if not (
                isinstance(before, dict) and _finite(before.get("value"))
                and _finite(before.get("at")) and _finite(event.get("at"))
                and 0 <= before["at"] <= event["at"]
            ):
                return [*issues, "Malformed pre-input scroll observation"]
            baseline = before["value"]
        if not any(
            sample["value"] != baseline for sample in samples if sample["ms"] <= action["durationMs"]
        ):
            issues.append("No scroll displacement observed during wheel input")
    return issues


def _trace_action(action: Record, runs: Record) -> Record:
    issues: list[str] = []
    receipts: Record = {}
    valid = {}
    for key in KEYS:
        visit = runs[key]["trace"]
        row = visit["actions"].get(action["id"], {})
        errors = visit["issues"] + row.get("inputIssues", ["Missing input"])
        if errors:
            issues.extend(f"{key}: {error}" for error in errors)
            receipts[key] = {"issues": errors}
        else:
            valid[key] = row["samples"]
            before = row.get("preInput")
            if isinstance(before, dict) and before.get("value") != valid[key][0]["value"]:
                issues.append(f"{key}: scroll changed before wheel delivery, onset unresolved")
    pairs = []
    timing_counts: dict[str, Counter[str]] = {k: Counter() for k in ("reference", "candidate", "cross")}
    for a, b in combinations(KEYS, 2):
        group = "cross" if a[0] != b[0] else "reference" if a[0] == "r" else "candidate"
        pair: Record = dict(left=a, right=b, group=group)
        if a in valid and b in valid:
            pair.update(
                compare_traces(
                    valid[a], valid[b], duration_ms=action["durationMs"], window_ms=DTW_BAND_MS
                )
            )
            for key, timing in ((a, pair["timing"]["a"]), (b, pair["timing"]["b"])):
                bracket = timing["firstChangeBracketMs"]
                receipts[key] = dict(
                    onsetMs=bracket[1] if bracket else None,
                    lastChangeMs=timing["lastObservedChangeMs"],
                    maxGapMs=timing["maxFrameGapMs"],
                    startState=timing["stateSequence"][0],
                    endState=timing["stateSequence"][-1],
                    heldMs=runs[key]["trace"]["actions"][action["id"]].get("heldMs"),
                    preInput=runs[key]["trace"]["actions"][action["id"]].get("preInput"),
                    initialValue=valid[key][0]["value"],
                    lastValue=valid[key][-1]["value"],
                    **timing,
                )
            issues.extend(pair["issues"])
        else:
            pair["issues"] = ["Missing valid input trace"]
        pairs.append(pair)
        status = pair["state"]["transitionTiming"]["status"] if "state" in pair else "incomplete"
        timing_counts[group][status] += 1
    return dict(
        id=action["id"],
        stateTiming={k: dict(counts) for k, counts in timing_counts.items()},
        metric=action["metric"],
        issues=list(dict.fromkeys(issues)),
        status="incomplete" if issues else "observed",
        runs=receipts,
        pairs=pairs,
    )


def _stable(
    out: Path, options: Record, key: str, tag: str, first: Record, second: Record
) -> list[str]:
    points = [obj.get(k, {}) for obj in (first, second) for k in ("before", "after")]
    if not all(_point(p) for p in points):
        return ["Missing stability observations"]
    a, b, c, d = points
    if not (a["ms"] <= b["ms"] <= c["ms"] <= d["ms"] and c["ms"] - b["ms"] >= 120):
        return ["Missing independent stability interval"]
    if len({(p["state"], p["value"]) for p in points}) != 1:
        return ["State or metric changed across stability captures"]
    pixels = []
    for i, shot in zip(("a", "b"), (first, second)):
        expected = f"{key}/{tag}-{i}.png"
        path = (out / expected).resolve()
        if shot.get("file") != expected or not path.is_relative_to(out.resolve()):
            return ["Invalid stability file"]
        try:
            image, digest = _read(path, options["width"], options["height"])
        except (OSError, ValueError):
            return ["Unreadable stability image"]
        if digest != shot.get("sha256"):
            return ["Stability image hash mismatch"]
        pixels.append(image)
    if not np.array_equal(pixels[0], pixels[1]):
        return ["Pixels changed across stability captures"]
    return []


def _phase(row: Record, shot: Record, mark: Record, duration: int) -> list[str]:
    samples = row["samples"]
    value = mark["value"]
    up = mark["direction"] == "up"
    first = next(
        (i for i, p in enumerate(samples) if (p["value"] >= value if up else p["value"] <= value)),
        -1,
    )
    if first <= 0 or first != shot.get("crossing"):
        return ["Missing first directed crossing"]
    points = [samples[first], shot["before"], shot["after"]]
    if not (points[0]["ms"] <= points[1]["ms"] <= points[2]["ms"] <= duration):
        return ["Phase was captured outside the action"]
    points.extend(s for s in samples[first + 1 :] if s["ms"] <= shot["after"]["ms"])
    if any(
        abs(p["value"] - value) > mark["tolerance"] or p["state"] != points[0]["state"]
        for p in points
    ):
        return ["Missed phase or drifted across exposure"]
    return []


def _frame(
    out: Path,
    options: Record,
    visit: Record,
    key: str,
    kind: str,
    action: Record,
    index: int,
    target: Any,
) -> Record:
    issues = list(visit["issues"])
    row = visit
    name = "b"
    tag = "initial"
    if action:
        row = visit["actions"].get(action["id"], {})
        issues.extend(row.get("inputIssues", ["Missing action"]))
        name = "stable-b" if kind == "static" else f"{kind}-{index}"
        tag = action["id"] + "-stable"
    elif kind == "controlled":
        name = str(index)
    shots = row.get("shots", {})
    shot = shots.get(name, {})
    expected = tag + "-b" if kind == "static" else (action.get("id", "controlled") + "-" + name)
    frame: Record = dict(issues=issues, eligible=False)
    if shot.get("file") != f"{key}/{expected}.png":
        issues.append("Missing planned screenshot")
        return frame
    frame.update(file=shot["file"], sha256=shot.get("sha256"))
    a, b = shot.get("before", {}), shot.get("after", {})
    if kind == "controlled":
        config = options["plan"]["controlled"]
        duration, delay, local = (a.get(k) for k in ("activeDurationMs", "delayMs", "localTimeMs"))
        if (
            a != b
            or any(a.get(k) != config[k] for k in ("name", "selector", "kind"))
            or a.get("fraction") != target
            or a.get("scope") != "controlled-target"
            or not all(_finite(v) for v in (duration, delay, local))
            or duration <= 0
            or abs(local - (delay + duration * target)) > 0.001
        ):
            issues.append("Unverified controlled pose")
        else:
            frame.update(
                state=f"{config['name']} @ {target:g}",
                localTimeMs=local,
                activeDurationMs=duration,
                delayMs=delay,
            )
    elif not _point(a) or not _point(b) or a["ms"] > b["ms"]:
        issues.append("Invalid capture interval")
    else:
        frame.update(window=[a["ms"], b["ms"]], state=a["state"], values=[a["value"], b["value"]])
        if a["state"] != b["state"] or (options["plan"].get("stateSelector") and not a["state"]):
            issues.append("Discrete state changed or unavailable during capture")
        if kind == "static":
            issues.extend(
                _stable(out, options, key, tag, shots.get("stable-a" if action else "a", {}), shot)
            )
            if action and a["ms"] < action["durationMs"]:
                issues.append("Stability measured before the action ended")
        elif kind == "time" and (
            max(abs(p["ms"] - target) for p in (a, b)) > TIME_TOLERANCE_MS
            or b["ms"] > action["durationMs"]
        ):
            issues.append("Exposure exceeds the declared time window")
        elif kind == "phase" and not issues:
            issues.extend(_phase(row, shot, target, action["durationMs"]))
    frame["eligible"] = not issues
    return frame


def _slot(
    out: Path, options: Record, runs: Record, kind: str, action: Record, index: int, target: Any
) -> Record:
    group = kind if kind in ("phase", "controlled") else "visual"
    frames = {k: _frame(out, options, runs[k][group], k, kind, action, index, target) for k in KEYS}
    return measure_frames(out, options, frames, kind, action, target)


def measure_frames(
    out: Path, options: Record, frames: Record, kind: str, action: Record, target: Any
) -> Record:
    problems: dict[tuple[str, str], list[str]] = {}
    for a, b in combinations(KEYS, 2):
        left, right = frames[a], frames[b]
        if not left["eligible"] or not right["eligible"]:
            continue
        pair = []
        if left["state"] != right["state"]:
            pair.append("Discrete states differ")
        if kind == "time" and max(left["window"][0], right["window"][0]) > min(
            left["window"][1], right["window"][1]
        ):
            pair.append(
                "Observation windows do not intersect"
                if "ms" in left
                else "Exposure windows do not intersect"
            )
        if kind == "static" and left["values"] != right["values"]:
            pair.append("Settled metrics differ")
        if pair:
            problems[a, b] = pair
    measurement = measure_slot(
        out,
        frames,
        width=options["width"],
        height=options["height"],
        keys=list(KEYS),
        pair_issues=problems,
    )
    for key, receipt in measurement["frames"].items():
        frame = frames[key]
        frame["eligible"] = receipt["eligible"]
        frame["issues"] = receipt["issues"]
        if not receipt["available"]:
            frame.pop("file", None)
    label = action.get("id", "initial")
    if kind == "phase":
        label += f" · {action['metric']} {target['direction']} {target['value']:g} ± {target['tolerance']:g}"
    elif kind == "time":
        label += f" · {target} ms"
    elif kind == "controlled":
        label = f"{options['plan']['controlled']['name']} · {target:.1%}"
    return dict(id=label, kind=kind, target=target, frames=frames, measurement=measurement)


def analyze(capture: Record, out: Path) -> Record:
    options = capture["options"]
    plan = options["plan"]
    runs = capture["runs"]
    groups = ["trace", "visual"]
    if any(a["phases"] for a in plan["actions"]):
        groups.append("phase")
    if "controlled" in plan:
        groups.append("controlled")
    issues: list[str] = []
    for key in KEYS:
        visits = runs.setdefault(key, {})
        for group in groups:
            visit = visits.setdefault(group, dict(issues=["Missing visit"], actions={}))
            if visit.get("url") != capture["reference" if key[0] == "r" else "candidate"]:
                visit["issues"].append("Visit URL differs from plan")
            issues.extend(f"{key} {group}: {problem}" for problem in visit["issues"])
            if group == "controlled":
                continue
            prior_invalid = False
            last_at = None
            for action in plan["actions"]:
                row = visit["actions"].setdefault(action["id"], {})
                errors = _validate_input(row, action, bool(plan.get("stateSelector")))
                if not errors:
                    at = row["events"][0]["at"]
                    if last_at is not None and at <= last_at:
                        errors.append("Input timestamps out of order")
                    if action["type"] == "release" and last_at is not None:
                        row["heldMs"] = at - last_at
                    last_at = at
                if prior_invalid:
                    errors.append("Unverified earlier input")
                row["inputIssues"] = errors
                if errors:
                    issues.append(f"{key} {group} {action['id']}: " + ", ".join(errors))
                    prior_invalid = True
    actions = [_trace_action(a, runs) for a in plan["actions"]]
    slots = [_slot(out, options, runs, "static", {}, 0, None)]
    for action in plan["actions"]:
        for kind, field in (("time", "timesMs"), ("phase", "phases")):
            for i, target in enumerate(action[field]):
                slots.append(_slot(out, options, runs, kind, action, i, target))
        if action["settled"]:
            slots.append(_slot(out, options, runs, "static", action, 0, None))
    for i, fraction in enumerate(plan.get("controlled", {}).get("fractions", [])):
        slots.append(_slot(out, options, runs, "controlled", {}, i, fraction))
    for a in actions:
        if a["issues"]:
            issues.append(f"{a['id']}: incomplete trace comparison")
    incomplete = sum(slot["measurement"]["status"] != "measured" for slot in slots)
    if incomplete:
        issues.append(f"{incomplete}/{len(slots)} screenshot groups have unresolved observations")
    return dict(
        status="incomplete" if issues else "observed",
        issues=issues,
        actions=actions,
        slots=slots,
        timeToleranceMs=TIME_TOLERANCE_MS,
        dtwWindowMs=DTW_BAND_MS,
    )
