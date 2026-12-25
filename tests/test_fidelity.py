"""Informational summaries preserve precision, units, gaps and stale evidence."""

import copy
import math
from typing import Any

import pytest

from ui_clone.fast import fidelity


def pair(changed: int = 0, ssim: float = 1.0) -> dict[str, Any]:
    return {"ssim": ssim, "rgbComparison": {
        "status": "compared", "identical": changed == 0, "changedPixels": changed,
        "totalPixels": 100, "maxChannelDelta": 0 if changed == 0 else 1,
    }}


def report(rows: list[Any], checks: list[Any] | None = None) -> dict[str, Any]:
    return {"widths": {"1440": {"slices": rows, "checks": checks or []}}}


def test_screenshot_precision_gaps_and_reference_remain_separate() -> None:
    almost = 0.999999999999981
    rows = [pair(), pair(1, almost), {}]
    rows[0]["selfCalibration"] = pair()
    result = fidelity.summarize(report(rows))["settled"]["widths"]["1440"]
    assert result["rgb"] == {"exact": 1, "measured": 2, "missing": 1, "exactRate": 1 / 3,
                             "pixels": {"compared": 200, "changed": 1, "matchRate": 199 / 200}}
    assert result["ssim"] == {
        "mean": math.fsum([1.0, almost]) / 2, "worst": almost, "samples": 2, "missing": 1,
    }
    assert result["ssim"]["mean"] < 1
    assert result["referenceRgb"]["exact"] == result["referenceRgb"]["measured"] == 1
    assert result["referenceSsim"]["samples"] == 1


def test_pixel_match_uses_measured_area_and_excludes_missing_pairs() -> None:
    small = pair(3)
    small["rgbComparison"]["totalPixels"] = 5
    summary = fidelity.summarize(report([pair(), small, {}]))
    row = summary["settled"]["widths"]["1440"]
    assert row["rgb"]["exactRate"] == 1 / 3
    assert row["rgb"]["pixels"] == {"compared": 105, "changed": 3, "matchRate": 102 / 105}
    assert row["referenceRgb"]["pixels"]["matchRate"] is None
    assert "3 changed out of 105" in "\n".join(fidelity.markdown(summary))


def test_rendered_capture_is_used_over_masked_dom_pair() -> None:
    row = {**pair(), "rendered": pair(1, 0.9)}
    result = fidelity.summarize(report([row]))["settled"]["widths"]["1440"]
    assert result["rgb"]["exact"] == 0
    assert result["ssim"]["mean"] == 0.9


@pytest.mark.parametrize("rows", [[], [{}], [None], [{"ssim": math.nan}],
                                      [{"ssim": math.inf}], [{"ssim": True}]])
def test_missing_measurements_have_unknown_rates(rows: list[Any]) -> None:
    result = fidelity.summarize(report(rows))["settled"]["widths"]["1440"]
    assert result["rgb"]["exactRate"] is None
    assert result["ssim"]["mean"] is None
    assert result["ssim"]["worst"] is None
    assert result["ssim"]["samples"] == 0


@pytest.mark.parametrize("change", [
    {"totalPixels": 0}, {"maxChannelDelta": 1}, {"maxChannelDelta": None}, {"changedPixels": True}, {"changedPixels": -1},
    {"changedPixels": 101}, {"changedPixels": 1, "identical": True},
    {"changedPixels": 0, "identical": False}, {"status": "size-mismatch"},
])
def test_malformed_rgb_does_not_claim_identity(change: dict[str, Any]) -> None:
    row = pair()
    row["rgbComparison"].update(change)
    result = fidelity.summarize(report([row]))["settled"]["widths"]["1440"]
    assert result["rgb"]["measured"] == 0
    assert result["rgb"]["exactRate"] is None
    assert result["rgb"]["pixels"]["matchRate"] is None


