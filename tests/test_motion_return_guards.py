"""Complete excursions retain interior failures and independent selector histories."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from ui_clone.fast import scroll_presence as presence

Record = dict[str, Any]
SELECTORS = ["#panel", "#caption"]
PLAN = dict(viewport=dict(width=500, height=400), waitMs=400, timeoutMs=1200, selectors=SELECTORS)
SIDES = ("ref", "impl", "repeat")


def _shot(side: str, states: tuple[str, str], y: int) -> Record:
    offset = {"ref": 10, "impl": 20, "repeat": 30}[side]
    frame: Record = dict(
        issue=None,
        viewport=[500, 400],
        scrollY=y,
        selectorStates=[],
        elements=[],
        missing=[],
        frames=20,
        ms=410,
        maxGapMs=22,
        lastFrameAgeMs=4,
    )
    for index, (selector, state) in enumerate(zip(SELECTORS, states, strict=True)):
        identity = dict(
            selector=selector, nodeId=offset + index, tag="div", textHash=str(index + 1) * 64
        )
        frame["selectorStates"].append(
            dict(**identity, state=state, count=1, replaced=False, ambiguous=False)
        )
        if state == "hit":
            frame["elements"].append(dict(**identity, index=0, hit=True, opacity=1))
        else:
            frame["missing"].append(selector)
    return dict(before=frame, after=dict(deepcopy(frame), ms=470, frames=24))


def _point(
    y: int,
    states: tuple[str, str] = ("hit", "hit"),
    changed: dict[str, tuple[str, str]] | None = None,
) -> Record:
    shots = {side: _shot(side, (changed or {}).get(side, states), y) for side in SIDES}
    return dict(position=y, selectorStates=presence.compare(shots, PLAN, y))


def _root_return(points: list[Record], start: int, end: int, selector: str) -> Record:
    events = presence.transitions(points, [])["events"]
    return next(
        e
        for e in events
        if (e["kind"], e["start"], e["end"], e["selector"]) == ("return", start, end, selector)
    )


def test_second_clean_excursion_does_not_erase_a_bad_reverse_pass() -> None:
    points = [
        _point(y, ("display-none", "hit") if i in (1, 3, 5, 7) else ("hit", "hit"))
        for i, y in enumerate([0, 300, 600, 300, 0, 300, 600, 300, 0])
    ]
    clean = deepcopy(points)
    assert _root_return(clean, 0, 4, "#panel")["status"] == "same"
    assert _root_return(clean, 4, 8, "#panel")["status"] == "same"
    points[3] = _point(300, ("display-none", "hit"), {"impl": ("hit", "hit")})
    assert all(r["status"] == "same" for i in (0, 4, 8) for r in points[i]["selectorStates"])
    first = _root_return(points, 0, 4, "#panel")
    assert first["status"] == "different"
    assert first["values"]["ref"] == ["hit", "display-none", "hit", "display-none", "hit"]
    assert first["values"]["impl"] == ["hit", "display-none", "hit", "hit", "hit"]
    assert _root_return(points, 0, 4, "#caption")["status"] == "same"
    assert _root_return(points, 4, 8, "#panel")["status"] == "same"


@pytest.mark.parametrize("interior", ["missing-repeat", "reference-varied"])
def test_matching_endpoints_cannot_resolve_an_unreliable_inner_return(interior: str) -> None:
    points = [_point(y) for y in [0, 300, 600, 300, 0]]
    assert _root_return(deepcopy(points), 0, 4, "#panel")["status"] == "same"
    shots = {side: _shot(side, ("hit", "hit"), 300) for side in SIDES}
    shots["impl"] = _shot("impl", ("display-none", "hit"), 300)
    if interior == "missing-repeat":
        del shots["repeat"]
        expected = "unresolved"
    else:
        shots["repeat"] = _shot("repeat", ("display-none", "hit"), 300)
        expected = "reference-varied"
    points[3]["selectorStates"] = presence.compare(shots, PLAN, 300)
    assert all(
        row["status"] == "same"
        for point in (points[0], points[-1])
        for row in point["selectorStates"]
    )
    event = _root_return(points, 0, 4, "#panel")
    assert event["status"] == expected
    if interior == "reference-varied":
        assert _root_return(points, 0, 4, "#caption")["status"] == "same"


def test_two_interleaved_transients_remain_separate_despite_perfect_endpoints() -> None:
    shots = {side: _shot(side, ("hit", "hit"), 0) for side in SIDES}
    for side, shot in shots.items():
        before = shot["before"]
        before["frameTargets"] = [
            dict(selector=s, nodeId=before["selectorStates"][i]["nodeId"], changed=False)
            for i, s in enumerate(SELECTORS)
        ]
        before["frameSamples"] = [
            dict(
                ms=ms,
                scrollY=0,
                boxes=[
                    "no-box" if 100 <= ms <= 200 else "positive",
                    "transparent" if 240 <= ms <= 320 else "positive",
                ],
            )
            for ms in range(20, 401, 20)
        ]
    rows = presence.compare(shots, PLAN, 0)
    assert [row["status"] for row in rows] == ["same", "same"]
    clean = presence.time_grid(shots, rows, 0, 400)
    assert clean["counts"].get("different", 0) == 0
    for sample in shots["impl"]["before"]["frameSamples"]:
        sample["boxes"][0] = "positive"
    changed = presence.time_grid(shots, rows, 0, 400)
    assert changed["counts"]["different"] == 2
    assert sum(changed["counts"].values()) == 14
    assert [
        (run["startMs"], run["endMs"]) for run in changed["runs"] if run["status"] == "different"
    ] == [(150, 200)]
    caption_before = [run for run in clean["runs"] if run["selector"] == "#caption"]
    caption_after = [run for run in changed["runs"] if run["selector"] == "#caption"]
    assert caption_after == caption_before
    assert changed["diagnosticOnly"] and changed["acceptanceEligible"] is False
