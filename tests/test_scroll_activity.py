"""Distinguish sampled motion differences from matching endpoint pixels."""

from __future__ import annotations

from typing import Any

import pytest

from ui_clone.fast import scroll_activity


def _visit(key: int) -> dict[str, Any]:
    return {
        "targets": [
            {
                "selector": ".art",
                "index": 2,
                "tag": "span",
                "textHash": "title",
                "animationIds": [key],
            }
        ],
        "maxGapMs": 19,
        "scrollY": 350,
        "animations": [
            {
                "id": key,
                "name": "opacity",
                "durationMs": 220,
                "delayMs": 55,
                "finite": True,
                "timingStable": True,
                "timing": dict(
                    easing="linear",
                    direction="normal",
                    fill="both",
                    endDelayMs=0,
                    playbackRate=1,
                    iterations=1,
                    iterationStart=0,
                    segments=[[0, "linear"], [1, "linear"]],
                ),
            }
        ],
    }


def _point() -> dict[str, Any]:
    return dict(
        status="observed",
        position=350,
        visits=dict(ref=_visit(1), impl=_visit(2), repeat=_visit(3)),
    )


def test_animation_ids_are_visit_local_and_effect_multiplicity_matters() -> None:
    point = _point()
    assert not scroll_activity.compare(point)
    impl = point["visits"]["impl"]
    impl["animations"].append(dict(impl["animations"][0], id=4))
    impl["targets"][0]["animationIds"].append(4)
    assert scroll_activity.compare(point) == [
        dict(
            selector=".art",
            index=2,
            status="different",
            countDifferences=[
                dict(name="opacity", status="more", counts={"ref": 1, "impl": 2, "repeat": 1})
            ],
        )
    ]
    point["status"] = "incomplete"
    assert not scroll_activity.compare(point)


@pytest.mark.parametrize("field,value", [("name", "scale"), ("durationMs", 150), ("delayMs", 0)])
def test_reference_variation_takes_priority_over_an_implementation_difference(
    field: str,
    value: Any,
) -> None:
    point = _point()
    visits = point["visits"]
    visits["impl"]["targets"][0]["animationIds"] = []
    assert scroll_activity.compare(point)[0]["status"] == "different"
    visits["repeat"]["animations"][0][field] = value
    assert scroll_activity.compare(point)[0]["status"] == "reference-varied"


@pytest.mark.parametrize(
    "defect",
    [
        "missing",
        "duplicate",
        "large-gap",
        "wrong-offset",
        "identity",
        "infinite",
        "truncated",
        "duration",
    ],
)
def test_unusable_evidence_never_yields_an_animation_match(defect: str) -> None:
    point = _point()
    visit = point["visits"]["ref"]
    if defect == "missing":
        visit["animations"] = []
    if defect == "duplicate":
        visit["animations"] *= 2
    if defect == "large-gap":
        visit["maxGapMs"] = 100.01
    if defect == "wrong-offset":
        visit["scrollY"] += 1
    if defect == "identity":
        visit["targets"][0]["textHash"] = "other"
    if defect == "infinite":
        visit["animations"][0]["finite"] = False
    if defect == "truncated":
        visit["animations"][0]["name"] = "x" * 128
    if defect == "duration":
        visit["animations"][0]["durationMs"] = float("nan")
    assert scroll_activity.compare(point)[0]["status"] == "unresolved"


def test_explain_each_blocker_without_inventing_occlusion_or_a_cause() -> None:
    base = dict(
        stable=False, pending=[], opacity=1, passive=False, hit=False, selector=".label", index=0
    )
    failed = dict(
        issue="timeout",
        targets=[
            base,
            dict(base, selector=".art", passive=True, opacity=0),
            dict(base, selector=".loop", passive=True, pending=[2]),
            dict(base, selector=".wait", hit=True),
            dict(base, selector=".ready", hit=True, stable=True),
        ],
    )
    assert [r["reasons"] for r in scroll_activity.blockers({"ref": failed})] == [
        ["no sampled hit on required target"],
        ["zero combined opacity"],
        ["animation still active or pending"],
        ["quiet window unconfirmed"],
    ]


