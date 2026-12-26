"""Explicit matrix manifests keep site scopes and evaluation cohorts separate."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/clone-qa-matrix.py"
SPEC = importlib.util.spec_from_file_location("clone_qa_matrix", SCRIPT)
assert SPEC and SPEC.loader
matrix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(matrix)


def report(url: str, widths: list[int]) -> dict[str, Any]:
    checker = {"treeSha256": "fixed"}
    return {
        "component": "demo",
        "refUrl": url,
        "implUrl": "http://127.0.0.1:8641/",
        "verdict": "FAIL",
        "pass": False,
        "health": {"pass": True},
        "completion": {"tier": "INCOMPLETE", "gradedBy": checker},
        "checker": checker,
        "implementationInputs": {"files": {"src/App.tsx": "fixed"}},
        "scope": {
            "requestedWidths": widths,
            "requiredRenderedWidths": widths,
            "executedWidths": widths,
        },
        "widths": {
            str(width): {
                "checks": [{"name": "motion", "status": "unmeasurable", "pass": False}],
                "scrollStatus": "unmeasurable",
                "scrollCoverage": {"complete": False},
                "slices": [
                    {"offset": 0, "ssim": 1.0, "pass": False, "selfCalibration": {"pass": False}}
                ],
            }
            for width in widths
        },
    }


def make_manifest(tmp_path: Path) -> Path:
    cases = []
    for i, (url, widths, cohort) in enumerate(
        [
            ("https://a.test/", [1440, 768, 390], "development"),
            ("https://a.test/about", [1440, 390], "development"),
            ("https://b.test/", [1440], "independent"),
        ]
    ):
        paths = []
        for arm in range(3):
            path = tmp_path / f"report-{i}-{arm}.json"
            data = report(url, widths)
            data["runId"] = f"capture-{i}-{arm}"
            if i == 0 and arm == 2:
                data["widths"]["390"]["checks"][0]["status"] = "fail"
            path.write_text(json.dumps(data))
            paths.append(path.name)
        cases.append(
            {
                "id": f"case-{i}",
                "refUrl": url,
                "implUrl": "http://127.0.0.1:8641/",
                "widths": widths,
                "cohort": cohort,
                "baseline": paths[:2],
                "candidate": paths[2:],
            }
        )
    manifest = tmp_path / "matrix.json"
    manifest.write_text(json.dumps({"schemaVersion": 1, "cases": cases}))
    return manifest


def test_matrix_keeps_responsive_routes_and_cohorts_separate(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    result = matrix.compare_matrix(path)
    assert result["verdict"] == "REVIEW"
    assert result["cohorts"]["development"]["caseCount"] == 2
    assert result["cohorts"]["independent"] == {
        "caseCount": 1,
        "verdict": "UNCHANGED",
        "counts": {"UNCHANGED": 1},
        "fieldChanges": result["cases"][2]["comparison"]["counts"],
    }
    coverage = result["cases"][0]["coverage"][0]
    assert coverage["officialVerdict"] == "FAIL"
    assert coverage["completionTier"] == "INCOMPLETE"
    assert coverage["widths"]["1440"]["slices"] == {"unmeasurable": 1}
    assert coverage["widths"]["1440"]["checks"] == {"unmeasurable": 1}
    assert result["cases"][1]["refUrl"].endswith("/about")
    assert result["cases"][0]["widths"] == [1440, 768, 390]


@pytest.mark.parametrize(
    "mutation", ["id", "scope", "reuse", "cohort", "width-duplicate", "no-candidate"]
)
def test_invalid_manifest_and_reused_evidence_rejected(tmp_path: Path, mutation: str) -> None:
    path = make_manifest(tmp_path)
    data = json.loads(path.read_text())
    first, second = data["cases"][:2]
    if mutation == "id":
        second["id"] = first["id"]
    elif mutation == "scope":
        second.update({key: first[key] for key in ("cohort", "refUrl", "implUrl", "widths")})
    elif mutation == "reuse":
        second["candidate"] = first["candidate"]
    elif mutation == "cohort":
        first["cohort"] = "unspecified"
    elif mutation == "width-duplicate":
        first["widths"] = [1440, 1440]
    else:
        first["candidate"] = []
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        matrix.compare_matrix(path)


@pytest.mark.parametrize("mutation", ["url", "widths", "missing-report", "source-drift"])
def test_report_manifest_mismatch_and_invalid_case_cannot_pass(
    tmp_path: Path, mutation: str
) -> None:
    path = make_manifest(tmp_path)
    source = tmp_path / "report-0-2.json"
    value = json.loads(source.read_text())
    if mutation == "missing-report":
        source.unlink()
        with pytest.raises(OSError):
            matrix.compare_matrix(path)
        return
    if mutation == "url":
        value["refUrl"] = "https://wrong.test/"
    elif mutation == "widths":
        value["scope"]["requestedWidths"] = [1440]
    else:
        value["implementationInputs"]["files"]["src/App.tsx"] = "drifted"
    source.write_text(json.dumps(value))
    result = matrix.compare_matrix(path)
    assert result["verdict"] == "INVALID"
    assert result["cases"][0]["verdict"] == "INVALID"
    assert result["cohorts"]["independent"]["verdict"] == "UNCHANGED"


def test_coverage_retains_missing_widths_failures_and_noise_bound() -> None:
    value = report("https://a.test/", [1440, 390])
    del value["widths"]["390"]
    value["widths"]["1440"]["slices"] = [
        {"offset": 0, "pass": True, "ssim": 1.0},
        {"offset": 900, "pass": False, "ssim": 0.2},
        {"offset": 1800, "pass": False, "status": "noise-bound"},
    ]
    result = matrix.coverage(value)
    assert result["missingWidths"] == [390]
    assert result["widths"]["1440"]["slices"] == {"pass": 1, "fail": 1, "noiseBound": 1}


def test_no_independent_case_is_not_measured(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    data = json.loads(path.read_text())
    data["cases"] = data["cases"][:2]
    path.write_text(json.dumps(data))
    result = matrix.compare_matrix(path)
    assert result["cohorts"]["independent"]["verdict"] == "NOT_MEASURED"
    assert result["cohorts"]["independent"]["caseCount"] == 0


def test_cli_creates_fresh_output_and_preserves_all_inputs(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    inputs = {file: file.read_bytes() for file in tmp_path.glob("*.json")}
    out = tmp_path / "result.json"
    command = [sys.executable, str(SCRIPT), "--manifest", str(path), "--out", str(out)]
    completed = subprocess.run(command, capture_output=True, timeout=30)
    assert completed.returncode == 1
    assert all(file.read_bytes() == value for file, value in inputs.items())
    before = out.read_bytes()
    assert subprocess.run(command, capture_output=True, timeout=30).returncode == 2
    assert out.read_bytes() == before


def test_hardlinked_evidence_cannot_leak_across_cohorts(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    data = json.loads(path.read_text())
    alias = tmp_path / "alias.json"
    alias.hardlink_to(tmp_path / data["cases"][0]["candidate"][0])
    data["cases"][-1]["candidate"] = [alias.name]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="reused"):
        matrix.compare_matrix(path)


def test_saved_old_and_bounded_reports_use_explicit_development_manifest(tmp_path: Path) -> None:
    root = SCRIPT.parents[2] / "tmp/handoff-1226/improve2"
    cases = []
    inputs = {}
    for site in ("baseline", "monument", "pda", "surya"):
        paths = [
            root / run / site / "tmp/ref" / site / "fast-qa.json"
            for run in ("old1", "old2", "bounded1")
        ]
        if not all(path.is_file() for path in paths):
            pytest.skip("saved development evidence is local-only")
        for path in paths:
            inputs[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        sample = json.loads(paths[0].read_text())
        cases.append(
            {
                "id": site,
                "cohort": "development",
                "refUrl": sample["refUrl"],
                "implUrl": sample["implUrl"],
                "widths": sample["scope"]["requestedWidths"],
                "baseline": list(map(str, paths[:2])),
                "candidate": [str(paths[-1])],
            }
        )
    manifest = tmp_path / "saved-matrix.json"
    manifest.write_text(json.dumps({"schemaVersion": 1, "cases": cases}))
    result = matrix.compare_matrix(manifest)
    assert len(result["cases"]) == 4
    assert result["cohorts"]["independent"]["verdict"] == "NOT_MEASURED"
    assert all(case["verdict"] != "INVALID" for case in result["cases"]), [
        (case["id"], case.get("error")) for case in result["cases"]
    ]
    assert all(
        hashlib.sha256(path.read_bytes()).hexdigest() == value for path, value in inputs.items()
    )


def test_overlapping_responsive_viewports_cannot_double_count_case(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    data = json.loads(path.read_text())
    first, second = data["cases"][:2]
    second["refUrl"] = first["refUrl"]
    second["widths"] = [1440]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="duplicate URL/viewport"):
        matrix.compare_matrix(path)


def test_copied_reports_cannot_be_relabelled_as_independent(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    data = json.loads(path.read_text())
    first, last = data["cases"][0], data["cases"][-1]
    copied = tmp_path / "copied.json"
    copied.write_bytes((tmp_path / first["candidate"][0]).read_bytes())
    last["candidate"] = [copied.name]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="copied report reused"):
        matrix.compare_matrix(path)


def test_rendered_failure_is_not_counted_as_passing_slice() -> None:
    value = report("https://a.test/", [1440])
    value["widths"]["1440"]["slices"] = [
        {"offset": 0, "pass": True, "ssim": 1.0, "rendered": {"pass": False, "ssim": 0.2}}
    ]
    assert matrix.coverage(value)["widths"]["1440"]["slices"] == {"fail": 1}


def test_unmeasured_transition_with_pass_flag_is_not_measured_coverage() -> None:
    raw = report("https://example.test/", [390])
    raw["widths"]["390"]["checks"] = [
        {"name": "transition-fires", "pass": True, "status": "not-measured"}
    ]
    assert matrix.coverage(raw)["widths"]["390"]["checks"] == {"unmeasurable": 1}


@pytest.mark.parametrize(
    "key,value", [("refUrl", 123), ("implUrl", None), ("refUrl", ["https://a.test/"])]
)
def test_malformed_url_values_fail_with_invalid_exit(tmp_path: Path, key: str, value: Any) -> None:
    path = make_manifest(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["cases"][0][key] = value
    path.write_text(json.dumps(manifest))
    out = tmp_path / "result.json"
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--manifest", str(path), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 2
    assert "Traceback" not in completed.stderr
    assert not out.exists()


@pytest.mark.parametrize(
    "fidelity",
    [
        None,
        [],
        {"settled": None},
        {"settled": {"widths": None}},
        {"settled": {"widths": {"1440": None}}},
    ],
)
def test_malformed_fidelity_is_invalid_case_and_preserves_other_cases(
    tmp_path: Path, fidelity: Any
) -> None:
    path = make_manifest(tmp_path)
    source = tmp_path / "report-0-2.json"
    raw = json.loads(source.read_text())
    raw["fidelity"] = fidelity
    source.write_text(json.dumps(raw))
    result = matrix.compare_matrix(path)
    assert result["verdict"] == "INVALID"
    assert result["cases"][0]["verdict"] == "INVALID"
    assert len(result["cases"]) == 3
    assert result["cases"][2]["verdict"] == "UNCHANGED"


@pytest.mark.parametrize("arm,index", [("baseline", 1), ("candidate", 0)])
def test_reserialized_report_cannot_fake_another_repeat_or_candidate(
    tmp_path: Path, arm: str, index: int
) -> None:
    path = make_manifest(tmp_path)
    manifest = json.loads(path.read_text())
    first = manifest["cases"][0]
    source = tmp_path / first["baseline"][0]
    target = tmp_path / first[arm][index]
    target.write_text(json.dumps(json.loads(source.read_text()), indent=4, sort_keys=True))
    with pytest.raises(ValueError, match="copied report reused"):
        matrix.compare_matrix(path)


def test_run_identity_blocks_modified_copy(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    first = tmp_path / "report-0-0.json"
    target = tmp_path / "report-0-1.json"
    original, changed = json.loads(first.read_text()), json.loads(target.read_text())
    changed["runId"] = original["runId"]
    changed["captureNote"] = "reformatted and modified metadata"
    target.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="capture run reused"):
        matrix.compare_matrix(path)


def test_existing_artifact_receipt_is_used_without_new_run_fields(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    for index in (0, 1):
        target = tmp_path / f"report-0-{index}.json"
        changed = json.loads(target.read_text())
        del changed["runId"]
        changed["scope"]["artifactRoot"] = f"scratch-{index}/tmp/ref/demo/qa-attempts/same-capture"
        target.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="capture run reused"):
        matrix.compare_matrix(path)


def test_same_reference_width_cannot_leak_to_another_cohort_or_implementation(
    tmp_path: Path,
) -> None:
    path = make_manifest(tmp_path)
    manifest = json.loads(path.read_text())
    first, independent = manifest["cases"][0], manifest["cases"][-1]
    independent["refUrl"] = first["refUrl"]
    independent["implUrl"] = "http://127.0.0.1:8648/"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="duplicate URL/viewport"):
        matrix.compare_matrix(path)


@pytest.mark.parametrize("status", sorted(matrix.NOT_MEASURED))
def test_slices_and_checks_share_not_measured_statuses(status: str) -> None:
    raw = report("https://example.test/", [390])
    row = raw["widths"]["390"]
    row["slices"] = [{"offset": 0, "status": status, "pass": True, "ssim": 1.0}]
    row["checks"] = [{"name": "hover", "status": status, "pass": True}]
    counted = matrix.coverage(raw)["widths"]["390"]
    assert counted["slices"] == counted["checks"] == {"unmeasurable": 1}


def test_missing_requested_width_is_separate_from_required_scope() -> None:
    raw = report("https://example.test/", [375, 1440])
    raw["scope"]["requiredRenderedWidths"] = [1440]
    del raw["widths"]["375"]
    counted = matrix.coverage(raw)
    assert counted["missingWidths"] == []
    assert counted["missingRequestedWidths"] == [375]


def test_serialization_failure_does_not_reserve_output_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "result.json"
    monkeypatch.setattr(
        matrix, "compare_matrix", lambda _path: {"verdict": "REVIEW", "invalid": float("nan")}
    )
    monkeypatch.setattr(
        sys, "argv", [str(SCRIPT), "--manifest", str(tmp_path / "unused"), "--out", str(out)]
    )
    with pytest.raises(SystemExit) as stopped:
        matrix.main()
    assert stopped.value.code == 2
    assert not out.exists()


def test_changed_optional_run_label_cannot_hide_reused_artifact_receipt(tmp_path: Path) -> None:
    path = make_manifest(tmp_path)
    for index in (0, 1):
        target = tmp_path / f"report-0-{index}.json"
        changed = json.loads(target.read_text())
        changed["scope"]["artifactRoot"] = "qa-attempts/same-capture"
        target.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="capture run reused"):
        matrix.compare_matrix(path)
