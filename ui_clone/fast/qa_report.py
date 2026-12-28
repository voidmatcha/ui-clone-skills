"""ui_clone.fast.qa_report — Fast QA: turn measured rows into the JSON report and its Markdown.

Nothing here talks to a browser.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ui_clone import build_stamp
from ui_clone.fast import (
    checker_limits,
    fidelity,
    frame_uniformity,
    gpu_track,
    machine,
    motion_inventory,
    motion_receipts,
)
from ui_clone.fast.checker_limits import (
    failed_reference_calibration as failed_reference_calibration,
)
from ui_clone.fast.qa_browser import DEFAULT_VIEWPORT_HEIGHT
from ui_clone.fast.qa_calibration import ENVELOPE_ENV

# --------------------------------------------------------------------------
# report assembly
# --------------------------------------------------------------------------


def slice_measurement_status(row: dict[str, Any]) -> str:
    """Keep reference instability and noise-bound rows distinct from an
    implementation mismatch; neither is a pass."""
    if row.get("status") == "unmeasurable" or failed_reference_calibration(row) is not None:
        return "unmeasurable"
    return "noise-bound" if row.get("status") == "noise-bound" else "measured"


def check_label(check: dict[str, Any]) -> str:
    """UNMEASURABLE for a check that could not be measured; FAIL only for a measured failure."""
    return "UNMEASURABLE" if check.get("status") == "unmeasurable" else "FAIL"


def uniform_frame_text(row: dict[str, Any]) -> str:
    """Receipt summary for a row whose reference or clone frame was one flat colour."""
    receipt = row.get("frameUniformity")
    if not isinstance(receipt, dict):
        return ""
    flat = receipt.get("impl") if receipt.get("reason") == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM \
        else receipt.get("ref")
    flat = flat if isinstance(flat, dict) else {}
    attempts = receipt.get("attempts") or []
    return (
        f" (width={receipt.get('width')} offset={receipt.get('offset')} stddev={flat.get('stddev')} "
        f"dominant={flat.get('dominantValue')} attempts={len(attempts)} path={flat.get('path')}; not a pass)"
    )


def noise_bound_calibration_text(row: dict[str, Any]) -> str:
    """Describe the independent-reload calibration that bounded a noise-bound row.

    The receipt lives on the layer that was graded (rendered rows carry it under
    ``rendered``; DOM-layer rows carry it on the row) and stores the sample
    summary as ``samples.{count,requested,items}``; the worst-sample path is the
    row-level ``path`` for the DOM layer and the lowest-SSIM item for rendered.
    """
    rendered = row.get("rendered") or {}
    candidates = ([rendered, row] if rendered.get("status") == "noise-bound" else [row, rendered])
    receipt: dict[str, Any] = next(
        (item["independentCalibration"] for item in candidates
         if isinstance(item.get("independentCalibration"), dict)), {})
    samples = receipt.get("samples") or {}
    items = samples.get("items") or []
    path = receipt.get("path")
    ssim = receipt.get("worstSsim", receipt.get("ssim"))
    if path is None and items:
        path = min(items, key=lambda item: item.get("ssim", 1.0)).get("path")
    parts = [f"source={receipt.get('source')}", f"samples={samples.get('count')}/{samples.get('requested')}"]
    if ssim is not None:
        parts.append(f"worst ssim={ssim}")
    if receipt.get("worstPaletteDistance") is not None:
        parts.append(f"worst palette distance={receipt['worstPaletteDistance']}")
    parts.append(f"path={path}")
    return "calibration " + " ".join(parts)


def section_quick_results(
    sections: list[dict[str, Any]], slices: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Attribute viewport-slice metrics to the 1440px recon sections they overlap.

    This is intentionally a cheap first diagnostic, not a new crop pipeline:
    one captured slice can contribute to adjacent sections, and the report
    points to the existing ref/impl/diff evidence for the worst overlap.
    """
    results: list[dict[str, Any]] = []
    for index, section in enumerate(sections):
        top = section.get("top")
        height = section.get("height")
        if not isinstance(top, int | float) or not isinstance(height, int | float) or height <= 0:
            continue
        bottom = float(top) + float(height)
        overlapping = [
            row
            for row in slices
            if isinstance(row.get("offset"), int | float)
            and float(row["offset"]) < bottom
            and float(row["offset"]) + DEFAULT_VIEWPORT_HEIGHT > float(top)
        ]
        if not overlapping:
            results.append({
                "index": section.get("index", index),
                "slug": section.get("slug") or f"section-{index}",
                "selector": section.get("selector"),
                "top": top,
                "height": height,
                "sliceCount": 0,
                "coverage": "none",
                "pass": False,
                "status": "unmeasurable",
                "unmeasurableOffsets": [],
                "worstDiffFraction": None,
                "worstSsim": None,
                "worstOffset": None,
                "diffPath": None,
            })
            continue
        covered = sum(
            max(0.0, min(bottom, float(row["offset"]) + DEFAULT_VIEWPORT_HEIGHT) - max(float(top), float(row["offset"])))
            for row in overlapping
        )
        coverage = "full" if covered >= float(height) - 1 else "partial"
        unmeasurable = [row for row in overlapping if slice_measurement_status(row) == "unmeasurable"]
        measured = [
            row for row in overlapping
            if slice_measurement_status(row) == "measured"
            and isinstance(row.get("diffFraction"), int | float)
        ]
        worst = max(measured, key=lambda row: float(row.get("diffFraction") or 0.0)) if measured else overlapping[0]
        noise_bound = [row for row in overlapping if slice_measurement_status(row) == "noise-bound"]
        measurable_failure = any(row.get("pass") is False for row in measured)
        status = (
            "fail" if measurable_failure
            else "unmeasurable" if unmeasurable or coverage == "partial"
            else "noise-bound" if noise_bound
            else "pass"
        )
        results.append(
            {
                "index": section.get("index", index),
                "slug": section.get("slug") or f"section-{index}",
                "selector": section.get("selector"),
                "top": top,
                "height": height,
                "sliceCount": len(overlapping),
                "coverage": coverage,
                "pass": coverage == "full" and all(bool(row.get("pass")) for row in overlapping),
                "status": status,
                "unmeasurableOffsets": [row.get("offset") for row in unmeasurable],
                "noiseBoundOffsets": [row.get("offset") for row in noise_bound],
                "worstDiffFraction": worst.get("diffFraction"),
                "worstSsim": min(
                    (float(row["ssim"]) for row in measured if isinstance(row.get("ssim"), int | float)),
                    default=None,
                ),
                "worstOffset": worst.get("offset"),
                "diffPath": worst.get("diffPath"),
            }
        )
    return results


