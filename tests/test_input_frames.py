"""Input-locked frames expose a delayed candidate and preserve unresolved points."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast.input_frames import compare_frames, schedule


def fixture(tmp_path: Path, delay: int = 0) -> tuple[dict[str, Any], dict[str, Any]]:
    options: dict[str, Any] = dict(width=32, height=24, durationMs=64, stepMs=16, endPx=100)
    arms: dict[str, Any] = {}
    for side in "abc":
        frames = []
        for i, ms in enumerate(schedule(64, 16)):
            progress = min(1, max(0, (ms - (delay if side == "c" else 0)) / 64))
            frame: dict[str, Any] = dict(
                ms=ms,
                requestedMs=ms,
                endMs=ms,
                y=100,
                top=4,
                left=4,
                width=16,
                height=16,
                opacity=progress,
                effectiveOpacity=progress,
                visible=True,
                assetsReady=True,
                fontStatus="loaded",
                animations=0,
                transform="none",
            )
            frame["after"] = frame.copy()
            frame["file"] = f"clock-{side}-{i}.png"
            arr = np.random.default_rng(42).integers(0, 200, (24, 32, 3), dtype=np.uint8)
            arr[4:20, 4:20, 0] = int(progress * 255)
            Image.fromarray(arr).save(tmp_path / frame["file"])
            frames.append(frame)
        arms[side] = dict(
            status="observed",
            issues=[],
            identity={"tag": "div", "text": "Card"},
            url="https://impl.test/" if side == "c" else "https://ref.test/",
            frames=frames,
        )
    return arms, options


def test_dense_schedule_retains_duration_and_tail() -> None:
    assert schedule(65, 16) == [0, 16, 32, 48, 64, 65, 80, 96, 97]
    with pytest.raises(ValueError):
        schedule(64, 0)


def test_every_setup_position_needs_the_declared_dwell(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path)
    options.update(startPx=0, viaPx=200, setupMs=1032)
    for arm in arms.values():
        arm["setup"] = [dict(y=y, advancedMs=1032) for y in (0, 200)]
    assert compare_frames(tmp_path, arms, options)["status"] == "observed"
    arms["c"]["setup"][1]["advancedMs"] = 832
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable" and result["measured"] == 0
    assert "c setup" in result["issues"][0]


def test_matching_sequence_is_diagnostic_with_input_times_preserved(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path)
    before = copy.deepcopy(arms)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "observed"
    assert result["requested"] == 7 and result["measured"] == 7 and result["exact"] == 7
    assert result["active"] == dict(requested=3, measured=3, exact=3)
    assert result["timing"]["deltaMs"] == 0
    assert not result["acceptanceEligible"] and not result["wholeCloneCertified"]
    assert result["rows"][0]["cropReason"]
    assert arms == before
    json.dumps(result, allow_nan=False)


def test_planted_frame_delay_keeps_endpoints_equal_and_midpoints_different(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path, 16)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "different"
    assert result["timing"]["deltaMs"] == 16
    assert result["timing"]["bracketMs"]["c"] == [16, 32]
    assert result["rows"][0]["comparison"]["exact"]
    assert result["rows"][-1]["comparison"]["exact"]
    assert result["active"]["exact"] == 0
    assert result["rows"][2]["comparison"]["pairs"]["ac"]["ae"] > 0


def test_reference_disagreement_never_becomes_exact(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path)
    file = tmp_path / arms["b"]["frames"][2]["file"]
    arr = np.array(Image.open(file))
    arr[2, 2] ^= 1
    Image.fromarray(arr).save(file)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["exact"] == 6 and result["referenceExact"] == 6
    assert result["rows"][2]["comparison"]["pairs"]["ac"]["ae"] == 0
    assert result["rows"][2]["comparison"]["pairs"]["ab"]["ae"] == 1


@pytest.mark.parametrize(
    "defect", ["missing", "timestamp", "shutter", "identity", "offscreen", "hidden", "animation"]
)
def test_invalid_receipts_cannot_pass(tmp_path: Path, defect: str) -> None:
    arms, options = fixture(tmp_path)
    frame = arms["c"]["frames"][2]
    if defect == "missing":
        arms["c"]["frames"].pop()
    if defect == "timestamp":
        frame["ms"] += 1
    if defect == "shutter":
        frame["after"]["opacity"] += 0.1
    if defect == "identity":
        arms["c"]["identity"]["text"] = "Other"
    if defect == "offscreen":
        frame["top"] = 300
    if defect == "hidden":
        frame["visible"] = False
    if defect == "animation":
        frame["animations"] = 1
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["measured"] == 0 and result["exact"] == 0
    assert len(result["rows"]) == 7


def test_missing_pixels_keep_the_original_denominator(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path)
    (tmp_path / arms["c"]["frames"][2]["file"]).unlink()
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["requested"] == 7 and result["measured"] == 6 and result["exact"] == 6
    assert result["rows"][2]["reason"]


def test_static_target_cannot_borrow_moving_background(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path)
    for arm in arms.values():
        for frame in arm["frames"]:
            frame.update(opacity=1, effectiveOpacity=1)
            frame["after"].update(opacity=1, effectiveOpacity=1)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["active"]["measured"] == 0
    assert not result["timing"]["motionObserved"]["a"]


def test_transparent_motion_precedes_the_visible_reveal(tmp_path: Path) -> None:
    arms, options = fixture(tmp_path)
    for arm in arms.values():
        for i, frame in enumerate(arm["frames"]):
            for sample in (frame, frame["after"]):
                sample.update(left=4 + min(i, 4), opacity=1)
                if i < 2:
                    sample["effectiveOpacity"] = 0
    result = compare_frames(tmp_path, arms, options)
    assert result["timing"]["onsetMs"]["c"] == 32
    assert result["timing"]["bracketMs"]["c"] == [16, 32]
    assert result["active"]["measured"] == 2
    assert result["measured"] == 7
    for arm in arms.values():
        for frame in arm["frames"]:
            for sample in (frame, frame["after"]):
                sample["effectiveOpacity"] = 0
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["active"]["measured"] == 0
    assert not result["timing"]["motionObserved"]["a"]


@pytest.mark.parametrize("side", ["a", "b", "c"])
def test_hidden_start_needs_a_visible_reveal_in_every_arm(tmp_path: Path, side: str) -> None:
    arms, options = fixture(tmp_path)
    for arm in arms.values():
        frame = arm["frames"][0]
        for sample in (frame, frame["after"]):
            sample.update(visible=False, preReveal=True, layoutAvailable=True)
    assert compare_frames(tmp_path, arms, options)["status"] == "observed"
    for frame in arms[side]["frames"][:-1]:
        for sample in (frame, frame["after"]):
            sample.update(visible=False, preReveal=True, layoutAvailable=True)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["measured"] == 0 and side in result["issues"][0]


@pytest.mark.parametrize("field", ["textSha256", "backgroundColor"])
def test_paint_and_text_require_evidence_inside_the_subject(tmp_path: Path, field: str) -> None:
    arms, options = fixture(tmp_path)
    for arm in arms.values():
        for i, frame in enumerate(arm["frames"]):
            for value in (frame, frame["after"]):
                value.update(opacity=1, effectiveOpacity=1)
                value[field] = str(min(i, 4))
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "observed"
    assert result["active"]["measured"] == 3
    for arm in arms.values():
        for i, frame in enumerate(arm["frames"]):
            path = tmp_path / frame["file"]
            pixels = np.array(Image.open(path))
            pixels[4:20, 4:20, 0] = 0
            pixels[0, 0] = i
            Image.fromarray(pixels).save(path)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert result["active"]["measured"] == 0


def _controlled_recording(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    arms, options = fixture(tmp_path)
    options["controlCss"] = True
    for side, arm in arms.items():
        # The candidate renders via JavaScript. Only the references need CSS control.
        records = (
            []
            if side == "c"
            else [
                dict(
                    id=1,
                    startMs=-4087,
                    rate=1,
                    held=False,
                    initialCurrentTime=0,
                    lastRequestedTime=4087,
                    lastReadBackTime=4086.9999999999995,
                    timing={"duration": 4087},
                ),
                dict(
                    id=2,
                    startMs=16,
                    rate=1,
                    held=True,
                    initialCurrentTime=0,
                    lastRequestedTime=0,
                    lastReadBackTime=0,
                    timing={"duration": 700},
                ),
            ]
        )
        arm["cssControl"] = dict(enabled=True, records=records, issues=[])
        for frame in arm["frames"]:
            # The second animation is created after the shutter at the same clock tick.
            n = 0 if not records else 1 + int(frame["ms"] > 16)
            frame["controlledAnimations"] = frame["after"]["controlledAnimations"] = n
    return arms, options


def test_css_control_independent_ownership_and_native_roundoff(tmp_path: Path) -> None:
    arms, options = _controlled_recording(tmp_path)
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "observed", result["issues"]
    assert result["controlledAnimations"] == {"a": 2, "b": 2, "c": 0}
    assert result["acceptanceEligible"] is False


@pytest.mark.parametrize(
    "defect",
    [
        "missing",
        "disabled",
        "unexpected",
        "plan",
        "issues",
        "truncated",
        "duplicate",
        "nonfinite",
        "zero-rate",
        "held",
        "readback",
        "future",
        "too-late",
        "shutter",
        "decreasing",
        "missing-count",
        "boolean-count",
        "orphan",
    ],
)
def test_css_control_inconsistent_evidence_retains_schedule(tmp_path: Path, defect: str) -> None:
    arms, options = _controlled_recording(tmp_path)
    arm = arms["b"]
    receipt = arm["cssControl"]
    records = receipt["records"]
    frames = arm["frames"]
    if defect == "missing":
        del arm["cssControl"]
    elif defect == "disabled":
        receipt["enabled"] = False
    elif defect == "unexpected":
        options["controlCss"] = False
    elif defect == "plan":
        arm["options"] = {"controlCss": False}
    elif defect == "issues":
        receipt["issues"] = ["animation sought"]
    elif defect == "truncated":
        records.pop()
    elif defect == "duplicate":
        records[1]["id"] = 1
    elif defect == "nonfinite":
        records[0]["startMs"] = float("nan")
    elif defect == "zero-rate":
        records[0]["rate"] = 0
    elif defect == "held":
        records[1]["held"] = 1
    elif defect == "readback":
        records[0]["lastReadBackTime"] -= 1
    elif defect == "future":
        records[1]["startMs"] = 48
    elif defect == "too-late":
        records[1]["startMs"] = 0
    elif defect == "shutter":
        frames[1]["after"]["controlledAnimations"] = 2
    elif defect == "decreasing":
        frames[2]["controlledAnimations"] = frames[2]["after"]["controlledAnimations"] = 0
    elif defect == "missing-count":
        del frames[0]["controlledAnimations"]
    elif defect == "boolean-count":
        frames[0]["after"]["controlledAnimations"] = True
    else:
        records.append({**records[1], "id": 3, "startMs": frames[-1]["ms"]})
    result = compare_frames(tmp_path, arms, options)
    assert result["status"] == "unmeasurable"
    assert len(result["rows"]) == result["requested"] == len(frames)
    assert result["measured"] == result["exact"] == 0
    assert any("CSS" in problem for problem in result["issues"])
    assert "controlledAnimations" not in result
