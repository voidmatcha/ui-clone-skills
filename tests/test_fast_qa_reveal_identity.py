"""Regression tests for two-pass reveal failure confirmation."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.fast import qa_motion as qm
from ui_clone.fast import qa_reveal, qa_reveal_match


def _failure(candidate_id: str, category: str) -> dict[str, str]:
    reasons = {
        "static-at-load": "impl shows the element statically at load; ref starts hidden and reveals on scroll",
        "never-reveals": "impl never reveals the element after scrolling it into view",
    }
    return {
        "text": "shared truncated copy",
        "reason": reasons[category],
        "category": category,
        "candidateId": candidate_id,
    }


def _pass_result(
    failures: list[dict[str, str]], outcomes: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    return {
        "checked": 2, "matched": 2, "failures": failures, "note": None,
        "outcomes": outcomes if outcomes is not None else [dict(f, status="fail") for f in failures],
    }


def _run_two_passes(monkeypatch: Any, first_failure: dict[str, str], second_failure: dict[str, str]) -> dict[str, Any]:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        qa_reveal,
        "_reveal_trigger_pass",
        MagicMock(
            side_effect=[
                _pass_result([first_failure]),
                _pass_result([second_failure]),
            ]
        ),
    )
    qa = MagicMock()
    return qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)


@pytest.mark.parametrize("second_category", ["static-at-load", "never-reveals"])
def test_duplicate_text_different_nodes_do_not_confirm(monkeypatch: Any, second_category: str) -> None:
    first = _failure(
        "ref:text=shared truncated copy|path=html>body>div:nth-of-type(1)"
        "|impl:text=shared truncated copy|path=html>body>div:nth-of-type(1)",
        "static-at-load",
    )
    second = _failure(
        "ref:text=shared truncated copy|path=html>body>div:nth-of-type(1)>p:nth-of-type(1)"
        "|impl:text=shared truncated copy|path=html>body>div:nth-of-type(1)>p:nth-of-type(1)",
        second_category,
    )

    row = _run_two_passes(monkeypatch, first, second)

    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["failures"] == []
    assert "absent" in row["unresolved"][0]["reason"]


def test_same_node_with_different_failure_category_does_not_confirm(monkeypatch: Any) -> None:
    candidate_id = "ref:text=hero|path=html>body>h1:nth-of-type(1)|impl:text=hero|path=html>body>h1:nth-of-type(1)"

    row = _run_two_passes(
        monkeypatch,
        _failure(candidate_id, "static-at-load"),
        _failure(candidate_id, "never-reveals"),
    )

    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["failures"] == []
    assert "different category" in row["unresolved"][0]["reason"]


def test_same_node_with_same_failure_category_confirms(monkeypatch: Any) -> None:
    candidate_id = "ref:text=hero|path=html>body>h1:nth-of-type(1)|impl:text=hero|path=html>body>h1:nth-of-type(1)"
    failure = _failure(candidate_id, "static-at-load")

    row = _run_two_passes(monkeypatch, failure, dict(failure))

    assert row["pass"] is False
    assert row["failures"] == [failure]
    assert "failed on two independent passes" in row["detail"]


def test_candidate_identity_uses_text_occurrence_and_geometry_without_path() -> None:
    candidates = [
        {"idx": 2, "text": "same copy", "x": 10, "y": 100, "w": 400, "h": 80},
        {"idx": 3, "text": "same copy", "x": 10, "y": 100, "w": 400, "h": 40},
    ]

    wrapper = qa_reveal_match._candidate_identity(candidates[0], candidates)
    child = qa_reveal_match._candidate_identity(candidates[1], candidates)

    assert wrapper != child
    assert "occurrence=0" in wrapper
    assert "occurrence=1" in child


def _run_results(monkeypatch: Any, first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(qa_reveal, "_reveal_trigger_pass", MagicMock(side_effect=[first, second]))
    return qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), MagicMock())


def test_failing_pair_disappears_while_unrelated_pair_passes(monkeypatch: Any) -> None:
    failure = _failure("zinc", "never-reveals")
    row = _run_results(monkeypatch, _pass_result([failure]),
                       _pass_result([], [{"candidateId": "other", "status": "pass"}]))
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["failures"] == []
    assert row["unresolved"][0]["candidateId"] == "zinc"
    assert row["observedFailures"] == [failure]


def test_same_pair_skip_cannot_dismiss_observed_failure(monkeypatch: Any) -> None:
    failure = _failure("zinc", "never-reveals")
    row = _run_results(monkeypatch, _pass_result([failure]),
                       _pass_result([], [{"candidateId": "zinc", "status": "skip"}]))
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert "skip" in row["unresolved"][0]["reason"]


def test_same_pair_missing_samples_cannot_dismiss_observed_failure(monkeypatch: Any) -> None:
    failure = _failure("zinc", "never-reveals")
    row = _run_results(monkeypatch, _pass_result([failure]),
                       _pass_result([], [{"candidateId": "zinc", "status": "missing"}]))
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert "missing" in row["unresolved"][0]["reason"]


def test_same_pair_explicit_recovery_dismisses_transient_failure(monkeypatch: Any) -> None:
    failure = _failure("zinc", "never-reveals")
    row = _run_results(monkeypatch, _pass_result([failure]),
                       _pass_result([], [{"candidateId": "zinc", "status": "pass"}]))
    assert row["pass"] is True
    assert row["failures"] == []
    assert "timing noise" in row["detail"]


def test_missing_confirmation_outcomes_are_not_implicit_recovery(monkeypatch: Any) -> None:
    failure = _failure("zinc", "never-reveals")
    row = _run_results(monkeypatch, _pass_result([failure]),
                       {"checked": 2, "matched": 2, "failures": [], "note": None})
    assert row["status"] == "unmeasurable"
    assert row["pass"] is False


def test_confirmed_failure_survives_another_pair_disappearing(monkeypatch: Any) -> None:
    confirmed = _failure("stable", "never-reveals")
    missing = _failure("zinc", "never-reveals")
    row = _run_results(monkeypatch, _pass_result([confirmed, missing]), _pass_result([confirmed]))
    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["failures"] == [confirmed]
    assert row["observedFailures"] == [confirmed, missing]
    assert row["unresolved"][0]["candidateId"] == "zinc"


@pytest.mark.parametrize("reload_text, expected_reason", [
    ("another rotating tape", "text-differs-per-load"),
    ("first rotating tape", "no unambiguous semantic/text counterpart"),
])
def test_unmatched_reveal_receipt_identifies_reference_text_changes(
    monkeypatch: Any, reload_text: str, expected_reason: str
) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _seconds: None)
    first = _pass_result([])
    first["checked"] = 0
    first["matched"] = 0
    first["note"] = "none matched"
    first["unresolved"] = [{"text": "first rotating tape", "signature": "html>body>span",
                            "reason": "no unambiguous semantic/text counterpart"}]
    monkeypatch.setattr(qa_reveal, "_reveal_trigger_pass", MagicMock(return_value=first))
    qa = MagicMock()
    qa._unwrap_eval_json.return_value = [{"text": reload_text, "signature": "html>body>span"}]

    row = qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)

    assert row["pass"] is False
    assert row["status"] == "unmeasurable"
    assert row["failures"] == []
    assert row["unresolved"][0]["reason"] == expected_reason
    qa._reload.assert_called_once_with("ref")


def test_text_difference_at_another_node_does_not_claim_per_load_variance() -> None:
    qa = MagicMock()
    qa._unwrap_eval_json.return_value = [{"text": "new copy", "signature": "another>node"}]
    unresolved = [{"text": "missing copy", "signature": "original>node", "reason": "no counterpart"}]
    # Avoid the settle delay in this direct diagnostic check.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(qa_reveal.time, "sleep", lambda _seconds: None)
        assert qa_reveal._annotate_reveal_text_variance(unresolved, "ref", qa) == unresolved


def _card(idx: int, place: int, **changes: Any) -> dict[str, Any]:
    """One of two equal labels in sections that share their heading, as on a page with two products."""
    return {"idx": idx, "text": "portable", "tag": "h3", "sectionHeading": "lightfish", "opacity": 0, "transform": "none", "ariaHidden": None,
            "signature": f"html:nth-of-type(1)>body:nth-of-type(1)>div:nth-of-type({place})>h3:nth-of-type(1)",
            "x": 32, "y": 9000 * place, "w": 347, "h": 32, **changes}


def test_a_repeated_text_is_matched_by_an_equal_path_tag_position_and_size() -> None:
    ref, impl = [_card(0, 1), _card(1, 2)], [_card(10, 2), _card(11, 1)]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {0: 11, 1: 10}


@pytest.mark.parametrize("changes", [
    {"y": 9001}, {"x": 33}, {"signature": "html:nth-of-type(1)>body:nth-of-type(1)>main:nth-of-type(1)>h3:nth-of-type(1)"},
    {"signature": "h3:nth-of-type(1)"}, {"signature": None}, {"y": None},
])
def test_one_difference_keeps_a_repeated_text_unresolved(changes: dict[str, Any]) -> None:
    ref, impl = [_card(0, 1), _card(1, 2)], [_card(10, 1, **changes), _card(11, 2)]
    assert 0 not in qa_reveal_match.match_reveal_by_text(ref, impl)


def test_two_candidates_with_one_identity_stay_unresolved() -> None:
    pair = [_card(10, 1), _card(11, 1)]
    assert qa_reveal_match.match_reveal_by_text([_card(0, 1)], pair) == {}
    assert qa_reveal_match.match_reveal_by_text([_card(0, 1), _card(1, 1)], pair) == {}
