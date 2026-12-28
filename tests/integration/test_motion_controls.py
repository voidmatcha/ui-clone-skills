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
from PIL import Image

from ui_clone.fast import native_trace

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


@pytest.mark.parametrize("point", [None, "45,55"])
def test_hover_uses_one_position_across_different_target_widths(
    http_server: str, tmp_path: Path, point: str | None
) -> None:
    url = http_server + "target-paint.html"
    plan = native_trace.parse_plan([
        url, url + "?wider", "--selector", "article", "--hover", "article",
        "--width", "300", "--height", "160", "--ready-ms", "200",
        "--duration-ms", "500", "--fast-png", "--out", str(tmp_path / "trace"),
        *(["--hover-at", point] if point else []),
    ])
    expected = [45, 55] if point else [70, 70]
    report, rows = native_trace.capture(plan)
    assert report["hoverPoint"] == expected
    for row in rows.values():
        assert not row["problems"] and len(row["steps"]) == 2
        assert row["initial"]["point"] == expected
        for step, xy in zip(row["steps"], [expected, [0, 0]], strict=True):
            event, = step["events"]
            assert event["trusted"] and [event["x"], event["y"]] == xy
    assert rows["c"]["initial"]["start"]["width"] == 84


def test_identical_screens_can_hide_an_unpainted_subject(http_server: str, tmp_path: Path) -> None:
    url = http_server + "target-paint.html"
    plan = native_trace.parse_plan([
        url, url + "?decoy", "--selector", "article", "--wheel=120,120,120",
        "--width", "300", "--height", "160", "--ready-ms", "200",
        "--duration-ms", "500", "--fast-png", "--out", str(tmp_path / "trace"),
    ])
    plan["targetProbe"] = True
    report, rows = native_trace.capture(plan)
    assert report["acceptanceEligible"] is False
    for name in ("idle", "0-end", "1-end", "2-end"):
        original = rows["a"]["probes"][name]
        assert original["hitMask"] == 31 and original["hits"] == 5 and original["paint"] is True
        left = tmp_path / "trace" / f"a-{name}.png"
        right = tmp_path / "trace" / f"c-{name}.png"
        with Image.open(left) as a, Image.open(right) as c:
            assert a.size == c.size and a.convert("RGB").tobytes() == c.convert("RGB").tobytes()
    decoy = rows["c"]["probes"]
    assert decoy["0-end"]["hits"] == 0
    assert decoy["1-end"]["hits"] == 5 and decoy["1-end"]["paint"] is False
    assert decoy["2-end"]["hits"] == 3 and decoy["2-end"]["hitMask"] == 0b10101


def test_nested_and_generated_paint_and_bounded_inspection(http_server: str, tmp_path: Path) -> None:
    url = http_server + "target-paint.html"
    plan = native_trace.parse_plan([
        url, url + "?nested", "--selector", "article", "--wheel=120,120,120,120",
        "--width", "400", "--height", "160", "--ready-ms", "200",
        "--duration-ms", "500", "--fast-png", "--out", str(tmp_path / "trace"),
    ])
    plan["targetProbe"] = True
    _, rows = native_trace.capture(plan)
    probes = rows["c"]["probes"]
    assert probes["0-end"]["paint"] is True
    assert probes["1-end"]["paint"] is True
    assert probes["2-end"]["paint"] is None
    assert probes["3-end"]["paint"] is False and probes["3-end"]["overlappingCanvas"]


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
