"""Local PNG fixtures for bounded, timestamp-only film measurements."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/extract/hero-film-score.py"
SPEC = importlib.util.spec_from_file_location("hero_film_score", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def fixture(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    pixels = np.arange(32 * 24 * 3, dtype=np.uint8).reshape(24, 32, 3)
    runs: dict[str, Any] = {}
    for arm in ("r1", "c1", "r2"):
        folder = tmp_path / arm / "frames"
        folder.mkdir(parents=True)
        frames = []
        for index, ms in enumerate((80, 100, 120), 1):
            path = folder / f"f-{index:06}.png"
            image = pixels.copy()
            if arm == "c1":
                image[4, 5] = 0
            Image.fromarray(image).save(path)
            raw = path.read_bytes()
            frames.append({"index": index, "file": path.relative_to(tmp_path).as_posix(),
                           "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                           "width": 32, "height": 24, "metadata": {"timestamp": (1000 + 10 + ms) / 1000}})
        start = {"origin": 1000, "dcl": 10, "fcp": 10, "now": 20, "wall": 1020,
                 "visible": "visible", "url": "https://fixture.test/"}
        runs[arm] = {"issues": [], "status": 200, "finalUrl": start["url"], "start": start,
                     "end": {**start, "now": 660, "wall": 1660}, "frames": frames,
                     "receipt": {"status": "captured", "stopReason": "stop-file", "receivedFrames": 3,
                                 "retainedFrames": 3, "acknowledgedFrames": 3,
                                 "retainedBytes": sum(f["bytes"] for f in frames)}}
    slot = {"targetMs": 100, "valid": True, "issues": [],
            "frames": {arm: {**run["frames"][1], "ms": 100} for arm, run in runs.items()}}
    audit = {"schemaVersion": 1, "diagnosticOnly": True, "durationMs": 500,
             "options": {"targets": [100], "withinMs": 40, "spreadMs": 34, "maxGapMs": 100},
             "viewport": {"width": 32, "height": 24},
             "runs": runs, "selection": {clock: {"slots": [slot], "withinMs": 40, "spreadMs": 34, "maxGapMs": 100}
                                        for clock in ("dcl", "fcp")}}
    path = tmp_path / "audit.json"
    path.write_text(json.dumps(audit))
    return path, audit


@pytest.mark.parametrize("case", ["match", "missing", "clock-change", "different-visit",
                                  "unfulfilled-request", "blank-identifier", "failure-tail"])
def test_capture_environment_consistency(tmp_path: Path, case: str) -> None:
    path, audit = fixture(tmp_path)
    env = {"timezoneId": "America/New_York", "locale": "en-US"}
    audit["environment"] = env.copy()
    for run in audit["runs"].values():
        for phase in ("start", "end"):
            run[phase]["environment"] = {**env, "dark": False}
    candidate = audit["runs"]["c1"]
    if case == "missing":
        del candidate["end"]["environment"]
    elif case == "clock-change":
        candidate["end"]["environment"]["locale"] = "fr-FR"
    elif case == "different-visit":
        for phase in ("start", "end"):
            candidate[phase]["environment"]["dark"] = True
    elif case == "unfulfilled-request":
        audit["environment"]["timezoneId"] = "Asia/Seoul"
    elif case == "blank-identifier":
        audit["environment"] = {}
        for run in audit["runs"].values():
            for phase in ("start", "end"):
                run[phase]["environment"]["locale"] = ""
    elif case == "failure-tail":
        candidate["receipt"]["framesAfterFailure"] = 1
    path.write_text(json.dumps(audit))
    result = MODULE.score_audit(path)
    for clock in result["clocks"].values():
        slot = clock["slots"][0]
        assert slot["valid"] is (case == "match")
        if case != "match":
            assert slot["comparisons"] is None


def test_cli_scores_two_clone_pairs_and_reference_repeat(tmp_path: Path) -> None:
    audit, _ = fixture(tmp_path)
    output = tmp_path / "score.json"
    result = subprocess.run([sys.executable, str(SCRIPT), str(audit), str(output)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_text())
    assert report["diagnosticOnly"] is True and report["acceptanceEligible"] is False
    assert report["fileVerification"]["frames"] == 9
    assert report["auditSha256"] == hashlib.sha256(audit.read_bytes()).hexdigest()
    for clock in ("dcl", "fcp"):
        assert report["clocks"][clock]["measured"] == 1
        pairs = report["clocks"][clock]["slots"][0]["comparisons"]
        assert pairs["r1_r2"]["ae"] == 0 and pairs["r1_r2"]["ssim"] == 1
        assert pairs["r1_c1"]["ae"] == pairs["r2_c1"]["ae"] == 1
        assert pairs["r1_c1"]["ssim"] < 1
    again = subprocess.run([sys.executable, str(SCRIPT), str(audit), str(output)], capture_output=True, text=True, timeout=30)
    assert again.returncode == 2


@pytest.mark.parametrize("defect", ["producer", "hash", "dimensions", "nearest", "timestamp", "paint", "missing", "blank"])
def test_invalid_slots_are_unscored(tmp_path: Path, defect: str) -> None:
    path, audit = fixture(tmp_path)
    frame = audit["runs"]["r1"]["frames"][1]
    selected = audit["selection"]["dcl"]["slots"][0]
    if defect == "producer":
        selected["valid"] = False
    elif defect == "hash":
        frame["sha256"] = selected["frames"]["r1"]["sha256"] = "0" * 64
    elif defect == "dimensions":
        Image.new("RGB", (16, 16)).save(tmp_path / frame["file"])
    elif defect == "nearest":
        selected["frames"]["r1"] = {**audit["runs"]["r1"]["frames"][0], "ms": 80}
    elif defect == "timestamp":
        frame["metadata"]["timestamp"] += 1
    elif defect == "paint":
        audit["runs"]["r1"]["start"]["fcp"] = 1000
    elif defect == "missing":
        (tmp_path / frame["file"]).unlink()
    else:
        Image.new("RGB", (32, 24)).save(tmp_path / frame["file"])
        raw = (tmp_path / frame["file"]).read_bytes()
        for item in (frame, selected["frames"]["r1"]):
            item.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        audit["runs"]["r1"]["receipt"]["retainedBytes"] = sum(
            f["bytes"] for f in audit["runs"]["r1"]["frames"]
        )
    path.write_text(json.dumps(audit))
    report = MODULE.score_audit(path)
    slot = report["clocks"]["dcl"]["slots"][0]
    assert report["status"] == "incomplete"
    assert not slot["valid"] and slot["issues"] and slot["comparisons"] is None


@pytest.mark.parametrize("defect", ["traversal", "absolute", "symlink", "size", "viewport"])
def test_untrusted_paths_and_resource_limits_rejected(tmp_path: Path, defect: str) -> None:
    path, audit = fixture(tmp_path)
    frame = audit["runs"]["r1"]["frames"][0]
    if defect == "traversal":
        frame["file"] = "../outside.png"
    elif defect == "absolute":
        frame["file"] = str(tmp_path / frame["file"])
    elif defect == "symlink":
        image = tmp_path / frame["file"]
        target = tmp_path / "target.png"
        image.rename(target)
        image.symlink_to(target)
    elif defect == "size":
        frame["bytes"] = 17 * 1024 * 1024
    else:
        audit["viewport"] = {"width": 4096, "height": 4096}
    path.write_text(json.dumps(audit))
    with pytest.raises(ValueError):
        MODULE.score_audit(path)


@pytest.mark.parametrize("defect", ["http", "failed", "stop", "received", "acknowledged", "retained",
                                  "bytes", "origin", "dcl", "hidden", "wall", "url", "early", "paint"])
def test_raw_visit_health_overrides_clean_issue_labels(tmp_path: Path, defect: str) -> None:
    path, audit = fixture(tmp_path)
    run = audit["runs"]["r1"]
    if defect == "http":
        run["status"] = 500
    elif defect in ("failed", "stop"):
        run["receipt"]["status" if defect == "failed" else "stopReason"] = "failed"
    elif defect in ("received", "acknowledged", "retained"):
        run["receipt"][defect + "Frames"] += 1
    elif defect == "bytes":
        run["receipt"]["retainedBytes"] += 1
    elif defect in ("origin", "dcl"):
        run["end"][defect] = 9999
    elif defect == "hidden":
        run["end"]["visible"] = "hidden"
    elif defect == "wall":
        run["end"]["wall"] += 100
    elif defect == "url":
        run["end"]["url"] += "changed"
    elif defect == "paint":
        run["end"]["fcp"] = None
    else:
        run["end"].update(now=400, wall=1400)
    assert run["issues"] == []
    path.write_text(json.dumps(audit))
    result = MODULE.score_audit(path)
    assert result["status"] == "incomplete"
    for clock in ("dcl", "fcp"):
        assert result["clocks"][clock]["measured"] == 0
        assert result["clocks"][clock]["slots"][0]["comparisons"] is None


def test_expected_schedule_cannot_be_reduced_by_derived_slots(tmp_path: Path) -> None:
    path, audit = fixture(tmp_path)
    audit["options"]["targets"] = [0, 100, 500]
    path.write_text(json.dumps(audit))
    result = MODULE.score_audit(path)
    for clock in ("dcl", "fcp"):
        assert result["clocks"][clock]["expected"] == 3
        assert result["clocks"][clock]["measured"] == 0
        assert [s["targetMs"] for s in result["clocks"][clock]["slots"]] == [0, 100, 500]
        assert all(s["comparisons"] is None and s["issues"] for s in result["clocks"][clock]["slots"])


@pytest.mark.parametrize("derived", [False, True])
def test_sparse_raw_frames_cannot_relax_declared_gap(tmp_path: Path, derived: bool) -> None:
    path, audit = fixture(tmp_path)
    for run in audit["runs"].values():
        for frame, ms in zip(run["frames"], (0, 100, 900)):
            frame["metadata"]["timestamp"] = (1000 + 10 + ms) / 1000
    if derived:
        for selected in audit["selection"].values():
            selected.update(withinMs=1000, spreadMs=1000, maxGapMs=1000)
    path.write_text(json.dumps(audit))
    result = MODULE.score_audit(path)
    assert all(c["measured"] == 0 for c in result["clocks"].values())
    assert "Missing dense temporal support" in str(result)


@pytest.mark.parametrize("option,value", [("withinMs", 41), ("spreadMs", 35), ("maxGapMs", 101),
                                         ("targets", [501]), ("targets", [100, 100]), ("targets", [])])
def test_declared_contract_bounds_are_enforced(tmp_path: Path, option: str, value: Any) -> None:
    path, audit = fixture(tmp_path)
    audit["options"][option] = value
    path.write_text(json.dumps(audit))
    with pytest.raises(ValueError):
        MODULE.score_audit(path)


def sequence_fixture(tmp_path: Path, times: list[int], targets: list[int]) -> tuple[Path, dict[str, Any]]:
    path, audit = fixture(tmp_path)
    audit["options"]["targets"] = targets
    for arm, run in audit["runs"].items():
        source = np.array(Image.open(tmp_path / run["frames"][0]["file"]))
        frames = []
        for index, ms in enumerate(times, 1):
            image_path = tmp_path / arm / "frames" / f"f-{index:06}.png"
            Image.fromarray(np.roll(source, index, axis=1)).save(image_path)
            raw = image_path.read_bytes()
            frames.append({"index": index, "file": image_path.relative_to(tmp_path).as_posix(),
                           "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                           "width": 32, "height": 24, "metadata": {"timestamp": (1010 + ms) / 1000}})
        run["frames"] = frames
        run["receipt"].update(receivedFrames=len(frames), retainedFrames=len(frames),
                              acknowledgedFrames=len(frames), retainedBytes=sum(f["bytes"] for f in frames))
    for selected in audit["selection"].values():
        selected["slots"] = [{"targetMs": target, "valid": True, "issues": [], "frames": {
            arm: {**run["frames"][min(range(len(times)), key=lambda n: abs(times[n] - target))],
                  "ms": times[min(range(len(times)), key=lambda n: abs(times[n] - target))]}
            for arm, run in audit["runs"].items()}} for target in targets]
    path.write_text(json.dumps(audit))
    return path, audit


def test_adjacent_qualified_intervals_report_activity_without_overriding_scores(tmp_path: Path) -> None:
    path, _ = sequence_fixture(tmp_path, [80, 100, 120, 140, 160, 180, 200], [100, 140, 180])
    report = MODULE.score_audit(path)
    for clock in ("dcl", "fcp"):
        group = report["clocks"][clock]
        assert group["measured"] == 3
        assert [(i["fromMs"], i["toMs"]) for i in group["activity"]] == [(100, 140), (140, 180)]
        for interval in group["activity"]:
            assert interval["issues"] == []
            assert interval["evidence"]["diagnosticOnly"]
            assert interval["evidence"]["visits"]["r1"]["ae"] > 0
            assert not interval["evidence"]["acceptanceEligible"]
        assert all(s["comparisons"]["r1_c1"]["ae"] == 1 for s in group["slots"])


def test_invalid_middle_target_is_not_skipped_for_activity(tmp_path: Path) -> None:
    path, audit = sequence_fixture(tmp_path, [80, 100, 120, 140, 160, 180, 200], [100, 140, 180])
    for selected in audit["selection"].values():
        selected["slots"][1]["valid"] = False
    path.write_text(json.dumps(audit))
    report = MODULE.score_audit(path)
    for group in report["clocks"].values():
        assert len(group["activity"]) == 2
        assert all(i["evidence"] is None and i["issues"] for i in group["activity"])


@pytest.mark.parametrize("defect", ["reused", "gap", "file"])
def test_activity_requires_increasing_indices_and_complete_intervening_frames(tmp_path: Path, defect: str) -> None:
    if defect == "reused":
        path, _ = sequence_fixture(tmp_path, [80, 100, 120], [100, 105])
    elif defect == "gap":
        path, _ = sequence_fixture(tmp_path, [80, 100, 120, 280, 300, 320], [100, 300])
    else:
        path, _ = sequence_fixture(tmp_path, [80, 100, 120, 140, 160, 180, 200], [100, 180])
        (tmp_path / "r1/frames/f-000004.png").unlink()
    report = MODULE.score_audit(path)
    for group in report["clocks"].values():
        assert group["measured"] == 2
        assert group["activity"][0]["evidence"] is None
        assert group["activity"][0]["issues"]


def test_activity_rechecks_hashes_on_additional_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, _ = sequence_fixture(tmp_path, [80, 100, 120, 140, 160], [100, 140])
    original = MODULE._read

    def changed_read(image: Path, width: int, height: int) -> tuple[np.ndarray, str]:
        pixels, _ = original(image, width, height)
        return pixels, "0" * 64

    monkeypatch.setattr(MODULE, "_read", changed_read)
    report = MODULE.score_audit(path)
    for group in report["clocks"].values():
        assert group["measured"] == 2
        assert group["activity"][0]["evidence"] is None
        assert "PNG changed during activity read" in str(group["activity"][0]["issues"])
