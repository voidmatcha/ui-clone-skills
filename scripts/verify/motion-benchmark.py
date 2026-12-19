#!/usr/bin/env python3
"""Run serial local motion controls and retain inconclusive measurements."""
from __future__ import annotations

import argparse
import functools
import html
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import IO, Any

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "motion_benchmark"
FAULTS = ("easing", "duration", "distance", "frozen")
GAPS = [
    "Only local CSS scroll-action fixtures are measured. No peer or live-site performance is established.",
    "Trigger thresholds within the 0 to 200px action interval are not resolved by this benchmark.",
    "Click, hover reversal, media playback, GPU motion and network loading are not measured.",
    "A frozen candidate may be unmeasurable. Inconclusive cases remain in the denominator and never count as detection.",
    "Times include browser startup and reference repetition. Model tokens, monetary cost and human repair time are not measured.",
]


def export_demo(out: Path, case: dict[str, Any]) -> None:
    """Re-render the measured easing example with portable fixture names."""
    if case["variant"] != "easing" or case["status"] != "different":
        return
    sys.path.insert(0, str(ROOT))
    from ui_clone.fast.motion_report import render_report

    detail = json.loads(Path(case["report"]).read_text())
    detail.update(referenceUrl="reference.html", implementationUrl="easing.html")
    (out / "motion-demo.html").write_text(render_report(detail), encoding="utf-8")


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def execute_command(command: list[str], log: IO[str], timeout: float) -> subprocess.CompletedProcess[str]:
    process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        # Signal the owned group so recorder children receive cancellation too.
        try:
            os.killpg(process.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)
        raise
    return subprocess.CompletedProcess(command, process.returncode)


def run_case(base: str, variant: str, out: Path, timeout: float) -> dict[str, Any]:
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "ui_clone.fast", "motion", base + "reference.html",
        "--against", base + variant + ".html", "--selector", ".action-label",
        "--out", str(out), "--mode", "scroll-action", "--start-px", "0", "--end-px", "200",
    ]
    start = time.monotonic()
    result: dict[str, Any] = {"variant": variant, "command": command, "status": "error"}
    try:
        with out.with_suffix(".log").open("x") as log:
            proc = execute_command(command, log, timeout)
        result["exitCode"] = proc.returncode
        report = json.loads((out / "motion.json").read_text())
        status = report.get("status") if isinstance(report, dict) else None
        expected_exit = 0 if status in ("match", "observed") else 1
        if (status not in ("match", "different", "unmeasurable")
                or report.get("schemaVersion") != 1 or report.get("diagnosticOnly") is not True
                or report.get("wholeCloneCertified") is not False or proc.returncode != expected_exit):
            raise ValueError("Invalid motion diagnostic envelope or inconsistent exit code")
        result.update(status=status, report=str(out / "motion.json"), html=str(out / "motion.html"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result["error"] = str(exc)
    result["wallSeconds"] = round(time.monotonic() - start, 3)
    return result


def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    healthy = [case for case in cases if case["variant"] == "reference"]
    faulty = [case for case in cases if case["variant"] != "reference"]
    mismatches = sum(case["status"] == "different" for case in healthy)
    healthy_unknown = sum(case["status"] not in ("match", "different") for case in healthy)
    detected = sum(case["status"] == "different" for case in faulty)
    inconclusive = sum(case["status"] not in ("match", "different") for case in faulty)
    return {
        "healthyRuns": len(healthy), "healthyMismatches": mismatches,
        "healthyInconclusive": healthy_unknown,
        "healthyFalseAlarmRate": mismatches / len(healthy) if healthy and not healthy_unknown else None,
        "faultCases": len(faulty), "detectedFaults": detected, "faultInconclusive": inconclusive,
        "faultDetectionRate": detected / len(faulty) if faulty else None,
        "missedFaults": sum(case["status"] == "match" for case in faulty),
        "allMeasured": not any(case["status"] not in ("match", "different") for case in cases),
    }


def render_report(report: dict[str, Any]) -> str:
    rows = ""
    for case in report["cases"]:
        label = html.escape(case["variant"])
        if case.get("html"):
            link = Path(case["html"]).parent.name
            if link and link[0].isdigit() and link.replace("-", "").isalnum():
                label = f'<a href="{link}/motion.html">{label}</a>'
        cells = "".join("<td>" + html.escape(str(case.get(key, ""))) + "</td>"
                        for key in ("status", "wallSeconds", "error"))
        rows += f"<tr><td>{label}</td>{cells}</tr>"
    gaps = "".join("<li>" + html.escape(gap) + "</li>" for gap in GAPS)
    counts = report["summary"]
    summary = html.escape(
        f"Detected faults: {counts.get('detectedFaults', 0)} / {counts.get('faultCases', 0)}. "
        f"Healthy mismatches: {counts.get('healthyMismatches', 0)} / {counts.get('healthyRuns', 0)}. "
        f"Inconclusive: {counts.get('healthyInconclusive', 0) + counts.get('faultInconclusive', 0)}."
    )
    return ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport "
            "content='width=device-width,initial-scale=1'><title>Local motion benchmark</title>"
            "<style>body{font:16px/1.6 system-ui;max-width:960px;margin:30px auto;padding:16px}"
            "table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccc;"
            "text-align:left}pre{overflow:auto}li{margin:8px}</style><h1>Local motion benchmark</h1>"
            "<p>Serial controls and intentionally changed CSS motion, measured in Chrome.</p>"
            "<p>" + summary + "</p><table><tr><th>Case</th><th>Observation</th><th>Seconds</th><th>Error</th></tr>"
            + rows + "</table><p><a href=benchmark.json>Download measurements</a></p><h2>Coverage and limits</h2><ul>" + gaps + "</ul></html>")


def positive(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite positive number")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=positive, default=180)
    args = parser.parse_args(argv)
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be a new directory to preserve earlier evidence")
    if not FIXTURES.is_dir():
        parser.error("benchmark fixtures are unavailable")
    out.mkdir(parents=True)
    handler = functools.partial(QuietHandler, directory=str(FIXTURES))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cases = []
    try:
        base = f"http://127.0.0.1:{server.server_port}/"
        for index, variant in enumerate(["reference"] * args.repeats + list(FAULTS)):
            case = run_case(base, variant, out / f"{index:02}-{variant}", args.timeout)
            cases.append(case)
            export_demo(out, case)
            report = {"schemaVersion": 1, "diagnosticOnly": True, "wholeCloneCertified": False,
                      "cases": cases, "summary": summarize(cases), "notMeasured": GAPS}
            (out / "benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
            (out / "benchmark.html").write_text(render_report(report))
            print(f"{variant} {case['status']} {case['wallSeconds']}s", flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    summary = summarize(cases)
    return 0 if (summary["allMeasured"] and not summary["healthyMismatches"]
                 and summary["detectedFaults"] == summary["faultCases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
