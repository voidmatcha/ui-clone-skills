"""Completion rechecks recorded measurements rather than stored success labels."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from ui_clone.completion import _check_completion, _measurement_problem, check_completion
from ui_clone.fast.checker_limits import TIER_LIMITS
from ui_clone.fast.completion import main
from ui_clone.fast.qa import heights_match
from ui_clone.impl_inputs import snapshot_impl_inputs


def evidence(tmp_path: Path, reference_height: float, implementation_height: float) -> tuple[Path, Path]:
    ref = tmp_path / "tmp" / "ref" / "page"
    ref.mkdir(parents=True)
    impl = tmp_path / "impl"
    impl.mkdir()
    (impl / "index.html").write_text("<main>Recorded page</main>")
    (ref / "recon.json").write_text(json.dumps({"url": "https://example.org"}))
    widths = {}
    for width in (1440, 768, 390, 1024, 1280, 1600):
        names = ["typography-parity", "runtime-image-validity"] if width in (1440, 768, 390) else []
        if width == 1440:
            names += ["keyframes-diff", "reveal-trigger", "transition-fires"]
        widths[str(width)] = {
            "width": width, "band": width not in (1440, 768, 390), "pass": True,
            "docHeightRef": reference_height, "docHeightImpl": implementation_height,
            "heightPass": True, "scrollStatus": "measured", "scrollIssue": None,
            "checks": [{"name": name, "pass": True} for name in names], "sections": [],
            "slices": [{"offset": 0, "diffFraction": 0, "ssim": 1, "pass": True,
                        "effectiveSliceThreshold": 0.03, "effectiveSsimThreshold": 0.9}],
        }
    report = {
        "pass": True,
        "scope": {"mode": "final", "acceptanceEligible": True,
                  "executedWidths": [1440, 768, 390, 1024, 1280, 1600]},
        "widths": widths,
        "health": {"pass": True, "checks": [{"name": name, "pass": True} for name in (
            "impl-reachable", "stale-build", "unresolved-imports", "blank-viewport",
            "console-errors", "mobile-overflow", "implementation-inputs",
        )]},
        "opaqueFrames": {"pass": True, "status": "not-recorded", "frames": []},
        "gpu": [], "implementationInputs": snapshot_impl_inputs(impl),
    }
    (ref / "fast-qa.json").write_text(json.dumps(report))
    return ref, impl


@pytest.mark.parametrize("reference,implementation", [(900, 1800), (9000, 900), (900, 1000)])
def test_stale_height_success_label_cannot_accept_mismatched_page(
    tmp_path: Path, reference: float, implementation: float,
) -> None:
    assert not heights_match(reference, implementation)
    ref, impl = evidence(tmp_path, reference, implementation)
    accepted = check_completion(ref, impl)
    assert accepted["accepted"] is False
    assert "height" in accepted["reason"]
    assert accepted["wholeCloneCertified"] is False
    assert main([ref.name, "--ref-root", str(ref.parent), "--impl-root", str(impl)]) == 1
    refreshed = json.loads((ref / "fast-qa.json").read_text())
    assert refreshed["acceptance"]["accepted"] is False
    assert refreshed["completion"]["tier"] == "INCOMPLETE"


@pytest.mark.parametrize("reference,implementation", [(900, 900), (900, 901), (9000, 9010)])
def test_height_recheck_keeps_existing_tolerance(
    tmp_path: Path, reference: float, implementation: float,
) -> None:
    assert heights_match(reference, implementation)
    ref, impl = evidence(tmp_path, reference, implementation)
    assert check_completion(ref, impl)["accepted"] is True
    assert main([ref.name, "--ref-root", str(ref.parent), "--impl-root", str(impl)]) == 0


@pytest.mark.parametrize("missing", ["effectiveSliceThreshold", "effectiveSsimThreshold"])
def test_a_passing_slice_without_its_recorded_limit_is_not_accepted(tmp_path: Path, missing: str) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    del report["widths"]["1440"]["slices"][0][missing]
    path.write_text(json.dumps(report))
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert "effective thresholds" in result["reason"]


def _set_scroll_issue(report: dict[str, Any], width: dict[str, Any]) -> None:
    width["scrollIssue"] = "the page stopped before the requested offset"


def _fail_slice(report: dict[str, Any], width: dict[str, Any]) -> None:
    width["slices"][0].update({"pass": False, "ssim": 0.5})


def _noise_bound_slice(report: dict[str, Any], width: dict[str, Any]) -> None:
    width["slices"][0]["status"] = "noise-bound"


def _impossible_ssim(report: dict[str, Any], width: dict[str, Any]) -> None:
    width["slices"][0]["ssim"] = 1.5


def _fail_section(report: dict[str, Any], width: dict[str, Any]) -> None:
    width["sections"] = [{"status": "fail"}]


def _malformed_section(report: dict[str, Any], width: dict[str, Any]) -> None:
    width["sections"] = ["pass"]


def _fail_gpu(report: dict[str, Any], width: dict[str, Any]) -> None:
    report["gpu"] = [{"verdict": "fail"}]


def _fail_opaque_frame(report: dict[str, Any], width: dict[str, Any]) -> None:
    report["opaqueFrames"]["frames"] = [{"verdict": "unmeasured"}]


def _no_widths(report: dict[str, Any], width: dict[str, Any]) -> None:
    report["widths"] = {}


def _entry_twice(report: dict[str, Any], width: dict[str, Any]) -> None:
    report["scope"]["entrySelector"] = "#enter"
    row = {"name": "entry-button", "pass": True, "selector": "#enter", "activated": True}
    width["checks"] += [row, dict(row)]


def _entry_other_button(report: dict[str, Any], width: dict[str, Any]) -> None:
    report["scope"]["entrySelector"] = "#enter"
    width["checks"].append({"name": "entry-button", "pass": True, "selector": "#other", "activated": True})


@pytest.mark.parametrize("change", [
    _set_scroll_issue, _fail_slice, _noise_bound_slice, _impossible_ssim, _fail_section,
    _malformed_section, _fail_gpu, _fail_opaque_frame, _no_widths, _entry_twice, _entry_other_button,
])
def test_one_bad_row_under_passing_labels_is_not_accepted(
    tmp_path: Path, change: Callable[[dict[str, Any], dict[str, Any]], None],
) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    change(report, report["widths"]["1440"])
    assert _measurement_problem(report) is not None
    path.write_text(json.dumps(report))
    assert check_completion(ref, impl)["accepted"] is False


def test_measured_rows_that_pass_or_do_not_apply_are_accepted(tmp_path: Path) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    report["gpu"] = [{"verdict": "pass"}, {"verdict": "skip"}]
    report["opaqueFrames"]["frames"] = [{"verdict": "skip"}]
    report["widths"]["1440"]["sections"] = [{"status": status} for status in ("pass", "skip", "missing")]
    assert _measurement_problem(report) is None


def test_refresh_checks_the_source_folder_the_report_recorded(tmp_path: Path) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    site = impl.rename(tmp_path / "site")
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    report["implementationInputs"] = snapshot_impl_inputs(site)
    path.write_text(json.dumps(report))
    # A folder with the default name must not stand in for the recorded one.
    impl.mkdir()
    (impl / "index.html").write_text("<main>Another page</main>")
    command = [ref.name, "--ref-root", str(ref.parent)]
    assert main(command) == 0
    (site / "index.html").write_text("<main>Changed after QA</main>")
    assert main(command) == 1
    refreshed = json.loads(path.read_text())
    assert refreshed["acceptance"]["reason"] in refreshed["completion"]["incompleteReasons"]


@pytest.mark.parametrize("name", [
    "keyframes-diff", "reveal-trigger", "transition-fires", "typography-parity", "runtime-image-validity",
])
def test_a_report_without_an_explicit_scope_still_needs_each_main_check(tmp_path: Path, name: str) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    main_width = report["widths"]["1440"]
    main_width["checks"] = [row for row in main_width["checks"] if row["name"] != name]
    assert _measurement_problem(report) == "width 1440: required page checks are missing, malformed, or failing"


@pytest.mark.parametrize(("fast", "passed", "stored", "accepted"), [
    ("PASS", True, None, True), ("PASS", False, None, False),
    (TIER_LIMITS, False, TIER_LIMITS, True), (TIER_LIMITS, True, None, False), (TIER_LIMITS, True, "PASS", False),
    ("INCOMPLETE", True, TIER_LIMITS, False),
])
def test_a_limited_tier_needs_its_own_evidence(
    tmp_path: Path, fast: str, passed: bool, stored: str | None, accepted: bool,
) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    report["pass"] = passed
    if stored:
        report["completion"] = {"tier": stored}
    path.write_text(json.dumps(report))
    derived = {"tier": TIER_LIMITS, "fastQaTier": fast, "motionFamilies": {}, "incompleteReasons": [], "coverageText": ""}
    result = _check_completion(ref, impl, derive=lambda *_: derived)
    assert result["accepted"] is accepted


@pytest.mark.parametrize(("noise", "verdict"), [(None, "FAIL"), ({"onlyNoiseBound": False}, "FAIL"), ({"onlyNoiseBound": True}, "NOISE-BOUND")])
def test_refresh_keeps_a_failure_labeled_as_what_it_is(tmp_path: Path, noise: dict[str, bool] | None, verdict: str) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    report.update({"pass": False, "noiseBound": noise})
    path.write_text(json.dumps(report))
    assert main([ref.name, "--ref-root", str(ref.parent), "--impl-root", str(impl)]) == 1
    refreshed = json.loads(path.read_text())
    assert refreshed["verdict"] == verdict
    assert refreshed["motionReview"] and refreshed["gpuTrack"]


def test_a_required_experience_is_worked_out_again_on_a_later_refresh(tmp_path: Path) -> None:
    ref, impl = evidence(tmp_path, 900, 900)
    command = [ref.name, "--ref-root", str(ref.parent), "--impl-root", str(impl)]
    assert main([*command, "--require-experience", "a" * 64]) != 0
    path = ref / "fast-qa.json"
    report = json.loads(path.read_text())
    first = dict(report["experience"])
    # An older stored success must be worked out again, not carried over.
    report["experience"]["tier"] = "PASS"
    path.write_text(json.dumps(report))
    main(command)
    assert json.loads(path.read_text())["experience"] == first
