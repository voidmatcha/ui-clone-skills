"""Repeated traces retain real delays and missing observations beside alignment."""

from __future__ import annotations

import copy

import pytest

from ui_clone.fast.repeat_trace import compare_traces


def trace(delay: int = 0) -> list[dict]:
    return [
        {"ms": ms, "value": min(1.0, max(0.0, (ms - 32 - delay) / 160)), "state": ""}
        for ms in range(0, 401, 16)
    ]


def compare(a: list[dict], b: list[dict], window: int = 96) -> dict:
    return compare_traces(a, b, duration_ms=400, window_ms=window)


def test_identical_moving_trace_has_full_raw_coverage() -> None:
    result = compare(trace(), trace())
    assert result["trajectory"]["maxAbsoluteError"] == 0
    assert result["trajectory"]["coveredDurationMs"] == 400
    assert result["alignment"]["status"] == "measured"
    assert result["alignment"]["endpointsPreserved"]
    assert result["issues"] == []


def test_dtw_can_align_delay_but_retains_raw_delay_and_error() -> None:
    result = compare(trace(), trace(64))
    assert result["timing"]["onsetLagMs"] == [48, 80]
    assert result["timing"]["lastChangeLagMs"] == 64
    assert result["trajectory"]["maxAbsoluteError"] == pytest.approx(0.4)
    assert result["alignment"]["meanAbsoluteError"] == 0
    assert result["alignment"]["maxLagMs"] == 64
    assert "pass" not in result


def test_zero_band_preserves_raw_time() -> None:
    result = compare(trace(), trace(64), window=0)
    assert result["alignment"]["maxLagMs"] == 0
    assert result["alignment"]["meanAbsoluteError"] == result["trajectory"]["meanAbsoluteError"]


def test_stuck_candidate_cannot_be_aligned() -> None:
    stuck = [{**r, "value": 0} for r in trace()]
    result = compare(trace(), stuck)
    assert result["trajectory"]["maxAbsoluteError"] == 1
    assert result["timing"]["b"]["motionObserved"] is False
    assert result["timing"]["onsetLagMs"] is None
    assert result["alignment"]["status"] == "unavailable"


def test_both_flat_are_not_motion_evidence() -> None:
    flat = [{**r, "value": 0} for r in trace()]
    result = compare(flat, flat)
    assert result["trajectory"]["maxAbsoluteError"] == 0
    assert result["alignment"]["status"] == "unavailable"


def test_large_gap_leaves_missing_support_even_when_endpoints_match() -> None:
    sparse = [trace()[0], trace()[-1]]
    result = compare(sparse, sparse)
    assert result["trajectory"]["status"] == "incomplete"
    assert result["trajectory"]["coveredDurationMs"] == 0
    assert result["trajectory"]["missingDurationMs"] == 400
    assert result["alignment"]["status"] == "unavailable"


def test_missing_tail_is_not_extrapolated() -> None:
    result = compare(trace(), trace()[:-4])
    assert result["trajectory"]["missingDurationMs"] == 64
    assert result["alignment"]["status"] == "unavailable"


