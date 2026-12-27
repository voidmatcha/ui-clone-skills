"""Completion tiers and machine-readable checker-limit receipts.

``PASS`` means every measured row passed. ``PASS_WITH_CHECKER_LIMITS`` means no
row failed and every non-passing row is a checker limit with a receipt this
module can re-derive from the numbers it carries. ``INCOMPLETE`` is everything
else, including any failing row, any unmeasurable row without a known reason,
and any health, GPU, or opaque-frame problem. No tier says the clone is
complete: each limit names what it did not measure.

Stdlib only: the completion hook imports this module on every Stop.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, TypeGuard

from ui_clone.fast import entry_survey

TIER_PASS = "PASS"
TIER_LIMITS = "PASS_WITH_CHECKER_LIMITS"
TIER_INCOMPLETE = "INCOMPLETE"
CANONICAL_WIDTHS = frozenset((1440, 768, 390, 1024, 1280, 1600))

REASON_BASELINE_OUTLIER = "reference-baseline-outlier"
REASON_LOAD_LATENCY = "load-latency-driven"
REASON_NETWORK_LATENCY = "network-latency-driven"

# What each reason leaves unmeasured; copied into reports so acceptance wording is explicit.
NOT_MEASURED = {
    REASON_BASELINE_OUTLIER: "pixels against the first reference capture (it differs from every independent reload)",
    REASON_LOAD_LATENCY: "splash progress-phase timing and content (the progress is driven by real asset loading)",
    REASON_NETWORK_LATENCY: "click transition frames while the first-open asset was in flight (its arrival time is set by the network)",
}

MIN_RELOADS = 2  # fewer reloads cannot show that the baseline is the odd one out
LOAD_LATENCY_MIN_DELTA_MS = 500  # exit and load-event gaps below this are ordinary jitter
SETTLED_TAIL_FRAMES = 30  # trailing aligned frames that must all pass (0.5 s at 60 fps)
SPLASH_FAIL_MIN_SSIM = 0.5  # a failing frame below this is a different picture, not a different progress value
NETWORK_MIN_DELTA_MS = 100  # first-fetch duration gap below this is ordinary jitter
NETWORK_FRAME_SLACK_MS = 250  # failing click frames may outlast the slow fetch by this much (onset and paint lag)
SETTLED_RECT_TOLERANCE_PX = 1.0
SETTLED_OPACITY_TOLERANCE = 0.01


def _num(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):  # noqa: UP038 - Python 3.9 hook
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def baseline_outlier_receipt(
    samples: list[dict[str, Any]], *, requested: int, slice_threshold: float, ssim_threshold: float,
) -> dict[str, Any] | None:
    """Receipt when the clone matches every independent reload and the baseline matches none.

    Each sample carries ``cloneDiff``/``cloneSsim`` (clone vs that reload) and
    ``baselineDiff``/``baselineSsim`` (first reference capture vs that reload).
    Returns None unless every requested reload was captured (at least
    MIN_RELOADS), the clone is within both thresholds against every reload, and
    the baseline is outside at least one threshold against every reload.
    """
    threshold, ssim = _num(slice_threshold), _num(ssim_threshold)
    if (threshold is None or ssim is None or not 0 <= threshold <= 1 or not -1 <= ssim <= 1
            or len(samples) < MIN_RELOADS or len(samples) != requested):
        return None
    for sample in samples:
        clone_diff, clone_ssim = _num(sample.get("cloneDiff")), _num(sample.get("cloneSsim"))
        baseline_diff, baseline_ssim = _num(sample.get("baselineDiff")), _num(sample.get("baselineSsim"))
        if clone_diff is None or clone_ssim is None or baseline_diff is None or baseline_ssim is None:
            return None
        if not (0 <= clone_diff <= 1 and 0 <= baseline_diff <= 1
                and -1 <= clone_ssim <= 1 and -1 <= baseline_ssim <= 1):
            return None
        if clone_diff > slice_threshold or clone_ssim < ssim_threshold:
            return None
        if baseline_diff <= slice_threshold and baseline_ssim >= ssim_threshold:
            return None
    return {
        "requested": requested,
        "sliceThreshold": slice_threshold,
        "ssimThreshold": ssim_threshold,
        "samples": [{key: sample[key] for key in ("cloneDiff", "cloneSsim", "baselineDiff", "baselineSsim")}
                    for sample in samples],
    }


def validate_limit(limit: Any) -> bool:
    """True when a stored slice limit's receipt still satisfies its reason's predicate."""
    if not isinstance(limit, dict) or not isinstance(limit.get("receipt"), dict):
        return False
    receipt = limit["receipt"]
    if limit.get("reason") == REASON_BASELINE_OUTLIER:
        threshold, ssim = _num(receipt.get("sliceThreshold")), _num(receipt.get("ssimThreshold"))
        samples = receipt.get("samples")
        if threshold is None or ssim is None or not isinstance(samples, list) or not isinstance(receipt.get("requested"), int):
            return False
        return baseline_outlier_receipt(
            [s for s in samples if isinstance(s, dict)], requested=receipt["requested"],
            slice_threshold=threshold, ssim_threshold=ssim,
        ) is not None
    if limit.get("reason") == REASON_LOAD_LATENCY:
        return splash_receipt_holds(receipt)
    if limit.get("reason") == REASON_NETWORK_LATENCY:
        return network_receipt_holds(receipt)
    return False


def slice_limit(row: dict[str, Any]) -> dict[str, Any] | None:
    """Validated limit of a noise-bound slice row; None when it carries no receipt that holds."""
    if row.get("status") != "noise-bound" or row.get("reason"):
        return None
    stored = row.get("checkerLimit")
    if not isinstance(stored, dict) or stored.get("reason") != REASON_BASELINE_OUTLIER or not validate_limit(stored):
        return None
    calibration = row.get("independentCalibration")
    samples = calibration.get("samples") if isinstance(calibration, dict) else None
    items = samples.get("items") if isinstance(samples, dict) else None
    requested = samples.get("requested") if isinstance(samples, dict) else None
    receipt = stored["receipt"]
    if not isinstance(items, list) or not isinstance(requested, int):
        return None
    independent = [
        {"cloneDiff": item.get("cloneDiff"), "cloneSsim": item.get("cloneSsim"),
         "baselineDiff": item.get("diffFraction"), "baselineSsim": item.get("ssim")}
        for item in items if isinstance(item, dict)
    ]
    if baseline_outlier_receipt(independent, requested=requested,
                                slice_threshold=receipt["sliceThreshold"],
                                ssim_threshold=receipt["ssimThreshold"]) != receipt:
        return None
    return {"reason": stored["reason"], "receipt": stored["receipt"]}


def failed_reference_calibration(row: dict[str, Any]) -> dict[str, Any] | None:
    """Return the DOM or rendered-layer calibration that invalidated a slice."""
    rendered = row.get("rendered")
    calibrations = (row.get("selfCalibration"), rendered.get("selfCalibration") if isinstance(rendered, dict) else None)
    return next(
        (calibration for calibration in calibrations
         if isinstance(calibration, dict) and calibration.get("pass") is False),
        None,
    )


def _passing_layer_agrees(layer: dict[str, Any]) -> bool:
    if layer.get("pass") is not True or str(layer.get("status", "")).lower() not in ("", "pass", "measured"):
        return False
    calibration = layer.get("selfCalibration")
    if calibration is not None and (
        not isinstance(calibration, dict) or calibration.get("pass") is not True
        or str(calibration.get("status", "")).lower() not in ("", "pass", "measured")
    ):
        return False
    for metric, threshold, minimum in (("ssim", "effectiveSsimThreshold", -1), ("diffFraction", "effectiveSliceThreshold", 0)):
        if calibration is not None and metric in calibration:
            sample = _num(calibration[metric])
            if sample is None or not minimum <= sample <= 1:
                return False
        if metric not in layer and threshold not in layer:
            continue
        value = _num(layer.get(metric))
        if value is None or not minimum <= value <= 1:
            return False
        if threshold in layer:
            bound = _num(layer[threshold])
            if bound is None or not minimum <= bound <= 1 or (value < bound if metric == "ssim" else value > bound):
                return False
    return True


def passing_slice_agrees(row: dict[str, Any], *, require_metrics: bool) -> bool:
    """Reject contradictory stored evidence even on legacy reports with optional metrics."""
    if not _passing_layer_agrees(row) or row.get("gradedBy") == "held-clock":  # One held moment is no pass, whatever an old report says.
        return False
    if require_metrics and not {"ssim", "diffFraction", "effectiveSliceThreshold", "effectiveSsimThreshold"} <= row.keys():
        return False
    if "rendered" not in row:
        return True
    rendered = row["rendered"]
    return (isinstance(rendered, dict) and _passing_layer_agrees(rendered)
            and (not require_metrics or {"ssim", "effectiveSsimThreshold"} <= rendered.keys())
            and ("diffFraction" in rendered) == ("effectiveSliceThreshold" in rendered))


def passing_check_agrees(row: dict[str, Any]) -> bool:
    if row.get("pass") is not True:
        return False
    if row.get("name") == "entry-button":
        if ("target" in row or "access" in row) and not entry_survey.access_proven(row):
            return False
        before = row.get("before")
        clicked = row.get("activated")
        if (row.get("status") != "pass" or type(clicked) is not bool or not isinstance(before, dict)
                or not isinstance(row.get("selector"), str) or not row["selector"].strip()
                or set(before) != {"ref", "impl"} or not all(
                    isinstance(v, dict) and v.get("state") == ("button" if clicked else "absent")
                    for v in before.values())):
            return False
        if not clicked:
            return "cover" not in row
        cover = row.get("cover")
        uniform = cover.get("uniformRGB") if isinstance(cover, dict) else None
        return (isinstance(cover, dict) and isinstance(cover.get("selfCalibration"), dict)
                and isinstance(uniform, dict) and set(uniform) == {"ref", "impl", "repeat"}
                and all(value is False for value in uniform.values())
                and passing_slice_agrees(cover, require_metrics=True))
    if row.get("name") != "keyframes-diff":
        return True
    count = row.get("bindingDiffCount", 0)
    return (row.get("status", "match") in ("pass", "match") and type(count) is int and count == 0
            and all(row.get(k, []) == [] for k in ("missing", "different", "bindingDiffs", "unresolved", "unresolvedImpl", "possibleOverrides")))


def entry_problem(report: dict[str, Any], recon: dict[str, Any] | None = None) -> str | None:
    """An identical cover never establishes access to the requested body."""
    widths, scope = report.get("widths"), report.get("scope")
    if not isinstance(widths, dict):
        return None
    for key, width in widths.items():
        if not isinstance(width, dict):
            continue
        blocked = entry_survey.required(recon, width.get("width")) or width.get("entryRequired") is True
        declared = scope if isinstance(scope, dict) else {}
        if blocked and isinstance(scope, dict) and not (declared.get("entryTarget") and declared.get("entrySelector")):
            return f"width {key}: blocking entry requires --entry-selector and --entry-target"
        if entry_survey.entry_state(width, declared, blocking=blocked) == "unresolved":
            return f"width {key}: post-entry access was not established on both pages"
    return None


def _contradictory_pass(report: dict[str, Any]) -> str | None:
    """Validate positive rows even when another slice has a checker-limit receipt."""
    widths = report.get("widths")
    if not isinstance(widths, dict):
        return None
    for key, width in widths.items():
        if not isinstance(width, dict):
            continue
        for field in ("checks", "slices"):
            rows = width.get(field)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict) or row.get("pass") is not True:
                    continue
                if field == "checks" and not passing_check_agrees(row):
                    return f"width {key}: {row.get('name')} pass disagrees with its findings"
                if field == "slices" and not passing_slice_agrees(row, require_metrics=False):
                    return f"width {key}: slice {row.get('offset')} pass disagrees with thresholds or measurement status"
    return None


def _stored_pass_disagrees(report: dict[str, Any]) -> bool:
    """Detect a PASS label contradicted by any row the report actually contains."""
    for name in ("health", "opaqueFrames"):
        value = report.get(name)
        if value is not None and (not isinstance(value, dict) or value.get("pass") is not True):
            return True
    gpu = report.get("gpu")
    if gpu is not None and (not isinstance(gpu, list) or any(
            not isinstance(row, dict) or row.get("verdict") not in ("pass", "skip") for row in gpu)):
        return True
    widths = report.get("widths")
    if widths is None:
        return False  # Older row-less reports have no contrary evidence.
    if not isinstance(widths, dict) or not widths:
        return True
    for width in widths.values():
        if not isinstance(width, dict) or width.get("pass") is not True:
            return True
        if width.get("heightPass") is False or width.get("scrollIssue"):
            return True
        for field in ("checks", "sections", "slices"):
            rows = width.get(field, [])
            if not isinstance(rows, list):
                return True
            for row in rows:
                if not isinstance(row, dict):
                    return True
                if field == "sections":
                    if row.get("status") not in ("pass", "skip", "missing"):
                        return True
                elif row.get("pass") is not True:
                    return True
    return False


def acceptance_scope_eligible(report: dict[str, Any]) -> bool:
    """Check explicit acceptance requirements; undeclared reports keep legacy scope."""
    scope = report.get("scope")
    if not isinstance(scope, dict) or scope.get("mode") != "final" or scope.get("acceptanceEligible") is not True:
        return False
    executed = scope.get("executedWidths")
    if not _valid_widths(executed):
        return False
    if "acceptanceScope" not in scope:
        return CANONICAL_WIDTHS.issubset(set(executed))
    name = scope["acceptanceScope"]
    required = scope.get("requiredWidths")
    rendered = scope.get("requiredRenderedWidths")
    bands = scope.get("requiredBandWidths")
    if (not _valid_widths(required) or not _valid_widths(rendered)
            or not _valid_widths(bands, allow_empty=True)
            or set(rendered) & set(bands) or set(required) != set(rendered) | set(bands)
            or type(scope.get("primaryWidth")) is not int or scope["primaryWidth"] != rendered[0]):
        return False
    if name == "desktop":
        if rendered != [1440] or bands:
            return False
    elif name == "responsive":
        if set(rendered) != {1440, 768, 390} or set(bands) != {1024, 1280, 1600}:
            return False
    elif name == "custom":
        if bands or required != rendered:
            return False
    else:
        return False
    actual_bands = scope.get("bandWidths", [])
    return (
        _valid_widths(actual_bands, allow_empty=True)
        and set(required).issubset(executed)
        and set(actual_bands).issubset(executed)
        and not set(rendered) & set(actual_bands)
    )


def _valid_widths(value: Any, *, allow_empty: bool = False) -> TypeGuard[list[int]]:
    return (
        isinstance(value, list) and (bool(value) or allow_empty)
        and all(type(width) is int and width > 0 for width in value)
        and len(value) == len(set(value))
    )


def completion_tier(report: dict[str, Any]) -> dict[str, Any]:
    """Tier for a fast-qa report, derived only from its stored rows.

    The hook calls this again rather than trusting the stored ``completion``
    block, so a limit counts only while its receipt and its row agree.
    """
    limits: list[dict[str, Any]] = []
    incomplete: list[str] = []
    contradiction = entry_problem(report) or _contradictory_pass(report)
    if contradiction:
        incomplete.append(contradiction)
    if report.get("pass") is True and not incomplete and not _stored_pass_disagrees(report):
        return {"tier": TIER_PASS, "checkerLimits": [], "incompleteReasons": [], "notMeasured": []}
    if report.get("pass") is True:
        incomplete.append("report label disagrees with its rows")

    health = report.get("health")
    if not isinstance(health, dict) or health.get("pass") is not True:
        incomplete.append("health checks did not pass")
    opaque = report.get("opaqueFrames")
    if not isinstance(opaque, dict) or opaque.get("pass") is not True:
        incomplete.append("opaque-frame inspection did not pass")
    gpu = report.get("gpu")
    if not isinstance(gpu, list):
        incomplete.append("GPU results are missing")
    else:
        for entry in gpu:
            if not isinstance(entry, dict):
                incomplete.append("GPU entry malformed")
            elif entry.get("verdict") not in ("pass", "skip"):
                incomplete.append(f"GPU {entry.get('selector')}: {entry.get('verdict')}")
    widths = report.get("widths")
    if not isinstance(widths, dict) or not widths:
        incomplete.append("no width results")
        widths = {}
    for key, width in widths.items():
        if not isinstance(width, dict):
            incomplete.append(f"width {key}: malformed")
            continue
        if width.get("pass") is True:
            continue
        before = len(incomplete) + len(limits)
        label = str(width.get("width", key))
        if width.get("heightPass") is not True:
            incomplete.append(f"width {label}: document height does not match")
        if width.get("scrollIssue"):
            incomplete.append(f"width {label}: scroll coverage unmeasurable ({width['scrollIssue']})")
        for check in width.get("checks") or []:
            if isinstance(check, dict) and check.get("pass") is not True:
                counts = check.get("reasonCounts")
                why = ("; unresolved: " + ", ".join(f"{n} x {reason}" for reason, n in counts.items())) if isinstance(counts, dict) and counts else ""
                incomplete.append(f"width {label}: check {check.get('name')} {check.get('status') or 'failed'} without a checker-limit reason{why}")
        for section in width.get("sections") or []:
            if isinstance(section, dict) and section.get("status") not in ("pass", "skip", "missing"):
                incomplete.append(f"width {label}: section {section.get('slug')} {section.get('status')}")
        for row in width.get("slices") or []:
            if not isinstance(row, dict) or row.get("pass") is True:
                continue
            limit = slice_limit(row)
            if limit is None:
                why = f" ({row['reason']}; no checker-limit reason)" if row.get("status") == "unmeasurable" and row.get("reason") else ""
                verdict = row.get("status") or "failed"
                if verdict == "failed" and failed_reference_calibration(row) is not None:
                    verdict = "unmeasurable (the reference does not match itself)"
                incomplete.append(f"width {label}: slice offset {row.get('offset')} {verdict}{why}")
            else:
                limits.append({"row": f"slice@{label}:{row.get('offset')}", "width": width.get("width", key),
                               "offset": row.get("offset"), **limit})
        if len(incomplete) + len(limits) == before:
            incomplete.append(f"width {label}: failed without an attributable row")
    tier = TIER_INCOMPLETE if incomplete or not limits else TIER_LIMITS
    if tier == TIER_INCOMPLETE and not incomplete:
        incomplete.append("report did not pass and no checker-limit row explains it")
    not_measured = sorted({NOT_MEASURED[limit["reason"]] for limit in limits})
    return {"tier": tier, "checkerLimits": limits, "incompleteReasons": incomplete, "notMeasured": not_measured}


# --- splash: load-latency-driven ------------------------------------------------

_ALIGN_RE = re.compile(r"First-change alignment: ref offset \+(\d+), impl offset \+(\d+), comparing (\d+) aligned frames")
_FPS_RE = re.compile(r"FPS:\s*(\d+)")
_FAIL_ROW_RE = re.compile(r"^\|\s*f-(\d+)\s*\|\s*([0-9.]+)\s*\|\s*❌", re.MULTILINE)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _lifecycle(summary: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    if (not isinstance(summary, dict) or summary.get("status") != "captured" or summary.get("scanLimited")
            or summary.get("overlaysTruncated") or not isinstance(summary.get("overlays"), list)):
        return None
    overlays = [o for o in summary["overlays"] if isinstance(o, dict) and isinstance(o.get("selector"), str)]
    overlays.sort(key=lambda o: (_num(o.get("firstSeenMs")) or 0.0, o.get("rawOverlayIndex", 0)))
    return overlays


def _load_end_ms(path: Path) -> float | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        value = json.loads(raw) if isinstance(raw, str) else raw
        return _num(value["navigation"]["loadEventEndMs"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def splash_load_latency_limit(
    ref_dir: Path, impl_lifecycle_summary: Path | None, splash_dir: Path, wrapper_text: str,
) -> dict[str, Any] | None:
    """Limit receipt for a failing splash recording explained by load latency, or None.

    All must hold: both lifecycle captures are complete and list the same
    overlays in the same order; the splash overlay (first with an exit) exits
    on both sides, with exits and load events at least LOAD_LATENCY_MIN_DELTA_MS
    apart in the same direction; the failing aligned frames end at least
    SETTLED_TAIL_FRAMES before the arc does (the settled state matches) and
    span no more than the slower side's overlay exit; and no failing frame
    falls below SPLASH_FAIL_MIN_SSIM. It rules out nothing about what the
    splash shows while loading; that stays unmeasured.
    """
    return _evaluate_splash(ref_dir, impl_lifecycle_summary, splash_dir, wrapper_text)[0]


def splash_load_latency_failure(
    ref_dir: Path, impl_lifecycle_summary: Path | None, splash_dir: Path, wrapper_text: str,
) -> str:
    """The first condition that kept a splash row from a load-latency receipt ('' when it qualifies)."""
    return _evaluate_splash(ref_dir, impl_lifecycle_summary, splash_dir, wrapper_text)[1]


def _evaluate_splash(
    ref_dir: Path, impl_lifecycle_summary: Path | None, splash_dir: Path, wrapper_text: str,
) -> tuple[dict[str, Any] | None, str]:
    ref = _lifecycle(_read_json(ref_dir / "load-lifecycle-summary.json"))
    if not ref:
        return None, f"reference lifecycle summary missing or incomplete ({ref_dir / 'load-lifecycle-summary.json'})"
    impl = _lifecycle(_read_json(impl_lifecycle_summary)) if impl_lifecycle_summary else None
    if not impl:
        return None, (f"clone lifecycle summary missing or incomplete ({impl_lifecycle_summary}); run fast recon on "
                      "the clone first, or pass its load-lifecycle-summary.json")
    if [o["selector"] for o in ref] != [o["selector"] for o in impl]:
        return None, f"overlay sequences differ (reference {[o['selector'] for o in ref]} vs clone {[o['selector'] for o in impl]})"
    ref_splash = next((o for o in ref if _num(o.get("exitMs")) is not None), None)
    impl_splash = next((o for o in impl if _num(o.get("exitMs")) is not None), None)
    if not ref_splash or not impl_splash or ref_splash["selector"] != impl_splash["selector"]:
        missing = "reference" if not ref_splash else "clone" if not impl_splash else "different overlays"
        return None, f"no splash overlay exits on both sides (no exit on the {missing} side; a persistent cover is not a splash)"
    ref_exit, impl_exit = float(ref_splash["exitMs"]), float(impl_splash["exitMs"])
    ref_load = _load_end_ms(splash_dir / "splash-navigation-ref.txt")
    impl_load = _load_end_ms(splash_dir / "splash-navigation-impl.txt")
    if ref_load is None or impl_load is None:
        return None, "splash-navigation-{ref,impl}.txt has no load event time"
    align, fps = _ALIGN_RE.search(wrapper_text), _FPS_RE.search(wrapper_text)
    try:
        result = (splash_dir / "result.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, "splash result.txt is unreadable"
    fails = [(int(m.group(1)), float(m.group(2))) for m in _FAIL_ROW_RE.finditer(result)]
    if not align or not fps or not fails:
        return None, "wrapper has no first-change alignment/FPS line or the result lists no failing frames"
    first, aligned = int(align.group(1)) + 1, int(align.group(3))
    last = first + aligned - 1
    tail = last - max(frame for frame, _ in fails)
    span_ms = (max(frame for frame, _ in fails) - min(frame for frame, _ in fails) + 1) * 1000.0 / int(fps.group(1))
    receipt = {
        "overlaySequence": [o["selector"] for o in ref],
        "splashOverlay": ref_splash["selector"],
        "exitMs": {"ref": ref_exit, "impl": impl_exit},
        "loadEventEndMs": {"ref": ref_load, "impl": impl_load},
        "failingFrames": {"count": len(fails), "spanMs": round(span_ms, 1), "minSsim": min(ssim for _, ssim in fails)},
        "settledTailFrames": tail,
        "arcFrames": aligned,
    }
    why = _splash_receipt_failure(receipt)
    if why:
        return None, why
    return {"reason": REASON_LOAD_LATENCY, "receipt": receipt}, ""


def splash_receipt_holds(receipt: Any) -> bool:
    """True when a splash receipt's own numbers still satisfy the load-latency predicate."""
    return not _splash_receipt_failure(receipt)


