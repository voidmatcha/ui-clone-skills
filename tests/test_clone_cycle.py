from copy import deepcopy
from hashlib import sha256
from math import exp
from typing import Any

import pytest

from ui_clone.fast.clone_cycle import (
    diagnose_frame,
    linear_wheel_proposal,
    progress_gap,
    repair_cycle,
    wheel_proposal,
)


def wheel(tau: float = 160, latency: float = 10) -> dict[str, Any]:
    return dict(
        samples=[
            dict(ms=t, y=640 * (1 - exp(-max(0, t - 200 - latency) / tau)))
            for t in range(64, 2150, 16)
        ],
        events=[dict(ms=204, eventMs=200, trusted=True, deltaY=640, deltaMode=0)],
        maxY=1600,
        receipt=sha256(f"{tau}-{latency}".encode()).hexdigest(),
    )


def test_separate_latency_from_damping() -> None:
    fit = wheel_proposal(wheel(), wheel(latency=55))
    assert fit and fit["tau"] == 160 and abs(fit["wheelScale"] - 1) < 0.001


def ramp(duration: int, delay: int, scale: float = 1) -> dict[str, Any]:
    trace = wheel(latency=delay)
    for sample in trace["samples"]:
        fraction = max(0, min(1, (sample["ms"] - 204 - delay) / duration))
        sample["y"] = round(640 * scale * fraction)
    return trace


def test_distinct_linear_response_is_a_duration_proposal() -> None:
    first, second = ramp(600, 1), ramp(600, 11)
    assert wheel_proposal(first, second) is None
    assert linear_wheel_proposal(first, second) == {"durationMs": 600, "wheelScale": 1.0}
    first, second = ramp(480, 3, 0.75), ramp(480, 17, 0.75)
    assert linear_wheel_proposal(first, second) == {"durationMs": 480, "wheelScale": 0.75}


@pytest.mark.parametrize(
    "defect",
    ["nonlinear", "ramp-edge", "missing", "clamp", "duplicate", "copied", "delayed",
     "duration", "scale", "overshoot", "untrusted", "jump", "tiny", "other-owner"],
)
def test_linear_proposal_requires_two_complete_matching_ramps(defect: str) -> None:
    first, second = ramp(600, 1), ramp(600, 12)
    if defect == "nonlinear":
        first, second = wheel(), wheel(latency=12)
    if defect == "ramp-edge":
        for sample in second["samples"]:
            if 0 < sample["y"] < 60:
                sample["y"] = 0
    if defect == "missing":
        del second["samples"][20:23]
    if defect == "clamp":
        second["maxY"] = 640
    if defect == "duplicate":
        second["receipt"] = first["receipt"].upper()
    if defect == "copied":
        second["samples"] = first["samples"]
    if defect == "delayed":
        second = ramp(600, 100)
    if defect == "duration":
        second = ramp(700, 9)
    if defect == "scale":
        second = ramp(600, 9, 1.1)
    if defect == "overshoot":
        second["samples"][-22]["y"] = 670
    if defect == "untrusted":
        second["events"][0]["trusted"] = False
    if defect == "jump":
        first, second = ramp(3, 5), ramp(3, 15)
    if defect == "tiny":
        first, second = ramp(600, 1, 0.1), ramp(600, 2, 0.1)
    if defect == "other-owner":
        second["samples"][14]["ownerY"] = 0
    assert linear_wheel_proposal(first, second) is None


@pytest.mark.parametrize(
    "defect",
    ["repeated", "gap", "linear", "clamped", "second-event", "variation", "native", "untrusted"],
)
def test_no_fit(defect: str) -> None:
    a, b = wheel(), wheel(latency=12)
    if defect == "gap":
        b["samples"] = [x for x in b["samples"] if not 200 < x["ms"] < 300]
    if defect == "repeated":
        b = a
    if defect == "clamped":
        b["maxY"] = 640
    if defect == "second-event":
        b["events"] *= 2
    if defect == "untrusted":
        b["events"][0]["trusted"] = False
    if defect == "variation":
        b = wheel(210)
    if defect == "native":
        b = wheel(1)
    if defect == "linear":
        for p in b["samples"]:
            p["y"] = min(640, max(0, p["ms"] - 200))
    assert wheel_proposal(a, b) is None


