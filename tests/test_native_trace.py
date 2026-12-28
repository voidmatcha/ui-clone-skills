"""Native response comparisons remain supplemental even on identical inputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import native_trace as trace


def fixture(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    args = [
        "https://ref.test",
        "http://impl.test",
        "--selector",
        "#box",
        "--width",
        "16",
        "--height",
        "16",
        "--wheel=200",
        "--duration-ms",
        "400",
        "--out",
        str(tmp_path),
    ]
    plan = trace.parse_plan(args)
    rows: dict[str, Any] = {}
    for side in trace.SIDES:
        initial = {
            "identity": {"tag": "CANVAS"},
            "hoverIdentity": None,
            "fonts": "loaded",
            "visibility": "visible",
        }
        before = dict.fromkeys(trace.FIELDS, 0.0)
        frames = []
        for t in range(20, 421, 20):
            # Both reach -200, but the candidate jumps at input.
            y = -200 if side == "c" else -min(t / 2, 200)
            frames.append({**before, "top": y, "t": t + 10, "visibleBox": True})
        event = {"t": 10, "type": "wheel", "trusted": True, "mode": 0, "delta": 200, "x": 8, "y": 8}
        step = {
            "problems": [],
            "before": {**before, "t": 2},
            "frames": frames,
            "events": [event],
            "shots": {"active": [170, 210], "end": [410, 440]},
        }
        rows[side] = {
            "initial": initial,
            "destination": args[0],
            "problems": [],
            "idle": [0, 1],
            "steps": [step],
        }
        for name in ("idle", "0-active", "0-end"):
            image = Image.new("RGB", (16, 16))
            image.putpixel((1, 1), (255, 255, 255))
            if name == "0-active" and side == "c":
                image.putpixel((2, 2), (255, 0, 0))
            image.save(tmp_path / f"{side}-{name}.png")
    return plan, rows


def test_identical_endpoints_do_not_hide_a_jump(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    report = trace.summarize(plan, rows)
    assert report["status"] == "recorded" and report["acceptanceEligible"] is False
    assert report["diagnosticOnly"] and "pass" not in report
    step = report["steps"][0]
    assert step["response"]["c"]["changedPixelsFromPrevious"] == {"active": 1, "end": 0}
    assert step["active"]["pixels"]["pairs"]["ac"]["ae"] == 1 and step["end"]["pixels"]["exact"]
    trajectory = step["trajectory"]["top"]
    pair = trajectory["pairs"]["ac"]
    assert pair["startError"] == pair["endError"] == 0
    assert pair["worstInteriorError"] == 190 and pair["maxSpeedErrorPerSecond"] == 9500
    assert trajectory["timing"]["a"]["firstCrossingMs"]["50"] == 200
    assert trajectory["timing"]["c"]["firstCrossingMs"]["50"] == 20
    assert "firstCrossingMs" not in step["trajectory"]["scroll"]["timing"]["a"]
    assert "easing" in step["hints"][0]["inspect"]
    assert "fixed scrollY" in step["hints"][1]["inspect"]
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize(
    "bad",
    [
        "mode",
        "delta",
        "trusted",
        "x",
        "type",
        "gap",
        "late",
        "early",
        "missing",
        "extra",
        "short",
        "before",
        "idle",
        "hidden",
        "destination",
        "identity",
    ],
)
def test_missing_or_incomparable_evidence_stays_incomplete(tmp_path: Path, bad: str) -> None:
    plan, rows = fixture(tmp_path)
    step = rows["b"]["steps"][0]
    if bad == "gap":
        del step["frames"][2:9]
    elif bad == "short":
        del step["frames"][-2:]
    elif bad == "late":
        step["shots"]["active"][1] += 120
    elif bad == "early":
        step["shots"]["active"][0] -= 10
    elif bad == "before":
        step["before"]["t"] = -100
    elif bad == "missing":
        step["events"].clear()
    elif bad == "extra":
        step["events"] *= 2
    elif bad == "idle":
        (tmp_path / "c-idle.png").unlink()
    elif bad == "hidden":
        rows["b"]["initial"]["visibility"] = "hidden"
    elif bad == "identity":
        rows["b"]["initial"]["identity"] = {}
    elif bad == "destination":
        rows["b"]["destination"] = "https://different.test"
    else:
        step["events"][0][bad] = None
    result = trace.summarize(plan, rows)
    assert result["status"] == "incomplete"
    assert result["problems"] or result["steps"][0]["problems"]
    assert result["acceptanceEligible"] is False


def test_hover_requires_entry_and_exit_on_input_clock(tmp_path: Path) -> None:
    from copy import deepcopy

    plan, rows = fixture(tmp_path)
    plan.update(hover="#button", wheel=None)
    for row in rows.values():
        row["initial"]["point"] = [4, 4]
        event = row["steps"][0]["events"][0]
        event.update(type="pointermove", x=4, y=4, hit=True)
        exit_step = deepcopy(row["steps"][0])
        exit_step["events"][0].update(t=510, x=8, y=8, hit=False)
        exit_step["before"]["t"] = 505
        row["steps"].append(exit_step)
    assert not trace._validate_step(plan, 0, rows) and not trace._validate_step(plan, 1, rows)
    rows["c"]["initial"]["point"] = [6, 4]
    rows["c"]["steps"][0]["events"][0]["x"] = 6
    assert "hover point" in trace._validate_step(plan, 0, rows)[0]
    plan["hoverPoint"] = [6, 4]
    assert len(trace._validate_step(plan, 0, rows)) == 2
    assert not trace._validate_step(plan, 1, rows)
    rows["b"]["steps"][1]["events"][0]["hit"] = True
    assert "exit" in trace._validate_step(plan, 1, rows)[0]


@pytest.mark.parametrize(
    "extra",
    [
        [],
        ["--wheel=0"],
        ["--wheel=1,2", "--hover", "#a"],
        ["--wheel=22", "--pointer", "1440,0"],
        ["--wheel=22", "--hover-at", "1,2"],
        ["--hover", "#a", "--hover-at", "12,900"],
        ["--hover", "#a", "--hover-at", "1.5,2"],
        ["--hover", "#a", "--hover-at", "0,0"],
        ["--hover", "  "],
        ["--wheel=1", "--active-ms", "1900"],
    ],
)
def test_input_bounds(extra: list[str]) -> None:
    with pytest.raises(SystemExit):
        trace.parse_plan(
            ["https://ref.test", "http://impl.test", "--selector", "#a", "--out", "never", *extra]
        )


def test_existing_output_is_preserved(tmp_path: Path) -> None:
    assert (
        trace.main(
            [
                "https://ref.test",
                "http://impl.test",
                "--selector",
                "#a",
                "--out",
                str(tmp_path),
                "--wheel=-400",
            ]
        )
        == 2
    )
    assert not list(tmp_path.iterdir())


def test_page_errors_and_candidate_identity_changes_preserve_observations(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    rows["a"]["pageErrors"] = ["analytics callback"]
    rows["c"]["initial"]["identity"]["id"] = "surface"
    report = trace.summarize(plan, rows)
    assert len(report["warnings"]) == 2
    assert report["steps"][0]["trajectory"]["top"]["pairs"]["ac"]["worstInteriorError"] > 0
    assert not report["acceptanceEligible"]


def test_late_screenshot_does_not_discard_independent_geometry(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    rows["a"]["steps"][0]["shots"]["active"][1] += 200
    report = trace.summarize(plan, rows)
    assert report["status"] == "incomplete"
    step = report["steps"][0]
    assert not step["active"]["timingValid"]
    assert "easing" in step["hints"][0]["inspect"]
    assert "changedPixelsFromPrevious" not in step["response"]["c"]


def test_alignment_requires_document_and_nested_scroll_match(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    plan.update(hover="#hit", alignHover=True)
    for row in rows.values():
        row["initial"]["offsets"] = [[0, 800], [0, 10]]
        row["steps"] *= 2
    rows["c"]["initial"]["offsets"][1][1] = 400
    report = trace.summarize(plan, rows)
    assert "alignment" in report["problems"][0]
    assert report["status"] == "incomplete"


def test_sparse_observations_cannot_be_reported_as_continuous_motion(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    del rows["a"]["steps"][0]["frames"][2:9]
    report = trace.summarize(plan, rows)
    step = report["steps"][0]
    assert report["status"] == "incomplete" and "trajectory" not in step
    assert step["response"]["a"]["lastObserved"]["top"] == -200
    assert step["response"]["a"]["maxFrameGapMs"] == 160
    assert step["response"]["a"]["lastObservedMs"] == 420


def test_change_on_only_one_side_is_identified_without_scoring(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    step = trace.summarize(plan, rows)["steps"][0]
    assert step["hints"][-1]["changedPixels"] == {"a": 0, "b": 0, "c": 1}
    assert step["hints"][-1]["phase"] == "active"


def test_latest_pre_input_frame_binds_the_start_and_speed(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    step = rows["a"]["steps"][0]
    step["before"].update(t=-80, top=42)
    step["frames"].insert(0, {**step["before"], "t": 9, "top": 0})
    result = trace.summarize(plan, rows)["steps"][0]
    assert result["response"]["a"]["beforeMs"] == -1
    assert result["trajectory"]["top"]["pairs"]["ab"]["startError"] == 0
    assert result["trajectory"]["top"]["pairs"]["ab"]["maxSpeedErrorPerSecond"] == 0


def test_gap_across_delivery_is_not_split_into_two_short_gaps(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    step = rows["a"]["steps"][0]
    step["before"]["t"] = -80
    result = trace.summarize(plan, rows)["steps"][0]
    assert result["response"]["a"]["maxFrameGapMs"] == 110
    assert "trajectory" not in result
    assert "across input" in result["problems"][0]


@pytest.mark.parametrize("counter,baseline", [(None, 0), (1, 80), (0, 0)])
def test_coarse_clock_does_not_move_start_to_post_wheel_frame(
    tmp_path: Path, counter: int | None, baseline: int
) -> None:
    plan, rows = fixture(tmp_path)
    data = rows["a"]["steps"][0]
    data["frames"].insert(0, {**data["frames"][0], "t": 10, "top": 80})
    if counter is not None:
        data["events"][0]["framesBefore"] = counter
    result = trace.summarize(plan, rows)["steps"][0]
    assert result["response"]["a"]["before"]["top"] == baseline
    assert result["scrollMotion"]["a"]["channels"]["top"]["parameters"]["from"] == baseline


@pytest.mark.parametrize("webgl,warned", [
    ({"renderer": "ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device))", "software": True}, True),
    ({"renderer": None, "software": True}, True),
    ({"renderer": "ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro)", "software": False}, False),
    ({"renderer": None, "software": None}, False),
    (None, False),
])
def test_software_webgl_is_named_without_changing_the_result(tmp_path: Path, webgl: Any, warned: bool) -> None:
    plan, rows = fixture(tmp_path)
    report = trace.summarize(plan, rows)
    before = (report["status"], list(report["problems"]), len(report["warnings"]))
    trace.note_renderer(report, webgl)
    assert (report["status"], report["problems"]) == before[:2]
    assert report["webgl"] == webgl
    assert len(report["warnings"]) - before[2] == int(warned)


def observed_plan(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    plan, rows = fixture(tmp_path)
    plan.update(observe=[".caption", ".project"], wheelTarget=".deck")
    for row in rows.values():
        row["initial"]["wheelIdentity"] = {"tag": "SECTION", "role": "region"}
        step = row["steps"][0]
        step["events"][0]["hit"] = True
        for frame in [step["before"], *step["frames"]]:
            name = "home" if frame["t"] < 100 else "first" if frame["t"] < 250 else "next"
            frame["signals"] = [{"text": "Play tape"}, {"href": "/" + name}]
    return plan, rows


def test_canvas_sequence_finds_wrong_middle_project_even_with_same_end(tmp_path: Path) -> None:
    plan, rows = observed_plan(tmp_path)
    rows["c"]["steps"][0]["frames"][6]["signals"][1]["href"] = "/other"
    report = trace.summarize(plan, rows)
    assert report["status"] == "recorded"
    assert not report["acceptanceEligible"]
    caption, project = report["steps"][0]["observations"]
    assert caption["order"] == "unchanged"
    assert project["order"] == "different"
    assert project["sequences"]["c"][-1]["value"] == {"href": "/next"}
    assert project["sequences"]["c"][2]["ms"] == 140


def test_same_order_preserves_delay_and_reference_variation(tmp_path: Path) -> None:
    plan, rows = observed_plan(tmp_path)
    rows["c"]["steps"][0]["frames"][4]["signals"][1]["href"] = "/home"
    result = trace.summarize(plan, rows)["steps"][0]["observations"][1]
    assert result["order"] == "same-order"
    assert [result["sequences"][s][1]["ms"] for s in trace.SIDES] == [100, 100, 120]
    rows["b"]["steps"][0]["frames"][8]["signals"][1]["href"] = "/alternate"
    assert trace.summarize(plan, rows)["steps"][0]["observations"][1]["order"] == "reference-varies"


@pytest.mark.parametrize("bad", ["missed-wheel", "gapped", "missing", "ambiguous", "late-png"])
def test_observation_requires_trusted_evidence(tmp_path: Path, bad: str) -> None:
    plan, rows = observed_plan(tmp_path)
    step = rows["c"]["steps"][0]
    if bad == "missed-wheel":
        step["events"][0]["hit"] = False
    elif bad == "gapped":
        del step["frames"][2:12]
    elif bad == "missing":
        del step["frames"][9]["signals"]
    elif bad == "ambiguous":
        step["frames"][10]["signals"][0] = None
    else:
        step["shots"]["end"][1] += 500
    report = trace.summarize(plan, rows)
    assert report["status"] == "incomplete"
    if bad == "late-png":
        assert report["steps"][0]["observations"][1]["order"] == "same-order"
    else:
        assert "observations" not in report["steps"][0]


def test_reviewed_wheel_target_and_observer_bounds() -> None:
    base = ["https://ref.test", "http://impl.test", "--selector", "canvas", "--out", "never"]
    flags = ["--wheel=200", "--wheel-target", ".deck", "--observe", ".name"]
    assert trace.parse_plan(base + flags)["observe"] == [".name"]
    for extra in (["--hover", "a", "--wheel-target", "b"], flags + ["--observe", " "],
                  flags + ["--observe", ".name"], flags + ["--observe", "b", "--observe", "c", "--observe", "d"]):
        with pytest.raises(SystemExit):
            trace.parse_plan(base + extra)


def test_observation_keeps_immediate_post_input_state_on_coarse_clock(tmp_path: Path) -> None:
    plan, rows = observed_plan(tmp_path)
    step = rows["c"]["steps"][0]
    step["events"][0]["framesBefore"] = 1
    step["frames"][:0] = [
        {**step["before"], "t": 10, "signals": [{"text": text}, {"href": "/home"}]}
        for text in ("Play tape", "Wrong tape")
    ]
    caption = trace.summarize(plan, rows)["steps"][0]["observations"][0]
    assert caption["order"] == "different"
    assert caption["sequences"]["c"][1] == {"ms": 0, "value": {"text": "Wrong tape"}}


def test_faster_png_is_opt_in_and_keeps_the_capture_deadline(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    assert plan["fastPng"] is False
    args = [plan["reference"], plan["candidate"], "--selector", "#box", "--wheel=200",
            "--fast-png", "--out", str(tmp_path)]
    plan["fastPng"] = trace.parse_plan(args)["fastPng"]
    result = trace.summarize(plan, rows)
    assert result["pngEncoding"] == "cdp-optimize-for-speed"
    assert result["status"] == "recorded"
    rows["a"]["steps"][0]["shots"]["active"][1] = 271
    result = trace.summarize(plan, rows)
    assert result["status"] == "incomplete"
    assert result["steps"][0]["active"]["timingValid"] is False
    assert not result["acceptanceEligible"]


@pytest.mark.parametrize("end", [271, float("nan"), float("inf"), 169])
def test_native_clock_flags_only_the_invalid_capture(tmp_path: Path, end: float) -> None:
    plan, rows = fixture(tmp_path)
    rows["b"]["steps"][0]["shots"]["active"][1] = end
    result = trace.summarize(plan, rows)
    assert result["status"] == "incomplete"
    screen = result["steps"][0]["active"]
    assert screen["invalidTimingSides"] == ["b"]
    assert not screen["timingValid"]
    assert result["steps"][0]["end"]["invalidTimingSides"] == []


def test_native_capture_budget_includes_wakeup_and_write(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    rows["c"]["steps"][0]["shots"]["active"] = [185, 270]
    result = trace.summarize(plan, rows)
    assert result["status"] == "recorded"
    assert result["steps"][0]["active"]["captureTimingMs"]["c"] == {
        "startDelay": 15, "duration": 85, "remaining": 0,
    }


@pytest.mark.parametrize("broken", [None, [170], [170, None], [True, 210], "ab", [170, 180, 190]])
def test_bad_receipt_preserves_other_frames(tmp_path: Path, broken: Any) -> None:
    plan, rows = fixture(tmp_path)
    rows["b"]["steps"][0]["shots"]["active"] = broken
    report = trace.summarize(plan, rows)
    step = report["steps"][0]
    assert report["status"] == "incomplete"
    assert step["active"]["invalidTimingSides"] == ["b"]
    assert step["active"]["captureIntervalsMs"]["b"] is None
    assert step["end"]["timingValid"] and "trajectory" in step
    assert "changedPixelsFromPrevious" not in step["response"]["c"]
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("side", ["b", "c"])
def test_unsampled_short_state_does_not_prove_a_different_order(tmp_path: Path, side: str) -> None:
    plan, rows = observed_plan(tmp_path)
    for row in rows.values():
        for frame in row["steps"][0]["frames"]:
            if 100 <= frame["t"] < 150:
                frame["signals"][1]["href"] = "/brief"
    frames = rows[side]["steps"][0]["frames"]
    for frame in frames[4:6]:
        frame["signals"][1]["href"] = "/home"
    order = "reference-varies" if side == "b" else "different"
    assert trace.summarize(plan, rows)["steps"][0]["observations"][1]["order"] == order
    del frames[4:6]
    report = trace.summarize(plan, rows)
    assert report["status"] == "recorded"
    caption, project = report["steps"][0]["observations"]
    assert caption["order"] == "unchanged"
    assert project["order"] == "unresolved-sampling"
    assert project["samplingGap"] == {"side": side, "fromMs": 80, "toMs": 140}


@pytest.mark.parametrize("bad", [None, [2, 1], [0, float("nan")]])
def test_idle_interval_cannot_silently_validate_pixels(tmp_path: Path, bad: Any) -> None:
    plan, rows = fixture(tmp_path)
    rows["a"]["idle"] = bad
    report = trace.summarize(plan, rows)
    assert report["status"] == "incomplete"
    assert "a: invalid idle screenshot interval" in report["problems"]
    assert "trajectory" in report["steps"][0]
    assert "changedPixelsFromPrevious" not in report["steps"][0]["response"]["a"]
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("repeat", [False, True])
def test_gap_must_be_between_the_right_states(tmp_path: Path, repeat: bool) -> None:
    plan, rows = observed_plan(tmp_path)
    for side, row in rows.items():
        step = row["steps"][0]
        for frame in [step["before"], *step["frames"]]:
            t = frame["t"] - 10
            if repeat:
                value = "B" if t == 100 or 240 <= t < 340 else "C" if t >= 340 else "A"
            elif side == "c":
                value = "A" if t < 60 else "C"
            else:
                value = "A" if t < 100 else "B" if t < 160 else "C"
            frame["signals"][1] = {"text": value}
    del rows["c"]["steps"][0]["frames"][4:5 if repeat else 7]
    project = trace.summarize(plan, rows)["steps"][0]["observations"][1]
    assert project["order"] == ("unresolved-sampling" if repeat else "different")


def test_regular_cadence_does_not_hide_a_one_frame_flash(tmp_path: Path) -> None:
    plan, rows = observed_plan(tmp_path)
    for frame in rows["c"]["steps"][0]["frames"]:
        frame["t"] += 4
    rows["c"]["steps"][0]["frames"][5]["signals"][0]["text"] = "flash"
    caption = trace.summarize(plan, rows)["steps"][0]["observations"][0]
    assert caption["order"] == "different"
    assert "samplingGap" not in caption


def test_optional_input_spacing_is_bounded_and_opt_in() -> None:
    args = ["https://ref.test", "https://impl.test", "--selector", "#box", "--wheel=10,20", "--out", "probe"]
    assert trace.parse_plan(args)["inputGapMs"] == 0
    assert trace.parse_plan([*args, "--input-gap-ms", "500"])["inputGapMs"] == 500
    for invalid in ("-1", "2001"):
        with pytest.raises(SystemExit):
            trace.parse_plan([*args, "--input-gap-ms", invalid])


def test_idle_pixels_cannot_be_observed_after_the_first_event(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    rows["a"]["idle"] = [4, 11]
    report = trace.summarize(plan, rows)
    assert report["status"] == "incomplete"
    assert "a: idle screenshot overlaps input" in report["problems"]
    assert "trajectory" in report["steps"][0]
    assert "changedPixelsFromPrevious" not in report["steps"][0]["response"]["a"]


def test_two_individually_in_budget_screens_must_not_overlap(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    plan["activeMs"] = 300
    for row in rows.values():
        row["steps"][0]["shots"]["active"] = [310, 410]
    assert trace.summarize(plan, rows)["status"] == "recorded"
    rows["b"]["steps"][0]["shots"]["end"][0] = 408
    report = trace.summarize(plan, rows)
    assert report["status"] == "incomplete"
    step = report["steps"][0]
    assert step["end"]["timingFailures"] == {"b": "overlapping-captures"}
    assert "changedPixelsFromPrevious" not in step["response"]["b"]


def test_consistent_early_inputs_cannot_skip_a_reviewed_gap(tmp_path: Path) -> None:
    import copy

    plan, rows = fixture(tmp_path)
    plan.update(wheel=[200, 200], inputGapMs=100)
    for row in rows.values():
        step = copy.deepcopy(row["steps"][0])
        for entry in [step["before"], *step["frames"], *step["events"]]:
            entry["t"] += 500
        step["shots"] = {"active": [670, 710], "end": [910, 940]}
        row["steps"].append(step)
    assert not trace._validate_step(plan, 1, rows)
    plan["inputGapMs"] = 105
    assert len(trace._validate_step(plan, 1, rows)) == 3
    plan["inputGapMs"] = 0
    rows["b"]["steps"][0]["shots"]["end"][1] = 511
    assert "b: previous screenshot overlaps input" in trace._validate_step(plan, 1, rows)


@pytest.mark.parametrize("bounds,reason", [
    ([1650, 1720], "late-start"),
    ([172, 278], "capture-duration"),
    ([173, 272], "combined-delay"),
    ([160, 200], "early-start"),
    ([186, 185], "invalid-interval"),
])
def test_timing_diagnosis_keeps_original_pixels_and_deadline(
    tmp_path: Path, bounds: list[int], reason: str
) -> None:
    plan, rows = fixture(tmp_path)
    rows["c"]["steps"][0]["shots"]["active"] = bounds
    report = trace.summarize(plan, rows)
    assert report["status"] == "incomplete"
    screen = report["steps"][0]["active"]
    assert screen["timingFailures"] == {"c": reason}
    assert screen["pixels"]["pairs"]["ac"]["ae"] == 1
    assert screen["captureTimingMs"]["c"]["remaining"] == 270 - bounds[1]


@pytest.mark.parametrize("source_jump", [False, True])
def test_between_grid_excursion_uses_both_repeats_and_exposes_brackets(
    tmp_path: Path, source_jump: bool
) -> None:
    plan, rows = fixture(tmp_path)
    for side in trace.SIDES:
        frames = rows[side]["steps"][0]["frames"]
        # All three visits agree at every regular 20 ms tick on the left axis.
        if side == "c":
            frames.insert(1, {**frames[0], "t": 42.5, "left": 85})
        if side == "b" and source_jump:
            frames.insert(4, {**frames[3], "t": 100, "left": -90})
    result = trace.summarize(plan, rows)
    step = result["steps"][0]
    left = step["trajectory"]["left"]
    assert left["pairs"]["ac"]["worstInteriorError"] == 0
    peak = left["betweenGrid"]
    assert peak["atMs"] == 32.5
    assert peak["gridMax"] == 0 and peak["bothCandidateErrorsAtLeast"] == 85
    assert peak["repeatMax"] == (90 if source_jump else 0)
    assert peak["bracketGap"] == 85
    assert peak["samples"]["a"] == {"value": 0, "bracketMs": [20, 40], "bracketValues": [0, 0]}
    assert peak["samples"]["c"] == {
        "value": 85, "bracketMs": [32.5, 32.5], "bracketValues": [85, 85]
    }
    hints = [h for h in step["hints"] if h.get("field") == "left"]
    assert len(hints) == (0 if source_jump else 1)
    assert result["status"] == "recorded" and result["acceptanceEligible"] is False
    json.dumps(result, allow_nan=False)


def test_between_grid_excludes_late_frames_and_shows_the_pre_input_anchor(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    frames = rows["c"]["steps"][0]["frames"]
    frames.insert(0, {**frames[0], "t": 15, "width": 40})
    frames[-1]["left"] = 999  # Outside the measured duration.
    trajectory = trace.summarize(plan, rows)["steps"][0]["trajectory"]
    assert "betweenGrid" not in trajectory["left"]
    assert "betweenGrid" not in trajectory["opacity"]
    peak = trajectory["width"]["betweenGrid"]
    assert peak["atMs"] == 5
    assert peak["samples"]["a"] == {
        "value": 0, "bracketMs": [0, 20], "bracketValues": [0, 0], "beforeMs": -8
    }


def test_between_grid_does_not_combine_mismatches_at_unrelated_times(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    for side, index in (("a", 1), ("b", 4)):
        frames = rows[side]["steps"][0]["frames"]
        frames.insert(index, {**frames[index], "t": frames[index]["t"] - 10, "width": 50})
    trajectory = trace.summarize(plan, rows)["steps"][0]["trajectory"]
    assert "betweenGrid" not in trajectory["width"]


def test_same_jump_with_different_frame_times_is_not_a_repair_hint(tmp_path: Path) -> None:
    plan, rows = fixture(tmp_path)
    for side in trace.SIDES:
        frames = rows[side]["steps"][0]["frames"]
        for frame in frames:
            frame["left"] = 100
        if side == "c":
            frames.insert(0, {**frames[0], "t": 11})
    step = trace.summarize(plan, rows)["steps"][0]
    peak = step["trajectory"]["left"]["betweenGrid"]
    assert peak["bothCandidateErrorsAtLeast"] == 95
    assert not any(h.get("field") == "left" for h in step["hints"])
    assert peak["bracketGap"] == 0
    assert peak["samples"]["a"]["bracketValues"] == [0, 100]
