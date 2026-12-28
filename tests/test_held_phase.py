"""Sparse frame alignment must not explain static, permuted or unstable motion."""

from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.held_phase import diagnose


def pair(same: bool) -> dict[str, Any]:
    return {
        "ssim": 1.0 if same else 0.5,
        "diffFraction": 0.0 if same else 0.3,
        "changedPixels": 0 if same else 100,
    }


def trial(ref: list[int], impl: list[int]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    frames = {}
    rows = []
    for index, (left, right) in enumerate(zip(ref, impl, strict=True)):
        shots = {}
        for name, state in (("ref-1", left), ("ref-2", left), ("impl-1", right), ("impl-2", right)):
            file = f"{name}-{index}.png"
            frames[file] = state
            shots[name] = {"file": file}
        rows.append(
            {
                "moment": f"intro {index * 200} ms",
                "problems": [],
                "visits": shots,
                "samePage": {"reference": pair(True), "implementation": pair(True)},
            }
        )
    return rows, frames


def run(ref: list[int], impl: list[int], **changes: Any) -> dict[str, Any]:
    rows, frames = trial(ref, impl)
    for key, value in changes.items():
        if key == "unstable":
            rows[value]["samePage"]["reference"] = pair(False)
        if key == "problem":
            rows[value]["problems"] = ["a film did not seek"]
    result = diagnose(rows, True, lambda a, b: pair(frames[str(a)] == frames[str(b)]))
    assert result["diagnosticOnly"] is True and result["acceptanceEligible"] is False
    return result


def test_constant_offset_requires_the_same_mapping_at_several_times() -> None:
    result = run(list(range(6)), [-1, 0, 1, 2, 3, 4])
    assert result["status"] == "constant-offset"
    assert result["implementationOffsetMs"] == 200
    assert result["matchedSamples"] == 5


def test_identical_changing_sequences_have_zero_offset() -> None:
    assert run(list(range(6)), list(range(6)))["status"] == "aligned-at-sampled-times"


@pytest.mark.parametrize(
    ("reference", "implementation"),
    [
        ([1] * 6, [1] * 6),
        (list(range(6)), [0, 2, 1, 3, 5, 4]),
        (list(range(6)), [0] * 6),
        ([0, 1, 0, 1, 0, 1], [1, 0, 1, 0, 1, 0]),
        (list(range(6)), [0, 1, 2, 9, 9, 9]),
    ],
)
def test_static_shuffled_periodic_and_partial_matches_do_not_establish_an_offset(
    reference: list[int], implementation: list[int]
) -> None:
    assert run(reference, implementation)["status"] in ("unresolved", "ambiguous")


@pytest.mark.parametrize("field", ["unstable", "problem"])
def test_one_unreliable_repeat_or_receipt_blocks_the_timeline(field: str) -> None:
    assert run(list(range(6)), [-1, 0, 1, 2, 3, 4], **{field: 2})["status"] == "unresolved"


def test_sparse_samples_and_unseeded_visits_remain_unresolved() -> None:
    rows, frames = trial(list(range(3)), [-1, 0, 1])

    def compare(a: Path, b: Path) -> dict[str, Any]:
        return pair(frames[str(a)] == frames[str(b)])

    assert diagnose(rows, True, compare)["status"] == "unresolved"
    rows, frames = trial(list(range(6)), [-1, 0, 1, 2, 3, 4])
    assert diagnose(rows, False, compare)["status"] == "unresolved"


def test_both_repeated_visits_must_support_every_cross_time_match() -> None:
    rows, frames = trial(list(range(6)), [-1, 0, 1, 2, 3, 4])
    for index in range(6):
        frames[f"impl-2-{index}.png"] = 100 + index
    result = diagnose(rows, True, lambda a, b: pair(frames[str(a)] == frames[str(b)]))
    assert result["status"] == "unresolved"


def test_a_static_overlap_cannot_inherit_distinct_states_from_outside_it() -> None:
    result = run([0, 1, 2, 2, 2], [2, 2, 2, 3, 4])
    assert result["status"] == "unresolved"


def test_three_state_cycles_have_several_offsets() -> None:
    result = run([0, 1, 2, 0, 1, 2, 0, 1], [1, 2, 0, 1, 2, 0, 1, 2])
    assert result["status"] == "ambiguous"


def test_size_mismatch_does_not_count_as_a_visible_state_change() -> None:
    rows, frames = trial(list(range(6)), [-1, 0, 1, 2, 3, 4])

    def compare(a: Path, b: Path) -> dict[str, Any]:
        return {"ssim": 0.0, "diffFraction": 1.0, "changedPixels": None, "box": None}

    assert (
        diagnose(rows, True, compare)["reason"]
        == "fewer than three visibly distinct states on each side"
    )


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), True, None, 2])
def test_invalid_repeat_scores_cannot_support_timing(invalid: Any) -> None:
    rows, frames = trial(list(range(6)), [-1, 0, 1, 2, 3, 4])
    rows[0]["samePage"]["reference"]["ssim"] = invalid
    assert (
        diagnose(rows, True, lambda a, b: pair(frames[str(a)] == frames[str(b)]))["status"]
        == "unresolved"
    )


def test_diagnosis_preserves_the_original_cause_and_observations() -> None:
    import copy

    rows, frames = trial(list(range(6)), [-1, 0, 1, 2, 3, 4])
    for row in rows:
        row["cause"] = "clone"
    previous = copy.deepcopy(rows)
    assert (
        diagnose(rows, True, lambda a, b: pair(frames[str(a)] == frames[str(b)]))["status"]
        == "constant-offset"
    )
    assert rows == previous


