"""Scoped agreement, measurement coverage and the canonical verdict are independent."""

from __future__ import annotations

from typing import Any

from ui_clone.fast import fidelity, qa


def sample(changed: int = 0) -> dict[str, Any]:
    return {"ssim": 1, "pass": True, "rgbComparison": {
        "identical": not changed, "totalPixels": 100, "changedPixels": changed,
        "maxChannelDelta": 1 if changed else 0, "status": "compared"}}


def source() -> dict[str, Any]:
    return {
        "scope": {"requiredRenderedWidths": [1440, 390]},
        "widths": {"1440": {
            "slices": [sample(1), sample()],
            "checks": [{"name": "transition-fires", "pass": True,
                        "entries": [{"outcome": "pass", "coverage": {"timing": "matched"}},
                                    {"outcome": "skip"}, {"outcome": "unmatched"}]}],
        }},
        "completion": {"tier": "INCOMPLETE", "motionFamilies": {
            "scroll": {"status": "pass"}, "splash": {"status": "unmeasurable"}}},
    }


def test_counts_do_not_certify_different_dimensions() -> None:
    report = source()
    result = fidelity.summarize(report)
    c = result["criteria"]
    assert set(c) == {"screen", "timing", "interaction", "coverage"}
    screen = c["screen"]["widths"]["1440"]
    assert screen["sliceChecks"]["status"] == "matched"
    assert screen["rgbIdentity"]["agreementAmongMeasured"] == 0.5
    assert screen["rgbIdentity"]["status"] == "different"
    assert c["screen"]["scrollPosition"] == "pass"
    assert c["timing"]["savedInputAudits"]["status"] == "unmeasured"
    assert c["timing"]["introVideo"] == "unknown"
    assert c["timing"]["hoverMetadata"]["1440"]["measuredFraction"] == 1 / 3
    hover = c["interaction"]["widths"]["1440"]["hover"]
    assert hover["status"] == "partial" and hover["checkStatus"] == "pass"
    assert hover["agreementAmongMeasured"] == 1 and hover["measuredFraction"] == 1 / 3
    assert hover["skipped"] == hover["unknown"] == 1
    assert c["coverage"]["declaredTargets"] is None
    assert c["coverage"]["missingRenderedWidths"] == ["390"]
    assert not c["coverage"]["wholeCloneCertified"]
    text = "\n".join(fidelity.markdown(result))
    assert "1/1 matched, 1/3 measured, 2 unmeasured" in text
    assert report["completion"]["tier"] == "INCOMPLETE"


def test_missing_composite_stale_and_out_of_range_are_unmeasured() -> None:
    report = source()
    report["widths"]["1440"].update(
        slices=[dict(sample(), rendered={}), dict(sample(), status="stale"), dict(sample(), ssim=1.001)],
        scrollStatus="unmeasurable")
    c = fidelity.summarize(report)["criteria"]
    checks = c["screen"]["widths"]["1440"]["sliceChecks"]
    assert checks["measured"] == 0 and checks["stale"] == 1
    assert checks["agreementAmongMeasured"] is None
    assert c["coverage"]["unmeasurableScrollWidths"] == ["1440"]
    assert c["coverage"]["missingRenderedWidths"] == ["1440", "390"]


def test_failed_motion_stays_visible_alongside_missing_inputs() -> None:
    report = source()
    entries = report["widths"]["1440"]["checks"][0]["entries"]
    entries.extend([{"outcome": "fail", "coverage": {"timing": "fail"}},
                    {"outcome": "pass", "coverage": {"timing": "partial"}}])
    c = fidelity.summarize(report)["criteria"]
    assert c["interaction"]["widths"]["1440"]["hover"]["status"] == "different"
    unit = c["timing"]["hoverMetadata"]["1440"]
    assert unit["status"] == "different" and unit["agreementAmongMeasured"] == 0.5
    assert unit["measured"] == 2 and unit["unmeasured"] == 3
    assert c["interaction"]["widths"]["1440"]["reveal"]["measuredFraction"] is None


def test_only_complete_observed_clock_and_wheel_rows_count() -> None:
    report = source()
    audit = dict(id="one", status="observed", requested=3, measured=3, exact=3,
                 referenceExact=3, wheel="observed", clock="observed")
    report["motionReview"] = {"plan": "declared", "declared": 3, "rows": [
        audit, dict(audit, id="two", wheel="unmeasurable"), dict(audit, id="three", status="different")]}
    c = fidelity.summarize(report)["criteria"]
    saved = c["timing"]["savedInputAudits"]
    assert saved["pass"] == saved["unknown"] == saved["fail"] == 1
    report["motionReview"]["rows"].pop()
    c = fidelity.summarize(report)["criteria"]
    assert c["coverage"]["targetPlan"] == "invalid"
    assert c["timing"]["savedInputAudits"]["agreementAmongMeasured"] is None


def test_default_qa_includes_per_surface_guidance_and_no_composite_grade() -> None:
    result = qa.build_report("site", "https://ref.test", "https://impl.test", {}, [],
                             recon={"gpuSurfaces": [{"selector": "#hero", "contextType": "WEBGL"}]})
    assert result["gpuTrack"]["surfaces"][0]["sourceVerdict"] == "unknown"
    assert result["fidelity"]["criteria"]["coverage"]["siteCoverage"] == "unknown"
    md = qa.build_markdown(result)
    assert "GPU reconstruction" in md and "Independent success criteria" in md
