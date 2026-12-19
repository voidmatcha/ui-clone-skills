"""Reproduce the second local pilot and exercise late or missing frames."""

from __future__ import annotations

import functools
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TRANSITION = "transition:transform 640ms cubic-bezier(.35,.1,.65,.9);"
VARIANTS = {
    "a": ("cubic-bezier(.35,.1,.65,.9)", "linear"),
    "b": (TRANSITION, "transition-property:transform;transition-duration:0.64s;"
          "transition-timing-function:cubic-bezier(0.35,0.1,0.65,0.9);transition-delay:0s;"),
    "c": ("translateX(96px)", "translateX(0px)"),
    "d": (TRANSITION, TRANSITION),
    "e": ("640ms", "960ms"),
    "late": ("'scroll',update", "'scroll',()=>setTimeout(update,850)"),
    "stalled": ("<script>", "<script>window.requestAnimationFrame=()=>0;</script><script>"),
}


@pytest.fixture(scope="module")
def ledger(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    directory = tmp_path_factory.mktemp("ledger")
    source = (ROOT / "tests/fixtures/motion_benchmark/ledger.html").read_text()
    pages = {"reference.html": source}
    for name, (before, after) in VARIANTS.items():
        assert source.count(before) == 1
        pages[name + ".html"] = source.replace(before, after)
    for filename, content in pages.items():
        (directory / filename).write_text(content)

    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(directory))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.mark.parametrize(("candidate", "expected"), [
    ("a", "different"), ("b", "match"), ("c", "different"), ("d", "match"), ("e", "different"),
    ("late", "unmeasurable"), ("stalled", "unmeasurable"),
])
def test_motion_controls(ledger: str, tmp_path: Path, candidate: str, expected: str) -> None:
    out = tmp_path / "motion"
    proc = subprocess.run([
        sys.executable, "-m", "ui_clone.fast", "motion", ledger + "reference.html",
        "--against", ledger + candidate + ".html", "--selector", "#status-note",
        "--out", str(out), "--mode", "scroll-action", "--start-px", "0", "--end-px", "200",
        "--width", "1440", "--height", "900",
    ], capture_output=True, text=True, timeout=75, cwd=ROOT)
    assert proc.returncode == (0 if expected == "match" else 1), proc.stderr
    report = json.loads((out / "motion.json").read_text())
    assert report["status"] == expected, report.get("reason")
    assert report["referenceRepeated"] and not report["wholeCloneCertified"]
    if candidate == "c":
        assert report["stationaryCandidate"]["frameTimes"][-1] >= 1640
    if expected == "unmeasurable":
        assert "comparison" not in report and "stationaryCandidate" not in report
        reason = "outside the detection window" if candidate == "late" else "frame sampling did not finish"
        assert reason in report["reason"]