def _splash_receipt_failure(receipt: Any) -> str:
    """The first predicate a splash receipt's numbers violate, or '' when they all hold."""
    if not isinstance(receipt, dict):
        return "receipt is not an object"
    sequence, splash = receipt.get("overlaySequence"), receipt.get("splashOverlay")
    exits, loads, fails = receipt.get("exitMs"), receipt.get("loadEventEndMs"), receipt.get("failingFrames")
    if not (isinstance(sequence, list) and sequence and splash in sequence
            and isinstance(exits, dict) and isinstance(loads, dict) and isinstance(fails, dict)):
        return "receipt is malformed"
    ref_exit, impl_exit = _num(exits.get("ref")), _num(exits.get("impl"))
    ref_load, impl_load = _num(loads.get("ref")), _num(loads.get("impl"))
    count, span_ms, min_ssim = _num(fails.get("count")), _num(fails.get("spanMs")), _num(fails.get("minSsim"))
    tail = _num(receipt.get("settledTailFrames"))
    if (ref_exit is None or impl_exit is None or ref_load is None or impl_load is None or count is None
            or count < 1 or span_ms is None or min_ssim is None or tail is None):
        return "receipt is missing numbers"
    exit_gap, load_gap = ref_exit - impl_exit, ref_load - impl_load
    if min(abs(exit_gap), abs(load_gap)) < LOAD_LATENCY_MIN_DELTA_MS:
        return (f"exit gap {exit_gap:.0f} ms / load gap {load_gap:.0f} ms: one is under "
                f"{LOAD_LATENCY_MIN_DELTA_MS} ms (ordinary jitter, not load latency)")
    if (exit_gap > 0) != (load_gap > 0):
        return f"exit gap {exit_gap:.0f} ms and load gap {load_gap:.0f} ms point in opposite directions"
    if tail < SETTLED_TAIL_FRAMES:
        return f"settled tail {tail:.0f} frames < {SETTLED_TAIL_FRAMES}: failing frames run to the end of the arc"
    if span_ms > max(ref_exit, impl_exit):
        return f"failing span {span_ms:.0f} ms exceeds the slower overlay exit ({max(ref_exit, impl_exit):.0f} ms)"
    if min_ssim < SPLASH_FAIL_MIN_SSIM:
        return (f"a failing frame has SSIM {min_ssim:.3f} < {SPLASH_FAIL_MIN_SSIM}: a different picture, "
                "not a different progress value")
    return ""


