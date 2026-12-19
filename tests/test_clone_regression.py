"""Adversarial checks for diagnostic clone promotion decisions."""

from copy import deepcopy
from pathlib import Path

import pytest

from ui_clone.fast.clone_regression import compare_runs


def run() -> dict:
    return {
        "site": "https://example.org/",
        "profile": "desktop-1440x900-wheel-and-enter-v1",
        "build": "a" * 64,
        "rows": [
            {"id": "top", "group": "pose", "ref": "c" * 64, "ssim": 0.8, "ae": 100, "issues": []},
            {
                "id": "wheel",
                "group": "motion",
                "ref": "d" * 64,
                "ssim": 0.4,
                "ae": 900,
                "issues": [],
            },
        ],
        "actions": {"enter": True, "wheel": True},
        "errors": [],
    }


def pair() -> tuple[dict, dict]:
    before = run()
    after = deepcopy(before)
    after["build"] = "b" * 64
    return before, after


def test_improvement_requires_every_pair_to_avoid_loss_and_keeps_groups_separate() -> None:
    before, after = pair()
    after["rows"][0].update(ssim=0.9, ae=80)
    saved = deepcopy((before, after))
    result = compare_runs(before, after)
    assert result["decision"] == "IMPROVED"
    assert result["acceptanceEligible"] is False
    assert result["summary"]["groups"]["pose"]["after"]["ssim"] == 0.9
    assert result["summary"]["groups"]["motion"]["after"]["ssim"] == 0.4
    assert (before, after) == saved


@pytest.mark.parametrize("loss", [{"ssim": 0.39}, {"ae": 901}])
def test_single_frame_loss_blocks_a_rising_overall_mean(loss: dict) -> None:
    before, after = pair()
    after["rows"][0].update(ssim=1.0, ae=0)
    after["rows"][1].update(loss)
    result = compare_runs(before, after)
    assert result["decision"] == "REGRESSION"
    assert any(reason.startswith("frame-loss:") for reason in result["reasons"])


@pytest.mark.parametrize("change", [{"ssim": 0.999999999999}, {"ae": 1}])
def test_exact_to_nonexact_is_a_loss_without_tolerance(change: dict) -> None:
    before, after = pair()
    before["rows"][0].update(ssim=1.0, ae=0)
    after["rows"][0].update(ssim=1.0, ae=0)
    after["rows"][0].update(change)
    result = compare_runs(before, after)
    assert result["decision"] == "REGRESSION"
    assert next(row for row in result["rows"] if row["group"] == "pose")["exactLost"]


@pytest.mark.parametrize("kind", ["action", "error"])
def test_runtime_failure_blocks_visual_improvement(kind: str) -> None:
    before, after = pair()
    after["rows"][0].update(ssim=1.0, ae=0)
    if kind == "action":
        after["actions"]["enter"] = False
    else:
        after["errors"] = ["Unhandled TypeError"]
    assert compare_runs(before, after)["decision"] == "REGRESSION"


@pytest.mark.parametrize(
    "field",
    ["site", "profile", "ref", "group", "id", "missing", "extra", "duplicate", "action-set"],
)
def test_protocol_or_row_set_changes_hold(field: str) -> None:
    before, after = pair()
    if field in {"site", "profile"}:
        after[field] += "different"
    elif field in {"ref", "group", "id"}:
        after["rows"][0][field] = "e" * 64 if field == "ref" else "other"
    elif field == "missing":
        after["rows"].pop()
    elif field == "extra":
        after["rows"].append({**after["rows"][0], "id": "extra"})
    elif field == "duplicate":
        after["rows"].append(deepcopy(after["rows"][0]))
    else:
        after["actions"]["new-action"] = True
    assert compare_runs(before, after)["decision"] == "HOLD"


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("issue", ["timing", "blank", "stale", "uncertain", "nested-window-only"])
def test_any_measurement_issue_holds_even_with_known_loss(side: int, issue: str) -> None:
    before, after = pair()
    after["rows"][1]["ssim"] = 0
    (before, after)[side]["rows"][0]["issues"] = [issue]
    result = compare_runs(before, after)
    assert result["decision"] == "HOLD"
    assert any(reason.startswith("frame-loss:") for reason in result["reasons"])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ssim", float("nan")),
        ("ssim", float("inf")),
        ("ssim", True),
        ("ssim", 1.1),
        ("ae", -1),
        ("ae", 1.5),
        ("ae", True),
        ("ae", 2**54),
        ("issues", None),
        ("issues", [False]),
        ("ref", "unbound"),
        ("id", ""),
        ("group", None),
    ],
)
def test_invalid_values_fail_closed(field: str, value: object) -> None:
    before, after = pair()
    after["rows"][0][field] = value
    result = compare_runs(before, after)
    assert result["decision"] == "HOLD"
    assert result["acceptanceEligible"] is False


