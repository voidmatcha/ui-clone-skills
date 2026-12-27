"""Interaction PNG retention preserves measured failures and calibration inputs."""
from __future__ import annotations

import json
from pathlib import Path

from ui_clone.interaction_frame_retention import retain_interaction_frames


def _capture(root: Path, *, failure_row: int | None = 3) -> None:
    root.mkdir(exist_ok=True)
    (root / "result.txt").write_text(
        "Total frames: 20\nPass: 19\nFail: 1\nVerdict: FAIL\n"
        + (f"| f-{failure_row:06d} | 0.4 | ❌ |\n" if failure_row else ""),
        encoding="utf-8",
    )
    for name in ("ref-frames", "impl-frames", "ref-delta-frames", "diff-frames"):
        directory = root / name
        directory.mkdir()
        (directory / ".first-change").write_text("5" if name.startswith("ref") else "2")
        for index in range(1, 21):
            (directory / f"f-{index:06d}.png").write_bytes(b"x" * 10)
    (root / "ref-video").mkdir()
    (root / "ref-video/raw.webm").write_bytes(b"video")
    (root / "capture-retry.json").write_text('{}')


def test_keeps_offset_failure_frames_and_jitter_then_records_every_drop(tmp_path: Path) -> None:
    _capture(tmp_path)
    receipt = retain_interaction_frames(tmp_path, sample_limit=2, jitter=1)
    for name, required in (("ref-frames", {6, 7, 8}), ("ref-delta-frames", {6, 7, 8}),
                           ("impl-frames", {3, 4, 5}), ("diff-frames", {3})):
        kept = {int(path.stem[2:]) for path in (tmp_path / name).glob("*.png")}
        assert required <= kept
        assert len(kept - required) == 2
    assert receipt["droppedFrames"] == 62
    assert receipt["droppedBytes"] == 620
    assert json.loads((tmp_path / "frame-retention.json").read_text()) == receipt
    assert (tmp_path / "ref-video/raw.webm").read_bytes() == b"video"
    assert (tmp_path / "ref-frames/.first-change").read_text() == "5"
    assert (tmp_path / "capture-retry.json").read_text() == '{}'
    for entry in receipt["directories"]:
        dropped = {index for low, high in entry["droppedFrameRanges"] for index in range(low, high + 1)}
        assert len(dropped) == entry["droppedFrames"]
        assert all(not (tmp_path / entry["directory"] / f"f-{index:06d}.png").exists() for index in dropped)


def test_passing_capture_retention_is_bounded(tmp_path: Path) -> None:
    _capture(tmp_path, failure_row=None)
    receipt = retain_interaction_frames(tmp_path, sample_limit=3)
    assert receipt["droppedFrames"] == 68
    assert all(len(list(directory.glob("*.png"))) == 3 for directory in tmp_path.glob("*-frames"))


def test_incomplete_measurement_and_missing_alignment_preserve_evidence(tmp_path: Path) -> None:
    _capture(tmp_path)
    (tmp_path / "result.txt").unlink()
    assert retain_interaction_frames(tmp_path)["status"] == "preserved-incomplete-measurement"
    assert len(list(tmp_path.glob("*-frames/*.png"))) == 80
    (tmp_path / "result.txt").write_text("Total frames: 20\nPass: 20\nFail: 0\nVerdict: PASS\n")
    (tmp_path / "ref-frames/.first-change").unlink()
    receipt = retain_interaction_frames(tmp_path)
    assert len(list((tmp_path / "ref-frames").glob("*.png"))) == 20
    assert len(list((tmp_path / "ref-delta-frames").glob("*.png"))) == 20
    assert any(row["status"] == "preserved-missing-alignment" for row in receipt["directories"])


