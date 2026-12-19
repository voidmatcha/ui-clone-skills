"""Repeat diagnostics retain failed runs and never make acceptance claims."""

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import motion
from ui_clone.fast.repeat_audit import summarize
from ui_clone.fast.repeat_frames import KEYS

Record = dict[str, Any]


def _point(ms: int, value: int = 1) -> Record:
    return dict(ms=ms, state=str(value), value=value)


def _shot(out: Path, file: str, a: Record, b: Record) -> Record:
    path = out / file
    path.parent.mkdir(exist_ok=True)
    image = Image.new("RGB", (8, 8), "red")
    image.putpixel((0, 0), (10, 70, 60))
    image.save(path)
    return dict(file=file, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), before=a, after=b)


def _spec() -> Record:
    action = dict(
        id="next",
        type="wheel",
        deltaY=320,
        x=3,
        y=4,
        durationMs=200,
        timesMs=[120],
        phases=[dict(direction="up", value=1, tolerance=0)],
        settled=True,
        metric="stateNumber",
    )
    controlled = dict(kind="waapi", name="rise", selector="div", fractions=[0.5])
    plan = dict(schemaVersion=1, actions=[action], stateSelector="span", controlled=controlled)
    return dict(
        reference="https://ref.example/",
        candidate="https://clone.example/",
        options=dict(width=8, height=8, readyWaitMs=0, selector="main", plan=plan),
    )


def _capture(out: Path, spec: Record) -> Record:
    runs: Record = {}
    for key in KEYS:
        url = spec["reference" if key.startswith("r") else "candidate"]
        runs[key] = {}
        for group in ("trace", "phase", "visual", "controlled"):
            shots: Record = {}
            visit: Record = dict(issues=[], url=url, actions={}, shots=shots)
            runs[key][group] = visit
            if group == "controlled":
                pose = dict(
                    kind="waapi",
                    name="rise",
                    selector="div",
                    fraction=0.5,
                    delayMs=300,
                    activeDurationMs=500,
                    localTimeMs=550,
                    scope="controlled-target",
                )
                shots["0"] = _shot(out, key + "/controlled-0.png", pose, pose.copy())
                continue
            event = dict(type="wheel", deltaY=320, deltaMode=0, x=3, y=4, at=1000, trusted=True)
            samples = [_point(0, 0), _point(50, 0), _point(100), _point(150), _point(200)]
            row: Record = dict(
                issues=[], events=[event], samples=samples, final=_point(550), shots={}
            )
            visit["actions"]["next"] = row
            if group == "phase":
                shot = _shot(out, key + "/next-phase-0.png", _point(105), _point(130))
                row["shots"]["phase-0"] = dict(shot, crossing=2)
            if group == "visual":
                for label, at in (("a", 260), ("b", 405)):
                    shots[label] = _shot(
                        out, f"{key}/initial-{label}.png", _point(at, 0), _point(at + 20, 0)
                    )
                    row["shots"]["stable-" + label] = _shot(
                        out, f"{key}/next-stable-{label}.png", _point(at), _point(at + 20)
                    )
                row["shots"]["time-0"] = _shot(
                    out, key + "/next-time-0.png", _point(110), _point(130)
                )
    return dict(**spec, runs=runs, browserVersion="test", playwrightVersion="test")


def _args(out: Path) -> list[str]:
    path = out.parent / "plan.json"
    spec = _spec()
    path.write_text(json.dumps(spec["options"]["plan"]))
    return [
        spec["reference"],
        "--against",
        spec["candidate"],
        "--selector",
        "main",
        "--width",
        "8",
        "--height",
        "8",
        "--driver",
        "repeat-audit",
        "--repeat-plan",
        str(path),
        "--out",
        str(out),
    ]


@pytest.mark.parametrize("metric", ["scrollY", "scrollTop"])
def test_stationary_wheel_with_changing_label_is_unresolved(tmp_path: Path, metric: str) -> None:
    spec = _spec()
    action = spec["options"]["plan"]["actions"][0]
    action["metric"] = metric
    if metric == "scrollTop":
        action["metricSelector"] = "#home"
    raw = _capture(tmp_path, spec)
    for visit in raw["runs"].values():
        for sample in visit["trace"]["actions"]["next"]["samples"]:
            sample["value"] = 0
    (tmp_path / "capture.json").write_text(json.dumps(raw))
    (tmp_path / "spec.json").write_text(json.dumps(spec))
    report = summarize(tmp_path, spec)
    assert report["status"] == "incomplete"
    assert any("No scroll displacement" in message for message in report["issues"])


