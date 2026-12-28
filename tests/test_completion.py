"""Read-only completion acceptance is bound to explicit source evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from ui_clone.completion import check_completion
from ui_clone.hooks.default_done import _qa_problem
from ui_clone.impl_inputs import snapshot_impl_inputs

HEALTH_CHECKS = (
    "impl-reachable", "stale-build", "unresolved-imports", "blank-viewport",
    "console-errors", "mobile-overflow", "implementation-inputs",
)


def _width(width: int) -> dict[str, Any]:
    # run_qa runs content/motion checks on main widths; desktop bands use slices.
    names = ["typography-parity", "runtime-image-validity"] if width in (1440, 768, 390) else []
    if width == 1440:
        names += ["keyframes-diff", "reveal-trigger", "transition-fires"]
    return {
        "width": width, "band": width not in (1440, 768, 390), "pass": True,
        "docHeightRef": 900, "docHeightImpl": 900, "heightPass": True,
        "scrollStatus": "measured", "scrollIssue": None,
        "checks": [{"name": name, "pass": True} for name in names], "sections": [],
        "slices": [{"offset": 0, "diffFraction": 0.0, "ssim": 1.0, "pass": True,
                    "effectiveSliceThreshold": 0.03, "effectiveSsimThreshold": 0.9}],
    }


def _evidence(tmp_path: Path) -> tuple[Path, Path, dict[str, Any]]:
    ref = tmp_path / "tmp" / "ref" / "site"
    ref.mkdir(parents=True)
    (ref / "recon.json").write_text(json.dumps({"url": "https://example.org"}))
    impl = tmp_path / "impl"
    impl.mkdir()
    (impl / "index.html").write_text("<main>Reference</main>")
    report: dict[str, Any] = {
        "pass": True,
        "scope": {"mode": "final", "acceptanceEligible": True,
                  "executedWidths": [1440, 768, 390, 1024, 1280, 1600]},
        "widths": {str(width): _width(width) for width in (1440, 768, 390, 1024, 1280, 1600)},
        "health": {"pass": True, "checks": [{"name": name, "pass": True} for name in HEALTH_CHECKS]},
        "opaqueFrames": {"pass": True, "status": "not-recorded", "frames": []},
        "gpu": [],
        "implementationInputs": snapshot_impl_inputs(impl),
    }
    _write(ref, report)
    return ref, impl, report


def _write(ref: Path, report: dict[str, Any]) -> None:
    (ref / "fast-qa.json").write_text(json.dumps(report))


def test_acceptance_returns_current_tier_without_certifying_clone(tmp_path: Path) -> None:
    ref, impl, _report = _evidence(tmp_path)
    result = check_completion(ref, impl)
    assert result["accepted"] is True
    assert result["reason"] is None
    assert result["completion"]["tier"] == "PASS"
    assert result["wholeCloneCertified"] is False


def test_public_acceptance_requires_fingerprint_but_hook_retains_legacy(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    del report["implementationInputs"]
    _write(ref, report)
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert "fingerprint is missing" in result["reason"]
    assert _qa_problem(ref, tmp_path) is None


def test_public_rejects_rowless_report_but_hook_retains_legacy(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    for field in ("widths", "health", "gpu", "opaqueFrames"):
        del report[field]
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is False
    assert _qa_problem(ref, tmp_path) is None


@pytest.mark.parametrize("problem", [
    "absent_widths", "empty_widths", "missing_width", "extra_width", "wrong_width",
    "malformed_width", "missing_slices", "empty_slices", "malformed_slice",
    "label_only_slice", "missing_metric", "nonfinite_metric", "boolean_metric",
    "missing_height", "missing_health", "empty_health", "failed_health_row",
    "missing_gpu", "missing_opaque", "failed_opaque_row", "missing_checks",
    "empty_main_checks", "missing_sections", "malformed_sections", "missing_health_check",
    "duplicate_scope", "boolean_width", "nonfinite_height", "oversized_height", "invalid_offset",
])
def test_public_rejects_absent_or_malformed_measurements(tmp_path: Path, problem: str) -> None:
    ref, impl, report = _evidence(tmp_path)
    width = report["widths"]["1440"]
    if problem == "absent_widths":
        del report["widths"]
    elif problem == "empty_widths":
        report["widths"] = {}
    elif problem == "missing_width":
        del report["widths"]["390"]
    elif problem == "extra_width":
        report["widths"]["1920"] = _width(1920)
    elif problem == "wrong_width":
        width["width"] = 390
    elif problem == "malformed_width":
        report["widths"]["1440"] = "bad"
    elif problem == "missing_slices":
        del width["slices"]
    elif problem == "empty_slices":
        width["slices"] = []
    elif problem == "malformed_slice":
        width["slices"] = ["bad"]
    elif problem == "label_only_slice":
        width["slices"] = [{"pass": True}]
    elif problem == "missing_metric":
        del width["slices"][0]["ssim"]
    elif problem == "nonfinite_metric":
        width["slices"][0]["ssim"] = float("nan")
    elif problem == "boolean_metric":
        width["slices"][0]["diffFraction"] = True
    elif problem == "missing_height":
        del width["heightPass"]
    elif problem == "missing_health":
        del report["health"]
    elif problem == "empty_health":
        report["health"]["checks"] = []
    elif problem == "failed_health_row":
        report["health"]["checks"][0]["pass"] = False
    elif problem == "missing_gpu":
        del report["gpu"]
    elif problem == "missing_opaque":
        del report["opaqueFrames"]
    elif problem == "failed_opaque_row":
        report["opaqueFrames"]["frames"] = [{"verdict": "incomplete"}]
    elif problem == "missing_checks":
        del width["checks"]
    elif problem == "empty_main_checks":
        width["checks"] = []
    elif problem == "missing_sections":
        del width["sections"]
    elif problem == "missing_health_check":
        report["health"]["checks"].pop(0)
    elif problem == "duplicate_scope":
        report["scope"]["executedWidths"].append(1440)
    elif problem == "boolean_width":
        width["width"] = True
    elif problem == "nonfinite_height":
        width["docHeightRef"] = float("inf")
    elif problem == "oversized_height":
        width["docHeightRef"] = 10 ** 400
    elif problem == "invalid_offset":
        width["slices"][0]["offset"] = -1
    else:
        width["sections"] = "bad"
    _write(ref, report)
    result = check_completion(ref, impl)
    assert result["accepted"] is False, problem
    assert result["reason"]


def test_public_accepts_additional_measured_band_when_declared(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    report["widths"]["1920"] = _width(1920)
    report["scope"]["executedWidths"].append(1920)
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is True


def _declare_scope(report: dict[str, Any], scope: str, rendered: list[int], bands: list[int]) -> None:
    required = rendered + bands
    report["scope"] = {
        "mode": "final", "acceptanceEligible": True, "acceptanceScope": scope,
        "requiredWidths": required, "requiredRenderedWidths": rendered,
        "requiredBandWidths": bands, "primaryWidth": rendered[0],
        "executedWidths": required, "bandWidths": bands,
    }
    report["widths"] = {str(width): _width(width) for width in required}
    for width in rendered:
        row = report["widths"][str(width)]
        row["band"] = False
        names = ["typography-parity", "runtime-image-validity"]
        if width == rendered[0]:
            names += ["keyframes-diff", "reveal-trigger", "transition-fires"]
        row["checks"] = [{"name": name, "pass": True} for name in names]


def test_explicit_desktop_completion_does_not_require_mobile_measurements(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "desktop", [1440], [])
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is True


def test_legacy_desktop_only_report_is_not_reclassified_as_complete(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    report["scope"]["executedWidths"] = [1440]
    report["widths"] = {"1440": report["widths"]["1440"]}
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is False


@pytest.mark.parametrize("width", [390, 768, 1024, 1280, 1600])
def test_explicit_responsive_completion_requires_each_declared_width(tmp_path: Path, width: int) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "responsive", [1440, 768, 390], [1024, 1280, 1600])
    del report["widths"][str(width)]
    report["scope"]["executedWidths"].remove(width)
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is False


def test_custom_primary_viewport_has_full_content_and_motion_checks(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "custom", [1280], [])
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is True


@pytest.mark.parametrize("name", [
    "typography-parity", "runtime-image-validity", "keyframes-diff", "reveal-trigger", "transition-fires",
])
def test_custom_primary_cannot_skip_content_or_motion_checks(tmp_path: Path, name: str) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "custom", [1280], [])
    row = report["widths"]["1280"]
    row["checks"] = [check for check in row["checks"] if check["name"] != name]
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is False


@pytest.mark.parametrize("band", [True, None, "false"])
def test_required_rendered_viewport_cannot_be_dom_band_only(tmp_path: Path, band: Any) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "custom", [1280], [])
    report["widths"]["1280"]["band"] = band
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is False


def test_extra_full_rendered_viewport_also_requires_content_checks(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "desktop", [1440], [])
    report["scope"]["executedWidths"].append(1280)
    report["widths"]["1280"] = _width(1280)
    report["widths"]["1280"]["band"] = False
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is False


@pytest.mark.parametrize("field", [
    "requiredWidths", "requiredRenderedWidths", "requiredBandWidths", "primaryWidth",
])
def test_explicit_scope_with_missing_declaration_fails_closed(tmp_path: Path, field: str) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "desktop", [1440], [])
    del report["scope"][field]
    _write(ref, report)
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert result["reason"]


def test_full_rendered_measurement_can_satisfy_required_band(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    _declare_scope(report, "responsive", [1440, 768, 390], [1024, 1280, 1600])
    row = report["widths"]["1280"]
    row["band"] = False
    row["checks"] = [{"name": name, "pass": True} for name in (
        "typography-parity", "runtime-image-validity",
    )]
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is True


@pytest.mark.parametrize("change", [
    {"diffFraction": 0.99}, {"ssim": 0.1},
    {"effectiveSliceThreshold": None}, {"effectiveSsimThreshold": float("nan")},
    {"rendered": {"pass": True, "ssim": 0.1, "effectiveSsimThreshold": 0.9}},
    {"rendered": {"pass": False, "ssim": 1.0, "effectiveSsimThreshold": 0.9}},
])
def test_passing_slice_must_agree_with_recorded_effective_thresholds(
    tmp_path: Path, change: dict[str, Any],
) -> None:
    ref, impl, report = _evidence(tmp_path)
    report["widths"]["1440"]["slices"][0].update(change)
    _write(ref, report)
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert "threshold" in result["reason"]


def test_public_preserves_effective_threshold_overrides_and_inclusive_boundaries(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    report["widths"]["1440"]["slices"][0].update({
        "diffFraction": 0.2, "ssim": 0.8,
        "effectiveSliceThreshold": 0.2, "effectiveSsimThreshold": 0.8,
        "rendered": {"pass": True, "ssim": 0.75, "effectiveSsimThreshold": 0.75},
    })
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"] is True


def test_rejects_evidence_bound_to_other_source(tmp_path: Path) -> None:
    ref, _impl, _report = _evidence(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "index.html").write_text("<main>Reference</main>")
    result = check_completion(ref, other)
    assert result["accepted"] is False
    assert "root does not match" in result["reason"]


@pytest.mark.parametrize("change", ["modify", "delete", "add"])
def test_fingerprint_rejects_changes_without_newer_mtime(tmp_path: Path, change: str) -> None:
    ref, impl, _report = _evidence(tmp_path)
    if change == "delete":
        (impl / "index.html").unlink()
    else:
        path = impl / ("index.html" if change == "modify" else "new.css")
        path.write_text("changed")
        os.utime(path, (1, 1))
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert "stale" in result["reason"]


def test_explicit_source_controls_motion_freshness_despite_env_and_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ref, impl, report = _evidence(tmp_path)
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True}}))
    transitions = ref / "transitions"
    transitions.mkdir()
    motion = transitions / "video-motion-result.txt"
    motion.write_text(
        "## Splash / intro (splash)\n\n✅ Splash / intro clean\n\n"
        "✅ all 1 mode(s) within SSIM threshold\n# video-motion-compare: COMPLETE\n"
    )
    os.utime(motion, (200, 200))
    os.utime(impl / "index.html", (300, 300))
    # Keep source fingerprints current while motion evidence predates the source.
    report["implementationInputs"] = snapshot_impl_inputs(impl)
    _write(ref, report)
    old = tmp_path / "old"
    old.mkdir()
    (old / "index.html").write_text("old source")
    os.utime(old / "index.html", (100, 100))
    monkeypatch.setenv("UI_CLONE_IMPL_ROOT", str(old))
    (ref / ".default-done-impl-root").write_text(str(old))
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert result["completion"]["motionFamilies"]["splash"]["status"] == "stale"


@pytest.mark.parametrize("problem", ["missing", "corrupt", "iteration", "failing", "motion_missing", "blocked", "bad_inputs"])
def test_acceptance_failures_remain_blocking(tmp_path: Path, problem: str) -> None:
    ref, impl, report = _evidence(tmp_path)
    if problem == "missing":
        (ref / "fast-qa.json").unlink()
    elif problem == "corrupt":
        (ref / "fast-qa.json").write_text("{broken")
    elif problem == "iteration":
        report["scope"] = {"mode": "iteration", "acceptanceEligible": False}
        _write(ref, report)
    elif problem == "failing":
        report["pass"] = False
        _write(ref, report)
    elif problem == "blocked":
        (ref / "recon.json").write_text(json.dumps({"captureStatus": "blocked"}))
    elif problem == "bad_inputs":
        report["implementationInputs"] = {"root": str(impl), "files": {}, "error": "unreadable"}
        _write(ref, report)
    else:
        (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True}}))
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert result["reason"]
    assert result["wholeCloneCertified"] is False


@pytest.mark.parametrize("problem", ["changed_source", "iteration", "missing_fingerprint", "wrong_root", "none"])
def test_completion_cli_uses_public_acceptance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], problem: str,
) -> None:
    from ui_clone.fast.completion import main

    ref, impl, report = _evidence(tmp_path)
    requested = impl
    if problem == "changed_source":
        (impl / "index.html").write_text("<main>Changed after QA</main>")
    elif problem == "iteration":
        report["scope"]["mode"] = "iteration"
        report["scope"]["acceptanceEligible"] = False
    elif problem == "missing_fingerprint":
        report.pop("implementationInputs")
    elif problem == "wrong_root":
        requested = tmp_path / "different-impl"
        requested.mkdir()
    _write(ref, report)
    before = (ref / "fast-qa.json").stat().st_mtime_ns
    code = main([ref.name, "--ref-root", str(ref.parent), "--impl-root", str(requested)])
    stored = json.loads((ref / "fast-qa.json").read_text())
    expected = problem == "none"
    assert (code == 0) is expected
    assert stored["acceptance"]["accepted"] is expected
    assert stored["completion"]["tier"] == ("PASS" if expected else "INCOMPLETE")
    assert ("completion: PASS\n" in capsys.readouterr().out) is expected
    assert (ref / "fast-qa.json").stat().st_mtime_ns == before


def test_completion_cli_uses_recorded_root_without_environment_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ui_clone.fast.completion import main

    ref, impl, _report = _evidence(tmp_path)
    monkeypatch.setenv("UI_CLONE_IMPL_ROOT", str(tmp_path / "unrelated"))
    assert main([ref.name, "--ref-root", str(ref.parent)]) == 0
    assert check_completion(ref, impl)["accepted"] is True


def test_nonfinite_independent_calibration_cannot_support_acceptance(tmp_path: Path) -> None:
    from ui_clone.fast import checker_limits as cl

    ref, impl, report = _evidence(tmp_path)
    sample = {"cloneDiff": float("nan"), "cloneSsim": float("nan"),
              "baselineDiff": float("nan"), "baselineSsim": float("nan")}
    receipt = {"requested": 2, "sliceThreshold": 0.03, "ssimThreshold": 0.9, "samples": [sample, sample]}
    row = report["widths"]["1440"]["slices"][0]
    row.update({"pass": False, "status": "noise-bound", "diffFraction": 0.5, "ssim": 0.5,
                "checkerLimit": {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt},
                "independentCalibration": {"samples": {"requested": 2, "items": [
                    {"cloneDiff": float("nan"), "cloneSsim": float("nan"),
                     "diffFraction": float("nan"), "ssim": float("nan")},
                ] * 2}}})
    report["pass"] = False
    report["widths"]["1440"]["pass"] = False
    report["completion"] = {"fastQaTier": cl.TIER_LIMITS}
    _write(ref, report)
    result = check_completion(ref, impl)
    assert result["accepted"] is False
    assert result["completion"]["tier"] == cl.TIER_INCOMPLETE


def test_completion_cli_preserves_valid_limited_acceptance(tmp_path: Path) -> None:
    from ui_clone.fast import checker_limits as cl
    from ui_clone.fast.completion import main

    ref, _impl, report = _evidence(tmp_path)
    sample = {"cloneDiff": 0.0, "cloneSsim": 1.0, "baselineDiff": 0.06, "baselineSsim": 0.88}
    receipt = cl.baseline_outlier_receipt([sample, sample], requested=2, slice_threshold=0.03, ssim_threshold=0.9)
    row = report["widths"]["1440"]["slices"][0]
    row.update({"pass": False, "status": "noise-bound", "diffFraction": 0.06, "ssim": 0.88,
                "checkerLimit": {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt},
                "independentCalibration": {"samples": {"requested": 2, "items": [
                    {"cloneDiff": 0.0, "cloneSsim": 1.0, "diffFraction": 0.06, "ssim": 0.88},
                ] * 2}}})
    report["pass"] = False
    report["widths"]["1440"]["pass"] = False
    report["completion"] = {"fastQaTier": cl.TIER_LIMITS}
    _write(ref, report)
    assert main([ref.name, "--ref-root", str(ref.parent)]) == 1
    stored = json.loads((ref / "fast-qa.json").read_text())
    assert stored["acceptance"]["accepted"] is True
    assert stored["completion"]["tier"] == cl.TIER_LIMITS
    assert stored["verdict"] == cl.TIER_LIMITS


@pytest.mark.parametrize("family,filename,text", [
    ("hover", "hover-state-result.txt", "✅ all 1 hover target-run(s) within SSIM threshold\n"),
    ("click", "click-state-result.txt", "✅ all 1 click target-run(s) within SSIM threshold\n"),
])
def test_old_optional_motion_does_not_claim_current_coverage(
    tmp_path: Path, family: str, filename: str, text: str,
) -> None:
    ref, impl, _report = _evidence(tmp_path)
    (ref / "transitions").mkdir()
    result_file = ref / "transitions" / filename
    result_file.write_text(text)
    os.utime(result_file, (1, 1))
    result = check_completion(ref, impl)
    assert result["accepted"] is True
    assert family not in result["completion"]["motionFamilies"]
    assert f"{family} pass" not in result["completion"]["coverageText"]
    assert result["wholeCloneCertified"] is False
    pending = result["completion"]["revalidationNeeded"]
    assert len(pending) == 1
    assert pending[0]["family"] == family
    assert pending[0]["previousStatus"] == "pass"
    assert pending[0]["applicable"] is False
    assert "revalidation needed" in result["completion"]["coverageText"]


@pytest.mark.parametrize("closing,status", [
    ("⚠️ .link unmeasurable-after-retry [single]\n⚠️ 1/1 hover target-run(s) unmeasurable\n", "unmeasurable"),
    ("❌ .link divergence [single]\n❌ 1/1 hover target-run(s) diverged\n", "fail"),
])
def test_completion_cli_discloses_stale_optional_unresolved_evidence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], closing: str, status: str,
) -> None:
    from ui_clone.fast.completion import main

    ref, _impl, _report = _evidence(tmp_path)
    (ref / "transitions").mkdir()
    result_file = ref / "transitions" / "hover-state-result.txt"
    result_file.write_text(closing)
    os.utime(result_file, (1, 1))
    assert main([ref.name, "--ref-root", str(ref.parent)]) == 0
    stored = json.loads((ref / "fast-qa.json").read_text())
    completion = stored["completion"]
    assert stored["acceptance"]["accepted"] is True
    assert stored["acceptance"]["wholeCloneCertified"] is False
    assert completion["tier"] == "PASS"
    assert completion["coverage"] == "fast-qa-only"
    assert completion["motionFamilies"] == {}
    pending = completion["revalidationNeeded"][0]
    assert pending["previousStatus"] == status
    assert ".link" in pending["previousDetail"]
    assert "older than" in pending["reason"]
    assert pending["resultFile"] == "transitions/hover-state-result.txt"
    for output in (capsys.readouterr().out, (ref / "fast-qa.md").read_text()):
        assert "excluded stale evidence" in output
        assert "revalidation needed" in output
        assert f"previous {status}" in output

    # A new result replaces the historical disclosure, without rewriting the old failure in place.
    result_file.write_text("✅ all 1 hover target-run(s) within SSIM threshold\n")
    assert main([ref.name, "--ref-root", str(ref.parent)]) == 0
    fresh = json.loads((ref / "fast-qa.json").read_text())["completion"]
    assert fresh["revalidationNeeded"] == []
    assert fresh["motionFamilies"]["hover"]["status"] == "pass"
    assert "revalidation needed" not in fresh["coverageText"]


def test_refresh_separates_static_pass_from_missing_motion(tmp_path: Path) -> None:
    from ui_clone.fast.completion import refresh_report_files

    ref, impl, report = _evidence(tmp_path)
    report["fidelity"] = {"motion": {"families": {"counts": {"pass": 100}}}}
    _write(ref, report)
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True}}))
    updated = refresh_report_files(ref, impl)
    assert updated["pass"] is True and updated["acceptance"]["accepted"] is False
    assert updated["completion"]["tier"] == "INCOMPLETE"
    assert "fast QA passed, motion verification incomplete" in updated["acceptance"]["reason"]
    assert "only if the user asked for them" in updated["acceptance"]["reason"]
    motion = updated["fidelity"]["motion"]["families"]
    assert motion["counts"]["unknown"] == 1 and motion["counts"]["pass"] == 0
    assert "Motion families" in (ref / "fast-qa.md").read_text()


@pytest.mark.parametrize("layer", ["dom", "rendered"])
@pytest.mark.parametrize("change", [
    {"status": "stale"}, {"status": "STALE"}, {"status": "fail"}, {"status": "unmeasurable"},
    {"selfCalibration": {"pass": False}}, {"selfCalibration": {"pass": True, "status": "stale"}},
    {"ssim": 1.01}, {"ssim": -1.1, "effectiveSsimThreshold": -2},
    {"diffFraction": 0.8, "effectiveSliceThreshold": 0.2},
])
def test_public_rejects_contradictory_slice_receipts(tmp_path: Path, layer: str, change: dict[str, Any]) -> None:
    ref, impl, report = _evidence(tmp_path)
    row = report["widths"]["1440"]["slices"][0]
    row["rendered"] = {"pass": True, "ssim": 1.0, "effectiveSsimThreshold": 0.9}
    (row if layer == "dom" else row["rendered"]).update(change)
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]


@pytest.mark.parametrize("change", [
    {"status": "unmeasurable"}, {"status": "mismatch"}, {"missing": ["in"]},
    {"different": [{"name": "in"}]}, {"unresolved": ["in"]},
    {"bindingDiffs": [{"name": "in"}]}, {"bindingDiffCount": 1},
    {"unresolvedImpl": ["in"]}, {"possibleOverrides": ["in"]},
])
def test_keyframes_pass_cannot_hide_differences(tmp_path: Path, change: dict[str, Any]) -> None:
    ref, impl, report = _evidence(tmp_path)
    check = next(c for c in report["widths"]["1440"]["checks"] if c["name"] == "keyframes-diff")
    check.update(change)
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]


def test_entry_required_on_at_least_one_layout_and_bound_to_selector(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    report["scope"]["entrySelector"] = ".enter"
    for width in report["widths"].values():
        width["checks"].append({"name": "entry-button", "pass": True, "selector": ".enter",
                                "activated": False, "status": "pass",
                                "before": {k: {"state": "absent"} for k in ("ref", "impl")}})
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]
    entry = report["widths"]["1440"]["checks"][-1]
    entry.update(activated=True, before={k: {"state": "button"} for k in ("ref", "impl")},
                 cover={**report["widths"]["1440"]["slices"][0], "selfCalibration": {"pass": True},
                        "uniformRGB": dict(ref=False, impl=False, repeat=False)})
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"]
    flags = entry["cover"].pop("uniformRGB")
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]
    entry["cover"]["uniformRGB"] = flags
    flags["repeat"] = True
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]
    flags["repeat"] = False
    entry["selector"] = ".other"
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]


def test_experience_requires_more_than_canonical_acceptance(tmp_path: Path) -> None:
    from ui_clone.fast.completion import main

    ref, _, _ = _evidence(tmp_path)
    args = [ref.name, "--ref-root", str(ref.parent)]
    assert main(args) == 0
    assert main([*args, "--require-experience", "a" * 64]) == 1
    stored = json.loads((ref / "fast-qa.json").read_text())
    assert stored["completion"]["tier"] == "PASS"
    assert stored["experience"]["tier"] == "INCOMPLETE"
    assert stored["experience"]["checks"]["hero"] is False


@pytest.mark.parametrize("defect", [
    None, "removed-target", "wrong-url", "wrong-selector", "stale-click", "missing-hover", "unmatched-width",
    "lost-source-repeat", "failed-scroll", "unbound-hero", "missing-viewport", "changed-source", "no-splash",
    "different-attempt", "capped", "duplicate-hover",
])
def test_experience_binds_targets_and_fresh_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: str | None,
) -> None:
    import hashlib
    import time

    from ui_clone.fast import experience, scroll_input
    from ui_clone.fast.completion import main

    ref, impl, report = _evidence(tmp_path)
    report.update(refUrl="https://example.org", implUrl="http://127.0.0.1:4321/")
    report["scope"].update(artifactRoot="qa-attempts/current", acceptanceScope="responsive",
                           requiredWidths=report["scope"]["executedWidths"], requiredRenderedWidths=[1440, 768, 390],
                           primaryWidth=1440, requiredBandWidths=[1024, 1280, 1600], bandWidths=[1024, 1280, 1600])
    for width in report["widths"].values():
        width["slices"][0]["selfCalibration"] = {"pass": True, "ssim": 0.998}
    if defect == "lost-source-repeat":
        del report["widths"]["768"]["slices"][0]["selfCalibration"]
    _write(ref, report)
    spec = ref / "transition-spec.json"
    plan = {"experience": {"refUrl": report["refUrl"], "viewports": ["1440x900", "390x900"]},
            "transitions": [{"trigger": "scroll-input", "id": "manual"},
                            {"trigger": "click", "selector": ".go", "id": "enter"},
                            {"trigger": "hover", "selector": ".more", "id": "more"}]}
    spec.write_text(json.dumps(plan))
    expected = hashlib.sha256(spec.read_bytes()).hexdigest()
    monkeypatch.setenv("VIEWPORTS", "1440x900,390x900")
    monkeypatch.setenv("VIEW_W", "1440")
    monkeypatch.setenv("VIEW_H", "900")
    outputs = ref / "transitions"
    scroll = outputs / "video-motion/scroll-input/manual"
    scroll.mkdir(parents=True)
    (scroll / "scroll-input-plan.json").write_text(json.dumps({"viewport": {
        "width": 1400 if defect == "unmatched-width" else 1440, "height": 900,
    }}))
    # The pixel, action and plan validator has its own real fixture suite.
    monkeypatch.setattr(scroll_input, "coverage", lambda *_: ("fail", ["input lost"]) if defect == "failed-scroll"
                        else ("pass", []))
    def header(family: str) -> str:
        return experience.header(ref, family, report["refUrl"],
                                 "http://example.org" if defect == "wrong-url" else report["implUrl"])

    video = header("video") if defect != "unbound-hero" else ""
    if defect != "no-splash":
        video += "\n## Splash / intro (splash)\n✅ Splash / intro clean"
    (outputs / "video-motion-result.txt").write_text(
        video + "\n## Scroll-driven motion (scroll)\n✅ Scroll-driven motion clean\n# video-motion-compare: COMPLETE\n"
    )
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    click, hover = header("click"), header("hover")
    binding = click.replace("# ", "# row ") if defect != "stale-click" else "# row experience-sha256: old"
    if defect == "capped":
        hover += "\n# cap: kept 2 of 9"
    for view in ("1440x900", "390x900"):
        if defect == "missing-viewport" and view == "390x900":
            continue
        click += (f"\n## Go (click) [{view}] — id: enter\nselector: .go\n{binding}\n# row generated: {stamp}\n"
                  f"✅ enter clean [{view}] — label: Go\n")
        selector = ".other" if defect == "wrong-selector" else ".more"
        if defect != "missing-hover":
            hover += (f"\n## link (synth-hover-css) [{view}]\nselector: {selector}\n"
                      f"✅ link clean [{view}]\n") * (2 if defect == "duplicate-hover" else 1)
    (outputs / "click-state-result.txt").write_text(click + "\n✅ all 2 click target-run(s) within SSIM threshold\n")
    (outputs / "hover-state-result.txt").write_text(hover + "\n✅ all 2 measured hover target-run(s) verified\n")
    if defect == "removed-target":
        spec.write_text(spec.read_text() + " ")
    if defect == "changed-source":
        (impl / "index.html").write_text("changed")
    if defect == "different-attempt":
        report["scope"]["artifactRoot"] = "qa-attempts/different"
        _write(ref, report)
    code = main([ref.name, "--ref-root", str(ref.parent), "--require-experience", expected])
    stored = json.loads((ref / "fast-qa.json").read_text())["experience"]
    assert code == (0 if defect is None else 1), stored
    assert stored["tier"] == ("PASS" if defect is None else "INCOMPLETE")
    assert stored["wholeCloneCertified"] is False


def test_entry_required_only_where_recon_found_a_blocking_control(tmp_path: Path) -> None:
    ref, impl, report = _evidence(tmp_path)
    recon = ref / "recon.json"
    recon.write_text(json.dumps({"entrySurvey": {"reviewRequired": True, "blockingWidths": []}}))
    assert check_completion(ref, impl)["accepted"]
    recon.write_text(json.dumps({"entrySurvey": {"blockingWidths": [1440]}}))
    assert not check_completion(ref, impl)["accepted"]
    report["scope"].update(entrySelector=".enter", entryTarget="#story")
    for width in report["widths"].values():
        width["checks"].append({"name": "entry-button", "pass": True, "selector": ".enter",
                                "activated": False, "status": "pass",
                                "before": {k: {"state": "absent"} for k in ("ref", "impl")}})
    entry = report["widths"]["1440"]["checks"][-1]
    entry.update(activated=True, before={k: {"state": "button"} for k in ("ref", "impl")},
                 cover={**report["widths"]["1440"]["slices"][0], "selfCalibration": {"pass": True},
                        "uniformRGB": dict(ref=False, impl=False, repeat=False)})
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]
    entry["target"] = "#story"
    entry["access"] = {k: ["covered", "reachable", "reachable"] for k in ("ref", "impl")}
    _write(ref, report)
    assert check_completion(ref, impl)["accepted"]
    entry["access"]["impl"][-1] = "covered"
    _write(ref, report)
    assert not check_completion(ref, impl)["accepted"]


def test_visual_pass_does_not_accept_missing_motion_or_survive_a_source_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from ui_clone.fast.completion import main

    ref, impl, report = _evidence(tmp_path)
    width = report["widths"]["1440"]
    width.update(docHeightRef=1800, docHeightImpl=1800)
    width["slices"].append(dict(width["slices"][0], offset=900))
    _write(ref, report)
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True}}))
    args = [ref.name, "--ref-root", str(ref.parent), "--impl-root", str(impl), "--criteria"]
    assert main(args) == 1
    text = capsys.readouterr().out
    assert "VISUAL PASS" in text and "completion: INCOMPLETE" in text
    (impl / "index.html").write_text("changed")
    assert main(args) == 1
    assert "VISUAL PASS" not in capsys.readouterr().out
    assert "VISUAL PASS" not in (ref / "fast-qa.md").read_text()
