"""Regression tests for two-pass reveal failure confirmation."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from ui_clone.fast import qa_motion as qm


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


def _run_two_passes(monkeypatch: Any, first_failure: dict[str, str], second_failure: dict[str, str]) -> dict[str, Any]:
    monkeypatch.setattr(qm.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        qm,
        "_reveal_trigger_pass",
        MagicMock(
            side_effect=[
                {"checked": 2, "matched": 2, "failures": [first_failure], "note": None},
                {"checked": 2, "matched": 2, "failures": [second_failure], "note": None},
            ]
        ),
    )
    qa = MagicMock()
    return qm._run_reveal_trigger("ref", "impl", None, Path("/tmp/out"), qa)


def test_duplicate_text_different_nodes_and_categories_do_not_confirm(monkeypatch: Any) -> None:
    first = _failure(
        "ref:text=shared truncated copy|path=html>body>div:nth-of-type(1)"
        "|impl:text=shared truncated copy|path=html>body>div:nth-of-type(1)",
        "static-at-load",
    )
    second = _failure(
        "ref:text=shared truncated copy|path=html>body>div:nth-of-type(1)>p:nth-of-type(1)"
        "|impl:text=shared truncated copy|path=html>body>div:nth-of-type(1)>p:nth-of-type(1)",
        "never-reveals",
    )

    row = _run_two_passes(monkeypatch, first, second)

    assert row["pass"] is True
    assert row["failures"] == []
    assert "did not reproduce" in row["detail"]


def test_same_node_with_different_failure_category_does_not_confirm(monkeypatch: Any) -> None:
    candidate_id = "ref:text=hero|path=html>body>h1:nth-of-type(1)|impl:text=hero|path=html>body>h1:nth-of-type(1)"

    row = _run_two_passes(
        monkeypatch,
        _failure(candidate_id, "static-at-load"),
        _failure(candidate_id, "never-reveals"),
    )

    assert row["pass"] is True
    assert row["failures"] == []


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

    wrapper = qm._candidate_identity(candidates[0], candidates)
    child = qm._candidate_identity(candidates[1], candidates)

    assert wrapper != child
    assert "occurrence=0" in wrapper
    assert "occurrence=1" in child
