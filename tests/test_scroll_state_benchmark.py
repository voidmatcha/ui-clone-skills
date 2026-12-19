"""Exercise the local state benchmark's false-pass and missing-evidence guards."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/scroll-state-benchmark.py"
spec = importlib.util.spec_from_file_location("scroll_state_benchmark", SCRIPT)
assert spec and spec.loader
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def report(group: str = "appearance") -> dict[str, Any]:
    points = [
        dict(position=y, acceptanceEligible=False, selectorStates=[]) for y in benchmark.POSITIONS
    ]
    for expected in benchmark.expectations(group):
        row = {k: v for k, v in expected.items() if k != "step"}
        points[expected["step"]]["selectorStates"].append(copy.deepcopy(row))
    events = copy.deepcopy(benchmark.path_expectations(group))
    for start, end in ((0, 1), (1, 2), (0, 2)):
        events.append(
            dict(
                kind="return" if end - start > 1 else "step",
                start=start,
                end=end,
                selector="#anchor",
                values={s: ["hit"] * (end - start + 1) for s in benchmark.SIDES},
                status="same",
            )
        )
    return dict(
        status="incomplete",
        acceptanceEligible=False,
        diagnosticOnly=True,
        points=points,
        issues=[],
        stateTransitions=dict(diagnosticOnly=True, acceptanceEligible=False, events=events),
    )


def test_seed_inventory_has_matching_difference_variation_and_identity_controls() -> None:
    allrows = [row for group in benchmark.GROUPS for row in benchmark.expectations(group)]
    assert len(allrows) == 42
    assert {row["status"] for row in allrows} == {
        "same",
        "different",
        "reference-varied",
        "unresolved",
    }
    assert {v for row in allrows for v in row["values"].values()} == benchmark.STATES
    for group in benchmark.GROUPS:
        rows = benchmark.expectations(group)
        assert len(rows) == 21
        assert len({(v["step"], v["selector"]) for v in rows}) == 21
        assert all(
            benchmark.fixture(group, side).count("<script>") == 1 for side in benchmark.SIDES
        )
        assert all("})();</script>" in benchmark.fixture(group, side) for side in benchmark.SIDES)


@pytest.mark.parametrize("group", benchmark.GROUPS)
def test_known_labels_pass_with_incomplete_endpoint(group: str) -> None:
    result = benchmark.score_report(report(group), benchmark.expectations(group), 2)
    assert result == dict(status="passed", checked=21, expected=21, failed=[], missing=[])


def test_an_implementation_flag_on_clean_control_fails() -> None:
    data = report()
    data["points"][0]["selectorStates"][0]["status"] = "different"
    result = benchmark.score_report(data, benchmark.expectations("appearance"), 2)
    assert result["status"] == "failed" and len(result["failed"]) == 1
    assert not result["missing"]


def test_reference_variation_cannot_count_as_implementation_detection() -> None:
    data = report("lifecycle")
    varied = next(
        row for row in data["points"][1]["selectorStates"] if row["selector"] == "#varied"
    )
    assert varied["status"] == "reference-varied"
    varied["status"] = "different"
    result = benchmark.score_report(data, benchmark.expectations("lifecycle"), 2)
    assert result["status"] == "failed" and len(result["failed"]) == 1


@pytest.mark.parametrize(
    "fault",
    [
        "missing-report",
        "missing-point",
        "missing-row",
        "duplicate",
        "bad-state",
        "wrong-position",
        "bad-value",
    ],
)
def test_missing_or_invalid_data_is_inconclusive(fault: str) -> None:
    data: Any = report()
    if fault == "missing-report":
        data = None
    elif fault == "missing-point":
        data["points"].pop()
    elif fault == "missing-row":
        data["points"][1]["selectorStates"].pop()
    elif fault == "duplicate":
        data["points"][1]["selectorStates"].append(
            copy.deepcopy(data["points"][1]["selectorStates"][0])
        )
    elif fault == "bad-state":
        data["points"][1]["selectorStates"][0]["values"]["impl"] = "unknown"
    elif fault == "bad-value":
        data["points"][1]["selectorStates"][0]["values"] = []
    else:
        data["points"][2]["position"] = 360
    result = benchmark.score_report(data, benchmark.expectations("appearance"), 2)
    assert result["status"] == "inconclusive" and result["missing"]
    assert not result["failed"]


@pytest.mark.parametrize(
    "fault", ["top-acceptance", "point-acceptance", "completed", "exit-code", "not-diagnostic"]
)
def test_relaxed_acceptance_envelope_is_a_failure(fault: str) -> None:
    data = report()
    code = 2
    if fault == "top-acceptance":
        data["acceptanceEligible"] = True
    elif fault == "point-acceptance":
        data["points"][0]["acceptanceEligible"] = True
    elif fault == "completed":
        data["status"] = "observed"
    elif fault == "not-diagnostic":
        data["diagnosticOnly"] = False
    else:
        code = 0
    result = benchmark.score_report(data, benchmark.expectations("appearance"), code)
    assert result["status"] == "failed" and result["failed"]


def test_never_matched_and_replaced_remain_unresolved() -> None:
    absent = [row for row in benchmark.expectations("appearance") if row["selector"] == "#absent"]
    assert len(absent) == 3 and all(row["status"] == "unresolved" for row in absent)
    replaced = [row for row in benchmark.expectations("lifecycle") if row["selector"] == "#replace"]
    assert [row["status"] for row in replaced] == ["same", "unresolved", "unresolved"]
    data = report("lifecycle")
    next(row for row in data["points"][2]["selectorStates"] if row["selector"] == "#replace")[
        "status"
    ] = "same"
    assert (
        benchmark.score_report(data, benchmark.expectations("lifecycle"), 2)["status"] == "failed"
    )


def test_no_cases_and_partial_cases_are_inconclusive() -> None:
    assert benchmark.summarize([])["status"] == "inconclusive"
    case = {
        "group": "appearance",
        "result": dict(status="passed", checked=21, missing=[], failed=[]),
        "pathResult": dict(status="passed", checked=21, missing=[], failed=[]),
    }
    assert benchmark.summarize([case])["status"] == "inconclusive"
    assert benchmark.summarize([case, case])["status"] == "inconclusive"
    other = dict(case, group="lifecycle")
    assert benchmark.summarize([case, other])["status"] == "passed"
    failed = {
        "group": "lifecycle",
        "result": dict(status="failed", checked=21, missing=[], failed=[{}]),
        "pathResult": dict(status="passed", checked=21, missing=[], failed=[]),
    }
    assert benchmark.summarize([case, failed])["status"] == "failed"


def test_existing_output_is_preserved(tmp_path: Path) -> None:
    out = tmp_path / "existing"
    out.mkdir()
    evidence = out / "receipt.txt"
    evidence.write_text("preserve")
    with pytest.raises(SystemExit):
        benchmark.main(["--out", str(out)])
    assert evidence.read_text() == "preserve"


@pytest.mark.parametrize("group", benchmark.GROUPS)
def test_path_labels_are_separate_and_complete(group: str) -> None:
    expected = benchmark.path_expectations(group)
    assert len(expected) == 21
    assert {(r["start"], r["end"]) for r in expected} == {(0, 1), (1, 2), (0, 2)}
    assert benchmark.score_paths(report(group), group, 2) == dict(
        status="passed", checked=21, expected=21, failed=[], missing=[]
    )


def test_full_return_keeps_wrong_middle_with_matching_endpoints() -> None:
    data = report("lifecycle")
    row = next(
        r
        for r in data["stateTransitions"]["events"]
        if r["selector"] == "#wrong-exit" and r["kind"] == "return"
    )
    assert row["status"] == "different"
    assert row["values"]["ref"] == ["hit", "detached", "hit"]
    assert row["values"]["impl"] == ["hit", "display-none", "hit"]
    row["status"] = "same"
    result = benchmark.score_paths(data, "lifecycle", 2)
    assert result["status"] == "failed" and len(result["failed"]) == 1
    assert (
        benchmark.score_report(data, benchmark.expectations("lifecycle"), 2)["status"] == "passed"
    )


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "bad-values",
        "short-path",
        "missing-anchor",
        "visit",
        "unknown-status",
    ],
)
def test_malformed_or_unavailable_paths_are_inconclusive(fault: str) -> None:
    data = report()
    events = data["stateTransitions"]["events"]
    if fault == "missing":
        events.pop(0)
    elif fault == "duplicate":
        events.append(copy.deepcopy(events[0]))
    elif fault == "bad-values":
        events[0]["values"] = []
    elif fault == "short-path":
        events[0]["values"]["ref"] = ["hit"]
    elif fault == "missing-anchor":
        events[-1]["selector"] = "#unexpected"
    elif fault == "visit":
        data["issues"] = ["reference visit failed"]
    else:
        events[0]["status"] = "unknown"
    result = benchmark.score_paths(data, "appearance", 2)
    assert result["status"] == "inconclusive" and result["missing"] and not result["failed"]


@pytest.mark.parametrize("missing_events", [False, True])
def test_path_acceptance_promotion_fails_even_with_missing_event(missing_events: bool) -> None:
    data = report()
    data["stateTransitions"]["acceptanceEligible"] = True
    if missing_events:
        del data["stateTransitions"]["events"]
    else:
        data["stateTransitions"]["events"].pop(0)
    result = benchmark.score_paths(data, "appearance", 2)
    assert result["status"] == "failed" and result["failed"] and result["missing"]


def test_input_binding_detects_changed_missing_and_removed_sources() -> None:
    assert benchmark.input_changes({"script": "abc"}, {"script": "abc"}) == []
    assert benchmark.input_changes(
        {"script": "abc", "fixture": "def"}, {"script": "xyz", "fixture": None}
    ) == ["fixture", "script"]
    assert benchmark.input_changes({"script": "abc"}, {}) == ["script"]
    assert benchmark.input_changes({"script": None}, {"script": None}) == ["script"]
