#!/usr/bin/env python3
"""Measure native hover exit, scroll trigger and video progression controls locally."""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ui_clone.fast.recon import AgentBrowser  # noqa: E402
from ui_clone.fast.runtime_states import capture, compare_case, validate_spec  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/motion_benchmark/interaction.html"
DEFINITIONS: list[dict[str, Any]] = [
    {"id": "hover-exit", "selector": "#card", "attributes": ["data-active"],
     "steps": [{"action": "move", "x": 500, "y": 500}, {"action": "hover", "selector": "#card"},
               {"action": "move", "x": 500, "y": 500}]},
    {"id": "trigger", "selector": "header", "attributes": ["data-active"],
     "steps": [{"action": "wait"}, {"action": "scroll", "direction": "down", "pixels": 100},
               {"action": "scroll", "direction": "up", "pixels": 100}]},
    {"id": "frozen-video", "selector": "video", "video": True,
     "steps": [{"action": "wait", "waitMs": 1000}, {"action": "wait", "waitMs": 1000}]},
]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def definitions() -> list[dict[str, Any]]:
    return validate_spec({"schemaVersion": 1, "cases": [
        {**case, "sourceEvidence": "interaction.html#" + str(case["id"])} for case in DEFINITIONS]})


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    healthy = [row for row in rows if row["variant"] == "control"]
    faults = [row for row in rows if row["variant"] != "control"]
    def unknown(row: dict[str, Any]) -> bool:
        return row["status"] not in ("PASS", "MISMATCH")
    return {"healthyRuns": len(healthy), "falseAlarms": sum(row["status"] == "MISMATCH" for row in healthy),
            "healthyInconclusive": sum(unknown(row) for row in healthy),
            "faultRuns": len(faults), "detectedFaults": sum(row["status"] == "MISMATCH" for row in faults),
            "faultInconclusive": sum(unknown(row) for row in faults),
            "detectionRate": sum(row["status"] == "MISMATCH" for row in faults) / len(faults) if faults else None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be new to retain earlier evidence")
    if not shutil.which("ffmpeg"):
        parser.error("ffmpeg is required to generate a local video")
    out.mkdir(parents=True)
    shutil.copyfile(FIXTURE, out / "interaction.html")
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=180x100:rate=24", "-t", "4", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(out / "sample.mp4")], check=True, timeout=30)
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(out)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    rows: list[dict[str, Any]] = []
    report: dict[str, Any] = {"schemaVersion": 1, "diagnosticOnly": True, "wholeCloneCertified": False,
                             "kind": "native-interaction-controls", "cases": rows,
                             "notMeasured": ["Full-page visual parity, motion trajectory, real sites and peer tools"],
                             "sourceSha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest()}
    prefix = "ib-" + uuid.uuid4().hex[:8]
    try:
        for case in definitions():
            for variant in ("control", case["id"]):
                traces = []
                start = time.monotonic()
                for role, choice in (("ref", "control"), ("impl", variant)):
                    browser = AgentBrowser(prefix + "-" + role)
                    try:
                        traces.append(capture(browser, f"http://127.0.0.1:{server.server_port}/interaction.html?variant={choice}",
                                              case, 1440, 900))
                    finally:
                        try:
                            browser.close()
                        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                            if traces:
                                traces[-1]["cleanupError"] = str(exc)
                row = {**compare_case(case, *traces), "variant": variant, "definition": case,
                       "reference": traces[0], "implementation": traces[1],
                       "wallSeconds": round(time.monotonic() - start, 3)}
                if any(trace.get("cleanupError") for trace in traces):
                    row["status"] = "UNMEASURABLE"
                rows.append(row)
                report["summary"] = summarize(rows)
                (out / "interaction-benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
                print(case["id"], variant, row["status"], row["issues"], flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    summary = summarize(rows)
    return 0 if (not summary["falseAlarms"] and not summary["healthyInconclusive"]
                 and summary["detectedFaults"] == summary["faultRuns"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
