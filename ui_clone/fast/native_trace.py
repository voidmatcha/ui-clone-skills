"""Compare native input traces, even when virtual scrolling leaves scrollY stationary.

A and B are independent visits to the source. C is the implementation. No result
from this supplemental probe can satisfy a QA or motion obligation.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from bisect import bisect_left, bisect_right
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import urlsplit

import numpy as np
from PIL import Image

from .motion_pixels import compare_triplet
from .native_scroll import analyze_scroll, pre_input_frame, scroll_sequence

CAPTURE = Path(__file__).resolve().parents[2] / "scripts/verify/capture-native-trace.mjs"
SIDES = "abc"
PAIRS = ("ab", "ac", "bc")
FIELDS = ("top", "left", "width", "height", "opacity", "scroll")
MAX_GAP_MS = 100  # Same sampling ceiling as input-wheel. Never fill long gaps.
Row = dict[str, Any]


def _samples(step: Row, duration: int, field: str) -> tuple[np.ndarray, np.ndarray]:
    onset = step["events"][0]["t"]
    before = pre_input_frame(step)
    frames = [frame for frame in step["frames"] if frame["t"] > onset]
    if frames and frames[0]["t"] - before["t"] > MAX_GAP_MS:
        raise ValueError("frame gap over 100 ms across input")
    times = np.asarray([0, *(frame["t"] - onset for frame in frames)], dtype=float)
    values = np.asarray([before[field], *(f[field] for f in frames)], dtype=float)
    if not np.isfinite(times).all() or not np.isfinite(values).all() or times[-1] < duration:
        raise ValueError("incomplete sample window")
    stop = int(np.searchsorted(times, duration)) + 1
    if np.any(np.diff(times[:stop]) <= 0) or np.max(np.diff(times[:stop])) > MAX_GAP_MS:
        raise ValueError("non-monotonic samples or frame gap over 100 ms")
    return times[:stop], values[:stop]


def _grid(duration: int) -> np.ndarray:
    return np.append(np.arange(0, duration, 20), duration)


def _curve(step: Row, duration: int, field: str) -> tuple[np.ndarray, np.ndarray]:
    grid = _grid(duration)
    return grid, np.interp(grid, *_samples(step, duration, field))


def _between_grid(
    steps: dict[str, Row],
    samples: dict[str, tuple[np.ndarray, np.ndarray]],
    grid: np.ndarray,
    grid_max: float,
) -> Row | None:
    """Look for simultaneous differences at frame times omitted by the regular grid."""
    times = np.unique(np.concatenate([grid, *(samples[s][0] for s in SIDES)]))
    times = times[times <= grid[-1]]
    values = {s: np.interp(times, *samples[s]) for s in SIDES}
    a, b, c = (values[s] for s in SIDES)
    gap = np.minimum(np.abs(a - c), np.abs(b - c))
    index = int(np.argmax(gap))
    if gap[index] <= grid_max:
        return None
    at = float(times[index])
    evidence: Row = {}
    for side in SIDES:
        clock, raw = samples[side]
        right = int(np.searchsorted(clock, at))
        left = right if clock[right] == at else right - 1
        evidence[side] = {
            "value": float(values[side][index]),
            "bracketMs": [float(clock[left]), float(clock[right])],
            "bracketValues": [float(raw[left]), float(raw[right])],
        }
        if left == 0:
            step = steps[side]
            evidence[side]["beforeMs"] = pre_input_frame(step)["t"] - step["events"][0]["t"]
    # Different frame cadence can make identical jumps look far apart.
    # Compare the observed endpoints before suggesting a repair.
    source = evidence["a"]["bracketValues"] + evidence["b"]["bracketValues"]
    candidate = evidence["c"]["bracketValues"]
    return {
        "atMs": at,
        "samples": evidence,
        "bracketGap": max(0.0, min(candidate) - max(source), min(source) - max(candidate)),
        "gridMax": grid_max,
        "repeatMax": float(np.max(np.abs(a - b))),
        "bothCandidateErrorsAtLeast": float(gap[index]),
    }


def _timing(grid: np.ndarray, curve: np.ndarray) -> Row:
    displacement = curve - curve[0]
    distance = float(displacement[-1])
    # An out-and-back or stationary sample has no meaningful endpoint fraction.
    result: Row = {
        "from": float(curve[0]),
        "to": float(curve[-1]),
        "delta": distance,
        "peakPerSecond": float(np.max(np.abs(np.diff(curve) / np.diff(grid))) * 1000),
    }
    if abs(distance) > 1e-6:
        progress = displacement / distance
        result["firstCrossingMs"] = {
            str(level): int(grid[np.flatnonzero(progress >= level / 100)[0]])
            for level in (10, 50, 90)
        }
        result["progressAtQuarters"] = np.interp(
            grid[-1] * np.array([0.25, 0.5, 0.75]), grid, progress
        ).tolist()
    return result


def trajectories(steps: dict[str, Row], duration: int) -> Row:
    """Compare positions at equal time since trusted delivery. Never phase-shift to improve a score."""
    fields: Row = {}
    grid = _grid(duration)
    for field in FIELDS:
        samples = {s: _samples(steps[s], duration, field) for s in SIDES}
        curves = {s: np.interp(grid, *samples[s]) for s in SIDES}
        pairs: Row = {}
        grid_max = 0.0
        for pair in PAIRS:
            x, y = pair[0], pair[1]
            error = np.abs(curves[x] - curves[y])
            if y == "c":
                grid_max = max(grid_max, float(error.max()))
            worst = int(np.argmax(error[1:-1])) + 1
            pairs[x + y] = {
                "startError": float(error[0]),
                "endError": float(error[-1]),
                "worstInteriorError": float(error[worst]),
                "worstInteriorMs": int(grid[worst]),
                "maxSpeedErrorPerSecond": float(
                    np.max(np.abs(np.diff(curves[x] - curves[y]) / np.diff(grid))) * 1000
                ),
            }
        fields[field] = {"pairs": pairs, "timing": {s: _timing(grid, curves[s]) for s in SIDES}}
        if peak := _between_grid(steps, samples, grid, grid_max):
            fields[field]["betweenGrid"] = peak
    return fields


def _sampling_gap(sequences: dict[str, list[Row]], clocks: dict[str, list[float]],
                  left: str, right: str) -> Row | None:
    """Could one unsampled interval account for the entire order mismatch?"""
    full, sparse = sorted((left, right), key=lambda side: -len(sequences[side]))
    runs, other = sequences[full], sequences[sparse]
    excess = len(runs) - len(other)
    if not excess:
        return None
    times = clocks[sparse]
    intervals = [b - a for a, b in zip(times, times[1:], strict=False) if b > a]
    if len(intervals) < 3:
        return None
    cadence = median(intervals)
    starts = [run["ms"] for run in other]
    values = [run["value"] for run in runs]
    expected = [run["value"] for run in other]
    # Try every possible omission. In A B A, hiding B merges both A runs.
    for first in range(1, len(other) + 1):
        if values[first - 1] != expected[first - 1]:
            break
        for merge in (0, 1):
            stop = first + excess - merge
            if stop <= first or stop >= len(runs) or values[stop:] != expected[first - merge:]:
                continue
            start, end = runs[first]["ms"], runs[stop]["ms"]
            if start >= end:
                continue
            last = clocks[full][bisect_left(clocks[full], end) - 1]
            index = bisect_left(times, start)
            if not 0 < index < len(times) or times[index] <= last:
                continue
            # A gap after the sparse visit already advanced cannot explain a missing state.
            lo, hi = times[index - 1], times[index]
            # A flash sampled on one visit between two normal frames of another
            # visit is still an observed difference, even on offset clocks.
            if (hi - lo > 1.5 * cadence and bisect_right(starts, lo) == first
                    and bisect_right(starts, hi) == first + 1 - merge):
                return {"side": sparse, "fromMs": lo, "toMs": hi}
    return None


def _sequences(steps: dict[str, Row], selectors: list[str], duration: int) -> list[Row]:
    """Compress discrete DOM states on the validated input clock, without interpolation."""
    result: list[Row] = []
    for index, selector in enumerate(selectors):
        sequences: dict[str, list[Row]] = {}
        clocks: dict[str, list[float]] = {}
        for side, step in steps.items():
            onset = step["events"][0]["t"]
            count = step["events"][0].get("framesBefore")
            samples = [pre_input_frame(step)]
            for i, frame in enumerate(step["frames"]):
                delivered = frame["t"] == onset and type(count) is int and 0 <= count <= i
                if delivered or onset < frame["t"] <= onset + duration:
                    samples.append(frame)
            clocks[side] = [max(0, frame["t"] - onset) for frame in samples]
            changes: list[Row] = []
            for frame in samples:
                values = frame.get("signals")
                if not isinstance(values, list) or len(values) != len(selectors):
                    raise ValueError(f"{side}: missing observation sample")
                value = values[index]
                if not isinstance(value, dict) or not value or not all(isinstance(v, str) for v in value.values()):
                    raise ValueError(f"{side}: unavailable, ambiguous or oversized observation for {selector}")
                if not changes or changes[-1]["value"] != value:
                    changes.append({"ms": max(0, frame["t"] - onset), "value": value})
            sequences[side] = changes
        a, b, c = ([entry["value"] for entry in sequences[side]] for side in SIDES)
        gap = None
        if a != b:
            order = "reference-varies"
            gap = _sampling_gap(sequences, clocks, "a", "b")
        elif a != c:
            order = "different"
            gap = (_sampling_gap(sequences, clocks, "a", "c")
                   and _sampling_gap(sequences, clocks, "b", "c"))
        else:
            order = "unchanged" if len(a) == 1 else "same-order"
        comparison = {"selector": selector, "order": order, "sequences": sequences}
        if gap:
            comparison.update(order="unresolved-sampling", samplingGap=gap)
        result.append(comparison)
    return result


def _validate_step(plan: Row, index: int, rows: dict[str, Row]) -> list[str]:
    issues: list[str] = []
    intervals = []
    for side in SIDES:
        row = rows[side]
        step = row["steps"][index]
        issues.extend(f"{side}: {reason}" for reason in step["problems"])
        if len(step["events"]) != 1 or not step["events"][0]["trusted"]:
            issues.append(f"{side}: missing, repeated or untrusted event")
            continue
        event = step["events"][0]
        if not 0 <= event["t"] - pre_input_frame(step)["t"] <= MAX_GAP_MS:
            issues.append(f"{side}: no recent pre-input sample")
        if plan["hover"]:
            point = row["initial"]["point"] if index == 0 else plan["pointer"]
            if index == 0 and point != (plan.get("hoverPoint") or rows["a"]["initial"]["point"]):
                issues.append(f"{side}: hover point differs from the source gesture")
            if event["type"] != "pointermove" or event["hit"] != (index == 0):
                issues.append(f"{side}: hover entry or exit not delivered to intended target")
        else:
            point = plan["pointer"]
            if (
                event["type"] != "wheel"
                or event["mode"] != 0
                or event["delta"] != plan["wheel"][index]
            ):
                issues.append(f"{side}: wheel delivery differs")
            if plan.get("wheelTarget") and event.get("hit") is not True:
                issues.append(f"{side}: wheel missed the declared target")
        if [event["x"], event["y"]] != point:
            issues.append(f"{side}: pointer moved away from planned point")
        if index and len(row["steps"][index - 1]["events"]) == 1:
            previous = row["steps"][index - 1]
            elapsed = event["t"] - previous["events"][0]["t"]
            intervals.append(elapsed)
            if elapsed < plan["durationMs"] + plan.get("inputGapMs", 0):
                issues.append(f"{side}: input arrived before the requested gap elapsed")
            shots = previous.get("shots")
            end = _interval(shots.get("end")) if isinstance(shots, dict) else None
            if end and end[1] > event["t"]:
                issues.append(f"{side}: previous screenshot overlaps input")
    if intervals and max(intervals) - min(intervals) > MAX_GAP_MS:
        issues.append("inter-input spacing differs by over 100 ms")
    return issues


def _interval(raw: Any, onset: float = 0) -> list[float] | None:
    if not isinstance(raw, list) or len(raw) != 2:
        return None
    if not all(type(v) in (int, float) and math.isfinite(v) for v in raw):
        return None
    window = [v - onset for v in raw]
    return window if all(math.isfinite(v) for v in window) else None


def _screen(plan: Row, name: str, windows: dict[str, list[float] | None]) -> Row:
    result: Row = {"captureIntervalsMs": windows}
    try:
        result["pixels"] = compare_triplet(
            {s: Path(plan["out"]) / f"{s}-{name}.png" for s in SIDES}, plan["width"], plan["height"]
        )
    except (OSError, ValueError) as exc:
        result["unavailable"] = str(exc)
    return result


def _timing_failure(start: float, end: float, target: int) -> str | None:
    """Distinguish a missed start from time spent inside the capture interval."""
    if end < start:
        return "invalid-interval"
    if start < target - 5:
        return "early-start"
    if end - target <= MAX_GAP_MS:
        return None
    if start - target > MAX_GAP_MS:
        return "late-start"
    if end - start > MAX_GAP_MS:
        return "capture-duration"
    return "combined-delay"


def _response_pixels(plan: Row, index: int, side: str) -> Row:
    """Temporal AE includes autonomous motion and is not evidence of causation."""
    prior = "idle" if index == 0 else f"{index - 1}-end"
    result = {}
    with Image.open(Path(plan["out"]) / f"{side}-{prior}.png") as image:
        before = np.asarray(image.convert("RGB"))
    for label in ("active", "end"):
        with Image.open(Path(plan["out"]) / f"{side}-{index}-{label}.png") as image:
            changed = np.any(before != np.asarray(image.convert("RGB")), axis=2)
            result[label] = int(np.count_nonzero(changed))
    return result


def _inspect(step: Row) -> list[Row]:
    """Point to the observed difference, without inferring a cause or acceptance."""
    if "trajectory" not in step:
        return [{"inspect": "Resolve sampling or input problems before attributing differences."}]
    hints: list[Row] = []
    for field, data in step["trajectory"].items():
        pairs = data["pairs"]
        peak = data.get("betweenGrid")
        if peak and peak["bracketGap"] > max(peak["repeatMax"], peak["gridMax"]):
            hints.append({
                "field": field,
                "betweenGridMs": peak["atMs"],
                "inspect": "Check the frame brackets between grid samples. Verify timing on a repeat before attributing a brief excursion.",
            })
        repeat = pairs["ab"]["worstInteriorError"]
        gap = min(pairs[p]["worstInteriorError"] for p in ("ac", "bc"))
        if gap <= repeat:
            continue
        boundary = max(pairs[p][key] for p in ("ac", "bc") for key in ("startError", "endError"))
        hints.append(
            {
                "field": field,
                "repeatInteriorError": repeat,
                "bothCandidateErrorsAtLeast": gap,
                "inspect": (
                    "Compare first crossings and speed at the interior peak. Check onset, easing and damping."
                    if gap > boundary
                    else "Verify initial layout, distance and end state before timing."
                ),
                "atMs": {p: pairs[p]["worstInteriorMs"] for p in ("ac", "bc")},
            }
        )
    if any(row["boxMoved"] and not row["windowMoved"] for row in step["response"].values()):
        hints.append(
            {
                "inspect": "The box moved at fixed scrollY. Check ancestor transforms and nested scroll positions."
            }
        )
    if any(
        not row["boxMoved"] and any(row.get("changedPixelsFromPrevious", {}).values())
        for row in step["response"].values()
    ):
        hints.append(
            {
                "inspect": "Pixels changed with a stationary box. Check canvas drawing, compositing and autonomous motion using the raw frames."
            }
        )
    if all("changedPixelsFromPrevious" in row for row in step["response"].values()):
        for phase in ("active", "end"):
            counts = {s: step["response"][s]["changedPixelsFromPrevious"][phase] for s in SIDES}
            if bool(counts["a"]) == bool(counts["b"]) != bool(counts["c"]):
                hints.append(
                    {
                        "phase": phase,
                        "changedPixels": counts,
                        "inspect": "Only one side changed pixels in this sample. Inspect input handlers, draw state and autonomous playback before attributing the difference.",
                    }
                )
    return hints


def _observations(data: Row) -> Row:
    """Retain direct observations even when gaps rule out an interpolated curve."""
    frames = data["frames"]
    onset = data["events"][0]["t"]
    before = pre_input_frame(data)
    after = [frame for frame in frames if frame["t"] > onset]
    times = [before["t"], *(f["t"] for f in after)]
    return {
        "before": {key: before[key] for key in FIELDS},
        "beforeMs": before["t"] - onset,
        "lastObserved": {key: after[-1][key] for key in FIELDS} if after else None,
        "lastObservedMs": times[-1] - onset if after else None,
        "maxFrameGapMs": max((b - a for a, b in zip(times, times[1:], strict=False)), default=None),
        "windowMoved": any(f["scroll"] != before["scroll"] for f in after),
        "boxMoved": any(f["top"] != before["top"] or f["left"] != before["left"] for f in after),
        "intersected": any(f["visibleBox"] for f in after),
        "frames": len(after),
    }


def note_renderer(report: Row, webgl: Any) -> None:
    """Record how this browser draws WebGL. A page may replace its 3D scene when that is software."""
    report["webgl"] = webgl
    if isinstance(webgl, dict) and webgl.get("software") is True:
        report["warnings"].append(
            f"WebGL is drawn in software here ({webgl.get('renderer') or 'no WebGL'}). A page that checks for a "
            "graphics card shows its fallback, so a selector for its 3D canvas may match nothing. "
            "Unset UI_CLONE_CHROMIUM_PATH to use the installed Chrome."
        )


def summarize(plan: Row, rows: dict[str, Row]) -> Row:
    problems = [f"{s}: {msg}" for s in SIDES for msg in rows[s]["problems"]]
    warnings = [f"{s}: page error: {msg}" for s in SIDES for msg in rows[s].get("pageErrors", [])]
    steps: list[Row] = []
    report: Row = {
        "schemaVersion": 1,
        "inputGapMs": plan.get("inputGapMs", 0),
        "pngEncoding": "cdp-optimize-for-speed" if plan.get("fastPng") else "playwright",
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "status": "incomplete",
        "problems": problems,
        "steps": steps,
        "warnings": warnings,
        "limits": "Separate visits. Geometry is interpolated on a 20 ms event clock. PNG capture intervals do not prove presentation time or continuous GPU motion.",
    }
    count = 2 if plan["hover"] else len(plan["wheel"])
    if plan["hover"]:
        report["hoverPoint"] = plan.get("hoverPoint") or rows["a"].get("initial", {}).get("point")
    for s in SIDES:
        if len(rows[s]["steps"]) != count:
            problems.append(f"{s}: expected {count} complete input steps")
    if problems:
        return report
    for s in SIDES:
        initial = rows[s]["initial"]
        if initial["visibility"] != "visible" or initial["fonts"] != "loaded":
            problems.append(f"{s}: foreground or font readiness not established")
        for key in ("identity", "hoverIdentity", "wheelIdentity"):
            if key == "wheelIdentity" and not plan.get("wheelTarget"):
                continue
            if key == "wheelIdentity" and not initial.get(key):
                problems.append(f"{s}: missing wheel target identity")
                continue
            if initial[key] != rows["a"]["initial"].get(key):
                if s == "c":
                    warnings.append(
                        f"c: different {key}. Confirm the intended counterpart before interpreting the trace."
                    )
                else:
                    problems.append(f"{s}: different {key}")
        if plan.get("alignHover"):
            left = rows["a"]["initial"]["offsets"]
            right = initial["offsets"]
            if len(left) != len(right) or any(
                abs(x - u) > 2 or abs(y - v) > 2 for (x, y), (u, v) in zip(left, right, strict=True)
            ):
                problems.append(f"{s}: hover alignment reached different offsets")
    if rows["a"]["destination"] != rows["b"]["destination"]:
        problems.append("reference destination changed")
    if problems:
        return report
    idle = {s: _interval(rows[s].get("idle")) for s in SIDES}
    for side, interval in idle.items():
        events = rows[side]["steps"][0]["events"]
        if interval is None or not 0 <= interval[0] <= interval[1]:
            problems.append(f"{side}: invalid idle screenshot interval")
        elif events and interval[1] > events[0]["t"]:
            problems.append(f"{side}: idle screenshot overlaps input")
    report["idle"] = _screen(plan, "idle", idle)
    if "unavailable" in report["idle"]:
        problems.append("idle: " + report["idle"]["unavailable"])
    for i in range(count):
        group = {s: rows[s]["steps"][i] for s in SIDES}
        reasons = _validate_step(plan, i, rows)
        step: Row = {"index": i, "problems": reasons}
        if not plan["hover"]:
            step["scrollMotion"] = {s: analyze_scroll(data, plan["durationMs"]) for s, data in group.items()}
        steps.append(step)
        if all(
            len(data["events"]) == 1 and data["events"][0]["trusted"] for data in group.values()
        ):
            step["response"] = {s: _observations(data) for s, data in group.items()}
        if reasons:
            step["hints"] = _inspect(step)
            continue
        try:
            step["trajectory"] = trajectories(group, plan["durationMs"])
            if plan.get("observe"):
                step["observations"] = _sequences(group, plan["observe"], plan["durationMs"])
        except ValueError as exc:
            reasons.append(str(exc))
        for label, ms in (("active", plan["activeMs"]), ("end", plan["durationMs"])):
            windows = {
                s: _interval(g["shots"].get(label), g["events"][0]["t"])
                if isinstance(g.get("shots"), dict) else None
                for s, g in group.items()
            }
            screen = _screen(plan, f"{i}-{label}", windows)
            step[label] = screen
            failures = {}
            timing = {}
            for side, interval in windows.items():
                if interval is None:
                    failures[side] = "invalid-interval"
                    continue
                start, end = interval
                timing[side] = {"startDelay": start - ms, "duration": end - start,
                                "remaining": MAX_GAP_MS - (end - ms)}
                if issue := _timing_failure(start, end, ms):
                    failures[side] = issue
                elif label == "end" and side not in step["active"]["invalidTimingSides"]:
                    if start < step["active"]["captureIntervalsMs"][side][1]:
                        failures[side] = "overlapping-captures"
            screen["timingFailures"] = failures
            screen["invalidTimingSides"] = list(failures)
            screen["captureTimingMs"] = timing
            screen["timingValid"] = not failures
            if "unavailable" in screen:
                reasons.append(label + ": " + screen["unavailable"])
            if failures:
                reasons.append(label + ": screenshot outside requested time window")
        if not problems and not reasons and (i == 0 or not steps[i - 1]["problems"]):
            for side in SIDES:
                step["response"][side]["changedPixelsFromPrevious"] = _response_pixels(
                    plan, i, side
                )
        step["hints"] = _inspect(step)
        if reasons or problems:
            step["hints"].append(
                {
                    "inspect": "Check the idle image and input and screenshot times before visual attribution."
                }
            )
    if not plan["hover"]:
        report["scrollSequence"] = {s: scroll_sequence([step["scrollMotion"][s] for step in steps]) for s in SIDES}
    report["status"] = "incomplete" if problems or any(s["problems"] for s in steps) else "recorded"
    return report


def parse_plan(argv: list[str] | None) -> Row:
    parser = argparse.ArgumentParser(
        prog="python -m ui_clone.fast native-trace", description=__doc__
    )
    parser.add_argument("reference")
    parser.add_argument("candidate")
    parser.add_argument(
        "--selector",
        required=True,
        help="Unique CSS selector to sample, including a moving ancestor or canvas",
    )
    trigger = parser.add_mutually_exclusive_group(required=True)
    trigger.add_argument(
        "--wheel", help="One to eight reviewed signed vertical wheel deltas, comma separated"
    )
    trigger.add_argument(
        "--hover",
        help="Unique visible or transparent CSS input target, followed by a return to --pointer",
    )
    parser.add_argument(
        "--pointer", help="Initial viewport x,y, default center for wheel or 0,0 for hover"
    )
    parser.add_argument("--hover-at", dest="hoverPoint",
                        help="Reviewed hover entry x,y after alignment. Defaults to the first source center")
    parser.add_argument("--fast-png", action="store_true", dest="fastPng",
                        help="Request faster lossless PNG encoding in Chromium without changing capture deadlines")
    parser.add_argument("--wheel-target", dest="wheelTarget", help="Unique CSS receiver required in the wheel event path")
    parser.add_argument("--observe", action="append", default=[],
                        help="Observe ordered text, link and state changes at a unique CSS selector (up to three)")
    parser.add_argument(
        "--align-hover",
        dest="alignHover",
        action="store_true",
        help="Center a below-fold hover target on every visit and compare scroll offsets",
    )
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--ready-ms", dest="readyMs", type=int, default=5000)
    parser.add_argument("--input-gap-ms", dest="inputGapMs", type=int, default=0,
                        help="Minimum idle budget after a step window before dispatching the next input (0..2000 ms)")
    parser.add_argument("--active-ms", dest="activeMs", type=int, default=160)
    parser.add_argument("--duration-ms", dest="durationMs", type=int, default=1600)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if not 0 <= args.inputGapMs <= 2000:
        parser.error("Expected --input-gap-ms between 0 and 2000")
    if args.wheelTarget is not None and args.wheel is None:
        parser.error("--wheel-target requires --wheel")
    if len(args.observe) > 3 or len(set(map(str.strip, args.observe))) != len(args.observe):
        parser.error("Use at most three distinct observation selectors")
    if args.alignHover and not args.hover:
        parser.error("--align-hover requires --hover")
    if args.hoverPoint is not None and not args.hover:
        parser.error("--hover-at requires --hover")
    for url in (args.reference, args.candidate):
        try:
            parsed = urlsplit(url)
            _ = parsed.port
        except ValueError:
            parser.error("Invalid HTTP(S) URL")
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
        ):
            parser.error("Use HTTP(S) URLs without credentials")
    if any(
        not value.strip() or len(value) > 4096
        for value in (args.selector, args.hover, args.wheelTarget, *args.observe)
        if value is not None
    ):
        parser.error("Expected a nonempty selector up to 4096 characters")
    if not (
        7 <= args.width <= 4096
        and 7 <= args.height <= 4096
        and args.width * args.height <= 4_000_000
    ):
        parser.error("Invalid viewport or above four megapixels")
    if not (
        0 <= args.readyMs <= 30000
        and 20 <= args.activeMs <= args.durationMs - 100
        and args.durationMs <= 8000
    ):
        parser.error(
            "Expected 0..30000 ms readiness, 20..duration-100 ms active, duration <=8000 ms"
        )
    try:
        if args.wheel is not None:
            args.wheel = [int(v) for v in args.wheel.split(",")]
            if not 1 <= len(args.wheel) <= 8 or any(not 1 <= abs(v) <= 50000 for v in args.wheel):
                raise ValueError
        point = args.pointer or ("0,0" if args.hover else f"{args.width // 2},{args.height // 2}")
        x, y = map(int, point.split(","))
        if not (0 <= x < args.width and 0 <= y < args.height):
            raise ValueError
        args.pointer = [x, y]
    except ValueError:
        parser.error("Expected in-viewport x,y and 1..8 nonzero wheel deltas up to 50000 px each")
    if args.hoverPoint is not None:
        try:
            x, y = map(int, args.hoverPoint.split(","))
        except ValueError:
            parser.error("Expected an integer x,y for --hover-at")
        if not (0 <= x < args.width and 0 <= y < args.height) or [x, y] == args.pointer:
            parser.error("--hover-at must be in the viewport and distinct from --pointer")
        args.hoverPoint = [x, y]
    args.out = str(Path(args.out).resolve())
    return vars(args)


def capture(plan: Row) -> tuple[Row, dict[str, Row]]:
    """Return the fresh receipts with their diagnostic report."""
    out = Path(plan["out"])
    out.mkdir(parents=True, exist_ok=False)
    (out / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    subprocess.run(
        ["node", str(CAPTURE)], input=json.dumps(plan), text=True, timeout=600, check=True
    )
    rows = {s: json.loads((out / f"{s}.json").read_text(encoding="utf-8")) for s in SIDES}
    report = summarize(plan, rows)
    note_renderer(report, json.loads((out / "browser.json").read_text(encoding="utf-8")).get("webgl"))
    (out / "trace.json").write_text(
        json.dumps(report, allow_nan=False, indent=2) + "\n", encoding="utf-8"
    )
    return report, rows


def main(argv: list[str] | None = None) -> int:
    plan = parse_plan(argv)
    out = Path(plan["out"])
    try:
        report, _ = capture(plan)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        print("native-trace:", exc, file=sys.stderr)
        return 2
    print(f"native-trace: {report['status']} (diagnostic only). See {out / 'trace.json'}")
    return 0 if report["status"] == "recorded" else 2