def test_fully_divergent_capture_is_bounded_to_worst_and_spread_rows(tmp_path: Path) -> None:
    _capture(tmp_path)
    # Rows 1..20 all fail; row 13 is the worst and row 5 the second worst.
    scores = {index: 0.5 for index in range(1, 21)} | {13: 0.01, 5: 0.02}
    (tmp_path / "result.txt").write_text(
        "Total frames: 20\nPass: 0\nFail: 20\nVerdict: FAIL\n"
        + "".join(f"| f-{index:06d} | {score} | ❌ |\n" for index, score in scores.items())
    )
    receipt = retain_interaction_frames(tmp_path, sample_limit=0, jitter=0, failure_limit=6)
    retained = receipt["failureRowsRetained"]
    assert len(retained) == 6 and {13, 5, 1, 20} <= set(retained)
    assert receipt["failureRowsTotal"] == 20 and receipt["failureRowsDropped"] == 14
    assert {int(path.stem[2:]) for path in (tmp_path / "diff-frames").glob("*.png")} == set(retained)
    # Frames of dropped failing rows are reported apart from other dropped frames
    # (here the pre-onset frames of the offset directories).
    assert receipt["droppedFailureFrames"] > 0
    assert receipt["droppedFailureFrames"] + receipt["droppedPassingFrames"] == receipt["droppedFrames"]
    assert sum(row["droppedFailureFrames"] for row in receipt["directories"]) == receipt["droppedFailureFrames"]
    assert receipt["footprint"]["videoBytes"] == 5
    assert (tmp_path / "ref-video/raw.webm").read_bytes() == b"video"


def test_failures_under_the_limit_are_all_kept(tmp_path: Path) -> None:
    _capture(tmp_path)
    receipt = retain_interaction_frames(tmp_path, sample_limit=0, jitter=0, failure_limit=24)
    assert receipt["failureRowsDropped"] == 0
    assert receipt["failureRowsRetained"] == [3]
    assert receipt["droppedFailureFrames"] == 0


def test_zero_failure_limit_keeps_no_failing_rows_but_records_them(tmp_path: Path) -> None:
    _capture(tmp_path)
    receipt = retain_interaction_frames(tmp_path, sample_limit=0, jitter=0, failure_limit=0)
    assert receipt["failureRowsTotal"] == 1 and receipt["failureRowsRetained"] == []
    assert not list((tmp_path / "diff-frames").glob("*.png"))


def test_click_wrapper_applies_policy_after_comparator(tmp_path: Path) -> None:
    import os
    import subprocess

    repo = Path(__file__).resolve().parents[1]
    reference = tmp_path / "reference"
    reference.mkdir()
    (reference / "regions.json").write_text(json.dumps({"regions": [
        {"name": "button", "triggerType": "click-toggle", "selector": ".button"},
    ]}))
    plugin = tmp_path / "plugin"
    verify = plugin / "scripts/verify"
    verify.mkdir(parents=True)
    stub = verify / "video-transition-compare.sh"
    stub.write_text('''#!/usr/bin/env bash
mkdir -p "$4/ref-frames"
printf '1' > "$4/ref-frames/.first-change"
for index in $(seq 1 20); do
  printf 'frame' > "$4/ref-frames/f-$(printf '%06d' "$index").png"
done
printf 'Total frames: 20\nPass: 20\nFail: 0\nVerdict: PASS\n' > "$4/result.txt"
exit 0
''')
    process = subprocess.run(
        ["bash", str(repo / "skills/visual-debug/scripts/click-state-compare.sh"),
         "https://example.test", "https://example.test", "retention-test", str(reference)],
        env={**os.environ, "PLUGIN_ROOT": str(plugin)}, capture_output=True, text=True, timeout=30,
    )
    assert process.returncode == 0, process.stderr
    receipts = list(reference.glob("transitions/**/frame-retention.json"))
    assert len(receipts) == 1
    receipt = json.loads(receipts[0].read_text())
    assert receipt["droppedFrames"] == 15
    assert len(list(receipts[0].parent.glob("ref-frames/*.png"))) == 5


def test_a_clip_cut_from_a_kept_recording_is_dropped(tmp_path: Path) -> None:
    import hashlib

    _capture(tmp_path)
    for side, md5 in (("ref", hashlib.md5(b"recording").hexdigest()), ("impl", "of another recording")):
        folder = tmp_path / f"{side}-video"
        folder.mkdir(exist_ok=True)
        (folder / "raw.mp4").write_bytes(b"recording")
        (folder / "working.mkv").write_bytes(b"clip")
        (folder / "working-video.json").write_text(json.dumps({"rawMd5": md5, "trimStartSeconds": 1.5}))
    receipt = retain_interaction_frames(tmp_path)
    assert receipt["droppedWorkingClips"] == [{"clip": "ref-video/working.mkv", "bytes": 4, "trimStartSeconds": 1.5}]
    assert not (tmp_path / "ref-video/working.mkv").exists() and (tmp_path / "ref-video/raw.mp4").exists()
    assert (tmp_path / "impl-video/working.mkv").exists(), "a clip whose recording is gone is the only copy"
