"""Check capture diagnostics as a consumer of the real input audit."""

from __future__ import annotations

import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from ui_clone.fast import input_audit

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("suite", ["capture-ready.test.mjs", "capture-ready.browser.mjs"])
def test_capture_diagnostics(suite: str) -> None:
    if "browser" in suite and not os.environ.get("UI_CLONE_CHROMIUM_PATH"):
        pytest.skip("Set UI_CLONE_CHROMIUM_PATH for offline browser fixtures")
    result = subprocess.run(
        ["node", "--test", str(ROOT / "tests" / suite)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Local Chromium required")
def test_recorded_failure_reaches_the_report_without_retry(tmp_path: Path) -> None:
    visits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            visits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<!doctype html><p>Static content</p>")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    url = f"http://127.0.0.1:{server.server_port}/fixture"
    spec = dict(
        reference=url,
        candidate=url,
        inputs=None,
        options=dict(
            selector="#missing",
            width=200,
            height=200,
            durationMs=120,
            stepMs=30,
            startPx=0,
            endPx=100,
            readyWaitMs=0,
        ),
    )
    out = tmp_path / "capture"

    def record(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True, timeout=min(timeout, 45)
        )

    thread.start()
    try:
        report = input_audit.measure(spec, out, record)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert not report.get("executionError"), report.get("reason")
    assert report["status"] == "unmeasurable"
    assert report["acceptanceEligible"] is False
    assert "skills/ui-capture/scripts/capture-ready/index.js" in [
        file["path"] for file in report["manifest"]["files"]
    ]
    capture = json.loads((out / "capture.json").read_text())
    assert sorted(capture["clock"]) == ["a", "b", "c"]
    assert visits.count("/fixture") == len(capture["clock"]) + len(capture["wheel"])
    for row in capture["clock"].values():
        assert row["status"] == "unmeasurable"
        assert "selector" in row["issues"][0]
        assert row["afterFailure"]["reasons"] == ["missing-target"]
        assert row["afterFailure"]["acceptanceEligible"] is False
    assert "missing-target" in (out / "motion.html").read_text()
