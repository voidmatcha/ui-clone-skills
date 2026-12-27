"""Completion tiers: PASS / PASS_WITH_CHECKER_LIMITS / INCOMPLETE and their receipts.

A limit tier is reachable only when every non-passing row carries a receipt
that re-validates from its own numbers. Any other non-pass row, and any
health, GPU, opaque-frame, or unexplained unmeasurable problem, is INCOMPLETE.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import checker_limits as cl
from ui_clone.fast import (
    motion_receipts,
    qa,
    qa_browser,
    qa_calibration,
    qa_gpu,
    qa_health,
    qa_report,
    repair_plan,
)
from ui_clone.teardown import _verification_section


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("unexpected real agent-browser command")

    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)


def sample(clone_diff: float = 0.0, clone_ssim: float = 1.0, base_diff: float = 0.06, base_ssim: float = 0.88) -> dict[str, Any]:
    return {"cloneDiff": clone_diff, "cloneSsim": clone_ssim, "baselineDiff": base_diff, "baselineSsim": base_ssim}


def receipt(samples: list[dict[str, Any]] | None = None, requested: int = 3) -> dict[str, Any] | None:
    samples = samples if samples is not None else [sample() for _ in range(requested)]
    return cl.baseline_outlier_receipt(samples, requested=requested, slice_threshold=0.03, ssim_threshold=0.9)


# --- baseline-outlier receipt ------------------------------------------------


def test_baseline_outlier_needs_clone_to_match_every_reload_and_baseline_to_match_none() -> None:
    assert receipt() is not None
    assert receipt([sample(), sample(clone_diff=0.05), sample()]) is None  # clone fails one reload
    assert receipt([sample(), sample(clone_ssim=0.8), sample()]) is None
    assert receipt([sample(), sample(base_diff=0.01, base_ssim=0.95), sample()]) is None  # baseline agrees with a reload


def test_baseline_outlier_rejects_short_or_unmeasured_samples() -> None:
    assert receipt([sample()], requested=1) is None  # one reload cannot show the baseline is the odd one out
    assert receipt([sample(), sample()], requested=3) is None  # shortfall
    assert receipt([sample(), {**sample(), "cloneDiff": None}], requested=2) is None
    assert receipt([sample(), {k: v for k, v in sample().items() if k != "cloneSsim"}], requested=2) is None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), 10 ** 400])
@pytest.mark.parametrize("field", ["cloneDiff", "cloneSsim", "baselineDiff", "baselineSsim"])
def test_baseline_receipt_rejects_nonfinite_calibration(field: str, value: float) -> None:
    assert receipt([{**sample(), field: value}, sample()], requested=2) is None
    stored: dict[str, Any] = {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt()}
    assert stored["receipt"] is not None
    stored["receipt"]["samples"][0][field] = value
    assert cl.validate_limit(stored) is False


@pytest.mark.parametrize("field,value", [
    ("cloneDiff", -0.1), ("baselineDiff", 1.1), ("cloneSsim", 1.1), ("baselineSsim", -1.1),
])
def test_baseline_receipt_rejects_out_of_range_calibration(field: str, value: float) -> None:
    assert receipt([{**sample(), field: value}, sample()], requested=2) is None


@pytest.mark.parametrize("threshold", [float("nan"), float("inf"), -0.1, 1.1])
def test_baseline_receipt_rejects_invalid_thresholds(threshold: float) -> None:
    assert cl.baseline_outlier_receipt([sample(), sample()], requested=2,
                                     slice_threshold=threshold, ssim_threshold=0.9) is None
    invalid_ssim = -1.1 if threshold == -0.1 else threshold
    assert cl.baseline_outlier_receipt([sample(), sample()], requested=2,
                                     slice_threshold=0.03, ssim_threshold=invalid_ssim) is None


def test_limit_revalidates_from_its_receipt() -> None:
    good: dict[str, Any] = {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt()}
    assert cl.validate_limit(good) is True
    tampered = copy.deepcopy(good)
    tampered["receipt"]["samples"][0]["cloneDiff"] = 0.2
    assert cl.validate_limit(tampered) is False
    assert cl.validate_limit({"reason": "made-up-reason", "receipt": good["receipt"]}) is False
    assert cl.validate_limit({"reason": cl.REASON_BASELINE_OUTLIER}) is False
    assert cl.validate_limit(None) is False


def test_slice_limit_requires_independent_calibration_rows() -> None:
    row = limited_row()
    row.pop("independentCalibration")
    assert cl.slice_limit(row) is None
    row["independentCalibration"] = calibration([sample() for _ in range(3)])
    assert cl.slice_limit(row) is not None
    row["independentCalibration"]["samples"]["items"][0]["cloneDiff"] = 0.5
    assert cl.slice_limit(row) is None


def test_noise_bound_with_reason_is_incomplete_despite_valid_receipt() -> None:
    row = limited_row()
    row["reason"] = "visible video phase unverified"
    derived = cl.completion_tier(report({"1440": width([row])}))
    assert derived["tier"] == cl.TIER_INCOMPLETE


# --- completion_tier ---------------------------------------------------------


def limited_row(offset: int = 6300) -> dict[str, Any]:
    samples = [sample() for _ in range(3)]
    return {"offset": offset, "pass": False, "status": "noise-bound", "diffFraction": 0.0586,
            "checkerLimit": {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt(samples)},
            "independentCalibration": calibration(samples)}


def calibration(samples: list[dict[str, Any]]) -> dict[str, Any]:
    items = [{"cloneDiff": s["cloneDiff"], "cloneSsim": s["cloneSsim"],
              "diffFraction": s["baselineDiff"], "ssim": s["baselineSsim"]} for s in samples]
    return {"source": "independentReload", "samples": {"requested": len(items), "count": len(items),
                                                     "shortfall": 0, "items": items}}


def width(slices: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"width": 1440, "pass": False, "heightPass": True, "scrollIssue": None, "checks": [], "sections": [],
            "slices": slices, **extra}


def report(widths: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"pass": False, "health": {"pass": True, "checks": []}, "opaqueFrames": {"pass": True},
            "gpu": [{"selector": "canvas", "verdict": "pass"}], "widths": widths, **extra}


def test_passing_report_is_pass_with_no_limits() -> None:
    assert cl.completion_tier({"pass": True})["tier"] == cl.TIER_PASS


@pytest.mark.parametrize("change", [
    lambda r: r["health"].update({"pass": False}),
    lambda r: r["opaqueFrames"].update({"pass": False}),
    lambda r: r["gpu"].append({"selector": "canvas", "verdict": "fail"}),
    lambda r: r["widths"]["1440"]["slices"].append({"offset": 10, "pass": False}),
])
def test_stored_pass_cannot_override_failing_rows(change: Any) -> None:
    candidate = report({"1440": {"width": 1440, "pass": True, "heightPass": True,
                                  "checks": [], "sections": [], "slices": []}})
    candidate["pass"] = True
    change(candidate)
    derived = cl.completion_tier(candidate)
    assert derived["tier"] == cl.TIER_INCOMPLETE
    assert "report label disagrees with its rows" in derived["incompleteReasons"]


def test_stored_pass_with_explicit_empty_width_rows_is_incomplete() -> None:
    assert cl.completion_tier({"pass": True, "widths": {}})["tier"] == cl.TIER_INCOMPLETE


def test_malformed_gpu_entry_is_incomplete_without_exception() -> None:
    candidate = report({"1440": {"width": 1440, "pass": True}}, gpu=[None])
    assert cl.completion_tier(candidate)["tier"] == cl.TIER_INCOMPLETE


def test_final_scope_requires_the_executed_canonical_widths() -> None:
    candidate: dict[str, Any] = {"scope": {"mode": "final", "acceptanceEligible": True,
                                            "executedWidths": [1440, 768, 390]}}
    assert cl.acceptance_scope_eligible(candidate) is False
    candidate["scope"]["executedWidths"] += [1024, 1280, 1600]
    assert cl.acceptance_scope_eligible(candidate) is True
    candidate["scope"].pop("executedWidths")
    assert cl.acceptance_scope_eligible(candidate) is False


def desktop_scope() -> dict[str, Any]:
    return {"scope": {
        "mode": "final", "acceptanceEligible": True, "acceptanceScope": "desktop",
        "executedWidths": [1440], "requiredWidths": [1440],
        "requiredRenderedWidths": [1440], "requiredBandWidths": [], "primaryWidth": 1440,
    }}


def test_explicit_desktop_scope_is_final_without_mobile_widths() -> None:
    assert cl.acceptance_scope_eligible(desktop_scope()) is True


@pytest.mark.parametrize("field,value", [
    ("acceptanceScope", "unknown"), ("requiredWidths", []), ("requiredWidths", [1440, 390]),
    ("requiredRenderedWidths", [1280]), ("requiredBandWidths", [1440]),
    ("primaryWidth", True), ("primaryWidth", 1280), ("executedWidths", [True]),
    ("executedWidths", [1440, 1440]), ("requiredWidths", [1440, 1440]),
    ("executedWidths", [1440, -1]), ("bandWidths", [1440]),
])
def test_declared_scope_rejects_inconsistent_or_malformed_requirements(field: str, value: Any) -> None:
    candidate = desktop_scope()
    candidate["scope"][field] = value
    assert cl.acceptance_scope_eligible(candidate) is False


def test_only_receipted_limit_rows_reach_the_limit_tier() -> None:
    result = cl.completion_tier(report({"1440": width([limited_row(), limited_row(7200)])}))
    assert result["tier"] == cl.TIER_LIMITS
    assert [limit["row"] for limit in result["checkerLimits"]] == ["slice@1440:6300", "slice@1440:7200"]
    assert result["incompleteReasons"] == []
    assert result["notMeasured"] == [cl.NOT_MEASURED[cl.REASON_BASELINE_OUTLIER]]


@pytest.mark.parametrize("mutate", [
    lambda r: r["widths"]["1440"]["checks"].append({"name": "reveal-trigger", "pass": False, "status": "unmeasurable"}),
    lambda r: r["widths"]["1440"]["slices"].append({"offset": 900, "pass": False, "status": "noise-bound"}),  # no receipt
    lambda r: r["widths"]["1440"]["slices"].append({"offset": 900, "pass": False, "diffFraction": 0.2}),  # measured failure
    lambda r: r["widths"]["1440"]["slices"].append({"offset": 900, "pass": False, "status": "unmeasurable", "reason": "x"}),
    lambda r: r["widths"]["1440"].update(heightPass=False),
    lambda r: r["widths"]["1440"].update(scrollIssue="driver short"),
    lambda r: r["widths"]["1440"]["sections"].append({"slug": "awards", "status": "fail"}),
    lambda r: r["gpu"].append({"selector": "c2", "verdict": "fail"}),
    lambda r: r["health"].update({"pass": False}),
    lambda r: r["opaqueFrames"].update({"pass": False}),
    lambda r: r["widths"].update({"768": width([], width=768)}),  # failed without an attributable row
])
def test_any_other_problem_keeps_the_report_incomplete(mutate: Any) -> None:
    candidate = report({"1440": width([limited_row()])})
    mutate(candidate)
    result = cl.completion_tier(candidate)
    assert result["tier"] == cl.TIER_INCOMPLETE
    assert result["incompleteReasons"]


def test_noise_bound_without_a_receipt_is_incomplete_even_when_the_stored_label_says_limits() -> None:
    row = limited_row()
    row["checkerLimit"]["receipt"]["samples"][1].update({"baselineDiff": 0.0, "baselineSsim": 1.0})
    candidate = report({"1440": width([row])}, completion={"tier": cl.TIER_LIMITS})
    assert cl.completion_tier(candidate)["tier"] == cl.TIER_INCOMPLETE


def test_missing_or_malformed_fields_never_reach_a_pass_tier() -> None:
    assert cl.completion_tier({"pass": False})["tier"] == cl.TIER_INCOMPLETE
    assert cl.completion_tier({"pass": False, "widths": {"1440": "bad"}})["tier"] == cl.TIER_INCOMPLETE


# --- qa producer -------------------------------------------------------------


def patched(box: tuple[int, int, int, int]) -> Image.Image:
    image = Image.new("RGB", (100, 100), (0, 0, 0))
    image.paste((255, 255, 255), box)
    return image


def failing_row(tmp_path: Path, impl: Image.Image) -> dict[str, Any]:
    ref = Image.new("RGB", (100, 100), (0, 0, 0))
    row = qa.compare_slice(
        ref, impl, calibration_image=ref.copy(), gpu_rects=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png", impl_out=tmp_path / "impl.png", diff_out=tmp_path / "diff.png",
    )
    row.update({"offset": 0, "maskRects": []})
    return row


def grade(row: dict[str, Any], reloads: list[Image.Image]) -> dict[str, Any]:
    return qa_calibration.apply_independent_calibration_samples(
        row, [(image, None) for image in reloads], slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, requested=len(reloads),
    )


def test_clone_matching_every_reload_marks_the_baseline_as_outlier(tmp_path: Path) -> None:
    clone = patched((0, 0, 20, 20))
    row = grade(failing_row(tmp_path, clone), [clone.copy(), clone.copy()])
    assert row["status"] == "noise-bound" and row["pass"] is False
    assert row["checkerLimit"]["reason"] == cl.REASON_BASELINE_OUTLIER
    assert [i["cloneDiff"] for i in row["independentCalibration"]["samples"]["items"]] == [0.0, 0.0]
    assert cl.slice_limit(row) is not None


def test_one_reload_that_disagrees_with_the_clone_blocks_the_outlier_label(tmp_path: Path) -> None:
    clone = patched((0, 0, 20, 20))
    row = grade(failing_row(tmp_path, clone), [clone.copy(), patched((60, 60, 80, 80))])
    assert "checkerLimit" not in row
    assert cl.slice_limit(row) is None


def test_single_reload_never_labels_an_outlier(tmp_path: Path) -> None:
    clone = patched((0, 0, 20, 20))
    row = grade(failing_row(tmp_path, clone), [clone.copy()])
    assert "checkerLimit" not in row


def test_build_report_labels_the_limit_tier_but_never_passes(tmp_path: Path) -> None:
    clone = patched((0, 0, 20, 20))
    row = grade(failing_row(tmp_path, clone), [clone.copy(), clone.copy()])
    wr: dict[str, Any] = {"width": 1440, "pass": False, "heightPass": True, "docHeightRef": 2000,
                          "docHeightImpl": 2000, "checks": [], "sections": [], "slices": [row],
                          "noiseBound": {"offsets": [0], "count": 1, "only": True}}
    built = qa.build_report("c", "r", "i", {"1440": wr}, [], {"pass": True, "checks": []})
    assert built["pass"] is False
    assert built["verdict"] == cl.TIER_LIMITS
    assert built["completion"]["tier"] == cl.TIER_LIMITS
    markdown = qa.build_markdown(built)
    assert "overall: PASS_WITH_CHECKER_LIMITS" in markdown
    assert "not a complete pass" in markdown and "not measured:" in markdown
    assert "overall: PASS\n" not in markdown
    # An unexplained unmeasurable check beside the same limit row falls back to the legacy verdict.
    wr["checks"] = [{"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": "d"}]
    wr["noiseBound"]["only"] = False  # run_width clears it whenever a check does not pass
    built = qa.build_report("c", "r", "i", {"1440": wr}, [], {"pass": True, "checks": []})
    assert built["completion"]["tier"] == cl.TIER_INCOMPLETE and built["verdict"] == "FAIL"


def scoped(tier: str, eligible: bool = True, noise_rows: int = 1, stochastic: list[int] | None = None) -> dict[str, Any]:
    return {"completion": {"tier": tier}, "noiseBound": {"rows": noise_rows},
            "stochastic": {"widths": stochastic or []}, "scope": {"acceptanceEligible": eligible}}


def test_scope_stays_eligible_only_for_the_limit_tier() -> None:
    limited = scoped(cl.TIER_LIMITS, stochastic=[1440])
    qa.apply_completion_scope(limited)
    assert limited["scope"]["acceptanceEligible"] is True and limited["scope"]["completionTier"] == cl.TIER_LIMITS
    incomplete = scoped(cl.TIER_INCOMPLETE)
    qa.apply_completion_scope(incomplete)
    assert incomplete["scope"]["acceptanceEligible"] is False
    iteration = scoped(cl.TIER_LIMITS, eligible=False)  # a targeted-width run is never final evidence
    qa.apply_completion_scope(iteration)
    assert iteration["scope"]["acceptanceEligible"] is False


def test_section_quick_noise_bound_is_labeled_not_fail(tmp_path: Path) -> None:
    clone = patched((0, 0, 20, 20))
    row = grade(failing_row(tmp_path, clone), [clone.copy(), clone.copy()])
    [section] = qa.section_quick_results([{"top": 0, "height": 800, "slug": "awards"}], [row])
    wr = {"width": 1440, "pass": False, "heightPass": True, "docHeightRef": 2000, "docHeightImpl": 2000,
          "checks": [], "sections": [], "slices": [row], "sectionQuick": [section],
          "noiseBound": {"offsets": [0], "count": 1, "only": True}}
    markdown = qa.build_markdown(qa.build_report("c", "r", "i", {"1440": wr}, [], {"pass": True, "checks": []}))
    assert "section-quick awards: NOISE-BOUND (not a pass)" in markdown
    assert "section-quick awards: FAIL" not in markdown


# --- teardown wording --------------------------------------------------------


def test_teardown_says_what_a_limit_tier_did_not_measure(tmp_path: Path) -> None:
    candidate = report({"1440": width([limited_row()])})
    candidate["scope"] = {"mode": "final", "acceptanceEligible": True,
                          "executedWidths": [1440, 768, 390, 1024, 1280, 1600]}
    (tmp_path / "fast-qa.json").write_text(json.dumps(candidate))
    text = "\n".join(_verification_section(tmp_path))
    assert "PASS_WITH_CHECKER_LIMITS, not a complete pass" in text
    assert cl.NOT_MEASURED[cl.REASON_BASELINE_OUTLIER] in text
    candidate["widths"]["1440"]["checks"] = [{"name": "reveal-trigger", "pass": False, "status": "unmeasurable"}]
    (tmp_path / "fast-qa.json").write_text(json.dumps(candidate))
    assert "PASS_WITH_CHECKER_LIMITS" not in "\n".join(_verification_section(tmp_path))


# --- splash: load-latency-driven --------------------------------------------


OVERLAYS = ["#preloader", "#gl-canvas", "div.hero-text"]


def lifecycle(path: Path, selectors: list[str], exit_ms: int) -> Path:
    overlays = [{"selector": s, "firstSeenMs": 100 + 1000 * i, "lastSeenMs": 5000, "rawOverlayIndex": i,
                 "exitMs": exit_ms if i == 0 else None} for i, s in enumerate(selectors)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"status": "captured", "scanLimited": False, "overlaysTruncated": False,
                                "overlays": overlays}))
    return path


def splash_fixture(tmp_path: Path, *, impl_selectors: list[str] | None = None, impl_exit: int = 1800,
                   impl_load: float = 226.0, tail: int = 114, min_ssim: float = 0.56,
                   fail_count: int = 193) -> tuple[Path, Path, Path, str]:
    ref_dir = tmp_path / "ref" / "demo"
    lifecycle(ref_dir / "load-lifecycle-summary.json", OVERLAYS, 4300)
    impl = lifecycle(tmp_path / "impl-recon" / "demo-impl" / "load-lifecycle-summary.json",
                     impl_selectors or OVERLAYS, impl_exit)
    splash = ref_dir / "transitions" / "video-motion" / "splash"
    splash.mkdir(parents=True)
    for side, load in (("ref", 2992.0), ("impl", impl_load)):
        (splash / f"splash-navigation-{side}.txt").write_text(
            json.dumps(json.dumps({"navigation": {"loadEventEndMs": load}})))
    arc, first = 314, 87
    last_fail = first + arc - 1 - tail
    rows = [f"| f-{n:06d} | {min_ssim if n == last_fail else 0.8:.6f} | ❌ |" for n in
            range(last_fail - fail_count + 1, last_fail + 1)]
    (splash / "result.txt").write_text("Transition Compare Results\n\n" + "\n".join(rows) + "\n")
    wrapper = ("Duration: 5s, FPS: 60, SSIM threshold: 0.90\n"
               f"First-change alignment: ref offset +{first - 1}, impl offset +28, comparing {arc} aligned frames\n")
    return ref_dir, impl, splash, wrapper


def test_splash_limit_when_sequences_match_latency_differs_and_tail_settles(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    limit = cl.splash_load_latency_limit(ref_dir, impl, splash, wrapper)
    assert limit is not None and limit["reason"] == cl.REASON_LOAD_LATENCY
    assert limit["receipt"]["settledTailFrames"] == 114
    assert limit["receipt"]["exitMs"] == {"ref": 4300.0, "impl": 1800.0}


@pytest.mark.parametrize("kwargs", [
    {"impl_selectors": ["#preloader", "div.hero-text"]},  # different overlay sequence
    {"impl_exit": 4000, "impl_load": 2900.0},  # no material latency difference
    {"impl_load": 3500.0},  # load event and exit disagree on direction
    {"tail": 10},  # the settled tail does not match
    {"min_ssim": 0.3},  # a different picture, not a different progress value
    {"fail_count": 280, "tail": 40},  # failing span longer than the slower overlay lived
])
def test_splash_limit_is_refused_when_any_condition_fails(tmp_path: Path, kwargs: dict[str, Any]) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path, **kwargs)
    assert cl.splash_load_latency_limit(ref_dir, impl, splash, wrapper) is None


def test_splash_failure_names_the_condition_that_refused_the_receipt(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    assert cl.splash_load_latency_failure(ref_dir, impl, splash, wrapper) == ""
    cases: list[tuple[dict[str, Any], str]] = [
        (dict(impl_selectors=["#preloader"]), "overlay sequences differ"),
        (dict(impl_exit=4000, impl_load=2900.0), "ordinary jitter"),
        (dict(impl_load=3500.0), "opposite directions"),
        (dict(tail=10), "settled tail 10 frames"),
        (dict(min_ssim=0.3), "a different picture"),
    ]
    for index, (kwargs, expected) in enumerate(cases):
        ref_dir, impl, splash, wrapper = splash_fixture(tmp_path / str(index), **kwargs)
        assert expected in cl.splash_load_latency_failure(ref_dir, impl, splash, wrapper)
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path / "missing")
    impl.unlink()
    assert "clone lifecycle summary missing" in cl.splash_load_latency_failure(ref_dir, impl, splash, wrapper)


def test_a_persistent_cover_without_an_exit_is_not_a_splash(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    for path in (ref_dir / "load-lifecycle-summary.json", impl):
        summary = json.loads(path.read_text())
        summary["overlays"][0]["exitMs"] = None
        path.write_text(json.dumps(summary))
    assert cl.splash_load_latency_limit(ref_dir, impl, splash, wrapper) is None
    assert "persistent cover is not a splash" in cl.splash_load_latency_failure(ref_dir, impl, splash, wrapper)


def test_splash_cli_says_why_no_receipt_was_written(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path, min_ssim=0.3)
    log = tmp_path / "wrapper.log"
    log.write_text(wrapper)
    assert motion_receipts.main(["splash", str(ref_dir), str(splash), str(log), str(impl)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("checker-limit receipt: none (failure not explained; ") and "a different picture" in out
    assert not (splash / motion_receipts.RECEIPT_NAME).exists()


def test_splash_limit_needs_navigation_alignment_and_lifecycle_evidence(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    assert cl.splash_load_latency_limit(ref_dir, None, splash, wrapper) is None
    assert cl.splash_load_latency_limit(ref_dir, impl, splash, "no alignment line") is None
    (splash / "splash-navigation-impl.txt").unlink()
    assert cl.splash_load_latency_limit(ref_dir, impl, splash, wrapper) is None


def plan_for(tmp_path: Path, ref_dir: Path, wrapper: str, *, receipt_from: Path | None = None) -> dict[str, Any]:
    """Repair plan for a splash that failed; ``receipt_from`` is the clone lifecycle the wrapper would have used."""
    (ref_dir / "fast-qa.json").write_text(json.dumps({
        "pass": True, "health": {"pass": True, "checks": []}, "widths": {"1440": {"pass": True, "slices": []}},
        "gpu": [],
    }))
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(
        wrapper + "❌ Splash / intro divergence\n# video-motion-compare: COMPLETE\n")
    if receipt_from is not None:
        splash = ref_dir / "transitions" / "video-motion" / "splash"
        assert motion_receipts.write_splash_receipt(ref_dir, splash, wrapper, receipt_from) is not None
    return repair_plan.build_repair_plan("https://r.test/", "http://i.test/", "demo", "s", ref_root=tmp_path / "ref")


def test_repair_plan_marks_the_splash_as_a_limit_not_a_repair(tmp_path: Path) -> None:
    ref_dir, impl, _splash, wrapper = splash_fixture(tmp_path)
    plan = plan_for(tmp_path, ref_dir, wrapper, receipt_from=impl)
    [issue] = plan["issues"]
    assert issue["kind"] == "video-motion" and issue["checkerLimits"][0]["reason"] == cl.REASON_LOAD_LATENCY
    assert plan["queueEmpty"] is True and plan["nextCommand"] is None
    assert plan["completion"]["tier"] == cl.TIER_LIMITS
    assert plan["completion"]["notMeasured"] == [cl.NOT_MEASURED[cl.REASON_LOAD_LATENCY]]
    assert plan["needsFullVerification"] is True


def test_repair_plan_ignores_a_splash_receipt_it_did_not_get_from_the_checker(tmp_path: Path) -> None:
    ref_dir, _impl, _splash, wrapper = splash_fixture(tmp_path)
    plan = plan_for(tmp_path, ref_dir, wrapper)  # no receipt written: a live derivation is not consumed
    assert "checkerLimits" not in plan["issues"][0]
    assert plan["queueEmpty"] is False and plan["completion"]["tier"] == cl.TIER_INCOMPLETE
    assert plan["nextCommand"]


def test_repair_plan_stays_incomplete_without_the_clone_lifecycle(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    impl.unlink()
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(
        wrapper + "❌ Splash / intro divergence\n# video-motion-compare: COMPLETE\n")
    assert motion_receipts.write_splash_receipt(ref_dir, splash, wrapper, impl) is None  # nothing to write
    assert not (splash / motion_receipts.RECEIPT_NAME).exists()


def test_repair_plan_limit_does_not_hide_a_second_unexplained_failure(tmp_path: Path) -> None:
    ref_dir, impl, _splash, wrapper = splash_fixture(tmp_path)
    (ref_dir / "transitions" / "click-state-result.txt").write_text(
        "❌ awards-cert divergence [single]\n")
    plan = plan_for(tmp_path, ref_dir, wrapper, receipt_from=impl)
    assert plan["completion"]["tier"] == cl.TIER_INCOMPLETE
    assert plan["completion"]["unresolvedCount"] == 1
    assert plan["queueEmpty"] is False


# --- splash receipt: written by the checker, consumed by repair-plan and the hook ---


def test_splash_receipt_is_written_next_to_the_result_and_bound_to_it(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    path = motion_receipts.write_splash_receipt(ref_dir, splash, wrapper, impl)
    assert path == splash / motion_receipts.RECEIPT_NAME
    assert motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY) is not None
    (splash / "result.txt").write_text((splash / "result.txt").read_text() + "edited\n")
    assert motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY) is None  # a rerun's result invalidates it


def test_splash_receipt_defaults_to_the_recon_dir_beside_the_ref_root(tmp_path: Path) -> None:
    ref_dir, _impl, splash, wrapper = splash_fixture(tmp_path)
    assert motion_receipts.default_impl_lifecycle(ref_dir) == tmp_path / "impl-recon" / "demo-impl" / "load-lifecycle-summary.json"
    assert motion_receipts.write_splash_receipt(ref_dir, splash, wrapper) is not None


def test_a_rerun_without_an_explanation_removes_the_previous_receipt(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    assert motion_receipts.write_splash_receipt(ref_dir, splash, wrapper, impl) is not None
    assert motion_receipts.write_splash_receipt(ref_dir, splash, "no alignment line", impl) is None
    assert not (splash / motion_receipts.RECEIPT_NAME).exists()


def test_edited_splash_receipt_numbers_are_rejected(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    path = motion_receipts.write_splash_receipt(ref_dir, splash, wrapper, impl)
    assert path is not None
    stored = json.loads(path.read_text())
    edits = [
        lambda r: r["exitMs"].update(impl=4200),  # latency gap gone
        lambda r: r.update(settledTailFrames=3),
        lambda r: r["failingFrames"].update(minSsim=0.1),
        lambda r: r.update(overlaySequence=[]),
    ]
    for mutate in edits:
        edited = copy.deepcopy(stored)
        mutate(edited["receipt"])
        path.write_text(json.dumps(edited))
        assert motion_receipts.read_receipt(splash, cl.REASON_LOAD_LATENCY) is None
    path.write_text(json.dumps(stored))
    assert motion_receipts.read_receipt(splash, cl.REASON_BASELINE_OUTLIER) is None  # another reason's reader


def test_a_splash_reason_cannot_label_a_slice_row() -> None:
    body = {"overlaySequence": ["#a"], "splashOverlay": "#a", "exitMs": {"ref": 4300, "impl": 1800},
            "loadEventEndMs": {"ref": 2400, "impl": 200}, "settledTailFrames": 60,
            "failingFrames": {"count": 5, "spanMs": 100, "minSsim": 0.7}}
    assert cl.splash_receipt_holds(body)
    row = {"status": "noise-bound", "checkerLimit": {"reason": cl.REASON_LOAD_LATENCY, "receipt": body}}
    assert cl.slice_limit(row) is None


# --- click: network-latency-driven ------------------------------------------------


def settled(**over: Any) -> dict[str, Any]:
    base = {"asset": "certificate-full.webp", "rect": {"x": 320, "y": 100, "w": 800, "h": 600},
            "transform": "matrix(1, 0, 0, 1, 0, 0)", "opacity": 1, "backdropFilter": "blur(8px)",
            "backdropColor": "rgba(0, 0, 0, 0.6)", "chain": ["fixed|1|none|blur(8px)|rgba(0, 0, 0, 0.6)"],
            "scrims": ["fixed|1|none|none|rgba(0, 0, 0, 0.6)"]}
    return {**base, **over}


def fetch(duration: float, *, name: str = "https://cdn.test/img/certificate-full.webp?v=2", decoded: int = 83590,
          initiator: str = "img") -> dict[str, Any]:
    return {"name": name, "initiator": initiator, "startMs": 12.0, "durationMs": duration,
            "encodedBytes": decoded, "decodedBytes": decoded}


def side(fetches: list[dict[str, Any]] | None = None, states: list[dict[str, Any]] | None = None,
         **over: Any) -> dict[str, Any]:
    return {"clicked": True, "fetches": fetches if fetches is not None else [fetch(539.0)],
            "settled": states if states is not None else [settled()], **over}


def click_probe(ref: dict[str, Any] | None = None, impl: dict[str, Any] | None = None) -> dict[str, Any]:
    impl_side = impl or side([fetch(3.0, name="http://127.0.0.1:4291/assets/certificate-full.webp")])
    return {"selector": "#awards-cert-btn", "ref": ref or side(), "impl": impl_side}


FRAMES = {"count": 10, "spanMs": 166.7}


def test_click_receipt_needs_timing_bytes_and_settled_state_on_both_sides() -> None:
    receipt_value = cl.network_latency_receipt(click_probe(), FRAMES)
    assert receipt_value is not None
    [pair] = receipt_value["pairs"]
    assert pair["asset"] == "certificate-full.webp"
    assert pair["ref"]["durationMs"] == 539.0 and pair["impl"]["durationMs"] == 3.0
    assert cl.validate_limit({"reason": cl.REASON_NETWORK_LATENCY, "receipt": receipt_value}) is True


@pytest.mark.parametrize("name,probe,frames", [
    ("bytes differ", click_probe(impl=side([fetch(3.0, decoded=83000)])), FRAMES),
    ("bytes unknown (cross-origin zeros)", click_probe(ref=side([fetch(539.0, decoded=0)]),
                                                        impl=side([fetch(3.0, decoded=0)])), FRAMES),
    ("rect moved", click_probe(impl=side([fetch(3.0)], [settled(rect={"x": 320, "y": 140, "w": 800, "h": 600})])), FRAMES),
    ("transform differs", click_probe(impl=side([fetch(3.0)], [settled(transform="matrix(1, 0, 0, 1, 0, 40)")])), FRAMES),
    ("backdrop differs", click_probe(impl=side([fetch(3.0)], [settled(backdropFilter="none")])), FRAMES),
    ("opacity differs", click_probe(impl=side([fetch(3.0)], [settled(opacity=0.5)])), FRAMES),
    ("scrim missing on the clone", click_probe(impl=side([fetch(3.0)], [settled(scrims=[])])), FRAMES),
    ("styled ancestor differs", click_probe(impl=side([fetch(3.0)], [settled(chain=[])])), FRAMES),
    ("settled state without ancestor/scrim record", click_probe(impl=side([fetch(3.0)], [{
        k: v for k, v in settled().items() if k not in ("chain", "scrims")}])), FRAMES),
    ("no settled state on the clone", click_probe(impl=side([fetch(3.0)], [])), FRAMES),
    ("latency gap is jitter", click_probe(ref=side([fetch(80.0)]), impl=side([fetch(3.0)])), FRAMES),
    ("clone never fetched the asset", click_probe(impl=side([])), FRAMES),
    ("clone fetched a different asset", click_probe(impl=side([fetch(3.0, name="http://x/other.webp")])), FRAMES),
    ("failing frames outlast the fetch", click_probe(), {"count": 40, "spanMs": 900.0}),
    ("failing frames unknown", click_probe(), None),
    ("click not dispatched on the clone", click_probe(impl=side(clicked=False)), FRAMES),
    ("fetch list truncated", click_probe(ref=side(fetchesTruncated=True)), FRAMES),
])
def test_click_receipt_is_refused_unless_every_condition_holds(name: str, probe: dict[str, Any],
                                                                frames: dict[str, Any] | None) -> None:
    assert cl.network_latency_receipt(probe, frames) is None, name


def test_extra_reference_fetch_without_a_clone_counterpart_is_not_excused() -> None:
    ref = side([fetch(539.0), fetch(40.0, name="https://cdn.test/extra.webp")], [settled(), settled(asset="extra.webp")])
    assert cl.network_latency_receipt(click_probe(ref=ref), FRAMES) is None


def test_beacons_are_ignored_and_the_clone_may_fetch_extra() -> None:
    ref = side([fetch(539.0), fetch(30.0, name="https://stats.test/collect", initiator="beacon")])
    impl = side([fetch(3.0), fetch(2.0, name="http://127.0.0.1/clone-only.css", initiator="css")])
    assert cl.network_latency_receipt(click_probe(ref=ref, impl=impl), FRAMES) is not None


def test_settled_rects_within_one_pixel_are_equal() -> None:
    near = settled(rect={"x": 320.6, "y": 100.4, "w": 799.5, "h": 600.8})
    assert cl.network_latency_receipt(click_probe(impl=side([fetch(3.0)], [near])), FRAMES) is not None


def test_edited_network_receipt_is_rejected() -> None:
    good = cl.network_latency_receipt(click_probe(), FRAMES)
    assert good is not None
    for mutate in (
        lambda r: r["pairs"][0]["impl"].update(decodedBytes=1),
        lambda r: r["pairs"][0]["impl"].update(durationMs=500.0),
        lambda r: r["pairs"][0]["settled"]["impl"]["rect"].update(x=900),
        lambda r: r["failingFrames"].update(spanMs=5000.0),
        lambda r: r.update(pairs=[]),
    ):
        edited = copy.deepcopy(good)
        mutate(edited)
        assert cl.validate_limit({"reason": cl.REASON_NETWORK_LATENCY, "receipt": edited}) is False


def test_click_failing_frames_come_from_the_result_rows_and_wrapper_fps() -> None:
    rows = "\n".join(f"| f-{n:06d} | 0.64 | ❌ (self-ref=0.97, floor=0.90) |" for n in range(30, 40))
    assert motion_receipts.click_failing_frames(rows, "Duration: 5s, FPS: 60, SSIM threshold: 0.90") == {
        "count": 10, "spanMs": 166.7}
    assert motion_receipts.click_failing_frames(rows, "no fps") is None
    assert motion_receipts.click_failing_frames("no rows", "FPS: 60") is None


def write_click_target(ref_dir: Path, probe: dict[str, Any]) -> Path:
    target = ref_dir / "transitions" / "click-state" / "awards-cert"
    target.mkdir(parents=True)
    rows = "\n".join(f"| f-{n:06d} | 0.64 | ❌ (self-ref=0.97, floor=0.90) |" for n in range(30, 40))
    (target / "result.txt").write_text("Verdict: FAIL\n\n" + rows + "\n")
    (target / "network-probe.json").write_text(json.dumps(probe))
    return target


CLICK_WRAPPER = ("## awards (click) [single] — id: awards-cert\nselector: #awards-cert-btn\n\n"
                 "Duration: 5s, FPS: 60, SSIM threshold: 0.90\n❌ awards-cert divergence [single] — label: awards\n\n"
                 "❌ 1/1 click target-run(s) diverged, 0/1 UNMEASURABLE; discovery incomplete=0\n")


def test_click_cli_writes_a_receipt_for_the_target_section(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref" / "demo"
    target = write_click_target(ref_dir, click_probe())
    result = ref_dir / "transitions" / "click-state-result.txt"
    result.write_text(CLICK_WRAPPER)
    code = motion_receipts.main(["click", str(target), str(target / "network-probe.json"), str(result), "awards-cert", "single"])
    assert code == 0 and motion_receipts.read_receipt(target, cl.REASON_NETWORK_LATENCY) is not None
    motion_receipts.main(["click", str(target), str(target / "network-probe.json"), str(result), "other-id", "single"])
    assert not (target / motion_receipts.RECEIPT_NAME).exists()  # no section, no frames, no receipt


# --- motion coverage and the combined tier ---------------------------------------


def motion_ref(tmp_path: Path, *, splash: bool = True, scroll: bool = False, spec: list[dict[str, str]] | None = None) -> Path:
    ref_dir = tmp_path / "ref" / "demo"
    (ref_dir / "transitions").mkdir(parents=True)
    motion: dict[str, Any] = {"loadLifecycle": {"hasTransientOverlay": splash}}
    if scroll:
        motion["scrollTrigger"] = [{"id": 1}]
    (ref_dir / "motion.json").write_text(json.dumps(motion))
    if spec is not None:
        (ref_dir / "transition-spec.json").write_text(json.dumps({"transitions": spec}))
    return ref_dir


SPLASH_DIVERGED = ("## Splash / intro (splash)\n\nFPS: 60\n❌ Splash / intro divergence — inspect x\n\n"
                   "❌ 1/1 mode(s) diverged\n# video-motion-compare: COMPLETE\n")


def test_no_motion_evidence_means_fast_qa_only() -> None:
    coverage = motion_receipts.motion_coverage(Path("/nonexistent/ref"))
    assert coverage["evaluated"] == [] and coverage["unresolved"] == []
    assert coverage["text"].startswith("Fast QA only")


def test_applicable_motion_checks_that_did_not_run_are_unresolved(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path, scroll=True, spec=[{"id": "a", "trigger": "click", "selector": "#a"},
                                                        {"id": "b", "trigger": "hover", "selector": ".b"}])
    coverage = motion_receipts.motion_coverage(ref_dir)
    assert {name: state["status"] for name, state in coverage["families"].items()} == {
        "splash": "not-run", "scroll": "not-run", "click": "not-run", "hover": "not-run"}
    assert len(coverage["unresolved"]) == 4


def test_unfinished_video_motion_result_is_incomplete(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path)
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(SPLASH_DIVERGED.replace("# video-motion-compare: COMPLETE\n", ""))
    assert motion_receipts.motion_coverage(ref_dir)["families"]["splash"]["status"] == "incomplete"


def test_splash_divergence_rejects_a_self_attested_receipt(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path)
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(SPLASH_DIVERGED)
    assert motion_receipts.motion_coverage(ref_dir)["families"]["splash"]["status"] == "fail"
    splash = ref_dir / "transitions" / "video-motion" / "splash"
    splash.mkdir(parents=True)
    (splash / "result.txt").write_text("rows\n")
    body = {"overlaySequence": ["#p"], "splashOverlay": "#p", "exitMs": {"ref": 4300, "impl": 1800},
            "loadEventEndMs": {"ref": 2400, "impl": 200}, "settledTailFrames": 60,
            "failingFrames": {"count": 5, "spanMs": 100, "minSsim": 0.7}}
    (splash / motion_receipts.RECEIPT_NAME).write_text(json.dumps({
        "reason": cl.REASON_LOAD_LATENCY, "receipt": body, "boundFile": "result.txt",
        "boundSha256": motion_receipts._sha256(splash / "result.txt")}))
    coverage = motion_receipts.motion_coverage(ref_dir)
    assert coverage["families"]["splash"]["status"] == "fail"
    assert coverage["limits"] == [] and coverage["unresolved"]


def test_scroll_pass_is_read_from_its_own_line_not_the_closing_summary(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path, splash=False, scroll=True)
    text = ("## Scroll-driven motion (scroll)\n\n✅ Scroll-driven motion clean\n\n"
            "❌ 1/2 mode(s) diverged — tighten easing\n# video-motion-compare: COMPLETE\n")
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(text)
    assert motion_receipts.motion_coverage(ref_dir)["families"]["scroll"]["status"] == "pass"
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(
        text.replace("✅ Scroll-driven motion clean", "❌ Scroll-driven motion divergence — inspect"))
    assert motion_receipts.motion_coverage(ref_dir)["families"]["scroll"]["status"] == "fail"
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(
        text.replace("✅ Scroll-driven motion clean", "❌ Scroll-driven motion UNMEASURABLE (setup/extraction/window error, exit 2)"))
    coverage = motion_receipts.motion_coverage(ref_dir)
    assert coverage["families"]["scroll"]["status"] == "unmeasurable" and coverage["unresolved"]


def test_click_divergence_is_covered_only_by_a_validated_network_receipt(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path, splash=False, spec=[{"id": "awards-cert", "trigger": "click", "selector": "#a"}])
    target = write_click_target(ref_dir, click_probe())
    result = ref_dir / "transitions" / "click-state-result.txt"
    result.write_text(CLICK_WRAPPER)
    assert motion_receipts.motion_coverage(ref_dir)["families"]["click"]["status"] == "fail"
    motion_receipts.main(["click", str(target), str(target / "network-probe.json"), str(result), "awards-cert", "single"])
    coverage = motion_receipts.motion_coverage(ref_dir)
    assert coverage["families"]["click"]["status"] == "limit"
    assert coverage["limits"][0]["reason"] == cl.REASON_NETWORK_LATENCY and coverage["unresolved"] == []


def test_hover_unmeasurable_rows_are_never_limits(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path, splash=False)
    (ref_dir / "transitions" / "hover-state-result.txt").write_text(
        "⚠️ .nav-link unmeasurable-after-retry [single] — status 2\n"
        "⚠️ 1/1 hover target-run(s) unmeasurable\n")
    coverage = motion_receipts.motion_coverage(ref_dir)
    assert coverage["families"]["hover"]["status"] == "unmeasurable" and coverage["limits"] == []
    assert coverage["unresolved"] == ["motion hover .nav-link: unmeasurable-after-retry"]


def limited_fast() -> dict[str, Any]:
    return cl.completion_tier(report({"1440": width([limited_row()])}))


def test_limit_tier_is_not_reachable_from_fast_qa_alone_past_an_unrun_motion_check(tmp_path: Path) -> None:
    fast = limited_fast()
    assert fast["tier"] == cl.TIER_LIMITS
    alone = cl.with_motion(fast, motion_receipts.motion_coverage(Path("/nonexistent")))
    assert alone["tier"] == cl.TIER_LIMITS and alone["coverage"] == cl.COVERAGE_FAST_ONLY
    ref_dir = motion_ref(tmp_path)  # splash applicable, never run
    unrun = cl.with_motion(fast, motion_receipts.motion_coverage(ref_dir))
    assert unrun["tier"] == cl.TIER_INCOMPLETE and unrun["fastQaTier"] == cl.TIER_LIMITS
    assert any("splash" in reason for reason in unrun["incompleteReasons"])
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(SPLASH_DIVERGED)
    failed = cl.with_motion(fast, motion_receipts.motion_coverage(ref_dir))
    assert failed["tier"] == cl.TIER_INCOMPLETE


def test_covered_motion_limits_join_the_tier_and_its_not_measured_list() -> None:
    motion = {"families": {"splash": {"status": "limit"}}, "evaluated": ["splash"], "unresolved": [],
              "text": "Fast QA plus motion checks (splash limit)",
              "limits": [{"row": "motion:splash", "reason": cl.REASON_LOAD_LATENCY, "receipt": {}}]}
    combined = cl.with_motion(limited_fast(), motion)
    assert combined["tier"] == cl.TIER_LIMITS and combined["coverage"] == cl.COVERAGE_WITH_MOTION
    assert [limit["row"] for limit in combined["checkerLimits"]] == ["slice@1440:6300", "motion:splash"]
    assert combined["notMeasured"] == sorted({cl.NOT_MEASURED[cl.REASON_BASELINE_OUTLIER], cl.NOT_MEASURED[cl.REASON_LOAD_LATENCY]})


def test_unresolved_motion_blocks_a_fast_qa_pass_and_covered_motion_makes_it_a_limit_tier() -> None:
    bad_motion = {"families": {}, "evaluated": ["click"], "unresolved": ["motion click: x"], "limits": [], "text": "t"}
    passing = cl.with_motion(cl.completion_tier({"pass": True}), bad_motion)
    assert passing["tier"] == cl.TIER_INCOMPLETE and passing["coverage"] == cl.COVERAGE_WITH_MOTION
    assert "motion click: x" in passing["incompleteReasons"]
    clean = {"families": {}, "evaluated": ["click"], "unresolved": [], "limits": [], "text": "t"}
    assert cl.with_motion(cl.completion_tier({"pass": True}), clean)["tier"] == cl.TIER_PASS
    covered = {**clean, "limits": [{"row": "motion:splash", "reason": cl.REASON_LOAD_LATENCY}]}
    limited = cl.with_motion(cl.completion_tier({"pass": True}), covered)
    assert limited["tier"] == cl.TIER_LIMITS and [x["row"] for x in limited["checkerLimits"]] == ["motion:splash"]
    failing = cl.completion_tier(report({"1440": width([{"offset": 0, "pass": False, "status": "fail"}])}))
    incomplete = cl.with_motion(failing, bad_motion)
    assert incomplete["tier"] == cl.TIER_INCOMPLETE and "motion click: x" in incomplete["incompleteReasons"]


def test_fast_qa_report_stores_both_tiers_and_what_it_covered(tmp_path: Path) -> None:
    ref_dir = motion_ref(tmp_path)  # splash applicable, not run yet
    built = qa.build_report("demo", "r", "i", {"1440": width([limited_row()])}, [], {"checks": [], "pass": True},
                            None, ref_dir)
    completion = built["completion"]
    assert completion["tier"] == cl.TIER_INCOMPLETE and "splash" in "".join(completion["incompleteReasons"])
    assert completion["coverage"] == cl.COVERAGE_WITH_MOTION and "splash not-run" in completion["coverageText"]
    assert any(line.strip().startswith("- covers:") for line in qa_report.completion_lines(completion))
    without = qa.build_report("demo", "r", "i", {"1440": width([limited_row()])}, [], {"checks": [], "pass": True})
    assert without["completion"]["coverage"] == cl.COVERAGE_FAST_ONLY


def test_machine_load_is_recorded_for_diagnosis_without_touching_grading(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import machine

    monkeypatch.setattr(machine.os, "getloadavg", lambda: (81.5, 90.25, 120.0))
    monkeypatch.setattr(machine, "browser_process_counts", lambda: {"browsers": 14, "browserHelpers": 60})
    start = machine.snapshot()
    assert start["loadAvg"] == [81.5, 90.25, 120.0] and start["browsers"] == 14 and start["cpuCount"]
    monkeypatch.setattr(machine.os, "getloadavg", lambda: (251.0, 200.0, 150.0))
    summary = machine.summary(start, machine.snapshot())
    assert summary["peakLoadAvg1"] == 251.0 and summary["peakBrowsers"] == 14
    assert "load average start [81.5" in str(machine.markdown_line(summary))

    def no_loadavg() -> tuple[float, float, float]:
        raise OSError("no loadavg")

    monkeypatch.setattr(machine.os, "getloadavg", no_loadavg)
    assert machine.snapshot()["loadAvg"] is None


def test_machine_browser_count_separates_main_processes_from_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import machine

    ps = "\n".join([
        "/Applications/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing --remote-debugging-port=0",
        "/Applications/Google Chrome for Testing.app/Contents/Frameworks/Google Chrome for Testing Helper (Renderer).app/"
        "Contents/MacOS/Google Chrome for Testing Helper (Renderer) --type=renderer",
        "/usr/bin/chromium --headless",
        "python3 -m ui_clone.fast qa chrome-notes",
    ])
    monkeypatch.setattr(machine.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, ps, ""))
    assert machine.browser_process_counts() == {"browsers": 2, "browserHelpers": 1}


def test_fast_qa_report_and_markdown_carry_the_machine_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import machine

    loads = iter([(81.0, 90.0, 100.0), (251.0, 200.0, 120.0)])
    monkeypatch.setattr(machine.os, "getloadavg", lambda: next(loads))
    monkeypatch.setattr(machine, "browser_process_counts", lambda: {"browsers": 12, "browserHelpers": 40})
    monkeypatch.setattr(qa, "_run_agent_browser", lambda args: subprocess.CompletedProcess(args, 0, "", ""))

    def crash(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("health crashed")

    monkeypatch.setattr(qa, "run_health", crash)  # a crashed sweep still persists its report
    code = qa.run_qa("https://r.test/", "http://i.test/", "demo", "s", ref_root=tmp_path, widths_override=[1280],
                     slice_threshold=0.03, ssim_threshold=0.9)
    assert code == 1
    stored = json.loads((tmp_path / "demo" / "fast-qa-iteration.json").read_text())
    assert stored["machine"]["start"]["loadAvg"] == [81.0, 90.0, 100.0]
    assert stored["machine"]["peakLoadAvg1"] == 251.0 and stored["machine"]["peakBrowsers"] == 12
    assert "machine load (diagnosis only)" in (tmp_path / "demo" / "fast-qa-iteration.md").read_text()
    assert stored["completion"]["tier"] == cl.TIER_INCOMPLETE  # load is diagnosis only: grading is unchanged


# --- network-probe verdict: which condition left a click row without a receipt ---------------

ARC_WRAPPER = (
    "## awards (click) [single] — id: awards-cert\nselector: #awards-cert-btn\n\n"
    "Duration: 5s, FPS: 60, SSIM threshold: 0.90\n"
    "  arc(cal): ref 79 impl 31 refcal 31 frames (ref/impl budget 236, cal budget 236); impl-vs-nearer-ref delta 48, "
    "live ref-vs-ref noise 48, refcal-nearer limit 46, refcal eligible 0, usable noise 18, tol 28\n"
    "  ❌ arc(cal): impl arc differs from both ref recordings by 48 frames (> live-calibrated tol 28) — wrong splash timeline\n\n"
    "| Frame | SSIM | Status |\n|-------|------|--------|\n\n"
    "❌ awards-cert divergence [single] — label: awards\n\n"
    "❌ 1/1 click target-run(s) diverged, 0/1 UNMEASURABLE; discovery incomplete=0\n"
)


def run4_probe() -> dict[str, Any]:
    """The saved run4 awards-cert probe: one fetch each side, 521.7 ms vs 2.3 ms, equal bytes, equal settled state."""
    return click_probe(ref=side([fetch(521.7, decoded=83290)], [settled()]),
                       impl=side([fetch(2.3, name="http://127.0.0.1:4184/assets/certificate-full.webp", decoded=83290)],
                                 [settled()]))


def test_run4_row_failed_on_the_frame_window_not_on_fetch_timing_bytes_or_settled_state() -> None:
    verdict = cl.network_probe_verdict(run4_probe(), None)

    assert verdict["explained"] is False
    assert verdict["failedCondition"] == "failing-frame-window"
    assert "no failing frame rows" in verdict["detail"]
    assert verdict["fetches"] == [{"asset": "certificate-full.webp", "refMs": 521.7, "implMs": 2.3, "decodedBytes": 83290}]


@pytest.mark.parametrize(("name", "probe", "frames", "condition"), [
    ("bytes differ", click_probe(impl=side([fetch(3.0, decoded=83000)])), FRAMES, "byte-equality"),
    ("rect moved", click_probe(impl=side([fetch(3.0)], [settled(rect={"x": 320, "y": 140, "w": 800, "h": 600})])), FRAMES,
     "settled-open-state"),
    ("latency gap is jitter", click_probe(ref=side([fetch(80.0)]), impl=side([fetch(3.0)])), FRAMES, "fetch-timing"),
    ("clone never fetched the asset", click_probe(impl=side([])), FRAMES, "fetch-pairing"),
    ("clone fetched a different asset", click_probe(impl=side([fetch(3.0, name="http://x/other.webp")])), FRAMES,
     "fetch-pairing"),
    ("failing frames outlast the fetch", click_probe(), {"count": 40, "spanMs": 900.0}, "failing-frame-window"),
    ("click not dispatched on the clone", click_probe(impl=side(clicked=False)), FRAMES, "probe"),
    ("fetch list truncated", click_probe(ref=side(fetchesTruncated=True)), FRAMES, "probe"),
])
def test_each_failed_receipt_condition_is_named(name: str, probe: dict[str, Any], frames: dict[str, Any] | None,
                                                condition: str) -> None:
    verdict = cl.network_probe_verdict(probe, frames)

    assert verdict["explained"] is False and verdict["failedCondition"] == condition, name
    assert cl.network_latency_receipt(probe, frames) is None  # the verdict never loosens the receipt


def test_a_holding_probe_is_explained() -> None:
    assert cl.network_probe_verdict(click_probe(), FRAMES) == {
        "explained": True, "fetches": [{"asset": "certificate-full.webp", "refMs": 539.0, "implMs": 3.0, "decodedBytes": 83590}],
        "failingFrames": FRAMES}


def test_the_run4_arc_gap_is_recorded_but_does_not_become_a_limit() -> None:
    frames = motion_receipts.click_failing_frames("no rows", ARC_WRAPPER)
    arc = motion_receipts.click_arc_failure(ARC_WRAPPER)

    assert frames is None
    assert arc == {"refFrames": 79, "implFrames": 31, "refcalFrames": 31, "deltaFrames": 48, "tolFrames": 28, "deltaMs": 800.0}
    verdict = cl.network_probe_verdict(run4_probe(), frames, arc)
    assert verdict["arcVsFetch"] == {"arcDeltaMs": 800.0, "slowestRefFetchMs": 521.7, "fetchPlusSlackMs": 771.7}
    # the same gap as failing-frame rows is still outside the fetch window: no threshold moved
    assert cl.NETWORK_FRAME_SLACK_MS == 250 and cl.NETWORK_MIN_DELTA_MS == 100
    assert cl.network_latency_receipt(run4_probe(), {"count": 48, "spanMs": 800.0}) is None


def test_click_cli_records_why_a_row_has_no_receipt_and_the_coverage_repeats_it(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ref_dir = motion_ref(tmp_path, splash=False, spec=[{"id": "awards-cert", "trigger": "click", "selector": "#a"}])
    target = ref_dir / "transitions" / "click-state" / "awards-cert"
    target.mkdir(parents=True)
    (target / "result.txt").write_text("Verdict: FAIL\nTotal frames: 300\nPass: 237\nFail: 1\n")  # no failing frame rows
    (target / "network-probe.json").write_text(json.dumps(run4_probe()))
    result = ref_dir / "transitions" / "click-state-result.txt"
    result.write_text(ARC_WRAPPER)

    code = motion_receipts.main(["click", str(target), str(target / "network-probe.json"), str(result), "awards-cert", "single"])

    assert code == 0 and not (target / motion_receipts.RECEIPT_NAME).exists()
    assert "failure not explained; network-probe: failing-frame-window" in capsys.readouterr().out
    stored = json.loads((target / motion_receipts.VERDICT_NAME).read_text())
    assert stored["failedCondition"] == "failing-frame-window" and stored["arcFailure"]["deltaFrames"] == 48
    problem = motion_receipts.motion_coverage(ref_dir)["unresolved"][0]
    assert problem.startswith("motion click awards-cert: divergence without a validated receipt (network-probe: failing-frame-window")
    assert "delta 800.0 ms" in problem
    (target / "result.txt").write_text("edited after the verdict\n")  # a verdict bound to other bytes is ignored
    assert motion_receipts.read_probe_verdict(target) is None
    assert motion_receipts.motion_coverage(ref_dir)["unresolved"] == [
        "motion click awards-cert: divergence without a validated receipt"]


# --- order of evaluation: the final tier is derived from the motion artifacts as they are now ---------

SPLASH_CLEAN = "## Splash / intro (splash)\n\n✅ Splash / intro clean\n\n# video-motion-compare: COMPLETE\n"


def final_ref(tmp_path: Path, *, fast_pass: bool = True) -> tuple[Path, Path, dict[str, Any]]:
    """A ref dir with an applicable splash check, a clone directory, and a Fast QA report recorded against it."""
    ref_dir = motion_ref(tmp_path)
    impl = tmp_path / "impl"
    (impl / "src").mkdir(parents=True)
    (impl / "src" / "App.tsx").write_text("export const App = () => null;\n")
    rows = report({"1440": width([limited_row()], docHeightRef=3000.0, docHeightImpl=3000.0)},
                  implementationInputs={"root": str(impl), "files": {}})
    return ref_dir, impl, rows if fast_pass else {**rows, "health": {"pass": False, "checks": []}}


def write_motion(ref_dir: Path, text: str, *, age_s: float = 0.0) -> Path:
    path = ref_dir / "transitions" / "video-motion-result.txt"
    path.write_text(text)
    when = path.stat().st_mtime - age_s
    os.utime(path, (when, when))
    return path


def test_the_final_tier_follows_the_motion_files_as_they_are_now_not_the_stored_block(tmp_path: Path) -> None:
    ref_dir, _impl, rows = final_ref(tmp_path)
    write_motion(ref_dir, SPLASH_CLEAN)
    rows["completion"] = motion_receipts.final_completion(rows, ref_dir)  # what QA stored when motion was clean
    assert rows["completion"]["tier"] == cl.TIER_LIMITS

    write_motion(ref_dir, SPLASH_DIVERGED)  # the motion check ran again afterwards and failed

    assert rows["completion"]["tier"] == cl.TIER_LIMITS  # the stored label is stale
    current = motion_receipts.final_completion(rows, ref_dir)
    assert current["tier"] == cl.TIER_INCOMPLETE and current["motionFamilies"]["splash"]["status"] == "fail"
    assert any("splash" in reason for reason in current["incompleteReasons"])


def test_a_motion_file_older_than_the_implementation_cannot_keep_a_better_tier(tmp_path: Path) -> None:
    ref_dir, impl, rows = final_ref(tmp_path)
    write_motion(ref_dir, SPLASH_CLEAN, age_s=3600)
    assert motion_receipts.final_completion(rows, ref_dir)["tier"] == cl.TIER_INCOMPLETE  # impl is newer than the result

    now = (impl / "src" / "App.tsx").stat().st_mtime
    write_motion(ref_dir, SPLASH_CLEAN)
    os.utime(impl / "src" / "App.tsx", (now - 7200, now - 7200))
    assert motion_receipts.final_completion(rows, ref_dir)["tier"] == cl.TIER_LIMITS  # same text, written after the clone

    stale = write_motion(ref_dir, SPLASH_CLEAN)
    os.utime(stale, (now - 10800, now - 10800))
    current = motion_receipts.final_completion(rows, ref_dir)
    assert current["tier"] == cl.TIER_INCOMPLETE
    assert current["motionFamilies"]["splash"]["status"] == "stale"
    assert "motion splash: result file is older than the implementation it covers" in current["incompleteReasons"]
    assert current["checkerLimits"] == [] or all(not str(x["row"]).startswith("motion:") for x in current["checkerLimits"])


def test_an_incomplete_fast_qa_stays_incomplete_whatever_the_old_motion_files_say(tmp_path: Path) -> None:
    ref_dir, _impl, rows = final_ref(tmp_path, fast_pass=False)
    write_motion(ref_dir, SPLASH_CLEAN)

    assert motion_receipts.final_completion(rows, ref_dir)["tier"] == cl.TIER_INCOMPLETE


def test_completion_command_rewrites_the_stored_block_after_the_motion_checks(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from ui_clone.fast import completion

    ref_dir, _impl, rows = final_ref(tmp_path)
    write_motion(ref_dir, SPLASH_CLEAN)
    rows.update(verdict="PASS_WITH_CHECKER_LIMITS", noiseBound={"rows": 1, "onlyNoiseBound": True},
                scope={"mode": "final", "acceptanceEligible": True})
    qa.refresh_completion(rows, ref_dir)  # QA time: motion clean
    assert rows["completion"]["tier"] == cl.TIER_LIMITS and rows["verdict"] == cl.TIER_LIMITS
    stored = ref_dir / "fast-qa.json"
    stored.write_text(json.dumps(rows))
    (ref_dir / "fast-qa.md").write_text(qa.build_markdown(rows))
    before = stored.stat().st_mtime_ns

    write_motion(ref_dir, SPLASH_DIVERGED)
    code = completion.main(["demo", "--ref-root", str(ref_dir.parent)])

    out = capsys.readouterr().out
    assert code == 1 and out.count("completion:") == 1 and "completion: INCOMPLETE" in out
    final = json.loads(stored.read_text())
    assert final["completion"]["tier"] == cl.TIER_INCOMPLETE and final["verdict"] == "NOISE-BOUND"
    assert final["scope"]["completionTier"] == cl.TIER_INCOMPLETE
    assert "completion: INCOMPLETE" in (ref_dir / "fast-qa.md").read_text()
    assert stored.stat().st_mtime_ns == before  # the refresh cannot hide a later source edit from the staleness checks
    write_motion(ref_dir, SPLASH_CLEAN)
    assert completion.main(["demo", "--ref-root", str(ref_dir.parent)]) == 1
    assert "completion: INCOMPLETE" in capsys.readouterr().out
    refreshed = json.loads(stored.read_text())
    assert refreshed["completion"]["motionFamilies"]["splash"]["status"] == "pass"
    assert refreshed["acceptance"]["accepted"] is False  # Legacy fixture lacks final scope and input measurements.


def test_repair_plan_tier_is_derived_from_the_current_motion_files(tmp_path: Path) -> None:
    ref_dir, _impl, rows = final_ref(tmp_path)
    write_motion(ref_dir, SPLASH_CLEAN, age_s=3600)  # older than the clone
    (ref_dir / "fast-qa.json").write_text(json.dumps(rows))

    plan = repair_plan.build_repair_plan("https://r.test/", "http://i.test/", "demo", "s", ref_root=ref_dir.parent)

    assert plan["completion"]["tier"] == cl.TIER_INCOMPLETE
    assert plan["completion"]["motionFamilies"]["splash"]["status"] == "stale"
    assert any(issue["kind"] == "splash-stale" for issue in plan["issues"])


# --- checker build stamp: which code captured and which code graded --------------------------


def stamp_of(char: str) -> dict[str, Any]:
    return {"schema": 1, "treeSha256": char * 64, "fileCount": 3}


def test_fast_qa_report_records_the_capturing_checker_and_the_grader(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa.build_stamp, "checker_stamp", lambda *_a, **_k: stamp_of("a"))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda args: subprocess.CompletedProcess(args, 0, "", ""))

    def crash(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("health crashed")

    monkeypatch.setattr(qa, "run_health", crash)
    assert qa.run_qa("https://r.test/", "http://i.test/", "demo", "s", ref_root=tmp_path, widths_override=[1280],
                     slice_threshold=0.03, ssim_threshold=0.9) == 1
    stored = json.loads((tmp_path / "demo" / "fast-qa-iteration.json").read_text())
    assert stored["checker"] == stamp_of("a") and stored["completion"]["gradedBy"] == stamp_of("a")
    lines = (tmp_path / "demo" / "fast-qa-iteration.md").read_text().splitlines()
    assert "checker " + "a" * 12 in lines and not any(line.startswith("graded by") for line in lines)


def test_completion_command_regrades_with_its_own_stamp_and_keeps_the_capture_stamp(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from ui_clone.fast import completion

    ref_dir, _impl, rows = final_ref(tmp_path)
    write_motion(ref_dir, SPLASH_CLEAN)
    monkeypatch.setattr(qa.build_stamp, "checker_stamp", lambda *_a, **_k: stamp_of("a"))
    qa.refresh_completion(rows, ref_dir)
    rows["checker"] = stamp_of("a")
    (ref_dir / "fast-qa.json").write_text(json.dumps(rows))
    (ref_dir / "fast-qa.md").write_text(qa.build_markdown(rows))
    assert "checker " + "a" * 12 in (ref_dir / "fast-qa.md").read_text()

    code = completion.main(["demo", "--ref-root", str(ref_dir.parent)])
    same = capsys.readouterr().out
    assert code == 1 and "checker " + "a" * 12 in same and "graded by" not in same

    monkeypatch.setattr(qa.build_stamp, "checker_stamp", lambda *_a, **_k: stamp_of("b"))
    completion.main(["demo", "--ref-root", str(ref_dir.parent)])
    out = capsys.readouterr().out
    assert out.count("completion:") == 1
    assert "checker " + "b" * 12 in out and f"graded by {'b' * 12} (captured by {'a' * 12})" in out
    final = json.loads((ref_dir / "fast-qa.json").read_text())
    assert final["checker"] == stamp_of("a") and final["completion"]["gradedBy"] == stamp_of("b")
    assert f"graded by {'b' * 12} (captured by {'a' * 12})" in (ref_dir / "fast-qa.md").read_text()


def test_reports_without_or_with_malformed_stamps_still_load_everywhere(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from ui_clone.fast import completion

    ref_dir, _impl, rows = final_ref(tmp_path)
    write_motion(ref_dir, SPLASH_CLEAN)
    assert "checker" not in rows
    (ref_dir / "fast-qa.json").write_text(json.dumps(rows))

    assert "checker" not in qa.build_markdown(rows)  # an older report prints no stamp line
    plan = repair_plan.build_repair_plan("https://r.test/", "http://i.test/", "demo", "s", ref_root=ref_dir.parent)
    assert plan["completion"]["tier"]
    assert "\n".join(_verification_section(ref_dir))  # teardown reads the same file

    completion.main(["demo", "--ref-root", str(ref_dir.parent)])  # an older capture: grader known, capturer unknown
    assert "(captured by unknown)" in capsys.readouterr().out
    stored = json.loads((ref_dir / "fast-qa.json").read_text())
    assert "checker" not in stored and stored["completion"]["gradedBy"]["treeSha256"]

    bad = {**stored, "checker": "garbage", "completion": {**stored["completion"], "gradedBy": 7}}
    (ref_dir / "fast-qa.json").write_text(json.dumps(bad))
    assert qa.build_markdown(bad)
    assert repair_plan.build_repair_plan("https://r.test/", "http://i.test/", "demo", "s",
                                         ref_root=ref_dir.parent)["completion"]["tier"]
    completion.main(["demo", "--ref-root", str(ref_dir.parent)])
    assert json.loads((ref_dir / "fast-qa.json").read_text())["completion"]["gradedBy"]["treeSha256"]


def run_crashed_qa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(qa, "_run_agent_browser", lambda args: subprocess.CompletedProcess(args, 0, "", ""))

    def crash(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("health crashed")

    monkeypatch.setattr(qa, "run_health", crash)
    assert qa.run_qa("https://r.test/", "http://i.test/", "demo", "s", ref_root=tmp_path, widths_override=[1280],
                     slice_threshold=0.03, ssim_threshold=0.9) == 1
    stored: dict[str, Any] = json.loads((tmp_path / "demo" / "fast-qa-iteration.json").read_text())
    return stored


def test_one_qa_run_grades_with_its_capture_stamp_and_flags_a_tree_that_changed_mid_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stamps = iter([stamp_of("a"), stamp_of("b")])  # start of the run, then the end of the run
    monkeypatch.setattr(qa.build_stamp, "checker_stamp", lambda *_a, **_k: next(stamps))
    stored = run_crashed_qa(tmp_path, monkeypatch)
    assert stored["checker"] == {**stamp_of("a"), "treeChangedDuringRun": True}
    assert stored["completion"]["gradedBy"] == stamp_of("b")
    text = (tmp_path / "demo" / "fast-qa-iteration.md").read_text()
    assert f"graded by {'b' * 12} (captured by {'a' * 12})" in text and "changed during the capture run" in text


def test_a_failing_stamp_never_stops_the_qa_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_root: Path) -> Any:
        raise OSError("walk failed")

    monkeypatch.setattr(qa.build_stamp, "tree_files", boom)
    stored = run_crashed_qa(tmp_path, monkeypatch)
    assert "treeSha256" not in stored["checker"] and "walk failed" in stored["checker"]["error"]
    assert stored["completion"]["tier"] == cl.TIER_INCOMPLETE
    assert "checker " not in (tmp_path / "demo" / "fast-qa-iteration.md").read_text()


@pytest.mark.parametrize("other", [
    {"slices": [{"pass": True, "selfCalibration": {"pass": False}}]},
    {"slices": [{"pass": True, "rendered": {"pass": True, "status": "stale"}}]},
    {"checks": [{"name": "keyframes-diff", "pass": True, "bindingDiffCount": 1}]},
])
def test_checker_limit_does_not_excuse_contradictory_passing_width(other: dict[str, Any]) -> None:
    candidate = report({"1440": width([limited_row()]), "390": {"pass": True, **other}})
    outcome = cl.completion_tier(candidate)
    assert outcome["tier"] == cl.TIER_INCOMPLETE
    assert any("390" in reason for reason in outcome["incompleteReasons"])