# --- click: network-latency-driven ----------------------------------------------

_BEACON_INITIATORS = frozenset({"beacon", "ping"})


def _asset_key(name: Any) -> str | None:
    """Query- and fragment-free file name of a resource URL; the identity of one asset on both sides."""
    if not isinstance(name, str) or not name:
        return None
    key = name.split("#", 1)[0].split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1].lower()
    return key or None


def _settled_equal(a: Any, b: Any) -> bool:
    """Settled open states match: rect within tolerance, same transform, opacity, backdrop filter and colour,
    the same styled ancestors, and the same full-viewport scrims (a dark layer that is a sibling, not an ancestor)."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    rect_a, rect_b = a.get("rect"), b.get("rect")
    if not isinstance(rect_a, dict) or not isinstance(rect_b, dict):
        return False
    for key in ("x", "y", "w", "h"):
        left, right = _num(rect_a.get(key)), _num(rect_b.get(key))
        if left is None or right is None or abs(left - right) > SETTLED_RECT_TOLERANCE_PX:
            return False
    opacity_a, opacity_b = _num(a.get("opacity")), _num(b.get("opacity"))
    if opacity_a is None or opacity_b is None or abs(opacity_a - opacity_b) > SETTLED_OPACITY_TOLERANCE:
        return False
    for key in ("chain", "scrims"):  # styled ancestors and full-viewport scrims, as sorted style strings
        mine, theirs = a.get(key), b.get(key)
        if not isinstance(mine, list) or not isinstance(theirs, list) or mine != theirs:
            return False
    return all(isinstance(a.get(key), str) and a.get(key) == b.get(key)
               for key in ("transform", "backdropFilter", "backdropColor"))


def _network_failed_condition(receipt: Any) -> tuple[str, str] | None:
    """The first condition a network receipt fails, as (key, detail); None when all hold.

    Per pair: both sides fetched the asset after the click, the decoded byte
    counts are equal and non-zero, and the settled open states are equal. At
    least one pair's reference fetch must outlast the clone's by
    NETWORK_MIN_DELTA_MS, and the failing frames must span no more than that
    slow fetch plus NETWORK_FRAME_SLACK_MS.
    """
    if not isinstance(receipt, dict) or not isinstance(receipt.get("pairs"), list) or not receipt["pairs"]:
        return "fetch-pairing", "no reference fetch is paired with a clone fetch"
    window: float | None = None
    for pair in receipt["pairs"]:
        if not isinstance(pair, dict) or not isinstance(pair.get("ref"), dict) or not isinstance(pair.get("impl"), dict):
            return "fetch-pairing", "a fetch pair is malformed"
        ref, impl = pair["ref"], pair["impl"]
        asset = pair.get("asset")
        ref_ms, impl_ms = _num(ref.get("durationMs")), _num(impl.get("durationMs"))
        ref_bytes, impl_bytes = _num(ref.get("decodedBytes")), _num(impl.get("decodedBytes"))
        if ref_ms is None or impl_ms is None:
            return "fetch-timing", f"{asset}: a fetch has no duration"
        if ref_bytes is None or ref_bytes <= 0 or ref_bytes != impl_bytes:
            return "byte-equality", f"{asset}: decoded bytes ref {ref.get('decodedBytes')} vs clone {impl.get('decodedBytes')}"
        settled = pair.get("settled")
        if not isinstance(settled, dict) or not _settled_equal(settled.get("ref"), settled.get("impl")):
            return "settled-open-state", f"{asset}: the settled open states differ"
        if ref_ms - impl_ms >= NETWORK_MIN_DELTA_MS:
            window = max(window or 0.0, ref_ms)
    if window is None:
        return "fetch-timing", f"no reference fetch outlasts the clone's by {NETWORK_MIN_DELTA_MS} ms"
    fails = receipt.get("failingFrames")
    count = _num(fails.get("count")) if isinstance(fails, dict) else None
    span_ms = _num(fails.get("spanMs")) if isinstance(fails, dict) else None
    if count is None or count < 1 or span_ms is None:
        return "failing-frame-window", "the result has no failing frame rows to place in the fetch window"
    if span_ms > window + NETWORK_FRAME_SLACK_MS:
        return "failing-frame-window", (
            f"failing frames span {span_ms:.0f} ms, past the {window:.0f} ms fetch plus {NETWORK_FRAME_SLACK_MS} ms slack"
        )
    return None


def network_receipt_holds(receipt: Any) -> bool:
    """True when a network receipt's pairs satisfy all three conditions and the failing frames sit in the fetch window."""
    return _network_failed_condition(receipt) is None


