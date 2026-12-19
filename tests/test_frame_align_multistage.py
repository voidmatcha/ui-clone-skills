"""Settled gaps must not permanently discard subsequent sustained motion."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

LIB = Path(__file__).resolve().parents[1] / "scripts/verify/lib/frame-align.sh"


def _analyze(
    frames: Path, *, gap: int = 30, floor: int = 1, counts: dict[int, int] | None = None
) -> tuple[dict[str, Any], str]:
    override = ""
    if counts is not None:
        # Stub only image comparison. The production grouping, floor, threshold,
        # marker writing and diagnostic receipt all run unchanged.
        cases = " ".join(f"f-{index:06d}.png) echo {n} ;;" for index, n in counts.items())
        override = (
            f'_frame_changed_pixel_count() {{ case "${{2##*/}}" in {cases} *) echo 0 ;; esac; }}; '
        )
    proc = subprocess.run(
        [
            "bash",
            "-c",
            'set -euo pipefail; source "$1"; '
            + override
            + 'FRAME_CHANGE_AE_THRESHOLD=5000 FRAME_CHANGE_CLUSTER_GAP_FRAMES="$3" '
            'analyze_timing "$2" test "$4"',
            "bash",
            str(LIB),
            str(frames),
            str(gap),
            str(floor),
        ],
        check=True,
        text=True,
        capture_output=True,
        timeout=30,
    )
    receipt = json.loads((frames / ".timing-clusters.json").read_text())
    assert int((frames / ".first-change").read_text()) == receipt["firstChange"]
    assert int((frames / ".last-change").read_text()) == receipt["lastChange"]
    return receipt, proc.stdout


@pytest.mark.parametrize(
    ("changes", "expected_last", "admitted", "ignored"),
    [
        ([35, 150, 151, 152, 200, 201, 202], 202, 2, 0),
        ([35, 150], 35, 0, 1),
        ([35, 150, 151], 35, 0, 2),  # Isolated flash: onset and return.
        ([35, 150, 220, 290], 35, 0, 3),  # Spaced ambient single changes.
        ([35, 150, 151, 220, 221, 222, 300], 222, 1, 3),
        ([35, 150, 180, 210], 210, 1, 0),  # Exactly the existing gap boundary.
        ([35, 150, 181, 212], 35, 0, 3),
    ],
)
def test_subsequent_clusters(
    tmp_path: Path, changes: list[int], expected_last: int, admitted: int, ignored: int
) -> None:
    for index in [1, *changes]:
        (tmp_path / f"f-{index:06d}.png").touch()
    receipt, output = _analyze(tmp_path, counts=dict.fromkeys(changes, 6000))
    assert receipt["firstChange"] == 35
    assert receipt["lastChange"] == expected_last
    assert receipt["admittedSubsequentClusters"] == admitted
    assert receipt["ignoredIsolatedPoints"] == ignored
    if admitted:
        assert "transition causality unverified" in output


def test_gap_disabled_keeps_all_changes(tmp_path: Path) -> None:
    for index in [1, 4, 200]:
        (tmp_path / f"f-{index:06d}.png").touch()
    receipt, _ = _analyze(tmp_path, gap=0, counts={4: 6000, 200: 6000})
    assert (receipt["firstChange"], receipt["lastChange"]) == (4, 200)
    assert receipt["ignoredIsolatedPoints"] == 0


def test_action_floor_and_pixel_threshold_are_preserved(tmp_path: Path) -> None:
    for index in [1, 4, 5, 6, 7, 100]:
        (tmp_path / f"f-{index:06d}.png").touch()
    receipt, _ = _analyze(tmp_path, floor=5, counts={4: 6000, 5: 5000, 6: 4999, 7: 6000, 100: 6000})
    assert (receipt["firstChange"], receipt["lastChange"]) == (7, 7)
    assert receipt["changePoints"] == 2


def test_no_post_action_motion_keeps_no_motion_sentinel(tmp_path: Path) -> None:
    for index in [1, 4, 100]:
        (tmp_path / f"f-{index:06d}.png").touch()
    receipt, _ = _analyze(tmp_path, floor=5, counts={4: 6000})
    assert (receipt["firstChange"], receipt["lastChange"]) == (1, 1)
    assert receipt["changePoints"] == 0


def test_small_edges_do_not_authorize_alignment(tmp_path: Path) -> None:
    for index in range(1, 24):
        (tmp_path / f"f-{index:06d}.png").touch()
    receipt, output = _analyze(
        tmp_path, floor=4, counts=dict.fromkeys([2, 3, 4, 6, 9, 14, 15, 16, 21, 22], 50)
    )
    assert (receipt["firstChange"], receipt["lastChange"], receipt["changePoints"]) == (1, 1, 0)
    assert receipt["fineMotion"] == {
        "diagnosticOnly": True,
        "minChangedPixels": 50,
        "intervals": [
            {"firstChange": 4, "lastChange": 9, "changePoints": 3},
            {"firstChange": 14, "lastChange": 16, "changePoints": 3},
        ],
    }
    assert "diagnostic only" in output


def test_small_motion_rejects_missing_frames_and_noise(tmp_path: Path) -> None:
    for index in [1, 2, 3, 5, 6, 7, 8, 9, 10]:
        (tmp_path / f"f-{index:06d}.png").touch()
    counts = {2: 100, 3: 100, 5: 100, 6: 100, 7: 100, 8: 49, 9: 49, 10: 49}
    receipt, _ = _analyze(tmp_path, counts=counts)
    assert receipt["fineMotion"]["intervals"] == []


@pytest.mark.skipif(not shutil.which("magick"), reason="ImageMagick required")
def test_real_pixels_initial_paint_pause_cover_and_settle(tmp_path: Path) -> None:
    # Sparse frame names preserve a pause longer than the existing 30-frame
    # gap. A later cover evolves over multiple frames, then holds its result.
    for index, color in [
        (1, "black"),
        (35, "white"),
        (150, "red"),
        (151, "green"),
        (152, "blue"),
        (153, "blue"),
    ]:
        Image.new("RGB", (128, 128), color).save(tmp_path / f"f-{index:06d}.png")
    receipt, _ = _analyze(tmp_path)
    assert (receipt["firstChange"], receipt["lastChange"]) == (35, 152)
    assert receipt["admittedSubsequentClusters"] == 1
    assert receipt["ignoredIsolatedPoints"] == 0
