from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from ui_clone.fast import video_motion
from ui_clone.replay_track import track_sha256


def _frames(positions: list[int]) -> np.ndarray:
    patch = np.random.default_rng(42).integers(20, 240, (8, 8), dtype=np.uint8)
    frames = np.zeros((len(positions), 80, 8), dtype=np.uint8)
    for frame, position in zip(frames, positions, strict=True):
        frame[position : position + 8] = patch
    return frames


def _motion() -> dict:
    track = {
        "schemaVersion": 1,
        "trackId": "card",
        "trigger": {
            "type": "scroll-action",
            "action": "scrollTo",
            "driver": "animation-pause",
            "fromScrollY": 0,
            "toScrollY": 200,
            "denominatorMs": 200,
        },
        "node": {
            "selector": ".card",
            "fingerprint": {"role": "button", "text": "Card", "path": "div/button"},
        },
        "samples": [
            {
                "index": i,
                "elapsedMs": 10 * i,
                "scrollY": 0 if i == 0 else 200,
                "box": {"x": 100 + i * 2, "y": 80 - i * 2, "width": 140, "height": 40},
                "properties": {
                    "transform": {"translateX": i * 2, "translateY": -i * 2},
                    "opacity": 1,
                    "clipPath": "none",
                    "backgroundColor": [255, 255, 255, 1],
                    "height": 40,
                    "position": "relative",
                },
                "settle": {"status": "paused" if 0 < i < 20 else "settled", "frames": 2},
            }
            for i in range(21)
        ],
        "baseline": {"recording": 1},
    }
    track["baseline"] = {"recording": 1, "trackSha256": track_sha256(track)}
    return {
        "schemaVersion": 1,
        "status": "observed",
        "referenceRepeated": True,
        "settings": {"mode": "scroll-action"},
        "reference": track,
    }


def test_unverified_track_or_stale_hash_rejected() -> None:
    for defect in ("unstable", "hash", "status"):
        source = _motion()
        if defect == "unstable":
            source["referenceRepeated"] = False
        elif defect == "hash":
            source["reference"]["samples"][4]["box"]["x"] += 1
        else:
            source["status"] = "unmeasurable"
        with pytest.raises(ValueError):
            video_motion.compare(
                [{"ms": 0, "px": 0}], json.dumps(source).encode(), "reference", "x", []
            )


@pytest.mark.parametrize(
    "positions,expected",
    [([10, 14, 20], [0, 2, 5]), ([10, 8, 4], [0, -1, -3]), ([10, 10, 10], [0, 0, 0])],
)
def test_patch_tracking_retains_signed_moves_and_static_patch(
    positions: list[int], expected: list[int]
) -> None:
    rows = video_motion.track(_frames(positions), [0, 40, 80], 10, 8, 2)
    assert [row["px"] for row in rows] == expected
    assert all(row["reason"] is None for row in rows)


def test_duplicate_occluded_and_flat_patches_are_missing() -> None:
    frames = _frames([10, 20, 30])
    frames[1, 50:58] = frames[1, 20:28]
    frames[2] = 0
    rows = video_motion.track(frames, [0, 40, 80], 10, 8, 1)
    assert rows[1]["px"] is None and rows[1]["reason"] == "ambiguous-match"
    assert rows[2]["px"] is None and rows[2]["reason"] == "weak-match"
    flat = video_motion.track(np.zeros((3, 40, 8), dtype=np.uint8), [0, 40, 80], 10, 8, 1)
    assert all(row["px"] is None and row["reason"] == "low-contrast-template" for row in flat)


def test_comparison_preserves_direction_and_unshifted_time_grid() -> None:
    rows = [{"ms": ms, "px": px} for ms, px in [(0, 0), (50, 0), (100, 10), (200, 30), (220, 32)]]
    issues: list[str] = []
    result = video_motion.compare(rows, json.dumps(_motion()).encode(), "reference", "x", issues)
    assert result["maxAbsPx"] == 10 and result["worstMs"] == 50
    assert result["paired"] == 4
    assert rows[1]["expectedPx"] == 10 and rows[1]["deltaPx"] == -10
    assert rows[-1]["expectedPx"] is None and rows[-1]["deltaPx"] is None
    assert issues == ["track-ends-before-recording"]
    reverse = [{"ms": 0, "px": 0}, {"ms": 200, "px": 40}]
    result = video_motion.compare(reverse, json.dumps(_motion()).encode(), "reference", "y", [])
    assert reverse[-1]["expectedPx"] == -40
    assert result["maxAbsPx"] == 80


def test_short_recording_and_missing_point_preserve_coverage() -> None:
    rows: list[dict] = [{"ms": 0, "px": 0}, {"ms": 100, "px": None}]
    issues: list[str] = []
    result = video_motion.compare(rows, json.dumps(_motion()).encode(), "reference", "x", issues)
    assert issues == ["recording-ends-before-track"]
    assert result["paired"] == 1
    assert rows[1]["expectedPx"] == 20 and rows[1]["deltaPx"] is None


@pytest.mark.parametrize(
    "defect", ["short", "reversed", "duplicate", "offset", "nan", "index", "mode"]
)
def test_invalid_comparison_grids_are_rejected(defect: str) -> None:
    source = copy.deepcopy(_motion())
    samples = source["reference"]["samples"]
    if defect == "short":
        samples.pop()
    elif defect == "reversed":
        samples.reverse()
    elif defect == "duplicate":
        samples[1]["elapsedMs"] = 0
    elif defect == "offset":
        for sample in samples:
            sample["elapsedMs"] += 10
    elif defect == "nan":
        samples[1]["box"]["x"] = float("nan")
    elif defect == "index":
        samples[1]["index"] = 5
    else:
        source["settings"]["mode"] = "scroll"
    with pytest.raises(ValueError):
        video_motion.compare(
            [{"ms": 0, "px": 0}], json.dumps(source).encode(), "reference", "x", []
        )
    with pytest.raises(ValueError):
        video_motion.compare([{"ms": 0, "px": 0}], b"invalid json", "reference", "x", [])


