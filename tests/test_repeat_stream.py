"""Compositor selection retains missing support and never searches by pixels."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from ui_clone.fast.repeat_stream import select_frame


def frames(*times: int) -> list[dict[str, Any]]:
    return [
        dict(index=i, metadata=dict(timestamp=(1000 + t) / 1000), ssim=1 - i / 100)
        for i, t in enumerate(times, 1)
    ]


def samples() -> list[dict[str, Any]]:
    return [dict(ms=t, value=0 if t < 100 else 1, state="one") for t in range(0, 221, 20)]


def select(
    rows: list[dict[str, Any]] | None = None,
    observations: list[dict[str, Any]] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    return select_frame(
        frames(110, 130, 150) if rows is None else rows,
        epoch_ms=1000,
        samples=samples() if observations is None else observations,
        duration_ms=200,
        **kwargs,
    )


def test_time_selects_nearest_without_similarity() -> None:
    result = select(target_ms=130)
    assert result["index"] == 2 and result["issues"] == []
    assert result["window"] == [120, 140]


def test_time_tie_chooses_earlier() -> None:
    assert select(frames(100, 140), target_ms=120)["index"] == 1


def test_bad_nearest_does_not_select_good_later() -> None:
    observed = samples()
    observed[5]["state"] = "changing"
    result = select(frames(100, 120), observations=observed, target_ms=100)
    assert result["index"] == 1 and result["issues"]


def test_time_far_frame_stays_visible() -> None:
    result = select(frames(190), target_ms=100)
    assert result["index"] == 1 and result["issues"]


def test_phase_chooses_first_after_crossing() -> None:
    result = select(phase=dict(direction="up", value=1, tolerance=0))
    assert result["index"] == 1 and result["issues"] == []
    assert result["values"] == [1, 1]


def test_phase_requires_bracket_corroboration() -> None:
    result = select(frames(100), phase=dict(direction="up", value=1, tolerance=0))
    assert result["index"] == 1 and "Phase" in " ".join(result["issues"])


def test_downward_phase() -> None:
    observed = samples()
    for row in observed:
        row["value"] = 1 - row["value"]
    assert (
        select(observations=observed, phase=dict(direction="down", value=0, tolerance=0))["issues"]
        == []
    )


def test_phase_oscillation_invalidates_first_choice() -> None:
    observed = samples()
    observed[6]["value"] = 0
    result = select(
        frames(130, 170), observations=observed, phase=dict(direction="up", value=1, tolerance=0)
    )
    assert result["index"] == 1 and result["issues"]


def test_no_second_cycle_can_replace_missing_first_phase() -> None:
    observed = samples()
    for row in observed:
        row["value"] = 1
    assert (
        "Missing first"
        in select(observations=observed, phase=dict(direction="up", value=1, tolerance=0))[
            "issues"
        ][0]
    )


@pytest.mark.parametrize(
    "change",
    [
        "timestamp missing",
        "duplicate timestamp",
        "regress timestamp",
        "index missing",
        "duplicate index",
        "index gap",
        "nan",
        "bool index",
    ],
)
def test_bad_frame_metadata(change: str) -> None:
    rows = frames(100, 120)
    if change == "timestamp missing":
        del rows[0]["metadata"]["timestamp"]
    elif change == "duplicate timestamp":
        rows[1]["metadata"] = deepcopy(rows[0]["metadata"])
    elif change == "regress timestamp":
        rows.reverse()
    elif change == "index missing":
        del rows[0]["index"]
    elif change == "duplicate index":
        rows[1]["index"] = 1
    elif change == "index gap":
        rows[1]["index"] = 3
    elif change == "bool index":
        rows[0]["index"] = True
    else:
        rows[0]["metadata"]["timestamp"] = float("nan")
    assert select(rows, target_ms=100)["issues"]


@pytest.mark.parametrize("change", ["gap", "regress", "state", "missing zero", "nan"])
def test_bad_observation_support(change: str) -> None:
    observed = samples()
    if change == "gap":
        observed = [observed[0], observed[3], observed[8], observed[-1]]
    elif change == "regress":
        observed[6]["ms"] = 90
    elif change == "state":
        observed[7]["state"] = "two"
    elif change == "missing zero":
        observed.pop(0)
    else:
        observed[5]["value"] = float("nan")
    assert select(observations=observed, target_ms=130)["issues"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        dict(target_ms=100, phase={}),
        dict(target_ms=True),
        dict(target_ms=201),
        dict(phase=dict(direction="side", value=1, tolerance=0)),
        dict(phase=dict(direction="up", value=1, tolerance=-1)),
    ],
)
def test_invalid_modes(kwargs: dict[str, Any]) -> None:
    assert select(**kwargs)["issues"]


def test_missing_frames_and_missing_bracket() -> None:
    assert select([], target_ms=100)["issues"]
    assert select(frames(0), target_ms=0)["issues"]
    assert select(frames(300), target_ms=100)["issues"]


def test_phase_cannot_wait_beyond_duration() -> None:
    assert select(frames(210), phase=dict(direction="up", value=1, tolerance=0))["issues"]
