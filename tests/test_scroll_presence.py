"""A sampled selector path is a diagnostic even when it is fully observed."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from ui_clone.fast import scroll_presence as presence
from ui_clone.fast import scroll_settle_report

PLAN = dict(viewport=dict(width=500, height=400), waitMs=400, timeoutMs=1200, selectors=["#card"])
SIDES = ("ref", "impl", "repeat")
Record = dict[str, Any]


def _shot(label: str, node: int) -> Record:
    count = 0 if label in ("absent", "selector-lost", "detached") else 1
    identity = dict(selector="#card", nodeId=node, tag="div", textHash="a" * 64)
    sample = dict(**identity, state=label, count=count, replaced=False, ambiguous=False)
    box = label in ("hit", "no-hit", "transparent")
    element = dict(**identity, hit=label == "hit", index=0, opacity=int(label != "transparent"))
    frame = dict(
        issue=None if box else "target disappeared",
        viewport=[500, 400],
        scrollY=0,
        selectorStates=[sample],
        elements=[element] if box else [],
        missing=[] if box else ["#card"],
        frames=20,
        ms=410,
        maxGapMs=22,
        lastFrameAgeMs=4,
    )
    return dict(before=frame, after=dict(deepcopy(frame), ms=470, frames=24))


def _shots(ref: str = "hit", impl: str = "hit", repeat: str = "hit") -> Record:
    # IDs deliberately differ between visits.
    return dict(ref=_shot(ref, 1), impl=_shot(impl, 4), repeat=_shot(repeat, 2))


@pytest.mark.parametrize("after", [500.01, 1100, 399, float("nan"), None, True])
def test_long_or_invalid_capture_cannot_confirm_a_fixed_match(after: object) -> None:
    shots = _shots()
    shots["impl"]["after"]["ms"] = after
    assert presence.compare(shots, PLAN, 0)[0]["status"] == "unresolved"
    assert presence.fixed_timing(shots, PLAN)["status"] != "within-window"


def test_setup_is_not_counted_as_time_after_the_scroll_command() -> None:
    shots = {side: _shot("hit", 1) for side in SIDES}
    for state in ("before", "after"):
        shots["ref"][state].update(dclStartMs=100, dclActionMs=120)
    # The first screenshot starts at probe +410, but only 390 ms after scroll.
    timing = presence.fixed_timing(shots, PLAN)
    assert timing["outside"] == ["ref"]
    assert timing["status"] == "outside-window"
    shots["ref"]["before"]["ms"] = 415
    assert presence.fixed_timing(shots, PLAN)["status"] == "within-window"
    shots["ref"]["after"]["dclActionMs"] = 110
    assert presence.fixed_timing(shots, PLAN)["missing"] == ["ref"]


def test_fixed_timing_keeps_the_revisit_and_the_inclusive_boundary() -> None:
    shots = _shots()
    shots["repeat"]["after"]["ms"] = 500
    assert presence.compare(shots, PLAN, 0)[0]["status"] == "same"
    assert presence.fixed_timing(shots, PLAN)["status"] == "within-window"
    shots["repeat"]["after"]["ms"] = 501
    timing = presence.fixed_timing(shots, PLAN)
    assert timing["status"] == "outside-window"
    assert timing["outside"] == ["repeat"]
    del shots["ref"]
    timing = presence.fixed_timing(shots, PLAN)
    assert timing["status"] == "unavailable"
    assert timing["missing"] == ["ref"]
    assert timing["outside"] == ["repeat"]


@pytest.mark.parametrize("late", SIDES)
def test_disjoint_command_brackets_cannot_confirm_identical_states(late: str) -> None:
    shots = _shots()
    shots[late]["before"]["ms"] = 490
    shots[late]["after"]["ms"] = 498
    timing = presence.fixed_timing(shots, PLAN)
    assert timing["status"] == "disjoint"
    assert timing["gapMs"] == 20 and timing["commonMs"] is None
    assert timing["outside"] == timing["missing"] == []
    row = presence.compare(shots, PLAN, 0)[0]
    assert row["status"] == "unresolved" and set(row["values"].values()) == {"hit"}


def test_overlap_uses_command_time_and_includes_touching_intervals() -> None:
    shots = _shots()
    shots["impl"]["before"]["ms"] = 480
    shots["impl"]["after"]["ms"] = 498
    for frame in shots["impl"].values():
        frame.update(dclStartMs=900, dclActionMs=910)
    result = presence.fixed_timing(shots, PLAN)
    assert result["commonMs"] == [470, 470] and result["gapMs"] == 0
    assert result["status"] == "within-window"


def test_playback_does_not_hide_a_stable_video_box_or_a_real_replacement() -> None:
    shots = _shots()
    for shot in shots.values():
        for time, frame in enumerate((shot["before"], shot["after"])):
            frame["elements"][0]["tag"] = "video"
            frame["selectorStates"][0].update(tag="video", media=dict(currentTime=time))
    assert presence.compare(shots, PLAN, 0)[0]["status"] == "same"
    shots["impl"]["after"]["selectorStates"][0]["replaced"] = True
    assert presence.compare(shots, PLAN, 0)[0]["status"] == "unresolved"


def test_identity_drift_distinguishes_revisit_and_implementation_without_promoting() -> None:
    shots = _shots()
    for frame in shots["impl"].values():
        for record in (frame["selectorStates"][0], frame["elements"][0]):
            record.update(tag="span", textHash="b" * 64)
    different = _row(shots)
    assert different["status"] == "unresolved"
    assert "Implementation tag differs" in different["reason"]
    assert "Implementation text differs" in different["reason"]
    for frame in shots["repeat"].values():
        for record in (frame["selectorStates"][0], frame["elements"][0]):
            record.update(textHash="c" * 64)
    varied = _row(shots)
    assert varied["status"] == "unresolved"
    assert "Implementation tag differs" in varied["reason"]
    assert "Reference text varied" in varied["reason"]
    assert "Implementation text differs" not in varied["reason"]
    html = scroll_settle_report.render(dict(points=_path(varied)))
    assert "Reference text varied" in html and "c" * 64 not in html


def _row(shots: Record) -> Record:
    return presence.compare(shots, PLAN, 0)[0]


@pytest.mark.parametrize(
    "value",
    [
        "display-none",
        "visibility-hidden",
        "zero-size",
        "offscreen",
        "transparent",
        "no-hit",
        "detached",
        "selector-lost",
    ],
)
def test_missing_endpoint_does_not_erase_a_departure(value: str) -> None:
    assert _row(_shots(value, value, value))["status"] == "same"
    assert _row(_shots(value, "hit", value))["status"] == "different"
    assert _row(_shots(value, value, "hit"))["status"] == "reference-varied"


@pytest.mark.parametrize(
    "key,bad",
    [
        ("issue", "target sampling failed"),
        ("issue", "page changed"),
        ("frames", 2),
        ("frames", True),
        ("ms", float("nan")),
        ("ms", 501),
        ("viewport", [600, 400]),
        ("scrollY", 1.1),
        ("scrollY", 1),
        ("scrollY", -1),
        ("maxGapMs", float("inf")),
        ("maxGapMs", 101),
        ("lastFrameAgeMs", 101),
        ("selectorStates", []),
        ("elements", []),
        ("missing", ["#card"]),
    ],
)
def test_unreliable_bracket_does_not_blame_clone(key: str, bad: Any) -> None:
    shots = _shots(impl="offscreen")
    shots["repeat"]["before"][key] = bad
    assert _row(shots)["status"] == "unresolved"


@pytest.mark.parametrize(
    "key,bad",
    [
        ("selector", ".other"),
        ("count", True),
        ("count", 0),
        ("count", 2),
        ("ambiguous", True),
        ("ambiguous", 0),
        ("replaced", True),
        ("nodeId", 0),
        ("textHash", "a"),
        ("state", "invisible"),
        ("state", "transparent"),
        ("state", "no-hit"),
    ],
)
def test_invalid_or_unidentified_target_blocks_comparison(key: str, bad: Any) -> None:
    shots = _shots(impl="detached")
    for frame in shots["ref"].values():
        frame["selectorStates"][0][key] = bad
    assert _row(shots)["status"] == "unresolved"


def test_missing_changed_and_ambiguous_states_do_not_equal_an_exit() -> None:
    assert _row({})["values"] == dict.fromkeys(SIDES, "unavailable")
    assert _row(_shots("absent", "absent", "absent"))["status"] == "unresolved"
    shots = _shots()
    shots["repeat"]["after"] = _shot("detached", 2)["after"]
    assert "during" in _row(shots)["reason"]
    shots = _shots("offscreen", "offscreen", "offscreen")
    for frame in shots["impl"].values():
        frame["selectorStates"][0]["textHash"] = "b" * 64
    assert _row(shots)["status"] == "unresolved"


def _path(middle: Record) -> list[Record]:
    return [
        dict(position=0, selectorStates=[_row(_shots())]),
        dict(position=300, selectorStates=[middle]),
        dict(position=0, selectorStates=[_row(_shots())]),
    ]


def test_return_preserves_wrong_middle_and_prioritizes_ref_repeat() -> None:
    rows = _path(_row(_shots("detached", "selector-lost", "detached")))
    evidence = presence.transitions(rows, [])
    assert evidence["counts"] == {"different": 3}
    assert evidence["diagnosticOnly"] and evidence["acceptanceEligible"] is False
    event = evidence["events"][-1]
    assert (event["kind"], event["start"], event["end"]) == ("return", 0, 2)
    assert event["values"]["ref"] == ["hit", "detached", "hit"]
    assert event["values"]["impl"] == ["hit", "selector-lost", "hit"]
    varied = _path(_row(_shots("display-none", "offscreen", "hit")))
    assert presence.transitions(varied, [])["counts"] == {"reference-varied": 3}


@pytest.mark.parametrize("mode", ["navigation", "replacement", "text-change", "missing"])
def test_return_never_bridges_missing_or_unrelated_nodes(mode: str) -> None:
    middle = _row({} if mode == "missing" else _shots())
    if mode == "replacement":
        middle["nodeIds"]["ref"] += 1
    if mode == "text-change":
        middle["textHash"] = ""
    rows = _path(middle)
    issues = ["ref visit failed"] if mode == "navigation" else []
    assert presence.transitions(rows, issues)["counts"] == {"unresolved": 3}
    if issues:
        assert all(p["selectorStates"][0]["status"] == "unresolved" for p in rows)


def test_offline_viewer_escapes_selector_and_never_renders_identity_hashes() -> None:
    points = _path(_row(_shots(impl="display-none")))
    for point in points:
        point["selectorStates"][0]["selector"] = "<script>evil()</script>"
    evidence = presence.transitions(points, [])
    html = scroll_settle_report.render(dict(points=points, stateTransitions=evidence))
    assert "Exits and returns" in html and "Clone differences (3)" in html
    assert 'href="#step-2"' in html and "display-none" in html
    assert "&lt;script&gt;" in html and "<script>" not in html and "a" * 64 not in html


def _series() -> Record:
    shots = _shots()
    for shot in shots.values():
        before = shot["before"]
        before["frameTargets"] = [
            dict(selector="#card", nodeId=before["selectorStates"][0]["nodeId"], changed=False)
        ]
        before["frameSamples"] = [
            dict(ms=ms, scrollY=0, boxes=["positive"]) for ms in range(20, 401, 20)
        ]
    return shots


def _grid(shots: Record) -> Record:
    return presence.time_grid(shots, [_row(shots)], 0, 400)


def test_time_grid_preserves_phase_and_uncertain_boundaries() -> None:
    shots = _series()
    assert _grid(shots)["counts"] == {"same": 7}
    for f in shots["impl"]["before"]["frameSamples"]:
        if 100 <= f["ms"] < 290:
            f["boxes"] = ["no-box"]
    grid = _grid(shots)
    assert grid["counts"] == {"same": 2, "different": 3, "unresolved": 2}
    # A tick on a change must not choose the better of its two neighbors.
    assert [(r["startMs"], r["endMs"], r["status"]) for r in grid["runs"]] == [
        (50, 50, "same"),
        (100, 100, "unresolved"),
        (150, 250, "different"),
        (300, 300, "unresolved"),
        (350, 350, "same"),
    ]
    shots["repeat"] = deepcopy(shots["impl"])
    assert _grid(shots)["counts"] == {"same": 2, "reference-varied": 3, "unresolved": 2}


@pytest.mark.parametrize("fault", ["short", "duplicate", "skew", "changed", "identity", "unknown"])
def test_bad_time_grid_never_changes_fixed_sample(fault: str) -> None:
    shots = _series()
    before = shots["ref"]["before"]
    samples = before["frameSamples"]
    if fault == "short":
        samples.pop()
    if fault == "duplicate":
        samples[2]["ms"] = samples[1]["ms"]
    if fault == "skew":
        samples[5]["ms"] = 250
    if fault == "changed":
        before["frameTargets"][0]["changed"] = True
    if fault == "identity":
        before["frameTargets"][0]["nodeId"] = 42
    if fault == "unknown":
        samples[3]["boxes"] = ["visible"]
    assert _grid(shots)["counts"] == {"unresolved": 7}
    assert _row(shots)["status"] == "same"


def test_position_mismatch_and_visit_failure_keep_grid_denominator() -> None:
    shots = _series()
    shots["impl"]["before"]["frameSamples"][2]["scrollY"] = 1
    grid = _grid(shots)
    assert grid["counts"] == {"same": 6, "unresolved": 1}
    points = [dict(position=0, selectorStates=[_row(shots)], timeGrid=grid)]
    presence.transitions(points, ["visit failed"])
    assert grid["counts"] == {"unresolved": 7}
    assert all(r["status"] == "unresolved" for r in grid["runs"])
