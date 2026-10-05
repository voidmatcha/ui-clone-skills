"""Reusable temporal output paths must preserve earlier invocation evidence."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPARATOR = ROOT / "scripts/verify/video-transition-compare.sh"
WRAPPER = ROOT / "skills/visual-debug/scripts/video-motion-compare.sh"


def _archive(directory: Path) -> None:
    source = COMPARATOR.read_text()
    function = (
        "archive_previous_transition_attempt() {"
        + source.split("archive_previous_transition_attempt() {", 1)[1].split(
            "\narchive_previous_transition_attempt || exit 2", 1
        )[0]
    )
    subprocess.run(
        ["bash", "-c", function + "\narchive_previous_transition_attempt"],
        env={**os.environ, "OUT_DIR": str(directory), "UI_CLONE_VMC_INVOCATION_ID": "test-archive"},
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
