"""Reusable temporal output paths must preserve earlier invocation evidence."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPARATOR = ROOT / "scripts/verify/video-transition-compare.sh"
WRAPPER = ROOT / "skills/visual-debug/scripts/video-motion-compare.sh"
HELPER = ROOT / "scripts/verify/lib/attempt_archive.py"


def _archive(directory: Path, env: dict[str, str] | None = None) -> None:
    source = COMPARATOR.read_text()
    function = (
        "archive_previous_transition_attempt() {"
        + source.split("archive_previous_transition_attempt() {", 1)[1].split(
            "\narchive_previous_transition_attempt || exit 2", 1
        )[0]
    )
    assert "ATTEMPT_ARCHIVE_HELPER" in function
    subprocess.run(
        ["bash", "-c", function + "\narchive_previous_transition_attempt"],
        env={
            **os.environ,
            **(env or {}),
            "OUT_DIR": str(directory),
            "ATTEMPT_ARCHIVE_HELPER": str(HELPER),
            "UI_CLONE_VMC_INVOCATION_ID": "test-archive",
        },
        capture_output=True,
        check=True,
        timeout=10,
    )


def test_prior_raw_frames_and_sidecars_survive_two_rewrites(tmp_path: Path) -> None:
    video = tmp_path / "ref-video/raw.webm"
    video.parent.mkdir()
    video.write_bytes(b"first raw video")
    frame = tmp_path / "ref-frames/pos-000.png"
    frame.parent.mkdir()
    frame.write_bytes(b"first frame")
    manifest = tmp_path / "scroll-chunk-manifest.json"
    manifest.write_text('{"frameHashes": ["original"]}')
    (tmp_path / ".transition-compare.lock").mkdir()
    original_hash = hashlib.sha256(frame.read_bytes()).hexdigest()
    _archive(tmp_path)
    # Copying must preserve writable current paths for chunk resume.
    assert video.read_bytes() == b"first raw video"
    assert frame.read_bytes() == b"first frame"
    video.write_bytes(b"second raw video")
    frame.write_bytes(b"second frame")
    manifest.write_text('{"frameHashes": ["second"]}')
    _archive(tmp_path)
    snapshots = list((tmp_path / "attempts").iterdir())
    assert len(snapshots) == 2
    first = next(
        p for p in snapshots if (p / "ref-video/raw.webm").read_bytes() == b"first raw video"
    )
    assert (
        hashlib.sha256((first / "ref-frames/pos-000.png").read_bytes()).hexdigest() == original_hash
    )
    assert (first / manifest.name).read_text() == '{"frameHashes": ["original"]}'
    assert not any((p / "attempts").exists() for p in snapshots)
    assert not any((p / ".transition-compare.lock").exists() for p in snapshots)


def test_empty_first_invocation_does_not_create_history(tmp_path: Path) -> None:
    (tmp_path / ".transition-compare.lock").mkdir()
    _archive(tmp_path)
    assert not (tmp_path / "attempts").exists()


@pytest.mark.parametrize("code", [124, 130, 137, 143])
def test_interrupted_mode_preserves_prior_report_without_publishing_complete(
    tmp_path: Path,
    code: int,
) -> None:
    project = tmp_path / "project"
    library = project / "scripts/verify/lib"
    library.mkdir(parents=True)
    (library / "position-compare.sh").write_text(
        "dynamic_selectors_from_spec() { printf '%s' ''; }\n"
    )
    locks = project / "scripts/lib"
    locks.mkdir()
    shutil.copy(ROOT / "scripts/lib/exclusive-lock.sh", locks)
    compare = project / "scripts/verify/video-transition-compare.sh"
    compare.write_text(f"exit {code}\n")
    ref = tmp_path / "ref"
    transitions = ref / "transitions"
    transitions.mkdir(parents=True)
    (ref / "motion.json").write_text(
        '{"waapi": [{"target": ".hero"}], "loadLifecycle": {"hasTransientOverlay": true}}'
    )
    result = transitions / "video-motion-result.txt"
    prior_report = "Pass: 1\n# video-motion-compare: COMPLETE\n"
    result.write_text(prior_report)
    proc = subprocess.run(
        ["bash", str(WRAPPER), "https://ref.test", "http://impl.test", "retention", str(ref)],
        env={**os.environ, "PLUGIN_ROOT": str(project), "PRE_FILTER": "0"},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == code, proc.stderr
    assert "INCOMPLETE" in result.read_text()
    assert ": COMPLETE" not in result.read_text()
    reports = list((transitions / "video-motion/attempts").glob("prior-result.*"))
    assert len(reports) == 1
    assert reports[0].read_text() == prior_report


def _frames(directory: Path, count: int, *, size: int = 2000) -> dict[str, bytes]:
    directory.mkdir(parents=True, exist_ok=True)
    written = {}
    for index in range(1, count + 1):
        name = f"f-{index:06d}.png"
        data = f"frame {index} ".encode() * (size // 10)
        (directory / name).write_bytes(data)
        written[name] = data
    return written


def _only_snapshot(root: Path) -> Path:
    snapshots = list((root / "attempts").iterdir())
    assert len(snapshots) == 1
    return snapshots[0]


def test_retry_keeps_verdict_artifacts_and_samples_bulk_frames(tmp_path: Path) -> None:
    ref = _frames(tmp_path / "ref-frames", 300)
    _frames(tmp_path / "diff-frames", 40)
    _frames(tmp_path / "ref-frames/nested", 12)
    (tmp_path / "result.txt").write_text("Pass: 3\nFail: 1\n")
    (tmp_path / "frame-storage-ref.json").write_text('{"frames": 300}')
    (tmp_path / "ref-video").mkdir()
    (tmp_path / "ref-video/raw.webm").write_bytes(b"raw video")
    (tmp_path / "ref-frames/note.txt").write_text("sidecar in a frame dir")
    shots = tmp_path / "shots"
    _frames(shots, 3)  # below the frame-directory threshold: copied whole

    _archive(tmp_path)

    snapshot = _only_snapshot(tmp_path)
    assert (snapshot / "result.txt").read_text() == "Pass: 3\nFail: 1\n"
    assert (snapshot / "frame-storage-ref.json").read_text() == '{"frames": 300}'
    assert (snapshot / "ref-video/raw.webm").read_bytes() == b"raw video"
    assert (snapshot / "ref-frames/note.txt").read_text() == "sidecar in a frame dir"
    assert len(list((snapshot / "shots").glob("*.png"))) == 3
    kept = sorted(p.name for p in (snapshot / "ref-frames").glob("*.png"))
    assert len(kept) == 5
    assert kept[0] == "f-000001.png" and kept[-1] == "f-000300.png"
    for name in kept:
        assert (snapshot / "ref-frames" / name).read_bytes() == ref[name]
    assert len(list((snapshot / "diff-frames").glob("*.png"))) == 5
    assert len(list((snapshot / "ref-frames/nested").glob("*.png"))) == 5
    # Live paths stay complete for chunk resumes.
    assert len(list((tmp_path / "ref-frames").glob("*.png"))) == 300


def test_attempt_receipt_records_what_was_dropped(tmp_path: Path) -> None:
    ref = _frames(tmp_path / "ref-frames", 50)
    (tmp_path / "result.txt").write_text("x")

    _archive(tmp_path)

    snapshot = _only_snapshot(tmp_path)
    receipt = json.loads((snapshot / "attempt-retention.json").read_text())
    assert receipt["mode"] == "representative-frames"
    assert receipt["frameSamplesPerDirectory"] == 5
    assert receipt["invocationId"] == "test-archive"
    (entry,) = receipt["directories"]
    assert entry["directory"] == "ref-frames"
    assert (entry["beforeFrames"], entry["retainedFrames"], entry["droppedFrames"]) == (50, 5, 45)
    assert entry["droppedBytes"] == sum(len(ref[n]) for n in ref if n not in entry["retainedNames"])
    assert receipt["droppedFrames"] == 45
    assert receipt["droppedBytes"] == entry["droppedBytes"]
    assert [item["name"] for item in entry["frames"]] == sorted(ref)
    for item in entry["frames"]:
        assert item["sha256"] == hashlib.sha256(ref[item["name"]]).hexdigest()
        assert item["bytes"] == len(ref[item["name"]])
    covered = sum(hi - lo + 1 for lo, hi in entry["droppedFrameNumberRanges"])
    assert covered == 45
    assert "attempt-retention.json" not in {p.name for p in tmp_path.iterdir()}


def test_all_frames_mode_restores_full_copy(tmp_path: Path) -> None:
    _frames(tmp_path / "ref-frames", 30)

    _archive(tmp_path, {"UI_CLONE_VMC_ATTEMPT_FRAME_SAMPLES": "all"})

    snapshot = _only_snapshot(tmp_path)
    assert len(list((snapshot / "ref-frames").glob("*.png"))) == 30
    receipt = json.loads((snapshot / "attempt-retention.json").read_text())
    assert receipt["mode"] == "all-frames"
    assert receipt["droppedFrames"] == 0


def test_invalid_sample_setting_blocks_instead_of_guessing(tmp_path: Path) -> None:
    _frames(tmp_path / "ref-frames", 30)

    with pytest.raises(subprocess.CalledProcessError):
        _archive(tmp_path, {"UI_CLONE_VMC_ATTEMPT_FRAME_SAMPLES": "many"})

    assert not (tmp_path / "attempts").exists()
    assert len(list((tmp_path / "ref-frames").glob("*.png"))) == 30


def test_snapshot_size_is_bounded_by_samples_not_frame_count(tmp_path: Path) -> None:
    _frames(tmp_path / "ref-frames", 400, size=20_000)
    (tmp_path / "result.txt").write_text("x")
    live = sum(p.stat().st_size for p in (tmp_path / "ref-frames").iterdir())

    _archive(tmp_path)

    snapshot = _only_snapshot(tmp_path)
    archived = sum(p.stat().st_size for p in snapshot.rglob("*") if p.is_file())
    assert archived < live / 20


def test_hardlinked_and_symlinked_frames_do_not_dangle(tmp_path: Path) -> None:
    frames = tmp_path / "ref-frames"
    _frames(frames, 20)
    (frames / "f-000003.png").unlink()
    os.link(frames / "f-000002.png", frames / "f-000003.png")
    (frames / "latest.png").symlink_to("f-000001.png")
    (frames / "middle.png").symlink_to("f-000007.png")

    _archive(tmp_path)

    snapshot = _only_snapshot(tmp_path)
    assert (snapshot / "ref-frames/latest.png").is_symlink()
    assert (snapshot / "ref-frames/f-000001.png").exists()
    assert not (snapshot / "ref-frames/f-000003.png").is_symlink()
    assert not (snapshot / "ref-frames/f-000007.png").exists()
    assert not os.path.lexists(snapshot / "ref-frames/middle.png")
    receipt = json.loads((snapshot / "attempt-retention.json").read_text())
    assert receipt["directories"][0]["droppedLinks"] == ["middle.png"]
