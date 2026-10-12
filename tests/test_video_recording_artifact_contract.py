"""Recording paths must match producers before frame extraction or trimming."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/verify/video-transition-compare.sh"


def _resolve(
    tmp_path: Path,
    action: str,
    *,
    seeded: bool = False,
    working: bool = False,
    side: str = "ref",
) -> subprocess.CompletedProcess[str]:
    source = SCRIPT.read_text()
    helpers = source.split("_raw_video_path() {", 1)[1].split(
        "build_target_roi_delta_frames() {", 1
    )[0]
    return subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail\nwrite_video_source_metadata() { return 0; }\n_raw_video_path() {"
            + helpers
            + ('\n_selector_working_video "$1"' if working else '\n_raw_video_path "$1"'),
            "artifact-test",
            side,
        ],
        env={
            **os.environ,
            "OUT_DIR": str(tmp_path),
            "ACTION": action,
            "UI_CLONE_VMC_SKIP_RECORD": "1" if seeded else "0",
            "TARGET_ROI_SELECTOR": "",
        },
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )


def _artifact(tmp_path: Path, extension: str, content: bytes = b"recording") -> Path:
    path = tmp_path / "ref-video" / f"raw.{extension}"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.mark.parametrize(
    ("action", "extension"),
    [("splash", "webm"), ("hover:.target", "mp4"), ("click:.target", "mp4")],
)
def test_live_artifact_matches_producer(tmp_path: Path, action: str, extension: str) -> None:
    path = _artifact(tmp_path, extension)
    result = _resolve(tmp_path, action, working=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(path)


@pytest.mark.parametrize("action", ["splash", "hover:.target"])
@pytest.mark.parametrize("extension", ["mp4", "webm"])
def test_seeded_recordings_accept_either_format(
    tmp_path: Path, action: str, extension: str
) -> None:
    path = _artifact(tmp_path, extension)
    result = _resolve(tmp_path, action, seeded=True, working=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(path)


@pytest.mark.parametrize("seeded", [False, True])
@pytest.mark.parametrize("empty", [False, True])
def test_absent_or_empty_recording_is_unmeasurable(
    tmp_path: Path, seeded: bool, empty: bool
) -> None:
    if empty:
        _artifact(tmp_path, "webm", b"")
    result = _resolve(tmp_path, "splash", seeded=seeded, working=True)
    assert result.returncode == 2
    assert not result.stdout
    assert "missing or empty" in result.stderr


def test_live_splash_does_not_consume_stale_selector_artifact(tmp_path: Path) -> None:
    _artifact(tmp_path, "mp4")
    result = _resolve(tmp_path, "splash")
    assert result.returncode == 2
    assert not result.stdout


def test_live_selector_does_not_consume_stale_splash_artifact(tmp_path: Path) -> None:
    _artifact(tmp_path, "webm")
    result = _resolve(tmp_path, "hover:.target")
    assert result.returncode == 2
    assert not result.stdout


def test_seeded_ambiguous_recordings_fail_instead_of_guessing(tmp_path: Path) -> None:
    _artifact(tmp_path, "mp4")
    _artifact(tmp_path, "webm")
    result = _resolve(tmp_path, "splash", seeded=True)
    assert result.returncode == 2
    assert "ambiguous" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("extension", ["mp4", "webm"])
def test_reference_calibration_resolves_supported_seeded_format(
    tmp_path: Path, extension: str
) -> None:
    directory = tmp_path / "refcal-video"
    directory.mkdir()
    path = directory / f"raw.{extension}"
    path.write_bytes(b"recording")
    result = _resolve(tmp_path, "hover:.target", seeded=True, side="refcal")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(path)
    source = SCRIPT.read_text()
    assert "&& _raw_video_path refcal >/dev/null 2>&1; then" in source


def test_live_recording_producers_retain_mode_specific_paths() -> None:
    source = SCRIPT.read_text()
    for side, session in [("ref", "orig"), ("impl", "impl")]:
        assert f'"$OUT_DIR/{side}-video/raw.webm" {side} || exit 2' in source
        assert (
            f'--session "${{SESSION}}-{session}" record start "$OUT_DIR/{side}-video/raw.mp4"'
        ) in source


@pytest.mark.parametrize(("action", "extension"), [("splash", "webm"), ("hover:.x", "mp4")])
def test_real_media_artifact_is_decodable_after_resolution(
    tmp_path: Path, action: str, extension: str
) -> None:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    path = _artifact(tmp_path, extension)
    codec = "libvpx" if extension == "webm" else "libx264"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=32x32:r=10",
            "-t",
            "0.2",
            "-c:v",
            codec,
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    result = _resolve(tmp_path, action, working=True)
    assert result.returncode == 0, result.stderr
    frames = tmp_path / "frames"
    frames.mkdir()
    source = SCRIPT.read_text()
    extractor = (
        "_extract_frames() {"
        + source.split("_extract_frames() {", 1)[1].split(
            "build_target_roi_material_delta_frames() {", 1
        )[0]
    )
    extracted = subprocess.run(
        [
            "bash",
            "-c",
            "_video_md5() { python3 -c 'import hashlib,sys; "
            'print(hashlib.md5(open(sys.argv[1], "rb").read()).hexdigest())\' "$1"; }\n'
            + 'guard_materialization() { shift 3; [ "$#" -eq 0 ] || "$@"; }\n'
            + extractor
            + '\n_extract_frames "$1" "$2" ref',
            "extract-test",
            result.stdout.strip(),
            str(frames),
        ],
        env={
            **os.environ,
            "OUT_DIR": str(tmp_path),
            "FPS": "10",
            "VIDEO_STREAM_HELPER": str(SCRIPT.parent / "lib/stream_video_frames.py"),
            "TARGET_ROI_REF_FILTER": "",
            "TARGET_ROI_IMPL_FILTER": "",
            "RED": "",
            "NC": "",
        },
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert extracted.returncode == 0, extracted.stdout + extracted.stderr
    assert len(list(frames.glob("f-*.png"))) == 2
    assert (frames / ".fingerprint").read_text().strip()
