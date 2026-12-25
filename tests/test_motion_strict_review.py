"""Reject unsupported or malformed saved motion instead of losing observations."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from test_replay_track import _failures, _pin_baseline, _valid_track

from ui_clone.replay_track import compare_tracks, validate_track


def _samples(track: dict[str, object]) -> list[dict[str, Any]]:
    rows = track["samples"]
    assert isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
    return rows


def _recording() -> dict[str, object]:
    track = _pin_baseline(_valid_track())
    assert validate_track(track) == []
    return track


@pytest.mark.parametrize("field,value", [("scale", 2), ("translateZ", 40), ("rotate", 90)])
def test_unsupported_transform_components_are_never_silently_matched(field: str, value: int) -> None:
    reference = _recording()
    candidate = deepcopy(reference)
    _samples(candidate)[10]["properties"]["transform"][field] = value
    result = compare_tracks(reference, candidate, minimum_score=1.0)
    assert result["status"] == "fail"
    assert any(field in failure for failure in _failures(result))


@pytest.mark.parametrize("index", [[], {}, [10]])
def test_malformed_sample_indices_return_a_failed_report(index: object) -> None:
    reference = _recording()
    candidate = deepcopy(reference)
    _samples(candidate)[10]["index"] = index
    result = compare_tracks(reference, candidate, minimum_score=1.0)
    assert result["status"] == "fail"
    assert result["totalPairs"] == 0
    assert any("samples[10].index" in failure for failure in _failures(result))


def test_supported_motion_is_unchanged_and_translation_mismatch_stays_visible() -> None:
    reference = _recording()
    assert compare_tracks(reference, deepcopy(reference), minimum_score=1.0)["status"] == "pass"
    candidate = deepcopy(reference)
    _samples(candidate)[10]["properties"]["transform"]["translateX"] += 12
    result = compare_tracks(reference, candidate, minimum_score=1.0)
    assert result["status"] == "fail"
    assert result["totalPairs"] == 147
    assert any("samples[10].properties.transform" in failure for failure in _failures(result))


def test_boolean_index_is_not_a_recorded_integer_coordinate() -> None:
    reference = _recording()
    candidate = deepcopy(reference)
    _samples(candidate)[1]["index"] = True
    result = compare_tracks(reference, candidate, minimum_score=1.0)
    assert result["status"] == "fail"
    assert any("samples[1].index" in failure for failure in _failures(result))
