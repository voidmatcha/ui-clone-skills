"""Build a compact, machine-readable repair queue from default-flow QA artifacts.

This does not edit a clone. It removes the manual routing step between a failed
checker and the smallest diagnostic/rerun command, so an implementation agent
can fix one source defect and immediately remeasure only that signal.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

from ui_clone.fast import checker_limits, frame_uniformity, motion_receipts
from ui_clone.fast.checker_limits import failed_reference_calibration
from ui_clone.fast.native_guidance import native_guidance
from ui_clone.fast.qa_page_state import is_geometry_noise_candidate
from ui_clone.fast.qa_report import slice_measurement_status
from ui_clone.fast.recon import validate_component
from ui_clone.fast.text_phase import phase_next_step

REPO_ROOT = Path(__file__).resolve().parents[2]
VISUAL_DEBUG_SCRIPTS = REPO_ROOT / "skills" / "visual-debug" / "scripts"


def _q(value: str | Path) -> str:
    return shlex.quote(str(value))


def _qa_scope_args(qa: dict[str, Any] | None) -> str:
    """Keep repair commands in their report's acceptance contract."""
    if qa is None:
        return " --scope desktop"
    scope = qa.get("scope")
    if not isinstance(scope, dict) or "acceptanceScope" not in scope:
        # Historical reports were produced under the six-width contract.
        return " --scope responsive"
    name = str(scope["acceptanceScope"])
    args = f" --scope {_q(name)}"
    if isinstance(scope.get("entrySelector"), str):
        args += f" --entry-selector {_q(scope['entrySelector'])}"
    if isinstance(scope.get("entryTarget"), str):
        args += f" --entry-target {_q(scope['entryTarget'])}"
    if name == "custom":
        widths = scope.get("requiredRenderedWidths")
        if isinstance(widths, list) and widths and all(type(w) is int and w > 0 for w in widths):
            args += f" --required-widths {_q(','.join(map(str, widths)))}"
        # A malformed custom declaration deliberately fails CLI validation.
    return args


def _scope_motion_rerun(issue: dict[str, Any], qa: dict[str, Any] | None) -> None:
    """Use supported wrapper viewport controls without replacing explicit retries."""
    command = issue.get("rerunCommand")
    if not isinstance(command, str) or not any(script in command for script in (
        "click-state-compare.sh", "hover-state-compare.sh", "video-motion-compare.sh",
    )):
        return
    scope = qa.get("scope") if isinstance(qa, dict) else None
    entry = scope.get("entrySelector") if isinstance(scope, dict) else None
    if ("video-motion-compare.sh" in command and isinstance(entry, str) and entry
            and not re.search(r"(?:^|\s)UI_CLONE_ENTRY_SELECTOR=", command)):
        command = f"UI_CLONE_ENTRY_SELECTOR={_q(entry)} {command}"
        issue["rerunCommand"] = command
    if re.search(r"(?:^|\s)(?:VIEWPORTS|VIEW_W)=", command):
        return
    widths = scope.get("requiredRenderedWidths") if isinstance(scope, dict) else None
    if not isinstance(widths, list) or not widths or not all(type(w) is int and w > 0 for w in widths):
        widths = [1440]
    if "video-motion-compare.sh" in command:
        issue["rerunCommand"] = f"VIEW_W={widths[0]} VIEW_H=900 {command}"
        if len(widths) > 1:
            issue["motionRerunCoverage"] = {
                "widths": [widths[0]], "remainingWidths": widths[1:],
                "limitation": "Video wrapper writes one viewport receipt; retain separate evidence for remaining required layouts before completion.",
            }
            issue["detail"] += (
                f"; this command measures {widths[0]}px only; remaining required motion widths "
                + ",".join(map(str, widths[1:])) + " need separate retained evidence"
            )
    else:
        viewports = ",".join(f"{width}x900" for width in widths)
        issue["rerunCommand"] = f"VIEWPORTS={_q(viewports)} {command}"


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _check_diagnosis(
    name: str, width: str, *, ref_url: str, impl_url: str, session: str, ref_dir: Path
) -> str | None:
    """Smallest visual-debug command that re-measures one failing QA check."""
    sess = _q(f"{session}-diag-{name}-{width}")
    if name == "typography-parity":
        script, args = "typography-parity-check.sh", f"{sess} {_q(ref_url)} {_q(impl_url)} {_q(ref_dir)}"
    elif name == "runtime-image-validity":
        script, args = "runtime-image-validity-check.sh", f"{sess} {_q(impl_url)} {_q(width)}"
    elif name == "runtime-text-sequence":
        if not width.isdecimal() or int(width) <= 0:
            return None
        out = ref_dir / "diagnostics" / width / "text"
        return (f"python -m ui_clone.fast.qa_text --width {width} "
                f"{_q(ref_url)} {_q(impl_url)} {_q(out)}")
    elif name == "keyframes-diff":
        if not width.isdecimal() or int(width) <= 0:
            return None
        out = ref_dir / "diagnostics" / width / "transitions"
        return (f"VIEW_W={width} bash {_q(VISUAL_DEBUG_SCRIPTS / 'keyframes-diff.sh')} "
                f"{sess} {_q(ref_url)} {_q(impl_url)} {_q(out)}")
    elif name == "reveal-trigger":
        script, args = "reveal-trigger-check.sh", f"{sess} {_q(impl_url)} {_q(width)}"
    elif name == "transition-fires":
        script, args = "transition-compare.sh", f"{_q(ref_url)} {_q(impl_url)} {sess}"
    else:
        return None
    return f"bash {_q(VISUAL_DEBUG_SCRIPTS / script)} {args}"


