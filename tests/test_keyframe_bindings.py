"""CSS declarations and the computed animations connected to them."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.fast import qa_motion as qm
from ui_clone.fast.keyframes import compare_captures, values_equivalent


@pytest.mark.parametrize(
    ("ref", "impl"),
    [
        ("translateX(100px)", "translateY(100px)"),
        ("translateX(100px)", "translateX(100%)"),
        ("rotate(90deg)", "rotate(90rad)"),
        ("scale(.5)", "scale(5)"),
        ("scale(2) rotate(2deg)", "rotate(2deg) scale(2)"),
        ("translateX(var(--x2))", "translateX(var(--y2))"),
    ],
)
def test_tolerance_requires_matching_transform_structure(ref: str, impl: str) -> None:
    assert not qm.values_equivalent(ref, impl, "transform", 0.08)


def test_tolerance_handles_valid_css_numbers() -> None:
    assert qm.values_equivalent(
        "translate3d(+1e-1px, 0px, 0px)", "translate3d(.12px,0px,0px)", "transform", 0.08
    )
    assert qm.values_equivalent(".5", "0.51", "opacity", 0.08)


def test_duplicate_offsets_cascade_per_property_and_grouped_offsets_expand() -> None:
    ref = [
        {"stop": "from, 50%", "opacity": "0"},
        {"stop": "50%", "transform": "scale(1)"},
        {"stop": "0%", "opacity": ".2"},
    ]
    impl = [
        {"stop": "0%", "opacity": ".2"},
        {"stop": "50%", "transform": "scale(1)", "opacity": "0"},
    ]
    assert qm.keyframe_step_diffs(ref, impl) == []
    impl[1]["opacity"] = "1"
    assert qm.keyframe_step_diffs(ref, impl) == [
        {"stop": "50%", "prop": "opacity", "ref": "0", "impl": "1"}
    ]


def _capture(*delays: str) -> dict[str, Any]:
    timing = dict(
        duration="1s",
        easing="linear",
        iterations="1",
        direction="normal",
        fill="both",
        playState="running",
        timeline="auto",
        pseudo="",
    )
    return {
        "used": ["in"] if delays else [],
        "keyframes": {"in": [{"stop": "0%", "opacity": "0"}]},
        "bindings": {"in": [dict(timing, delay=delay) for delay in delays]} if delays else {},
    }


def _check(ref: Any, impl: Any) -> dict[str, Any]:
    qa = MagicMock()
    qa._eval_text.side_effect = [json.dumps(ref), json.dumps(impl)]
    qa._unwrap_eval_json.side_effect = json.loads
    return qm._run_keyframes_diff("ref", "impl", qa)


def test_reversed_stagger_and_disconnected_usage_are_reported() -> None:
    ref = _capture("0s", ".2s")
    assert _check(ref, ref)["pass"]
    for impl in (_capture(".2s", "0s"), _capture("0s"), _capture()):
        row = _check(ref, impl)
        assert not row["pass"]
        assert row["bindingDiffs"][0]["name"] == "in"
    assert _check(ref, _capture(".2s", "0s"))["bindingDiffs"][0]["prop"] == "delay"


def test_unresolved_or_broken_evidence_is_not_a_clean_scan() -> None:
    ref = _capture(".1s")
    for data in (
        {},
        dict(ref, bindings={}),
        dict(ref, keyframes={}),
        dict(ref, used="in"),
        dict(ref, keyframes={"in": [None]}),
        dict(ref, bindings={"in": [{}]}),
    ):
        assert not _check(data, data)["pass"]
    assert _check(_capture(), _capture())["pass"]


def test_ambiguous_generated_names_are_not_paired_by_order() -> None:
    def named(first: str, second: str) -> dict[str, Any]:
        row = _capture("0s")
        return {
            "used": [first, second],
            "bindings": {key: row["bindings"]["in"] for key in (first, second)},
            "keyframes": {key: row["keyframes"]["in"] for key in (first, second)},
        }

    row = _check(named("in1", "in2"), named("in3", "in4"))
    assert row["pass"] is False and not row["renamed"]


def test_renaming_does_not_hide_a_changed_delay() -> None:
    ref = _capture("0s")
    impl = _capture(".3s")
    impl["used"] = ["generated"]
    for key in ("bindings", "keyframes"):
        impl[key]["generated"] = impl[key].pop("in")
    row = _check(ref, impl)
    assert row["renamed"] == {"in": "generated"}
    assert not row["pass"]
    assert row["bindingDiffs"][0]["prop"] == "delay"


def test_unreadable_implementation_definition_preserves_coverage_uncertainty() -> None:
    ref = _capture("0s")
    partial = _check(ref, dict(ref, keyframes={}, unreadableSheets=2))
    assert partial["status"] == "unmeasurable"
    assert partial["unreadableSheets"] == {"ref": 0, "impl": 2}
    assert partial["unresolvedImpl"] == ["in"] and not partial["pass"]
    missing = _check(ref, dict(ref, keyframes={}, unreadableSheets=0))
    assert missing["status"] == "mismatch" and not missing["pass"]
    measured = _check(ref, dict(ref, unreadableSheets=1))
    assert measured["pass"] and measured["unreadableSheets"]["impl"] == 1


def test_scroll_timeline_without_range_evidence_stays_unmeasurable() -> None:
    ref = _capture("0s")
    ref["bindings"]["in"][0]["timeline"] = "scroll()"
    assert _check(ref, ref)["status"] == "unmeasurable"


@pytest.mark.parametrize(
    ("prop", "ref", "impl", "same"),
    [
        ("transform", "translate(var(--fx),70vh) rotate(-50deg)", "translate(var(--fx), 70vh) rotate(-50deg)", True),
        ("filter", "drop-shadow(0 0 var(--b) rgb(0,0,0))", "drop-shadow(0 0 var(--b) rgb(0 , 0, 0))", True),
        ("transform", "translate(var(--fx),70vh)", "translate(var(--fx), 71vh)", False),
        ("transform", "translate(var(--fx),70vh)", "translate(var(--fy), 70vh)", False),
        ("width", "calc(var(--a) - 1px)", "calc(var(--a) -1px)", False),
        ("content", '"a,b"', '"a, b"', False),
        ("content", r'"a\",b"', r'"a\", b"', False),
        ("background-image", "url(a,b.png)", "url(a, b.png)", False),
        ("--fx", "1px,2px", "1px, 2px", False),
        ("box-shadow", "rgba(207, 24, 48, 0.55) 0px 0px 0px 0px", "rgba(207, 24, 48, 0.55) 0px 0px", True),
        ("box-shadow", "red 1px 2px, blue 0px 3px 4px", "red 1px 2px 0px, blue 0px 3px 4px 0px", True),
        ("box-shadow", "red 0px 0px 0px 4px", "red 0px 0px", False),
        ("box-shadow", "red 0px 0px 5px 0px", "red 0px 0px", False),
        ("box-shadow", "red 0px 0px inset", "red 0px 0px", False),
        ("box-shadow", "red 0px 0px var(--b)", "red 0px 0px 0px var(--b)", False),
        ("--shadow", "red 0px 0px 0px", "red 0px 0px", False),
    ],
)
def test_only_an_equal_spelling_is_ignored(prop: str, ref: str, impl: str, same: bool) -> None:
    assert values_equivalent(ref, impl, prop, 0) is same
    assert values_equivalent(impl, ref, prop, 0) is same


def test_a_renamed_and_minified_rule_is_still_paired() -> None:
    def capture(name: str, value: str) -> dict:
        row = dict(duration="1s", delay="0s", easing="ease", iterations="1", direction="normal",
                   fill="both", playState="running", timeline="auto", pseudo="")
        return {"keyframes": {name: [{"stop": "0%", "transform": value}]}, "used": [name], "bindings": {name: [row]}}

    result = compare_captures(capture("in", "translate(var(--fx), 70vh)"), capture("a1", "translate(var(--fx),70vh)"))
    assert result["pass"] and result["renamed"] == {"in": "a1"}
    assert not compare_captures(capture("in", "translate(var(--fx), 70vh)"), capture("a1", "translate(var(--fx),7vh)"))["pass"]