def test_curve_fit_recognizes_linear_and_rejects_nonmonotonic_motion() -> None:
    rows = [{"ms": i * 20, "px": i * 4} for i in range(21)]
    curve = video_motion.approximate_curve(rows)
    assert curve is not None and curve["name"] == "linear"
    assert curve["rmsePx"] < 1e-6
    rows[10]["px"] = 2
    assert video_motion.approximate_curve(rows) is None


def test_main_refuses_existing_output_without_decoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sentinel = tmp_path / "keep.txt"
    sentinel.write_text("original", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["video-motion", "absent.mkv", "--box", "0,0,8,8", "--axis", "x", "--out", str(tmp_path)],
    )
    assert video_motion.main() == 2
    assert "Output directory already exists" in capsys.readouterr().err
    assert sentinel.read_text(encoding="utf-8") == "original"
    assert not (tmp_path / "video.json").exists()


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg and ffprobe required"
)
def test_real_lossless_video_x_axis_and_dpr(tmp_path: Path) -> None:
    # Rotate the strip fixture into encoded horizontal motion with fixed y.
    frames = _frames([10 + i * 2 for i in range(12)]).transpose(0, 2, 1).copy()
    video = tmp_path / "patch.mkv"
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
            "80x8",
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
    report = video_motion.analyze(video, (10, 0, 8, 8), "x", 2, None, "reference")
    assert report["status"] == "observed" and report["issues"] == []
    assert [s["px"] for s in report["samples"]] == list(range(12))
    assert [s["ms"] for s in report["samples"]] == [i * 40 for i in range(12)]
    assert report["diagnosticOnly"] is True and report["acceptanceEligible"] is False
    assert report["wholeCloneCertified"] is False


def test_video_comparison_rejects_mixed_box_visibility() -> None:
    source = _motion()
    candidate = _motion()["reference"]
    for sample in candidate["samples"]:
        sample["box"].update(visibility="visible", zeroOpacity=False)
    source["candidate"] = candidate
    with pytest.raises(ValueError, match="visibility coverage"):
        video_motion.compare(
            [{"ms": 0, "px": 0}], json.dumps(source).encode(), "candidate", "x", []
        )


def test_sparse_track_preserves_exact_samples_without_inventing_intermediate_positions() -> None:
    source = _motion()
    track = source["reference"]
    track["trigger"]["denominatorMs"] = 2000
    for sample in track["samples"]:
        sample["elapsedMs"] *= 10
    track["baseline"]["trackSha256"] = track_sha256(track)
    rows = [{"ms": ms, "px": ms / 50} for ms in range(0, 2001, 20)]
    issues: list[str] = []
    result = video_motion.compare(rows, json.dumps(source).encode(), "reference", "x", issues)
    assert issues == ["track-sampling-gap"]
    assert result["paired"] == 21
    assert result["maxAbsPx"] == 0
    assert rows[1]["expectedPx"] is None and rows[1]["deltaPx"] is None
    assert rows[5]["expectedPx"] == 2 and rows[5]["deltaPx"] == 0
    assert rows[5]["expectedGapBefore"] is True
    assert all(row["px"] == row["ms"] / 50 for row in rows)
    assert result["trackMaxGapMs"] == 100


def test_track_gap_limit_retains_interpolation_at_the_declared_boundary() -> None:
    source = _motion()
    track = source["reference"]
    track["trigger"]["denominatorMs"] = 1600
    for sample in track["samples"]:
        sample["elapsedMs"] *= 8
    track["baseline"]["trackSha256"] = track_sha256(track)
    rows = [{"ms": ms, "px": ms / 40} for ms in range(0, 1601, 20)]
    issues: list[str] = []
    result = video_motion.compare(rows, json.dumps(source).encode(), "reference", "x", issues)
    assert issues == []
    assert result["paired"] == 81
    assert result["maxAbsPx"] == 0
    assert rows[1]["expectedPx"] == 0.5
    assert result["trackMaxGapMs"] == 80


@pytest.mark.parametrize("axis", ["y", "xy"])
def test_dense_video_with_sparse_track_remains_unresolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, axis: str
) -> None:
    source = _motion()
    track = source["reference"]
    track["trigger"]["denominatorMs"] = 2000
    for sample in track["samples"]:
        sample["elapsedMs"] *= 10
    track["baseline"]["trackSha256"] = track_sha256(track)
    motion = tmp_path / "motion.json"
    motion.write_text(json.dumps(source))
    video = tmp_path / "video.mkv"
    video.write_bytes(b"fixture decoded below")
    monkeypatch.setattr(
        video_motion, "decode", lambda *args: (_frames([10] * 101), list(range(0, 2001, 20)), 10)
    )
    result = video_motion.analyze(video, (0, 10, 8, 8), axis, 1, motion, "reference")
    assert result["status"] == "unresolved"
    assert result["issues"] == ["track-sampling-gap"]
    assert result["maxGapMs"] == 20
    reports = result["axes"].values() if axis == "xy" else [result]
    for report in reports:
        assert report["comparison"]["trackMaxGapMs"] == 100
        assert report["comparison"]["paired"] == 21
        assert report["issues"] == ["track-sampling-gap"]
    assert result["acceptanceEligible"] is False
