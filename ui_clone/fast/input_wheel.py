"""Compare native wheel trajectories on the recorded input timebase."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from typing import Any

import numpy as np

Record = dict[str, Any]
ARMS = "abc"
FIELDS = ("scroll", "top", "opacity", "left", "width", "height")
LIMITS = {"scroll": 1.0, "top": 1.0, "opacity": 0.02, "left": 1.0, "width": 1.0, "height": 1.0}
RESPONSE_ISSUES = (
    "Wheel final position differs",
    "Wheel input produced no observed scroll",
    "A requested wheel direction produced no observed scroll",
)


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _value(frame: Record, key: str) -> float:
    if key == "scroll":
        return float(frame["y"])
    if key == "top":
        return float(frame["top"] + frame["y"])
    if key == "opacity":
        return float(frame.get("effectiveOpacity", frame["opacity"]))
    return float(frame[key])


def _input(rows: Any) -> list[Record]:
    if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
        raise ValueError("Expected a bounded wheel input sequence")
    result = []
    for i, row in enumerate(rows):
        if (
            not isinstance(row, dict)
            or not _number(row.get("ms"))
            or not _number(row.get("deltaY"))
            or not row["deltaY"]
            or not 0 <= row["ms"] <= 60000
            or abs(row["deltaY"]) > 1000000
            or (i and row["ms"] <= rows[i - 1]["ms"])
        ):
            raise ValueError(f"Invalid wheel input timestamps or deltas at index {i}")
        result.append({"ms": row["ms"], "deltaY": row["deltaY"]})
    if result[0]["ms"] != 0:
        raise ValueError("First wheel input must be at zero")
    return result


def _receipt_history(arm: Record, counts: Record) -> tuple[list[Record], list[Record], list[Record]]:
    """Retain independent counts even if the first invalid receipt stops scoring."""
    events = [e for e in arm.get("events", []) if e.get("type") == "wheel"]
    sent = arm.get("deliveries")
    plan, recorded = arm.get("plannedInputs"), arm.get("inputs")
    counts.update(
        requested=len(plan) if isinstance(plan, list) else None,
        dispatched=len(sent) if isinstance(sent, list) else None,
        received=len(events),
    )
    planned = _input(plan)
    if len(events) != len(planned) or (
        "deliveries" in arm and counts["dispatched"] != len(planned)
    ):
        raise ValueError(
            f"wheel counts differ (requested {len(planned)}, dispatched {counts['dispatched']}, "
            f"received {len(events)})"
        )
    actual = _input(recorded)
    if len(planned) != len(actual) or any(
        a["deltaY"] != b["deltaY"] for a, b in zip(planned, actual)
    ):
        raise ValueError("wheel receipt sequence differs")
    if any(
        e.get("trusted") is not True
        or e.get("deltaMode") != 0
        or e.get("ms") != row["ms"]
        or e.get("deltaY") != row["deltaY"]
        for e, row in zip(events, actual, strict=True)
    ):
        raise ValueError("missing or inconsistent trusted wheel receipts")
    # Historical recordings may lack dispatch logs. New summaries require
    # the raw history and cannot supply missing or contradictory evidence.
    if "deliveries" in arm or "receiptMatch" in arm:
        if _input(sent) != planned:
            raise ValueError("wheel dispatch history differs from plan")
    if "receiptMatch" in arm:
        summary = arm["receiptMatch"]
        if (
            not isinstance(summary, dict)
            or summary.get("paired") is not True
            or summary.get("issues") != []
            or any(type(summary.get(k)) is not int or summary[k] != n for k, n in counts.items())
        ):
            raise ValueError("wheel receipt summary contradicts raw evidence")
    return planned, actual, events


def _validate(arms: Record, options: Record, delivery: Record) -> list[str]:
    if set(arms) != set(ARMS):
        raise ValueError("Three wheel recordings are required")
    reference: list[Record] = []
    if not arms["a"].get("identity"):
        raise ValueError("Missing wheel subject identity")
    response = []
    drift = []
    for side in ARMS:
        arm = arms[side]
        if arm.get("diagnosticOnly") is not True or arm.get("driver") != "native-wheel":
            raise ValueError(f"{side} invalid wheel recording")
        if arm.get("identity") != arms["a"]["identity"]:
            raise ValueError(f"{side} wheel subject identity differs")
        delivery[side] = {}
        try:
            planned, actual, wheels = _receipt_history(arm, delivery[side])
        except ValueError as exc:
            raise ValueError(f"{side} {exc}") from exc
        if side == "a":
            reference = actual
        elif planned != reference:
            raise ValueError(f"{side} did not replay the actual reference inputs")
        error = max(abs(a["ms"] - b["ms"]) for a, b in zip(planned, actual))
        delivery[side] = {"maxErrorMs": error, "inputs": len(actual)}
        if len(wheels) == 1 and isinstance(arm.get("eventClockSamples"), list):
            delivery[side]["eventProgress"] = event_wheel_progress(
                arm["eventClockSamples"],
                wheels,
                delta=planned[0]["deltaY"],
                duration_ms=options["durationMs"],
                scroll_events=arm.get("scrollEvents"),
            )
        if _number(arm.get("frameIntervalMs")):
            delivery[side]["frameIntervalMs"] = arm["frameIntervalMs"]
        if all(_number(e.get("eventMs")) for e in wheels):
            delivery[side]["maxEventQueueMs"] = max(e["ms"] - e["eventMs"] for e in wheels)
        if error > 34:
            drift.append(f"{side} wheel delivery differs from plan by {error:.3f} ms")
        issues = arm.get("issues", [])
        if not isinstance(issues, list) or any(not isinstance(i, str) for i in issues):
            raise ValueError(f"{side} invalid wheel issue receipt")
        for issue in issues:
            if side == "c" and issue.startswith(RESPONSE_ISSUES):
                response.append(issue)
            else:
                raise ValueError(f"{side} {issue}")
        if arm.get("status") not in ("observed", "unmeasurable") or (
            arm.get("status") != "observed" and not issues
        ):
            raise ValueError(f"{side} missing wheel observation")
        samples = arm.get("samples")
        if not isinstance(samples, list) or len(samples) < 4 or samples[0].get("ms") != 0:
            raise ValueError(f"{side} insufficient wheel samples")
        for sample in samples:
            if any(
                not _number(sample.get(k))
                for k in ("ms", "y", "top", "left", "width", "height", "opacity")
            ):
                raise ValueError(f"{side} invalid wheel sample values")
            if not _number(sample.get("effectiveOpacity", sample["opacity"])):
                raise ValueError(f"{side} invalid effective opacity")
        if any(not 0 <= b["ms"] - a["ms"] <= 100 for a, b in zip(samples, samples[1:])):
            raise ValueError(f"{side} wheel frame gap exceeds 100 ms or timestamps regress")
        if samples[-1]["ms"] < actual[-1]["ms"] + options["durationMs"]:
            raise ValueError(f"{side} wheel recording ends before the response window")
        if samples[0]["y"] != options["startPx"]:
            raise ValueError(f"{side} wheel starting position differs")
        scrolled = any(abs(f["y"] - samples[0]["y"]) > 1 for f in samples)
        end_error = abs(samples[-1]["y"] - options["endPx"])
        if not scrolled or end_error > max(8, (options["endPx"] - options["startPx"]) * 0.03):
            if side != "c":
                raise ValueError(f"{side} reference wheel scroll response is missing or incomplete")
            response.append("Candidate wheel scroll response is missing or incomplete")
        if any(samples[-1][key] <= 0 for key in ("width", "height")):
            raise ValueError(f"{side} subject has no visible geometry")
        if any(
            samples[-1].get(k) != v
            for k, v in (("displayed", True), ("assetsReady", True), ("fontStatus", "loaded"))
        ):
            raise ValueError(f"{side} subject assets or geometry unavailable")
    if drift:
        raise ValueError(", ".join(drift))
    return response


def _leg(samples: list[Record], start: float, end: float) -> Record:
    before = next((f for f in reversed(samples) if f["ms"] <= start), samples[0])
    frames = [f for f in samples if start < f["ms"] <= end]
    change = next(
        (
            f
            for f in frames
            if any(
                abs(_value(f, k) - _value(before, k)) > (0.001 if k == "opacity" else 0.05)
                for k in FIELDS
                if k != "scroll"
            )
        ),
        None,
    )
    return {
        "onsetMs": change["ms"] - start if change else None,
        "scrollDeltaPx": (frames[-1]["y"] - before["y"]) if frames else 0,
        "motionObserved": change is not None,
    }


def _opacity_lag(arm: Record, start: float, end: float, forward: bool, boundary: float) -> Record:
    """Bound opacity onset against a predeclared crossing on the unmodified event clock."""
    result: Record = {"boundaryMs": None, "opacityLagMs": None}
    samples = arm["samples"]
    before = next((s for s in reversed(samples) if s["ms"] <= start), None)
    if before is None or (before["y"] > boundary) == forward:
        return result
    crossing = next(
        (
            e["ms"]
            for e in arm["events"]
            if e.get("type") == "scroll"
            and _number(e.get("ms"))
            and start <= e["ms"] < end
            and _number(e.get("y"))
            and (e["y"] > boundary) == forward
        ),
        None,
    )
    if crossing is None:
        return result
    result["boundaryMs"] = crossing
    previous = before
    for sample in samples:
        if not start < sample["ms"] < end:
            continue
        if abs(_value(sample, "opacity") - _value(before, "opacity")) > 0.001:
            # Keep a negative lower bound when the crossing falls between frames.
            if sample["ms"] >= crossing and sample["ms"] - previous["ms"] <= 34:
                result["opacityLagMs"] = [previous["ms"] - crossing, sample["ms"] - crossing]
            break
        previous = sample
    return result


def scroll_progress(
    samples: list[Record], start: float, end: float, *, forward: bool
) -> Record:
    """Bracket scroll travel on the input clock, independently of subject motion."""
    out: Record = {"travelPx": None, "t50Ms": None, "t90Ms": None, "reason": None}
    initial = next((row for row in reversed(samples) if row["ms"] <= start), None)
    rows = [row for row in samples if start < row["ms"] <= end]
    if initial is None or len(rows) < 2 or start - initial["ms"] > 34 or end - rows[-1]["ms"] > 34:
        return {**out, "reason": "missing-boundary"}
    travel = rows[-1]["y"] - initial["y"]
    out["travelPx"] = travel
    if abs(travel) <= 1:
        return {**out, "reason": "no-window-travel"}
    if (travel > 0) != forward:
        return {**out, "reason": "opposite-direction"}
    points = [initial, *rows]
    if any(b["ms"] <= a["ms"] or b["ms"] - a["ms"] > 34 for a, b in zip(points, rows)):
        return {**out, "reason": "sample-gap"}
    direction = 1 if forward else -1
    if any((b["y"] - a["y"]) * direction < 0 for a, b in zip(points, rows)):
        return {**out, "reason": "non-monotone"}
    tail = [p["y"] for p in points if p["ms"] >= end - 100]
    if end - start < 100 or len(tail) < 2 or max(tail) - min(tail) > 1:
        return {**out, "reason": "unsettled"}
    for name, fraction in (("t50Ms", 0.5), ("t90Ms", 0.9)):
        for a, b in zip(points, rows):
            if (b["y"] - initial["y"]) * direction >= fraction * abs(travel):
                if a["ms"] < start:
                    return {**out, "t50Ms": None, "t90Ms": None, "reason": "ambiguous-start"}
                out[name] = [a["ms"] - start, b["ms"] - start]
                break
    return out



def wheel_observation_diagnostics(
    samples: list[Record], event: Record, *, duration_ms: float,
    scroll_events: list[Record] | None = None,
) -> Record:
    """Describe observation holes without filling them or qualifying timing."""
    out: Record = {"diagnosticOnly": True, "acceptanceEligible": False, "gaps": []}
    start, delivery = event["eventMs"], event["ms"]
    out["deliveryMs"] = delivery - start
    end = start + duration_ms
    baseline = next((p for p in reversed(samples) if p["ms"] <= start), None)
    rows = [p for p in samples if start < p["ms"] <= end]
    out["firstRafAfterInputMs"] = rows[0]["ms"] - start if rows else None
    out["firstRafAfterDeliveryMs"] = next(
        (p["ms"] - delivery for p in rows if p["ms"] >= delivery), None
    )
    travel = rows[-1]["y"] - baseline["y"] if rows and baseline else 0
    for a, b in zip(samples, samples[1:]):
        if b["ms"] - a["ms"] <= 34 or b["ms"] < start - 100 or a["ms"] > end:
            continue
        lo, hi = a["ms"] - start, b["ms"] - start
        thresholds = []
        if baseline and travel:
            left = (a["y"] - baseline["y"]) / travel
            right = (b["y"] - baseline["y"]) / travel
            thresholds = [name for name, value in (("t50Ms", .5), ("t90Ms", .9)) if left < value <= right]
        out["gaps"].append({
            "intervalMs": [lo, hi], "durationMs": hi - lo,
            "location": "before-input" if hi < 0 else "input-straddling" if lo <= 0 <= hi else "first-100ms" if lo < 100 else "later-response",
            "containsDelivery": a["ms"] <= delivery <= b["ms"],
            "observedThresholdCrossings": thresholds,
        })
    observed = scroll_events if isinstance(scroll_events, list) else []
    valid = (scroll_events is None or isinstance(scroll_events, list)) and all(
        isinstance(e, dict) and _number(e.get("ms")) and _number(e.get("eventMs"))
        and _number(e.get("y")) and _number(e.get("windowY"))
        and isinstance(e.get("owner"), dict) and e["owner"].get("kind") in {"document", "element"}
        for e in observed
    )
    out["scrollEvents"] = {"status": "observed" if valid and observed else "absent" if valid else "invalid", "count": len(observed)}
    if valid:
        after = [e for e in observed if start <= e["ms"] <= end]
        out["scrollEvents"].update(
            firstAfterInputMs=after[0]["ms"] - start if after else None,
            firstEventTimestampMs=after[0]["eventMs"] - start if after else None,
            maxDispatchDelayMs=max((e["ms"] - e["eventMs"] for e in after), default=None),
            ownerKinds=sorted({e["owner"]["kind"] for e in after}),
        )
    return out


def event_wheel_progress(
    samples: list[Record], events: list[Record], *, delta: float, duration_ms: float,
    scroll_events: list[Record] | None = None,
) -> Record:
    """Bound one isolated wheel response on the event clock, including preroll.

    Do not splice a synthetic zero-time frame into these samples. On compositor
    scroll the first frame after dispatch can already be past both thresholds.
    """
    out: Record = {
        "acceptanceEligible": False,
        "clock": "event.timeStamp",
        "reason": None,
        "travelPx": None,
        "t50Ms": None,
        "t90Ms": None,
        "censored": {},
    }
    if (
        len(events) != 1
        or not isinstance(events[0], dict)
        or events[0].get("trusted") is not True
        or not _number(events[0].get("deltaMode"))
        or events[0]["deltaMode"] != 0
        or not _number(delta)
        or not delta
        or not _number(events[0].get("deltaY"))
        or events[0]["deltaY"] != delta
        or not _number(events[0].get("eventMs"))
        or not _number(events[0].get("ms"))
        or not _number(duration_ms)
        or not 100 <= duration_ms <= 60000
    ):
        return {**out, "reason": "invalid-receipt"}
    start = events[0]["eventMs"]
    end = start + duration_ms
    out["deliveryMs"] = events[0]["ms"] - start
    if not start <= events[0]["ms"] <= end:
        return {**out, "reason": "clock-order"}
    if (
        len(samples) > 5000
        or any(
            not isinstance(p, dict) or not _number(p.get("ms")) or not _number(p.get("y"))
            for p in samples
        )
        or any(a["ms"] >= b["ms"] for a, b in zip(samples, samples[1:]))
    ):
        return {**out, "reason": "invalid-samples"}
    out["observationDiagnostics"] = wheel_observation_diagnostics(
        samples, events[0], duration_ms=duration_ms, scroll_events=scroll_events
    )
    before = [p for p in samples if p["ms"] <= start]
    anchor = next((i for i in reversed(range(len(before))) if before[i]["ms"] <= start - 80), None)
    if anchor is None or any(
        b["ms"] - a["ms"] > 34 for a, b in zip(before[anchor:], before[anchor + 1 :])
    ):
        return {**out, "reason": "missing-preroll"}
    warm = [p["y"] for p in before[anchor:]]
    if max(warm) - min(warm) > 1:
        return {**out, "reason": "moving-baseline"}
    out["originPx"] = warm[-1]
    out.update(scroll_progress(samples, start, end, forward=delta > 0))
    if out["reason"] == "ambiguous-start":
        first = next(p for p in samples if p["ms"] > start)
        fraction = (first["y"] - warm[-1]) / out["travelPx"]
        for name, threshold in (("t50Ms", 0.5), ("t90Ms", 0.9)):
            if fraction >= threshold:
                out["censored"][name] = [before[-1]["ms"] - start, first["ms"] - start]
        # A later 90% crossing may still have two post-input observations.
        if "t90Ms" not in out["censored"]:
            rows = [p for p in samples if start < p["ms"] <= end]
            for a, b in zip(rows, rows[1:]):
                if (b["y"] - warm[-1]) / out["travelPx"] >= 0.9:
                    out["t90Ms"] = [a["ms"] - start, b["ms"] - start]
                    break
    return out


def _leg_receipts(
    arm: Record, index: int, next_index: int, checkpoint: float, boundary: float | None
) -> Record:
    """Separate actual input delivery from subsequent samples, without moving the score grid."""
    inputs = arm["inputs"]
    start = inputs[index]["ms"]
    end = inputs[next_index]["ms"] if next_index < len(inputs) else arm["samples"][-1]["ms"]
    next_scroll = next(
        (
            e["ms"] - start
            for e in arm["events"]
            if e.get("type") == "scroll" and _number(e.get("ms")) and start <= e["ms"] < end
        ),
        None,
    )
    point = next(
        (
            s
            for s in arm["samples"]
            if start <= s["ms"] < end and checkpoint <= s["ms"] <= checkpoint + 34
        ),
        None,
    )
    receipts: Record = {
        "scrollProgress": scroll_progress(arm["samples"], start, end, forward=inputs[index]["deltaY"] > 0),
        "inputMs": start,
        "nextScrollMs": next_scroll,
        "firstSubjectChangeMs": _leg(arm["samples"], start, end)["onsetMs"],
        "checkpoint": None
        if point is None
        else {
            "ms": point["ms"],
            "y": point["y"],
            "opacity": _value(point, "opacity"),
        },
    }
    if boundary is not None:
        receipts.update(_opacity_lag(arm, start, end, inputs[index]["deltaY"] > 0, boundary))
    return receipts


def _peak_evidence(arm: Record, ms: float, value: float) -> Record:
    """Show the observations behind one grid value, without attributing causality."""
    samples = arm["samples"]
    times = [sample["ms"] for sample in samples]
    left, right = bisect_left(times, ms), bisect_right(times, ms)
    if left == right:
        kind = "interpolated"
        indices = [left - 1, right]
    elif right - left == 1:
        kind = "sample" if left else "baseline"
        indices = [left]
    else:
        kind = "duplicate-time"
        indices = [left, right - 1]

    def surrounding(events: list[Record], key: str) -> Record:
        before = after = None
        for event in events:
            if not _number(event.get("ms")) or not _number(event.get(key)):
                continue
            receipt = {"ms": event["ms"], key: event[key]}
            if event["ms"] <= ms:
                before = receipt
            else:
                after = receipt
                break
        return dict(before=before, after=after)

    scroll = arm.get("scrollEvents")
    document = [
        event for event in (scroll if isinstance(scroll, list) else [])
        if isinstance(event, dict)
        and event.get("trusted") is True
        and isinstance(event.get("owner"), dict)
        and event["owner"].get("kind") == "document"
    ]
    return dict(
        kind=kind,
        gridPx=value,
        samples=[dict(ms=times[i], y=samples[i]["y"]) for i in indices],
        wheel=surrounding(arm["inputs"], "deltaY"),
        scroll=surrounding(document, "windowY"),
        scrollEventsTruncated=arm.get("scrollEventsTruncated") is True,
    )


def _reference_scroll(arms: Record, peak: Record) -> Record:
    """Explain an A/B peak from raw ordered changes without retiming either visit."""
    changes: dict[str, list[Record]] = {}
    for side in "ab":
        samples = arms[side]["samples"]
        changes[side] = [
            dict(fromPx=a["y"], toPx=b["y"], windowMs=[a["ms"], b["ms"]])
            for a, b in zip(samples, samples[1:])
            if a["y"] != b["y"]
        ]
    report: Record = dict(
        diagnosticOnly=True,
        acceptanceEligible=False,
        changes={s: len(rows) for s, rows in changes.items()},
        peak=peak,
    )
    a, b = changes["a"], changes["b"]
    for i in range(max(len(a), len(b))):
        first = a[i] if i < len(a) else None
        repeat = b[i] if i < len(b) else None
        if not first or not repeat or first["toPx"] != repeat["toPx"]:
            return dict(
                report,
                status="different-positions",
                firstMismatch=dict(index=i, a=first, b=repeat),
                nextAction="Check the first differing scroll step against trusted wheel and scroll events. Do not infer an input was dropped.",
            )

    # A change is only bracketed between observations (previous, current].
    # Touching windows do not share an instant. No interpolation or phase fit.
    status = "overlapping-windows"
    widest = -1.0
    for i, (first, repeat) in enumerate(zip(a, b, strict=True)):
        left, right = first["windowMs"], repeat["windowMs"]
        if not all(0 < end - start <= 34 for start, end in (left, right)):
            return dict(
                report,
                status="sample-gap",
                firstMismatch=dict(index=i, a=first, b=repeat),
                nextAction="Collect a denser reference trace. A scroll step has a missing or coarse time bracket.",
            )
        if max(left[0], right[0]) >= min(left[1], right[1]):
            status = "separate-windows"
            report.setdefault("firstMismatch", dict(index=i, a=first, b=repeat))
        offset = abs(left[1] - right[1])
        if offset > widest:
            widest = offset
            report.update(maxStepOffsetMs=offset, maxOffsetWindowsMs=dict(a=left, b=right))
    advice = (
        "Compare input receipts and scroll timing at the separated step before tuning the target."
        if status == "separate-windows"
        else "The same scroll steps have overlapping observation windows. Inspect sampling cadence and subject motion separately."
    )
    return dict(report, status=status, nextAction=advice)


def compare_wheel(arms: Record, options: Record) -> Record:
    """Observe wheel differences without shifting or fitting candidate time."""
    result: Record = {
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "status": "unmeasurable",
        "issues": [],
        "onsetMs": {k: None for k in ARMS},
        "peakScrollDeltaPx": None,
        "peakTopDeltaPx": None,
        "coverage": {},
        "legs": [],
        "referenceJitter": {},
        "delivery": {},
        "peaks": {},
        "trajectoryDifferences": [],
    }
    try:
        if type(options.get("durationMs")) is not int or not 100 <= options["durationMs"] <= 10000:
            raise ValueError("Invalid wheel duration")
        response = _validate(arms, options, result["delivery"])
        boundary = options.get("wheelBoundaryPx")
        if boundary is not None and (
            not _number(boundary) or not options["startPx"] < boundary < options["endPx"]
        ):
            raise ValueError("Invalid wheel crossing boundary")
        result["issues"].extend(response)
        horizon = min(arms[k]["samples"][-1]["ms"] for k in ARMS)
        grid = sorted({f["ms"] for k in ARMS for f in arms[k]["samples"] if f["ms"] <= horizon})
        different = bool(response)
        jitter = False
        scroll_peak: Record = {}
        for key in FIELDS:
            values = {
                k: np.interp(
                    grid,
                    [f["ms"] for f in arms[k]["samples"]],
                    [_value(f, key) for f in arms[k]["samples"]],
                )
                for k in ARMS
            }
            peaks: Record = {}
            for a, b in (("a", "b"), ("a", "c"), ("b", "c")):
                errors = np.abs(values[a] - values[b])
                idx = int(errors.argmax())
                peaks[a + b] = {"max": float(errors[idx]), "ms": grid[idx]}
                if key == "scroll" and a + b == "ab" and errors[idx] > LIMITS[key]:
                    scroll_peak = dict(peaks["ab"])
                    for side in "ab":
                        scroll_peak[side] = _peak_evidence(
                            arms[side], grid[idx], float(values[side][idx])
                        )
            result["peaks"][key] = peaks
            result["referenceJitter"][key] = peaks["ab"]["max"]
            jitter |= peaks["ab"]["max"] > LIMITS[key]
            if min(peaks["ac"]["max"], peaks["bc"]["max"]) > peaks["ab"]["max"] + LIMITS[key]:
                result["trajectoryDifferences"].append(key)
                different = True
        result["peakScrollDeltaPx"] = result["peaks"]["scroll"]["ac"]["max"]
        result["peakTopDeltaPx"] = result["peaks"]["top"]["ac"]["max"]
        inputs = arms["a"]["inputs"]
        changes = [
            i
            for i, e in enumerate(inputs)
            if not i or math.copysign(1, e["deltaY"]) != math.copysign(1, inputs[i - 1]["deltaY"])
        ]
        for i, index in enumerate(changes):
            input_row = inputs[index]
            next_index = changes[i + 1] if i + 1 < len(changes) else len(inputs)
            start = input_row["ms"]
            end = inputs[next_index]["ms"] if next_index < len(inputs) else horizon
            name = "entry" if i == 0 else "reverse" if input_row["deltaY"] < 0 else "reentry"
            leg: Record = {"name": name, "inputMs": start, "endMs": end, "arms": {}}
            checkpoint = inputs[next_index - 1]["ms"] + options["durationMs"]
            leg["checkpointMs"] = checkpoint
            leg["receipts"] = {
                k: _leg_receipts(arms[k], index, next_index, checkpoint, boundary) for k in ARMS
            }
            for k in ARMS:
                leg["arms"][k] = _leg(arms[k]["samples"], start, end)
            onsets = [leg["arms"][k]["onsetMs"] for k in ARMS]
            leg["onsetMs"] = dict(zip(ARMS, onsets))
            if i == 0:
                result["onsetMs"] = leg["onsetMs"]
            if onsets[0] is not None and onsets[1] is not None:
                spread = abs(onsets[0] - onsets[1])
                leg["referenceSpreadMs"] = spread
                if onsets[2] is None:
                    leg["status"] = "missing-response"
                    different = True
                else:
                    delta = onsets[2] - onsets[0]
                    leg["deltaMs"] = delta
                    leg["status"] = "different" if abs(delta) > spread + 16 else "observed"
                    different |= leg["status"] == "different"
                jitter |= spread > 34
            elif onsets[0] is None and onsets[1] is None:
                leg["status"] = "unexpected-response" if onsets[2] is not None else "no-motion"
                different |= onsets[2] is not None
            else:
                leg["status"] = "unstable-reference"
                jitter = True
            result["legs"].append(leg)
        result["coverage"] = {
            "entry": bool(changes),
            "reverse": any(
                leg["name"] == "reverse" and all(leg["arms"][k]["scrollDeltaPx"] < -1 for k in "ab")
                for leg in result["legs"]
            ),
            "reentry": any(
                leg["name"] == "reentry" and all(leg["arms"][k]["scrollDeltaPx"] > 1 for k in "ab")
                for leg in result["legs"]
            ),
            "pause": any(b["ms"] - a["ms"] >= 150 for a, b in zip(inputs, inputs[1:])),
        }
        missing = [k for k, v in result["coverage"].items() if not v]
        if missing:
            result["issues"].append("Missing wheel gesture coverage " + ", ".join(missing))
        if result["referenceJitter"]["scroll"] > LIMITS["scroll"]:
            result["referenceScroll"] = _reference_scroll(arms, scroll_peak)
        if jitter:
            result["issues"].append("Reference wheel trajectories or response timing vary")
        if result["legs"][0]["status"] == "no-motion":
            result["issues"].append("No reference subject motion was observed")
        # A/B drift can create a spurious peak even for a third visit to the
        # same page. Keep the raw differences and never certify such a replay.
        missing_response = response or any(
            leg["status"] == "missing-response" for leg in result["legs"]
        )
        if missing_response or (different and not jitter):
            result["status"] = "different"
        elif not result["issues"]:
            result["status"] = "observed"
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        result["issues"].append(str(exc))
        result["reason"] = "delivery-or-recording"
    return result