def worst_slices(width_reports: dict[str, dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for width_key, report in width_reports.items():
        for row in report.get("slices", []):
            if row.get("diffFraction") is None or slice_measurement_status(row) != "measured":
                continue
            rows.append({**row, "width": report.get("width", width_key)})
    rows.sort(key=lambda r: r.get("diffFraction", 0.0), reverse=True)
    return rows[:limit]


def opaque_frame_summary(recon: dict[str, Any] | None) -> dict[str, Any]:
    """Gate recorded frame obligations, not the presence of an iframe or GPU.

    Discovery provenance is not classification or verification evidence. Those
    receipts are explicit nonempty strings (or lists of strings) on each row.
    Older/no-recon runs retain their existing scope, labeled not-recorded.
    """
    if not recon or not any(key in recon for key in ("opaqueFrameInspections", "opaqueFrameInspectionStatus")):
        return {"pass": True, "status": "not-recorded", "frames": [],
                "reason": "no opaque-frame inspection inventory recorded; frame coverage is not certified"}

    def has_evidence(value: Any) -> bool:
        if isinstance(value, str):
            return bool(value.strip())
        return isinstance(value, list) and bool(value) and all(isinstance(item, str) and item.strip() for item in value)

    frames = recon.get("opaqueFrameInspections")
    status = recon.get("opaqueFrameInspectionStatus")
    if not isinstance(frames, list) or status not in ("unresolved", "not-required", "verified"):
        return {"pass": False, "status": "incomplete", "frames": [],
                "reason": "opaque-frame inventory is unknown or malformed; repeat inspection"}
    if not frames and status != "not-required":
        return {"pass": False, "status": "incomplete", "frames": [],
                "reason": "opaque-frame obligations have no inspection rows"}
    results: list[dict[str, Any]] = []
    for frame in frames:
        row = frame if isinstance(frame, dict) else {}
        verdict = "incomplete"
        reason = "content versus auxiliary classification is unresolved"
        classification = row.get("classification")
        if not isinstance(row.get("selector"), str) or not row["selector"].strip():
            reason = "frame inspection row has no selector"
        elif classification in ("content", "auxiliary"):
            if not has_evidence(row.get("classificationEvidence")):
                reason = "frame classification has no supporting evidence"
            elif classification == "auxiliary":
                verdict, reason = "skip", "evidence-backed auxiliary frame; no automatic GPU obligation"
            elif row.get("evidenceStatus") != "verified" or not has_evidence(row.get("verificationEvidence")):
                reason = "content frame has no verified rendering/behavior receipt"
            else:
                verdict, reason = "pass", "content frame verification evidence recorded"
        results.append({**row, "verdict": verdict, "reason": reason})
    passed = all(row["verdict"] in ("pass", "skip") for row in results)
    return {"pass": passed, "status": "resolved" if passed else "incomplete", "frames": results}


def apply_completion_scope(report: dict[str, Any]) -> None:
    """Record the tier in ``scope`` and veto acceptance for unexplained noise-bound or stochastic rows.

    Only a receipted PASS_WITH_CHECKER_LIMITS keeps a final sweep eligible past
    such rows; the tier is a label for eligibility, never a pass.
    """
    scope = report["scope"]
    scope["completionTier"] = report["completion"]["tier"]
    # Eligibility is a Fast QA property; motion coverage gates the combined tier (default_done re-derives both).
    limited = report["completion"].get("fastQaTier", report["completion"]["tier"]) == checker_limits.TIER_LIMITS
    if report["noiseBound"]["rows"]:
        scope["acceptanceEligible"] = scope["acceptanceEligible"] and limited
        scope["noiseBoundRows"] = report["noiseBound"]["rows"]
    if report["stochastic"]["widths"]:
        # Envelope verdicts are aggregate range evidence: never acceptance.
        scope["acceptanceEligible"] = scope["acceptanceEligible"] and limited
        scope["stochasticWidths"] = report["stochastic"]["widths"]


def refresh_completion(
    report: dict[str, Any], ref_dir: Path, impl_root: Path | None = None, graded_by: dict[str, Any] | None = None,
) -> None:
    """Set the report's completion block, verdict and scope tier from its rows and the motion results now on disk.

    Fast QA usually finishes before the motion checks, so the block written with the report can describe
    older motion files; this is the one place that block (and ``python -m ui_clone.fast completion``) is derived.
    ``graded_by`` is the stamp of the code doing the grading (a QA run passes its own); default is the code on disk now.
    """
    completion = motion_receipts.final_completion(report, ref_dir, impl_root)
    if (report.get("scope") or {}).get("diagnosticOnly") is True:
        completion = {
            **completion, "tier": checker_limits.TIER_INCOMPLETE,
            "incompleteReasons": [*(completion.get("incompleteReasons") or []),
                                  "URL-only diagnostic lacks implementation source binding"],
        }
    # gradedBy: the code that derived this tier now; report["checker"] (the capture stamp) is left alone.
    report["completion"] = {**completion, "gradedBy": graded_by or build_stamp.checker_stamp()}
    noise = report.get("noiseBound")
    base = "PASS" if report.get("pass") else "NOISE-BOUND" if isinstance(noise, dict) and noise.get("onlyNoiseBound") else "FAIL"
    # pass stays False under the limit tier: nothing here is a complete pass
    report["verdict"] = (
        checker_limits.TIER_LIMITS if completion["tier"] == checker_limits.TIER_LIMITS
        else checker_limits.TIER_INCOMPLETE if completion["tier"] == checker_limits.TIER_INCOMPLETE and base == "PASS"
        else base
    )
    if isinstance(report.get("scope"), dict):
        report["scope"]["completionTier"] = completion["tier"]


def completion_lines(completion: Any) -> list[str]:
    """Markdown for the completion tier; a limited tier always lists what it did not measure."""
    if not isinstance(completion, dict) or not completion.get("tier"):
        return []
    tier = completion["tier"]
    lines = [f"completion: {tier}" + (" (not a complete pass)" if tier == checker_limits.TIER_LIMITS else "")]
    if completion.get("coverageText"):
        lines.append(f"  - covers: {completion['coverageText']}")
    for limit in completion.get("checkerLimits") or []:
        lines.append(f"  - checker limit {limit.get('row')}: {limit.get('reason')}")
    if tier == checker_limits.TIER_LIMITS:
        lines.extend(f"  - not measured: {item}" for item in completion.get("notMeasured") or [])
    elif tier == checker_limits.TIER_INCOMPLETE:
        lines.extend(f"  - incomplete: {item}" for item in (completion.get("incompleteReasons") or [])[:8])
    return lines


def build_markdown(report: dict[str, Any]) -> str:
    lines = [f"# fast QA — {report.get('component')}", ""]
    lines.append(f"ref: {report.get('refUrl')}")
    lines.append(f"impl: {report.get('implUrl')}")
    lines.append(f"overall: {report.get('verdict') or ('PASS' if report.get('pass') else 'FAIL')}")
    lines.extend(build_stamp.checker_lines(report))
    lines.extend(completion_lines(report.get("completion")))
    lines.append(motion_inventory.disclosure(report))
    if isinstance(report.get("experience"), dict):
        from ui_clone.fast import experience

        lines.extend(experience.lines(report["experience"]))
    machine_line = machine.markdown_line(report.get("machine"))
    if machine_line:
        lines.append(machine_line)
    rows = [row for row in (report.get("widths") or {}).values() if isinstance(row, dict)]
    schemes = {str(row["colorScheme"]) for row in rows if row.get("colorScheme")}
    if schemes:
        lines.append(f"browser colour scheme (follows this machine unless pinned): {', '.join(sorted(schemes))}")
    noise = report.get("noiseBound") or {}
    if report.get("widenedSlices"):
        lines.append(f"{report['widenedSlices']} slices passed under widened thresholds")
    if noise.get("rows"):
        lines.append(
            f"noise-bound: {noise['rows']} slice row(s) at widths {noise.get('widths')} are not distinguishable "
            "from independent-reload reference noise. They are NOT a pass and NOT proof of a defect: "
            "the checker, not the implementation, is the limit. They do not support acceptance."
        )
    stoch = report.get("stochastic") or {}
    if stoch.get("widths"):
        statuses = {k: v for k, v in stoch.items() if k.startswith("envelope-") or k == "unmeasurable"}
        lines.append(
            f"stochastic widths {stoch['widths']} (per-load randomness; row failures stay failures, "
            "never a pass, no acceptance). "
            + (f"Envelope {statuses}: consistent is range-consistent, not frame-equal, not a pass; exceeded is "
               "measurably outside reference reload variation." if statuses
               else f"Envelope verdict is off (set {ENVELOPE_ENV}=1; unstable across runs).")
        )
    if stoch.get("widths") and isinstance(stoch.get("sourceCompare"), dict):
        lines.append(source_compare_line(stoch["sourceCompare"]))
    frames = report.get("opaqueFrames")
    if isinstance(frames, dict):
        lines.append(f"opaque frames: {frames.get('status')} — {frames.get('reason', '')}")
        for frame in frames.get("frames", []):
            lines.append(f"  - {frame.get('selector')}: {frame.get('verdict')} — {frame.get('reason', '')}")
    scope = report.get("scope")
    if isinstance(scope, dict):
        eligible = scope.get("acceptanceEligible") is True
        lines.append(
            f"scope: {scope.get('mode', 'unknown')}; acceptanceEligible: {str(eligible).lower()}; "
            f"acceptanceScope: {scope.get('acceptanceScope', 'legacy-responsive')}; "
            f"required widths: {scope.get('requiredWidths', 'legacy six-width')}"
        )
        lines.append(
            "Fast QA covers sampled rendered widths and short GPU liveness; "
            "it does not certify full motion, interaction, or route fidelity."
        )
        if not eligible:
            lines.append("Not accepted: rows below fail or could not be measured." if scope.get("mode") == "final"
                         else "Targeted iteration only — not final acceptance; run the full final QA and applicable motion checks.")
    health = report.get("health")
    if health is not None:
        lines.append(f"health: {'PASS' if health.get('pass') else 'FAIL'}")
        for check in health.get("checks", []):
            if not check.get("pass"):
                lines.append(f"  - {check.get('name')}: {check_label(check)} — {check.get('detail', '')}")
        lines.append("")
    strategy = report.get("domStrategy") or {}
    if strategy.get("strategy") == "captured-markup":
        sources = ", ".join(strategy.get("markup", []))
        injectors = ", ".join(strategy.get("injectedBy", []))
        detail = f" in {sources}" if sources else ""
        if injectors:
            detail += f" with injection in {injectors}"
        lines.append(f"DOM strategy: captured markup{detail}")
    elif strategy.get("strategy") == "unknown" and strategy.get("builtMarkup"):
        lines.append("DOM strategy: unknown — rendered HTML in the build alone cannot establish its source.")
    elif strategy.get("strategy") == "unknown" and strategy.get("injectedBy"):
        lines.append(f"DOM strategy: unknown — {', '.join(strategy['injectedBy'])} sets HTML from a string. "
                     "Create those nodes as elements, or declare captured markup in the file's first comment.")
    elif strategy.get("strategy") == "components":
        lines.append("DOM strategy: components — no page markup is stored or injected. "
                     "Components converted from captured markup are found only when a source comment says so.")
    elif strategy.get("strategy"):
        lines.append(f"DOM strategy: {strategy['strategy']}")
    lines.append("")
    lines.extend(fidelity.markdown(fidelity.summarize(report)))
    if isinstance(report.get("gpuTrack"), dict):
        lines.extend(gpu_track.markdown(report["gpuTrack"]))
        lines.append("")
    for width_key, width_report in report.get("widths", {}).items():
        status = (
            "PASS" if width_report.get("pass")
            else "NOISE-BOUND (not a pass)" if (width_report.get("noiseBound") or {}).get("only")
            else "FAIL"
        )
        lines.append(
            f"## width {width_key} — {status} "
            f"(docHeight ref={width_report.get('docHeightRef'):.0f} "
            f"impl={width_report.get('docHeightImpl'):.0f})"
        )
        quality = width_report.get("referenceQuality")
        if isinstance(quality, dict):
            codes = [f["code"] for f in quality["findings"]]
            lines.append(f"Reference quality (diagnostic): {quality['status']} — " + ", ".join(codes))
        slices = width_report.get("slices", [])
        pairs = [(row.get("rendered") or row).get("rgbComparison") for row in slices]
        if any(pairs):
            exact = sum(1 for pair in pairs if pair and pair.get("identical") is True)
            measured = sum(1 for pair in pairs if pair and pair.get("status") == "compared")
            lines.append(f"RGB-identical capture pairs: {exact}/{len(slices)} "
                         f"({measured} same-size comparisons, before masking or resizing)")
        envelope = width_report.get("envelope")
        if isinstance(envelope, dict):
            quant = envelope.get("quantiles") or {}
            lines.append(
                f"stochastic envelope: {envelope.get('status')} (range-consistent, not frame-equal, not a pass); "
                f"active slices={envelope.get('activeSlices')} reloads={envelope.get('reloads')} "
                f"cloneReloads={envelope.get('cloneReloads')} wall={envelope.get('envelopeWallSeconds')}s "
                + " ".join(f"{k} clone={v['clone']} expected={v['expected']} limit={v['limit']}" for k, v in quant.items())
                + f" exceedWorstReload={envelope.get('exceedWorstReload')}"
            )
        reloads = width_report.get("independentReloads") or {}
        if reloads.get("reloads"):
            lines.append(
                f"independent reloads: {reloads['reloads']} of {reloads.get('requested')} requested "
                f"for {reloads.get('rows')} eligible row(s)"
            )
        if width_report.get("scrollIssue"):
            lines.append(f"  - scroll: UNMEASURABLE — {width_report['scrollIssue']}")
            extra = width_report.get("reachableDiagnostics") or {}
            if extra.get("rows"):
                samples = [r["actualOffsets"]["ref"] for r in extra["rows"] if r.get("status") == "sampled"]
                lines.append(f"  - reachableDiagnostics (diagnostic only): {len(samples)}/{len(extra['rows'])} "
                             f"aligned positions at {samples}. Official coverage unchanged.")
                below = [r["captureOffset"] for r in extra["rows"]
                         if r.get("status") == "sampled" and not (r.get("comparison") or {}).get("pass")]
                if below:
                    lines.append(f"    - below the QA limits at {below} (diagnostic only)")
                if extra.get("notSampled"):
                    lines.append(f"    - not looked at: {extra['notSampled']}")
            coverage = width_report.get("scrollCoverage")
            if isinstance(coverage, dict):
                lines.append(
                    f"  - scroll coverage: driver={coverage.get('driverHeight')} "
                    f"content extent={coverage.get('observedContentExtent')} "
                    f"offsets={coverage.get('measuredOffsets')} "
                    f"uncovered={coverage.get('uncoveredSelectors')}"
                )
        for check in width_report.get("checks", []):
            if check.get("phaseReview"):
                lines.append(f"  - text changes (diagnostic only) — {check['phaseReview']}. "
                             "Inspect phaseDiagnosis.sequence in the runtime text artifact.")
            if not check.get("pass"):
                lines.append(f"  - check {check.get('name')}: {check_label(check)} — {check.get('detail', '')}")
                if check.get("phaseClassification"):
                    lines.append(f"    - text window: {check['phaseClassification']} (diagnostic only). "
                                 "Inspect phaseDiagnosis in the runtime text artifact.")
        for section in width_report.get("sections", []):
            if section.get("status") not in ("pass", "skip"):
                lines.append(f"  - section {section.get('slug')}: {section.get('status')} — {section.get('reason', '')}")
        for section in width_report.get("sectionQuick", []):
            if not section.get("pass"):
                unstable_offsets = section.get("unmeasurableOffsets") or []
                label = (
                    "UNMEASURABLE — no overlapping slice" if section.get("coverage") == "none"
                    else "UNMEASURABLE — partial section coverage" if section.get("coverage") == "partial"
                    else "UNMEASURABLE — reference unstable" if section.get("status") == "unmeasurable"
                    else "NOISE-BOUND (not a pass)" if section.get("status") == "noise-bound"
                    else "FAIL"
                )
                lines.append(
                    f"  - section-quick {section.get('slug')}: {label} — "
                    f"coverage={section.get('coverage')} "
                    f"worst offset={section.get('worstOffset')} "
                    f"diff={section.get('worstDiffFraction')} ssim={section.get('worstSsim')}"
                    + (f"; unstable offsets={unstable_offsets}" if unstable_offsets else "")
                )
        for row in width_report.get("slices", []):
            if row.get("scrollTakenOver"):
                lines.append(f"  - slice offset={row.get('offset')}: compared at {row['scrollTakenOver']['reference']:g}, where both pages moved the scroll on their own")
            if slice_measurement_status(row) == "unmeasurable":
                calibration = failed_reference_calibration(row) or {}
                if row.get("status") == "unmeasurable":
                    lines.append(
                        f"  - slice offset={row.get('offset')}: UNMEASURABLE — {row.get('reason')}"
                        f"{uniform_frame_text(row)}"
                    )
                    visible = row.get("visibleCompositeDiagnostic")
                    if isinstance(visible, dict):
                        detail = visible.get("reason") or (
                            f"SSIM {visible.get('ssim')}, reference repeat {visible.get('referenceRepeatSsim')}"
                        )
                        lines.append(f"    - Visible composite before hiding canvases (diagnostic only): {detail}")
                else:
                    lines.append(
                        f"  - slice offset={row.get('offset')}: UNMEASURABLE — reference unstable "
                        f"(self-calibration diff={calibration.get('diffFraction')} "
                        f"ssim={calibration.get('ssim')} path={calibration.get('path')}); when the page picks content at random, "
                        "`held --same-random` compares both pages with the same choice"
                    )
            elif slice_measurement_status(row) == "noise-bound":
                lines.append(
                    f"  - slice offset={row.get('offset')}: NOISE-BOUND — {row.get('noiseBoundReason')} "
                    f"({noise_bound_calibration_text(row)})"
                )
            elif (row.get("frameUniformity") or {}).get("reason") == frame_uniformity.REASON_IMPLEMENTATION_UNIFORM:
                lines.append(
                    f"  - slice offset={row.get('offset')}: FAIL — {frame_uniformity.REASON_IMPLEMENTATION_UNIFORM}"
                    f"{uniform_frame_text(row)}"
                )
            elif not row.get("pass") and (row.get("mediaPhase") or {}).get("status") == "visible-video-phase-unverified":
                sync = row.get("videoPhaseSync") or {}
                cause = sync.get("scriptedReelsNotPaired") or sync.get("scriptedReelsNotHeld")
                lines.append(
                    f"  - slice offset={row.get('offset')}: FAIL — visible video phase unverified"
                    f"{f' ({cause})' if cause else ''}; "
                    "raw pixel metrics remain failures, and a synchronized static-media comparison "
                    "is separate from playback/visibility verification"
                )
            held = row.get("heldRecheck")
            if held and held.get("matches"):
                numbers = " and the same random numbers" if held.get("sameRandom") else ""
                lines.append(f"  - slice offset={row.get('offset')}: diagnosis only, the pages match at one moment of a held clock{numbers}. "
                             "The verdict stays. Compare the order, speed and start of what changes by itself, as with `UI_CLONE_AUTOPLAY_PLAN`")
            elif held:
                problems = "; ".join(held.get("problems") or [])
                lines.append(f"  - slice offset={row.get('offset')}: diagnosis only, on a held clock {held.get('cause')}: {held.get('explanation')}"
                             + (f" ({problems})" if problems else ""))
            image_phase = row.get("imagePhase") or {}
            rendered_image_phase = (row.get("rendered") or {}).get("imagePhase") or {}
            if not row.get("pass") and slice_measurement_status(row) != "unmeasurable":
                for layer, phase in (("slice", image_phase), ("rendered", rendered_image_phase)):
                    if phase.get("status") == "attribution-unverified":
                        lines.append(
                            f"  - {layer} offset={row.get('offset')}: FAIL — image attribution unverified; "
                            f"{phase.get('reason')}; raw pixel metrics remain failures"
                        )
        lines.append("")
    if report.get("gpu"):
        lines.append("## GPU surfaces")
        for gpu in report["gpu"]:
            lines.append(f"  - {gpu.get('selector')}: {gpu.get('verdict')} — {gpu.get('reason', '')}")
            sequence = gpu.get("sequenceDiagnostics") or {}
            if sequence.get("status") == "unavailable":
                lines.append(f"    - sequenceDiagnostics unavailable: {sequence.get('reason')}. Check the retained crops.")
            elif sequence.get("status") == "observed":
                lines.append(f"    - sequenceDiagnostics (unaligned): peak RGB error {sequence['worstFrameError']} "
                             f"at frame index {sequence['worstFrameIndex']}, signed change cosine "
                             f"{sequence['signedChangeCosine']}. Diagnostic only.")
        lines.append("")
    worst = report.get("worstSlices") or []
    if any(not row.get("pass") for width_report in (report.get("widths") or {}).values() for row in width_report.get("slices", [])):
        lines += ["To tell a clone defect from a film, strip or frame rate that was not equal, run", "",
                  f"    python -m ui_clone.fast held {report.get('refUrl')} {report.get('implUrl')} --from fast-qa.json --out <new-dir>", "",
                  "It changes no score or verdict.", ""]
        if any(int(width_report.get("referenceImageSets") or 0) > 1 for width_report in (report.get("widths") or {}).values()):
            lines += ["The reference showed other images on another load, so a slice can fail on a random choice. Add `--same-random`.", ""]
    if worst:
        lines.append("## worst slices")
        for row in worst[:5]:
            lines.append(
                f"  - width={row.get('width')} offset={row.get('offset')} "
                f"diff={row.get('diffFraction')} ssim={row.get('ssim')} "
                f"ref={row.get('refPath')} impl={row.get('implPath')} diff={row.get('diffPath')}"
            )
    return "\n".join(lines) + "\n"


def source_compare_line(compare: dict[str, Any]) -> str:
    """One-line source-range evidence summary (never a pass, never an exit-code input)."""
    counts = compare.get("counts") or {}
    ref_only = [f"{r.get('file')}:{r.get('line')} {r.get('interval')}" for r in compare.get("refOnly", [])[:5]]
    return (
        f"stochastic source ranges: {compare.get('status')} (deterministic source evidence, not a pass); "
        f"ref primitives {counts.get('refTotal')} ({counts.get('refParseable')} parseable), clone "
        f"{counts.get('implTotal')} ({counts.get('implParseable')} parseable), coverage {compare.get('coverage')}"
        + (f"; reference-only: {'; '.join(ref_only)}" if ref_only else "")
        + (f" [{compare['reason']}]" if compare.get("reason") else "")
    )


def stochastic_summary(width_reports: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Widths classified stochastic and their envelope status (when enabled); never a pass."""
    by_status: dict[str, list[int]] = {}
    classified: set[int] = set()
    source_compare: dict[str, Any] | None = None
    for key, report in width_reports.items():
        envelope = report.get("envelope")
        detection = report.get("stochastic")
        if source_compare is None and isinstance(detection, dict) and isinstance(detection.get("sourceCompare"), dict):
            source_compare = detection["sourceCompare"]
        number = int(report.get("width", key))
        if isinstance(envelope, dict) and envelope.get("status"):
            by_status.setdefault(str(envelope["status"]), []).append(number)
            classified.add(number)
        if isinstance(detection, dict) and detection.get("stochastic"):
            classified.add(number)
    summary: dict[str, Any] = {"widths": sorted(classified), **{status: sorted(ws) for status, ws in by_status.items()},
                               "note": "range-consistent, not frame-equal, not a pass"}
    if source_compare is not None:
        summary["sourceCompare"] = source_compare  # same for every width: one source tree per run
    return summary


def build_report(
    component: str,
    ref_url: str,
    impl_url: str,
    width_reports: dict[str, dict[str, Any]],
    gpu_results: list[dict[str, Any]],
    health: dict[str, Any] | None = None,
    recon: dict[str, Any] | None = None,
    ref_dir: Path | None = None,
) -> dict[str, Any]:
    opaque_frames = opaque_frame_summary(recon)
    overall_pass = (
        all(r.get("pass") for r in width_reports.values())
        and all(g.get("verdict") in ("pass", "skip") for g in gpu_results)
        and (health is None or bool(health.get("pass")))
        and opaque_frames["pass"]
    )
    noise_widths = [
        int(r.get("width", key)) for key, r in width_reports.items()
        if isinstance(r.get("noiseBound"), dict) and r["noiseBound"].get("count")
    ]
    noise_rows = sum(int(r["noiseBound"]["count"]) for r in width_reports.values()
                     if isinstance(r.get("noiseBound"), dict))
    widened_rows = sum(1 for width in width_reports.values() for row in width.get("slices", [])
                       if row.get("pass") is True and row.get("widened") is True)
    only_noise = bool(noise_rows) and not overall_pass and all(
        r.get("pass") or (isinstance(r.get("noiseBound"), dict) and r["noiseBound"].get("only"))
        for r in width_reports.values()
    ) and all(g.get("verdict") in ("pass", "skip") for g in gpu_results) \
        and (health is None or bool(health.get("pass"))) and opaque_frames["pass"]
    report: dict[str, Any] = {
        "verdict": "PASS" if overall_pass else "NOISE-BOUND" if only_noise else "FAIL",
        "completion": {},
        "noiseBound": {"rows": noise_rows, "widths": sorted(noise_widths), "onlyNoiseBound": only_noise},
        "widenedSlices": widened_rows,
        "stochastic": stochastic_summary(width_reports),
        "component": component,
        "refUrl": ref_url,
        "implUrl": impl_url,
        "widths": width_reports,
        "gpu": gpu_results,
        "health": health,
        "opaqueFrames": opaque_frames,
        "pass": overall_pass,
    }
    report["worstSlices"] = worst_slices(width_reports)
    report["gpuTrack"] = gpu_track.build_track(recon, report)
    report["completion"] = checker_limits.with_motion(
        checker_limits.completion_tier(report),
        motion_receipts.motion_coverage(ref_dir) if ref_dir is not None else None,
    )
    if report["completion"]["tier"] == checker_limits.TIER_LIMITS:
        report["verdict"] = checker_limits.TIER_LIMITS
    elif report["completion"]["tier"] == checker_limits.TIER_INCOMPLETE and report["verdict"] == "PASS":
        report["verdict"] = checker_limits.TIER_INCOMPLETE
    if ref_dir is not None:
        report["motionReview"] = motion_inventory.review(ref_dir, report)
    report["fidelity"] = fidelity.summarize(report)
    return report
