"""Informational screenshot and motion summaries derived from existing evidence."""

from __future__ import annotations

import math
from typing import Any, TypeGuard

from ui_clone.fast import entry_survey
from ui_clone.fast.checker_limits import (
    acceptance_scope_eligible,
    failed_reference_calibration,
    passing_slice_agrees,
)
from ui_clone.fast.qa_browser import DEFAULT_VIEWPORT_HEIGHT

VISUAL_MEAN = 0.99
VISUAL_WORST = 0.95


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _number(value: Any) -> TypeGuard[int | float]:
    return type(value) in (int, float) and math.isfinite(value)


def _integer(value: Any) -> TypeGuard[int]:
    return type(value) is int and value >= 0


def _ratio(numerator: int, total: int, measured: int) -> float | None:
    return numerator / total if total and measured else None


def _rendered_slice(value: Any, *, unresolved: bool = False) -> dict[str, Any]:
    """Select the composite when declared and retain stale sample coverage."""
    row = _dict(value)
    rendered = _dict(row.get("rendered")) if "rendered" in row else row
    if "stale" in (_status(row), _status(rendered)):
        return {"status": "stale"}
    # Keep raw diagnostics in the source report. Neither a numeric score nor
    # a passing composite can restore an invalid observation.
    if unresolved or any(layer.get("unmeasurable") is True or str(layer.get("status", "")).lower() in {
        "unmeasurable", "not-run", "incomplete", "unknown", "error", "skip", "not-applicable", "not_applicable",
    } for layer in (row, rendered)):
        return {"status": "unmeasurable"}
    if failed_reference_calibration(row) is not None:
        return {"status": "unmeasurable", "selfCalibration": rendered.get("selfCalibration")}
    return rendered


def _rgb(rows: list[dict[str, Any]]) -> dict[str, Any]:
    measured = exact = 0
    pixels = differences = 0
    for row in rows:
        if _status(row) == "stale":
            continue
        item = _dict(row.get("rgbComparison"))
        total, changed = item.get("totalPixels"), item.get("changedPixels")
        delta = item.get("maxChannelDelta")
        if (item.get("status") != "compared" or not _integer(total) or total <= 0
                or not _integer(changed) or changed > total
                or type(item.get("identical")) is not bool
                or item["identical"] != (changed == 0) or not _integer(delta)
                or delta > 255 or (delta == 0) != (changed == 0)):
            continue
        measured += 1
        exact += int(changed == 0)
        pixels += total
        differences += changed
    return {"exact": exact, "measured": measured, "missing": len(rows) - measured,
            "exactRate": _ratio(exact, len(rows), measured),
            "pixels": {"compared": pixels, "changed": differences,
                       "matchRate": (pixels - differences) / pixels if pixels else None}}


def _ssim(rows: list[dict[str, Any]]) -> dict[str, Any]:
    values = [float(row["ssim"]) for row in rows
              if _status(row) != "stale" and _number(row.get("ssim")) and -1 <= row["ssim"] <= 1]
    return {"mean": math.fsum(values) / len(values) if values else None,
            "worst": min(values) if values else None, "samples": len(values),
            "missing": len(rows) - len(values)}


def _status(row: dict[str, Any]) -> str:
    status = str(row.get("status", "")).lower()
    if status == "stale":
        return "stale"
    if status in {"not-applicable", "not_applicable", "skip"}:
        return "notApplicable"
    if status in {"unmeasurable", "not-run", "incomplete", "unknown", "error"}:
        return "unknown"
    if status == "pass" or (not status and row.get("pass") is True):
        return "pass"
    if status == "fail" or (not status and row.get("pass") is False):
        return "fail"
    return "unknown"


def _counts(outcomes: list[str]) -> dict[str, Any]:
    counts = {status: outcomes.count(status) for status in
              ("pass", "fail", "unknown", "stale", "skipped")}
    measured = counts["pass"] + counts["fail"]
    total = len(outcomes)
    return {**counts, "total": total, "measured": measured,
            "passRate": _ratio(counts["pass"], total, measured)}


