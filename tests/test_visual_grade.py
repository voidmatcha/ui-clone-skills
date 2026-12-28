"""The visual grade describes captured static screens at one width only."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from ui_clone.fast import fidelity


def sweep(*scores: float) -> dict[str, Any]:
    rows = [{"offset": i * 900, "pass": True, "ssim": 1, "diffFraction": 0,
             "effectiveSliceThreshold": .03, "effectiveSsimThreshold": .9,
             "rendered": {"ssim": score, "pass": True, "effectiveSsimThreshold": .7}}
            for i, score in enumerate(scores)]
    health = ["impl-reachable", "stale-build", "unresolved-imports", "blank-viewport", "console-errors", "mobile-overflow"]
    return {"visualInputsCurrent": True, "implementationInputs": {"files": {"index.html": "digest"}},
            "scope": {"mode": "final", "acceptanceEligible": True, "acceptanceScope": "desktop",
                      "executedWidths": [1440], "requiredWidths": [1440], "requiredRenderedWidths": [1440],
                      "requiredBandWidths": [], "primaryWidth": 1440},
            "health": {"pass": True, "checks": [{"name": name, "pass": True} for name in health]},
            "verdict": "FAIL", "completion": {"tier": "INCOMPLETE"},
            "widths": {"1440": {"width": 1440, "pass": False, "band": False, "slices": rows,
                                "heightPass": True, "docHeightRef": len(rows) * 900,
                                "docHeightImpl": len(rows) * 900, "scrollStatus": "measured"}}}


def grade(report: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = fidelity.summarize(report)["criteria"]["screen"]["widths"]["1440"]["visual"]
    return result


def test_visual_pass_on_both_boundaries_preserves_official_failure() -> None:
    report = sweep(1, 1, .95, 1, 1)
    before = copy.deepcopy(report)
    result = grade(report)
    assert result["status"] == "PASS" and result["worstOffset"] == 1800
    assert result["acceptanceEligible"] is False and result["measured"] == result["planned"] == 5
    assert "VISUAL PASS" in "\n".join(fidelity.markdown(fidelity.summarize(report)))
    assert report == before


@pytest.mark.parametrize(("scores", "status"), [
    ((1,), "SINGLE_SCREEN"), ((.94,), "REVIEW"), ((.989999, .99), "REVIEW"),
    ((.949999, 1, 1, 1, 1, 1), "REVIEW"), ((1, 1), "PASS"),
])
def test_rendered_scores_and_single_screen_scope(scores: tuple[float, ...], status: str) -> None:
    report = sweep(*scores)
    assert grade(report)["status"] == status
    assert ("VISUAL PASS" in "\n".join(fidelity.markdown(fidelity.summarize(report)))) == (status == "PASS")


@pytest.mark.parametrize("change", [
    {"status": "stale"}, {"unmeasurable": True}, {"rendered": {}}, {"offset": 0},
    {"selfCalibration": {"pass": False}}, {"rendered": {"ssim": float("nan"), "pass": True}},
    {"rendered": {"ssim": 1, "pass": True, "effectiveSsimThreshold": .7, "rgbComparison": {"status": "size-mismatch"}}},
])
def test_invalid_sample_cannot_be_hidden_by_other_matches(change: dict[str, Any]) -> None:
    report = sweep(1, 1)
    report["widths"]["1440"]["slices"][1].update(change)
    assert grade(report)["status"] == "HOLD"


@pytest.mark.parametrize("change", [
    {"scrollStatus": "unmeasurable"}, {"docHeightImpl": 1801},
    {"docHeightRef": None}, {"grownDocHeights": {"ref": 2700, "impl": 2700}},
])
def test_partial_sweep_cannot_pass(change: dict[str, Any]) -> None:
    report = sweep(1, 1)
    report["widths"]["1440"].update(change)
    assert grade(report)["status"] == "HOLD"


def test_grown_page_requires_its_new_end() -> None:
    report = sweep(1, 1, 1)
    report["widths"]["1440"].update(docHeightRef=1800, docHeightImpl=1800, grownDocHeights={"ref": 2700, "impl": 2700})
    assert grade(report)["status"] == "HOLD"
    report["widths"]["1440"]["finalDocHeights"] = {"ref": 2700, "impl": 2700}
    report["widths"]["1440"]["scrollObservations"] = [
        {"side": side, "requestedOffset": 1800, "observedOffset": 1800} for side in ("reference", "implementation")
    ]
    assert grade(report)["status"] == "PASS"


def test_same_slice_count_does_not_hide_a_new_unseen_end() -> None:
    report = sweep(1, 1)
    width = report["widths"]["1440"]
    width.update(docHeightRef=1000, docHeightImpl=1000, grownDocHeights={"ref": 1600, "impl": 1600})
    width["scrollObservations"] = [
        {"side": side, "requestedOffset": 900, "observedOffset": 100} for side in ("reference", "implementation")
    ]
    assert grade(report)["status"] == "HOLD"
    for observation in width["scrollObservations"]:
        observation["observedOffset"] = 700
    assert grade(report)["status"] == "PASS"


def test_stored_label_cannot_overrule_failed_checks_or_missing_evidence() -> None:
    report = sweep(1, 1)
    report["fidelity"] = fidelity.summarize(report)
    report["widths"]["1440"]["slices"][0]["pass"] = False
    assert grade(report)["status"] == "REVIEW"
    report["health"]["pass"] = False
    assert grade(report)["status"] == "HOLD"
    report["health"]["pass"] = True
    report["scope"]["mode"] = "iteration"
    assert grade(report)["status"] == "HOLD"


@pytest.mark.parametrize("change", [
    {"docHeightImpl": 1200}, {"grownDocHeights": {"ref": 1800, "impl": 1200}},
])
def test_height_label_cannot_contradict_measurements(change: dict[str, Any]) -> None:
    report = sweep(1, 1)
    report["widths"]["1440"].update(change)
    assert grade(report)["status"] == "REVIEW"


@pytest.mark.parametrize("bad", ["missing", "failed"])
def test_health_summary_needs_passing_details(bad: str) -> None:
    report = sweep(1, 1)
    checks = report["health"]["checks"]
    if bad == "missing":
        checks.pop()
    else:
        checks[0]["pass"] = False
    assert grade(report)["status"] == "HOLD"


@pytest.mark.parametrize("missing", ["visualInputsCurrent", "implementationInputs"])
def test_archive_agreement_is_not_a_current_pass(missing: str) -> None:
    report = sweep(1, 1)
    del report[missing]
    result = grade(report)
    assert result["status"] == "HOLD"
    assert result["recordedStatus"] == "PASS"
    assert "VISUAL PASS" not in "\n".join(fidelity.markdown(fidelity.summarize(report)))


def test_a_second_growth_cannot_leave_a_partial_pass() -> None:
    report = sweep(1, 1, 1)
    width = report["widths"]["1440"]
    width.update(docHeightRef=1800, docHeightImpl=1800, grownDocHeights={"ref": 2700, "impl": 2700},
                 finalDocHeights={"ref": 3600, "impl": 2700})
    assert grade(report)["planned"] == 4
    assert grade(report)["status"] == "HOLD"


@pytest.mark.parametrize(("height", "status"), [(901, "SINGLE_SCREEN"), (1349, "SINGLE_SCREEN"), (1350, "PASS")])
def test_near_duplicate_scroll_stops_do_not_count_as_two_screens(height: int, status: str) -> None:
    report = sweep(1, 1)
    report["widths"]["1440"].update(docHeightRef=height, docHeightImpl=height)
    assert grade(report)["status"] == status


def test_band_rows_are_not_printed_as_actionable_holds() -> None:
    report = sweep(1, 1)
    report["widths"]["1440"]["band"] = True
    assert not fidelity.visual_lines(fidelity.summarize(report))


def test_one_pixel_tail_cannot_rescue_a_weak_mean() -> None:
    report = sweep(.975, 1, 1)
    width = report["widths"]["1440"]
    width.update(docHeightRef=1801, docHeightImpl=1801)
    result = grade(report)
    assert result["meanSsim"] > .99 and result["status"] == "REVIEW"
    assert result["coverageWeightedMeanSsim"] == pytest.approx((.975 * 900 + 901) / 1801)
    width.update(docHeightRef=2700, docHeightImpl=2700)
    assert grade(report)["status"] == "PASS"


def test_overlap_check_never_promotes_a_failed_mean() -> None:
    report = sweep(1, 1, .96)
    report["widths"]["1440"].update(docHeightRef=1801, docHeightImpl=1801)
    result = grade(report)
    assert result["coverageWeightedMeanSsim"] > .99
    assert result["meanSsim"] < .99 and result["status"] == "REVIEW"


def test_worst_rendered_screen_names_the_dom_and_reference_repeat_separately() -> None:
    report = sweep(.85, 1)
    row = report["widths"]["1440"]["slices"][0]
    row["rendered"]["selfCalibration"] = {"ssim": .84, "pass": True}
    result = grade(report)
    assert result["status"] == "REVIEW"
    assert result["worstScreen"] == {"layer": "rendered", "domSsim": 1, "referenceRepeatSsim": .84}
    assert "reference repeat 0.84" in "\n".join(fidelity.visual_lines(fidelity.summarize(report)))
    del row["rendered"]["selfCalibration"]
    assert grade(report)["worstScreen"]["referenceRepeatSsim"] is None


def test_shared_snap_exposes_unseen_strip_without_changing_recorded_scores() -> None:
    report = sweep(1, 1, 1)
    width = report["widths"]["1440"]
    width["slices"][1]["scrollTakenOver"] = {"reference": 1390, "implementation": 1389}
    before = copy.deepcopy(report)
    result = grade(report)
    assert result["status"] == "PASS" and result["meanSsim"] == 1
    assert result["verticalCoverage"]["reference"] == {"coveredPx": 2210, "gaps": [[900, 1390]], "assumedStops": 2}
    assert result["verticalCoverage"]["implementation"]["coveredPx"] == 2211
    assert "900–1390" in "\n".join(fidelity.visual_lines(fidelity.summarize(report)))
    assert report == before


def test_snap_that_repeats_the_top_is_not_two_screens() -> None:
    report = sweep(1, 1)
    width = report["widths"]["1440"]
    width["scrollObservations"] = [
        {"side": side, "requestedOffset": i * 900, "observedOffset": landed}
        for i, landed in enumerate([0, 5]) for side in ("reference", "implementation")
    ]
    assert grade(report)["status"] == "SINGLE_SCREEN"
    assert grade(report)["verticalCoverage"]["reference"]["assumedStops"] == 0
    width["scrollObservations"][-1]["observedOffset"] = None
    assert grade(report)["status"] == "HOLD"


def test_nonmonotonic_snap_contributes_only_new_pixels_in_capture_order() -> None:
    report = sweep(1, .98, 1, 1)
    width = report["widths"]["1440"]
    for row, offset in zip(width["slices"], [0, 1600, 1200, 2700], strict=True):
        row["scrollTakenOver"] = dict.fromkeys(("reference", "implementation"), offset)
    result = grade(report)
    assert result["verticalCoverage"]["reference"]["gaps"] == [[900, 1200], [2500, 2700]]
    assert result["coverageWeightedMeanSsim"] == pytest.approx((2200 + .98 * 900) / 3100)
    width["scrollObservations"] = [{"side": "reference", "requestedOffset": 900, "observedOffset": 900}]
    assert grade(report)["status"] == "HOLD"
