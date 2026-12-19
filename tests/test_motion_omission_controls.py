"""Rendered counterexamples expose omissions hidden by matching endpoint pixels."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.input_frames import compare_frames, schedule

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = (
    "deleted", "cut", "reversed", "wrong-initial-asset", "delay-150",
    "missing-middle", "wrong-easing", "outside-subject", "delay-150-implicit",
)


@pytest.fixture(scope="module")
def capture(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    executable = os.environ.get("UI_CLONE_CHROMIUM_PATH") or os.environ.get(
        "AGENT_BROWSER_EXECUTABLE_PATH"
    )
    if not executable or not Path(executable).is_file() or not shutil.which("node"):
        pytest.skip("A local Chromium executable and Node are required")
    folder = tmp_path_factory.mktemp("motion-omission")
    process = subprocess.run(
        ["node", str(ROOT / "tests/fixtures/motion-omission/capture.mjs")],
        cwd=ROOT, capture_output=True, text=True, timeout=90,
        env={**os.environ, "ROOT": str(ROOT), "BROWSER": executable, "OUT": str(folder)},
    )
    assert process.returncode == 0, process.stderr[-2000:]
    data: dict[str, Any] = json.loads((folder / "capture.json").read_text())
    for recording in data.values():
        assert recording["status"] == "observed", recording["issues"]
        assert [f["ms"] for f in recording["frames"]] == schedule(640, 64)
    data["folder"] = folder
    return data


def compare(capture: dict[str, Any], variant: str, drift: bool = False) -> dict[str, Any]:
    folder = capture["folder"] / ("score-" + variant + ("-drift" if drift else ""))
    folder.mkdir()
    arms = {}
    for side in "abc":
        source = "reference-drift" if drift and side == "b" else variant if side == "c" else "healthy"
        arms[side] = copy.deepcopy(capture[source + "-" + side])
        for frame in arms[side]["frames"]:
            shutil.copyfile(capture["folder"] / source / frame["file"], folder / frame["file"])
    result = compare_frames(folder, arms, arms["a"]["options"])
    (folder / "comparison.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    assert result["diagnosticOnly"] and not result["acceptanceEligible"]
    assert not result["wholeCloneCertified"]
    assert result["requested"] == result["measured"] == len(schedule(640, 64))
    return result


def test_rendered_healthy_repeat_is_exact(capture: dict[str, Any]) -> None:
    result = compare(capture, "healthy")
    assert result["status"] == "observed", result["issues"]
    assert result["exact"] == result["referenceExact"] == result["requested"]
    assert result["active"]["measured"] > 0
    assert result["active"]["exact"] == result["active"]["measured"]


@pytest.mark.parametrize("variant", VARIANTS)
def test_rendered_omissions_are_measured_differences(
    capture: dict[str, Any], variant: str
) -> None:
    result = compare(capture, variant)
    assert result["status"] == "different", result["issues"]
    assert result["referenceExact"] == result["requested"]
    assert result["exact"] < result["requested"]
    assert any(row["comparison"]["pairs"]["ac"]["ae"] > 0 for row in result["rows"])
    if variant in {"cut", "delay-150", "missing-middle", "wrong-easing"}:
        assert result["rows"][0]["comparison"]["exact"]
        assert result["rows"][-1]["comparison"]["exact"]
    if variant in {"wrong-initial-asset", "missing-middle"}:
        assert result["timing"]["peaks"]["left"]["ac"]["max"] == 0
        assert result["timing"]["peaks"]["opacity"]["ac"]["max"] == 0
    if variant == "outside-subject":
        assert all(row["comparison"]["crop"]["exact"] for row in result["rows"])
        assert result["timing"]["peaks"]["left"]["ac"]["max"] == 0
    if variant.startswith("delay-150"):
        assert result["timing"]["deltaMs"] >= 128


def test_reference_variance_cannot_certify_identical_candidate(capture: dict[str, Any]) -> None:
    result = compare(capture, "healthy", drift=True)
    assert result["status"] == "unmeasurable"
    assert result["referenceExact"] < result["requested"]
    assert any("reference pixels vary" in issue for issue in result["issues"])
    assert all(row["comparison"]["pairs"]["ac"]["ae"] == 0 for row in result["rows"])


@pytest.mark.parametrize(
    ("transform", "changed"),
    [
        ("matrix(1, 0, 0, 1, 0, 0)", False),
        ("matrix(1.0, -0, 0, 1e0, +0, 0)", False),
        ("matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)", False),
        ("matrix(1, 0, 0, 1, 0.00001, 0)", True),
        ("matrix(-1, 0, 0, 1, 0, 0)", True),
        ("matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,0,1,1)", True),
        ("matrix(1, 0, 0, 1, 0)", True),
        ("matrix(1, 0, nan, 1, 0, 0)", True),
    ],
)
def test_identity_only_normalization_keeps_raw_transform_and_real_motion(
    transform: str, changed: bool
) -> None:
    from ui_clone.fast.input_frames import _pose_changed

    first = dict(top=10, left=10, y=100, width=40, height=30, opacity=1, transform="none")
    second: dict[str, Any] = {**first, "transform": transform}
    original = copy.deepcopy(second)
    assert _pose_changed(first, second) is changed
    assert second == original
    second["left"] += 0.00001
    assert _pose_changed(first, second)
