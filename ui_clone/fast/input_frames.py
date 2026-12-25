"""Compare a predeclared clock sequence without fitting or shifting input time."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from ui_clone.fast.motion_pixels import compare_triplet

Record = dict[str, Any]
SIDES = ("a", "b", "c")
FIELDS = ("top", "left", "width", "height", "opacity")


def schedule(duration_ms: int, step_ms: int) -> list[int]:
    """Include input zero, the requested duration and the complete tail."""
    if type(duration_ms) is not int or not 16 <= duration_ms <= 10000:
        raise ValueError("durationMs must be an integer in 16..10000")
    if type(step_ms) is not int or not 8 <= step_ms <= 100:
        raise ValueError("stepMs must be an integer in 8..100")
    end = duration_ms + 2 * step_ms
    return sorted(set(range(0, end + 1, step_ms)) | {duration_ms, end})


def _value(frame: Record, key: str) -> float:
    if key == "top":
        return float(frame["top"] + frame["y"])
    if key == "opacity":
        return float(frame.get("effectiveOpacity", frame["opacity"]))
    return float(frame[key])


def _identity_transform(value: str) -> bool:
    """Recognize CSS identity matrices while retaining the original receipt."""
    if value == "none":
        return True
    match = re.fullmatch(r"(matrix|matrix3d)\(([^()]*)\)", value)
    if not match:
        return False
    try:
        values = [float(part) for part in match[2].split(",")]
    except ValueError:
        return False
    identity = (
        [1, 0, 0, 1, 0, 0] if match[1] == "matrix"
        else [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    )
    return values == identity


def _pose_changed(a: Record, b: Record) -> bool:
    return (
        any(_value(a, key) != _value(b, key) for key in FIELDS)
        or a["transform"] != b["transform"]
        and not (_identity_transform(a["transform"]) and _identity_transform(b["transform"]))
    )


def _changed(a: Record, b: Record) -> bool:
    return _pose_changed(a, b) or any(
        a.get(key) != b.get(key) for key in ("backgroundColor", "textSha256")
    )


def _shown(frame: Record) -> bool:
    return not frame.get("preReveal") and _value(frame, "opacity") > 0


def _visible_change(a: Record, b: Record) -> bool:
    if _shown(a) != _shown(b):
        return True
    return _shown(a) and _changed(a, b)


def _receipt(frame: Record, side: str, i: int, ms: int, options: Record) -> None:
    if frame.get("file") != f"clock-{side}-{i}.png":
        raise ValueError(f"{side} screenshot filename differs from the schedule")
    if any(
        type(frame.get(key)) not in (int, float) or frame[key] != ms
        for key in ("ms", "requestedMs", "endMs")
    ):
        raise ValueError(f"{side} shutter differs from the declared input time")
    after = frame.get("after")
    if not isinstance(after, dict) or after.get("ms") != ms:
        raise ValueError(f"{side} lacks a stationary shutter receipt")
    for sample in (frame, after):
        if any(
            type(sample.get(k)) not in (int, float) or not math.isfinite(sample[k])
            for k in (*FIELDS, "y")
        ):
            raise ValueError(f"{side} has invalid geometry or opacity")
        if (
            not 0 <= sample["opacity"] <= 1
            or not 0 <= _value(sample, "opacity") <= 1
            or not isinstance(sample.get("transform"), str)
        ):
            raise ValueError(f"{side} has invalid transform or opacity")
        if (
            sample.get("assetsReady") is not True
            or sample.get("fontStatus", sample.get("fonts")) != "loaded"
            or (
                sample.get("visible", sample.get("displayed")) is not True
                and not (sample.get("preReveal") is True and sample.get("layoutAvailable") is True)
            )
            or sample["width"] <= 0
            or sample["height"] <= 0
            or sample["left"] >= options["width"]
            or sample["top"] >= options["height"]
            or sample["left"] + sample["width"] <= 0
            or sample["top"] + sample["height"] <= 0
        ):
            raise ValueError(f"{side} subject is unavailable or offscreen")
        if sample.get("animations", 0) or sample.get("autonomousObserved"):
            raise ValueError(f"{side} has independently advancing animations")
    if _changed(frame, after) or any(
        frame.get(key) != after.get(key)
        for key in (
            "y",
            "opacity",
            "effectiveOpacity",
            "translation",
            "visible",
            "preReveal",
            "layoutAvailable",
            "displayed",
            "assetsReady",
            "fontStatus",
            "fonts",
            "animations",
        )
    ):
        raise ValueError(f"{side} moved across the shutter")
    if frame["y"] != options["endPx"]:
        raise ValueError(f"{side} has not reached the requested input position")


def _css_receipt(arm: Record, side: str, enabled: bool) -> int:
    """Reconcile cumulative CSS ownership with both sides of every shutter."""
    receipt = arm.get("cssControl")
    options = arm.get("options", {})
    if not isinstance(options, dict) or (
        "options" in arm and options.get("controlCss", False) is not enabled
    ):
        raise ValueError(f"{side} CSS control differs from the plan")
    legacy = not enabled and "cssControl" not in arm
    if legacy:
        records = []
    elif (
        not isinstance(receipt, dict)
        or receipt.get("enabled") is not enabled
        or receipt.get("issues") != []
        or not isinstance(receipt.get("records"), list)
        or (not enabled and receipt["records"])
    ):
        raise ValueError(f"{side} missing or inconsistent CSS control receipt")
    else:
        records = receipt["records"]

    starts: list[float] = []
    for index, item in enumerate(records, 1):
        if (
            not isinstance(item, dict)
            or type(item.get("id")) is not int
            or item["id"] != index
            or type(item.get("held")) is not bool
            or not isinstance(item.get("timing"), dict)
            or any(
                type(item.get(key)) not in (int, float) or not math.isfinite(item[key])
                for key in (
                    "startMs",
                    "rate",
                    "initialCurrentTime",
                    "lastRequestedTime",
                    "lastReadBackTime",
                )
            )
            or item["rate"] <= 0
            or item["initialCurrentTime"] < 0
            or (starts and item["startMs"] < starts[-1])
            or not math.isclose(
                item["lastRequestedTime"], item["lastReadBackTime"], rel_tol=0, abs_tol=1e-6
            )
        ):
            raise ValueError(f"{side} invalid CSS animation clock at record {index}")
        starts.append(item["startMs"])

    # A finished effect stays in the ledger. An effect can start after a
    # shutter at the same paused timestamp. Only strict bounds disprove it.
    previous = 0
    for frame in arm["frames"]:
        count = frame.get("controlledAnimations", 0 if legacy else None)
        after = frame["after"].get("controlledAnimations", 0 if legacy else None)
        if (
            type(count) is not int
            or type(after) is not int
            or count != after
            or not previous <= count <= len(starts)
            or (count and starts[count - 1] > frame["ms"])
            or (count < len(starts) and starts[count] < frame["ms"])
        ):
            raise ValueError(f"{side} inconsistent CSS ownership at {frame['ms']} ms")
        previous = count
    if previous != len(starts):
        raise ValueError(f"{side} CSS control receipt differs from the final shutter")
    return previous


def _timing(arms: Record) -> Record:
    onsets: Record = {}
    brackets: Record = {}
    moving: Record = {}
    for side in SIDES:
        frames = arms[side]["frames"]
        index = next((i for i, f in enumerate(frames) if _visible_change(frames[0], f)), None)
        onsets[side] = None if index is None else frames[index]["ms"]
        brackets[side] = None if index is None else [frames[index - 1]["ms"], frames[index]["ms"]]
        moving[side] = index is not None
    peaks: Record = {}
    for key in FIELDS:
        peaks[key] = {}
        for first, second in (("a", "b"), ("a", "c"), ("b", "c")):
            differences = [
                abs(_value(a, key) - _value(b, key))
                for a, b in zip(arms[first]["frames"], arms[second]["frames"])
            ]
            index = max(range(len(differences)), key=differences.__getitem__)
            peaks[key][first + second] = {
                "max": differences[index],
                "ms": arms[first]["frames"][index]["ms"],
            }
    return {
        "method": "first-observed-change",
        "onsetMs": onsets,
        "bracketMs": brackets,
        "motionObserved": moving,
        "deltaMs": None
        if onsets["a"] is None or onsets["c"] is None
        else onsets["c"] - onsets["a"],
        "referenceSpreadMs": None
        if onsets["a"] is None or onsets["b"] is None
        else abs(onsets["a"] - onsets["b"]),
        "peaks": peaks,
    }


def compare_frames(out: Path, arms: Record, options: Record) -> Record:
    """Retain every requested point and every RGB difference in an input-locked sequence."""
    times = schedule(options["durationMs"], options.get("stepMs", 16))
    result: Record = {
        "status": "unmeasurable",
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "wholeCloneCertified": False,
        "issues": [],
        "requested": len(times),
        "measured": 0,
        "exact": 0,
        "referenceExact": 0,
        "active": {"requested": 0, "measured": 0, "exact": 0},
        "rows": [],
    }
    issues = result["issues"]
    for side in SIDES:
        arm = arms.get(side, {})
        if arm.get("status") != "observed" or arm.get("issues"):
            issues.append(f"{side} unavailable recording {arm.get('issues', [])}")
        if "setupMs" in options:
            setup = arm.get("setup")
            expected = [options.get("startPx")]
            if "viaPx" in options:
                expected.append(options["viaPx"])
            if (
                not isinstance(setup, list)
                or len(setup) != len(expected)
                or any(
                    not isinstance(row, dict)
                    or row.get("y") != y
                    or row.get("advancedMs") != options["setupMs"]
                    for row, y in zip(setup, expected)
                )
            ):
                issues.append(f"{side} setup position or dwell differs from plan")
        if len(arm.get("frames", [])) != len(times):
            issues.append(f"{side} incomplete frame schedule")
        if not arm.get("identity") or arm["identity"] != arms.get("a", {}).get("identity"):
            issues.append(f"{side} target identity differs")
    if not arms.get("a", {}).get("url") or arms.get("a", {}).get("url") != arms.get("b", {}).get(
        "url"
    ):
        issues.append("Reference URL differs between visits")
    if issues:
        result["rows"] = [
            {"ms": ms, "reason": "Unavailable or incompatible recording"} for ms in times
        ]
        return result
    try:
        for side in SIDES:
            for i, ms in enumerate(times):
                _receipt(arms[side]["frames"][i], side, i, ms, options)
            frames = arms[side]["frames"]
            if any(f.get("preReveal") for f in frames):
                shown = [f for f in frames if f.get("visible") and _value(f, "opacity") > 0]
                if (
                    not shown
                    or shown[-1] is not frames[-1]
                    or sum(_changed(f, frames[0]) and _changed(f, frames[-1]) for f in shown) < 2
                ):
                    raise ValueError(f"{side} hidden subject never demonstrated a visible reveal")
        controlled = options.get("controlCss", False)
        if type(controlled) is not bool:
            raise ValueError("Invalid CSS control setting")
        counts = {side: _css_receipt(arms[side], side, controlled) for side in SIDES}
        if controlled:
            result["controlledAnimations"] = counts
        timing = result["timing"] = _timing(arms)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        issues.append(str(exc))
        result["rows"] = [{"ms": ms, "reason": str(exc)} for ms in times]
        return result
    for side, moving in timing["motionObserved"].items():
        if not moving:
            issues.append(f"{side} target has no observed motion")
    proven_difference = any(
        timing["peaks"][k]["ab"]["max"] == 0 and timing["peaks"][k]["ac"]["max"] > 0 for k in FIELDS
    )
    regions: dict[str, set[str]] = {side: set() for side in SIDES}
    distinct: dict[str, set[str]] = {side: set() for side in SIDES}
    for i, ms in enumerate(times):
        observations = {side: arms[side]["frames"][i] for side in SIDES}
        active = any(
            _shown(f)
            and _visible_change(arms[k]["frames"][0], f)
            and _visible_change(arms[k]["frames"][-1], f)
            for k, f in observations.items()
        )
        row: Record = {
            "ms": ms,
            "phase": "active" if active else "endpoint",
            "observations": observations,
            "files": {k: f["file"] for k, f in observations.items()},
        }
        result["rows"].append(row)
        result["active"]["requested"] += int(active)
        try:
            paths = {k: out / f["file"] for k, f in observations.items()}
            frames = list(observations.values())
            crop = (
                max(0, math.floor(min(f["left"] for f in frames))),
                max(0, math.floor(min(f["top"] for f in frames))),
                min(options["width"], math.ceil(max(f["left"] + f["width"] for f in frames))),
                min(options["height"], math.ceil(max(f["top"] + f["height"] for f in frames))),
            )
            if all(_shown(f) for f in frames):
                try:
                    row["comparison"] = compare_triplet(
                        paths, options["width"], options["height"], crop
                    )
                except (ValueError, OSError) as exc:
                    row["cropReason"] = str(exc)
            else:
                row["cropReason"] = "Subject invisible in at least one arm"
            if "comparison" not in row:
                row["comparison"] = compare_triplet(paths, options["width"], options["height"])
            comp = row["comparison"]
            for k in SIDES:
                distinct[k].add(comp["rgbSha256"][k])
                if comp["crop"]:
                    regions[k].add(comp["crop"]["rgbSha256"][k])
            result["measured"] += 1
            result["exact"] += int(comp["exact"])
            result["referenceExact"] += int(comp["pairs"]["ab"]["ae"] == 0)
            if active:
                result["active"]["measured"] += 1
                result["active"]["exact"] += int(comp["exact"])
            if comp["pairs"]["ab"]["ae"]:
                issues.append(f"{ms} ms reference pixels vary")
            elif not comp["exact"]:
                proven_difference = True
        except (ValueError, OSError) as exc:
            row["reason"] = str(exc)
            issues.append(f"{ms} ms {exc}")
    if not result["active"]["requested"]:
        issues.append("No intermediate target poses")
    for side in SIDES:
        frames = arms[side]["frames"]
        if (
            timing["motionObserved"][side]
            and not any(_pose_changed(frames[0], frame) for frame in frames)
            and len(regions[side]) < 2
        ):
            issues.append(f"{side} text or paint changed without distinct subject pixels")
            timing["motionObserved"][side] = False
        if len(distinct[side]) < 2:
            issues.append(f"{side} no distinct rendered images")
    if (
        any(not moving for moving in timing["motionObserved"].values())
        or not result["active"]["requested"]
    ):
        result["active"]["measured"] = result["active"]["exact"] = 0
    if proven_difference:
        result["status"] = "different"
    elif not issues and result["measured"] == result["requested"]:
        result["status"] = "observed"
    return result
