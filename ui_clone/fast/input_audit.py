"""Independent input-locked frames, trusted replay and bounded local timing repair."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ui_clone.fast.input_frames import compare_frames, schedule
from ui_clone.fast.input_report import render_input_report
from ui_clone.fast.input_wheel import compare_wheel
from ui_clone.replay_track import build_recording_manifest

ROOT = Path(__file__).resolve().parents[2]
CAPTURE = "scripts/extract/capture-input-audit.mjs"
FILES = [
    CAPTURE,
    "skills/ui-capture/scripts/capture-ready/index.js",
    "scripts/extract/motion-runtime.mjs",
    "package.json",
    "scripts/extract/motion-runtime-lock.json",
    "scripts/extract/input-clock.mjs",
    "scripts/extract/input-wheel.mjs",
    *[
        "ui_clone/fast/" + name + ".py"
        for name in (
            "input_audit",
            "input_frames",
            "input_wheel",
            "input_report",
            "motion_pixels",
            "motion",
            "timing_report",
            "input_repair",
        )
    ],
]
Recorder = Callable[..., subprocess.CompletedProcess[str]]
Record = dict[str, Any]


def read_trace(path: Path) -> list[Record]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("inputs")
    return validate_trace(raw)


def validate_trace(raw: Any) -> list[Record]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 256:
        raise ValueError("Expected 1..256 wheel inputs")
    previous = -1
    for row in raw:
        if (
            not isinstance(row, dict)
            or set(row) != {"ms", "deltaY"}
            or not all(type(n) in (float, int) and math.isfinite(n) for n in row.values())
        ):
            raise ValueError("Expected numeric wheel ms and deltaY")
        if (
            not previous < row["ms"] <= 60000
            or previous < 0
            and row["ms"] != 0
            or not 0 < abs(row["deltaY"]) <= 1000000
        ):
            raise ValueError(
                "Wheel trace must start at zero with increasing times and nonzero deltas"
            )
        previous = row["ms"]
    return raw


def _check_destinations(arms: Record, spec: Record) -> None:
    # A failed first visit can stop replay before another URL is recorded.
    missing = [k for k in "abc" if not arms.get(k, {}).get("url")]
    if missing:
        for side in "abc":
            row = arms.get(side, {})
            issues = row.get("issues")
            if row.get("status") == "unmeasurable" and isinstance(issues, list):
                for issue in issues:
                    if isinstance(issue, str) and issue.strip():
                        raise ValueError(f"{side}: {issue.strip().splitlines()[0]}")
        raise ValueError(f"Missing capture destination for {', '.join(missing)}")
    a, b, c = (arms.get(k, {}) for k in "abc")
    if a.get("url") != b.get("url"):
        raise ValueError("Reference destination changed")
    if c.get("url") and (
        urlsplit(c["url"])[:2] != urlsplit(spec["candidate"])[:2]
        or c["url"] == a.get("url")
        and spec["reference"] != spec["candidate"]
    ):
        raise ValueError("Unexpected candidate destination")


def _failure_advice(group: str, arms: Record) -> list[str]:
    advice = []
    for side, label in (("a", "Reference A"), ("b", "Reference B"), ("c", "Candidate")):
        row = arms.get(side)
        if not isinstance(row, dict) or row.get("status") != "unmeasurable":
            continue
        diagnostic = row.get("afterFailure")
        if not isinstance(diagnostic, dict) or diagnostic.get("diagnosticOnly") is not True:
            continue
        reasons = diagnostic.get("reasons")
        if (
            diagnostic.get("schemaVersion") == 1
            and diagnostic.get("acceptanceEligible") is False
            and diagnostic.get("status") in ("blocked", "inconclusive")
            and isinstance(reasons, list)
            and reasons
            and all(isinstance(reason, str) for reason in reasons)
        ):
            advice.append(
                f"{group} {label} after failure recorded {', '.join(reasons)}. "
                "Check the original trace to establish the cause."
            )
    return advice


def summarize(data: Record, spec: Record, out: Path) -> Record:
    options = spec["options"]
    if any(data.get(k) != spec[k] for k in ("reference", "candidate", "options")):
        raise ValueError("Capture settings differ from request")
    result: Record = {
        "advice": [],
        "events": {k: v.get("events", []) for k, v in data["clock"].items()},
    }
    for group, compare in (
        ("clock", lambda: compare_frames(out, data["clock"], options)),
        ("wheel", lambda: compare_wheel(data["wheel"], options)),
    ):
        try:
            result["advice"].extend(_failure_advice(group, data[group]))
            _check_destinations(data[group], spec)
            if (
                group == "wheel"
                and spec.get("inputs") is not None
                and data[group].get("a", {}).get("plannedInputs") != spec["inputs"]
            ):
                raise ValueError("Wheel schedule does not match the supplied trace")
            result[group] = compare()
        except (KeyError, ValueError, TypeError, IndexError, AttributeError) as error:
            result[group] = {"status": "unmeasurable", "issues": [str(error)]}
    clock, wheel = result["clock"], result["wheel"]
    states = {clock["status"], wheel["status"]}
    if "different" in states:
        result.update(
            status="different", reason="Input response differs in one or more measured cases."
        )
    elif states == {"observed"}:
        result.update(
            status="observed", reason="Both input experiments yielded observations for this target."
        )
    else:
        result.update(
            status="unmeasurable",
            reason="Coverage is incomplete. Review each experiment separately.",
        )
    delta = clock.get("timing", {}).get("deltaMs")
    if delta:
        result["advice"].append(
            f"First observed change is {abs(delta)} ms {'later' if delta > 0 else 'earlier'} on the fixed clock. Compare scroll, callback order and trigger scheduling."
        )
    if clock.get("referenceExact", 0) < clock.get("measured", 0):
        result["advice"].append(
            "Repeated reference frames vary. Resolve instability before tuning."
        )
    if "referenceScroll" in wheel:
        result["advice"].append(wheel["referenceScroll"]["nextAction"])
    if wheel["status"] == "different":
        result["advice"].append(
            "Compare delivered wheel cadence, scroll positions, and reversal separately from reveal easing."
        )
    return result


def save(report: Record, out: Path) -> None:
    (out / "motion.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (out / "motion.html").write_text(render_input_report(report), encoding="utf-8")


def measure(spec: Record, out: Path, record: Recorder) -> Record:
    out.mkdir(parents=True, exist_ok=False)
    plan = out / "request.json"
    plan.write_text(json.dumps(spec, allow_nan=False), encoding="utf-8")
    report: Record = {
        **spec,
        "driver": "input-audit",
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "wholeCloneCertified": False,
        "status": "unmeasurable",
    }
    try:
        source = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in FILES}
        proc = record(["node", str(ROOT / CAPTURE), str(out), str(plan)], timeout=720)
        if proc.returncode:
            raise ValueError(proc.stderr[-1200:] or f"Recorder exited with code {proc.returncode}")
        raw = (out / "capture.json").read_bytes()
        data = json.loads(raw)
        report["captureSha256"] = hashlib.sha256(raw).hexdigest()
        report["manifest"] = build_recording_manifest(
            ROOT,
            FILES,
            browser_version=data["browserVersion"],
            tool_version="playwright-core/" + data["playwrightVersion"],
        )
        entries = report["manifest"]["files"]
        if not isinstance(entries, list) or source != {f["path"]: f["sha256"] for f in entries}:
            raise ValueError(
                "Recorder or comparator changed during capture. Re-run in a fixed checkout."
            )
        report.update(summarize(data, spec, out))
    except (
        OSError,
        ValueError,
        subprocess.TimeoutExpired,
        KeyError,
        AttributeError,
        TypeError,
    ) as error:
        report.update(executionError=True, reason=str(error)[:1250])
    save(report, out)
    return report


def run_input_audit(args: argparse.Namespace, out: Path, record: Recorder) -> int:
    from ui_clone.fast.input_repair import read_parameters, trial

    step = 16 if args.step_ms is None else args.step_ms
    setup = 1200 if args.setup_ms is None else args.setup_ms
    if not 0 <= setup <= 10000:
        raise ValueError("--setup-ms must be in 0..10000")
    schedule(args.duration_ms, step)
    options = dict(
        selector=args.selector,
        width=args.width,
        height=args.height,
        startPx=args.start_px,
        endPx=args.end_px,
        readyWaitMs=args.ready_wait_ms,
        durationMs=args.duration_ms,
        setupMs=setup,
        stepMs=step,
        controlCss=args.control_css,
    )
    if args.via_px is not None:
        options["viaPx"] = args.via_px
    if args.wheel_boundary_px is not None:
        if not args.start_px < args.wheel_boundary_px < args.end_px:
            raise ValueError("--wheel-boundary-px must be between start and end")
        options["wheelBoundaryPx"] = args.wheel_boundary_px
    spec = dict(
        reference=args.url,
        candidate=args.against,
        options=options,
        inputs=read_trace(args.wheel_trace) if args.wheel_trace else None,
    )
    params = read_parameters(args.repair_file) if args.repair_file else None
    report = measure(spec, out, record)
    if params is not None and not report.get("executionError"):
        report["repair"] = trial(
            args.repair_file, params, report, out, lambda s, p: measure(s, p, record)
        )
        save(report, out)
    print(
        json.dumps(
            {
                "status": report["status"],
                "diagnosticOnly": True,
                "directory": str(out),
                "clock": {
                    k: report.get("clock", {}).get(k)
                    for k in (
                        "status",
                        "exact",
                        "measured",
                        "requested",
                        "active",
                        "controlledAnimations",
                    )
                },
                "wheel": report.get("wheel", {}).get("status"),
                "reason": report["reason"],
                "repair": report.get("repair", {}).get("status"),
            }
        )
    )
    if report.get("executionError"):
        return 2
    return 0 if report["status"] == "observed" else 1