def test_observed_progress_only() -> None:
    left = dict(t50Ms=[10, 24], t90Ms=[83, 99])
    right = dict(t50Ms=[18, 38], t90Ms=[120, 130])
    assert progress_gap(left, right) == dict(t50Ms=0, t90Ms=21)
    for bad in (None, [1, 36], [1, float("nan")], [20, 10], ["0", 12]):
        assert progress_gap(left, dict(right, t50Ms=bad)) is None
    assert progress_gap(dict(left, reason="sample-gap"), right) is None


def test_frame_hypotheses() -> None:
    a: dict[str, Any] = dict(
        target=100,
        start=102,
        end=137,
        media=[[4, 2.1, False]],
        geometry=[dict(tag="h1", x=1, y=0, w=80, h=20, font="A", opacity=0)],
    )
    b = deepcopy(a)
    b.update(end=302, media=[[1, 0, True]], owner="#page")
    b["geometry"][0].update(font="B", opacity=1, x=3)
    assert diagnose_frame(a, a) == []
    assert set(diagnose_frame(a, b)) == {
        "font",
        "animation-state",
        "capture-clock",
        "layout",
        "video-phase",
        "video-playback",
        "scroll-owner",
    }


def test_early_loss_and_gaps_cannot_be_hidden_by_better_late_frame() -> None:
    def build(key: str, early: float, late: float) -> dict[str, Any]:
        return dict(
            site="https://example.org",
            profile="desktop",
            build=key * 64,
            actions={"wheel": True},
            errors=[],
            rows=[
                dict(
                    id=name,
                    group="timing",
                    ref="0" * 64,
                    ssim=ssim,
                    ae=0 if ssim == 1 else 2,
                    issues=[],
                )
                for name, ssim in (("wheel-100", early), ("wheel-500", late))
            ],
        )

    baseline = build("a", 1, 0.5)
    variants = {"first": build("b", 0.999, 1), "gap": build("c", 1, 1), "fixed": build("d", 1, 0.9)}
    variants["gap"]["rows"].pop(0)
    result = repair_cycle(baseline, [*variants, "extra"], variants.__getitem__)
    assert [a["decision"] for a in result["attempts"]] == ["REGRESSION", "HOLD", "IMPROVED"]
    assert result["retained"] == "d" * 64 and not result["acceptanceEligible"]
    assert repair_cycle(baseline, ["same"], lambda _: baseline)["attempts"][0]["decision"] == "HOLD"


def test_missing_startup_markup_blocks_rebuild_even_if_final_frame_matches() -> None:
    from ui_clone.fast.clone_cycle import check_startup_layers

    first = '<div id="pre" data-lab-retire="2400"></div>'
    second = '<aside data-lab-retire="3000"></aside>'
    assert not check_startup_layers(first, first.replace("2400", "1900"))
    for current in (
        "",
        first,
        first + first,
        second + first,
        first + "<!--" + second + "-->",
        first + "<script>" + second + "</script>",
    ):
        assert check_startup_layers(first + second, current) == ["startup-layer-inventory-changed"]
    assert check_startup_layers("<div data-loader></div>", "", marker="data-loader")
    with pytest.raises(ValueError):
        check_startup_layers("", "", marker="id")


def test_two_independent_wheel_receipts_required() -> None:
    a = wheel()
    b = deepcopy(a)
    assert wheel_proposal(a, b) is None
    b["receipt"] = "d" * 64
    assert wheel_proposal(a, b) is None
    b = wheel(latency=25)
    b["receipt"] = a["receipt"].upper()
    assert wheel_proposal(a, b) is None
    b.pop("receipt")
    assert wheel_proposal(a, b) is None


def test_build_identity_is_case_insensitive_across_multiple_repairs() -> None:
    def observation(build: str, score: float) -> dict[str, Any]:
        return dict(
            site="https://example.org",
            profile="desktop",
            build=build * 64,
            rows=[dict(group="time", id="100:r1", ref="e" * 64, ssim=score, ae=10, issues=[])],
            actions={},
            errors=[],
        )

    runs = {"one": observation("b", 0.8), "two": observation("A", 0.9)}
    result = repair_cycle(observation("a", 0.7), runs, runs.__getitem__)
    assert result["retained"] == "b" * 64
    last = result["attempts"][-1]
    assert last["decision"] == "HOLD" and last["summary"]["held"]
    assert "reused-build" in last["reasons"]


