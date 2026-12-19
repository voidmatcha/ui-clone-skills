"""The timestamped lane is comparable only with calibrated clocks and input traces."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_repeat_audit import _args, _capture, _shot

from ui_clone.fast import motion


def _recordings(out: Path, spec: dict[str, Any], defect: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out / "capture.json").read_text())
    assert data["options"]["stream"] is True and data["options"] == spec["options"]
    for key, run in data["runs"].items():
        folder = out / key / "stream"
        folder.mkdir()
        visit = run["trace"]
        visit.update(
            beforeClock=dict(origin=1000, wall=1200, before=200, after=200),
            afterClock=dict(origin=1000, wall=3000, before=2000, after=2000),
        )
        row = visit["actions"]["next"]
        row["samples"][1]["ms"] = 55
        if key == "c1":
            if defect == "clock":
                visit["afterClock"]["wall"] += 10
            if defect == "load":
                row["samples"][2]["ms"] = 108
            if defect == "untrusted":
                row["events"][0]["trusted"] = False
        run.clear()
        run["stream"] = visit
        receipt = dict(
            status="captured",
            stopReason="stop-file",
            receivedFrames=1,
            acknowledgedFrames=1,
            retainedFrames=1,
        )
        if defect == "incomplete" and key == "c1":
            receipt["acknowledgedFrames"] = 0
        (folder / "receipt.json").write_text(json.dumps(receipt))
        frame = _shot(folder, "frames/f-000001.png", {}, {})
        frame.update(index=1, metadata={"timestamp": 2.12})
        if key == "c1" and defect == "hash":
            frame["sha256"] = "0" * 64
        (folder / "frames.jsonl").write_text(json.dumps(frame) + "\n")
    if defect == "changed":
        data["options"]["height"] = 100
    return data


@pytest.mark.parametrize(
    "defect", ["", "clock", "load", "untrusted", "incomplete", "hash", "changed"]
)
def test_timestamped_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: str) -> None:
    out = tmp_path / "evidence"

    def record(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
        spec = json.loads(Path(command[3]).read_text())
        if command[-1] == "--stream":
            stream = _recordings(out, spec, defect)
            (out / "stream.json").write_text(json.dumps(stream))
        else:
            (out / "capture.json").write_text(json.dumps(_capture(out, spec)))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(motion, "_record", record)
    code = motion.main([*_args(out), "--repeat-stream"])
    result = json.loads((out / "motion.json").read_text())
    assert not result["acceptanceEligible"]
    if defect == "changed":
        assert code == 2 and "differs" in result["issues"][0]
        return
    assert code == (1 if defect else 0)
    assert len(result["slots"]) == 7 and result["slots"][-1]["stream"]
    assert result["slots"][-1]["measurement"]["exact"] == (not defect)
    if defect == "load":
        assert any("Last change" in error for error in result["actions"][-1]["issues"])
