"""Exact reveal correspondence requires complete inventories and observed state."""

from copy import deepcopy
from typing import Any

import pytest

from ui_clone.fast.qa_reveal_match import match_reveal_by_text


def candidate(idx: int, x: float, y: float, **extra: Any) -> dict[str, Any]:
    return {"idx": idx, "text": "Fearless", "tag": "p", "sectionKey": "",
            "x": x, "y": y, "w": 71, "h": 5, "opacity": 0, "transform": "none", **extra}


def evidence(ref: list[dict[str, Any]], impl: list[dict[str, Any]]) -> dict[str, Any]:
    return {side: {"inventoryComplete": True, "candidateCount": len(rows),
                   "coordinateSpace": "document-css-px", "viewportWidth": 1440,
                   "viewportHeight": 900, "scrollX": 0, "scrollY": 0,
                   "observedState": {"copyTravel": 0, "maskProgress": 0, "blockTravel": 0}}
            for side, rows in (("ref", ref), ("impl", impl))}


def pair() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return ([candidate(1, 607, 2563), candidate(2, 762, 2541)],
            [candidate(20, 762, 2541), candidate(10, 607, 2563)])


def test_exact_reciprocal_geometry_resolves_repeated_labels_without_order() -> None:
    ref, impl = pair()
    assert match_reveal_by_text(ref, impl) == {}
    assert match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl)) == {1: 10, 2: 20}


@pytest.mark.parametrize("side", ["ref", "impl"])
@pytest.mark.parametrize("field,value", [
    ("inventoryComplete", False), ("inventoryComplete", 1), ("candidateCount", 1),
    ("coordinateSpace", "viewport"), ("viewportWidth", 1200), ("viewportHeight", 0),
    ("scrollY", 1), ("scrollX", float("nan")), ("viewportWidth", True),
    ("observedState", {}), ("observedState", "same-state"),
    ("observedState", {"copyTravel": 1, "maskProgress": 0, "blockTravel": 0}),
    ("observedState", {"copyTravel": float("inf")}),
])
def test_unproven_or_different_capture_keeps_ties_unresolved(side: str, field: str, value: Any) -> None:
    ref, impl = pair()
    proof = evidence(ref, impl)
    proof[side][field] = value
    assert match_reveal_by_text(ref, impl, geometry_evidence=proof) == {}


@pytest.mark.parametrize("side", ["ref", "impl"])
def test_coincident_duplicates_remain_ambiguous(side: str) -> None:
    ref, impl = pair()
    rows = ref if side == "ref" else impl
    rows.append({**rows[0], "idx": 99})
    matches = match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl))
    assert matches == ({2: 20} if side == "ref" else {1: 10})


@pytest.mark.parametrize("field", ["x", "y", "w", "h"])
@pytest.mark.parametrize("invalid", [None, "607", True, float("nan"), float("inf"), -float("inf")])
def test_invalid_numeric_geometry_does_not_authorize_a_tie_break(field: str, invalid: Any) -> None:
    ref, impl = pair()
    for row in ref + impl:
        row[field] = invalid
    assert match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl)) == {}


def test_nested_wrappers_with_same_text_and_size_use_exact_position() -> None:
    ref = [candidate(1, 607, 254, tag="div", w=226, h=392),
           candidate(2, 607, 2528, tag="div", w=226, h=392)]
    impl = [{**ref[1], "idx": 20}, {**ref[0], "idx": 10}]
    assert match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl)) == {1: 10, 2: 20}


def test_nearby_geometry_is_not_an_exact_identity() -> None:
    ref, impl = pair()
    for row in impl:
        row["y"] += 0.01
    assert match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl)) == {}


def test_geometry_cannot_override_semantic_incompatibility() -> None:
    ref, impl = pair()
    for row in ref:
        row["sectionKey"] = "first"
    for row in impl:
        row["sectionKey"] = "second"
    assert match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl)) == {}


def test_geometry_does_not_reassign_an_implementation_node() -> None:
    ref, impl = pair()
    ref.append({**ref[0], "idx": 3, "x": 999, "w": 72})
    matches = match_reveal_by_text(ref, impl, geometry_evidence=evidence(ref, impl))
    assert len(matches.values()) == len(set(matches.values()))


def test_existing_unique_match_does_not_require_geometry_evidence() -> None:
    ref = [candidate(1, 0, 0)]
    impl = [candidate(2, 100, 100)]
    assert match_reveal_by_text(ref, impl) == {1: 2}


def test_missing_receipt_never_infers_alignment_from_equal_candidate_positions() -> None:
    ref, impl = pair()
    proof = deepcopy(evidence(ref, impl))
    del proof["impl"]
    assert match_reveal_by_text(ref, impl, geometry_evidence=proof) == {}


def test_a_wrapper_and_its_only_child_pair_by_depth_under_another_root() -> None:
    def nested(first: int, root: str, *depths: str) -> list[dict[str, Any]]:
        return [candidate(first + n, 1380, 350, tag="div", signature=f"{root}>div:nth-of-type(2){depth}")
                for n, depth in enumerate(depths)]

    child = ">div:nth-of-type(1)"
    ref = nested(1, "html>body>main", "", child)
    assert match_reveal_by_text(ref, nested(10, "html>body>div>main", "", child)) == {1: 10, 2: 11}
    # Fewer copies, or copies beside each other, say nothing about which is which.
    assert match_reveal_by_text(ref, nested(10, "html>body>div>main", "", child, child * 2)) == {}
    assert match_reveal_by_text(ref, nested(10, "html>body>div>main", ">p:nth-of-type(1)", ">p:nth-of-type(2)")) == {}