def test_family_and_native_target_units_are_separate() -> None:
    checks = [
        {"name": "transition-fires", "status": "unmeasurable", "pass": False,
         "entries": [{"outcome": name} for name in
                     ["pass", "pass", "fail", "unmeasurable", "unmatched", "skip"]]},
        {"name": "reveal-trigger", "pass": True, "checked": 4, "failures": []},
    ]
    value = report([pair()], checks)
    value["completion"] = {"motionFamilies": {
        "scroll": {"status": "pass"}, "splash": {"status": "stale"},
        "click": {"status": "fail"}, "hover": {"status": "unmeasurable"},
        "other": {"status": "not_applicable"},
    }}
    before = copy.deepcopy(value)
    summary = fidelity.summarize(value)
    assert value == before
    assert summary["informationalOnly"] is True
    families = summary["motion"]["families"]
    assert families["counts"] == {"pass": 1, "fail": 1, "unknown": 1,
                                   "stale": 1, "notApplicable": 1}
    hover, reveal = summary["motion"]["widths"]["1440"]["checks"]
    assert hover["status"] == "unknown"
    assert hover["samples"] == {"pass": 2, "fail": 1, "unknown": 2, "stale": 0,
                                 "skipped": 1, "total": 6, "measured": 3, "passRate": 2 / 6}
    assert reveal["samples"]["pass"] == reveal["samples"]["measured"] == 4
    assert reveal["samples"]["passRate"] == 1
    text = "\n".join(fidelity.markdown(summary))
    assert "RGB exact 1/1" in text
    assert "splash stale" in text
    assert "3/6 measured" in text
    assert "2 unknown" in text


def test_stale_samples_cannot_count_as_current_passes() -> None:
    checks = [
        {"name": "transition-fires", "status": "stale", "entries": [{"outcome": "pass"}]},
        {"name": "reveal-trigger", "status": "stale", "checked": 4, "failures": []},
    ]
    result = fidelity.summarize(report([], checks))["motion"]["widths"]["1440"]["checks"]
    for check in result:
        assert check["status"] == "stale"
        assert check["samples"]["pass"] == 0
        assert check["samples"]["measured"] == 0
        assert check["samples"]["passRate"] is None
        assert check["samples"]["stale"] == check["samples"]["total"]


def test_reveal_unknown_rows_do_not_enter_measured_count() -> None:
    checks = [{"name": "reveal-trigger", "status": "unmeasurable", "checked": 4,
               "failures": [{"candidateId": "a"}], "unresolved": [{"candidateId": "b"}]}]
    counts = fidelity.summarize(report([], checks))["motion"]["widths"]["1440"]["checks"][0]["samples"]
    assert counts["pass"] == 3 and counts["fail"] == 1 and counts["unknown"] == 1
    assert counts["measured"] == 4 and counts["total"] == 5 and counts["passRate"] == 3 / 5


def test_zero_sample_and_malformed_reports_stay_unmeasured() -> None:
    summary = fidelity.summarize({"widths": None, "completion": {"motionFamilies": None}})
    assert summary["settled"]["widths"] == {}
    assert summary["motion"]["families"]["rows"] == []
    assert "Motion families — unmeasured." in fidelity.markdown(summary)
    summary = fidelity.summarize(report([], [{"name": "reveal-trigger", "pass": True}]))
    counts = summary["motion"]["widths"]["1440"]["checks"][0]["samples"]
    assert counts["measured"] == 0 and counts["passRate"] is None


def test_unknown_aggregate_cannot_claim_all_samples_pass_without_gap_receipt() -> None:
    checks = [{"name": "reveal-trigger", "status": "unmeasurable", "checked": 4,
               "failures": []}]
    counts = fidelity.summarize(report([], checks))["motion"]["widths"]["1440"]["checks"][0]["samples"]
    assert counts["pass"] == 0 and counts["unknown"] == 4
    assert counts["measured"] == 0 and counts["passRate"] is None


