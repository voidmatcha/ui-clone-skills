"""Current completion acceptance shared by hooks and read-only consumers.

Acceptance is evidence-bound and never certifies the whole clone. The public
entry point binds every source derivation to its explicit implementation root.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ui_clone.fast.capture_block import blocked_recon_problem
from ui_clone.fast.checker_limits import (
    CANONICAL_WIDTHS,
    TIER_LIMITS,
    TIER_PASS,
    acceptance_scope_eligible,
    completion_tier,
    entry_problem,
    passing_check_agrees,
    passing_slice_agrees,
    with_motion,
)
from ui_clone.fast.motion_receipts import motion_coverage
from ui_clone.fast.motion_receipts import newest_impl_mtime as _newest_impl_mtime
from ui_clone.hooks._default import load_json_safe
from ui_clone.impl_inputs import snapshot_impl_inputs

CompletionDeriver = Callable[[dict[str, Any], Path, Path], dict[str, Any]]


def _finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _passing_checks(rows: Any, required: set[str]) -> bool:
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("name"), str) or not passing_check_agrees(row)
        for row in rows
    ):
        return False
    return required.issubset({row["name"] for row in rows})


def health_checks_pass(health: Any) -> bool:
    """Require the measured health rows as well as their summary."""
    return (isinstance(health, dict) and health.get("pass") is True
            and _passing_checks(health.get("checks"), {
                "impl-reachable", "stale-build", "unresolved-imports",
                "blank-viewport", "console-errors", "mobile-overflow",
            }))


def _measurement_problem(report: dict[str, Any]) -> str | None:
    """Require current run_qa evidence; legacy hooks keep their older contract.

    These are producer fields from run_health/run_width/build_report. Empty
    GPU/section inventories and desktop-band checks are valid; missing width
    measurements and summary-only health labels are not.
    """
    from ui_clone.fast.qa import heights_match

    widths = report.get("widths")
    scope = report["scope"]  # Scope was validated first.
    executed = scope["executedWidths"]
    explicit_scope = "acceptanceScope" in scope
    required_widths = scope["requiredWidths"] if explicit_scope else CANONICAL_WIDTHS
    primary_width = scope["primaryWidth"] if explicit_scope else 1440
    if (not isinstance(widths, dict) or not widths or len(executed) != len(set(executed))
            or set(widths) != {str(width) for width in executed}
            or not {str(width) for width in required_widths}.issubset(widths)):
        return "measured width results are missing or do not match the declared final sweep"
    if not health_checks_pass(report.get("health")):
        return "required health check measurements are missing, malformed, or failing"
    for field in ("gpu", "opaqueFrames"):
        value = report.get(field)
        if field == "opaqueFrames":
            if not isinstance(value, dict) or value.get("pass") is not True:
                return "opaque-frame inspection is missing or failing"
            value = value.get("frames")
        if not isinstance(value, list) or any(
            not isinstance(row, dict) or row.get("verdict") not in ("pass", "skip") for row in value
        ):
            return f"{field} results are missing, malformed, or failing"
    entry = scope.get("entrySelector")
    activated = False
    for key, width in widths.items():
        if (not isinstance(width, dict) or type(width.get("width")) is not int
                or str(width["width"]) != key or type(width.get("pass")) is not bool):
            return f"width {key}: measurement row is missing or malformed"
        if (width.get("heightPass") is not True or width.get("scrollStatus") != "measured"
                or width.get("scrollIssue") or any(
                    not _finite_number(width.get(field)) or width[field] <= 0
                    for field in ("docHeightRef", "docHeightImpl")
                )):
            return f"width {key}: height or scroll measurements are missing or unmeasurable"
        if not heights_match(width["docHeightRef"], width["docHeightImpl"]):
            return f"width {key}: passing height label disagrees with recorded document heights"
        # Explicit scopes identify full rendered rows independently of pixel width.
        # Historical reports retain their original main-width interpretation.
        if explicit_scope:
            band = width.get("band")
            if (type(band) is not bool
                    or (width["width"] in scope["requiredRenderedWidths"] and band)):
                return f"width {key}: measurement band disagrees with the declared acceptance scope"
        else:
            band = width["width"] not in (1440, 768, 390)
        required = {"typography-parity", "runtime-image-validity"} if not band else set()
        if width["width"] == primary_width:
            required |= {"keyframes-diff", "reveal-trigger", "transition-fires"}
        if not _passing_checks(width.get("checks"), required):
            return f"width {key}: required page checks are missing, malformed, or failing"
        entries = [row for row in width["checks"] if row["name"] == "entry-button"]
        if entries or "entrySelector" in scope:
            if (not isinstance(entry, str) or len(entries) != 1 or entries[0].get("selector") != entry):
                return f"width {key}: missing or mismatched entry button evidence"
            activated |= entries[0]["activated"]
        sections = width.get("sections")
        if not isinstance(sections, list) or any(
            not isinstance(row, dict) or row.get("status") not in ("pass", "skip", "missing")
            for row in sections
        ):
            return f"width {key}: section measurements are missing, malformed, or failing"
        slices = width.get("slices")
        if not isinstance(slices, list) or not slices:
            return f"width {key}: measured slices are missing"
        for row in slices:
            if (not isinstance(row, dict) or type(row.get("pass")) is not bool
                    or any(not _finite_number(row.get(field)) for field in ("offset", "diffFraction", "ssim"))
                    or row["offset"] < 0 or not 0 <= row["diffFraction"] <= 1 or not -1 <= row["ssim"] <= 1):
                return f"width {key}: slice measurements are missing or malformed"
            if width["pass"] and (row["pass"] is not True or row.get("status") in ("fail", "unmeasurable", "noise-bound")):
                return f"width {key}: passing width label disagrees with its slice measurements"
            if row["pass"] and not passing_slice_agrees(row, require_metrics=True):
                return f"width {key}: passing slice disagrees with its recorded effective thresholds"
    if entry is not None and not activated:
        return "declared entry was never activated"
    return None


def _explicit_completion(report: dict[str, Any], ref_dir: Path, implementation_root: Path) -> dict[str, Any]:
    return with_motion(
        completion_tier(report),
        motion_coverage(ref_dir, not_before=_newest_impl_mtime(implementation_root)),
    )


def check_completion(ref_dir: Path, implementation_root: Path) -> dict[str, Any]:
    """Recheck canonical evidence against explicit source inputs, ignoring env/markers.

    Missing source fingerprints fail closed. ``completion`` is the freshly
    derived tier when available, even if acceptance is rejected for freshness
    or scope. ``wholeCloneCertified`` is always false.
    """
    return _check_completion(ref_dir, implementation_root)


def _check_completion(
    ref_dir: Path,
    implementation_root: Path,
    *,
    allow_legacy: bool = False,
    derive: CompletionDeriver = _explicit_completion,
    recorded_impl_root: bool = False,
) -> dict[str, Any]:
    """Shared acceptance, with the hook's historical mtime fallback opt-in."""
    result: dict[str, Any] = {
        "accepted": False, "reason": None, "completion": None, "wholeCloneCertified": False,
    }
    reason = _completion_problem(
        ref_dir, implementation_root, result, allow_legacy=allow_legacy,
        derive=derive, recorded_impl_root=recorded_impl_root,
    )
    result.update(accepted=reason is None, reason=reason)
    return result


