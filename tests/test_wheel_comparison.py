"""Wheel comparison retains delivery faults, missing response and reference jitter."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from ui_clone.fast.input_wheel import compare_wheel, event_wheel_progress


def fixture() -> tuple[dict[str, Any], dict[str, Any]]:
    options = dict(durationMs=200, startPx=0, endPx=100)
    inputs = [
        dict(ms=t, deltaY=d)
        for t, d in [(0, 50), (100, 50), (400, -50), (500, -50), (800, 50), (900, 50)]
    ]
    arms: dict[str, Any] = {}
    for k in "abc":
        frames = []
        for t in range(0, 1401, 10):
            if t <= 400:
                y = min(100, t / 2)
            elif t <= 800:
                y = max(0, 100 - (t - 400) / 2)
            else:
                y = min(100, (t - 800) / 2)
            opacity = max(0, min(1, (t - 20) / 200))
            frames.append(
                dict(
                    ms=t,
                    y=y,
                    top=1000 + 100 * (1 - opacity) - y,
                    left=10,
                    width=200,
                    height=100,
                    opacity=opacity,
                    effectiveOpacity=opacity,
                    displayed=True,
                    assetsReady=True,
                    fontStatus="loaded",
                )
            )
        arms[k] = dict(
            diagnosticOnly=True,
            driver="native-wheel",
            identity={"tag": "div", "text": "card"},
            plannedInputs=copy.deepcopy(inputs),
            inputs=copy.deepcopy(inputs),
            events=[dict(type="wheel", trusted=True, deltaMode=0, **row) for row in inputs],
            samples=frames,
            status="observed",
            issues=[],
        )
    return arms, options


def test_same_trajectories_keep_no_motion_on_return_separate() -> None:
    arms, options = fixture()
    result = compare_wheel(arms, options)
    assert result["status"] == "observed", result["issues"]
    assert result["onsetMs"] == dict(a=30, b=30, c=30)
    assert result["peakScrollDeltaPx"] == 0 and result["peakTopDeltaPx"] == 0
    assert [leg["status"] for leg in result["legs"]] == ["observed", "no-motion", "no-motion"]
    assert all(result["coverage"].values())
    assert result["diagnosticOnly"] and not result["acceptanceEligible"]


@pytest.mark.parametrize(
    "defect",
    ["dropped", "delta", "plan", "missing", "summary", "unpaired", "clock", "merged"],
)
def test_dispatch_history_must_support_receipt_pairing(defect: str) -> None:
    arms, options = fixture()
    arm = arms["b"]
    arm["deliveries"] = copy.deepcopy(arm["plannedInputs"])
    arm["receiptMatch"] = dict(requested=6, dispatched=6, received=6, paired=True, issues=[])
    assert compare_wheel(arms, options)["status"] == "observed"
    if defect == "dropped":
        del arm["deliveries"][2]
    elif defect == "delta":
        arm["deliveries"][2]["deltaY"] += 1
    elif defect == "plan":
        arm["deliveries"][2]["ms"] += 1
    elif defect == "missing":
        del arm["deliveries"]
    elif defect == "summary":
        arm["receiptMatch"]["received"] = 5
    elif defect == "unpaired":
        arm["receiptMatch"]["paired"] = False
    elif defect == "clock":
        arm["inputs"][2]["ms"] = arm["events"][2]["ms"] = 100
    elif defect == "merged":
        del arm["inputs"][2], arm["events"][2]
    before = copy.deepcopy(arms)
    result = compare_wheel(arms, options)
    assert arms == before
    assert result["status"] == "unmeasurable" and not result["peaks"]
    assert result["issues"][0].startswith("b ")
    if defect in ("dropped", "merged", "clock"):
        counts = result["delivery"]["b"]
        assert counts["requested"] == 6 and counts["dispatched"] == (5 if defect == "dropped" else 6)
        assert counts["received"] == (5 if defect == "merged" else 6)
        assert "maxErrorMs" not in counts
    if defect == "clock":
        assert "index 2" in result["issues"][0]


def test_wheel_travel_intervals_are_local_to_each_leg() -> None:
    arms, options = fixture()
    result = compare_wheel(arms, options)
    for leg, travel in zip(result["legs"], [100, -100, 100], strict=True):
        assert leg["receipts"]["c"]["scrollProgress"] == {
            "travelPx": travel,
            "t50Ms": [90, 100],
            "t90Ms": [170, 180],
            "reason": None,
        }
    assert result["legs"][1]["status"] == "no-motion"


@pytest.mark.parametrize("issue", ["sample-gap", "no-window-travel", "opposite-direction", "non-monotone", "unsettled"])
def test_unreliable_travel_does_not_get_phase_times(issue: str) -> None:
    arms, options = fixture()
    samples = arms["c"]["samples"]
    if issue == "sample-gap":
        del samples[8:12]
    elif issue == "non-monotone":
        samples[8]["y"] = 20
    elif issue == "unsettled":
        samples[40]["y"] = 105
    else:
        for frame in samples[:41]:
            frame["y"] *= -1 if issue == "opposite-direction" else 0
    result = compare_wheel(arms, options)
    receipt = result["legs"][0]["receipts"]["c"]["scrollProgress"]
    assert receipt["reason"] == issue
    assert receipt["t50Ms"] is receipt["t90Ms"] is None


def test_same_final_pose_cannot_erase_delayed_subject() -> None:
    arms, options = fixture()
    for frame in arms["c"]["samples"]:
        opacity = max(0, min(1, (frame["ms"] - 80) / 200))
        frame.update(
            opacity=opacity, effectiveOpacity=opacity, top=1000 + 100 * (1 - opacity) - frame["y"]
        )
    result = compare_wheel(arms, options)
    assert result["status"] == "different"
    assert result["onsetMs"]["c"] == 90
    assert result["peakTopDeltaPx"] == pytest.approx(30)
    assert arms["a"]["samples"][-1] == arms["c"]["samples"][-1]


def test_missing_candidate_motion_stays_a_difference() -> None:
    arms, options = fixture()
    for frame in arms["c"]["samples"]:
        frame.update(opacity=0, effectiveOpacity=0, top=1100 - frame["y"])
    arms["c"].update(
        status="unmeasurable", issues=["Wheel final position differs from requested endpoint"]
    )
    result = compare_wheel(arms, options)
    assert result["status"] == "different"
    assert result["legs"][0]["status"] == "missing-response"
    assert result["onsetMs"]["c"] is None


def test_reference_variation_stays_unmeasurable() -> None:
    arms, options = fixture()
    for frame in arms["b"]["samples"]:
        opacity = max(0, min(1, (frame["ms"] - 80) / 200))
        frame.update(
            opacity=opacity, effectiveOpacity=opacity, top=1000 + 100 * (1 - opacity) - frame["y"]
        )
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert result["referenceJitter"]["top"] == pytest.approx(30)


@pytest.mark.parametrize("defect", ["plan", "receipt", "gap", "identity", "drift"])
def test_invalid_delivery_and_recording_cannot_be_scored(defect: str) -> None:
    arms, options = fixture()
    candidate = arms["c"]
    if defect == "plan":
        candidate["plannedInputs"][1]["ms"] += 1
    elif defect == "receipt":
        candidate["events"][1]["trusted"] = False
    elif defect == "gap":
        candidate["samples"] = candidate["samples"][::20]
    elif defect == "identity":
        candidate["identity"]["text"] = "other"
    else:
        candidate["inputs"][1]["ms"] += 40
        candidate["events"][1]["ms"] += 40
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert result["reason"] == "delivery-or-recording"
    assert result["issues"]


def test_scrolling_background_does_not_establish_subject_motion() -> None:
    arms, options = fixture()
    for arm in arms.values():
        for frame in arm["samples"]:
            frame.update(opacity=1, effectiveOpacity=1, top=1000 - frame["y"])
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert result["peakScrollDeltaPx"] == 0
    assert "No reference subject motion" in str(result["issues"])


def test_scroll_speed_difference_is_visible_in_its_own_metric() -> None:
    arms, options = fixture()
    for frame in arms["c"]["samples"]:
        if frame["ms"] == 50:
            frame["y"] -= 10
            frame["top"] += 10
    result = compare_wheel(arms, options)
    assert result["status"] == "different"
    assert result["peakScrollDeltaPx"] == 10
    assert result["peakTopDeltaPx"] == 0


def test_observation_never_mutates_raw_inputs() -> None:
    arms, options = fixture()
    before = copy.deepcopy(arms)
    compare_wheel(arms, options)
    assert arms == before


def test_reference_animation_without_wheel_scroll_does_not_establish_replay() -> None:
    arms, options = fixture()
    for arm in arms.values():
        for frame in arm["samples"]:
            frame["top"] += frame["y"]
            frame["y"] = 0
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert "reference wheel scroll response" in str(result["issues"])


def test_delivery_drift_retains_timing_without_scoring() -> None:
    arms, options = fixture()
    c = arms["c"]
    c["inputs"][1]["ms"] += 40
    c["events"][1]["ms"] += 40
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert result["delivery"]["c"]["maxErrorMs"] == 40
    assert result["peakScrollDeltaPx"] is None


def test_reference_jitter_keeps_numerical_difference_without_attribution() -> None:
    arms, options = fixture()
    for k, shift in (("b", 10), ("c", 30)):
        frame = arms[k]["samples"][5]
        frame["y"] += shift
        frame["top"] -= shift
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert result["peakScrollDeltaPx"] == 30
    assert result["referenceJitter"]["scroll"] == 10
    assert result["trajectoryDifferences"] == ["scroll"]


def test_reversal_has_independent_delivery_and_response_timestamps() -> None:
    arms, options = fixture()
    c = arms["c"]
    c["inputs"][2]["ms"] += 8
    c["events"][2]["ms"] += 8
    c["events"].insert(3, dict(type="scroll", ms=413, y=95))
    result = compare_wheel(arms, options)
    leg = result["legs"][1]
    assert leg["inputMs"] == 400
    assert leg["receipts"]["c"]["inputMs"] == 408
    assert leg["receipts"]["c"]["nextScrollMs"] == 5
    assert leg["receipts"]["b"]["nextScrollMs"] is None
    assert result["delivery"]["c"]["maxErrorMs"] == 8


def test_delivery_drift_keeps_later_arm_receipts_without_granting_coverage() -> None:
    arms, options = fixture()
    arms["a"]["plannedInputs"][1]["ms"] -= 41
    result = compare_wheel(arms, options)
    assert result["status"] == "unmeasurable"
    assert set(result["delivery"]) == set("abc")
    assert result["peakScrollDeltaPx"] is None


def test_boundary_brackets_preserve_a_delay_despite_equal_landings() -> None:
    arms, options = fixture()
    options["wheelBoundaryPx"] = 40
    for side, arm in arms.items():
        arm["events"].extend(
            [dict(type="scroll", ms=t, y=y) for t, y in [(81, 41), (522, 39), (882, 41)]]
        )
        for frame in arm["samples"]:
            ms = frame["ms"]
            delay = 120 if side == "c" else 0
            active = 90 + delay <= ms < 530 + delay or ms >= 890 + delay
            frame.update(opacity=int(active), effectiveOpacity=int(active))
    out = compare_wheel(arms, options)
    assert out["status"] == "different"
    assert [leg["checkpointMs"] for leg in out["legs"]] == [300, 700, 1100]
    for leg in out["legs"]:
        receipts = leg["receipts"]
        assert len({r["checkpoint"]["y"] for r in receipts.values()}) == 1
        assert receipts["a"]["opacityLagMs"][1] <= 10
        assert receipts["c"]["opacityLagMs"][0] >= 110
    arms["c"]["events"].pop()
    assert compare_wheel(arms, options)["legs"][-1]["receipts"]["c"]["opacityLagMs"] is None


def test_boundary_must_not_attribute_an_earlier_animation_to_scroll() -> None:
    arms, options = fixture()
    options["wheelBoundaryPx"] = 40
    for arm in arms.values():
        arm["events"].append(dict(type="scroll", ms=81, y=41))
    observed = compare_wheel(arms, options)["legs"][0]["receipts"]["a"]
    assert observed["boundaryMs"] == 81 and observed["opacityLagMs"] is None


def isolated_travel(instant: int = 0) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    samples = [
        dict(ms=t, y=0 if t < 0 else min(100, instant + t))
        for t in range(-105, 316, 10)
    ]
    return samples, [dict(eventMs=0, ms=28, trusted=True, deltaMode=0, deltaY=100)]


def test_event_time_is_separate_from_receipt_and_preroll() -> None:
    trace, events = isolated_travel()
    result = event_wheel_progress(trace, events, delta=100, duration_ms=300)
    assert result["reason"] is None and not result["acceptanceEligible"]
    assert result["deliveryMs"] == 28
    assert result["t50Ms"] == [45, 55] and result["t90Ms"] == [85, 95]


@pytest.mark.parametrize("instant", [60, 100])
def test_already_crossed_first_frame_is_censored(instant: int) -> None:
    samples, events = isolated_travel(instant)
    result = event_wheel_progress(samples, events, delta=100, duration_ms=300)
    assert result["reason"] == "ambiguous-start" and result["t50Ms"] is None
    assert result["censored"]["t50Ms"] == [-5, 5]
    if instant == 60:
        assert result["t90Ms"] == [25, 35] and "t90Ms" not in result["censored"]
    else:
        assert result["t90Ms"] is None and result["censored"]["t90Ms"] == [-5, 5]


def test_event_trace_rejects_faults_without_receipt_time_fallback() -> None:
    trace, events = isolated_travel()

    def reason(samples: list[dict[str, Any]], inputs: list[dict[str, Any]]) -> str | None:
        result = event_wheel_progress(samples, inputs, delta=100, duration_ms=300)["reason"]
        assert result is None or isinstance(result, str)
        return result

    assert reason(trace, events * 2) == "invalid-receipt"
    for bad in (dict(trusted=False), dict(deltaMode=1), dict(deltaY=10), dict(ms=float("nan"))):
        assert reason(trace, [{**events[0], **bad}]) == "invalid-receipt"
    assert reason(trace, [dict(events[0], ms=-8)]) == "clock-order"
    assert reason(trace[5:], events) == "missing-preroll"
    assert reason(trace[:6] + trace[10:], events) == "missing-preroll"
    assert reason(trace[:12] + trace[16:], events) == "sample-gap"
    assert reason(trace[:-5], events) == "missing-boundary"
    assert reason(trace + trace, events) == "invalid-samples"
    assert reason([dict(s, y=0) for s in trace], events) == "no-window-travel"
    trace[4]["y"] = -10
    assert reason(trace, events) == "moving-baseline"


def test_event_trace_is_supplemental_and_never_overrides_scores() -> None:
    arms, options = fixture()
    for arm in arms.values():
        arm["inputs"] = arm["plannedInputs"] = [dict(ms=0, deltaY=100)]
        arm["events"] = [dict(type="wheel", ms=0, eventMs=-20, deltaY=100, trusted=True, deltaMode=0)]
    before = compare_wheel(arms, options)
    for arm in arms.values():
        arm["eventClockSamples"] = [dict(s, ms=s["ms"] - 20) for s in isolated_travel(100)[0]]
    after = compare_wheel(arms, options)
    for side in "abc":
        event = after["delivery"][side].pop("eventProgress")
        assert event["reason"] == "ambiguous-start"
    assert before == after


def test_gap_diagnostics_locate_delivery_and_threshold_without_repair() -> None:
    trace, events = isolated_travel()
    trace = [p for p in trace if not 25 < p["ms"] < 85]
    scroll = [dict(ms=30, eventMs=29, y=30, windowY=30, owner=dict(kind="document"))]
    result = event_wheel_progress(trace, events, delta=100, duration_ms=300, scroll_events=scroll)
    assert result["reason"] == "sample-gap"
    assert result["t50Ms"] is result["t90Ms"] is None
    diagnostic = result["observationDiagnostics"]
    assert diagnostic["gaps"] == [dict(
        intervalMs=[25, 85], durationMs=60, location="first-100ms",
        containsDelivery=True, observedThresholdCrossings=["t50Ms"],
    )]
    assert diagnostic["scrollEvents"]["firstAfterInputMs"] == 30
    assert diagnostic["scrollEvents"]["maxDispatchDelayMs"] == 1
    assert diagnostic["scrollEvents"]["ownerKinds"] == ["document"]
    assert not diagnostic["acceptanceEligible"]


def test_scroll_observations_do_not_promote_or_replace_raf_evidence() -> None:
    trace, events = isolated_travel()
    trace = [p for p in trace if not -5 < p["ms"] < 45]
    baseline = event_wheel_progress(trace, events, delta=100, duration_ms=300)
    observations: list[list[dict[str, Any]]] = [
        [dict(ms=10, eventMs=9, y=500, windowY=0, owner=dict(kind="element", id="nested"))],
        [dict(ms=float("nan"))],
    ]
    for scroll in observations:
        result = event_wheel_progress(trace, events, delta=100, duration_ms=300, scroll_events=scroll)
        diagnostic = result.pop("observationDiagnostics")
        baseline_without = {k: v for k, v in baseline.items() if k != "observationDiagnostics"}
        assert result == baseline_without
        assert result["reason"] == "sample-gap"
        assert diagnostic["gaps"][0]["location"] == "input-straddling"
    assert diagnostic["scrollEvents"]["status"] == "invalid"


def test_late_gap_is_distinguished_from_input_delivery() -> None:
    trace, events = isolated_travel()
    trace = [p for p in trace if not 155 < p["ms"] < 205]
    result = event_wheel_progress(trace, events, delta=100, duration_ms=300)
    gap, = result["observationDiagnostics"]["gaps"]
    assert gap["location"] == "later-response" and not gap["containsDelivery"]
    assert gap["observedThresholdCrossings"] == []
    assert result["reason"] == "sample-gap" and result["t50Ms"] is None


@pytest.mark.parametrize(
    ("variant", "expected"),
    [
        ("repeat", "overlapping-windows"),
        ("late", "separate-windows"),
        ("skipped", "different-positions"),
        ("coarse", "sample-gap"),
        ("duplicate", "sample-gap"),
    ],
)
def test_wheel_reference_windows_explain_without_rescoring(variant: str, expected: str) -> None:
    arms, options = fixture()
    for side in "abc":
        for i, sample in enumerate(arms[side]["samples"]):
            y = sample["y"]
            if 0 < i < 21:
                # Two stepped changes, with no assumed motion between samples.
                if side == "b" and variant == "late":
                    y = 0 if i < 8 else 50 if i < 10 else 100
                elif side == "b" and variant == "skipped":
                    y = 0 if i < 10 else 100
                else:
                    y = 0 if i < 5 else 50 if i < 10 else 100
            sample.update(top=sample["top"] + sample["y"] - y, y=y)
    b = arms["b"]["samples"]
    if variant == "coarse":
        del b[1:5]
    elif variant == "duplicate":
        b[5]["ms"] = b[4]["ms"]
    elif variant == "repeat":
        b[5]["ms"] += 4
        arms["b"].update(
            scrollEvents=[
                dict(ms=37, windowY=0, trusted=True, owner=dict(kind="document")),
                dict(ms=48, windowY=0, trusted=True, owner=dict(kind="element")),
                dict(ms=50, windowY=40, trusted=False, owner=dict(kind="document")),
                dict(ms=53, windowY=50, trusted=True, owner=dict(kind="document")),
            ],
            scrollEventsTruncated=True,
        )
    before = copy.deepcopy(arms)
    result = compare_wheel(arms, options)
    assert arms == before
    assert result["status"] == "unmeasurable"
    assert result["acceptanceEligible"] is False
    report = result["referenceScroll"]
    assert report["status"] == expected
    assert report["changes"]["a"] == 42
    if variant == "repeat":
        assert result["referenceJitter"]["scroll"] == pytest.approx(50 * 4 / 14)
        assert report["maxOffsetWindowsMs"] == {"a": [40, 50], "b": [40, 54]}
        peak = report["peak"]
        assert peak["ms"] == 50 and peak["max"] == result["referenceJitter"]["scroll"]
        assert peak["a"]["samples"] == [{"ms": 50, "y": 50}]
        assert peak["a"]["kind"] == "sample"
        assert peak["b"]["samples"] == [{"ms": 40, "y": 0}, {"ms": 54, "y": 50}]
        assert peak["b"]["kind"] == "interpolated"
        assert peak["b"]["gridPx"] == pytest.approx(50 * 10 / 14)
        assert peak["b"]["wheel"]["before"] == {"ms": 0, "deltaY": 50}
        assert peak["b"]["wheel"]["after"] == {"ms": 100, "deltaY": 50}
        assert peak["a"]["scroll"] == {"before": None, "after": None}
        assert peak["b"]["scroll"] == {
            "before": {"ms": 37, "windowY": 0}, "after": {"ms": 53, "windowY": 50}
        }
        assert peak["b"]["scrollEventsTruncated"] is True
    elif variant == "skipped":
        assert report["firstMismatch"]["index"] == 0
        assert report["firstMismatch"]["a"]["toPx"] == 50
        assert report["firstMismatch"]["b"]["toPx"] == 100
    elif variant == "late":
        assert report["firstMismatch"]["b"]["windowMs"] == [70, 80]
    # The candidate cannot determine the source diagnosis.
    arms["c"]["samples"][5]["y"] += 90
    assert compare_wheel(arms, options)["referenceScroll"] == report


def test_wheel_does_not_infer_reference_windows_after_a_delivery_fault() -> None:
    arms, options = fixture()
    arms["b"]["events"][1]["trusted"] = False
    result = compare_wheel(arms, options)
    assert "referenceScroll" not in result
    assert result["reason"] == "delivery-or-recording"