@pytest.mark.parametrize("mutate_retained_candidate", [False, True])
def test_repairs_compare_snapshots_despite_measurement_callback_mutation(
    mutate_retained_candidate: bool,
) -> None:
    def observation(build: str, score: float, ae: int) -> dict[str, Any]:
        return dict(
            site="https://example.org",
            profile="desktop",
            build=build * 64,
            rows=[dict(group="pose", id="hero", ref="e" * 64, ssim=score, ae=ae, issues=[])],
            actions={"wheel": True},
            distances={"t50Ms": 10},
            errors=[],
        )

    baseline = observation("a", 0.8, 100)
    improved = observation("b", 0.9, 90)
    external = improved if mutate_retained_candidate else baseline
    expected_build = external["build"]
    expected_before = deepcopy(external["rows"][0])
    worse = observation("c", 0.85 if mutate_retained_candidate else 0.6, 95 if mutate_retained_candidate else 300)

    def measure(name: str) -> dict[str, Any]:
        if name == "improved":
            return improved
        external["build"] = "d" * 64
        external["rows"][0].update(ssim=0.5, ae=400)
        return worse

    proposals = ["improved", "worse"] if mutate_retained_candidate else ["worse"]
    result = repair_cycle(baseline, proposals, measure)
    expected_decisions = ["IMPROVED", "REGRESSION"] if mutate_retained_candidate else ["REGRESSION"]
    assert [attempt["decision"] for attempt in result["attempts"]] == expected_decisions
    assert result["retained"] == expected_build
    assert result["acceptanceEligible"] is False
    last = result["attempts"][-1]
    assert last["previous"] == expected_build
    assert last["build"] == "c" * 64
    assert last["reasons"] == ["frame-loss:pose:hero:" + "e" * 64]
    assert last["rows"][0]["before"] == {
        key: expected_before[key] for key in ("ssim", "ae", "issues")
    }
    assert last["rows"][0]["after"] == {
        key: worse["rows"][0][key] for key in ("ssim", "ae", "issues")
    }
    assert external["build"] == "d" * 64
    assert external["rows"][0]["ssim"] == 0.5
    for record in (baseline, improved, worse):
        record["rows"][0]["issues"].append("changed-after-measurement")
    assert all(
        row[side]["issues"] == []
        for attempt in result["attempts"]
        for row in attempt["rows"]
        for side in ("before", "after")
    )


def test_reverse_delivery_does_not_prove_direction_or_target_response() -> None:
    from ui_clone.fast.clone_cycle import interaction_responses, response_differences

    def capture(y: float, owner: str = "window", color: str = "red") -> dict[str, dict[str, Any]]:
        def state(ms: float, pos: float, bg: str) -> dict[str, Any]:
            return dict(
                scrollOwners=[dict(owner=owner, y=pos)],
                target=dict(found=True, backgroundColor=bg),
                at=ms,
            )

        step = dict(
            name="wheel-reverse",
            before=state(0, 180, "green"),
            after=state(80, y, color),
            eventDelivery=[dict(type="wheel", trusted=True, deltaY=-120)],
        )
        return interaction_responses(dict(
            navigation=dict(transport="chromium-native", blocked=[], failedResources=[]),
            cycles=[dict(name="return", steps=[step])],
        ))

    first = capture(200)
    assert not response_differences(first, capture(232), capture(212))
    for changed in [
        capture(176),
        capture(180),
        capture(230, owner="#pane"),
        capture(212, color="green"),
    ]:
        assert response_differences(first, first, changed) == [
            "different-response:return-wheel-reverse"
        ]
    assert response_differences(first, capture(0), first) == [
        "variable-reference:return-wheel-reverse"
    ]
    assert response_differences(first, first, {}) == ["missing-step:return-wheel-reverse"]
    assert response_differences({}, {}, {}) == ["empty-probe"]
    with pytest.raises(ValueError):
        capture(float("nan"))


