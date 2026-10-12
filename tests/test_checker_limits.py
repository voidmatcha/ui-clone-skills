"""Completion tiers: PASS / PASS_WITH_CHECKER_LIMITS / INCOMPLETE and their receipts.

A limit tier is reachable only when every non-passing row carries a receipt
that re-validates from its own numbers. Any other non-pass row, and any
health, GPU, opaque-frame, or unexplained unmeasurable problem, is INCOMPLETE.
"""
from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import checker_limits as cl
from ui_clone.fast import qa, repair_plan
from ui_clone.teardown import _verification_section


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("unexpected real agent-browser command")

    monkeypatch.setattr(qa, "_run_agent_browser", forbidden)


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


def test_limit_revalidates_from_its_receipt() -> None:
    good: dict[str, Any] = {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt()}
    assert cl.validate_limit(good) is True
    tampered = copy.deepcopy(good)
    tampered["receipt"]["samples"][0]["cloneDiff"] = 0.2
    assert cl.validate_limit(tampered) is False
    assert cl.validate_limit({"reason": "made-up-reason", "receipt": good["receipt"]}) is False
    assert cl.validate_limit({"reason": cl.REASON_BASELINE_OUTLIER}) is False
    assert cl.validate_limit(None) is False


# --- completion_tier ---------------------------------------------------------


def limited_row(offset: int = 6300) -> dict[str, Any]:
    return {"offset": offset, "pass": False, "status": "noise-bound", "diffFraction": 0.0586,
            "checkerLimit": {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt()}}


def width(slices: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"width": 1440, "pass": False, "heightPass": True, "scrollIssue": None, "checks": [], "sections": [],
            "slices": slices, **extra}


def report(widths: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"pass": False, "health": {"pass": True, "checks": []}, "opaqueFrames": {"pass": True},
            "gpu": [{"selector": "canvas", "verdict": "pass"}], "widths": widths, **extra}


def test_passing_report_is_pass_with_no_limits() -> None:
    assert cl.completion_tier({"pass": True})["tier"] == cl.TIER_PASS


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
    return qa.apply_independent_calibration_samples(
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
    candidate["scope"] = {"mode": "final", "acceptanceEligible": True}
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


def test_splash_limit_needs_navigation_alignment_and_lifecycle_evidence(tmp_path: Path) -> None:
    ref_dir, impl, splash, wrapper = splash_fixture(tmp_path)
    assert cl.splash_load_latency_limit(ref_dir, None, splash, wrapper) is None
    assert cl.splash_load_latency_limit(ref_dir, impl, splash, "no alignment line") is None
    (splash / "splash-navigation-impl.txt").unlink()
    assert cl.splash_load_latency_limit(ref_dir, impl, splash, wrapper) is None


def plan_for(tmp_path: Path, ref_dir: Path, wrapper: str, **kwargs: Any) -> dict[str, Any]:
    (ref_dir / "fast-qa.json").write_text(json.dumps({
        "pass": True, "health": {"pass": True, "checks": []}, "widths": {"1440": {"pass": True, "slices": []}},
        "gpu": [],
    }))
    (ref_dir / "transitions" / "video-motion-result.txt").write_text(
        wrapper + "❌ Splash / intro divergence\n# video-motion-compare: COMPLETE\n")
    return repair_plan.build_repair_plan("https://r.test/", "http://i.test/", "demo", "s", ref_root=tmp_path / "ref", **kwargs)


def test_repair_plan_marks_the_splash_as_a_limit_not_a_repair(tmp_path: Path) -> None:
    ref_dir, _impl, _splash, wrapper = splash_fixture(tmp_path)
    plan = plan_for(tmp_path, ref_dir, wrapper)
    [issue] = plan["issues"]
    assert issue["kind"] == "video-motion" and issue["checkerLimits"][0]["reason"] == cl.REASON_LOAD_LATENCY
    assert plan["queueEmpty"] is True and plan["nextCommand"] is None
    assert plan["completion"]["tier"] == cl.TIER_LIMITS
    assert plan["completion"]["notMeasured"] == [cl.NOT_MEASURED[cl.REASON_LOAD_LATENCY]]
    assert plan["needsFullVerification"] is True


def test_repair_plan_stays_incomplete_without_the_clone_lifecycle(tmp_path: Path) -> None:
    ref_dir, impl, _splash, wrapper = splash_fixture(tmp_path)
    impl.unlink()
    plan = plan_for(tmp_path, ref_dir, wrapper)
    assert "checkerLimits" not in plan["issues"][0]
    assert plan["queueEmpty"] is False and plan["completion"]["tier"] == cl.TIER_INCOMPLETE
    assert plan["nextCommand"]


def test_repair_plan_limit_does_not_hide_a_second_unexplained_failure(tmp_path: Path) -> None:
    ref_dir, _impl, _splash, wrapper = splash_fixture(tmp_path)
    (ref_dir / "transitions" / "click-state-result.txt").write_text(
        "❌ awards-cert divergence [single]\n")
    plan = plan_for(tmp_path, ref_dir, wrapper)
    assert plan["completion"]["tier"] == cl.TIER_INCOMPLETE
    assert plan["completion"]["unresolvedCount"] == 1
    assert plan["queueEmpty"] is False