def _check_samples(row: dict[str, Any]) -> dict[str, Any]:
    entries = row.get("entries")
    if isinstance(entries, list):
        outcomes = []
        for item in entries:
            outcome = _dict(item).get("outcome")
            outcomes.append(outcome if outcome in {"pass", "fail", "stale"}
                            else "skipped" if outcome == "skip" else "unknown")
        if _status(row) == "stale":
            outcomes = ["stale"] * len(outcomes)
        return _counts(outcomes)
    checked, failures = row.get("checked"), row.get("failures")
    unresolved = _list(row.get("unresolved"))
    if _integer(checked) and isinstance(failures, list) and len(failures) <= checked:
        success = "unknown" if _status(row) == "unknown" and not unresolved else "pass"
        counts = _counts(["fail"] * len(failures) + [success] * (checked - len(failures))
                         + ["unknown"] * len(unresolved))
        if _status(row) == "stale":
            return _counts(["stale"] * counts["total"])
        return counts
    return _counts([])


def _unit(counts: dict[str, Any]) -> dict[str, Any]:
    """Use measured rows for agreement, keeping every requested row in coverage."""
    measured, total = counts["measured"], counts["total"]
    return {key: counts[key] for key in ("total", "measured", "pass", "fail", "unknown", "skipped", "stale")} | {
        "unmeasured": total - measured,
        "agreementAmongMeasured": counts["pass"] / measured if measured else None,
        "measuredFraction": measured / total if total else None,
        "status": ("different" if counts["fail"] else "unmeasured" if not measured
                   else "partial" if measured < total else "matched"),
    }


def _vertical_coverage(width: dict[str, Any], rows: list[dict[str, Any]], side: str,
                       height: float) -> tuple[dict[str, Any], list[float]]:
    """Subtract each viewport from the remaining strips, even when a stop moves back up."""
    positions: dict[int, float] = {}
    for item in _list(width.get("scrollObservations")):
        if _dict(item).get("side") != side:
            continue
        offset, landed = item.get("requestedOffset"), item.get("observedOffset")
        if not _integer(offset) or offset in positions or not _number(landed):
            raise ValueError("invalid or duplicate scroll observation")
        positions[offset] = landed
    assumed = 0
    gaps = [(0.0, height)]
    weights = []
    limit = max(0, height - DEFAULT_VIEWPORT_HEIGHT)
    for row in rows:
        offset = row["offset"]
        snap = _dict(row.get("scrollTakenOver")).get(side)
        if offset not in positions and "scrollTakenOver" not in row:
            assumed += 1
        start = positions.get(offset, snap if "scrollTakenOver" in row else min(offset, limit))
        if not _number(start) or start < -2 or start > limit + 2:
            raise ValueError("missing or invalid scroll position")
        if "scrollTakenOver" in row and (not _number(snap) or abs(start - snap) > 2):
            raise ValueError("conflicting scroll positions")
        end = start + DEFAULT_VIEWPORT_HEIGHT
        remaining = []
        added = 0.0
        for lo, hi in gaps:
            if start >= hi or end <= lo:
                remaining.append((lo, hi))
                continue
            added += min(hi, end) - max(lo, start)
            if lo < start:
                remaining.append((lo, start))
            if end < hi:
                remaining.append((end, hi))
        weights.append(added)
        gaps = remaining
    return {"coveredPx": math.fsum(weights), "gaps": [[lo, hi] for lo, hi in gaps],
            "assumedStops": assumed}, weights


def _coverage_mean(rows: list[dict[str, Any]], weights: list[float]) -> float:
    """Discount repeated viewport area. A score still describes the whole captured frame."""
    if len(set(weights)) == 1 and weights[0] > 0:
        return math.fsum(_rendered_slice(row)["ssim"] for row in rows) / len(rows)
    products = (_rendered_slice(row)["ssim"] * weight for row, weight in zip(rows, weights, strict=True))
    return math.fsum(products) / max(1, math.fsum(weights))