def test_matching_hover_endpoints_do_not_certify_timing_or_trajectory() -> None:
    entries = [{"outcome": "pass", "coverage": {"timing": sample}}
               for sample in ("matched", "partial", "not-measured")]
    entries.append({"outcome": "pass"})  # Legacy endpoint-only evidence.
    summary = fidelity.summarize(report([pair()], [{"name": "transition-fires", "pass": True, "entries": entries}]))
    check = summary["motion"]["widths"]["1440"]["checks"][0]
    assert check["samples"]["passRate"] == 1
    assert check["timing"] == {"matched": 1, "partial": 1, "fail": 0, "unmeasured": 2}
    assert check["trajectory"] == "not-measured"
    rendered = "\n".join(fidelity.markdown(summary))
    assert "intermediate frames unmeasured" in rendered
    assert "1 matched, 0 failed, 1 partial, 2 unmeasured" in rendered


def test_empty_or_stale_hover_checks_do_not_report_verified_motion() -> None:
    checks = [
        {"name": "transition-fires", "pass": True, "entries": [{"outcome": "skip"}]},
        {"name": "transition-fires", "status": "stale",
         "entries": [{"outcome": "pass", "coverage": {"timing": "matched"}}]},
        {"name": "transition-fires", "pass": False,
         "entries": [{"outcome": "fail", "coverage": {"timing": "fail"}}]},
    ]
    summary = fidelity.summarize(report([], checks))
    empty, stale, failed = summary["motion"]["widths"]["1440"]["checks"]
    assert empty["status"] == "unknown"
    assert stale["timing"]["matched"] == 0
    assert failed["timing"]["fail"] == 1
    assert all(row["trajectory"] == "not-measured" for row in (empty, stale, failed))


@pytest.mark.parametrize("rendered", [{}, None, [], "missing"])
def test_explicit_missing_rendered_capture_never_uses_dom_metrics(rendered: Any) -> None:
    row = {**pair(), "pass": True, "rendered": rendered}
    summary = fidelity.summarize(report([row]))
    settled = summary["settled"]["widths"]["1440"]
    screen = summary["criteria"]["screen"]["widths"]["1440"]
    assert settled["samples"] == 1
    assert settled["ssim"]["samples"] == screen["sliceChecks"]["measured"] == 0
    assert settled["rgb"]["measured"] == screen["rgbIdentity"]["measured"] == 0
    assert settled["ssim"]["mean"] is None
    assert settled["rgb"]["pixels"]["matchRate"] is None


@pytest.mark.parametrize("stale_at", ["row", "rendered", "both"])
@pytest.mark.parametrize("status", ["stale", "STALE"])
def test_stale_screenshots_do_not_enter_fresh_metrics(stale_at: str, status: str) -> None:
    stale = {**pair(), "pass": True, "rendered": {**pair(), "pass": True, "selfCalibration": pair()}}
    if stale_at in {"row", "both"}:
        stale["status"] = status
    if stale_at in {"rendered", "both"}:
        stale["rendered"]["status"] = status
    fresh = {**pair(1, 0.9), "pass": False}
    before = copy.deepcopy(stale)
    summary = fidelity.summarize(report([stale, fresh]))
    settled = summary["settled"]["widths"]["1440"]
    screen = summary["criteria"]["screen"]["widths"]["1440"]
    assert settled["samples"] == 2
    assert settled["ssim"] == {"mean": 0.9, "worst": 0.9, "samples": 1, "missing": 1}
    assert settled["rgb"]["measured"] == screen["rgbIdentity"]["measured"] == 1
    assert settled["rgb"]["exact"] == 0
    assert settled["rgb"]["pixels"] == {"compared": 100, "changed": 1, "matchRate": 0.99}
    assert settled["referenceRgb"]["measured"] == settled["referenceSsim"]["samples"] == 0
    assert screen["sliceChecks"]["stale"] == screen["rgbIdentity"]["stale"] == 1
    assert stale == before


