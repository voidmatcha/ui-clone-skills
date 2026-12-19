"""Exercise the real repeat recorder with separate input, image, seek and stream visits."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest


def test_repeat_capture(http_server: str, tmp_path: Path, repo_root: Path) -> None:
    plan = dict(
        schemaVersion=1,
        stateSelector="span",
        actions=[
            dict(
                id="advance",
                type="wheel",
                deltaY=300,
                x=40,
                y=25,
                metric="radius",
                metricSelector="#radius",
                durationMs=350,
                timesMs=[170],
                phases=[dict(direction="up", value=2, tolerance=0)],
            )
        ],
        controlled=dict(kind="waapi", selector=".card", name="move", fractions=[0, 0.5, 1]),
    )
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    out = tmp_path / "evidence"
    url = http_server + "repeat.html"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ui_clone.fast",
            "motion",
            url,
            "--against",
            url + "?candidate",
            "--selector",
            "main",
            "--width",
            "160",
            "--height",
            "100",
            "--driver",
            "repeat-audit",
            "--repeat-plan",
            str(path),
            "--repeat-stream",
            "--out",
            str(out),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode in (0, 1), proc.stderr + proc.stdout
    result = json.loads((out / "motion.json").read_text())
    assert not result["acceptanceEligible"]
    assert len(result["streams"]) == 6 and all(s["count"] >= 2 for s in result["streams"].values())
    poses = [s for s in result["slots"] if s["kind"] == "controlled"]
    assert [s["frames"]["r1"]["localTimeMs"] for s in poses] == [250, 750, 1250]
    assert all(s["measurement"]["exact"] for s in poses)
    assert all(len(s["measurement"]["pairs"]) == 15 for s in result["slots"])
    raw = json.loads((out / "capture.json").read_text())
    for run in raw["runs"].values():
        row = run["trace"]["actions"]["advance"]
        assert row["samples"][0]["value"] == 0.000012
        assert row["events"][0]["trusted"] and not row["shots"]
        assert row["samples"][-1]["ms"] <= row["final"]["ms"]
        assert (row["samples"][0]["state"], row["final"]["state"]) == ("1", "2")


@pytest.mark.parametrize("horizontal", [False, True])
def test_repeat_inner_scroll_rejects_stationary_candidate(
    http_server: str, tmp_path: Path, repo_root: Path, horizontal: bool
) -> None:
    action = dict(
        id="inner", type="wheel", deltaY=160, x=80, y=50, metric="scrollTop",
        metricSelector="main", durationMs=400,
    )
    if horizontal:
        action.update(metric="scrollLeft", deltaX=action.pop("deltaY"))
    path = tmp_path / "inner.json"
    path.write_text(json.dumps(dict(schemaVersion=1, actions=[action])))
    out = tmp_path / "inner"
    url = http_server + "repeat-inner.html" + ("?horizontal" if horizontal else "")
    proc = subprocess.run(
        [
            sys.executable, "-m", "ui_clone.fast", "motion", url, "--against", url + ("&stuck" if horizontal else "?stuck"),
            "--selector", "main", "--width", "160", "--height", "100", "--driver", "repeat-audit",
            "--repeat-plan", str(path), "--out", str(out),
        ],
        cwd=repo_root, capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 1, proc.stderr + proc.stdout
    report = json.loads((out / "motion.json").read_bytes())
    assert not report["acceptanceEligible"]
    assert any("No scroll displacement" in m for m in report["issues"])
    raw = json.loads((out / "capture.json").read_bytes())
    for key, runs in raw["runs"].items():
        row = runs["trace"]["actions"]["inner"]
        assert row["events"][0]["trusted"]
        event = row["events"][0]
        assert (event["deltaX"], event["deltaY"]) == ((160, 0) if horizontal else (0, 160))
        assert row["preInput"]["value"] == 0
        assert row["preInput"]["at"] <= row["events"][0]["at"]
        assert row["final"]["value"] == (160 if key.startswith("r") else 0)
    assert not any(
        m.startswith("r") and "No scroll displacement" in m for m in report["issues"]
    )