def _recorded_visual(report: dict[str, Any], key: str, width: dict[str, Any], checks: dict[str, Any],
                     scores: dict[str, Any]) -> dict[str, Any]:
    """Grade a recorded sweep at one width. A visual result never feeds completion."""
    from ui_clone.completion import health_checks_pass
    from ui_clone.fast.qa import heights_match

    rows = _list(width.get("slices"))
    heights = [width.get("docHeightRef"), width.get("docHeightImpl")]
    for field in ("grownDocHeights", "finalDocHeights"):
        if width.get(field) is not None:
            pair = _dict(width.get(field))
            heights.extend([pair.get("ref"), pair.get("impl")])
    # Mirror the producer's initial offsets and its one extension for a growing page.
    ends = [h for h in heights if _number(h) and h > 0]
    planned = (max(1, int(max(ends))) - 1) // DEFAULT_VIEWPORT_HEIGHT + 1 if len(ends) == len(heights) else None
    result: dict[str, Any] = {
        "status": "HOLD", "acceptanceEligible": False, "planned": planned, "measured": checks["measured"],
        "minMeanSsim": VISUAL_MEAN, "minWorstSsim": VISUAL_WORST,
        "meanSsim": scores["mean"], "coverageWeightedMeanSsim": None, "worstSsim": scores["worst"], "worstOffset": None,
    }
    scope = _dict(report.get("scope"))
    if (not acceptance_scope_eligible(report) or scope.get("diagnosticOnly") or scope.get("error")
            or width.get("band") is not False or str(width.get("width")) != key
            or width.get("width") not in scope["executedWidths"]):
        return {**result, "reason": "requires a final rendered width"}
    if not health_checks_pass(report.get("health")):
        return {**result, "reason": "health checks incomplete or failed"}
    if (width.get("scrollStatus") != "measured" or width.get("scrollIssue") or planned != len(rows)
            or any(not _integer(_dict(row).get("offset")) or row["offset"] != i * DEFAULT_VIEWPORT_HEIGHT
                   for i, row in enumerate(rows))):
        return {**result, "reason": "incomplete scroll coverage"}
    if (width.get("grownDocHeights") and rows[-1]["offset"] >= max(1, int(max(ends[:2])))
            and not width.get("finalDocHeights")):
        return {**result, "reason": "missing end of extended scroll sweep"}
    if (checks["measured"] != planned or scores["missing"]
            or any(_dict(_rendered_slice(row).get("rgbComparison")).get("status") == "size-mismatch" for row in rows)):
        return {**result, "reason": "missing, stale or unmeasurable screens"}
    worst = min(rows, key=lambda row: _rendered_slice(row)["ssim"])
    result["worstOffset"] = worst["offset"]
    repeat = _dict(_rendered_slice(worst).get("selfCalibration")).get("ssim")
    dom = worst.get("ssim")
    result["worstScreen"] = {
        "layer": "rendered" if "rendered" in worst else worst.get("layer", "slice"),
        "domSsim": dom if "rendered" in worst and _number(dom) and -1 <= dom <= 1 else None,
        "referenceRepeatSsim": repeat if _number(repeat) and -1 <= repeat <= 1 else None,
    }
    try:
        ref, weights = _vertical_coverage(width, rows, "reference", ends[-2])
        impl, _ = _vertical_coverage(width, rows, "implementation", ends[-1])
        result["verticalCoverage"] = {"reference": ref, "implementation": impl}
    except ValueError as exc:
        return {**result, "reason": str(exc)}
    if (width.get("heightPass") is not True or checks["fail"]
            or not all(heights_match(a, b) for a, b in zip(ends[::2], ends[1::2], strict=True))
            or not all(passing_slice_agrees(row, require_metrics=True) for row in rows)):
        return {**result, "status": "REVIEW", "reason": "height or slice checks disagree"}
    if width.get("grownDocHeights"):
        # A stop can clamp to the old bottom even when growth adds no new offset.
        last = _list(width.get("scrollObservations"))[-2:]
        for side, height in zip(("reference", "implementation"), ends[-2:], strict=True):
            landed = [item.get("observedOffset") for item in last if isinstance(item, dict)
                      and item.get("side") == side and item.get("requestedOffset") == rows[-1]["offset"]]
            if len(landed) != 1 or not _number(landed[0]) or landed[0] + DEFAULT_VIEWPORT_HEIGHT + 2 < height:
                return {**result, "reason": "last capture missed the grown page end"}
    result["coverageWeightedMeanSsim"] = _coverage_mean(rows, weights)
    if scores["mean"] < VISUAL_MEAN or scores["worst"] < VISUAL_WORST:
        return {**result, "status": "REVIEW", "reason": "SSIM below visual limits"}
    if result["coverageWeightedMeanSsim"] < VISUAL_MEAN:
        return {**result, "status": "REVIEW", "reason": "overlapping screens inflated the mean SSIM"}
    if planned == 1 or min(ref["coveredPx"], impl["coveredPx"]) < 1.5 * DEFAULT_VIEWPORT_HEIGHT:
        return {**result, "status": "SINGLE_SCREEN", "reason": "less than half a viewport of new content"}
    return {**result, "status": "PASS", "reason": "all planned screens matched"}


