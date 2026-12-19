from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from test_video_motion import _motion

from ui_clone.fast import video_motion
from ui_clone.fast.video_xy import project_axis, track_xy


def _frames(positions: list[tuple[int, int]]) -> np.ndarray:
    frames = np.zeros((len(positions), 64, 80), dtype=np.uint8)
    patch = np.random.default_rng(17).integers(30, 240, (8, 8), dtype=np.uint8)
    for frame, (x, y) in zip(frames, positions, strict=True):
        frame[y : y + 8, x : x + 8] = patch
    return frames


def test_simultaneous_xy_signed_displacement_preserves_native_pts() -> None:
    rows = track_xy(_frames([(20, 20), (24, 16), (28, 14)]), [0, 35, 79], (20, 20, 8, 8), 2)
    assert [row["xPx"] for row in rows] == [0, 2, 4]
    assert [row["yPx"] for row in rows] == [0, -2, -3]
    assert [row["ms"] for row in rows] == [0, 35, 79]
    assert [row["px"] for row in project_axis(rows, "y")] == [0, -2, -3]


def test_duplicate_occlusion_flat_and_reappearance_remain_honest() -> None:
    frames = _frames([(20, 20), (24, 24), (28, 28), (30, 30)])
    frames[1, 45:53, 50:58] = frames[1, 24:32, 24:32]
    frames[2] = 0
    rows = track_xy(frames, [0, 40, 80, 120], (20, 20, 8, 8), 1)
    assert rows[1]["reason"] == "ambiguous-match"
    assert rows[2]["reason"] == "weak-match"
    assert all(rows[i]["xPx"] is None and rows[i]["yPx"] is None for i in (1, 2))
    assert rows[3]["xPx"] == 10 and rows[3]["yPx"] == 10
    flat = track_xy(np.zeros((3, 32, 32), dtype=np.uint8), [0, 40, 80], (0, 0, 8, 8), 1)
    assert all(row["reason"] == "low-contrast-template" for row in flat)


def test_xy_analysis_compares_validated_tracks_on_both_axes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "local.mkv"
    video.write_bytes(b"local recording")
    motion = tmp_path / "motion.json"
    motion.write_text(json.dumps(_motion()), encoding="utf-8")
    frames = _frames([(20, 20), (30, 10), (40, 0)])
    monkeypatch.setattr(video_motion, "decode", lambda *args: (frames, [0, 100, 200], 0))
    report = video_motion.analyze(video, (20, 20, 8, 8), "xy", 1, motion, "reference")
    assert report["comparison"] is None and report["curve"] is None
    assert report["acceptanceEligible"] is False and report["wholeCloneCertified"] is False
    assert "sampling-gap" in report["issues"]
    for axis in ("x", "y"):
        arm = report["axes"][axis]
        assert arm["comparison"]["maxAbsPx"] == 20
        assert arm["comparison"]["worstMs"] == 200
        assert arm["samples"][1]["gapBefore"] is True
    assert report["axes"]["x"]["samples"][-1]["deltaPx"] == -20
    assert report["axes"]["y"]["samples"][-1]["deltaPx"] == 20
    source = _motion()
    source["referenceRepeated"] = False
    motion.write_text(json.dumps(source), encoding="utf-8")
    with pytest.raises(ValueError, match="repeated"):
        video_motion.analyze(video, (20, 20, 8, 8), "xy", 1, motion, "reference")


def test_xy_limits_reject_large_search_frames() -> None:
    with pytest.raises(ValueError, match="160000"):
        track_xy(np.zeros((3, 401, 401), dtype=np.uint8), [0, 40, 80], (0, 0, 8, 8), 1)
    with pytest.raises(ValueError, match="24000000"):
        track_xy(np.zeros((601, 201, 201), dtype=np.uint8), list(range(601)), (0, 0, 8, 8), 1)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg and ffprobe required"
)
def test_real_video_fixed_absolute_search_crop_and_dpr(tmp_path: Path) -> None:
    small = _frames([(20 + i * 2, 20 - i) for i in range(12)])
    frames = np.zeros((12, 480, 640), dtype=np.uint8)
    frames[:, 200:264, 100:180] = small
    video = tmp_path / "moving.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pixel_format",
            "gray",
            "-video_size",
            "640x480",
            "-framerate",
            "25",
            "-i",
            "pipe:0",
            "-c:v",
            "ffv1",
            str(video),
        ],
        input=frames.tobytes(),
        capture_output=True,
        check=True,
        timeout=20,
    )
    report = video_motion.analyze(
        video, (120, 220, 8, 8), "xy", 2, None, "reference", (100, 200, 80, 64)
    )
    assert report["status"] == "observed" and report["issues"] == []
    assert [row["xPx"] for row in report["samples"]] == list(range(12))
    assert [row["yPx"] for row in report["samples"]] == [-i / 2 for i in range(12)]
    assert [row["ms"] for row in report["samples"]] == [i * 40 for i in range(12)]
    assert report["box"] == (120, 220, 8, 8)
    with pytest.raises(ValueError, match="160000"):
        video_motion.analyze(video, (120, 220, 8, 8), "xy", 2, None, "reference")
    with pytest.raises(ValueError, match="contain"):
        video_motion.analyze(video, (120, 220, 8, 8), "xy", 2, None, "reference", (0, 0, 80, 64))


def test_joint_tracking_fits_the_oscillating_axis_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = np.arange(241) / 60
    beta = np.sqrt(14**2 - 1.68**2)
    x = np.rint(120 * (1 - np.exp(-1.68 * times) * (
        np.cos(beta * times) + 1.68 / beta * np.sin(beta * times)
    ))).astype(int)
    y = np.rint(12 * times).astype(int)
    patch = np.random.default_rng(27).integers(20, 235, size=(8, 8), dtype=np.uint8)
    frames = np.zeros((len(times), 64, 240), dtype=np.uint8)
    for frame, dx, dy in zip(frames, x, y, strict=True):
        frame[dy:dy + 8, dx:dx + 8] = patch
    video = tmp_path / "spring.mkv"
    video.write_bytes(b"synthetic decoded fixture")
    monkeypatch.setattr(video_motion, "decode", lambda *args: (frames, (times * 1000).tolist(), 0))
    result = video_motion.analyze(video, (0, 0, 8, 8), "xy", 1, None, "reference")
    assert result["status"] == "observed"
    assert result["axes"]["x"]["spring"]["dampingRatio"] == pytest.approx(0.12, abs=0.003)
    assert result["axes"]["x"]["curve"] is None
    assert result["axes"]["y"]["spring"] is None
    assert result["axes"]["y"]["curve"]["name"] == "linear"
    assert result["acceptanceEligible"] is False
    frames[20] = 0
    missing = video_motion.analyze(video, (0, 0, 8, 8), "xy", 1, None, "reference")
    assert missing["status"] == "unresolved"
    assert missing["axes"]["x"]["spring"] is None
    assert missing["axes"]["y"]["curve"] is None
