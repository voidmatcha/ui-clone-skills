"""Frozen report mutations distinguish regression flags from live variance."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/clone-qa-benchmark.py"
spec = importlib.util.spec_from_file_location("clone_qa_benchmark", SCRIPT)
assert spec and spec.loader
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def report() -> dict[str, Any]:
    checker = {"treeSha256": "baseline"}
    return {
        "component": "demo",
        "refUrl": "https://reference.test/",
        "implUrl": "http://127.0.0.1:8641/",
        "verdict": "FAIL",
        "pass": False,
        "health": {"pass": True},
        "completion": {"tier": "INCOMPLETE", "gradedBy": checker},
        "checker": checker,
        "implementationInputs": {"files": {"src/App.tsx": "fixed"}},
        "scope": {"requestedWidths": [1440], "executedWidths": [1440]},
        "widths": {
            "1440": {
                "checks": [{"name": "reveal", "pass": False, "detail": "hidden"}],
                "slices": [{"offset": 0, "ssim": 0.9876543210987654, "pass": True}],
            }
        },
    }


def save(tmp_path: Path, reports: list[dict[str, Any]]) -> list[Path]:
    result = []
    for i, value in enumerate(reports):
        path = tmp_path / f"report-{i}.json"
        path.write_text(json.dumps(value))
        result.append(path)
    return result


def test_stable_metric_change_retains_full_precision(tmp_path: Path) -> None:
    original = report()
    changed = copy.deepcopy(original)
    changed["widths"]["1440"]["slices"][0]["ssim"] = 0.9876543210987655
    result = benchmark.compare(save(tmp_path, [original, original, changed]))
    row = next(r for r in result["rows"] if r["field"].endswith("/ssim"))
    assert row["classification"] == "stable-change"
    assert row["values"][-1] == 0.9876543210987655
    assert result["verdict"] == "REVIEW"


def test_novel_categorical_value_requires_review(tmp_path: Path) -> None:
    original = report()
    repeated = copy.deepcopy(original)
    repeated["widths"]["1440"]["checks"][0]["detail"] = "timing"
    candidate = copy.deepcopy(original)
    candidate["widths"]["1440"]["checks"][0]["detail"] = "third live observation"
    result = benchmark.compare(save(tmp_path, [original, repeated, candidate]))
    assert result["verdict"] == "REVIEW"
    assert (
        next(r for r in result["rows"] if r["field"].endswith("/detail"))["classification"]
        == "novel-value"
    )


@pytest.mark.parametrize(
    "mutation", ["improved", "missing-slice", "missing-check", "unmeasurable", "threshold"]
)
def test_controls_detect_changed_states_and_coverage(tmp_path: Path, mutation: str) -> None:
    original = report()
    candidate = copy.deepcopy(original)
    width = candidate["widths"]["1440"]
    if mutation == "improved":
        candidate["verdict"] = "PASS"
        width["checks"][0]["pass"] = True
    elif mutation == "missing-slice":
        width["slices"] = []
    elif mutation == "missing-check":
        width["checks"] = []
    elif mutation == "unmeasurable":
        width["slices"][0]["selfCalibration"] = {"pass": False}
    else:
        width["slices"][0]["effectiveSsimThreshold"] = 0.5
    result = benchmark.compare(save(tmp_path, [original, original, candidate]))
    assert result["verdict"] == "REVIEW"


@pytest.mark.parametrize(
    "mutation",
    ["source", "scope", "url", "checker", "missing-binding", "missing-checks", "no-widths"],
)
def test_incomparable_or_incomplete_inputs_are_rejected(tmp_path: Path, mutation: str) -> None:
    original = report()
    candidate = copy.deepcopy(original)
    if mutation == "source":
        candidate["implementationInputs"]["files"]["src/App.tsx"] = "changed"
    elif mutation == "scope":
        candidate["scope"]["requestedWidths"] = [390]
    elif mutation == "url":
        candidate["refUrl"] = "https://other.test/"
    elif mutation == "checker":
        candidate["checker"] = {"treeSha256": "unbound"}
    elif mutation == "missing-binding":
        del candidate["implementationInputs"]
    elif mutation == "no-widths":
        candidate["widths"] = {}
    else:
        del candidate["widths"]["1440"]["checks"]
    with pytest.raises(ValueError):
        benchmark.compare(save(tmp_path, [original, original, candidate]))


def test_cli_leaves_inputs_immutable_and_uses_review_exit(tmp_path: Path) -> None:
    original = report()
    candidate = copy.deepcopy(original)
    candidate["verdict"] = "PASS"
    paths = save(tmp_path, [original, original, candidate])
    before = [p.read_bytes() for p in paths]
    out = tmp_path / "result.json"
    run = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--baseline",
            *map(str, paths[:2]),
            "--candidate",
            str(paths[2]),
            "--out",
            str(out),
        ],
        capture_output=True,
        timeout=30,
        text=True,
    )
    assert run.returncode == 1, run.stderr
    assert json.loads(out.read_text())["verdict"] == "REVIEW"
    assert before == [p.read_bytes() for p in paths]
    overwrite = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--baseline",
            *map(str, paths[:2]),
            "--candidate",
            str(paths[2]),
            "--out",
            str(paths[0]),
        ],
        capture_output=True,
        timeout=30,
    )
    assert overwrite.returncode == 2
    assert before == [p.read_bytes() for p in paths]


def test_machine_cost_and_checker_version_are_reported(tmp_path: Path) -> None:
    original = report()
    candidate = copy.deepcopy(original)
    candidate["checker"] = candidate["completion"]["gradedBy"] = {"treeSha256": "next"}
    candidate["machine"] = {
        "start": {"sampledAt": "2026-12-26T12:00:00+00:00"},
        "end": {"sampledAt": "2026-12-26T12:00:12+00:00"},
    }
    result = benchmark.compare(save(tmp_path, [original, original, candidate]))
    assert result["verdict"] == "UNCHANGED"
    assert result["runs"][-1]["elapsedSeconds"] == 12


def test_reference_noise_remains_a_review_flag(tmp_path: Path) -> None:
    original = report()
    original["widths"]["1440"]["slices"][0]["selfCalibration"] = {"pass": True, "ssim": 1.0}
    candidate = copy.deepcopy(original)
    candidate["widths"]["1440"]["slices"][0]["selfCalibration"] = {"pass": False, "ssim": 0.8}
    result = benchmark.compare(save(tmp_path, [original, original, candidate]))
    assert result["verdict"] == "REVIEW"
    row = next(r for r in result["rows"] if r["field"].endswith("referenceUnstable"))
    assert row["evidenceKind"] == "reference-calibration"
    assert row["values"] == [False, False, True]


@pytest.mark.parametrize("payload", ['{"score":NaN}', '{"score":1e999}', "[]"])
def test_invalid_json_numbers_and_shapes_are_rejected(tmp_path: Path, payload: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(payload)
    with pytest.raises(ValueError):
        benchmark.read_report(path)


def test_input_links_and_existing_output_are_protected(tmp_path: Path) -> None:
    first, second, candidate = save(tmp_path, [report()] * 3)
    alias = tmp_path / "alias"
    alias.hardlink_to(first)
    with pytest.raises(ValueError, match="distinct"):
        benchmark.compare([first, alias, candidate])
    before = first.read_bytes()
    run = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--baseline",
            str(first),
            str(second),
            "--candidate",
            str(candidate),
            "--out",
            str(alias),
        ],
        capture_output=True,
        timeout=30,
    )
    assert run.returncode == 2 and first.read_bytes() == before


def test_skip_extra_diagnostics_but_compare_hover_outcome(tmp_path: Path) -> None:
    original = report()
    candidate = copy.deepcopy(original)
    width = candidate["widths"]["1440"]
    width["reachableDiagnostics"] = {"rows": [{"status": "sampled"}]}
    assert (
        benchmark.compare(save(tmp_path, [original, original, candidate]))["verdict"] == "UNCHANGED"
    )
    width["checks"][0]["outcome"] = "unmeasurable"
    assert benchmark.compare(save(tmp_path, [original, original, candidate]))["verdict"] == "REVIEW"
    width["slices"] = [None]
    with pytest.raises(ValueError, match="invalid slice"):
        benchmark.compare(save(tmp_path, [original, original, candidate]))


@pytest.mark.parametrize(
    "value,classification,verdict",
    [
        (0.20, "outside-baseline-range", "REVIEW"),
        (0.99, "outside-baseline-range", "REVIEW"),
        (0.9805, "baseline-variable", "INCONCLUSIVE"),
        (0.980, "baseline-variable", "INCONCLUSIVE"),
        (None, "novel-value", "REVIEW"),
        (True, "novel-value", "REVIEW"),
    ],
)
def test_variable_ssim_does_not_hide_large_regressions(
    tmp_path: Path, value: Any, classification: str, verdict: str
) -> None:
    original = report()
    repeated, candidate = copy.deepcopy(original), copy.deepcopy(original)
    original["widths"]["1440"]["slices"][0]["ssim"] = 0.980
    repeated["widths"]["1440"]["slices"][0]["ssim"] = 0.981
    candidate["widths"]["1440"]["slices"][0]["ssim"] = value
    result = benchmark.compare(save(tmp_path, [original, repeated, candidate]))
    row = next(r for r in result["rows"] if r["field"].endswith("/ssim"))
    assert row["classification"] == classification
    assert row["values"] == [0.980, 0.981, value]
    assert result["verdict"] == verdict


def test_observed_categories_remain_inconclusive(tmp_path: Path) -> None:
    original, repeat = report(), report()
    repeat["widths"]["1440"]["checks"][0]["detail"] = "timing"
    paths = save(tmp_path, [original, repeat, repeat])
    result = benchmark.compare(paths)
    assert result["verdict"] == "INCONCLUSIVE"
    out = tmp_path / "inconclusive.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--baseline",
            *map(str, paths[:2]),
            "--candidate",
            str(paths[2]),
            "--out",
            str(out),
        ],
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 3


def test_mixed_candidate_values_keep_each_assessment(tmp_path: Path) -> None:
    values = [0.980, 0.981, 0.9805, 0.2]
    reports = []
    for value in values:
        item = report()
        item["widths"]["1440"]["slices"][0]["ssim"] = value
        reports.append(item)
    result = benchmark.compare(save(tmp_path, reports))
    row = next(r for r in result["rows"] if r["field"].endswith("/ssim"))
    assert row["classification"] == "outside-baseline-range"
    assert row["candidateAssessments"] == ["within-baseline-range", "outside-baseline-range"]
    assert result["verdict"] == "REVIEW"


@pytest.mark.parametrize("duplicates", [False, True])
def test_hover_reordering_preserves_selector_property_identity(
    tmp_path: Path, duplicates: bool
) -> None:
    original = report()
    entries = [
        {"selector": ".one", "property": "opacity", "outcome": "pass"},
        {"selector": ".one" if duplicates else ".two", "property": "transform", "outcome": "fail"},
    ]
    original["widths"]["1440"]["checks"][0]["entries"] = entries
    candidate = copy.deepcopy(original)
    candidate["widths"]["1440"]["checks"][0]["entries"].reverse()
    result = benchmark.compare(save(tmp_path, [original, original, candidate]))
    assert result["verdict"] == "UNCHANGED"
    assert all(row["classification"] == "same" for row in result["rows"])
    candidate["widths"]["1440"]["checks"][0]["entries"][0]["outcome"] = "pass"
    assert benchmark.compare(save(tmp_path, [original, original, candidate]))["verdict"] == "REVIEW"


def test_duplicate_names_and_offsets_have_lossless_order_independent_rows(tmp_path: Path) -> None:
    original = report()
    width = original["widths"]["1440"]
    width["checks"] = [
        {"name": "hover", "selector": ".a", "pass": True},
        {"name": "hover", "selector": ".b", "pass": False},
    ]
    width["slices"] = [
        {"offset": 0, "pass": True, "layer": "dom", "ssim": 1.0},
        {"offset": 0, "pass": False, "layer": "rendered", "ssim": 0.2},
    ]
    candidate = copy.deepcopy(original)
    for field in ("checks", "slices"):
        candidate["widths"]["1440"][field].reverse()
    result = benchmark.compare(save(tmp_path, [original, original, candidate]))
    assert result["verdict"] == "UNCHANGED"
    slice_values = [row["values"][0] for row in result["rows"] if row["field"].endswith("/ssim")]
    assert sorted(slice_values) == [0.2, 1.0]


def test_ambiguous_duplicates_remain_distinct_and_detect_removal(tmp_path: Path) -> None:
    original = report()
    width = original["widths"]["1440"]
    width["checks"] = [
        {"name": "hover", "pass": True},
        {"name": "hover", "pass": False},
        {"name": "hover", "pass": False},
    ]
    candidate = copy.deepcopy(original)
    candidate["widths"]["1440"]["checks"].reverse()
    assert (
        benchmark.compare(save(tmp_path, [original, original, candidate]))["verdict"]
        == "INCONCLUSIVE"
    )
    candidate["widths"]["1440"]["checks"].pop()
    assert benchmark.compare(save(tmp_path, [original, original, candidate]))["verdict"] == "REVIEW"


@pytest.mark.parametrize("site", ["baseline", "monument", "pda"])
def test_saved_real_reports_are_read_only_and_keep_raw_values(site: str) -> None:
    root = SCRIPT.parents[2] / "tmp/handoff-1226"
    paths = [
        root / run / site / "tmp/ref" / site / "fast-qa.json"
        for run in ("before1", "before2", "after1", "after2")
    ]
    if not all(path.is_file() for path in paths):
        pytest.skip("saved local clone evidence is not part of the published repository")
    before = [path.read_bytes() for path in paths]
    result = benchmark.compare(paths)
    assert result["verdict"] in {"REVIEW", "INCONCLUSIVE"}
    row = next(r for r in result["rows"] if r["field"] == "widths/1440/slices/0/ssim")
    assert row["values"] == [
        json.loads(content)["widths"]["1440"]["slices"][0]["ssim"] for content in before
    ]
    assert before == [path.read_bytes() for path in paths]


def test_large_numeric_regression_returns_nonzero_with_existing_fail_verdict(
    tmp_path: Path,
) -> None:
    reports = [report() for _ in range(3)]
    for item, score in zip(reports, [0.980, 0.981, 0.20]):
        item["widths"]["1440"]["slices"][0]["ssim"] = score
    paths = save(tmp_path, reports)
    out = tmp_path / "large-regression.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--baseline",
            *map(str, paths[:2]),
            "--candidate",
            str(paths[2]),
            "--out",
            str(out),
        ],
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 1
    result = json.loads(out.read_text())
    assert result["verdict"] == "REVIEW"
    assert result["counts"]["outside-baseline-range"] == 1
    assert (
        next(row for row in result["rows"] if row["field"] == "verdict")["values"] == ["FAIL"] * 3
    )


@pytest.mark.parametrize(
    "candidate_scores,verdict",
    [
        ([0.9805, 0.5], "INCONCLUSIVE"),
        ([0.2, 0.5], "REVIEW"),
        ([0.9805, 0.6], "REVIEW"),
        ([0.99, 0.5], "REVIEW"),
    ],
)
def test_ambiguous_duplicate_metrics_use_group_bounds(
    tmp_path: Path, candidate_scores: list[float], verdict: str
) -> None:
    reports = [report() for _ in range(3)]
    for item, scores in zip(reports, [[0.980, 0.5], [0.981, 0.5], candidate_scores]):
        item["widths"]["1440"]["slices"] = [
            {"offset": 0, "ssim": score, "pass": False} for score in scores
        ]
    reports[-1]["widths"]["1440"]["slices"].reverse()
    result = benchmark.compare(save(tmp_path, reports))
    assert result["verdict"] == verdict
    row = next(row for row in result["rows"] if row["field"].endswith("/ssim"))
    assert row["values"] == [
        {"ambiguousValues": [0.980, 0.5]},
        {"ambiguousValues": [0.981, 0.5]},
        {"ambiguousValues": list(reversed(candidate_scores))},
    ]
    raw = next(row for row in result["rows"] if row["field"].endswith("/rawObservations"))
    assert [value["ambiguousRows"] for value in raw["values"]] == [
        item["widths"]["1440"]["slices"] for item in reports
    ]
    assert raw["classification"] == "ambiguous-identity"


@pytest.mark.parametrize("mutation", ["more-failures", "new-fail-state", "count"])
def test_ambiguous_groups_keep_state_and_count_controls(tmp_path: Path, mutation: str) -> None:
    reports = [report() for _ in range(3)]
    entries = [{"name": "hover", "status": "pass"}, {"name": "hover", "status": "fail"}]
    for item in reports:
        item["widths"]["1440"]["checks"] = copy.deepcopy(entries)
    candidate = reports[-1]["widths"]["1440"]["checks"]
    if mutation == "more-failures":
        candidate[0]["status"] = "fail"
    elif mutation == "new-fail-state":
        candidate[0]["status"] = "unmeasurable"
    else:
        candidate.append(copy.deepcopy(candidate[-1]))
    result = benchmark.compare(save(tmp_path, reports))
    assert result["verdict"] == "REVIEW"


def test_duplicate_measurement_reordering_does_not_invent_identity(tmp_path: Path) -> None:
    original = report()
    original["widths"]["1440"]["slices"] *= 2
    candidate = copy.deepcopy(original)
    candidate["widths"]["1440"]["slices"].reverse()
    result = benchmark.compare(save(tmp_path, [original, original, candidate]))
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["counts"]["ambiguous-identity"]
    assert not any("sha256=" in row["field"] for row in result["rows"])


@pytest.mark.parametrize(
    "first,second,candidate,verdict",
    [
        ([0.1, 0.9, 0.98], [0.1, 0.9, 0.98], [0.1, 0.2, 0.98], "REVIEW"),
        ([0.1, 0.9, 0.98], [0.1, 0.91, 0.98], [0.1, 0.2, 0.98], "REVIEW"),
        ([0.1, 0.9, 0.98], [0.1, 0.91, 0.98], [0.98, 0.905, 0.1], "INCONCLUSIVE"),
        ([0.1, 0.9, 0.98], [0.1, 0.9, 0.98], [0.98, 0.9, 0.1], "INCONCLUSIVE"),
        ([0.1, 0.2, 0.98], [0.1, 0.2, 0.98], [0.1, 0.9, 0.98], "REVIEW"),
    ],
)
def test_ambiguous_numeric_middle_ranks_are_compared_without_row_identity(
    tmp_path: Path,
    first: list[float],
    second: list[float],
    candidate: list[float],
    verdict: str,
) -> None:
    reports = [report() for _ in range(3)]
    for item, scores in zip(reports, [first, second, candidate]):
        item["widths"]["1440"]["slices"] = [
            {"offset": 0, "ssim": score, "pass": False} for score in scores
        ]
    result = benchmark.compare(save(tmp_path, reports))
    assert result["verdict"] == verdict
    raw = next(row for row in result["rows"] if row["field"].endswith("/ssim"))
    assert raw["values"] == [{"ambiguousValues": scores} for scores in [first, second, candidate]]
    assert raw["classification"] == (
        "ambiguous-identity"
        if verdict == "INCONCLUSIVE"
        else "outside-baseline-range"
        if first != second
        else "stable-change"
    )


@pytest.mark.parametrize("cause", ["noiseBoundRows", "stochasticWidths"])
def test_final_eligibility_veto_is_an_observation(tmp_path: Path, cause: str) -> None:
    original = report()
    original["scope"].update(mode="final", acceptanceEligible=True)
    veto = copy.deepcopy(original)
    veto["scope"]["acceptanceEligible"] = False
    if cause == "noiseBoundRows":
        veto["scope"][cause] = 1
        veto["noiseBound"] = {"rows": 1}
    else:
        veto["scope"][cause] = [1440]
        veto["stochastic"] = {"widths": [1440]}
    paths = save(tmp_path, [veto, original, original])
    before = [path.read_bytes() for path in paths]
    result = benchmark.compare(paths)
    rows = {r["field"]: r for r in result["rows"]}
    assert result["verdict"] == "INCONCLUSIVE"
    assert rows["scope/acceptanceEligible"]["values"] == [False, True, True]
    assert rows["scope/" + cause]["classification"] == "baseline-variable"
    assert [path.read_bytes() for path in paths] == before
    assert benchmark.compare([paths[1], paths[2], paths[0]])["verdict"] == "REVIEW"


@pytest.mark.parametrize(
    "change",
    [
        {"acceptanceEligible": False},
        {"acceptanceEligible": False, "noiseBoundRows": 2},
        {"acceptanceEligible": False, "stochasticWidths": [390]},
        {"acceptanceEligible": 1},
        {"mode": "iteration"},
        {"diagnosticOnly": True},
        {"hoverReplay": True},
        {"primaryWidth": 390},
    ],
)
def test_veto_cannot_hide_missing_evidence_or_input_drift(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    original = report()
    original["scope"].update(mode="final", primaryWidth=1440, acceptanceEligible=True)
    candidate = copy.deepcopy(original)
    candidate["scope"].update(change)
    candidate["noiseBound"] = {"rows": 1}
    candidate["stochastic"] = {"widths": [1440]}
    with pytest.raises(ValueError):
        benchmark.compare(save(tmp_path, [original, original, candidate]))


def test_final_eligibility_veto_contradicts_limited_tier(tmp_path: Path) -> None:
    original = report()
    original["scope"].update(mode="final", acceptanceEligible=True)
    candidate = copy.deepcopy(original)
    candidate["scope"].update(acceptanceEligible=False, noiseBoundRows=1)
    candidate["noiseBound"] = {"rows": 1}
    candidate["completion"]["fastQaTier"] = "PASS_WITH_CHECKER_LIMITS"
    with pytest.raises(ValueError, match="contradicts"):
        benchmark.compare(save(tmp_path, [original, original, candidate]))