def test_common_missing_return_different_wheel_and_reordered_steps_cannot_disappear() -> None:
    from ui_clone.fast.clone_cycle import RETURN_STEPS, response_differences

    original = {
        k: dict(movement=[], ownerChange=False, targetChanges=[], input={"count": 3})
        for k in RETURN_STEPS
    }
    missing = dict(list(original.items())[:6])
    flags = response_differences(missing, missing, missing, expected_steps=RETURN_STEPS)
    assert flags == sorted("missing-step:" + k for k in RETURN_STEPS[6:])
    changed = dict(reversed(deepcopy(original).items()))
    changed["return-wheel-fast"]["input"] = {"count": 2}
    assert response_differences(original, original, changed, expected_steps=RETURN_STEPS) == [
        "different-step-order", "different-input:return-wheel-fast",
    ]


def test_matching_reload_offset_does_not_clear_later_wheel_drift() -> None:
    from ui_clone.fast.clone_cycle import reload_differences

    def visit(initial: int, after: int | None, kind: str = "reload") -> dict[str, Any]:
        nav = dict(type=kind, timeOrigin=100, x=0, y=initial)
        steps = [] if after is None else [
            dict(name="wheel-reverse", after=dict(navigation=dict(nav, y=after)))
        ]
        return dict(
            navigation=dict(transport="chromium-native", blocked=[], failedResources=[]),
            cycles=[dict(name="return", navigation=nav, steps=steps)],
        )

    original = visit(0, 0)
    assert reload_differences(original, original, visit(984, None)) == [
        "different-reload:restored-position", "unresolved-reload:after-reverse",
    ]
    assert reload_differences(original, original, visit(0, 720)) == [
        "different-reload:after-reverse",
    ]
    assert reload_differences(original, visit(17, 0), original) == [
        "variable-reference:restored-position",
    ]
    assert len(reload_differences(original, original, visit(0, 0, "back_forward"))) == 2
    assert not reload_differences(original, original, original)
    for change in [
        {"failedResources": [{"type": "stylesheet", "reason": "HTTP 404"}]},
        {"blocked": ["https://other.example/"]},
        {"transport": "synthetic"},
        {},
    ]:
        invalid = visit(0, 0)
        if change:
            invalid["navigation"].update(change)
        else:
            del invalid["navigation"]
        for arms in [(original, original, invalid), (invalid, original, original)]:
            assert reload_differences(*arms) == [
                "unresolved-reload:restored-position", "unresolved-reload:after-reverse",
            ]


@pytest.mark.parametrize(
    "override",
    [
        {"start": 230, "end": 235},
        {"start": 118, "end": 145},
        {"start": 95},
        {"end": 151},
        {"start": 96, "end": 147},
        {"target": 190, "start": 190, "end": 212},
        {"target": None},
        {"target": float("inf"), "start": float("inf"), "end": float("inf")},
        {"target": "100"},
        {"end": None},
        {"start": True},
        {"end": 100},
    ],
)
def test_missed_or_unrelated_capture_windows_remain_uncertain(override: dict[str, Any]) -> None:
    original = dict(target=100, start=102, end=137)
    candidate = {**original, **override}
    assert "capture-clock" in diagnose_frame(original, candidate)
    assert "capture-clock" in diagnose_frame(candidate, original)


def test_shared_delay_does_not_restore_the_requested_sample() -> None:
    late = dict(target=100, start=230, end=235)
    assert diagnose_frame(late, late) == ["capture-clock"]
    assert diagnose_frame({}, {}) == []
    assert diagnose_frame(dict(target=None), dict(target=None)) == []
    zero = dict(target=0, start=0, end=20)
    assert diagnose_frame(zero, zero) == []
    assert diagnose_frame(zero, {}) == ["capture-clock"]
    assert diagnose_frame(dict(zero, target=False), zero) == ["capture-clock"]


def test_capture_windows_use_inclusive_observed_bounds() -> None:
    a = dict(target=100, start=96, end=146)
    b = dict(target=100, start=117, end=150)
    assert diagnose_frame(a, b) == []
