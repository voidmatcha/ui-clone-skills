"""Offline checks for fixed-bracket video observations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from ui_clone.fast import scroll_media

Record = dict[str, Any]
PLAN = dict(viewport=dict(width=500, height=400), waitMs=400, timeoutMs=1200, selectors=["video"])


def _shots() -> Record:
    shots = {}
    for side, node_id in (("ref", 1), ("impl", 7), ("repeat", 3)):
        identity = dict(selector="video", nodeId=node_id, tag="video", textHash="")
        media = dict(
            paused=True,
            seeking=False,
            currentTime=2.0,
            readyState=4,
            duration=12,
            muted=True,
            loop=False,
            playbackRate=1,
            videoWidth=1920,
            videoHeight=1080,
        )
        frame = dict(
            ms=410,
            scrollY=0,
            viewport=[500, 400],
            frames=20,
            maxGapMs=22,
            lastFrameAgeMs=4,
            issue=None,
            missing=[],
            selectorStates=[
                dict(
                    **identity,
                    count=1,
                    ambiguous=False,
                    replaced=False,
                    state="transparent",
                    media=media,
                )
            ],
            elements=[dict(**identity, index=0, opacity=0, hit=False)],
        )
        shots[side] = dict(before=frame, after=dict(deepcopy(frame), ms=470, frames=24))
    return shots


def _set(shots: Record, side: str, **fields: Any) -> None:
    for point in ("before", "after"):
        shots[side][point]["selectorStates"][0]["media"].update(fields)


def _row(shots: Record) -> Record:
    return scroll_media.compare(shots, PLAN, 0)[0]


def test_transparent_video_is_observed_without_matching_ids_across_documents() -> None:
    row = _row(_shots())
    assert row["status"] == "same"
    assert row["observations"]["heldTime"] == dict(
        status="same", values=dict.fromkeys(("ref", "impl", "repeat"), 2.0), unit="seconds"
    )
    assert row["diagnosticOnly"] and row["acceptanceEligible"] is False


def test_paused_original_and_looping_implementation_are_observations() -> None:
    shots = _shots()
    _set(shots, "impl", paused=False, loop=True)
    shots["impl"]["after"]["selectorStates"][0]["media"]["currentTime"] = 2.08
    row = _row(shots)
    assert row["status"] == "different"
    assert row["observations"]["playback"]["values"] == dict(
        ref="paused", impl="playing", repeat="paused"
    )
    assert row["observations"]["loop"]["status"] == "different"
    assert "heldTime" not in row["observations"]


def test_playing_time_offsets_are_never_compared() -> None:
    shots = _shots()
    for side, start in (("ref", 1), ("impl", 8), ("repeat", 5)):
        _set(shots, side, paused=False, currentTime=start)
        shots[side]["after"]["selectorStates"][0]["media"]["currentTime"] += 0.03
    row = _row(shots)
    assert row["status"] == "same"
    assert "heldTime" not in row["observations"]


def test_held_offsets_and_reference_variation_remain_distinct() -> None:
    shots = _shots()
    _set(shots, "impl", currentTime=4)
    assert _row(shots)["observations"]["heldTime"]["status"] == "different"
    _set(shots, "repeat", currentTime=3)
    assert _row(shots)["status"] == "reference-varied"
    _set(shots, "repeat", paused=False)
    assert _row(shots)["observations"]["playback"]["status"] == "reference-varied"


@pytest.mark.parametrize(
    "field,bad",
    [
        ("paused", 1),
        ("seeking", True),
        ("currentTime", float("nan")),
        ("currentTime", True),
        ("duration", None),
        ("duration", float("inf")),
        ("readyState", 1),
        ("readyState", True),
        ("videoWidth", 0),
        ("videoHeight", 2.5),
        ("playbackRate", 0),
        ("loop", "false"),
    ],
)
def test_bad_or_unready_media_is_unresolved(field: str, bad: Any) -> None:
    shots = _shots()
    _set(shots, "repeat", **{field: bad})
    assert _row(shots)["status"] == "unresolved"


@pytest.mark.parametrize(
    "field,value",
    [
        ("paused", False),
        ("currentTime", 2.1),
        ("readyState", 3),
        ("muted", False),
        ("loop", True),
        ("videoWidth", 1280),
    ],
)
def test_changed_bracket_is_unresolved(field: str, value: Any) -> None:
    shots = _shots()
    shots["ref"]["after"]["selectorStates"][0]["media"][field] = value
    assert _row(shots)["status"] == "unresolved"


@pytest.mark.parametrize(
    "mode",
    [
        "missing-side",
        "missing-media",
        "replacement",
        "multiple",
        "wrong-position",
        "late-bracket",
        "wrong-viewport",
        "identity",
        "loop-boundary",
        "extra-url",
    ],
)
def test_incomplete_or_structurally_invalid_brackets_are_unresolved(mode: str) -> None:
    shots = _shots()
    frame = shots["repeat"]["after"]
    item = frame["selectorStates"][0]
    if mode == "missing-side":
        del shots["repeat"]
    elif mode == "missing-media":
        del item["media"]
    elif mode == "replacement":
        item["replaced"] = True
    elif mode == "multiple":
        item.update(count=2, state="multiple")
    elif mode == "wrong-position":
        frame["scrollY"] = 1
    elif mode == "late-bracket":
        frame["ms"] = 501
    elif mode == "wrong-viewport":
        frame["viewport"] = [600, 400]
    elif mode == "identity":
        item["nodeId"] = 9
    elif mode == "loop-boundary":
        _set(shots, "repeat", paused=False)
        item["media"]["currentTime"] = 1
    elif mode == "extra-url":
        item["media"]["src"] = "https://example.invalid/video.mp4"
    assert _row(shots)["status"] == "unresolved"


def test_non_video_target_does_not_create_a_video_diagnostic() -> None:
    shots = _shots()
    for shot in shots.values():
        for frame in shot.values():
            item = frame["selectorStates"][0]
            item["tag"] = "div"
            del item["media"]
    assert scroll_media.compare(shots, PLAN, 0) == []
