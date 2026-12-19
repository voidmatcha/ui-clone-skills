"""Scroll history is endpoint evidence. It never certifies the trajectory."""

from __future__ import annotations

from typing import Any

import pytest

from ui_clone.fast.scroll_history import compare

Record = dict[str, Any]


def _step(y: int, ref: float = 1, impl: float = 1, repeat: float | None = None) -> Record:
    visits = {}
    for side, node, value in [
        ("ref", 2, ref),
        ("impl", 13, impl),
        ("repeat", 44, ref if repeat is None else repeat),
    ]:
        visits[side] = dict(
            scrollY=y,
            endpointStable=True,
            targets=[
                dict(
                    selector=".art",
                    index=0,
                    passive=True,
                    tag="div",
                    textHash="",
                    nodeId=node,
                    box=[4, 310 - y, 100, 50],
                    opacity=value,
                    attributes={},
                )
            ],
        )
    return dict(position=y, status="observed", visits=visits, endpoint={"referenceStable": True})


def _target(p: Record, side: str = "impl") -> Record:
    item: Record = p["visits"][side]["targets"][0]
    return item


def _events(h: Record, kind: str) -> list[Record]:
    return [event for event in h["events"] if event["kind"] == kind]


def test_small_opacity_change_persists_on_return_and_preserves_the_wrong_start() -> None:
    rows = [_step(100, 1, 0.9), _step(116, 0.9, 0.9), _step(100, 0.9, 0.9)]
    result = compare(rows, [])
    assert result["status"] == "observed"
    assert result["returnPairs"] == [[0, 2]]
    assert [s["leg"] for s in result["steps"]] == ["start", "down", "up"]
    (edge,) = _events(result, "opacity-change")
    assert edge["positionsPx"] == [100, 116] and edge["status"] == "different"
    (history,) = _events(result, "return-state")
    assert history["status"] == "different" and history["passive"]
    assert history["values"] == dict(ref=[1, 0.9], impl=[0.9, 0.9], repeat=[1, 0.9])
    assert result["diagnosticOnly"] and result["acceptanceEligible"] is False
    _target(rows[0])["opacity"] = 1
    assert {e["status"] for e in compare(rows, [])["events"]} == {"same"}


def test_vertical_displacement_is_independent_of_a_constant_fractional_offset() -> None:
    a, b = _step(220), _step(260)
    for p in (a, b):
        _target(p)["box"][1] += 1 / 64
    (e,) = compare([a, b], [])["events"]
    assert e["status"] == "same" and e["deltaY"] == {"ref": -40, "impl": -40}
    _target(b)["box"][1] += 40
    (e,) = compare([a, b], [])["events"]
    assert e["status"] == "different" and e["deltaY"] == {"ref": -40, "impl": 0}


@pytest.mark.parametrize("mode", ["node", "tag", "text", "absent-id", "bad-id"])
def test_an_ordinal_is_not_a_document_identity(mode: str) -> None:
    a, b = _step(100), _step(116, 0.9, 0.9)
    row = _target(b)
    if mode == "node":
        row["nodeId"] = 14
    elif mode == "tag":
        row["tag"] = "span"
    elif mode == "text":
        row["textHash"] = "other"
    elif mode == "absent-id":
        del row["nodeId"]
    else:
        row["nodeId"] = True
    history = compare([a, b], [])
    assert history["status"] == "partial"
    (event,) = history["events"]
    assert event["status"] == "unresolved" and event["values"] == {}


@pytest.mark.parametrize("mode", ["hidden", "scroll-offset", "unstable", "duplicate"])
def test_intermediate_gap_is_explicit_and_never_an_inferred_trigger(mode: str) -> None:
    rows = [_step(100), _step(108), _step(116, 0.9, 1), _step(100, 0.9, 1)]
    mid = rows[1]
    if mode == "hidden":
        mid["status"] = "incomplete"
    elif mode == "scroll-offset":
        mid["visits"]["ref"]["scrollY"] -= 1
    elif mode == "unstable":
        mid["visits"]["repeat"]["endpointStable"] = False
    else:
        mid["visits"]["impl"]["targets"] *= 2
    result = compare(rows, [])
    assert result["status"] == "partial"
    assert not _events(result, "opacity-change")
    (event,) = _events(result, "return-state")
    assert event["gaps"] == [1] and event["positionsPx"] == [100, 100]
    assert event["status"] == "different"


def test_revisit_uncertainty_is_property_specific_and_separate_from_frame_noise() -> None:
    a, b = _step(100), _step(110, 0.9, 0.9, 0.7)
    b["endpoint"]["referenceStable"] = False
    history = compare([a, b], [])
    assert history["steps"][1]["referenceStable"] is False
    assert _events(history, "opacity-change")[0]["status"] == "reference-varied"
    assert _events(history, "scroll-motion")[0]["status"] == "same"
    _target(b, "repeat")["box"][1] += 1 / 64
    (motion,) = _events(compare([a, b], []), "scroll-motion")
    assert motion["status"] == "reference-varied" and "deltaY" not in motion


def test_return_comparison_tracks_semantic_state_and_full_box() -> None:
    a, b, c = _step(100), _step(80), _step(100)
    for side in ["ref", "repeat"]:
        _target(c, side)["attributes"]["aria-expanded"] = "true"
        _target(c, side)["box"][2] += 12
    events = _events(compare([a, b, c], []), "return-state")
    assert {e["property"] for e in events} == {"width", "aria-expanded"}
    assert all(e["status"] == "different" for e in events)


def test_do_not_reinterpret_consecutive_holds_as_reversals() -> None:
    result = compare([_step(n) for n in [110, 110, 100, 90, 100, 110, 100]], [])
    assert result["returnPairs"] == [[2, 4], [1, 5], [4, 6]]
    assert result["steps"][1]["leg"] == "hold"
    assert compare([_step(1), _step(1)], [])["status"] == "insufficient"


def test_failed_capture_contract_blocks_all_history_events() -> None:
    result = compare([_step(100), _step(108, 0.9, 1)], ["QA changed"])
    assert result["issues"] == ["QA changed"]
    assert not result["events"] and result["status"] == "partial"
