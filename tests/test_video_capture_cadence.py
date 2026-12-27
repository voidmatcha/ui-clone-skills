"""Capture FPS negotiation and encoded cadence validation without a browser."""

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


@pytest.mark.parametrize("capability", ["advertised", "record-only", "global-only", "legacy", "failed"])
@pytest.mark.parametrize("splash", [False, True])
def test_record_starts_negotiate_fps_once(tmp_path: Path, capability: str, splash: bool) -> None:
    result, lines = _record(tmp_path, capability, splash=splash)
    assert result.returncode == 0, result.stderr
    assert sum("--help" in line for line in lines) == (
        1 if capability in {"advertised", "record-only"} else 2
    )
    starts = [line for line in lines if "record start" in line]
    assert len(starts) == (1 if splash else 3)
    supported = capability in {"advertised", "record-only", "global-only"}
    assert all(("--fps 60" in line) == supported for line in starts)
    receipt = json.loads((tmp_path / "recording-capability.json").read_text())
    assert receipt["requestedCaptureFps"] == 60
    assert receipt["fpsOptionCapability"] == {
        "advertised": "advertised", "record-only": "advertised",
        "global-only": "advertised", "legacy": "unadvertised", "failed": "unknown"
    }[capability]
    assert receipt["fpsOptionPassed"] == supported
    assert receipt["fpsHelpSource"] == (
        "record" if capability in {"advertised", "record-only"}
        else "none" if capability == "failed" else "global"
    )
    assert receipt["observedCaptureFps"] is None
    assert receipt["nativeCaptureCadenceMatches"] is None
    assert receipt["requiresSourceCadenceValidation"] is True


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
        ' if [ "$CAPABILITY" = record-only ] && [[ "$*" == *"record --help"* ]]; then\n'
        '  printf "Usage: record start <path>\\nOptions:\\n  --fps <n> Capture rate\\n"\n'
        ' fi\n'
        ' if [ "$CAPABILITY" = global-only ] && [[ "$*" != *"record --help"* ]]; then\n'
        '  echo "record start <path> [url] --fps 1-60"\n'
        ' fi\n'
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
            "_prepare_splash_pointer() { return 0; }; "
            "stop_record_with_receipt() { agent-browser --session \"$1\" --json record stop; }; "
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


@pytest.mark.parametrize(("args", "rate_ok", "code"), [("()", 1, 1), ("()", 0, 0), ("(--fps 60)", 1, 0)])
def test_first_recording_reveals_a_recorder_without_frame_rate(args: str, rate_ok: int, code: int) -> None:
    done = subprocess.run(["/bin/bash", "-c", f"set -u; FPS=60; RECORD_FPS_ARGS={args}\n"
                           f"write_video_source_metadata() {{ return {rate_ok}; }}\n" + _function("require_recorder_fps")
                           + "\nrequire_recorder_fps /x/raw.mp4"], capture_output=True, text=True, timeout=10, check=False)
    assert done.returncode == code
    assert ("has no record --fps option" in done.stderr) == bool(code)


@pytest.mark.parametrize(("picture", "accepted"), [
    # A page that rests, moves for half a second and rests again. Every moving frame arrived.
    ("if(between(N,60,89),N-59,if(lt(N,60),0,30))*8", True),
    # The same motion with every second frame missing.
    ("if(between(N,60,89),2*floor((N-59)/2),if(lt(N,60),0,30))*8", False),
])
def test_frames_held_at_rest_are_not_missing(tmp_path: Path, picture: str, accepted: bool) -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg and ffprobe required")
    video = tmp_path / "raw.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=32x32:r=60", "-vf", f"geq=lum='{picture}':cb=128:cr=128",
                    "-t", "3", "-c:v", "libx264", "-qp", "0", str(video)], capture_output=True, check=True, timeout=30)
    (tmp_path / "record-stop.json").write_text(json.dumps({
        "success": True, "data": {"path": str(video), "fps": 60, "capturedFrames": 32, "frames": 180}}))
    receipt = tmp_path / "metadata.json"
    done = subprocess.run(["bash", "-c", _function("write_video_source_metadata") + '\nwrite_video_source_metadata "$1" "$2"',
                           "metadata-test", str(video), str(receipt)], env={**os.environ, "FPS": "60"},
                          capture_output=True, text=True, timeout=20, check=False)
    assert (done.returncode == 0) is accepted, done.stderr
    metadata = json.loads(receipt.read_text())
    assert metadata["recorderFrameDelivery"]["heldFrames"] == 148
    assert metadata["recorderFrameDelivery"]["motion"]["accepted"] is accepted