def _hover_diagnostics(entries: list[Any]) -> list[dict[str, Any]]:
    """Keep measured differences separate from input paths that still need review."""
    rows = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("outcome") not in ("unmeasurable", "fail"):
            continue
        side = "implementation" if "implementation" in entry else "reference"
        probe = entry.get(side)
        for key in ("before", "_hover", "preparation", "candidates"):
            probe = probe.get(key) if isinstance(probe, dict) else None
        categories = sorted({item["category"] for item in (probe if isinstance(probe, list) else [])
                             if isinstance(item, dict) and isinstance(item.get("category"), str)})
        if entry["outcome"] == "fail":
            step = "Compare paired endpoints and transition timing in the retained receipts."
        elif {"invisible", "outside-viewport", "hidden", "zero-area"}.intersection(categories):
            step = "Verify the panel, scroll container or slide phase on both pages before declaring a UI_CLONE_HOVER_PLAN route."
        elif "pointer-transparent" in categories:
            step = "Identify the visible control receiving native input and verify its relationship to the subject."
        else:
            step = "Check the hit target before, during and after the pointer move for covers or layout shifts."
        rows.append({"selector": entry.get("selector"), "outcome": entry["outcome"],
                     "reason": entry.get("reason"), "candidateCategories": categories, "nextStep": step})
    return rows


def _failed_width_rows(
    report: dict[str, Any],
    *,
    width: str,
    qa_path: Path,
    ref_url: str,
    impl_url: str,
    session: str,
    ref_root: Path,
    rerun: str,
) -> list[dict[str, Any]]:
    """Route failing page checks and section-height rows of one width report."""
    issues: list[dict[str, Any]] = []
    for check in report.get("checks", []):
        if not isinstance(check, dict) or check.get("pass") is not False:
            continue
        name = str(check.get("name") or "unknown")
        issue: dict[str, Any] = {
            "kind": "check-unmeasurable" if check.get("status") == "unmeasurable" else "check",
            "target": f"{name}@{width}",
            "detail": str(check.get("detail") or f"{name} failed"),
            "evidence": str(qa_path),
            "rerunCommand": rerun,
        }
        if check.get("status") == "unmeasurable":
            issue["measurementStatus"] = "unmeasurable"
            issue["detail"] += "; resolve measurement coverage before attributing an implementation defect"
        command = _check_diagnosis(
            name, width, ref_url=ref_url, impl_url=impl_url, session=session, ref_dir=ref_root
        )
        # A direct URL check would only see the entry screen. The full QA
        # rerun retains the reviewed selector and measures the button again.
        if name == "runtime-text-sequence" and any(
            isinstance(row, dict) and row.get("name") == "entry-button"
            for row in report["checks"]
        ):
            command = None
        if name == "transition-fires" and isinstance(check.get("entries"), list):
            issue["hoverDiagnostics"] = _hover_diagnostics(check["entries"])
        if name == "runtime-text-sequence" and check.get("phaseClassification"):
            issue["phaseClassification"] = check["phaseClassification"]
            issue["diagnosis"] = {
                "evidence": check.get("artifact"), "field": "phaseDiagnosis",
                "nextStep": phase_next_step({"classification": check["phaseClassification"]}),
            }
        if command:
            issue["diagnosisCommand"] = command
        if check.get("status") == "unmeasurable" and check.get("failures"):
            issues.append({
                **issue, "kind": "check", "target": f"{name}-confirmed@{width}",
                "measurementStatus": "measured",
                "detail": "confirmed matched defects remain alongside unresolved comparison coverage",
                "confirmedFailures": check["failures"],
            })
        issues.append(issue)
    for section in report.get("sections", []):
        if not isinstance(section, dict) or section.get("status") in ("pass", "skip"):
            continue
        if section.get("status") == "missing":
            issues.append({
                "kind": "section-unmeasurable",
                "target": f"{section.get('slug') or section.get('selector') or 'section'}@{width}",
                "selector": section.get("selector"),
                "measurementStatus": "unmeasurable",
                "detail": str(section.get("reason") or "section selector unmatched")
                + "; establish section correspondence before attributing missing content; do not strip classes blindly",
                "evidence": str(qa_path),
                "rerunCommand": rerun,
                "diagnosisCommand": (
                    f"VIEW_W={_q(width)} bash {_q(VISUAL_DEBUG_SCRIPTS / 'tree-diff.sh')} "
                    f"{_q(session + '-diag-section-' + width)} {_q(ref_url)} {_q(impl_url)}"
                ),
            })
            continue
        issues.append(
            {
                "kind": "section",
                "target": f"{section.get('slug') or section.get('selector') or 'section'}@{width}",
                "detail": str(section.get("reason") or f"section status {section.get('status')}"),
                "evidence": str(qa_path),
                "rerunCommand": rerun,
                "diagnosisCommand": (
                    f"bash {_q(VISUAL_DEBUG_SCRIPTS / 'section-compare.sh')} {_q(ref_url)} {_q(impl_url)} "
                    f"{_q(session + '-diag-section-' + width)}"
                ),
            }
        )
    return issues