def test_legacy_row_without_rendered_field_keeps_fresh_metrics() -> None:
    summary = fidelity.summarize(report([{**pair(), "pass": True}]))
    settled = summary["settled"]["widths"]["1440"]
    assert settled["ssim"]["samples"] == settled["rgb"]["measured"] == 1
    assert settled["ssim"]["mean"] == 1
    assert summary["criteria"]["screen"]["widths"]["1440"]["sliceChecks"]["measured"] == 1


def test_stale_self_calibration_cannot_become_a_fresh_reference_measurement() -> None:
    row = {**pair(), "selfCalibration": {**pair(), "status": "stale"}}
    settled = fidelity.summarize(report([row]))["settled"]["widths"]["1440"]
    assert settled["ssim"]["samples"] == settled["rgb"]["measured"] == 1
    assert settled["referenceSsim"]["samples"] == settled["referenceRgb"]["measured"] == 0


@pytest.mark.parametrize("layer", ["dom", "rendered"])
def test_failed_calibration_cannot_count_as_an_exact_match(layer: str) -> None:
    row = {**pair(), "pass": True, "rendered": {**pair(), "pass": True}}
    (row if layer == "dom" else row["rendered"])["selfCalibration"] = {**pair(4, .86), "pass": False}
    summary = fidelity.summarize(report([row]))
    settled = summary["settled"]["widths"]["1440"]
    assert settled["ssim"]["samples"] == settled["rgb"]["measured"] == 0
    checks = summary["criteria"]["screen"]["widths"]["1440"]
    assert checks["sliceChecks"]["unknown"] == checks["rgbIdentity"]["unknown"] == 1
    if layer == "rendered":
        assert settled["referenceSsim"]["mean"] == .86


@pytest.mark.parametrize("where", ["outer", "rendered"])
def test_unmeasurable_perfect_pixels_are_not_comparable(where: str) -> None:
    blocked = {**pair(), "pass": False, "rendered": {**pair(), "pass": True}}
    (blocked if where == "outer" else blocked["rendered"])["status"] = "unmeasurable"
    r = report([blocked, {**pair(4, .65), "pass": False}])
    summary = fidelity.summarize(r)
    settled = summary["settled"]["widths"]["1440"]
    assert settled["ssim"] == {"mean": .65, "worst": .65, "samples": 1, "missing": 1}
    assert settled["rgb"]["exact"] == 0
    checks = summary["criteria"]["screen"]["widths"]["1440"]
    assert checks["sliceChecks"]["measured"] == checks["rgbIdentity"]["measured"] == 1
    assert checks["sliceChecks"]["fail"] == 1 and checks["sliceChecks"]["unknown"] == 1
    assert blocked["rendered"]["ssim"] == 1


def test_identical_cover_does_not_score_the_unreached_body() -> None:
    cover = {**pair(), "pass": True, "selfCalibration": {"pass": True}}
    entry = {"name": "entry-button", "status": "unmeasurable", "selector": "#go",
             "activated": False, "pass": False, "cover": cover,
             "before": {k: {"state": "button"} for k in ("ref", "impl")}}
    r = report([{**pair(), "pass": True}], [entry])
    summary = fidelity.summarize(r)
    row = summary["settled"]["widths"]["1440"]
    assert row["ssim"]["mean"] is None and row["ssim"]["missing"] == 1
    assert row["entry"]["coverSsim"] == 1 and row["entry"]["state"] == "unresolved"
    assert summary["criteria"]["screen"]["widths"]["1440"]["rgbIdentity"]["measured"] == 0
    assert "cover SSIM 1" in "\n".join(fidelity.markdown(summary))
    entry.update(activated=True, status="fail", cover={**cover, "pass": False, "ssim": .42})
    row = fidelity.summarize(r)["settled"]["widths"]["1440"]
    assert row["entry"] == {"state": "entered", "coverSsim": .42}
    assert row["ssim"]["mean"] == 1