def _network_probe_receipt(probe: Any, failing_frames: dict[str, Any] | None) -> tuple[dict[str, Any] | None, tuple[str, str]]:
    """The receipt built from a click-fetch probe (None when the probe cannot pair every fetch) and its failed condition."""
    if not isinstance(probe, dict):
        return None, ("probe", "no click-fetch probe was saved")
    sides: dict[str, list[dict[str, Any]]] = {}
    settled: dict[str, dict[str, Any]] = {}
    for side in ("ref", "impl"):
        data = probe.get(side)
        if not isinstance(data, dict) or data.get("clicked") is not True:
            return None, ("probe", f"{side}: the click was not dispatched ({data.get('error') if isinstance(data, dict) else 'no data'})")
        if data.get("fetchesTruncated"):
            return None, ("probe", f"{side}: the fetch list was truncated")
        if not isinstance(data.get("fetches"), list) or not isinstance(data.get("settled"), list):
            return None, ("probe", f"{side}: the probe has no fetch or settled-state list")
        sides[side] = [f for f in data["fetches"] if isinstance(f, dict) and f.get("initiator") not in _BEACON_INITIATORS]
        settled[side] = {key: s for s in data["settled"] if isinstance(s, dict) and (key := _asset_key(s.get("asset")))}
    for side in ("ref", "impl"):
        if not sides[side]:
            return None, ("fetch-pairing", f"{side}: no fetch after the click")
    pairs: list[dict[str, Any]] = []
    for fetch in sides["ref"]:
        key = _asset_key(fetch.get("name"))
        matches = [f for f in sides["impl"] if _asset_key(f.get("name")) == key]
        if key is None or len(matches) != 1 or key not in settled["ref"] or key not in settled["impl"]:
            return None, ("fetch-pairing", f"{key or fetch.get('name')}: no single clone fetch with a settled state on both sides")
        counterpart = matches[0]
        pairs.append({
            "asset": key,
            "ref": {k: fetch.get(k) for k in ("startMs", "durationMs", "decodedBytes", "encodedBytes")},
            "impl": {k: counterpart.get(k) for k in ("startMs", "durationMs", "decodedBytes", "encodedBytes")},
            "settled": {"ref": settled["ref"][key], "impl": settled["impl"][key]},
        })
    frames = failing_frames if isinstance(failing_frames, dict) else {}
    receipt = {
        "selector": probe.get("selector"),
        "pairs": pairs,
        "failingFrames": {"count": frames.get("count"), "spanMs": frames.get("spanMs")},
    }
    return receipt, _network_failed_condition(receipt) or ("", "")