def _gpu_diagnosis(gpu: dict[str, Any], qa_path: Path, index: int) -> dict[str, Any]:
    """Separate a measured GPU symptom from its still-unproven cause."""
    readiness = gpu.get("introReadiness")
    readiness = readiness if isinstance(readiness, dict) else {}
    readiness_known = all(type(readiness.get(side)) is bool for side in ("ref", "impl"))
    ready = readiness_known and all(readiness[side] for side in ("ref", "impl"))
    motion_known = all(type(gpu.get(key)) is bool for key in ("refAnimates", "implAnimates"))
    mismatch = motion_known and gpu["refAnimates"] != gpu["implAnimates"]
    context = gpu.get("samplingContext")
    context = context if isinstance(context, dict) else {}
    visibility = [context[side].get("visibility") if isinstance(context.get(side), dict) else None
                  for side in ("ref", "impl")]
    visibility_status = (
        "hidden" if "hidden" in visibility else
        "visible-at-boundaries" if visibility == ["visible-at-boundaries", "visible-at-boundaries"] else
        "unverified" if context else "not-recorded"
    )
    artifact_dir = gpu.get("artifactDir")
    artifacts = ({
        "artifactDir": artifact_dir,
        "referenceFrames": f"{artifact_dir}/ref",
        "implementationFrames": f"{artifact_dir}/impl",
        "readinessReceipts": [f"{artifact_dir}/settle-{side}/intro-readiness.json" for side in ("ref", "impl")],
    } if isinstance(artifact_dir, str) and artifact_dir else {})
    # Read only the retained row. No browser, new capture, or invented diagnostic CLI.
    inspect = "import json,sys; print(json.dumps(json.load(open(sys.argv[1]))['gpu'][int(sys.argv[2])],indent=2))"
    steps = [
        {
            "id": "inspect-retained-samples", "mode": "offline",
            "action": "Inspect this GPU row, its cropped frame sequences, and both intro-readiness receipts before another capture.",
            "resolve": "Confirm the same intended region and offset were captured; a live GL context alone does not prove rendered motion.",
        },
        {
            "id": "verify-sample-conditions", "mode": "bounded-observation",
            "action": "For this surface only, establish actual readiness on both pages and record document visibility, route, scroll position, and elapsed time since readiness at each sample.",
            "resolve": "Ready-at-start does not establish equal sample age or foreground visibility. Hidden, blocked, or unequal-age samples leave attribution unresolved; retain corrected observations before tuning source.",
        },
        {
            "id": "compare-idle-and-triggered", "mode": "bounded-observation",
            "action": "Compare one short idle window at matched sample ages, then separately apply the same reference-observed pointer, scroll, or click input on both sides and retain before/after frames.",
            "resolve": "The canonical GPU window samples after positioning, without a deliberate interaction. Input-driven liveness cannot replace idle parity; do not invent an input if reference behavior is unknown.",
        },
        {
            "id": "attribute-before-rerun", "mode": "source-review",
            "action": "If valid matched samples still differ, compare source idle scheduling, damping/sleep, visibility guards, and input bindings. If frames contradict the reported motion classification, isolate that checker calculation using the retained frames.",
            "resolve": "A source defect and an invalid or misclassified measurement require different fixes. Neither is established by this row alone; keep the failure unresolved until evidence distinguishes them.",
        },
    ]
    return {
        "diagnosisCommand": f"python -c {_q(inspect)} {_q(qa_path)} {index}",
        "diagnosisSteps": steps,
        "attributionStatus": "unresolved-source-or-measurement",
        "gpuDiagnostic": {
            "symptom": "motion-character-mismatch" if mismatch else "gpu-comparison-failure",
            "captureMode": "idle-after-positioning" if motion_known else "not-established",
            "triggeredComparison": "not-established",
            "readinessStatus": "ready-at-probe" if ready else "blocked" if readiness_known else "unknown",
            "visibilityStatus": visibility_status,
            "sampleAgeSinceReadiness": "not-recorded",
            "ageInterpretation": "samplingContext documentAgeMs and loadEventAgeMs measure document/load age, not elapsed time since observed readiness; boundary visibility does not prove uninterrupted foreground sampling.",
            "observed": {key: gpu[key] for key in (
                "refAnimates", "implAnimates", "implLive", "implLiveRequired", "introReadiness", "captureScrollY",
                "captureRegion", "scrollReachability", "samplingContext", "motionSummaries", "sequenceDiagnostics",
            ) if key in gpu},
            "artifacts": artifacts,
        },
        "rerunAfter": "Resolve sample conditions and attribute the mismatch with a focused diagnostic; after the evidenced fix, run canonical QA with the existing scope and current implementation fingerprint.",
    }


