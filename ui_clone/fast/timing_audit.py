"""Native entrance, reversal and independent phase diagnostics for one subject."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np

from ui_clone.fast.motion_pixels import compare_triplet
from ui_clone.fast.timing_report import render_timing_report
from ui_clone.replay_track import build_recording_manifest

ROOT = Path(__file__).resolve().parents[2]
RECORDER = "scripts/extract/capture-timing-audit.mjs"
ARMS = "abc"
LEGS = ("entry", "reverse", "reentry")
FIELDS = ("opacity", "top", "left", "width", "height")
Record = dict[str, Any]


def _value(frame: Record, prop: str) -> float:
    # Compare document positions, retaining raw viewport coordinates separately.
    if prop == "top":
        return float(frame["y"] + frame["top"])
    if prop == "opacity":
        return float(frame.get("effectiveOpacity", frame[prop]))
    return float(frame[prop])


def _estimate(samples: list[Record], prop: str) -> Record:
    """Retain the onset bracket even when a simple easing fit is supported."""
    start = _value(samples[0], prop)
    span = _value(samples[-1], prop) - start
    threshold = 0.0001 if prop == "opacity" else 0.01
    first = next(
        (i for i, f in enumerate(samples) if abs(_value(f, prop) - start) > threshold), None
    )
    if not first:
        return {"ms": None, "method": "no-motion"}
    lo, hi = samples[first - 1]["ms"], samples[first]["ms"]
    result = {"ms": hi, "method": "first-change", "bracketMs": [lo, hi]}
    if abs(span) <= threshold:
        return result
    points = [(f["ms"], (_value(f, prop) - start) / span) for f in samples]
    active = [(t, v) for t, v in points if 0.02 < v < 0.98]
    if len(active) < 6 or min(v for _, v in active) > 0.25 or max(v for _, v in active) < 0.75:
        return result
    times = [t for t, v in active]
    if len(set(times)) < 6:
        return result
    fits = []
    for name, fn in (("linear", lambda v: v), ("quad-out", lambda v: 1 - math.sqrt(1 - v))):
        phases = [fn(v) for t, v in active]
        slope, intercept = statistics.linear_regression(times, phases)
        if slope <= 0:
            continue
        onset = -intercept / slope
        error = math.sqrt(
            statistics.mean((t - (p - intercept) / slope) ** 2 for t, p in zip(times, phases))
        )
        if lo - 8 <= onset <= hi + 8 and error <= 5 and onset + 1 / slope <= samples[-1]["ms"] + 8:
            fits.append((error, name, onset, 1 / slope))
    if len(fits) == 1:
        error, name, onset, duration = fits[0]
        result.update(ms=max(0, onset), method=name, durationMs=duration, fitErrorMs=error)
    return result


def compare_leg(traces: dict[str, list[Record]], duration: int) -> Record:
    """Interpolate at common input times, never at fitted or best-scoring offsets."""
    row: Record = {"status": "unmeasurable", "deltaMs": None, "referenceSpreadMs": None}
    if set(traces) != set(ARMS):
        return row
    for frames in traces.values():
        if len(frames) < 4 or frames[0]["ms"] != 0 or frames[-1]["ms"] < duration:
            return row
        if any(not math.isfinite(_value(f, k)) for f in frames for k in (*FIELDS, "ms", "y")):
            return row
        if any(not 0 <= b["ms"] - a["ms"] <= 100 for a, b in zip(frames, frames[1:])):
            return row
    grid = sorted(
        {
            f["ms"]
            for frames in traces.values()
            for f in frames
            if f["ms"] <= min(v[-1]["ms"] for v in traces.values())
        }
    )
    peaks: dict[str, Record] = {}
    prop = None
    for key in FIELDS:
        values = {
            k: np.interp(grid, [f["ms"] for f in samples], [_value(f, key) for f in samples])
            for k, samples in traces.items()
        }
        if prop is None and max(float(np.ptp(values[k])) for k in ARMS) > (
            0.001 if key == "opacity" else 0.05
        ):
            prop = key
        peaks[key] = {}
        for a, b in (("a", "b"), ("a", "c"), ("b", "c")):
            diff = np.abs(values[a] - values[b])
            i = int(diff.argmax())
            peaks[key][a + b] = {"max": float(diff[i]), "ms": grid[i]}
    row.update(
        peaks=peaks,
        peakTopDeltaPx=peaks["top"]["ac"]["max"],
        peakOpacityDelta=peaks["opacity"]["ac"]["max"],
        property=prop,
    )
    if not prop:
        row["status"] = "no-motion"
        return row
    estimates = {k: _estimate(v, prop) for k, v in traces.items()}
    times = {k: r["ms"] for k, r in estimates.items()}
    row.update(onsetMs=times, estimates=estimates)
    if times["a"] is None or times["b"] is None:
        row["status"] = "unexpected-response" if times["a"] == times["b"] else "unstable-reference"
        return row
    spread = row["referenceSpreadMs"] = abs(times["b"] - times["a"])
    if times["c"] is not None:
        row["deltaMs"] = times["c"] - times["a"]
    if spread > 34:
        row["status"] = "unstable-reference"
    elif times["c"] is None:
        row["status"] = "missing-response"
    else:
        # These are investigation priorities, never an acceptance threshold.
        divergent = any(
            min(p["ac"]["max"], p["bc"]["max"]) > p["ab"]["max"] + (0.02 if k == "opacity" else 1)
            for k, p in peaks.items()
        )
        row["status"] = "different" if divergent or abs(row["deltaMs"]) > spread + 8 else "observed"
    return row


def _native(record: Record, options: Record) -> dict[str, Record]:
    result = {}
    for name in LEGS:
        traces = {}
        for k in ARMS:
            leg = next((entry for entry in record[k]["legs"] if entry["name"] == name), None)
            if not leg or leg.get("issues"):
                continue
            actual = float(leg.get("inputMs", 0))
            traces[k] = [dict(f, ms=max(0, f["ms"] - actual)) for f in leg["samples"]]
        result[name] = compare_leg(traces, options["durationMs"])
    return result


def _check_native_window(arm: Record, frame: Record, phase: str) -> None:
    samples: list[Record] = next(
        (leg["samples"] for leg in arm["legs"] if leg["name"] == "entry"), []
    )
    if not samples:
        raise ValueError("No entry samples")
    for observation in (frame, frame["after"]):
        if phase == "settled":
            if any(_value(observation, k) != _value(samples[-1], k) for k in FIELDS):
                raise ValueError("Settled screenshot differs from the final observed pose")
        elif not any(
            min(abs(_value(observation, k) - _value(end, k)) for end in (samples[0], samples[-1]))
            > (0.0001 if k == "opacity" else 0.01)
            for k in FIELDS
        ):
            raise ValueError("Target is not in an intermediate pose throughout the shutter window")


def _measure(
    out: Path, options: Record, group: str, i: int, arms: Record, requested: float
) -> Record:
    files = {k: f"{group}-{k}-{i}.png" for k in ARMS}
    observations = {k: arms[k]["frames"][i] for k in ARMS}
    phase = "settled" if group == "native" and i == 3 else "active"
    row: Record = dict(ms=requested, phase=phase, files=files, observations=observations)
    width, height = options["width"], options["height"]
    try:
        for k, f in observations.items():
            if f["file"] != files[k] or f["requestedMs"] != requested or f["ms"] > f["endMs"]:
                raise ValueError("Screenshot receipt does not match the requested point")
            for sample in (f, f.get("after", f)):
                if (
                    sample["y"] != options["endPx"]
                    or not sample["assetsReady"]
                    or sample.get("fontStatus", sample.get("fonts")) != "loaded"
                    or sample.get("visible", sample.get("displayed")) is not True
                    or sample.get("effectiveOpacity", sample["opacity"]) <= 0
                    or sample["width"] <= 0
                    or sample["height"] <= 0
                    or sample["left"] >= width
                    or sample["top"] >= height
                    or sample["left"] + sample["width"] <= 0
                    or sample["top"] + sample["height"] <= 0
                ):
                    raise ValueError(f"Subject {k} unavailable or offscreen at capture")
            if group == "pose":
                fit = arms[k]["fit"]
                if not 0 < f["opacity"] < 1 or f["ms"] != requested + fit["offset"]:
                    raise ValueError("Inactive or mistimed controlled pose")
            else:
                if f["ms"] < requested or f["after"]["ms"] != f["endMs"]:
                    raise ValueError("Native shutter receipt is inconsistent")
                if phase == "active" and f["ms"] >= options["durationMs"]:
                    raise ValueError("Shutter opened outside the requested active interval")
                _check_native_window(arms[k], f, phase)
        frames = [s for f in observations.values() for s in (f, f.get("after", f))]
        crop = (
            max(0, math.floor(min(f["left"] for f in frames))),
            max(0, math.floor(min(f["top"] for f in frames))),
            min(width, math.ceil(max(f["left"] + f["width"] for f in frames))),
            min(height, math.ceil(max(f["top"] + f["height"] for f in frames))),
        )
        row["comparison"] = compare_triplet({k: out / files[k] for k in ARMS}, width, height, crop)
        a, c = observations["a"], observations["c"]
        row["deltaTopPx"] = c["top"] - a["top"]
        row["deltaOpacity"] = c["opacity"] - a["opacity"]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        row["reason"] = str(exc)
    return row


def _summarize(rows: list[Record], phase: str) -> Record:
    targets = [r for r in rows if r["phase"] == phase]
    scored = [r for r in targets if "comparison" in r]
    return {
        "requested": len(targets),
        "measured": len(scored),
        "exact": sum(r["comparison"]["exact"] for r in scored),
        "cropExact": sum(r["comparison"]["crop"]["exact"] for r in scored),
        "referenceExact": sum(r["comparison"]["pairs"]["ab"]["ae"] == 0 for r in scored),
        "worstSsim": min((r["comparison"]["pairs"]["ac"]["ssim"] for r in scored), default=None),
    }


def _validate_group(arms: Record, report: Record, count: int) -> list[str]:
    issues = []
    for k in ARMS:
        arm = arms.get(k, {})
        if arm.get("issues") or arm.get("status") != "observed":
            issues.append(f"{k} " + str(arm.get("issues") or "Missing recording")[:350])
        elif len(arm.get("frames", [])) != count:
            issues.append(f"{k} expected {count} screenshots")
        elif not arm.get("identity") or arm["identity"] != arms.get("a", {}).get("identity"):
            issues.append(f"{k} target identity mismatch")
    if issues:
        return issues
    if not arms["a"].get("url") or arms["a"]["url"] != arms["b"]["url"]:
        issues.append("Reference URL changed between visits")
    if urlsplit(arms["c"]["url"])[:2] != urlsplit(report["candidate"])[:2] or (
        arms["c"]["url"] == arms["a"]["url"] and report["candidate"] != report["reference"]
    ):
        issues.append("Unexpected candidate destination")
    return issues


def _advice(report: Record) -> list[str]:
    advice = []
    for leg, row in report["timing"].items():
        delta = row.get("deltaMs")
        if row["status"] == "unstable-reference":
            advice.append(
                f"Repeat {leg} with the same preceding scroll history. Reference onset varies."
            )
        elif row["status"] in ("unexpected-response", "missing-response"):
            advice.append(f"Check trigger direction, reset and one-shot state during {leg}.")
        elif delta is not None and abs(delta) > row["referenceSpreadMs"]:
            direction = "earlier" if delta < 0 else "later"
            advice.append(
                f"Candidate {leg} begins {abs(delta):.2f} ms {direction} than reference A. "
                f"Repeat spread is {row['referenceSpreadMs']:.2f} ms. Check trigger order and the first rendered frame."
            )
    for row in report["pixelChecks"]["pose"]:
        comp = row.get("comparison")
        if not comp or comp["pairs"]["ab"]["ae"] or not comp["pairs"]["ac"]["ae"]:
            continue
        if row["deltaOpacity"] == 0 and 0 < abs(row["deltaTopPx"]) < 0.01:
            advice.append(
                f"At {row['ms']} ms opacity agrees and the top edge differs by "
                f"{row['deltaTopPx']:+.6f} px. Inspect elapsed time precision and transform rounding."
            )
        elif comp["crop"]["exact"]:
            advice.append(f"At {row['ms']} ms inspect differences outside the subject crop.")
    if report["summary"]["native"]["referenceExact"] < report["summary"]["native"]["measured"]:
        advice.append(
            "Native reference pixels vary. Check the actual shutter windows before attributing a difference to the candidate."
        )
    advice.extend(report["issues"])
    return advice


def analyze(capture: Record, out: Path, report: Record) -> None:
    """Report independent diagnostics, retaining missing and unstable rows."""
    report.update(
        diagnosticOnly=True,
        acceptanceEligible=False,
        wholeCloneCertified=False,
        status="unmeasurable",
        issues=[],
        timing={},
        pixelChecks={},
    )
    options = report["options"]
    if capture["options"] != options:
        raise ValueError("Capture options differ from the requested audit")
    d = options["durationMs"]
    pose_times = (
        [math.floor(d * f + 0.5) for f in (1 / 12, 1 / 6, 1 / 4, 3 / 8, 1 / 2, 5 / 8, 3 / 4, 7 / 8)]
        if d >= 960
        else [80 + math.floor(i * (d - 80) / 8 + 0.5) for i in range(8)]
    )
    different = False
    for group, times in (("native", [d / 12, d * 3 / 8, d * 3 / 4, d + 300]), ("pose", pose_times)):
        arms = capture.get(group, {})
        issues = _validate_group(arms, report, len(times))
        if group == "pose" and capture.get("poseTimes") != times:
            issues.append("Controlled schedule differs from the requested points")
        if not issues and group == "native":
            report["timing"] = _native(arms, options)
            for name, leg in report["timing"].items():
                state = leg["status"]
                if state in ("unmeasurable", "unstable-reference") or (
                    name == "entry" and state == "no-motion"
                ):
                    report["issues"].append(f"{name} {state}")
                if state in ("different", "unexpected-response", "missing-response"):
                    different = True
        if not issues and group == "pose":
            report["fits"] = {k: arms[k]["fit"] for k in ARMS}
        rows: list[Record] = []
        for i, t in enumerate(times):
            if issues:
                rows.append(
                    dict(
                        ms=t,
                        phase="settled" if group == "native" and i == 3 else "active",
                        reason=" · ".join(issues),
                    )
                )
            else:
                rows.append(_measure(out, options, group, i, arms, t))
        report["pixelChecks"][group] = rows
        report["issues"].extend(f"{group} {issue}" for issue in issues)
        if issues:
            continue
        active = [r for r in rows if r["phase"] == "active" and "comparison" in r]
        if len(active) >= 2 and any(
            len({r["comparison"]["rgbSha256"][k] for r in active}) < 2 for k in ARMS
        ):
            report["issues"].append(f"{group} repeated identical images across active samples")
            for r in active:
                r["unverifiedComparison"] = r.pop("comparison")
                r["reason"] = "No distinct intermediate images"
        for row in rows:
            if "comparison" not in row:
                report["issues"].append(f"{group} {row['ms']} ms {row['reason']}")
                continue
            comp = row["comparison"]
            if comp["pairs"]["ab"]["ae"]:
                report["issues"].append(f"{group} {row['ms']} ms reference pixels vary")
            elif not comp["exact"]:
                different = True
    native = report["pixelChecks"]["native"]
    report["summary"] = {
        "settled": _summarize(native, "settled"),
        "native": _summarize(native, "active"),
        "pose": _summarize(report["pixelChecks"]["pose"], "active"),
        "timing": {name: row["status"] for name, row in report["timing"].items()},
    }
    if different:
        report.update(
            status="different",
            reason="A measured difference remains. Review unresolved points separately.",
        )
    elif report["issues"]:
        report.update(reason="Some evidence is missing, inactive or unstable.")
    else:
        report.update(
            status="observed", reason="All planned observations are available for this target."
        )
    report["advice"] = _advice(report)


def run_audit(
    args: argparse.Namespace, out: Path, record: Callable[..., subprocess.CompletedProcess[str]]
) -> int:
    started = time.monotonic()
    options = dict(
        width=args.width,
        height=args.height,
        selector=args.selector,
        startPx=args.start_px,
        endPx=args.end_px,
        durationMs=args.duration_ms,
        readyWaitMs=args.ready_wait_ms,
        settleMs=args.duration_ms + 900,
    )
    if args.via_px is not None:
        options["viaPx"] = args.via_px
    spec = dict(reference=args.url, candidate=args.against, options=options)
    report: Record = dict(
        **spec,
        driver="timing-audit",
        diagnosticOnly=True,
        acceptanceEligible=False,
        wholeCloneCertified=False,
        status="unmeasurable",
        summary={},
    )
    try:
        proc = record(["node", str(ROOT / RECORDER), str(out), json.dumps(spec)], timeout=480)
        if proc.returncode:
            raise ValueError(
                proc.stderr.strip()[:1500] or f"Recorder exited with code {proc.returncode}"
            )
        raw = (out / "capture.json").read_bytes()
        report["captureSha256"] = hashlib.sha256(raw).hexdigest()
        capture = json.loads(raw)
        report["manifest"] = build_recording_manifest(
            ROOT,
            [
                RECORDER,
                "scripts/extract/motion-runtime.mjs",
                "package.json",
                "scripts/extract/motion-runtime-lock.json",
                "scripts/extract/native-reveal.mjs",
                "ui_clone/fast/motion.py",
                "ui_clone/fast/timing_audit.py",
                "ui_clone/fast/motion_pixels.py",
                "ui_clone/fast/timing_report.py",
            ],
            browser_version=capture["browserVersion"],
            tool_version="playwright-core/" + capture["playwrightVersion"],
        )
        analyze(capture, out, report)
        code = 0 if report["status"] == "observed" else 1
    except (
        ValueError,
        OSError,
        subprocess.TimeoutExpired,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        report.update(status="unmeasurable", reason=str(exc)[:1500])
        code = 2
    report["summary"]["wallSeconds"] = round(time.monotonic() - started, 3)
    (out / "motion.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (out / "motion.html").write_text(render_timing_report(report), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": report["status"],
                "diagnosticOnly": True,
                "directory": str(out),
                "reason": report["reason"],
                **report["summary"],
            }
        )
    )
    return code