@pytest.mark.parametrize("bad", [None, [], {}, {"rows": []}])
def test_empty_or_malformed_runs_hold(bad: object) -> None:
    assert compare_runs(bad, bad)["decision"] == "HOLD"  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["build", "actions", "errors", "profile", "site", "rows"])
def test_missing_required_metadata_holds(field: str) -> None:
    before, after = pair()
    del after[field]
    assert compare_runs(before, after)["decision"] == "HOLD"


def test_same_build_changed_observation_is_not_an_attributable_improvement() -> None:
    before = run()
    assert compare_runs(before, deepcopy(before))["decision"] == "UNCHANGED"
    after = deepcopy(before)
    after["rows"][0]["ssim"] = 0.9
    assert "same-build-observation-drift" in compare_runs(before, after)["reasons"]
    assert compare_runs(before, after)["decision"] == "HOLD"


def test_order_does_not_change_identity_and_all_references_are_compared() -> None:
    before, after = pair()
    before["rows"].append({**before["rows"][0], "ref": "f" * 64})
    after["rows"].append({**after["rows"][0], "ref": "f" * 64, "ssim": 0.7})
    after["rows"].reverse()
    result = compare_runs(before, after)
    assert result["decision"] == "REGRESSION"
    assert len(result["rows"]) == result["summary"]["validPairs"] == 3


def test_action_improvement_and_baseline_errors_are_distinct() -> None:
    before, after = pair()
    before["actions"]["enter"] = False
    assert compare_runs(before, after)["decision"] == "IMPROVED"
    before["errors"] = ["untrusted baseline"]
    assert compare_runs(before, after)["decision"] == "HOLD"


@pytest.mark.parametrize(
    ("delta", "expected"),
    [(None, "HOLD"), (-1, "HOLD"), (10, "REGRESSION"), (0, "IMPROVED"), (False, "HOLD")],
)
def test_timing_distance_must_not_be_hidden_by_visual_gain(delta: int | None, expected: str) -> None:
    a, b = pair()
    b["rows"][0].update(ssim=0.95, ae=1)
    a["distances"] = {"r1:t50Ms": 9}
    b["distances"] = {"r1:t50Ms": delta}
    assert compare_runs(a, b)["decision"] == expected
    b.pop("distances")
    assert compare_runs(a, b)["decision"] == "HOLD"


def test_guard_command_rejects_duplicate_json_and_regressions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    import json
    import sys

    from ui_clone.fast.clone_regression import main

    a, b = pair()
    old, new = tmp_path / "a.json", tmp_path / "b.json"
    old.write_text(json.dumps(a))
    monkeypatch.setattr(sys, "argv", ["guard", str(old), str(new)])
    for text, code, decision in [
        (json.dumps(b), 0, "UNCHANGED"),
        (json.dumps(b | {"actions": {"enter": True, "wheel": False}}), 1, "REGRESSION"),
        ('{"site":"a","site":"b"}', 2, "HOLD"),
        ("{}", 2, "HOLD"),
    ]:
        new.write_text(text)
        assert main() == code
        assert json.loads(capsys.readouterr().out)["decision"] == decision


def test_existing_broken_action_prevents_automatic_promotion() -> None:
    before, after = pair()
    before["actions"]["enter"] = after["actions"]["enter"] = False
    after["rows"][0].update(ssim=1.0, ae=0)
    result = compare_runs(before, after)
    assert result["decision"] == "HOLD"
    assert "action-still-failing:enter" in result["reasons"]


def test_atlas_entry_loses_both_repeats_even_when_fewer_pixels_change() -> None:
    # Observed C-to-D changes in the previous 100-site cohort.
    before, after = pair()
    entries = [
        (0.9698047757880994, 23178, 0.9697803788958635, 23157),
        (0.9705290917956306, 22230, 0.9705046949033947, 22209),
    ]
    for i, (old_ssim, old_ae, new_ssim, new_ae) in enumerate(entries):
        identity = dict(id=f"entry:r{i + 1}", group="motion")
        before["rows"][i].update(identity, ssim=old_ssim, ae=old_ae)
        after["rows"][i].update(identity, ssim=new_ssim, ae=new_ae)
    report = compare_runs(before, after)
    motion = report["summary"]["groups"]["motion"]
    assert motion["after"]["ae"] < motion["before"]["ae"]
    assert motion["losses"] == 2
    assert report["decision"] == "REGRESSION"
