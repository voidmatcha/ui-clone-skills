"""Exercise the Node curve library and the decoded-video Python bridge."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from ui_clone.fast import video_motion

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/visual-debug/scripts/motion-fit/cli.mjs"


def _node() -> str:
    node = shutil.which("node")
    assert node, "Node.js 20+ is required for curve fitting"
    result = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert int(result.stdout.strip().lstrip("v").split(".")[0]) >= 20, result.stdout
    return node


@pytest.mark.parametrize("lane", ["node", "browser"])
def test_curve_library_node_regressions(lane: str) -> None:
    browser = lane == "browser"
    if browser and not os.environ.get("UI_CLONE_CHROMIUM_PATH"):
        pytest.skip("Set UI_CLONE_CHROMIUM_PATH for the Chromium probe")
    files = sorted(
        path for path in (ROOT / "tests").glob("curve-*.test.mjs")
        if path.name.endswith(".browser.test.mjs") == browser
    )
    assert files, "Curve library regression files are missing"
    # Bound the work per timeout as the suite grows. Keep batches serial
    # so pytest workers cannot multiply the Node concurrency limit.
    command = [_node(), "--test", f"--test-concurrency={1 if browser else 2}"]
    # Browser files wait for real frames, so each one is a batch of its own.
    batch_size = 1 if browser else 24
    for start in range(0, len(files), batch_size):
        batch = files[start:start + batch_size]
        try:
            result = subprocess.run(
                [*command, *map(str, batch)], cwd=ROOT,
                capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired as error:
            # Without its output, a slow batch looks the same as a stuck one.
            shown = error.stdout.decode(errors="replace") if isinstance(error.stdout, bytes) else error.stdout
            pytest.fail(f"{error}\n{shown or 'no output'}")
        assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(("lane", "concurrency"), [("node", 2), ("browser", 1)])
def test_curve_regression_process_budget(
    lane: str, concurrency: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixtures = tmp_path / "tests"
    fixtures.mkdir()
    for name in ("curve-unit.test.mjs", "curve-probe.browser.test.mjs"):
        (fixtures / name).touch()
    monkeypatch.setenv("UI_CLONE_CHROMIUM_PATH", "/unused/chromium")
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    monkeypatch.setitem(globals(), "_node", lambda: "node-probe")
    calls: list[list[str]] = []

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs == {"cwd": tmp_path, "capture_output": True, "text": True, "timeout": 60}
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    test_curve_library_node_regressions(lane)
    expected = "curve-probe.browser.test.mjs" if lane == "browser" else "curve-unit.test.mjs"
    assert calls == [["node-probe", "--test", f"--test-concurrency={concurrency}", str(fixtures / expected)]]


def test_curve_regression_batches_cover_every_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixtures = tmp_path / "tests"
    fixtures.mkdir()
    expected = [fixtures / f"curve-unit-{i:03}.test.mjs" for i in range(49)]
    for path in [*expected, fixtures / "curve-probe.browser.test.mjs"]:
        path.touch()
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    monkeypatch.setitem(globals(), "_node", lambda: "node-probe")
    calls: list[list[str]] = []

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs["timeout"] == 60
        assert args[:3] == ["node-probe", "--test", "--test-concurrency=2"]
        calls.append(args[3:])
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    test_curve_library_node_regressions("node")
    assert [len(group) for group in calls] == [24, 24, 1]
    assert [path for group in calls for path in group] == list(map(str, expected))


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="ffmpeg and ffprobe required for decoded-video integration",
)
@pytest.mark.parametrize(("suffix", "codec"), [("mov", "png"), ("mkv", "ffv1")])
def test_lossless_spring_video_reaches_curve_cli(tmp_path: Path, suffix: str, codec: str) -> None:
    node = _node()
    decay, frequency = 1.68, math.sqrt(14 ** 2 - 1.68 ** 2)
    positions = [
        10 + round(120 * (1 - math.exp(-decay * (i / 60)) * (
            math.cos(frequency * (i / 60)) + decay / frequency * math.sin(frequency * (i / 60))
        ))) for i in range(241)
    ]
    patch = np.random.default_rng(42).integers(20, 240, (8, 8), dtype=np.uint8)
    frames = np.zeros((len(positions), 8, 320), dtype=np.uint8)
    for frame, position in zip(frames, positions, strict=True):
        frame[:, position:position + 8] = patch
    video = tmp_path / f"spring.{suffix}"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pixel_format", "gray",
         "-video_size", "320x8", "-framerate", "60", "-i", "pipe:0", "-c:v", codec, str(video)],
        input=frames.tobytes(), capture_output=True, check=True, timeout=20,
    )
    report = video_motion.analyze(video, (10, 0, 8, 8), "x", 1, None, "reference")
    assert report["status"] == "observed" and report["issues"] == []
    assert [sample["px"] for sample in report["samples"]] == [position - 10 for position in positions]
    assert len(report["samples"]) == 241
    result = subprocess.run(
        [node, str(CLI), "-"], cwd=ROOT, input=json.dumps(report),
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    fitted = json.loads(result.stdout)
    assert fitted["diagnosticOnly"] is True and fitted["acceptanceEligible"] is False
    assert fitted["sampleCount"] == 241 and fitted["pixelStep"] == 1
    assert fitted["startMs"] == 0 and fitted["durationMs"] == pytest.approx(4000, abs=.01)
    assert fitted["selected"] == "linear"
    assert fitted["linear"]["css"].startswith("linear(")
    assert fitted["linear"]["maxErrorPx"] <= .5
    # Same pixels, different container time bases. Keep each decoded clock.
    if suffix == "mov":
        assert report["spring"] is not None
        assert fitted["sourceSpring"]["omegaNPerSecond"] == pytest.approx(14, abs=0.05)
        assert fitted["sourceSpring"]["diagnosticOnly"] is True
        assert fitted["sourceSpring"]["acceptanceEligible"] is False
        assert fitted["sourceSpring"]["model"] == "underdamped-zero-velocity-step"
        assert fitted["sourceSpring"]["rmsePx"] == report["spring"]["rmsePx"]
        assert fitted["sourceSpring"]["sampleCount"] == 241
    else:
        assert report["spring"] is None
        assert "sourceSpring" not in fitted
    motion = subprocess.run(
        [node, str(ROOT / "bin/ui-clone"), "fit-motion", "-"],
        cwd=tmp_path, input=json.dumps(report), capture_output=True, text=True, timeout=60,
    )
    assert motion.returncode == 0, motion.stderr
    motion_fit = json.loads(motion.stdout)
    assert motion_fit["validation"]["sampleCount"] == 239
    assert motion_fit["acceptanceEligible"] is False
    if suffix == "mov":
        assert motion_fit["selected"] == "spring"
        recovered = motion_fit["spring"]
        assert recovered["omegaNPerSecond"] == pytest.approx(14, abs=0.05)
        assert recovered["maxErrorPx"] <= motion_fit["maxErrorPx"]
        assert recovered["stiffnessPerUnitMass"] == pytest.approx(196, abs=1)
        assert recovered["dampingPerUnitMass"] == pytest.approx(3.36, abs=0.05)
        # The JS fit must work from observed positions alone.
        raw = {"samples": report["samples"], "pixelStep": 1}
        standalone = subprocess.run(
            [node, str(CLI), "--motion", "-"], cwd=tmp_path, input=json.dumps(raw),
            capture_output=True, text=True, timeout=60, check=True,
        )
        assert json.loads(standalone.stdout)["spring"] == recovered
    else:
        assert "sourceSpring" not in motion_fit


@pytest.mark.parametrize(("quantum", "offset"), [(0, 0), (1, 0), (0, 0.47)])
def test_python_and_js_spring_contract(quantum: int, offset: float) -> None:
    """Both engines must recognize the known step and decline initial velocity."""
    from ui_clone.fast.spring_fit import infer_spring

    decay, frequency = 2.0, 14.0
    omega = math.hypot(decay, frequency)
    samples = []
    for i in range(241):
        t = i / 60
        position = 45 - 150 * (
            1 - omega / frequency * math.exp(-decay * t)
            * math.cos(frequency * t - math.atan(decay / frequency) + offset)
        )
        samples.append(dict(ms=t * 1000, px=round(position) if quantum else position))
    python = infer_spring(samples, pixel_step=quantum)
    process = subprocess.run(
        [_node(), str(CLI), "--motion", "-"], cwd=ROOT,
        input=json.dumps(dict(pixelStep=quantum, samples=samples)),
        capture_output=True, text=True, check=True, timeout=10,
    )
    report = json.loads(process.stdout)
    js = report["spring"]
    if offset:
        assert python is None
        assert js["status"] == "insufficient"
        assert report["selected"] != "spring"
        return
    assert python and js["status"] == "approximation"
    for result in (python, js):
        assert result["omegaNPerSecond"] == pytest.approx(omega, rel=0.003)
        assert result["decayPerSecond"] == pytest.approx(decay, rel=0.01)
        assert result["acceptanceEligible"] is False
    assert report["selected"] == "spring"
    assert "sourceSpring" not in report
