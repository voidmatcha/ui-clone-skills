"""Evidence-bound reference reliability hints; never a replacement QA verdict."""

from __future__ import annotations

import math
from typing import Any

_MAX_ROWS = 4096
_MAX_EXAMPLES = 12


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if type(value) in (int, float) and 0 <= value <= 2**53 and math.isfinite(value):
        return float(value)
    return None


def _rows(value: Any) -> list[dict[str, Any]]:
    return [row for row in value[:_MAX_ROWS] if isinstance(row, dict)] if isinstance(value, list) else []


def reference_quality(width_row: dict[str, Any], recon: dict[str, Any] | None = None) -> dict[str, Any]:
    """Summarize observed reference risks without excusing any clone mismatch.

    Historical height collapse is a suspicion, not proof of a loading failure.
    Normalized or same-session captures cannot prove natural revisit stability.
    This function reads only supplied JSON and never resolves artifact paths.
    """
    findings: list[dict[str, Any]] = []

    def add(code: str, severity: str, evidence: dict[str, Any], next_step: str) -> None:
        findings.append({"code": code, "severity": severity, "evidence": evidence, "nextStep": next_step})

    checks, slices, sections = (_rows(width_row.get(key)) for key in ("checks", "slices", "sections"))
    metadata = _object(recon)
    width = width_row.get("width")
    historic = _number(_object(metadata.get("docHeightByWidth")).get(str(width)))
    current = _number(width_row.get("docHeightRef"))
    if historic and current is not None and current < historic * 0.5:
        add("reference-height-collapse", "risk", {"currentHeight": current, "reconHeight": historic,
            "ratio": round(current / historic, 4)},
            "Recheck reference navigation, loader exit, consent and scroll driver at the same width; preserve the failed capture before recapturing. A height drop alone does not identify the cause.")
    missing_sections = [row for row in sections if row.get("refHeight") is None
                        and _number(row.get("implHeight")) is not None]
    if missing_sections:
        add("reference-landmarks-unmeasured", "risk", {"count": len(missing_sections),
            "selectors": [str(row.get("selector", ""))[:400] for row in missing_sections[:_MAX_EXAMPLES]]},
            "Confirm the reference loaded the expected landmarks before attributing missing comparisons to the clone.")
    readiness = _object(width_row.get("introReadiness"))
    if readiness.get("ref") is False:
        add("reference-intro-not-ready", "risk", {"refReady": False},
            "Observe reference loader exit and the intended entry state, then rerun paired QA without changing the recorded verdict.")
    elif _object(metadata.get("loadLifecycle")).get("hasTransientOverlay") is True and readiness.get("ref") is not True:
        add("reference-intro-readiness-unverified", "uncertainty", {"transientOverlayObservedInRecon": True},
            "Record reference intro/overlay exit explicitly; recon overlay presence and settled pixels do not prove current readiness.")
    missing_media: list[Any] = []
    normalized_offsets: list[Any] = []
    self_variation: list[Any] = []
    unresolved_slices: list[dict[str, Any]] = []
    same_session = 0
    for row in slices:
        phase = _object(row.get("videoPhaseSync"))
        if row.get("status") in ("unmeasurable", "error") or phase.get("status") in ("unmeasurable", "error"):
            unresolved_slices.append({"offset": row.get("offset"), "status": row.get("status") or phase.get("status"),
                                      "reason": str(row.get("reason") or phase.get("reason") or "")[:400]})
        ref_media, impl_media = (_object(phase.get(key)) for key in ("refCandidates", "implCandidates"))
        if (ref_media.get("status") == "captured" and ref_media.get("videos") == []
                and _rows(impl_media.get("videos"))):
            missing_media.append(row.get("offset"))
        normalization = _object(_object(row.get("animationNormalization")).get("ref"))
        if ((_number(normalization.get("normalized")) or 0) > 0
                or _object(row.get("mediaPhase")).get("status") == "synced" or phase.get("status") == "synced"):
            normalized_offsets.append(row.get("offset"))
        calibration = _object(row.get("selfCalibration"))
        if calibration.get("source") == "sameSession":
            same_session += 1
        diff, ssim = _number(calibration.get("diffFraction")), _number(calibration.get("ssim"))
        if (diff is not None and diff > 0) or (ssim is not None and ssim < 1):
            self_variation.append(row.get("offset"))
    if missing_media:
        add("reference-media-counterpart-missing", "risk", {"offsets": missing_media[:_MAX_EXAMPLES], "count": len(missing_media)},
            "Verify reference loading and visible media identity at the paired state; do not treat a missing reference video as a successful phase comparison.")
    if normalized_offsets:
        add("normalized-reference-state", "uncertainty", {"offsets": normalized_offsets[:_MAX_EXAMPLES], "count": len(normalized_offsets)},
            "Keep normalized pixel results, and separately compare two natural native visits at the same reached offset with timestamps and matching autoplay/carousel state. Normalization cannot establish natural motion parity.")
    if self_variation:
        add("reference-self-variation-observed", "uncertainty", {"offsets": self_variation[:_MAX_EXAMPLES], "count": len(self_variation)},
            "Inspect reference-to-reference differences and timing before assigning pixel differences to the clone; observed variation never raises acceptance thresholds automatically.")
    if unresolved_slices:
        add("slice-state-unresolved", "uncertainty", {"rows": unresolved_slices[:_MAX_EXAMPLES], "count": len(unresolved_slices)},
            "Establish paired visible media, scroll and phase states for these slices; retain unmeasurable results rather than interpreting missing comparisons as fidelity.")
    if same_session or not slices:
        add("native-reference-repeatability-unverified", "uncertainty", {"sameSessionCalibrations": same_session, "sliceCount": len(slices)},
            "Capture two native visits to the same reached offset with the same route, entry, viewport and timestamps; same-session settled calibration does not cover revisit or autoplay phases.")
    unresolved = [row for row in checks if row.get("status") in ("unmeasurable", "not-measured", "error")]
    if unresolved:
        add("comparison-state-unresolved", "uncertainty", {"checks": [str(row.get("name", ""))[:400] for row in unresolved[:_MAX_EXAMPLES]], "count": len(unresolved)},
            "Resolve reference readiness and counterpart/state alignment for the named checks; retain unmeasurable results and inspect actual clone defects separately.")
    if not current:
        add("reference-height-unavailable", "uncertainty", {}, "Record a finite positive reference document height before interpreting page coverage.")
    for key in ("checks", "slices", "sections"):
        value = width_row.get(key)
        if isinstance(value, list) and len(value) > _MAX_ROWS:
            add("diagnostic-input-truncated", "uncertainty", {"field": key, "limit": _MAX_ROWS}, "Inspect the complete retained evidence; this bounded diagnostic does not cover every row.")
    return {"schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
            "canonicalVerdictUnchanged": True,
            "status": "at-risk" if any(row["severity"] == "risk" for row in findings) else "unverified",
            "findings": findings,
            "limitations": ["Signals identify measurement risks, not a proven reference outage or clone defect.",
                            "No browser, artifact contents or natural revisit state were inspected by this diagnostic.",
                            "Absence of a finding does not establish reference reliability or clone fidelity."]}