@pytest.mark.parametrize(
    "field,change",
    [
        ("easing", "ease"),
        ("segments", [[0, "ease-in"], [1, "linear"]]),
        ("iterations", 2),
        ("direction", "reverse"),
        ("playbackRate", 1.5),
        ("endDelayMs", -10),
    ],
)
def test_timing_differences_at_equal_duration(field: str, change: Any) -> None:
    point = _point()
    point["visits"]["impl"]["animations"][0]["timing"][field] = change
    assert scroll_activity.compare(point)[0]["status"] == "different"


@pytest.mark.parametrize(
    "case",
    ["mutated", "inverted", "no-timing", "text", "gap", "nan-gap", "bool-y", "segments", "rate"],
)
def test_unreliable_timing_or_identity_stays_unresolved(case: str) -> None:
    point = _point()
    visit = point["visits"]["ref"]
    item = visit["animations"][0]
    if case == "mutated":
        item["timingStable"] = False
    if case == "inverted":
        item["timing"]["segments"] = [[1, "linear"], [0, "linear"]]
    if case == "no-timing":
        item.pop("timing")
    if case == "text":
        visit["targets"][0]["textHash"] = []
    if case == "gap":
        visit["maxGapMs"] = "4ms"
    if case == "nan-gap":
        visit["maxGapMs"] = float("nan")
    if case == "bool-y":
        visit["scrollY"] = True
    if case == "segments":
        item["timing"]["segments"] = [[0.5, "linear"]] * 33
    if case == "rate":
        item["timing"]["playbackRate"] = float("inf")
    assert scroll_activity.compare(point)[0]["status"] == "unresolved"


@pytest.mark.parametrize(
    "ranges,status",
    [
        ([(0, 19), (290, 307), (0, 15)], "later"),
        ([(150, 171), (45, 64), (160, 174)], "earlier"),
        ([(52, 60), (150, 162), (74, 88)], "reference-varied"),
        ([(42, 60), (60, 68), (50, 62)], None),
        ([(0, 12), (120, 340), (0, 19)], None),
        ([(0, 12), (180, 160), (0, 19)], None),
    ],
)
def test_first_sighting_uses_separate_bounded_observation_windows(
    ranges: list[tuple[int, int]], status: str | None
) -> None:
    point = _point()
    for obs, (start, end) in zip(point["visits"].values(), ranges, strict=True):
        obs["animations"][0].update(previousSampleMs=start, firstObservedMs=end)
    findings = scroll_activity.compare(point)
    if status:
        assert findings[0]["status"] == "first-observation"
        assert findings[0]["effects"][0]["status"] == status
    else:
        assert not findings
    for obs in point["visits"].values():
        obs["animations"].append(dict(obs["animations"][0], id=5))
        obs["targets"][0]["animationIds"].append(5)
    assert not scroll_activity.compare(point)


def test_variable_stagger_does_not_hide_an_absent_effect() -> None:
    from ui_clone.fast import scroll_settle_report

    point = _point()
    visits = point["visits"]
    visits["impl"]["targets"][0]["animationIds"] = []
    visits["repeat"]["animations"][0]["delayMs"] += 7.2
    findings = scroll_activity.compare(point)
    assert findings[0]["status"] == "reference-varied"
    assert findings[0]["countDifferences"] == [
        dict(name="opacity", status="fewer", counts={"ref": 1, "impl": 0, "repeat": 1})
    ]
    text = scroll_settle_report.render(
        {"points": [dict(point, animationDifferences=findings, visits={}, fixed={}, endpoint={})]}
    )
    assert "opacity sampled count fewer (original 1, clone 0, revisit 1)" in text
    assert "effect declarations reference-varied" in text
    visits["repeat"]["animations"][0]["timingStable"] = False
    invalid = scroll_activity.compare(point)[0]
    assert invalid["status"] == "unresolved"
    assert invalid["countDifferences"] == findings[0]["countDifferences"]
    visits["repeat"]["targets"][0]["animationIds"] = []
    varied = scroll_activity.compare(point)[0]
    assert varied["countDifferences"][0]["status"] == "reference-varied"
    visits["repeat"]["targets"][0]["animationIds"] = [998]
    assert "countDifferences" not in scroll_activity.compare(point)[0]