def _failed_fast_qa(
    qa: dict[str, Any],
    *,
    qa_path: Path,
    ref_url: str,
    impl_url: str,
    component: str,
    session: str,
    ref_root: Path,
    impl_root: Path | None,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    health_value = qa.get("health")
    health: dict[str, Any] = health_value if isinstance(health_value, dict) else {}
    for check in health.get("checks", []):
        if isinstance(check, dict) and check.get("pass") is False:
            issues.append(
                {
                    "kind": "health",
                    "target": str(check.get("name") or "unknown"),
                    "detail": str(check.get("detail") or "health check failed"),
                    "evidence": str(qa_path),
                    "rerunCommand": (
                        f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
                        f"{_q(component)} {_q(session + '-repair-health')} --ref-root {_q(ref_root)}"
                        + (f" --impl-root {_q(impl_root)}" if impl_root is not None else "")
                    ),
                }
            )

    widths_value = qa.get("widths")
    widths: dict[str, Any] = widths_value if isinstance(widths_value, dict) else {}
    limit_issues: list[dict[str, Any]] = []  # noise-bound: listed after repairable rows
    width_issues: list[dict[str, Any]] = []
    exceeded_widths: set[str] = set()
    for width, report in widths.items():
        if not isinstance(report, dict):
            continue
        rerun = (
            f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
            f"{_q(component)} {_q(session + '-repair-' + str(width))} "
            f"--ref-root {_q(ref_root)} --widths {_q(str(width))}"
        )
        if impl_root is not None:
            rerun += f" --impl-root {_q(impl_root)}"
        width_rows = _failed_width_rows(
            report, width=str(width), qa_path=qa_path, ref_url=ref_url, impl_url=impl_url,
            session=session, ref_root=ref_root / component, rerun=rerun,
        )
        # A selector miss is unresolved coverage even when pixels pass or are noisy.
        issues.extend(row for row in width_rows if row["kind"] == "section-unmeasurable")
        if report.get("pass") is not False:
            continue
        failed_slices = [
            row
            for row in report.get("slices", [])
            if isinstance(row, dict) and row.get("pass") is False
        ]
        all_unmeasurable = [
            row for row in failed_slices if slice_measurement_status(row) == "unmeasurable"
        ]
        uniform_slices = [
            row for row in all_unmeasurable if row.get("reason") == frame_uniformity.REASON_REFERENCE_UNIFORM
        ]
        all_unmeasurable = [row for row in all_unmeasurable if row not in uniform_slices]
        video_unmeasurable = [row for row in all_unmeasurable if row.get("videoPhaseSync")]
        unstable_slices = [row for row in all_unmeasurable if not row.get("videoPhaseSync")]
        measurable_slices = [
            row for row in failed_slices if slice_measurement_status(row) == "measured"
        ]
        video_phase_slices = [
            row for row in measurable_slices
            if (row.get("mediaPhase") or {}).get("status") == "visible-video-phase-unverified"
        ]
        noise_slices = [
            row for row in failed_slices if slice_measurement_status(row) == "noise-bound"
        ]
        envelope: dict[str, Any] = report["envelope"] if isinstance(report.get("envelope"), dict) else {}
        envelope_status = envelope.get("status")
        consistent = envelope_status == "envelope-consistent"
        if envelope_status == "envelope-exceeded":
            exceeded_widths.add(str(width))
        if consistent:
            # Range-consistent stochastic width: its rows are not repairable defects.
            measurable_slices = []
        # Rows only geometry-noise-limited (and not judged worse than a reload)
        # are checker limits, not the first thing to repair: prefer any other.
        preferred = [row for row in measurable_slices if not is_geometry_noise_candidate(row)]
        worst = max(
            preferred or measurable_slices,
            key=lambda row: float(row.get("diffFraction") or 0.0),
            default=None,
        )
        if video_unmeasurable:
            reasons = sorted({str(row.get("reason") or "unspecified") for row in video_unmeasurable})
            issues.append(
                {
                    "kind": "video-phase-unmeasurable",
                    "target": str(width),
                    "measurementStatus": "unmeasurable",
                    "detail": (
                        f"looping-video phase could not be synchronized at offsets "
                        f"{[row.get('offset') for row in video_unmeasurable]}: {'; '.join(reasons)}. "
                        "A video present on only one side can be a real clone defect: confirm the "
                        "other side's <video> before treating this as a checker limit"
                    ),
                    "evidence": str(qa_path),
                    "videoPhaseSync": [row.get("videoPhaseSync") for row in video_unmeasurable],
                    "rerunCommand": rerun,
                }
            )
        if uniform_slices:
            issues.append(
                {
                    "kind": "reference-frame-uniform",
                    "target": str(width),
                    "measurementStatus": "unmeasurable",
                    "detail": (
                        f"reference slice was one flat colour at offsets {[row.get('offset') for row in uniform_slices]} "
                        "after one recapture; no pixel metric exists. The loader or a blank overlay may still cover "
                        "the page, or the content may live only in hidden canvases: inspect the receipt, then rerun "
                        "focused QA once the reference intro has finished"
                    ),
                    "evidence": str(qa_path),
                    "frameUniformity": [row.get("frameUniformity") for row in uniform_slices],
                    "rerunCommand": rerun,
                }
            )
        if unstable_slices:
            offsets = [row.get("offset") for row in unstable_slices]
            issues.append(
                {
                    "kind": "static-reference-unmeasurable",
                    "target": str(width),
                    "measurementStatus": "unmeasurable",
                    "detail": f"reference self-calibration failed at offsets {offsets}; recapture or rerun focused QA before attribution",
                    "evidence": str(qa_path),
                    "referenceCalibration": [
                        failed_reference_calibration(row)
                        for row in unstable_slices
                    ],
                    "rerunCommand": rerun,
                }
            )
        if noise_slices:
            limit_issues.append(
                {
                    "kind": "static-noise-bound",
                    "target": str(width),
                    "measurementStatus": "noise-bound",
                    "detail": (
                        f"slice offsets {[row.get('offset') for row in noise_slices]} differ from the reference "
                        "no more than the reference differs from an independent reload of itself; the checker, "
                        "not the implementation, is the limit. Not a pass and not acceptance evidence: do not "
                        "tune the clone against this noise; verify those regions by another method"
                    ),
                    "evidence": str(qa_path),
                    "independentCalibration": [row.get("independentCalibration") for row in noise_slices],
                    "rerunCommand": rerun,
                }
            )
            rows_limits = [checker_limits.slice_limit(row) for row in noise_slices]
            if all(rows_limits):
                limit_issues[-1]["checkerLimits"] = [
                    {**limit, "row": f"slice@{width}:{row.get('offset')}"}
                    for limit, row in zip(rows_limits, noise_slices, strict=True) if limit
                ]
        if consistent:
            limit_issues.append(
                {
                    "kind": "checker-limit-stochastic",
                    "target": str(width),
                    "measurementStatus": "envelope-consistent",
                    "detail": (
                        f"{len(failed_slices)} failing slice row(s) are range-consistent with the reference's own "
                        "reload variation (stochastic content): not frame-equal, not a pass, not acceptance "
                        "evidence, and not a repairable pixel defect. Do not tune the clone against this noise; "
                        "verify the randomness ranges in source instead"
                    ),
                    "evidence": str(qa_path),
                    "envelope": envelope,
                    "rerunCommand": rerun,
                }
            )
        if not measurable_slices and (uniform_slices or unstable_slices or noise_slices or consistent) and report.get("heightPass") is not False \
                and not any(check.get("pass") is False for check in report.get("checks", []) if isinstance(check, dict)) \
                and not any(section.get("status") not in ("pass", "skip", "missing")
                            for section in report.get("sections", []) if isinstance(section, dict)):
            continue
        issue: dict[str, Any] = {
            "kind": "static-width",
            "target": str(width),
            "detail": (
                f"document heights ref={report.get('docHeightRef')} impl={report.get('docHeightImpl')}; "
                f"{len(measurable_slices)} measurable failing slice(s)"
            ),
            "evidence": str(qa_path),
            "rerunCommand": rerun,
        }
        if report.get("colorScheme") == "dark" and measurable_slices:
            issue["colorScheme"] = (
                "Both pages were measured with a dark OS appearance, which the visual-debug scripts and a plain "
                "Playwright page do not use. If the pages differ in theme, check how each one picks it on a first load."
            )
        if measurable_slices:
            # One cause can fail many offsets, and the worst one alone hides a second cause.
            issue["failingSlices"] = [
                {**{key: row.get(key) for key in ("offset", "diffFraction", "ssim", "diffPath")},
                 # The DOM layer can match while the page with its canvases does not.
                 **({"rendered": {key: row["rendered"].get(key)
                                  for key in ("ssim", "paletteDistance", "refPath", "implPath")}}
                    if row.get("domPass") and isinstance(row.get("rendered"), dict) else {})}
                for row in measurable_slices
            ]
        if report.get("scrollIssue"):
            issue["scrollIssue"] = report["scrollIssue"]
            issue["detail"] += f"; {report['scrollIssue']}. Check driver and actual offsets before editing layout"
            if report.get("reachableDiagnostics"):
                issue["detail"] += " (see reachableDiagnostics for aligned observations only)"
                below = [
                    {"offset": row.get("captureOffset"),
                     **{key: row["comparison"].get(key) for key in ("diffFraction", "ssim", "diffPath")}}
                    for row in report["reachableDiagnostics"].get("rows", [])
                    if row.get("status") == "sampled" and isinstance(row.get("comparison"), dict)
                    and not row["comparison"].get("pass")
                ]
                if below:
                    issue["reachableBelowLimits"] = below
        if video_phase_slices:
            issue["attributionStatus"] = "video-phase-unverified"
            issue["videoPhaseOffsets"] = [row.get("offset") for row in video_phase_slices]
            issue["detail"] += (
                f"; {len(video_phase_slices)} show visible video with unverified playback phase"
                "; compare matching video frames before attributing those pixel failures to layout or CSS"
            )
        if worst and worst.get("diffPath"):
            diff_path = Path(str(worst["diffPath"]))
            issue["diffPath"] = str(diff_path)
            offset = int(worst.get("offset") or 0)
            if impl_root is not None:
                issue["sliceDiagnosticCommand"] = (
                    f"python -m ui_clone.fast slice {_q(ref_url)} {_q(impl_url)} "
                    f"{_q(component)} {_q(session + '-slice-' + str(width))} "
                    f"--ref-root {_q(ref_root)} --width {_q(str(width))} --offset {_q(str(offset))} "
                    f"--impl-root {_q(impl_root)}"
                )
            issue["diagnosisCommand"] = (
                f"VIEW_W={_q(str(width))} VIEW_H=900 SCROLL_Y={offset} "
                f"bash {_q(VISUAL_DEBUG_SCRIPTS / 'auto-diagnose.sh')} "
                f"{_q(session + '-diag-' + str(width))} {_q(ref_url)} {_q(impl_url)} {_q(diff_path)}"
            )
        if worst and worst.get("refPath") and worst.get("implPath"):
            if issue.get("diagnosisCommand"):
                issue["followupDiagnosisCommand"] = issue["diagnosisCommand"]
            issue["diagnosisCommand"] = (
                f"python -m ui_clone.fast.slice_diagnosis {_q(str(worst['refPath']))} "
                f"{_q(str(worst['implPath']))}"
            )
        if envelope_status:
            issue["envelopeStatus"] = envelope_status
        width_issues.append(issue)
        width_issues.extend(row for row in width_rows if row["kind"] != "section-unmeasurable")

    # envelope-exceeded widths are measurably outside reference variation: first.
    width_issues.sort(key=lambda item: str(item.get("target", "")).split("@")[-1] not in exceeded_widths)
    issues.extend(width_issues)
    gap = _source_range_gap_issue(qa, component=component, qa_path=qa_path)
    if gap:
        issues.append(gap)  # repairable: after envelope-exceeded widths, before checker limits
    issues.extend(limit_issues)
    for index, gpu in enumerate(qa.get("gpu", [])):
        if isinstance(gpu, dict) and gpu.get("verdict") in ("fail", "incomplete"):
            issues.append(
                {
                    "kind": "gpu",
                    "target": str(gpu.get("selector") or index),
                    "measurementStatus": "unmeasurable" if gpu.get("verdict") == "incomplete" else "measured-symptom",
                    "detail": str(gpu.get("reason") or "GPU check failed"),
                    "evidence": str(qa_path),
                    **_gpu_diagnosis(gpu, qa_path, index),
                    "rerunCommand": (
                        f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
                        f"{_q(component)} {_q(session + '-repair-gpu')} --ref-root {_q(ref_root)}"
                        + (f" --impl-root {_q(impl_root)}" if impl_root is not None else "")
                    ),
                }
            )
    if qa.get("pass") is False and not [i for i in issues if i["kind"] != "source-range-gap"]:
        rerun = (
            f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
            f"{_q(component)} {_q(session + '-repair-qa')} --ref-root {_q(ref_root)}"
        )
        if impl_root is not None:
            rerun += f" --impl-root {_q(impl_root)}"
        issues.append(
            {
                "kind": "qa-unclassified",
                "target": "fast-qa.json",
                "detail": "Fast QA failed without a routable failing row; rerun to refresh evidence",
                "evidence": str(qa_path),
                "rerunCommand": rerun,
            }
        )
    return issues


def _source_range_gap_issue(qa: dict[str, Any], *, component: str, qa_path: Path) -> dict[str, Any] | None:
    """Reference random intervals with no clone counterpart (stochastic components only)."""
    stoch = qa.get("stochastic")
    compare = stoch.get("sourceCompare") if isinstance(stoch, dict) else None
    if not (isinstance(stoch, dict) and stoch.get("widths") and isinstance(compare, dict)
            and compare.get("status") == "ranges-missing"):
        return None
    ref_only = [r for r in compare.get("refOnly", []) if isinstance(r, dict)]
    gated = sum(1 for r in ref_only if r.get("routeGatedLikely"))
    gated_note = (
        f" {gated} of them sit next to selectors absent from the captured DOM (routeGatedLikely): likely tied to "
        "a route the clone does not capture; run `python -m ui_clone.fast routes <ref-url> <impl-url> "
        "<component> <session>` to list reference routes the clone lacks (evidence only)."
    ) if gated else ""
    return {
        "kind": "source-range-gap",
        "target": component,
        "detail": (
            f"{len(ref_only)} reference random interval(s) have no counterpart in the clone source "
            f"(coverage {compare.get('coverage')}); these random behaviors were not reproduced. Deterministic "
            "source evidence, not a pixel measurement: a listed range may be reproduced with non-literal "
            "arguments (see implUnparsed), so confirm in the clone source before editing." + gated_note
        ),
        "evidence": str(qa_path),
        "refOnly": ref_only,
        "implUnparsed": compare.get("implUnparsed", []),
        "counts": compare.get("counts"),
    }


_CLICK_RESULT_RE = motion_receipts.CLICK_RESULT_RE
_CLICK_SETUP_RE = motion_receipts.CLICK_SETUP_RE
_TRAJECTORY_FAIL_RE = motion_receipts.TRAJECTORY_FAIL_RE
_VIDEO_RESULT_RE = motion_receipts.VIDEO_RESULT_RE
_HOVER_RESULT_RE = motion_receipts.HOVER_RESULT_RE
_HOVER_DECLARED_GAP_RE = motion_receipts.HOVER_DECLARED_GAP_RE
_MOTION_SETUP_RE = motion_receipts.MOTION_SETUP_RE


def _failed_supplemental_motion(
    path: Path,
    *,
    hover: bool,
    ref_url: str,
    impl_url: str,
    session: str,
    ref_dir: Path,
) -> list[dict[str, Any]]:
    """Read final wrapper verdicts, not provisional frame rows or archived attempts."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    script = "hover-state-compare.sh" if hover else "video-motion-compare.sh"
    kind = "hover" if hover else "video-motion"
    rerun = (
        f"bash {_q(VISUAL_DEBUG_SCRIPTS / script)} {_q(ref_url)} {_q(impl_url)} "
        f"{_q(session + '-repair-' + kind)} {_q(ref_dir)}"
    )
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for match in (_HOVER_RESULT_RE if hover else _VIDEO_RESULT_RE).finditer(text):
        target = match.group("target")
        status = match.group("status")
        viewport = match.group("viewport") if hover else "single"
        key = (target, status, viewport)
        if key in seen:
            continue
        seen.add(key)
        unmeasurable = not status.startswith("divergence")
        issue: dict[str, Any] = {
            "kind": kind + ("-unmeasurable" if unmeasurable else ""),
            "target": target,
            "measurementStatus": "unmeasurable" if unmeasurable else "fail",
            "detail": (
                "motion capture was unmeasurable; rerun before judging fidelity"
                if unmeasurable
                else "measured motion divergence; diagnose before attributing a source defect"
            ),
            "evidence": str(path),
            "rerunCommand": rerun,
        }
        if hover:
            issue["viewport"] = viewport
            target_dir = ref_dir / "transitions" / "hover-state"
            if viewport != "single":
                target_dir /= viewport
                issue["rerunCommand"] = f"VIEWPORTS={_q(viewport)} {rerun}"
            target_dir /= re.sub(r"[^A-Za-z0-9_-]", "_", target)
        else:
            mode = "splash" if target == "Splash / intro" else "scroll"
            target_dir = ref_dir / "transitions" / "video-motion" / mode
        if not unmeasurable:
            issue["diffPath"] = str(target_dir / "diff-frames")
            if not hover and target == "Splash / intro":
                limit = motion_receipts.read_receipt(target_dir, checker_limits.REASON_LOAD_LATENCY)
                if limit:
                    issue["checkerLimits"] = [{**limit, "row": "splash"}]
        issues.append(issue)
    if hover:
        for selector in dict.fromkeys(match.group("selector") for match in _HOVER_DECLARED_GAP_RE.finditer(text)):
            issues.append(
                {
                    "kind": "hover-unmeasurable",
                    "target": selector,
                    "measurementStatus": "unmeasurable",
                    "detail": "declared hover selector has no measured, documented-skip, or fallback verdict",
                    "evidence": str(path),
                    "rerunCommand": rerun,
                }
            )
    for detail in dict.fromkeys(_MOTION_SETUP_RE.findall(text)):
        issues.append(
            {
                "kind": kind + "-unmeasurable",
                "target": path.name,
                "measurementStatus": "unmeasurable",
                "detail": detail,
                "evidence": str(path),
                "rerunCommand": (
                    f"python -m ui_clone.fast recon {_q(ref_url)} {_q(ref_dir.name)} "
                    f"{_q(session + '-repair-recon')} --ref-root {_q(ref_dir.parent)}"
                    if "motion evidence is" in detail
                    else rerun
                ),
            }
        )
    if (
        not hover
        and "# video-motion-compare: COMPLETE" not in text.splitlines()
        and not any(issue.get("measurementStatus") == "unmeasurable" for issue in issues)
    ):
        issues.append(
            {
                "kind": "video-motion-unmeasurable",
                "target": path.name,
                "measurementStatus": "unmeasurable",
                "detail": "motion wrapper did not finish: completion sentinel is missing; partial verdicts are not acceptance evidence",
                "evidence": str(path),
                "rerunCommand": rerun,
            }
        )
    return issues


def _failed_clicks(
    path: Path,
    *,
    ref_url: str,
    impl_url: str,
    session: str,
    ref_dir: Path,
) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for match in _CLICK_RESULT_RE.finditer(text):
        target_id = match.group("target")
        status = match.group("status")
        key = (target_id, status, match.group("viewport"))
        if key in seen:
            continue
        seen.add(key)
        target_dir = ref_dir / "transitions" / "click-state"
        if match.group("viewport") != "single":
            target_dir /= match.group("viewport")
        target_dir /= motion_receipts.safe_name(target_id)
        limit = (
            motion_receipts.read_receipt(target_dir, checker_limits.REASON_NETWORK_LATENCY)
            if status == "divergence" else None
        )
        issues.append(
            {
                **({"checkerLimits": [{**limit, "row": f"click:{target_id}"}]} if limit else {}),
                "kind": "click" if status == "divergence" else "click-unmeasurable",
                "target": target_id,
                "detail": (
                    "measured click-state video divergence"
                    if status == "divergence"
                    else "click-state capture was unmeasurable; rerun before judging fidelity"
                ),
                "evidence": str(target_dir / "result.txt"),
                "diffPath": str(target_dir / "diff-frames"),
                "rerunCommand": (
                    f"CLICK_TARGET_IDS={_q(target_id)} bash "
                    f"{_q(VISUAL_DEBUG_SCRIPTS / 'click-state-compare.sh')} {_q(ref_url)} {_q(impl_url)} "
                    f"{_q(session + '-repair-click')} {_q(ref_dir)}"
                ),
            }
        )
        if match.group("viewport") != "single":
            issues[-1]["rerunCommand"] = f"VIEWPORTS={_q(match.group('viewport'))} " + issues[-1]["rerunCommand"]
    for detail in dict.fromkeys(_CLICK_SETUP_RE.findall(text)):
        issues.append(
            {
                "kind": "click-unmeasurable",
                "target": path.name,
                "measurementStatus": "unmeasurable",
                "detail": detail,
                "evidence": str(path),
                "rerunCommand": (
                    f"bash {_q(VISUAL_DEBUG_SCRIPTS / 'click-state-compare.sh')} "
                    f"{_q(ref_url)} {_q(impl_url)} {_q(session + '-repair-click')} {_q(ref_dir)}"
                ),
            }
        )
    return issues


def _failed_trajectory(
    path: Path,
    *,
    ref_url: str,
    impl_url: str,
    session: str,
    ref_dir: Path,
) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    issues: list[dict[str, Any]] = []
    points = list(dict.fromkeys(_TRAJECTORY_FAIL_RE.findall(text)))
    if not points and motion_receipts.TRAJECTORY_SUMMARY_FAIL_RE.search(text):
        points.append("summary")
    for point in points:
        diff_path = ref_dir / "transitions" / "trajectory" / "diff" / f"{point}.png"
        issue: dict[str, Any] = {
            "kind": "scroll-trajectory",
            "target": f"{point}%",
            "detail": "scroll trajectory sample exceeded the AE ceiling",
            "evidence": str(path),
            "rerunCommand": (
                f"bash {_q(VISUAL_DEBUG_SCRIPTS / 'video-motion-compare.sh')} "
                f"{_q(ref_url)} {_q(impl_url)} {_q(session + '-repair-motion')} {_q(ref_dir)}"
            ),
        }
        if diff_path.is_file():
            issue["diffPath"] = str(diff_path)
            issue["diagnosisCommand"] = (
                f"SCROLL_PCT={point} bash {_q(VISUAL_DEBUG_SCRIPTS / 'auto-diagnose.sh')} "
                f"{_q(session + '-diag-scroll-' + point)} {_q(ref_url)} {_q(impl_url)} {_q(diff_path)}"
            )
        issues.append(issue)
    return issues


def _motion_not_run_issue(
    family: str, state: dict[str, Any], *, ref_url: str, impl_url: str, session: str, ref_dir: Path,
) -> dict[str, Any]:
    """An applicable motion check with no finished result: repairable by running it, never a pass."""
    script, kind = {
        "click": ("click-state-compare.sh", "click"),
        "hover": ("hover-state-compare.sh", "hover"),
    }.get(family, ("video-motion-compare.sh", "motion"))
    return {
        "kind": f"{family}-{'stale' if state['status'] == 'stale' else 'not-run'}",
        "target": family,
        "measurementStatus": "unmeasurable",
        "detail": f"applicable {family} motion check {state['status']}: {state.get('detail') or 'no result'}",
        "evidence": str(ref_dir / "transitions"),
        "rerunCommand": (
            f"bash {_q(VISUAL_DEBUG_SCRIPTS / script)} {_q(ref_url)} {_q(impl_url)} "
            f"{_q(session + '-repair-' + kind)} {_q(ref_dir)}"
        ),
    }


def _recording_queue(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Preserve obligations while scheduling each missing recorder command once."""
    tasks: dict[str, dict[str, Any]] = {}
    for issue in issues:
        family = issue.get("target")
        if family not in ("click", "hover", "splash", "scroll"):
            continue
        if issue.get("kind") not in (f"{family}-not-run", f"{family}-stale"):
            continue
        command = issue["rerunCommand"]
        task = tasks.setdefault(command, {
            "command": command, "families": [], "remainingWidths": (
                issue.get("motionRerunCoverage") or {}
            ).get("remainingWidths", []),
            "reviewInputs": True,
        })
        if family in ("splash", "scroll"):
            task["note"] = (
                "Classify the page's observers and animations first, or the recorder stops at once: "
                "UI_CLONE_OBSERVED_SCROLL=1 or UI_CLONE_OBSERVED_SPLASH=1 for motion you saw, and only with evidence "
                "UI_CLONE_CLASSIFIED_IO=non-reveal or UI_CLONE_CLASSIFIED_WAAPI=non-splash")
        task["families"].append(family)
    return list(tasks.values())


def build_repair_plan(
    ref_url: str,
    impl_url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    impl_root: Path | None = None,
) -> dict[str, Any]:
    validate_component(component)
    ref_dir = ref_root / component
    qa_path = ref_dir / "fast-qa.json"
    qa = _load_json(qa_path)
    issues: list[dict[str, Any]] = []
    health_stopped = (
        qa is not None
        and qa.get("pass") is False
        and isinstance(qa.get("health"), dict)
        and qa["health"].get("pass") is False
        and isinstance(qa["health"].get("checks"), list)
        and any(
            isinstance(check, dict) and check.get("pass") is False
            for check in qa["health"]["checks"]
        )
    )
    qa_valid = (
        qa is not None
        and isinstance(qa.get("pass"), bool)
        and isinstance(qa.get("health"), dict)
        and isinstance(qa.get("widths"), dict)
        and (bool(qa.get("widths")) or health_stopped)
        and isinstance(qa.get("gpu"), list)
    )
    if qa_valid and qa is not None:
        issues.extend(
            _failed_fast_qa(
                qa,
                qa_path=qa_path,
                ref_url=ref_url,
                impl_url=impl_url,
                component=component,
                session=session,
                ref_root=ref_root,
                impl_root=impl_root,
            )
        )
    else:
        rerun = (
            f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
            f"{_q(component)} {_q(session + '-repair-qa')} --ref-root {_q(ref_root)}"
        )
        if impl_root is not None:
            rerun += f" --impl-root {_q(impl_root)}"
        issues.append(
            {
                "kind": "missing-evidence",
                "target": "fast-qa.json",
                "detail": "required Fast QA evidence is missing, malformed, or has no width results",
                "evidence": str(qa_path),
                "rerunCommand": rerun,
            }
        )
    issues.extend(
        _failed_clicks(
            ref_dir / "transitions" / "click-state-result.txt",
            ref_url=ref_url,
            impl_url=impl_url,
            session=session,
            ref_dir=ref_dir,
        )
    )
    issues.extend(
        _failed_trajectory(
            ref_dir / "transitions" / "trajectory-result.txt",
            ref_url=ref_url,
            impl_url=impl_url,
            session=session,
            ref_dir=ref_dir,
        )
    )
    for filename, hover in (("video-motion-result.txt", False), ("hover-state-result.txt", True)):
        issues.extend(
            _failed_supplemental_motion(
                ref_dir / "transitions" / filename,
                hover=hover,
                ref_url=ref_url,
                impl_url=impl_url,
                session=session,
                ref_dir=ref_dir,
            )
        )
    # The tier comes from the Fast QA rows and the motion results as they are now (never a stored label),
    # and a motion result older than the implementation is stale, not a pass.
    final = motion_receipts.final_completion(qa, ref_dir, impl_root) if qa_valid and qa is not None else None
    motion = motion_receipts.motion_coverage(ref_dir) if final is None else {
        "families": final["motionFamilies"], "evaluated": final["coverage"] == checker_limits.COVERAGE_WITH_MOTION,
        "text": final["coverageText"]}
    for family, state in motion["families"].items():
        # An unfinished video-motion or hover file already routes through its own parser above.
        unrouted = state["status"] in ("not-run", "stale") or (
            state["status"] == "incomplete" and family in ("click", "hover")
            and not any(i["kind"].startswith(family) for i in issues)
        )
        if unrouted:
            issues.append(_motion_not_run_issue(family, state, ref_url=ref_url, impl_url=impl_url, session=session,
                                                ref_dir=ref_dir))
    for issue in issues:
        command = issue.get("rerunCommand")
        if isinstance(command, str) and command.startswith("python -m ui_clone.fast qa "):
            issue["rerunCommand"] = command + _qa_scope_args(qa)
        _scope_motion_rerun(issue, qa)
    repairable = [issue for issue in issues if not issue.get("checkerLimits")]
    limits = [limit for issue in issues for limit in issue.get("checkerLimits", [])]
    tier = (
        checker_limits.TIER_INCOMPLETE if repairable
        else checker_limits.TIER_LIMITS if limits
        else checker_limits.TIER_PASS
    )
    if final is not None:
        # Never better than the derivation, never better than the open issues.
        order = (checker_limits.TIER_PASS, checker_limits.TIER_LIMITS, checker_limits.TIER_INCOMPLETE)
        tier = max(tier, final["tier"], key=order.index)
    captures = []
    if qa_valid and qa and qa.get("refUrl") == ref_url and qa.get("implUrl") == impl_url:
        for width, result in qa["widths"].items():
            if not isinstance(result, dict):
                continue
            quality = result.get("referenceQuality")
            if isinstance(quality, dict) and quality.get("status") == "at-risk":
                captures.append({"width": width, "review": "reference", "findings": quality.get("findings")})
            for check in result.get("checks") or []:
                if not isinstance(check, dict) or check.get("name") != "transition-fires":
                    continue
                for entry in check.get("entries") or []:
                    response = entry.get("responseDiagnostic") if isinstance(entry, dict) else None
                    if isinstance(response, dict) and response.get("classification") in (
                        "clone-only-observed-response", "reference-response-outside-subject-endpoints"
                    ):
                        captures.append({"width": width, "review": "hover", "selector": entry.get("selector"),
                                         "response": response["classification"],
                                         "nextStep": "Repeat with native-trace at the same width and inspect the surrounding controls."})
    recordings = _recording_queue(issues)
    guidance = native_guidance(qa, ref_url, impl_url, ref_dir, impl_root) if qa_valid and qa else []
    return {
        "schemaVersion": 2,
        "component": component,
        "queueEmpty": not repairable,
        "needsFullVerification": True,
        "completion": {
            "tier": tier,
            "basis": "fast-qa.json and transitions/*-result.txt present in this ref dir; a check with no result file and no applicability evidence is not evaluated here",
            "coverage": checker_limits.COVERAGE_WITH_MOTION if motion["evaluated"] else checker_limits.COVERAGE_FAST_ONLY,
            "coverageText": motion["text"],
            "motionFamilies": motion["families"],
            "checkerLimits": limits,
            "notMeasured": sorted({checker_limits.NOT_MEASURED[limit["reason"]] for limit in limits}),
            "unresolvedCount": len(repairable),
        },
        **({"captureReview": captures} if captures else {}),
        **({"nativeChecks": guidance} if guidance else {}),
        **({"recordingQueue": recordings} if recordings else {}),
        "issueCount": len(issues),
        "issues": issues,
        "nextCommand": next(
            (
                str(issue.get("diagnosisCommand") or issue.get("rerunCommand"))
                for issue in repairable
                if issue.get("diagnosisCommand") or issue.get("rerunCommand")
            ),
            None,
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast repair-plan")
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--impl-root", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    ref_root = Path(args.ref_root)
    try:
        plan = build_repair_plan(
            args.ref_url,
            args.impl_url,
            args.component,
            args.session,
            ref_root=ref_root,
            impl_root=Path(args.impl_root) if args.impl_root else None,
        )
    except ValueError as exc:
        print(f"repair-plan: {exc}", file=sys.stderr)
        return 2
    output = ref_root / args.component / "repair-plan.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {output}: {plan['issueCount']} issue(s)")
    if plan.get("nativeChecks"):
        print(f"Review {len(plan['nativeChecks'])} native input diagnostic(s) in nativeChecks before another capture.")
    if plan.get("recordingQueue"):
        print(f"Missing or stale recordings: {len(plan['recordingQueue'])} distinct command(s) in recordingQueue")
    if plan["nextCommand"]:
        print(f"Next: {plan['nextCommand']}")
    return 0 if plan["queueEmpty"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
