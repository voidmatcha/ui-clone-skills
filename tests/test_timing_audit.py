"""A diagnostic must never trade a timing defect for an aligned frame."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from ui_clone.fast import motion
from ui_clone.fast import timing_audit as audit


def samples(onset: int, duration: int = 1200) -> list[dict[str, float]]:
    rows = []
    for t in range(0, 1501, 10):
        x = max(0.0, min(1.0, (t - onset) / duration))
        y = 0 if t == 0 else 400
        rows.append(
            dict(
                ms=t,
                y=y,
                top=700 + 120 * (1 - x) ** 2 - y,
                left=50,
                width=280,
                height=150,
                opacity=1 - (1 - x) ** 2,
            )
        )
    return rows


def test_early_candidate_is_visible_without_retiming_native_input() -> None:
    traces = {k: samples(v) for k, v in zip("abc", (30, 31, 10))}
    original = copy.deepcopy(traces)
    row = audit.compare_leg(traces, 1200)
    assert row["property"] == "opacity"
    assert row["deltaMs"] == pytest.approx(-20, abs=1)
    assert row["referenceSpreadMs"] == pytest.approx(1, abs=1)
    assert row["peakTopDeltaPx"] > 3
    assert row["peakOpacityDelta"] > 0.02
    assert traces == original


def test_a_scroll_jump_alone_is_not_a_reveal() -> None:
    traces = {k: samples(9000) for k in "abc"}
    row = audit.compare_leg(traces, 1200)
    assert row["deltaMs"] is None and row["status"] == "no-motion"
    traces["a"] = traces["b"] = samples(10)
    row = audit.compare_leg(traces, 1200)
    assert row["status"] == "missing-response"
    assert row["onsetMs"]["c"] is None


def test_drift_and_dropped_frames_cannot_be_exact() -> None:
    traces = {k: samples(30) for k in "abc"}
    traces["b"] = samples(160)
    assert audit.compare_leg(traces, 1200)["status"] == "unstable-reference"
    traces["b"] = traces["a"]
    traces["c"] = traces["c"][::30]
    assert audit.compare_leg(traces, 1200)["status"] == "unmeasurable"


def test_mismatched_easing_or_duration_retains_peak_error() -> None:
    traces = {k: samples(30) for k in "abc"}
    traces["c"] = samples(30, duration=750)
    result = audit.compare_leg(traces, 1200)
    assert result["peakOpacityDelta"] > 0.2
    assert result["status"] == "different"


@pytest.mark.parametrize(
    "args",
    [
        ["--driver", "timing-audit", "--duration-ms", "1200"],
        ["--driver", "timing-audit", "--against", "https://impl.test"],
        ["--driver", "timing-audit", "--against", "https://impl.test", "--duration-ms", "10"],
        ["--via-px", "900"],
        [
            "--driver",
            "timing-audit",
            "--against",
            "https://impl.test",
            "--duration-ms",
            "900",
            "--via-px",
            "120",
        ],
    ],
)
def test_invalid_audits_fail_before_creating_output(tmp_path: Path, args: list[str]) -> None:
    out = tmp_path / "out"
    assert motion.main(["https://ref.test", "--out", str(out), "--selector", ".card", *args]) == 2
    assert not out.exists()


def fixture() -> tuple[dict, dict]:
    options = dict(width=32, height=32, durationMs=1200, endPx=400)
    report = dict(options=options, reference="https://ref.test/", candidate="https://impl.test/")
    data: dict = dict(
        options=options, poseTimes=[100, 200, 300, 450, 600, 750, 900, 1050], native={}, pose={}
    )
    for group in ("native", "pose"):
        for k in "abc":
            frames = []
            for i, t in enumerate(
                [100, 450, 900, 1500] if group == "native" else data["poseTimes"]
            ):
                f: dict = dict(
                    ms=t,
                    endMs=t,
                    requestedMs=t,
                    file=f"{group}-{k}-{i}.png",
                    y=400,
                    top=2,
                    left=2,
                    width=24,
                    height=24,
                    opacity=min(1, t / 1200),
                    visible=True,
                    assetsReady=True,
                    fonts="loaded",
                )
                if group == "native":
                    f["after"] = f.copy()
                frames.append(f)
            legs: list[dict] = [
                dict(name=name, samples=samples(10 if k == "c" else 30)) for name in audit.LEGS
            ]
            for leg in legs:
                for sample in leg["samples"]:
                    sample.update(top=402 - sample["y"], left=2, width=24, height=24)
            data[group][k] = dict(
                status="observed",
                issues=[],
                identity={"tag": "h2"},
                frames=frames,
                legs=legs,
                url=report["candidate" if k == "c" else "reference"],
                fit={"offset": 0, "curve": "linear"},
            )
    return data, report


def write_images(paths: dict) -> None:
    from PIL import Image

    for file in paths.values():
        image = Image.new("RGB", (32, 32))
        image.putpixel((10, 10), (int(file.stem.split("-")[-1]), 77, 2))
        image.save(file)


def test_exact_poses_cannot_erase_an_early_input(tmp_path: Path) -> None:
    data, report = fixture()
    for group in ("pose", "native"):
        for i in range(len(data[group]["a"]["frames"])):
            write_images({k: tmp_path / f"{group}-{k}-{i}.png" for k in "abc"})
    audit.analyze(data, tmp_path, report)
    assert report["summary"]["pose"]["exact"] == 8
    assert report["summary"]["settled"]["exact"] == 1
    assert report["status"] == "different"
    assert report["timing"]["entry"]["deltaMs"] == pytest.approx(-20, abs=1)
    assert not report["acceptanceEligible"] and not report["wholeCloneCertified"]


def test_failed_pose_does_not_discard_native_defect(tmp_path: Path) -> None:
    data, report = fixture()
    data["pose"]["a"].update(status="unmeasurable", issues=["Calibration failed"])
    audit.analyze(data, tmp_path, report)
    assert report["status"] == "different"
    assert report["summary"]["pose"]["measured"] == 0
    assert report["summary"]["pose"]["requested"] == 8
    assert "Calibration failed" in str(report["issues"])


def test_unmeasured_and_redirected_captures_are_not_success(tmp_path: Path) -> None:
    data, report = fixture()
    for group in ("pose", "native"):
        data[group]["c"]["url"] = report["reference"]
    audit.analyze(data, tmp_path, report)
    assert report["status"] == "unmeasurable"
    assert report["summary"]["native"]["measured"] == 0


def test_recorder_failure_still_writes_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import subprocess

    monkeypatch.setattr(
        motion,
        "_record",
        lambda cmd, timeout: subprocess.CompletedProcess(cmd, 2, "", "launch failed"),
    )
    code = motion.main(
        [
            "https://ref.test",
            "--against",
            "https://impl.test",
            "--driver",
            "timing-audit",
            "--duration-ms",
            "1200",
            "--selector",
            ".card",
            "--out",
            str(tmp_path / "audit"),
        ]
    )
    report = json.loads((tmp_path / "audit/motion.json").read_text())
    assert code == 2 and report["status"] == "unmeasurable"
    assert "launch failed" in (tmp_path / "audit/motion.html").read_text()


def test_static_subject_cannot_borrow_background_motion(tmp_path: Path) -> None:
    data, report = fixture()
    for k in "abc":
        for leg in data["native"][k]["legs"]:
            for s in leg["samples"]:
                s.update(opacity=1)
        for frame in data["native"][k]["frames"]:
            frame.update(opacity=1)
            frame["after"].update(opacity=1)
    for i in range(4):
        write_images({k: tmp_path / f"native-{k}-{i}.png" for k in "abc"})
    audit.analyze(data, tmp_path, report)
    assert report["summary"]["settled"]["exact"] == 1
    assert report["timing"]["entry"]["status"] == "no-motion"
    assert report["summary"]["native"]["measured"] == 0
    assert report["status"] == "unmeasurable"


def test_identical_midpoints_do_not_count_as_motion(tmp_path: Path) -> None:
    data, report = fixture()
    import shutil

    write_images({k: tmp_path / f"pose-{k}-0.png" for k in "abc"})
    for k in "abc":
        for i in range(1, 8):
            shutil.copyfile(tmp_path / f"pose-{k}-0.png", tmp_path / f"pose-{k}-{i}.png")
    audit.analyze(data, tmp_path, report)
    assert report["summary"]["pose"]["requested"] == 8
    assert report["summary"]["pose"]["measured"] == 0
    assert report["summary"]["pose"]["exact"] == 0