def test_unverifiable_cadence_retains_observed_metadata(tmp_path: Path) -> None:
    probe = tmp_path / "ffprobe"
    observed = {
        "streams": [{"r_frame_rate": "60/1", "avg_frame_rate": "30/1"}],
        "frames": [
            {"best_effort_timestamp_time": value}
            for value in ["0", "0.016667", "0.05", "0.05", "0.04", "nan"]
        ],
    }
    probe.write_text("#!/bin/sh\nprintf '%s\\n' '" + json.dumps(observed) + "'\n")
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
    assert json.loads(receipt.read_text())["validationStatus"] == "unmeasurable"
    assert json.loads(receipt.read_text())["validationReason"] == "missing/unknown/VFR source cadence"
    timing = json.loads(receipt.read_text())["encodedTiming"]
    assert timing["timestampCount"] == 5
    assert timing["invalidTimestampCount"] == 1
    assert timing["maximumIntervalSeconds"] == pytest.approx(0.033333)
    assert timing["minimumIntervalSeconds"] == pytest.approx(-0.01)
    assert timing["nonIncreasingIntervalCount"] == 2
    assert timing["nativeFrameDeliveryProven"] is False
    assert video.exists()


@pytest.mark.parametrize(
    ("native", "seeded", "stop_kind", "expected"), [
        (60, False, None, 0), (30, False, None, 1), (30, True, None, 0),
        (60, False, "held", 1), (60, False, "wrong-path", 1),
        (60, False, "equal", 0), (60, False, "faster", 0), (60, True, "held", 0),
    ]
)
def test_real_native_cadence_is_not_hidden_by_extraction(
    tmp_path: Path, native: int, seeded: bool, stop_kind: str | None, expected: int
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
            f"color=c=red:s=32x32:r={native}" if stop_kind != "held" else f"testsrc=s=32x32:r=30,fps={native}",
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
    if stop_kind:
        (tmp_path / "record-stop.json").write_text(json.dumps({
            "success": True,
            "data": {"path": str(video if stop_kind != "wrong-path" else tmp_path / "other.mp4"),
                     "fps": 60, "capturedFrames": (
                         24 if stop_kind == "faster" else 12 if stop_kind == "equal" else 6
                     ),
                     "frames": 12},
        }))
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
    assert metadata["cadenceEvidence"] == "encoded-stream-metadata"
    assert metadata["encodedCadenceMatchesRequested"] == (None if seeded else native == 60)
    # Even a 60fps encoded stream can contain duplicated browser frames.
    if stop_kind == "held" and not seeded:
        assert metadata["nativeCaptureCadenceMatches"] is False
        assert metadata["recorderFrameDelivery"]["heldFrames"] == 6
        assert metadata["recorderFrameDelivery"]["capturedFrames"] == 6
        assert metadata["recorderFrameDelivery"]["writtenFrames"] == 12
    else:
        assert metadata["nativeCaptureCadenceMatches"] is None
    timing = metadata["encodedTiming"]
    assert timing["timestampCount"] == native // 5
    assert timing["invalidTimestampCount"] == 0
    assert timing["maximumIntervalSeconds"] == pytest.approx(1 / native, abs=0.000002)
    assert timing["nonIncreasingIntervalCount"] == 0
    assert timing["nativeFrameDeliveryProven"] is False
    assert video.exists()
    if expected and stop_kind is None:
        assert metadata["validationStatus"] == "unmeasurable"
        assert metadata["validationReason"] == "live source cadence does not match requested capture FPS"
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