def test_skipped_state_is_preserved_despite_same_values() -> None:
    a = [{**r, "state": "ABC"[min(2, int(r["ms"] // 144))]} for r in trace()]
    b = [{**r, "state": "A" if r["ms"] < 288 else "C"} for r in trace()]
    result = compare(a, b)
    assert result["trajectory"]["maxAbsoluteError"] == 0
    assert {k: result["state"][k] for k in ("a", "b", "sameSequence")} == {
        "a": ["A", "B", "C"], "b": ["A", "C"], "sameSequence": False,
    }
    assert result["alignment"]["status"] == "unavailable"


def test_distorted_endpoint_cannot_disappear_from_alignment() -> None:
    changed = trace()
    changed[-1]["value"] = 2
    result = compare(trace(), changed)
    assert result["alignment"]["maxAbsoluteError"] == 1


@pytest.mark.parametrize("field,value", [("ms", float("nan")), ("ms", True), ("value", float("inf")), ("value", None), ("state", 2)])
def test_malformed_samples_are_rejected(field: str, value: object) -> None:
    changed = copy.deepcopy(trace())
    changed[2][field] = value
    with pytest.raises(ValueError):
        compare(trace(), changed)


@pytest.mark.parametrize("samples", [[], [dict(ms=0, value=0, state="")], trace()[1:], list(reversed(trace())), trace()[:2] + trace()[1:]])
def test_missing_baseline_or_nonmonotonic_samples_rejected(samples: list[dict]) -> None:
    with pytest.raises(ValueError):
        compare(trace(), samples)


@pytest.mark.parametrize("duration,window", [(15, 1), (True, 0), (400, -1), (400, 401), (400, True)])
def test_invalid_limits_rejected(duration: int, window: int) -> None:
    with pytest.raises(ValueError):
        compare_traces(trace(), trace(), duration_ms=duration, window_ms=window)


@pytest.mark.parametrize("delay", [-64, 64])
def test_fixed_shift_recovers_constant_delay_without_erasing_raw_error(delay: int) -> None:
    a, b = (trace(), trace(64)) if delay > 0 else (trace(64), trace())
    result = compare(a, b)
    shift = result["fixedShift"]
    assert shift["status"] == "measured"
    assert shift["shiftMs"] == delay
    assert shift["rawRms"] > 0
    assert shift["residualRms"] == pytest.approx(0)
    assert shift["boundaryHit"] is False
    assert result["trajectory"]["maxAbsoluteError"] == pytest.approx(0.4)
    assert "pass" not in result


def test_fixed_shift_rejects_multiple_minima() -> None:
    scaled = [{**row, "value": row["value"] * 0.5} for row in trace()]
    fit = compare(trace(), scaled)["fixedShift"]
    assert fit["status"] == "unavailable"
    assert "ambiguous" in fit["reason"]
    assert "shiftMs" not in fit


def test_fixed_shift_retains_amplitude_difference() -> None:
    scaled = [{**row, "value": row["value"] * 0.75} for row in trace()]
    result = compare(trace(), scaled)
    shift = result["fixedShift"]
    assert shift["status"] == "measured"
    assert shift["rawRms"] > 0
    assert shift["residualRms"] > 0.15
    assert result["trajectory"]["maxAbsoluteError"] == pytest.approx(0.25)


def test_fixed_shift_marks_search_boundary_when_delay_exceeds_window() -> None:
    result = compare(trace(), trace(64), window=32)
    shift = result["fixedShift"]
    assert shift["status"] == "measured"
    assert shift["shiftMs"] == 32
    assert shift["boundaryHit"] is True
    assert 0 < shift["residualRms"] < shift["rawRms"]
    assert result["timing"]["lastChangeLagMs"] == 64


@pytest.mark.parametrize("defect", ["stationary", "gap", "state"])
def test_fixed_shift_requires_motion_support_and_matching_states(defect: str) -> None:
    a, b = trace(), trace()
    if defect == "stationary":
        b = [{**row, "value": 0} for row in b]
    elif defect == "gap":
        b = [b[0], b[-1]]
    else:
        b = [{**row, "state": "changed"} for row in b]
    result = compare(a, b)
    assert result["fixedShift"]["status"] == "unavailable"
    assert result["issues"]


def test_late_state_change_is_visible_when_numeric_motion_matches() -> None:
    a = [{**r, "state": "closed" if r["ms"] < 80 else "open"} for r in trace()]
    b = [{**r, "state": "closed" if r["ms"] < 240 else "open"} for r in trace()]
    result = compare(a, b)
    assert result["trajectory"]["maxAbsoluteError"] == 0
    assert result["state"]["sameSequence"] is True
    assert result["state"]["sameTime"] == {
        "status": "measured", "requestedSamples": 26, "comparedSamples": 26,
        "matchedSamples": 16, "mismatchedSamples": 10, "missingSamples": 0,
        "coveredDurationMs": 400, "missingDurationMs": 0,
        "mismatchedDurationMs": 160, "gridMs": 16,
        "transitionUncertaintyDurationMs": 32,
        "durationMethod": "previous-observed-label-at-raw-boundaries",
    }
    assert result["timing"]["a"]["stateTransitions"] == [
        {"from": "closed", "to": "open", "bracketMs": [64, 80], "supported": True}
    ]
    assert result["timing"]["b"]["stateTransitions"] == [
        {"from": "closed", "to": "open", "bracketMs": [224, 240], "supported": True}
    ]
    assert result["fixedShift"]["shiftMs"] == 0
    assert result["issues"] == []


def test_missing_state_support_does_not_count_as_agreement() -> None:
    a = [{**r, "state": "closed" if r["ms"] < 80 else "open"} for r in trace()]
    b = [a[0], a[-1]]
    state = compare(a, b)["state"]["sameTime"]
    assert state["status"] == "incomplete"
    assert state["comparedSamples"] == 2
    assert state["missingSamples"] == 24
    assert state["mismatchedSamples"] == 0
    assert state["coveredDurationMs"] == state["mismatchedDurationMs"] == 0
    assert state["missingDurationMs"] == 400
    assert compare(a, b)["timing"]["b"]["stateTransitions"][0]["supported"] is False


def test_empty_labels_are_unavailable_discrete_state_evidence() -> None:
    result = compare(trace(), trace())
    state = result["state"]["sameTime"]
    assert state["status"] == "unavailable"
    assert state["comparedSamples"] == 0
    assert state["missingSamples"] == 26
    assert state["missingDurationMs"] == 400
    assert result["issues"] == []


@pytest.mark.parametrize("both", [False, True])
def test_off_grid_blank_label_removes_raw_interval_coverage(both: bool) -> None:
    a = [{**r, "state": "closed"} for r in trace()]
    b = [a[0], dict(ms=1, value=0, state=""), dict(ms=2, value=0, state="closed"), *a[1:]]
    result = compare(b if both else a, b)
    state = result["state"]["sameTime"]
    assert state["comparedSamples"] == 26
    assert state["missingSamples"] == 0
    assert state["status"] == "incomplete"
    assert state["coveredDurationMs"] == 398
    assert state["missingDurationMs"] == 2
    assert state["mismatchedDurationMs"] == 0
    assert result["trajectory"]["coveredDurationMs"] == 400


def test_off_grid_state_mismatch_has_duration_without_grid_mismatch() -> None:
    a = [{**r, "state": "closed"} for r in trace()]
    b = [a[0], dict(ms=1, value=0, state="open"), dict(ms=2, value=0, state="closed"), *a[1:]]
    state = compare(a, b)["state"]["sameTime"]
    assert state["mismatchedSamples"] == 0
    assert state["mismatchedDurationMs"] == 1
    assert state["transitionUncertaintyDurationMs"] == 2
    assert state["durationMethod"] == "previous-observed-label-at-raw-boundaries"


def test_named_support_between_grid_samples_is_partial_evidence() -> None:
    rows = [trace()[0], dict(ms=1, value=0, state="closed"),
            dict(ms=2, value=0, state="closed"), *trace()[1:]]
    state = compare(rows, rows)["state"]["sameTime"]
    assert state["comparedSamples"] == 0
    assert state["coveredDurationMs"] == 1
    assert state["missingDurationMs"] == 399
    assert state["status"] == "incomplete"


def test_overlapping_transition_brackets_count_uncertainty_once() -> None:
    rows = [{**r, "state": "closed" if r["ms"] < 80 else "open"} for r in trace()]
    state = compare(rows, rows)["state"]["sameTime"]
    assert state["mismatchedDurationMs"] == 0
    assert state["transitionUncertaintyDurationMs"] == 16


def _states(*switches: int) -> list[dict]:
    return [{**r, "state": str(sum(r["ms"] >= at for at in switches))} for r in trace()]


@pytest.mark.parametrize(("switch_a", "switch_b", "bounds", "direction"), [
    (80, 240, [144, 176], "later"),
    (240, 80, [-176, -144], "earlier"),
    (80, 80, [-16, 16], "overlap"),
    (80, 96, [0, 32], "overlap"),
])
def test_discrete_transition_lag_preserves_both_observation_brackets(
    switch_a: int, switch_b: int, bounds: list[int], direction: str,
) -> None:
    state = compare(_states(switch_a), _states(switch_b))["state"]
    assert state["transitionTiming"] == {
        "status": direction, "changes": [
            {"from": "0", "to": "1", "lagBoundsMs": bounds, "direction": direction},
        ],
    }


def test_transition_timing_does_not_align_unrelated_or_missing_states() -> None:
    for a, b, status in (
        (trace(), trace(), "unavailable"),
        (_states(), _states(), "unchanged"),
        (_states(80), _states(80, 128), "different-sequence"),
        (_states(80), [_states(80)[0], _states(80)[-1]], "incomplete"),
    ):
        state = compare(a, b)["state"]
        assert state["transitionTiming"] == {"status": status, "changes": []}
    assert compare(trace(), trace())["state"]["sameSequence"] is None


def test_mixed_direction_is_retained_across_multiple_changes() -> None:
    state = compare(_states(32, 256), _states(96, 192))["state"]
    timing = state["transitionTiming"]
    assert timing["status"] == "mixed"
    assert [change["direction"] for change in timing["changes"]] == ["later", "earlier"]


def test_decimal_timestamps_at_gap_limit_are_supported() -> None:
    rows = [{"ms": t, "value": t, "state": "a" if t <= 200.1 else "b"}
            for t in (0, .1, 100.1, 200.1, 300.1, 400)]
    result = compare(rows, rows)
    assert result["trajectory"]["status"] == "measured"
    assert result["state"]["sameTime"]["status"] == "measured"
    assert result["timing"]["a"]["gapsOver100Ms"] == 0
    assert result["timing"]["a"]["stateTransitions"][0]["supported"]
    # A genuine extra microsecond is still a gap.
    rows[4]["ms"] = 300.101
    result = compare(rows, rows)
    assert result["trajectory"]["status"] == "incomplete"
    assert result["state"]["sameTime"]["status"] == "incomplete"
    assert result["timing"]["a"]["gapsOver100Ms"] == 1
    assert not result["timing"]["a"]["stateTransitions"][0]["supported"]


def test_unknown_interval_is_not_lost_to_cancellation() -> None:
    rows = _states()
    other = [rows[0], dict(ms=1e-15, value=0, state=""), dict(ms=2e-15, value=0, state="0"), *rows[1:]]
    support = compare(rows, other)["state"]["sameTime"]
    assert support["status"] == "incomplete"
    assert support["missingDurationMs"] == 2e-15