def network_latency_receipt(probe: Any, failing_frames: dict[str, Any] | None) -> dict[str, Any] | None:
    """Receipt that a failing click is explained by a lazily fetched asset's network time, or None.

    ``probe`` is the click-fetch probe: per side (``ref``/``impl``) the resource
    entries first requested after the click (``fetches``: name, initiator,
    durationMs, decodedBytes) and the settled open state of each fetched
    image (``settled``). Every non-beacon reference fetch needs exactly one
    clone fetch of the same asset, so a fetch the clone never makes is not
    excused; the pair conditions live in ``_network_failed_condition``.
    """
    if not isinstance(failing_frames, dict):
        return None
    receipt, failed = _network_probe_receipt(probe, failing_frames)
    return receipt if receipt is not None and not failed[0] else None


def network_probe_verdict(
    probe: Any, failing_frames: dict[str, Any] | None, arc_failure: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Which condition of the network-latency receipt held or failed for one click row.

    Evidence for the report only: it never counts as a limit. ``arc_failure``
    (``motion_receipts.click_arc_failure``) is recorded when the row failed on
    its arc verdict instead of on frame rows, with the arc gap in milliseconds
    next to the slowest paired fetch; neither is compared to a threshold here.
    """
    receipt, (condition, detail) = _network_probe_receipt(probe, failing_frames)
    verdict: dict[str, Any] = {"explained": receipt is not None and not condition}
    if condition:
        verdict["failedCondition"] = condition
        verdict["detail"] = detail
    pairs = receipt["pairs"] if receipt else []
    if pairs:
        verdict["fetches"] = [{"asset": p["asset"], "refMs": p["ref"].get("durationMs"), "implMs": p["impl"].get("durationMs"),
                               "decodedBytes": p["ref"].get("decodedBytes")} for p in pairs]
    if isinstance(failing_frames, dict):
        verdict["failingFrames"] = {"count": failing_frames.get("count"), "spanMs": failing_frames.get("spanMs")}
    if arc_failure:
        verdict["arcFailure"] = arc_failure
        slow = max((_num(p["ref"].get("durationMs")) or 0.0 for p in pairs), default=0.0)
        verdict["arcVsFetch"] = {"arcDeltaMs": arc_failure.get("deltaMs"), "slowestRefFetchMs": slow,
                                 "fetchPlusSlackMs": slow + NETWORK_FRAME_SLACK_MS}
    return verdict


# --- Fast QA tier + motion coverage -----------------------------------------------

COVERAGE_FAST_ONLY = "fast-qa-only"
COVERAGE_WITH_MOTION = "fast-qa+motion"


def with_motion(fast: dict[str, Any], motion: dict[str, Any] | None) -> dict[str, Any]:
    """Combine the Fast QA tier with motion-check coverage (``motion_receipts.motion_coverage``).

    Applicable motion checks that did not run, were unmeasurable, or failed
    without a validated receipt keep any Fast QA PASS or limit tier from
    completing: the result is INCOMPLETE. A Fast QA PASS whose motion rows are
    all covered by validated receipts becomes the limit tier. An INCOMPLETE
    Fast QA keeps its tier; the motion state is reported either way.
    """
    motion = motion if isinstance(motion, dict) else {}
    unresolved = [str(item) for item in motion.get("unresolved") or []]
    motion_limits = [limit for limit in motion.get("limits") or [] if isinstance(limit, dict)]
    evaluated = bool(motion.get("evaluated"))
    tier = fast["tier"]
    incomplete = list(fast.get("incompleteReasons") or [])
    limits = list(fast.get("checkerLimits") or [])
    if tier in (TIER_PASS, TIER_LIMITS):
        if unresolved:
            tier = TIER_INCOMPLETE
        elif motion_limits:
            tier = TIER_LIMITS
            limits += motion_limits
    if tier == TIER_INCOMPLETE:
        incomplete += unresolved
    not_measured = sorted({NOT_MEASURED[limit["reason"]] for limit in limits if limit.get("reason") in NOT_MEASURED})
    return {
        **fast,
        "tier": tier,
        "fastQaTier": fast["tier"],
        "coverage": COVERAGE_WITH_MOTION if evaluated else COVERAGE_FAST_ONLY,
        "coverageText": str(motion.get("text") or "Fast QA only; no applicable motion check was evaluated"),
        "checkerLimits": limits,
        "incompleteReasons": incomplete,
        "notMeasured": not_measured,
        "motionFamilies": motion.get("families") or {},
        "revalidationNeeded": motion.get("revalidationNeeded") or [],
    }