def _completion_problem(
    ref_dir: Path,
    implementation_root: Path,
    result: dict[str, Any],
    *,
    allow_legacy: bool,
    derive: CompletionDeriver,
    recorded_impl_root: bool,
) -> str | None:
    component = ref_dir.name
    recon = load_json_safe(ref_dir / "recon.json")
    blocked = blocked_recon_problem(recon)
    if blocked:
        return f"'{component}': {blocked}"
    qa_path = ref_dir / "fast-qa.json"
    if not qa_path.is_file():
        return (
            f"'{component}': fast QA has not been run ({qa_path} is missing). "
            "If a run is in progress, wait for it and do not start a second one. "
            f"Run: python -m ui_clone.fast qa <ref-url> <impl-url> {component} <session> "
            f"--ref-root {ref_dir.parent} --impl-root impl"
        )
    report: dict[str, Any] | None = load_json_safe(qa_path)
    if report is None:
        return (
            f"'{component}': fast QA report at {qa_path} is unreadable/corrupt. "
            f"Re-run: python -m ui_clone.fast qa <ref-url> <impl-url> {component} <session> "
            f"--ref-root {ref_dir.parent} --impl-root impl"
        )
    entry_issue = entry_problem(report, recon)
    if entry_issue:
        return f"'{component}': {entry_issue}. Re-run fast qa."
    # The tier is re-derived from the stored rows and the motion results as they are now.
    try:
        derived = derive(report, ref_dir, implementation_root)
        result["completion"] = derived
    except Exception as exc:  # noqa: BLE001 - a Stop hook must block even on malformed evidence
        return f"'{component}': completion could not be derived: {exc}. Re-run fast qa."
    stale = sorted({str(f.get("resultFile")) for f in derived["motionFamilies"].values()
                    if isinstance(f, dict) and f.get("status") == "stale"})
    if stale and derived["fastQaTier"] == TIER_LIMITS:
        return (
            f"'{component}': motion results are older than the implementation they cover ({', '.join(stale)}). "
            "Re-run the applicable motion checks, then fast qa."
        )
    stored = report.get("completion")
    stored_fast = (stored.get("fastQaTier") or stored.get("tier")) if isinstance(stored, dict) else None
    accepted = (derived["tier"] == TIER_PASS and report.get("pass") is True) or (
        derived["tier"] == TIER_LIMITS and (
            (derived["fastQaTier"] == TIER_PASS and report.get("pass") is True)
            or (derived["fastQaTier"] == TIER_LIMITS and stored_fast == TIER_LIMITS)
        )
    )
    if not accepted:
        # Recordings run only on request, so a build without them can still be delivered.
        unrun = any(isinstance(f, dict) and f.get("status") == "not-run" for f in derived["motionFamilies"].values())
        deliver = (
            " Run motion recordings only if the user asked for them. Otherwise deliver as INCOMPLETE and list them as not checked."
            if unrun else ""
        )
        reasons = "; ".join(derived["incompleteReasons"][:3])
        if report.get("pass") is True and derived["fastQaTier"] == TIER_PASS:
            return (
                f"'{component}': fast QA passed, motion verification incomplete "
                f"(tier={derived['tier']}, {derived['coverageText']}) at {qa_path}"
                + (f": {reasons}" if reasons else "")
                + ". Re-run the unresolved motion checks and refresh completion." + deliver
            )
        return (
            f"'{component}': fast QA did not pass (pass={report.get('pass')!r}, tier={derived['tier']}, "
            f"covers: {derived['coverageText']}) at {qa_path}"
            + (f": {reasons}" if reasons else "")
            + ". Fix the reported diffs, then re-run fast qa and the applicable motion checks." + deliver
        )
    if not acceptance_scope_eligible(report):
        return (
            f"'{component}': {qa_path} is an iteration-only QA report, not final acceptance evidence. "
            "Run final fast qa for the declared acceptance scope with every required width recorded."
        )
    if not allow_legacy:
        problem = _measurement_problem(report)
        if problem:
            return f"'{component}': {problem}. Re-run final fast qa."
    inputs = report.get("implementationInputs")
    if inputs is None and not allow_legacy:
        return f"'{component}': implementation input fingerprint is missing. Re-run fast qa with --impl-root."
    if inputs is not None:
        if (not isinstance(inputs, dict) or not isinstance(inputs.get("root"), str)
                or not Path(inputs["root"]).is_absolute() or not isinstance(inputs.get("files"), dict)
                or inputs.get("error")):
            return f"'{component}': implementation inputs are unmeasurable. Re-run fast qa with --impl-root."
        if not allow_legacy and Path(inputs["root"]).resolve() != implementation_root.resolve():
            return (
                f"'{component}': implementation input root does not match the requested implementation directory. "
                "Re-run fast qa with --impl-root."
            )
        excluded = inputs.get("excludedPaths", [])
        if not isinstance(excluded, list) or not all(isinstance(path, str) for path in excluded):
            return f"'{component}': implementation input exclusions are unreadable. Re-run fast qa."
        current = snapshot_impl_inputs(
            Path(inputs["root"]) if allow_legacy else implementation_root,
            (Path(path) for path in excluded),
        )
        if current.get("error"):
            return (
                f"'{component}': implementation inputs are unmeasurable: {current['error']}. "
                "Re-run fast qa with --impl-root."
            )
        if current != inputs:
            return (
                f"'{component}': fast QA is stale or implementation inputs are unavailable — "
                "source, assets or configuration changed. Re-run fast qa with --impl-root."
            )
        return None
    impl_root = implementation_root
    if recorded_impl_root and not impl_root.is_dir():
        return f"'{component}': recorded implementation directory is missing ({impl_root}). Re-run fast qa."
    if impl_root.is_dir():
        try:
            qa_mtime = qa_path.stat().st_mtime
        except OSError:
            qa_mtime = None
        newest = _newest_impl_mtime(impl_root)
        if qa_mtime is not None and newest is not None and newest > qa_mtime:
            return (
                f"'{component}': fast QA at {qa_path} is stale — implementation source under "
                f"{impl_root} changed after it was written. Re-run: python -m ui_clone.fast qa "
                f"<ref-url> <impl-url> {component} <session> --ref-root {ref_dir.parent} "
                f"--impl-root {impl_root}"
            )
    return None