def test_random_counts_distinguish_initial_work_from_drift() -> None:
    from ui_clone.fast.held_phase import random_activity

    rows, _ = trial([0, 1, 2], [0, 1, 2])
    for row, ref, impl in zip(rows, (5833, 5854, 5874), (998, 1019, 1039), strict=True):
        for name, shot in row["visits"].items():
            shot["randomCalls"] = ref if name.startswith("ref") else impl
    result = random_activity(rows)
    assert result["status"] == "different-start-counts"
    assert result["deltas"] == {"reference": [21, 20], "implementation": [21, 20]}
    assert not result["acceptanceEligible"]
    for visit in ("impl-1", "impl-2"):
        rows[-1]["visits"][visit]["randomCalls"] += 1
    assert random_activity(rows)["status"] == "different-increments"
    rows[0]["visits"]["ref-2"]["randomCalls"] += 1
    assert random_activity(rows)["status"] == "unstable-repeats"
    del rows[0]["visits"]["ref-2"]["randomCalls"]
    assert random_activity(rows)["status"] == "unavailable"


def test_random_counts_do_not_infer_equal_sequences_or_bridge_clock_resets() -> None:
    from ui_clone.fast.held_phase import random_activity

    rows, _ = trial([0, 1], [0, 1])
    for row in rows:
        for shot in row["visits"].values():
            shot["randomCalls"] = 12
    assert random_activity(rows)["status"] == "equal-counts"
    for shot in rows[1]["visits"].values():
        shot["randomCalls"] = 1
    assert random_activity(rows)["status"] == "unavailable"
    assert random_activity(rows[:1])["status"] == "unavailable"


def test_equal_totals_hide_random_streams_consumed_during_setup() -> None:
    from ui_clone.fast.held_phase import stream_activity

    rows, _ = trial([0, 1, 2], [0, 1, 2])
    for i, row in enumerate(rows):
        for name, shot in row["visits"].items():
            counts = [10, 2 + i, 3 + i] if name.startswith("ref") else [2, 10 + i, 3 + i]
            shot.update(randomCalls=sum(counts), randomStreams=counts)
    result = stream_activity(rows)
    assert result["status"] == "different-start-counts"
    assert result["acceptanceEligible"] is False
    for row in rows:
        for name, shot in row["visits"].items():
            if name.startswith("impl"):
                shot["randomStreams"] = row["visits"]["ref-1"]["randomStreams"][::-1]
    assert stream_activity(rows)["status"] == "same-profile"
    rows[2]["visits"]["ref-2"]["randomStreams"] = [10, 5, 4]
    assert stream_activity(rows)["status"] == "unstable-repeats"
    for side in ("ref-1", "ref-2"):
        rows[2]["visits"][side]["randomStreams"] = [10, 5, 4]
    assert stream_activity(rows)["status"] == "different-increments"


def test_new_streams_are_appended_and_missing_counters_stay_unknown() -> None:
    from ui_clone.fast.held_phase import stream_activity

    rows, _ = trial([0, 1], [0, 1])
    for i, row in enumerate(rows):
        for shot in row["visits"].values():
            shot.update(randomCalls=10 + i, randomStreams=[10, 1] if i else [10])
    assert stream_activity(rows)["status"] == "same-profile"
    for bad in (None, [11, False], [11, -1], [9, 2], [8], [], "missing"):
        rows[-1]["visits"]["impl-2"]["randomStreams"] = bad
        assert stream_activity(rows)["status"] == "unavailable"


def test_initial_counts_separate_missing_candidates_and_varying_references() -> None:
    from ui_clone.fast.held_phase import initial_counts

    visits = {
        name: [n, 0]
        for name, n in zip(("ref-1", "ref-2", "impl-1", "impl-2"), (21, 21, 23, 23), strict=True)
    }
    result = initial_counts([".edge", ".absent"], visits)
    assert [r["status"] for r in result] == ["different", "absent"]
    visits["ref-1"][0] = 22
    assert initial_counts([".edge", ".absent"], visits)[0]["status"] == "unstable-repeats"
    del visits["ref-1"]
    assert initial_counts([".edge", ".absent"], visits)[0]["status"] == "unavailable"


@pytest.mark.parametrize("options", [
    ["--count-selector", ".tile"],
    ["--intro", "40", "--count-selector", " "],
    ["--intro", "40", "--count-selector", ".tile", "--count-selector", " .tile "],
    ["--intro", "40", *(arg for i in range(5) for arg in ("--count-selector", f".tile{i}"))],
])
def test_count_selector_rejects_invalid_plans_before_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str],
) -> None:
    from ui_clone.fast import held

    out = tmp_path / "capture"
    with pytest.raises(SystemExit) as exc:
        held.main(["https://ref.test", "https://impl.test", "--out", str(out), *options])
    assert exc.value.code == 2
    assert "--count-selector needs --intro" in capsys.readouterr().err
    assert not out.exists()


def test_midpoint_first_does_not_hide_three_distinct_states() -> None:
    states = [0, 1, 2, 3, 3]
    rows, frames = trial(states, states)

    def compare(left: Path, right: Path) -> dict[str, Any]:
        a, b = frames[str(left)], frames[str(right)]
        if {a, b} in ({0, 1}, {0, 2}):
            return {**pair(False), "ssim": 0.975}
        return pair(a == b)

    assert diagnose(rows, True, compare)["status"] == "aligned-at-sampled-times"
    assert run([0, 1, 0, 1, 1], [0, 1, 0, 1, 1])["status"] == "unresolved"
