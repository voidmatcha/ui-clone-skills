"""Compact lifecycle reading must never discard the underlying evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import recon


def evidence_fixture() -> dict[str, Any]:
    return {
        "schemaVersion": 1, "observedUntilMs": 15000, "scanLimited": True,
        "hasTransientOverlay": True,
        "overlays": [{
            "selector": ".loader", "firstSeenMs": 18, "lastSeenMs": 3520,
            "exitMs": 3600, "initialStyle": {
                "opacity": "1", "transform": "matrix(1, 0, 0, 1, 0, 0)", "zIndex": "999",
            },
            "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900},
            "markup": "<div>" + "private-full-tree" * 4000 + "</div>",
            "markupTruncated": True, "markupSampleMs": 260,
            "markupSamples": 3, "markupDirty": True,
        }],
    }


def _return_record() -> dict[str, Any]:
    return dict(
        schemaVersion=1, diagnosticOnly=True, acceptanceEligible=False,
        events=[
            dict(ms=3600, visible=False, reason="opacity"),
            dict(ms=3650, visible=False, reason="display"),
            dict(ms=3700, visible=True, reason="visible"),
        ],
        truncated=False, visibleAtStop=True, returnCount=1, visibleSamples=3,
        firstReturnMs=3700, lastReturnMs=3700, lastSampleMs=3900, maxGapMs=100,
    )


def test_post_exit_identity_and_visibility_remain_diagnostic(tmp_path: Path) -> None:
    spec = evidence_fixture()
    spec["overlays"][0]["postExit"] = _return_record()
    raw = spec["overlays"][0]["postExit"]
    raw["events"][0]["markup"] = "private-full-tree"
    summary = recon.summarize_load_lifecycle(spec, tmp_path / "raw")
    row = summary["overlays"][0]
    assert row["exitMs"] == 3600 and summary["hasTransientOverlay"]
    assert row["postExit"] == {**_return_record(), "status": "captured"}
    assert "private-full-tree" not in json.dumps(summary)
    assert "markup" in raw["events"][0]


@pytest.mark.parametrize("patch", [
    {"returnCount": True}, {"events": []}, {"visibleAtStop": False},
    {"firstReturnMs": 3800}, {"lastReturnMs": None}, {"visibleSamples": -1},
    {"maxGapMs": float("inf")}, {"lastSampleMs": 3699}, {"truncated": True},
    {"events": [{"visible": False, "ms": 3600, "reason": "hidden"}] * 13},
])
def test_malformed_returns_preserve_first_exit(tmp_path: Path, patch: dict[str, Any]) -> None:
    spec = evidence_fixture()
    spec["overlays"][0]["postExit"] = {**_return_record(), **patch}
    summary = recon.summarize_load_lifecycle(spec, tmp_path / "raw")
    row = summary["overlays"][0]
    assert row["exitMs"] == 3600
    assert row["postExit"]["status"] == "invalid"
    assert row["postExit"]["acceptanceEligible"] is False
    json.dumps(summary, allow_nan=False)


def test_compact_metadata_preserves_evidence_without_markup(tmp_path: Path) -> None:
    evidence = evidence_fixture()
    original = json.dumps(evidence, indent=2)
    summary = recon.summarize_load_lifecycle(evidence, tmp_path / "load-lifecycle.json")
    assert json.dumps(evidence, indent=2) == original
    assert "private-full-tree" not in json.dumps(summary)
    assert summary["scanLimited"] is True
    assert summary["observedUntilMs"] == 15000
    assert summary["hasTransientOverlay"] is True
    assert summary["status"] == "captured"
    assert "pass" not in summary and "complete" not in summary
    overlay = summary["overlays"][0]
    assert "markup" not in overlay
    assert overlay["markupLength"] == len(evidence["overlays"][0]["markup"])
    assert overlay["rawOverlayIndex"] == 0
    for key in ("selector", "firstSeenMs", "lastSeenMs", "exitMs", "initialStyle", "bbox",
                "markupTruncated", "markupSampleMs", "markupSamples", "markupDirty"):
        assert overlay[key] == evidence["overlays"][0][key]
    assert len(json.dumps(summary).encode()) < len(original.encode()) / 20


def test_summary_bounds_and_labels_large_selectors_and_overlay_lists(tmp_path: Path) -> None:
    evidence = evidence_fixture()
    evidence["overlays"][0]["selector"] = "#" + "a" * 20000
    evidence["overlays"][0]["initialStyle"]["transform"] = "matrix" * 20000
    evidence["overlays"] *= 100
    summary = recon.summarize_load_lifecycle(evidence, tmp_path / "raw.json")
    assert summary["overlayCount"] == 100
    assert summary["overlaysTruncated"] is True
    assert len(summary["overlays"]) == recon.LOAD_SUMMARY_MAX_OVERLAYS
    for index, row in enumerate(summary["overlays"]):
        assert row["rawOverlayIndex"] == index
        assert len(row["selector"]) == recon.LOAD_SUMMARY_MAX_STRING
        assert row["truncatedFields"] == ["selector"]
        assert row["initialStyle"]["truncatedFields"] == ["transform"]
    assert len(json.dumps(summary).encode()) < 50000
    assert len(evidence["overlays"]) == 100
    assert len(evidence["overlays"][0]["selector"]) == 20001


def test_summary_preserves_bounded_identity_and_marks_oversized_signature(tmp_path: Path) -> None:
    evidence = evidence_fixture()
    identity = {"schemaVersion": 1, "tag": "div", "id": "", "classes": [],
                "attributes": {}, "childTags": ["span"], "truncated": False}
    evidence["overlays"][0]["identity"] = identity
    summary = recon.summarize_load_lifecycle(evidence, tmp_path / "raw.json")
    assert summary["overlays"][0]["identity"] == identity
    evidence["overlays"][0]["identity"] = {**identity, "classes": ["x" * 9000]}
    summary = recon.summarize_load_lifecycle(evidence, tmp_path / "raw.json")
    assert summary["overlays"][0]["identity"] == {"schemaVersion": 1, "truncated": True}


def test_missing_or_malformed_detail_is_explicit_not_absence(tmp_path: Path) -> None:
    evidence: dict[str, Any] = {
        "schemaVersion": 1, "hasTransientOverlay": False,
        "overlays": [None, {"selector": ".unknown", "exitMs": None, "markup": {}, "bbox": []}],
    }
    summary = recon.summarize_load_lifecycle(evidence, tmp_path / "raw.json")
    assert summary["missingFields"] == ["observedUntilMs", "scanLimited"]
    assert summary["overlays"][0] == {"rawOverlayIndex": 0, "invalidEntry": True}
    assert summary["overlays"][1]["exitMs"] is None
    assert summary["overlays"][1]["markupLength"] is None
    assert summary["overlays"][1]["invalidFields"] == ["markup", "bbox"]


@pytest.mark.parametrize("evidence", [None, {}, {"schemaVersion": 1, "overlays": []},
    {"schemaVersion": 2, "hasTransientOverlay": False, "overlays": []},
    {"schemaVersion": 1, "hasTransientOverlay": "unknown", "overlays": []},
    {"schemaVersion": 1, "hasTransientOverlay": False, "overlays": {}}])
def test_invalid_probe_contract_still_rejected(evidence: Any, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="invalid evidence"):
        recon.summarize_load_lifecycle(evidence, tmp_path / "raw.json")


class EvidenceBrowser:
    """Minimal no-browser recon fixture; probe failure stays observable."""

    def __init__(self, evidence: Any) -> None:
        self.evidence = evidence

    def open(self, url: str, **kwargs: Any) -> None:
        pass

    def set_viewport(self, width: int, height: int) -> None:
        pass

    def eval_json(self, script: str) -> Any:
        if "__uiCloneLoadLifecycle" in script:
            if isinstance(self.evidence, Exception):
                raise self.evidence
            return self.evidence
        if "surfaceMap" in script:
            return {"surfaces": [], "routingSummary": {}}
        if "motionSummary" in script:
            return {"summary": {}}
        return {}

    def close(self) -> None:
        pass


def run_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, evidence: Any) -> dict[str, Any]:
    monkeypatch.setattr(recon, "build_bundle", lambda dest: dest.write_text("// fixture"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 0)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"distinct": 1})
    monkeypatch.setattr(recon, "settle_scroll", lambda *args: None)
    monkeypatch.setattr(recon, "detect_clipped_content", lambda *args: [])
    return recon.run_recon("https://example.com", "summary", "summary-fixture",
                           ref_root=tmp_path, widths=[], timeout_ms=5000,
                           browser_factory=lambda *args, **kwargs: EvidenceBrowser(evidence))


def test_recon_writes_identical_raw_and_adds_summary_link(tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    evidence = evidence_fixture()
    original_bytes = json.dumps(evidence, indent=2).encode("utf-8")
    manifest = run_fixture(tmp_path, monkeypatch, evidence)
    assert Path(manifest["artifacts"]["loadLifecycle"]).read_bytes() == original_bytes
    summary_path = Path(manifest["artifacts"]["loadLifecycleSummary"])
    summary = json.loads(summary_path.read_text())
    assert summary["rawArtifact"] == manifest["artifacts"]["loadLifecycle"]
    assert manifest["loadLifecycle"] == {"hasTransientOverlay": True, "overlayCount": 1}
    assert next(row for row in manifest["steps"] if row["step"] == "load-lifecycle")["ok"] is True
    motion = json.loads((tmp_path / "summary" / "motion.json").read_text())
    assert motion["loadLifecycle"]["status"] == "captured"


def test_self_stopped_lifecycle_is_partial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    evidence = evidence_fixture()
    evidence.update({"selfStopped": True, "stoppedAtMs": 15000, "hasTransientOverlay": False})
    evidence["overlays"][0]["exitMs"] = None
    manifest = run_fixture(tmp_path, monkeypatch, evidence)
    summary = json.loads((tmp_path / "summary" / "load-lifecycle-summary.json").read_text())
    motion = json.loads((tmp_path / "summary" / "motion.json").read_text())
    assert summary["status"] == "partial" and summary["selfStopped"] is True
    assert manifest["loadLifecycle"]["status"] == "partial"
    assert motion["loadLifecycle"]["status"] == "partial"
    assert motion["loadLifecycle"]["selfStopped"] is True


@pytest.mark.parametrize("evidence", [RuntimeError("preload unavailable"), {}, None])
def test_recon_failure_remains_unknown_without_summary(tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch, evidence: Any) -> None:
    manifest = run_fixture(tmp_path, monkeypatch, evidence)
    assert manifest["captureStatus"] != "ok"
    assert "loadLifecycle" not in manifest
    assert "loadLifecycleSummary" not in manifest["artifacts"]
    assert not (tmp_path / "summary" / "load-lifecycle-summary.json").exists()
    assert next(row for row in manifest["steps"] if row["step"] == "load-lifecycle")["ok"] is False
    motion = json.loads((tmp_path / "summary" / "motion.json").read_text())
    assert motion["loadLifecycle"]["status"] == "unknown"
