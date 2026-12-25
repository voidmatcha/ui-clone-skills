"""Offline clock diagnostics retain raw timing and fail closed on missing data."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import pytest

from ui_clone.fast.scroll_clock import compare


def _samples() -> dict[str, dict[str, Any]]:
    return {
        side: {
            "before": {"ms": 550, "dclStartMs": 950, "dclActionMs": 1000},
            "after": {"ms": 570, "dclStartMs": 950, "dclActionMs": 1000},
        }
        for side in ("ref", "impl", "repeat")
    }


def _plan(**kwargs: Any) -> dict[str, Any]:
    return {"readyMs": 1000, "waitMs": 500, **kwargs}


def test_unscheduled_dcl_clock_uses_actual_command_and_retains_raw_brackets() -> None:
    samples = _samples()
    original = deepcopy(samples)
    result = compare(samples, _plan(), 0)
    assert result["status"] == "within-window"
    assert result["scheduledMs"] is None
    assert result["diagnosticOnly"] is True and result["acceptanceEligible"] is False
    assert result["actionSpreadMs"] == 0 and result["bracketSpanMs"] == 20
    assert result["visits"]["ref"]["bracketMs"] == [1500, 1520]
    assert result["visits"]["ref"]["commandBracketMs"] == [500, 520]
    assert result["visits"]["ref"]["raw"] == original["ref"]
    assert samples == original


def test_cadence_uses_ready_plus_index_without_retiming() -> None:
    samples = _samples()
    for sample in samples.values():
        for state in sample.values():
            state["dclStartMs"] += 2000
            state["dclActionMs"] += 2000
    result = compare(samples, _plan(cadenceMs=1000), 2)
    assert result["scheduledMs"] == 3000
    assert result["status"] == "within-window"
    assert result["visits"]["ref"]["bracketMs"] == [3500, 3520]


def test_equal_document_times_do_not_certify_equal_time_since_entry() -> None:
    samples = _samples()
    for side, shot in samples.items():
        for state in shot.values():
            state["dclEntryMs"] = 400 if side == "impl" else 200
    result = compare(samples, _plan(entryState="button"), 0)
    assert result["documentPhase"]["commonMs"] == [1500, 1520]
    entry = result["entryPhase"]
    assert entry["status"] == "disjoint" and entry["gapMs"] == 180
    assert entry["bracketsMs"]["impl"] == (1100, 1120)
    assert compare(samples, _plan(), 0)["entryPhase"] is None


def test_scheduled_comparison_checks_document_overlap_even_with_identical_scroll_ages() -> None:
    samples = _samples()
    for state in samples["repeat"].values():
        state["dclStartMs"] += 35
        state["dclActionMs"] += 35
    result = compare(samples, _plan(cadenceMs=1000), 0)
    assert all(v["status"] == "within-window" for v in result["visits"].values())
    assert result["documentPhase"] == dict(status="disjoint", gapMs=15, commonMs=None)
    assert result["status"] == "unresolved" and "no shared" in result["issues"][0]
    assert compare(samples, _plan(), 0)["status"] == "within-window"


@pytest.mark.parametrize("bad", [None, False, -1, 1001, float("nan"), 199])
def test_entry_clock_requires_valid_stable_receipts_on_every_visit(bad: Any) -> None:
    samples = _samples()
    for shot in samples.values():
        for state in shot.values():
            state["dclEntryMs"] = 200
    plan = _plan(entryState="button")
    assert compare(samples, plan, 0)["entryPhase"]["commonMs"] == [1300, 1320]
    samples["repeat"]["after"]["dclEntryMs"] = bad
    entry = compare(samples, plan, 0)["entryPhase"]
    assert entry["status"] == "unavailable" and entry["commonMs"] is None
    assert set(entry["bracketsMs"]) == {"ref", "impl"}


@pytest.mark.parametrize("key", ["ms", "dclStartMs", "dclActionMs"])
@pytest.mark.parametrize("value", [None, True, False, "0", float("nan"), float("inf"), -1])
def test_invalid_clock_values_fail_closed(key: str, value: Any) -> None:
    samples = _samples()
    samples["impl"]["before"][key] = value
    samples["ref"]["after"]["frameSamples"] = [{"ms": 40}]
    result = compare(samples, _plan(cadenceMs=None), 0)
    assert "frameSamples" not in json.dumps(result, allow_nan=False)
    assert result["status"] == "unresolved"
    assert result["actionSpreadMs"] is None and result["bracketSpanMs"] is None
    assert any(f"before.{key}" in issue for issue in result["issues"])


@pytest.mark.parametrize("side", ["ref", "impl", "repeat"])
def test_missing_visits_preserve_reason(side: str) -> None:
    samples = _samples()
    samples[side] = {"issue": "screenshot failed"}
    result = compare(samples, _plan(), 0)
    assert result["status"] == "unresolved"
    assert f"{side}: screenshot failed" in result["issues"]
    assert result["visits"][side]["raw"] == samples[side]


def test_absent_side_and_malformed_state_fail_closed() -> None:
    samples = _samples()
    del samples["repeat"]
    samples["impl"]["before"] = []
    result = compare(samples, _plan(), 0)
    assert result["status"] == "unresolved"
    assert any("repeat" in issue for issue in result["issues"])
    assert any("impl" in issue for issue in result["issues"])


@pytest.mark.parametrize("key", ["dclStartMs", "dclActionMs"])
def test_bracket_clock_identity_cannot_drift(key: str) -> None:
    samples = _samples()
    samples["ref"]["after"][key] += 0.001
    result = compare(samples, _plan(), 0)
    assert result["status"] == "unresolved"
    assert any("changed across" in issue for issue in result["issues"])


@pytest.mark.parametrize("kind", ["action-before-start", "reversed"])
def test_chronological_contradictions_fail_closed(kind: str) -> None:
    samples = _samples()
    if kind == "reversed":
        samples["ref"]["after"]["ms"] = 549
    else:
        for state in samples["ref"].values():
            state["dclActionMs"] = 949
    assert compare(samples, _plan(), 0)["status"] == "unresolved"


def test_zero_is_valid_and_wait_lower_bound_is_clamped() -> None:
    samples = _samples()
    for sample in samples.values():
        for state in sample.values():
            state.update(ms=0, dclStartMs=0, dclActionMs=0)
    result = compare(samples, _plan(waitMs=0, readyMs=0, cadenceMs=1), 0)
    assert result["status"] == "within-window"
    assert result["scheduledMs"] == 0


@pytest.mark.parametrize("offset,expected", [(50, "within-window"), (50.001, "unresolved")])
def test_action_spread_threshold_without_schedule(offset: float, expected: str) -> None:
    samples = _samples()
    for state in samples["impl"].values():
        state["dclStartMs"] += offset
        state["dclActionMs"] += offset
    result = compare(samples, _plan(), 0)
    assert result["status"] == expected
    assert result["actionSpreadMs"] == pytest.approx(offset)


@pytest.mark.parametrize("end,expected", [(650, "within-window"), (650.001, "unresolved")])
def test_outer_screenshot_span_and_relative_upper_bound(end: float, expected: str) -> None:
    samples = _samples()
    samples["repeat"]["after"]["ms"] = end
    result = compare(samples, _plan(), 0)
    assert result["status"] == expected
    assert result["bracketSpanMs"] == pytest.approx(end - 550)


@pytest.mark.parametrize(
    "offset,expected",
    [(-5, "within-window"), (-5.001, "unresolved"), (50, "within-window"), (50.001, "unresolved")],
)
def test_scheduled_action_limits(offset: float, expected: str) -> None:
    samples = _samples()
    for sample in samples.values():
        for state in sample.values():
            state["dclStartMs"] += offset
            state["dclActionMs"] += offset
    assert compare(samples, _plan(cadenceMs=1000), 0)["status"] == expected


def test_relative_and_scheduled_brackets_are_independently_checked() -> None:
    samples = _samples()
    for sample in samples.values():
        for state in sample.values():
            state["dclActionMs"] = 1050
            state["ms"] = 701
    result = compare(samples, _plan(cadenceMs=1000), 0)
    assert result["status"] == "unresolved"
    assert result["actionSpreadMs"] == 0
    assert any("Command-relative" in issue for issue in result["issues"])
    assert any("DCL screenshot bracket" in issue for issue in result["issues"])


@pytest.mark.parametrize("ms,expected", [(545, "within-window"), (544.999, "unresolved")])
def test_relative_lower_bound(ms: float, expected: str) -> None:
    samples = _samples()
    for sample in samples.values():
        for state in sample.values():
            state["ms"] = ms
    assert compare(samples, _plan(), 0)["status"] == expected


def test_outer_span_can_fail_even_when_individual_brackets_fit() -> None:
    samples = _samples()
    for state in samples["ref"].values():
        state["ms"] = 545
    for state in samples["impl"].values():
        state["ms"] = 650
    result = compare(samples, _plan(), 0)
    assert result["bracketSpanMs"] == 105
    assert all(visit["status"] == "within-window" for visit in result["visits"].values())
    assert result["status"] == "unresolved"


def test_scheduled_bracket_can_fail_while_command_relative_bracket_fits() -> None:
    samples = _samples()
    for sample in samples.values():
        for state in sample.values():
            state["dclActionMs"] = 1050
            state["ms"] = 700
    result = compare(samples, _plan(cadenceMs=1000), 0)
    assert result["status"] == "unresolved"
    assert all("Command-relative" not in issue for issue in result["issues"])
    assert any("DCL screenshot bracket" in issue for issue in result["issues"])


def test_nonfinite_derived_clock_fails_closed() -> None:
    samples = _samples()
    for state in samples["impl"].values():
        state.update(ms=1e308, dclStartMs=1e308, dclActionMs=1e308)
    result = compare(samples, _plan(), 0)
    assert result["status"] == "unresolved"
    assert any("nonfinite" in issue for issue in result["issues"])