def _criteria(report: dict[str, Any], settled: dict[str, Any], motion_widths: dict[str, Any],
              family_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Different units cannot be averaged. A scoped result never upgrades completion."""
    screens: dict[str, Any] = {}
    interactions: dict[str, Any] = {}
    timing: dict[str, Any] = {}
    missing_scroll = []
    for width, raw in _dict(report.get("widths")).items():
        key = str(width)
        data = _dict(raw)
        if data.get("scrollStatus") == "unmeasurable":
            missing_scroll.append(key)
        outcomes, exact = [], []
        unresolved = entry_survey.entry_state(data, _dict(report.get("scope"))) == "unresolved"
        for sample in _list(data.get("slices")):
            # A missing composite cannot use the DOM-only capture as its substitute.
            rendered = _rendered_slice(sample, unresolved=unresolved)
            ssim = rendered.get("ssim")
            state = _status(rendered)
            comparable = _number(ssim) and -1 <= ssim <= 1
            rgb = _rgb([rendered])
            if state == "stale":
                outcomes.append("stale")
                exact.append("stale")
                continue
            outcomes.append(state if comparable and state in ("pass", "fail") else "unknown")
            exact.append("unknown" if not rgb["measured"] else "pass" if rgb["exact"] else "fail")
        screens[key] = {"sliceChecks": _unit(_counts(outcomes)), "rgbIdentity": _unit(_counts(exact))}
        visual = _recorded_visual(report, key, data, screens[key]["sliceChecks"], settled[key]["ssim"])
        visual["recordedStatus"] = visual["status"]
        inputs = _dict(report.get("implementationInputs"))
        if visual["status"] != "HOLD" and (report.get("visualInputsCurrent") is not True
                or inputs.get("error") or not _dict(inputs.get("files"))):
            visual.update(status="HOLD", reason="implementation inputs changed or could not be verified")
        if data.get("band") is not True:
            screens[key]["visual"] = visual
        checks = motion_widths[key]["checks"]
        interactions[key] = {}
        for name, label in (("transition-fires", "hover"), ("reveal-trigger", "reveal")):
            rows = [c for c in checks if c["name"] == name]
            unit = _unit(rows[0]["samples"] if len(rows) == 1 else _counts([]))
            unit["checkStatus"] = rows[0]["status"] if len(rows) == 1 else "unknown"
            if unit["status"] == "matched" and unit["checkStatus"] != "pass":
                unit["status"] = "partial"
            interactions[key][label] = unit
            if label == "hover":
                meta = rows[0]["timing"] if len(rows) == 1 else {}
                matched, failed = meta.get("matched", 0), meta.get("fail", 0)
                timing[key] = _unit({
                    **unit, "pass": matched, "fail": failed, "measured": matched + failed,
                    "unknown": unit["total"] - unit["skipped"] - unit["stale"] - matched - failed,
                })

    review = _dict(report.get("motionReview"))
    declared = review.get("declared")
    rows = [_dict(row) for row in _list(review.get("rows"))]
    valid = (review.get("plan") == "declared" and _integer(declared) and declared > 0
             and declared == len(rows) and all(isinstance(r.get("id"), str) and r["id"] for r in rows)
             and len({r["id"] for r in rows}) == len(rows))
    audits = _unit(_counts([
        "fail" if r.get("status") == "different" else
        "pass" if r.get("status") == "observed" and r.get("clock") == r.get("wheel") == "observed"
        and _integer(r.get("requested")) and r["requested"] > 0
        and all(_integer(r.get(k)) and r[k] == r["requested"] for k in ("exact", "measured", "referenceExact"))
        else "unknown" for r in rows
    ] if valid else []))
    required = [str(w) for w in _list(_dict(report.get("scope")).get("requiredRenderedWidths"))]
    return {
        "screen": {"widths": screens,
                   "scrollPosition": next((r["status"] for r in family_rows if r["family"] == "scroll"), "unknown")},
        "timing": {"hoverMetadata": timing, "savedInputAudits": audits,
                   "introVideo": next((r["status"] for r in family_rows if r["family"] == "splash"), "unknown")},
        "interaction": {"widths": interactions},
        "coverage": {"requiredRenderedWidths": required, "missingRenderedWidths": [
            w for w in required if w not in screens or not screens[w]["sliceChecks"]["measured"]
        ], "unmeasurableScrollWidths": missing_scroll, "declaredTargets": declared if valid else None,
            "targetPlan": "declared" if valid else "absent" if review.get("plan") in (None, "absent") else "invalid",
            "siteCoverage": "unknown", "wholeCloneCertified": False},
    }


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    """Separate units and missing evidence without changing acceptance decisions.

    Screenshot SSIM retains the producer's processed-image metric. RGB identity
    uses its original-size, pre-mask receipt. Settled captures can contain an
    independently advancing carousel, so these values do not prove phase parity.
    Motion families require the caller's freshly rederived completion evidence.
    """
    settled: dict[str, Any] = {}
    motion_widths: dict[str, Any] = {}
    for width, raw in _dict(report.get("widths")).items():
        width_report = _dict(raw)
        state = entry_survey.entry_state(width_report, _dict(report.get("scope")))
        rows = [_rendered_slice(value, unresolved=state == "unresolved")
                for value in _list(width_report.get("slices"))]
        calibration = [_dict(row.get("selfCalibration")) for row in rows]
        settled[str(width)] = {"samples": len(rows), "rgb": _rgb(rows), "ssim": _ssim(rows),
                               "referenceRgb": _rgb(calibration),
                               "referenceSsim": _ssim(calibration)}
        if state is not None:
            entries = [c for c in _list(width_report.get("checks")) if _dict(c).get("name") == "entry-button"]
            cover = entries[0].get("cover") if len(entries) == 1 and _status(entries[0]) != "stale" else None
            settled[str(width)]["entry"] = {"state": state, "coverSsim": _ssim([_rendered_slice(cover)])["mean"]}
        checks = []
        for value in _list(width_report.get("checks")):
            row = _dict(value)
            if row.get("name") not in {"reveal-trigger", "transition-fires"}:
                continue
            samples = _check_samples(row)
            check: dict[str, Any] = {"name": row["name"], "status": _status(row), "samples": samples}
            if row["name"] == "transition-fires":
                # A skipped probe can be non-blocking without verifying any transition.
                if not samples["measured"] and check["status"] == "pass":
                    check["status"] = "unknown"
                timing = {"matched": 0, "partial": 0, "fail": 0, "unmeasured": 0}
                for candidate in _list(row.get("entries")):
                    entry = _dict(candidate)
                    if check["status"] == "stale" or entry.get("outcome") not in ("pass", "fail"):
                        continue
                    state = _dict(entry.get("coverage")).get("timing")
                    timing[state if state in ("matched", "partial", "fail") else "unmeasured"] += 1
                check.update(timing=timing, trajectory="not-measured")
            checks.append(check)
        motion_widths[str(width)] = {"checks": checks}
    families = _dict(_dict(report.get("completion")).get("motionFamilies"))
    family_rows = [{"family": str(name), "status": _status(_dict(row)),
                    "sourceStatus": _dict(row).get("status", "unknown"),
                    "applicable": _dict(row).get("applicable")}
                   for name, row in families.items()]
    family_counts = {status: sum(row["status"] == status for row in family_rows)
                     for status in ("pass", "fail", "unknown", "stale", "notApplicable")}
    return {"schemaVersion": 1, "informationalOnly": True,
            "criteria": _criteria(report, settled, motion_widths, family_rows),
            "settled": {"widths": settled},
            "motion": {"families": {"counts": family_counts, "rows": family_rows},
                       "widths": motion_widths}}


def _decimal(value: Any) -> str:
    return repr(value) if value is not None else "unmeasured"


def visual_lines(summary: dict[str, Any]) -> list[str]:
    lines = []
    for key, measures in summary["criteria"]["screen"]["widths"].items():
        visual = measures.get("visual")
        if visual is None:
            continue
        planned = visual["planned"] if visual["planned"] is not None else "?"
        scores = ""
        if visual["worstOffset"] is not None:
            weighted = visual.get("coverageWeightedMeanSsim")
            extra = f", overlap-adjusted {weighted}" if weighted is not None and weighted != visual["meanSsim"] else ""
            scores = (f", SSIM mean {visual['meanSsim']}{extra}, worst {visual['worstSsim']} "
                      f"at {visual['worstOffset']} px")
            worst = _dict(visual.get("worstScreen"))
            if worst.get("domSsim") is not None:
                scores += f", DOM {worst['domSsim']}"
            if worst.get("referenceRepeatSsim") is not None:
                scores += f", reference repeat {worst['referenceRepeatSsim']}"
        for side, coverage in visual.get("verticalCoverage", {}).items():
            gaps = coverage["gaps"]
            if gaps:
                lo, hi = gaps[0]
                scores += f", {side} missed {lo:g}–{hi:g} px"
                if len(gaps) > 1:
                    scores += f" (+{len(gaps) - 1} more)"
        lines.append(f"- VISUAL {visual['status']} at {key} px — {visual['measured']}/{planned} settled screens"
                     f"{scores} ({visual['reason']}). Static comparison only.")
    return lines


def criteria_lines(summary: dict[str, Any]) -> list[str]:
    criteria = summary.get("criteria")
    if not criteria:
        return []

    def detail(unit: dict[str, Any]) -> str:
        matches = f"{unit['pass']}/{unit['measured']} matched" if unit["measured"] else "unmeasured"
        coverage = f"{unit['measured']}/{unit['total']} measured" if unit["total"] else "no sample count"
        return f"{matches}, {coverage}, {unit['unmeasured']} unmeasured"

    screen, timing, coverage = criteria["screen"], criteria["timing"], criteria["coverage"]
    lines = ["### Independent success criteria", "",
             "Agreement uses measured samples. Coverage includes skipped, stale and unresolved samples.", ""]
    lines.extend(visual_lines(summary))
    for key, measures in screen["widths"].items():
        actions = criteria["interaction"]["widths"][key]
        lines.extend([
            f"- Screen at {key} px — slice checks {detail(measures['sliceChecks'])}. "
            f"RGB identity {detail(measures['rgbIdentity'])}.",
            f"- Interaction at {key} px — hover {detail(actions['hover'])}. Reveal {detail(actions['reveal'])}.",
            f"- Hover timing metadata at {key} px — {detail(timing['hoverMetadata'][key])}.",
        ])
    lines += [
        f"- Timing — intro video {timing['introVideo']}. Saved input audits {detail(timing['savedInputAudits'])}. "
        f"Position-aligned scroll ({screen['scrollPosition']}) provides no wall-clock verdict.",
        f"- Coverage — target plan {coverage['targetPlan']}. Site coverage unknown. "
        f"Missing rendered widths {coverage['missingRenderedWidths']}. "
        f"Unmeasurable scroll widths {coverage['unmeasurableScrollWidths']}.", "",
    ]
    return lines


def markdown(summary: dict[str, Any]) -> list[str]:
    """Render each unit with an explicit measured denominator and unknown count."""
    lines = ["## Fidelity measurements", "",
             "Informational measurements. Screenshot and motion results use separate units. "
             "Whole-clone completion follows the required checks.", ""]
    lines.extend(criteria_lines(summary))
    for width, row in _dict(_dict(summary.get("settled")).get("widths")).items():
        rgb, ssim = row["rgb"], row["ssim"]
        if "entry" in row:
            entry = row["entry"]
            lines.append(f"- Width {width}, entry — {entry['state']}, cover SSIM {_decimal(entry['coverSsim'])}.")
        lines.append(f"- Width {width}, settled screenshots — RGB exact {rgb['exact']}/{row['samples']}; "
                     f"measured {rgb['measured']}, missing {rgb['missing']}; "
                     f"SSIM mean {_decimal(ssim['mean'])}, worst {_decimal(ssim['worst'])} "
                     f"({ssim['samples']} measured, {ssim['missing']} missing).")
        pixels = rgb["pixels"]
        lines.append(f"  - Compared RGB pixels — {pixels['changed']} changed out of {pixels['compared']}, "
                     f"match fraction {_decimal(pixels['matchRate'])}.")
    lines += ["", "Screenshot SSIM follows the producer's image processing. RGB identity is measured "
              "before masks and resizing. Exact samples do not certify the motion between them. "
              "Independently advancing media can differ in phase.", ""]
    motion = _dict(summary.get("motion"))
    families = _dict(motion.get("families"))
    rows = _list(families.get("rows"))
    if rows:
        lines.append("Motion families — " + ", ".join(f"{row['family']} {row['status']}" for row in rows) + ".")
    else:
        lines.append("Motion families — unmeasured.")
    for width, entry in _dict(motion.get("widths")).items():
        for check in entry["checks"]:
            counts = check["samples"]
            lines.append(f"- Width {width}, {check['name']} — {check['status']}; "
                         f"samples {counts['pass']} pass, {counts['fail']} fail, "
                         f"{counts['unknown']} unknown, {counts['stale']} stale, "
                         f"{counts['skipped']} skipped; {counts['measured']}/{counts['total']} measured.")
            if check["name"] == "transition-fires":
                timing = check.get("timing")
                if timing:
                    lines.append(f"  - Hover timing metadata — {timing['matched']} matched, "
                                 f"{timing['fail']} failed, {timing['partial']} partial, "
                                 f"{timing['unmeasured']} unmeasured.")
                lines.append("  - Hover endpoints only for visual values, intermediate frames unmeasured.")
    lines.append("")
    return lines
