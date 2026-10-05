"""Capture FPS negotiation and native cadence validation without a browser."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/video-transition-compare.sh"


def _function(name: str) -> str:
    source = SCRIPT.read_text()
    if name == "write_video_source_metadata":
        return (
            name
            + "() {"
            + source.split(name + "() {", 1)[1].split("configure_record_fps() {", 1)[0]
        )
    return name + "() {" + source.split(name + "() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"


@pytest.mark.parametrize("capability", ["advertised", "legacy", "failed"])
@pytest.mark.parametrize("splash", [False, True])
def test_record_starts_negotiate_fps_once(tmp_path: Path, capability: str, splash: bool) -> None:
    result, lines = _record(tmp_path, capability, splash=splash)
    assert result.returncode == 0, result.stderr
    assert sum("--help" in line for line in lines) == 1
    starts = [line for line in lines if "record start" in line]
    assert len(starts) == (1 if splash else 3)
    assert all(("--fps 60" in line) == (capability == "advertised") for line in starts)


@pytest.mark.parametrize("splash", [False, True])
def test_supported_start_failure_never_downgrades(tmp_path: Path, splash: bool) -> None:
    result, lines = _record(tmp_path, "advertised", splash=splash, fail_start=True)
    assert result.returncode == 2
    assert "UNMEASURABLE" in result.stderr
    starts = [line for line in lines if "record start" in line]
    assert len(starts) == 1
    assert "--fps 60" in starts[0]


def _record(
    tmp_path: Path, capability: str, *, splash: bool, fail_start: bool = False
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    binary = tmp_path / "agent-browser"
    binary.write_text(
        '#!/bin/bash\nprintf "%s\\n" "$*" >> "$CALL_LOG"\n'
        'case "$*" in\n*--help*)\n'
        ' [ "$CAPABILITY" != failed ] || exit 1\n'
        ' [ "$CAPABILITY" != advertised ] || echo "record start <path> [url] --fps 1-60"\n'
        ' exit 0;;\n*"record start"*) [ "$FAIL_START" != 1 ] || exit 1;;\nesac\n'
    )
    binary.chmod(0o755)
    log = tmp_path / "calls.log"
    body = (
        "preflight_capture_space() { :; }\n"
        + _function("configure_record_fps")
        + "\nconfigure_record_fps\n"
    )
    if splash:
        body += (
            "sleep() { :; }; freeze_videos() { :; }; _splash_mask_media() { :; }; "
            "_wait_nav_anchor() { return 0; }; _recorded_duration() { echo 1; }; "
            "write_video_source_metadata() { return 0; }\n"
            + _function("_splash_record")
            + '\n_splash_record test-orig https://example.test "$OUT_DIR/raw.webm" ref || exit 2\n'
        )
    else:
        source = SCRIPT.read_text()
        starts = re.findall(
            r'agent-browser --session "\$\{SESSION\}-(?:orig|impl|refcal)" record start.*?2>&1 \| head -1',
            source,
            flags=re.DOTALL,
        )
        assert len(starts) == 3
        body += "\n".join(
            f"if ! {start}; then echo 'UNMEASURABLE: recorder start failed' >&2; exit 2; fi"
            for start in starts
        )
    result = subprocess.run(
        ["/bin/bash", "-c", "set -euo pipefail\n" + body],
        env={
            **os.environ,
            "PATH": str(tmp_path) + ":" + os.environ["PATH"],
            "SESSION": "test",
            "FPS": "60",
            "OUT_DIR": str(tmp_path),
            "CALL_LOG": str(log),
            "CAPABILITY": capability,
            "FAIL_START": "1" if fail_start else "0",
            "VIEW_W": "1440",
            "VIEW_H": "900",
            "RECORD_DURATION": "1",
            "RED": "",
            "NC": "",
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return result, log.read_text().splitlines()


def test_unverifiable_cadence_retains_observed_metadata(tmp_path: Path) -> None:
    probe = tmp_path / "ffprobe"
    probe.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' \'{"streams":[{"r_frame_rate":"60/1",'
        '"avg_frame_rate":"30/1"}]}\'\n'
    )
    probe.chmod(0o755)
    video = tmp_path / "raw.mp4"
    video.write_bytes(b"fixture")
    receipt = tmp_path / "metadata.json"
    result = subprocess.run(
        [
            "bash",
            "-c",
            _function("write_video_source_metadata") + '\nwrite_video_source_metadata "$1" "$2"',
            "metadata-test",
            str(video),
            str(receipt),
        ],
        env={
            **os.environ,
            "PATH": str(tmp_path) + ":" + os.environ["PATH"],
            "FPS": "60",
            "UI_CLONE_VMC_SKIP_RECORD": "0",
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode != 0
    assert "VFR source cadence" in result.stderr
    assert json.loads(receipt.read_text())["cfr"] is False
    assert video.exists()


@pytest.mark.parametrize(
    ("native", "seeded", "expected"), [(60, False, 0), (30, False, 1), (30, True, 0)]
)
def test_real_native_cadence_is_not_hidden_by_extraction(
    tmp_path: Path, native: int, seeded: bool, expected: int
) -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe required")
    video = tmp_path / "raw.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=red:s=32x32:r={native}",
            "-t",
            "0.2",
            "-c:v",
            "libx264",
            str(video),
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    receipt = tmp_path / "metadata.json"
    result = subprocess.run(
        [
            "bash",
            "-c",
            _function("write_video_source_metadata") + '\nwrite_video_source_metadata "$1" "$2"',
            "metadata-test",
            str(video),
            str(receipt),
        ],
        env={**os.environ, "FPS": "60", "UI_CLONE_VMC_SKIP_RECORD": "1" if seeded else "0"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == expected, result.stderr
    metadata = json.loads(receipt.read_text())
    assert metadata["sourceFps"] == native
    assert metadata["sourceToExtractedRatio"] == 60 // native
    assert metadata["liveCapture"] is not seeded
    assert metadata["requestedCaptureFps"] == (None if seeded else 60)
    assert metadata["nativeCaptureCadenceMatches"] == (None if seeded else native == 60)
    assert video.exists()
    if expected:
        assert "live source cadence" in result.stderr
        directory = tmp_path / "ref-video"
        directory.mkdir()
        video.rename(directory / "raw.mp4")
        source = SCRIPT.read_text()
        helpers = (
            "_raw_video_path() {"
            + source.split("_raw_video_path() {", 1)[1].split(
                "build_target_roi_delta_frames() {", 1
            )[0]
        )
        rejected = subprocess.run(
            [
                "bash",
                "-c",
                _function("write_video_source_metadata")
                + helpers
                + "\n_selector_working_video ref",
            ],
            env={
                **os.environ,
                "OUT_DIR": str(tmp_path),
                "FPS": "60",
                "ACTION": "hover:.x",
                "TARGET_ROI_SELECTOR": ".x",
                "UI_CLONE_VMC_SKIP_RECORD": "0",
            },
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert rejected.returncode == 2
        assert "UNMEASURABLE" in rejected.stderr
        assert (directory / "raw.mp4").exists()
        assert (directory / "source-metadata.json").exists()
