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
import re
from pathlib import Path
from typing import Any

TIER_PASS = "PASS"
TIER_LIMITS = "PASS_WITH_CHECKER_LIMITS"
TIER_INCOMPLETE = "INCOMPLETE"

REASON_BASELINE_OUTLIER = "reference-baseline-outlier"
REASON_LOAD_LATENCY = "load-latency-driven"

# What each reason leaves unmeasured; copied into reports so acceptance wording is explicit.
NOT_MEASURED = {
    REASON_BASELINE_OUTLIER: "pixels against the first reference capture (it differs from every independent reload)",
    REASON_LOAD_LATENCY: "splash progress-phase timing and content (the progress is driven by real asset loading)",
}

MIN_RELOADS = 2  # fewer reloads cannot show that the baseline is the odd one out
LOAD_LATENCY_MIN_DELTA_MS = 500  # exit and load-event gaps below this are ordinary jitter
SETTLED_TAIL_FRAMES = 30  # trailing aligned frames that must all pass (0.5 s at 60 fps)
SPLASH_FAIL_MIN_SSIM = 0.5  # a failing frame below this is a different picture, not a different progress value


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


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
    if len(samples) < MIN_RELOADS or len(samples) != requested:
        return None
    for sample in samples:
        clone_diff, clone_ssim = _num(sample.get("cloneDiff")), _num(sample.get("cloneSsim"))
        baseline_diff, baseline_ssim = _num(sample.get("baselineDiff")), _num(sample.get("baselineSsim"))
        if clone_diff is None or clone_ssim is None or baseline_diff is None or baseline_ssim is None:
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
    return False


def slice_limit(row: dict[str, Any]) -> dict[str, Any] | None:
    """Validated limit of a noise-bound slice row; None when it carries no receipt that holds."""
    if row.get("status") != "noise-bound" or row.get("reason"):
        return None
    stored = row.get("checkerLimit")
    if not isinstance(stored, dict) or not validate_limit(stored):
        return None
    return {"reason": stored["reason"], "receipt": stored["receipt"]}


def completion_tier(report: dict[str, Any]) -> dict[str, Any]:
    """Tier for a fast-qa report, derived only from its stored rows.

    The hook calls this again rather than trusting the stored ``completion``
    block, so a limit counts only while its receipt and its row agree.
    """
    limits: list[dict[str, Any]] = []
    incomplete: list[str] = []
    if report.get("pass") is True:
        return {"tier": TIER_PASS, "checkerLimits": [], "incompleteReasons": [], "notMeasured": []}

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
        incomplete += [f"GPU {g.get('selector')}: {g.get('verdict')}" for g in gpu
                       if not isinstance(g, dict) or g.get("verdict") not in ("pass", "skip")]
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
                incomplete.append(f"width {label}: check {check.get('name')} {check.get('status') or 'failed'} without a checker-limit reason")
        for section in width.get("sections") or []:
            if isinstance(section, dict) and section.get("status") not in ("pass", "skip", "missing"):
                incomplete.append(f"width {label}: section {section.get('slug')} {section.get('status')}")
        for row in width.get("slices") or []:
            if not isinstance(row, dict) or row.get("pass") is True:
                continue
            limit = slice_limit(row)
            if limit is None:
                incomplete.append(f"width {label}: slice offset {row.get('offset')} {row.get('status') or 'failed'}")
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
    ref = _lifecycle(_read_json(ref_dir / "load-lifecycle-summary.json"))
    impl = _lifecycle(_read_json(impl_lifecycle_summary)) if impl_lifecycle_summary else None
    if not ref or not impl or [o["selector"] for o in ref] != [o["selector"] for o in impl]:
        return None
    ref_splash = next((o for o in ref if _num(o.get("exitMs")) is not None), None)
    impl_splash = next((o for o in impl if _num(o.get("exitMs")) is not None), None)
    if not ref_splash or not impl_splash or ref_splash["selector"] != impl_splash["selector"]:
        return None
    ref_exit, impl_exit = float(ref_splash["exitMs"]), float(impl_splash["exitMs"])
    ref_load = _load_end_ms(splash_dir / "splash-navigation-ref.txt")
    impl_load = _load_end_ms(splash_dir / "splash-navigation-impl.txt")
    if ref_load is None or impl_load is None:
        return None
    exit_gap, load_gap = ref_exit - impl_exit, ref_load - impl_load
    if min(abs(exit_gap), abs(load_gap)) < LOAD_LATENCY_MIN_DELTA_MS or (exit_gap > 0) != (load_gap > 0):
        return None
    align, fps = _ALIGN_RE.search(wrapper_text), _FPS_RE.search(wrapper_text)
    try:
        result = (splash_dir / "result.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    fails = [(int(m.group(1)), float(m.group(2))) for m in _FAIL_ROW_RE.finditer(result)]
    if not align or not fps or not fails:
        return None
    first, aligned = int(align.group(1)) + 1, int(align.group(3))
    last = first + aligned - 1
    tail = last - max(frame for frame, _ in fails)
    span_ms = (max(frame for frame, _ in fails) - min(frame for frame, _ in fails) + 1) * 1000.0 / int(fps.group(1))
    min_ssim = min(ssim for _, ssim in fails)
    if tail < SETTLED_TAIL_FRAMES or span_ms > max(ref_exit, impl_exit) or min_ssim < SPLASH_FAIL_MIN_SSIM:
        return None
    return {
        "reason": REASON_LOAD_LATENCY,
        "receipt": {
            "overlaySequence": [o["selector"] for o in ref],
            "splashOverlay": ref_splash["selector"],
            "exitMs": {"ref": ref_exit, "impl": impl_exit},
            "loadEventEndMs": {"ref": ref_load, "impl": impl_load},
            "failingFrames": {"count": len(fails), "spanMs": round(span_ms, 1), "minSsim": min_ssim},
            "settledTailFrames": tail,
            "arcFrames": aligned,
        },
    }