def _frames() -> dict[str, Any]:
    point = _point()
    point["status"] = "incomplete"
    for side, visit in point["visits"].items():
        visit["issue"] = "target disappeared"
        visit["earlyFrames"] = [
            dict(ms=t, scrollY=350, counts=[1, int(i == 0 and side != "impl")])
            for i, t in enumerate((12, 29, 45))
        ]
    return point


def test_early_counts_are_separate_from_endpoint_and_reference_variation() -> None:
    point = _frames()
    result = scroll_activity.early_presence(point, ["main", ".tip"])
    assert result == dict(
        status="sampled",
        differences=[
            dict(
                selector=".tip",
                status="different",
                counts={"ref": [1, 0, 0], "impl": [0, 0, 0], "repeat": [1, 0, 0]},
            )
        ],
    )
    assert point["status"] == "incomplete"
    point["visits"]["repeat"]["earlyFrames"][0]["counts"][1] = 0
    assert (
        scroll_activity.early_presence(point, ["main", ".tip"])["differences"][0]["status"]
        == "reference-varied"
    )


@pytest.mark.parametrize(
    "case", ["absent", "truncated", "boolean", "gap", "time", "y", "count", "document"]
)
def test_unusable_early_frames_are_not_zero_counts(case: str) -> None:
    point = _frames()
    v = point["visits"]["impl"]
    rows = v["earlyFrames"]
    if case == "absent":
        v.pop("earlyFrames")
    if case == "truncated":
        rows.pop()
    if case == "boolean":
        rows[0]["counts"] = [False, 0]
    if case == "gap":
        rows[2]["ms"] = 143
    if case == "time":
        rows[0]["ms"] = 29
    if case == "y":
        rows[0]["scrollY"] = 339
    if case == "count":
        rows[0]["counts"] = [1, 48]
    if case == "document":
        v["issue"] = "page changed"
    assert scroll_activity.early_presence(point, ["main", ".tip"]) == dict(
        status="unresolved", differences=[]
    )


@pytest.mark.parametrize(
    "times,status",
    [
        ((80, 212, 90), "later"),
        ((225, 95, 220), "earlier"),
        ((80, 211, 120), "reference-varied"),
        ((80, 109, 90), None),
        ((80, 99, 95), None),
        ((80, -1, 90), None),
        ((80, float("nan"), 90), None),
        ((80, True, 90), None),
        ((80, 15001, 90), None),
    ],
)
def test_box_first_observation_does_not_require_css_motion(
    times: tuple[float, float, float], status: str | None
) -> None:
    point = _point()
    for visit, end in zip(point["visits"].values(), times, strict=True):
        visit["targets"][0].update(firstObservedMs=end, animationIds=[])
    assert not scroll_activity.compare(point)
    found = scroll_activity.box_arrivals(point)
    if status:
        assert found == [
            dict(
                selector=".art",
                index=2,
                status=status,
                windowsMs={
                    side: [t - 19, t] for side, t in zip(point["visits"], times, strict=True)
                },
            )
        ]
    else:
        assert not found


@pytest.mark.parametrize(
    "case", ["partial", "missing", "gap", "position", "identity", "absent", "overlap"]
)
def test_box_intervals_need_comparable_evidence(case: str) -> None:
    point = _point()
    for visit, end in zip(point["visits"].values(), (5, 80, 10), strict=True):
        visit["targets"][0]["firstObservedMs"] = end
    assert scroll_activity.box_arrivals(point)[0]["windowsMs"]["ref"] == [0, 5]
    impl = point["visits"]["impl"]
    if case == "partial":
        point["status"] = "incomplete"
    elif case == "missing":
        impl["targets"].clear()
    elif case == "gap":
        impl["maxGapMs"] = 101
    elif case == "position":
        impl["scrollY"] = 351
    elif case == "identity":
        impl["targets"][0]["textHash"] = "replaced"
    elif case == "absent":
        impl["targets"][0].pop("firstObservedMs")
    else:
        impl["maxGapMs"] = 70
    assert not scroll_activity.box_arrivals(point)
