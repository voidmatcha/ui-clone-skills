"""Run predeclared native, photographic and controlled motion experiments."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ui_clone.fast.repeat_evidence import analyze
from ui_clone.fast.repeat_plan import read_plan
from ui_clone.fast.repeat_report import render_repeat
from ui_clone.replay_track import build_recording_manifest

ROOT = Path(__file__).resolve().parents[2]
RECORDER = "scripts/extract/capture-repeat-audit.mjs"
FILES = [
    "scripts/extract/repeat-stream.mjs",
    "scripts/verify/lib/record_cdp_png.mjs",
    "ui_clone/fast/repeat_stream.py",
    "ui_clone/fast/repeat_recording.py",
    RECORDER,
    "scripts/extract/motion-runtime.mjs",
    "scripts/extract/motion-runtime-lock.json",
    "scripts/extract/repeat-poses.mjs",
    "package.json",
    "ui_clone/fast/motion.py",
    "ui_clone/fast/motion_pixels.py",
    "ui_clone/fast/repeat_audit.py",
    "ui_clone/fast/repeat_evidence.py",
    "ui_clone/fast/repeat_frames.py",
    "ui_clone/fast/repeat_plan.py",
    "ui_clone/fast/repeat_report.py",
    "ui_clone/fast/repeat_trace.py",
]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(out: Path, spec: dict[str, Any]) -> dict[str, Any]:
    raw = (out / "capture.json").read_bytes()
    capture = json.loads(raw)
    if any(capture.get(k) != value for k, value in spec.items()):
        raise ValueError("Capture does not match the planned experiment")
    manifest = build_recording_manifest(
        ROOT,
        FILES,
        browser_version=capture["browserVersion"],
        tool_version="playwright-core/" + capture["playwrightVersion"],
    )
    result = analyze(capture, out)
    if spec["options"].get("stream"):
        from ui_clone.fast.repeat_recording import attach_stream

        attach_stream(capture, result, out)
    return dict(
        **spec,
        driver="repeat-audit",
        diagnosticOnly=True,
        acceptanceEligible=False,
        wholeCloneCertified=False,
        manifest=manifest,
        captureSha256=hashlib.sha256(raw).hexdigest(),
        specSha256=_digest(out / "spec.json"),
        **result,
    )


def save_report(out: Path, report: dict[str, Any]) -> None:
    (out / "motion.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (out / "motion.html").write_text(render_repeat(report), encoding="utf-8")


def run_repeat_audit(
    args: argparse.Namespace,
    out: Path,
    record: Callable[..., subprocess.CompletedProcess[str]],
) -> int:
    plan = read_plan(args.repeat_plan, width=args.width, height=args.height)
    options = dict(
        width=args.width,
        height=args.height,
        selector=args.selector,
        readyWaitMs=args.ready_wait_ms,
        plan=plan,
    )
    if args.repeat_stream:
        options["stream"] = True
        if not any(a["timesMs"] or a["phases"] for a in plan["actions"]):
            raise ValueError("--repeat-stream requires planned times or phases")
    spec = dict(reference=args.url, candidate=args.against, options=options)
    shots = (
        2
        + sum(
            2 * action["settled"] + len(action["timesMs"]) + len(action["phases"])
            for action in plan["actions"]
        )
        + len(plan.get("controlled", {}).get("fractions", []))
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(out.parent).free < 6 * shots * args.width * args.height * 4:
        raise ValueError("Insufficient free space for the planned six sets of screenshots")
    out.mkdir(exist_ok=False)
    path = out / "spec.json"
    path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    inputs = [path, *(ROOT / name for name in FILES)]
    before = [_digest(f) for f in inputs]
    started = time.monotonic()
    try:
        proc = record(["node", str(ROOT / RECORDER), str(out), str(path)], timeout=1800)
        if proc.returncode:
            raise ValueError(
                proc.stderr.strip()[:1500] or f"Recorder exited with code {proc.returncode}"
            )
        if args.repeat_stream:
            proc = record(
                ["node", str(ROOT / RECORDER), str(out), str(path), "--stream"], timeout=1200
            )
            if proc.returncode:
                raise ValueError(
                    proc.stderr.strip()[:1500] or f"Stream exited with code {proc.returncode}"
                )
        if before != [_digest(f) for f in inputs]:
            raise ValueError("Recording inputs changed during capture")
        report = summarize(out, spec)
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
        report = dict(
            **spec,
            driver="repeat-audit",
            diagnosticOnly=True,
            acceptanceEligible=False,
            wholeCloneCertified=False,
            status="incomplete",
            issues=[str(exc)[:1500]],
        )
        code = 2
    report["wallSeconds"] = round(time.monotonic() - started, 3)
    save_report(out, report)
    print(
        json.dumps(
            dict(
                status=report["status"],
                diagnosticOnly=True,
                acceptanceEligible=False,
                report=str(out / "motion.html"),
                evidence=str(out / "motion.json"),
                issues=report["issues"],
            )
        )
    )
    return code