def test_run_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "evidence"

    def record(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
        assert command[1].endswith("capture-repeat-audit.mjs") and timeout > 0
        spec = json.loads(Path(command[-1]).read_text())
        (out / "capture.json").write_text(json.dumps(_capture(out, spec)))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(motion, "_record", record)
    args = _args(out)
    assert motion.main(args) == 0
    report = json.loads((out / "motion.json").read_text())
    assert report["status"] == "observed" and report["diagnosticOnly"]
    assert not report["acceptanceEligible"] and not report["wholeCloneCertified"]
    assert report["manifest"]["browserVersion"] == "test"
    assert [s["kind"] for s in report["slots"]] == [
        "static",
        "time",
        "phase",
        "static",
        "controlled",
    ]
    assert all(s["measurement"]["exact"] for s in report["slots"])
    assert len(report["actions"][0]["pairs"]) == 15
    assert "repeat-data" in (out / "motion.html").read_text()
    assert motion.main(args) == 2


@pytest.mark.parametrize(
    "defect",
    [
        "missing",
        "untrusted",
        "wrong delta",
        "late",
        "nonoverlap",
        "phase",
        "unstable",
        "changed file",
        "seek",
        "no motion",
        "time reversal",
        "state",
    ],
)
def test_bad_evidence_retained(tmp_path: Path, defect: str) -> None:
    spec = _spec()
    raw = _capture(tmp_path, spec)
    visit = raw["runs"]["r1"]
    action = visit["trace"]["actions"]["next"]
    visual = visit["visual"]["actions"]["next"]["shots"]
    slot = None
    if defect == "missing":
        del raw["runs"]["c2"]
        slot = 0
    elif defect == "untrusted":
        action["events"][0]["trusted"] = False
    elif defect == "wrong delta":
        action["events"][0]["deltaY"] = -320
    elif defect == "late":
        visual["time-0"]["after"]["ms"] = 175
        slot = 1
    elif defect == "nonoverlap":
        visual["time-0"].update(before=_point(135), after=_point(148))
        slot = 1
    elif defect == "phase":
        visit["phase"]["actions"]["next"]["shots"]["phase-0"]["crossing"] = 3
        slot = 2
    elif defect == "unstable":
        visual["stable-a"]["after"]["value"] = 2
        slot = 3
    elif defect == "changed file":
        (tmp_path / "r1/initial-a.png").write_bytes(b"bad")
        slot = 0
    elif defect == "seek":
        visit["controlled"]["shots"]["0"]["after"]["localTimeMs"] = 700
        slot = 4
    elif defect == "no motion":
        action["samples"] = [_point(ms) for ms in range(0, 201, 50)]
    elif defect == "time reversal":
        action["samples"][-1]["ms"] = action["final"]["ms"] + 1
    else:
        visual["time-0"]["after"]["state"] = "another"
        slot = 1
    (tmp_path / "capture.json").write_text(json.dumps(raw))
    (tmp_path / "spec.json").write_text(json.dumps(spec))
    report = summarize(tmp_path, spec)
    assert report["status"] == "incomplete"
    if slot is not None:
        m = report["slots"][slot]["measurement"]
        assert not m["exact"] and m["status"] == "incomplete"
        assert m["pairs"] and all(p["ssim"] == 1 for p in m["pairs"])
    else:
        assert report["actions"][0]["status"] == "incomplete"


@pytest.mark.parametrize(
    "args",
    [
        ["--duration-ms", "200"],
        ["--via-px", "300"],
        ["--mode", "scroll-progress"],
        ["--control-css"],
        ["--driver", "input-audit"],
        ["--step-ms", "12"],
    ],
)
def test_cli_rejects_other_driver_options(tmp_path: Path, args: list[str]) -> None:
    out = tmp_path / "evidence"
    assert motion.main(_args(out) + args) == 2 and not out.exists()


def test_changed_spec_is_not_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "evidence"

    def record(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
        Path(command[-1]).write_text("{}")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(motion, "_record", record)
    assert motion.main(_args(out)) == 2
    assert "inputs changed" in (out / "motion.json").read_text()


def test_state_timing_separates_cross_pair_delay_from_repeat_variation() -> None:
    from ui_clone.fast.repeat_evidence import _trace_action

    action = {"id": "open", "durationMs": 400, "metric": "opacity"}
    runs: Record = {}
    for key in KEYS:
        switch = 80 if key.startswith("r") else 240
        samples = [dict(ms=t, value=t / 400, state="closed" if t < switch else "open")
                   for t in range(0, 401, 16)]
        runs[key] = {"trace": {"issues": [], "actions": {"open": {"samples": samples, "inputIssues": []}}}}
    result = _trace_action(action, runs)
    assert result["stateTiming"] == {
        "reference": {"overlap": 3}, "candidate": {"overlap": 3}, "cross": {"later": 9},
    }
    assert all(p["trajectory"]["maxAbsoluteError"] == 0 for p in result["pairs"])
    runs["r1"]["trace"]["issues"] = ["Missing input"]
    partial = _trace_action(action, runs)
    assert partial["stateTiming"]["reference"] == {"incomplete": 2, "overlap": 1}
    assert partial["stateTiming"]["cross"] == {"incomplete": 3, "later": 6}
    assert partial["status"] == "incomplete"


@pytest.mark.parametrize("defect", ["wrong-axis", "diagonal", "boolean", "missing-y", "stationary", "none"])
def test_horizontal_scroll_receipts(tmp_path: Path, defect: str) -> None:
    spec = _spec()
    action = spec["options"]["plan"]["actions"][0]
    action.update(metric="scrollLeft", metricSelector=".row", deltaX=action.pop("deltaY"))
    raw = _capture(tmp_path, spec)
    for visit in raw["runs"].values():
        for group in ("trace", "visual", "phase"):
            row = visit[group]["actions"]["next"]
            row["events"][0].update(deltaX=320, deltaY=0)
            row["preInput"] = dict(value=row["samples"][0]["value"], at=980)
    row = raw["runs"]["r1"]["trace"]["actions"]["next"]
    e = row["events"][0]
    if defect == "wrong-axis":
        e.update(deltaY=320, deltaX=0)
    elif defect == "diagonal":
        e["deltaY"] = 1
    elif defect == "boolean":
        e["deltaY"] = False
    elif defect == "missing-y":
        del e["deltaY"]
    elif defect == "stationary":
        for sample in row["samples"]:
            sample["value"] = row["preInput"]["value"]
    (tmp_path / "capture.json").write_text(json.dumps(raw))
    (tmp_path / "spec.json").write_text(json.dumps(spec))
    report = summarize(tmp_path, spec)
    assert not report["acceptanceEligible"]
    if defect == "none":
        assert report["status"] == "observed", report["issues"]
    else:
        assert report["status"] == "incomplete"
        issue = "No scroll displacement" if defect == "stationary" else "Input receipt differs"
        assert any(issue in message for message in report["issues"])
