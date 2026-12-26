"""Reference reliability diagnostics preserve canonical results and uncertainty."""

from copy import deepcopy

from ui_clone.fast.reference_quality import reference_quality


def test_historical_monument_loading_signature_is_at_risk() -> None:
    row = {"width": 1440, "docHeightRef": 900, "docHeightImpl": 16722, "pass": False,
           "sections": [{"selector": "main.root-section", "refHeight": None, "implHeight": 14697}],
           "slices": [{"offset": 0, "videoPhaseSync": {"refCandidates": {"status": "captured", "videos": []},
                       "implCandidates": {"status": "captured", "videos": [{"index": 0}]}}}]}
    recon = {"docHeightByWidth": {"1440": 16722}, "loadLifecycle": {"hasTransientOverlay": True}}
    original = deepcopy((row, recon))
    result = reference_quality(row, recon)
    assert (row, recon) == original
    assert result["status"] == "at-risk"
    codes = {f["code"] for f in result["findings"]}
    assert {"reference-height-collapse", "reference-landmarks-unmeasured",
            "reference-intro-readiness-unverified", "reference-media-counterpart-missing"} <= codes
    assert result["diagnosticOnly"] is True and result["acceptanceEligible"] is False
    assert result["canonicalVerdictUnchanged"] is True


def test_baseline_normalized_same_session_is_not_natural_revisit_proof() -> None:
    row = {"docHeightRef": 17164, "slices": [{"offset": 900,
           "animationNormalization": {"ref": {"normalized": 3}}, "mediaPhase": {"status": "synced"},
           "selfCalibration": {"source": "sameSession", "diffFraction": 0, "ssim": .999938}}]}
    result = reference_quality(row)
    codes = {f["code"] for f in result["findings"]}
    assert {"normalized-reference-state", "reference-self-variation-observed",
            "native-reference-repeatability-unverified"} <= codes
    assert result["status"] == "unverified"
    assert "same reached offset" in next(f for f in result["findings"] if f["code"] == "normalized-reference-state")["nextStep"]


def test_height_difference_from_clone_alone_does_not_prove_reference_loading_failure() -> None:
    result = reference_quality({"width": 1440, "docHeightRef": 900, "docHeightImpl": 16722})
    assert "reference-height-collapse" not in {f["code"] for f in result["findings"]}
    assert result["status"] == "unverified"


def test_no_reference_video_capture_does_not_mean_missing_video() -> None:
    result = reference_quality({"docHeightRef": 900, "slices": [{"videoPhaseSync": {
        "refCandidates": {"status": "error"}, "implCandidates": {"videos": [{}]}}}]})
    assert "reference-media-counterpart-missing" not in {f["code"] for f in result["findings"]}


def test_explicit_not_ready_and_unresolved_checks_remain_visible() -> None:
    result = reference_quality({"introReadiness": {"ref": False}, "checks": [
        {"name": "transition-fires", "pass": True, "status": "not-measured"}]})
    assert result["status"] == "at-risk"
    assert {"reference-intro-not-ready", "comparison-state-unresolved"} <= {f["code"] for f in result["findings"]}


def test_unmeasurable_media_pair_is_not_a_clean_slice() -> None:
    result = reference_quality({"docHeightRef": 900, "slices": [{"offset": 900, "pass": True,
        "videoPhaseSync": {"status": "unmeasurable", "reason": "ambiguous counterpart"}}]})
    finding = next(f for f in result["findings"] if f["code"] == "slice-state-unresolved")
    assert finding["evidence"]["rows"][0]["reason"] == "ambiguous counterpart"
    assert result["acceptanceEligible"] is False


def test_missing_malformed_or_nonfinite_metadata_never_returns_pass() -> None:
    for row in ({}, {"docHeightRef": float("nan"), "checks": None, "slices": [None], "sections": False},
                {"docHeightRef": 10**1000, "checks": [{"status": []}]},
                {"docHeightRef": 900, "slices": [{"selfCalibration": {"diffFraction": True, "ssim": float("inf")}}]}):
        result = reference_quality(row, {"docHeightByWidth": []})
        assert result["status"] == "unverified"
        assert result["acceptanceEligible"] is False


def test_bounded_rows_disclose_truncation() -> None:
    result = reference_quality({"docHeightRef": 900, "checks": [{}] * 4097})
    assert "diagnostic-input-truncated" in {f["code"] for f in result["findings"]}
