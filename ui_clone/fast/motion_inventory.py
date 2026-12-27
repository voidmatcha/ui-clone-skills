"""Reference motion leads and independent, explicitly requested trajectory audits.

A CSS declaration is not a transition. A start event is not a visual comparison.
Only the reference-side plan supplies a target denominator. Nothing here can
promote or demote the canonical QA tier.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

Record = dict[str, Any]
MAX_TARGETS = 64
MAX_EVENTS = 384


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _read(path: Path, limit: int = 4_000_000) -> Record:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f"missing or invalid {path.name}")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"invalid {path.name}")
    return data


def collect(reference: str, motion: Any, sweeps: Record) -> Record:
    """Preserve discovery windows separately. Element IDs are document-local."""
    source = motion if isinstance(motion, dict) else {}
    windows = []
    for label, raw in {"load": source.get("starts"), **sweeps}.items():
        entry = raw if isinstance(raw, dict) else {}
        events, writes = entry.get("events"), entry.get("writes")
        valid = isinstance(events, list) and isinstance(writes, list)
        limited = (
            entry.get("dropped") != 0
            or entry.get("writesLimited") is not False
            or bool(entry.get("truncated"))
            or len(_list(events)) > MAX_EVENTS
            or len(_list(writes)) > 128
        )
        groups: dict[tuple[Any, ...], Record] = {}
        for channel, items in (
            ("start", _list(events)[:MAX_EVENTS]),
            ("write", _list(writes)[:128]),
        ):
            for row in items:
                if not isinstance(row, dict):
                    valid = False
                    continue
                target, ms, node = row.get("target"), row.get("ms"), row.get("id")
                kind = row.get("kind") if channel == "start" else "style-write"
                name, pseudo = row.get("name", ""), row.get("pseudo", "")
                if (
                    not isinstance(target, str)
                    or not target
                    or type(node) is not int
                    or node < 1
                    or not isinstance(name, str)
                    or not isinstance(pseudo, str)
                    or not isinstance(ms, int | float)
                    or isinstance(ms, bool)
                    or ms < 0
                    or ms > 2**53
                    or not math.isfinite(ms)
                    or (channel == "start" and kind not in ("transitionrun", "animationstart"))
                ):
                    valid = False
                    continue
                limited |= bool(row.get("shortened")) or len(target) > 384
                key = (node, kind, name, pseudo)
                group = groups.setdefault(
                    key,
                    dict(
                        id=node,
                        target=target[:384],
                        kind=kind,
                        name=name[:128],
                        pseudo=pseudo[:80],
                        firstMs=ms,
                        count=0,
                    ),
                )
                group["count"] += 1
        windows.append(
            {
                "window": label,
                "status": "unavailable" if not valid else "partial" if limited else "recorded",
                "starts": sum(g["count"] for g in groups.values() if g["kind"] != "style-write"),
                "inlineTargets": sum(g["kind"] == "style-write" for g in groups.values()),
                "signals": list(groups.values()),
            }
        )
    hints = {
        name: len(_list(source.get(name)))
        for name in (
            "transitions",
            "intersectionObservers",
            "waapi",
            "sliders",
            "scrollTrigger",
            "scrollTimelines",
        )
    }
    return {
        "schemaVersion": 1,
        "reference": reference,
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "windows": windows,
        "declarationsAndLeads": hints,
    }


def _viewport_differences(rows: list[Record]) -> Record | None:
    """Locate stable viewport differences, including those outside an exact subject."""
    mismatches = []
    for row in rows:
        comp = row["comparison"]
        ac = comp["pairs"]["ac"]
        if not comp["pairs"]["ab"]["ae"] and ac["ae"]:
            mismatches.append((row["ms"], ac, bool((comp.get("crop") or {}).get("exact"))))
    if not mismatches:
        return None
    ms, peak, _ = max(mismatches, key=lambda item: item[1]["ae"])
    return dict(
        frames=len(mismatches),
        firstMs=mismatches[0][0],
        lastMs=mismatches[-1][0],
        exactCropFrames=sum(item[2] for item in mismatches),
        peakMs=ms,
        peakPixels=peak["ae"],
        peakBounds=peak["bbox"],
    )


def _audit(folder: Path, spec: Record, reference: str, candidate: str) -> Record:
    """Read only fixed files in an explicitly declared diagnostic directory."""
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError("audit directory cannot be a symlink")
    request = _read(folder / "request.json")
    report = _read(folder / "motion.json", 32_000_000)
    capture = folder / "capture.json"
    if (
        request.get("reference") != reference
        or request.get("candidate") != candidate
        or not candidate
        or candidate == reference
        or request.get("options") != spec["options"]
        or request.get("inputs") != spec.get("inputs")
        or any(
            report.get(k) != request.get(k) for k in ("reference", "candidate", "options", "inputs")
        )
        or report.get("driver") != "input-audit"
        or report.get("diagnosticOnly") is not True
        or report.get("acceptanceEligible") is not False
    ):
        raise ValueError("audit scope mismatch")
    if capture.is_symlink() or not capture.is_file() or capture.stat().st_size > 64_000_000:
        raise ValueError("missing or invalid capture")
    raw = capture.read_bytes()
    if hashlib.sha256(raw).hexdigest() != report.get("captureSha256"):
        raise ValueError("capture digest mismatch")
    data = json.loads(raw)
    if not isinstance(data, dict) or any(
        data.get(k) != request[k] for k in ("reference", "candidate", "options")
    ):
        raise ValueError("capture settings mismatch")
    # Regrade original images and input receipts. Stored outcome labels or a
    # capture digest alone cannot establish that every PNG still exists.
    from ui_clone.fast import input_audit
    from ui_clone.fast.motion import validate_options

    options = request["options"]
    validate_options(
        mode="scroll-action",
        driver="input-audit",
        transport="native",
        start_px=options["startPx"],
        end_px=options["endPx"],
        via_px=options.get("viaPx"),
        width=options["width"],
        height=options["height"],
        duration_ms=options["durationMs"],
        ready_wait_ms=options["readyWaitMs"],
        selector=options["selector"],
    )
    times = input_audit.schedule(options["durationMs"], options["stepMs"])
    for side in "abc":
        for i in range(len(times)):
            frame = folder / f"clock-{side}-{i}.png"
            if frame.is_symlink() or not frame.is_file() or frame.stat().st_size > 180_000_000:
                raise ValueError("missing or invalid frame")
    checked = input_audit.summarize(data, request, folder)
    clock, wheel = checked["clock"], checked["wheel"]
    stored = report["clock"]["rows"]
    if len(stored) != len(times) or len(clock["rows"]) != len(times):
        raise ValueError("frame count mismatch")
    for saved, fresh in zip(stored, clock["rows"], strict=True):
        if saved["comparison"]["sha256"] != fresh["comparison"]["sha256"]:
            raise ValueError("frame digest mismatch")
    states = (clock["status"], wheel["status"])
    if not all(s in ("different", "observed", "unmeasurable") for s in states):
        raise ValueError("invalid audit outcome")
    exact, measured, requested = (clock[k] for k in ("exact", "measured", "requested"))
    if requested != len(times) or not 0 <= exact <= measured <= requested:
        raise ValueError("invalid frame counts")
    complete = (
        states == ("observed", "observed")
        and 0 < exact == measured == requested
        and clock.get("referenceExact") == requested
    )
    status = "different" if "different" in states else "observed" if complete else "unresolved"
    return dict(
        status=status,
        clock=states[0],
        wheel=states[1],
        exact=exact,
        measured=measured,
        requested=requested,
        referenceExact=clock.get("referenceExact"),
        source="saved-capture",
        viewportDifferences=_viewport_differences(clock["rows"]),
    )


def _same_site_page(left: Any, right: Any) -> bool:
    """Whether two addresses differ only in http/https, a leading www. or a final slash, as after a redirect."""
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    one, two = (re.sub(r"^https?://(www\.)?", "", url).rstrip("/") for url in (left, right))
    return bool(one) and one == two


def review(folder: Path, report: Record) -> Record:
    """Show gaps without deriving the expected interactions from the clone."""
    ref = report.get("refUrl")
    # Recon records the address that the page redirected to, while QA may have been given the original one.
    with contextlib.suppress(OSError, ValueError, AttributeError, RecursionError):
        recorded = _read(folder / "motion-inventory.json").get("reference")
        ref = recorded if _same_site_page(recorded, ref) else ref
    summary: Record = {
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "siteCoverage": "unknown",
        "currentBuildVerified": False,
        "discovery": "unavailable",
        "plan": "absent",
        "declared": None,
        "observed": 0,
        "different": 0,
        "unresolved": 0,
        "rows": [],
    }
    try:
        inventory = _read(folder / "motion-inventory.json")
        windows = inventory["windows"]
        if (
            ref
            and inventory.get("reference") == ref
            and inventory.get("schemaVersion") == 1
            and isinstance(windows, list)
            and windows
            and all(
                isinstance(w, dict)
                and type(w.get("starts")) is int
                and type(w.get("inlineTargets")) is int
                and w["starts"] >= 0
                and w["inlineTargets"] >= 0
                for w in windows
            )
        ):
            statuses = [w.get("status") for w in windows]
            discovery = (
                "recorded"
                if all(s == "recorded" for s in statuses)
                else "partial"
                if any(s in ("recorded", "partial") for s in statuses)
                else "unavailable"
            )
            summary.update(
                starts=sum(w["starts"] for w in windows),
                inlineTargets=sum(w["inlineTargets"] for w in windows),
                discovery=discovery,
            )
    except (OSError, ValueError, KeyError, RecursionError):
        pass
    try:
        draft = _read(folder / "motion-targets.draft.json")
        if (ref and draft.get("reference") == ref and draft.get("schemaVersion") == 1
                and isinstance(draft.get("candidates"), list) and type(draft.get("omittedGroups")) is int):
            summary.update(draftCandidates=len(draft["candidates"]), omittedGroups=draft["omittedGroups"])
    except (OSError, ValueError, RecursionError):
        pass
    plan = folder / "motion-targets.json"
    if not plan.exists() and not plan.is_symlink():
        return summary
    try:
        data = _read(plan)
        targets = data.get("targets")
        if (
            not ref
            or data.get("reference") != ref
            or not isinstance(targets, list)
            or not 1 <= len(targets) <= MAX_TARGETS
        ):
            raise ValueError("invalid reference plan")
        seen: set[str] = set()
        rows = []
        for target in targets:
            key = target["id"]
            if (
                not isinstance(key, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", key)
                or key in seen
                or not isinstance(target.get("trigger"), str)
                or not target["trigger"].strip()
            ):
                raise ValueError("invalid or duplicate target")
            seen.add(key)
            row = {"id": key, "trigger": target["trigger"][:80], "status": "unresolved"}
            if target["trigger"] == "scroll-input":
                try:
                    options = target["options"]
                    if not isinstance(options, dict) or not isinstance(
                        options.get("selector"), str
                    ):
                        raise ValueError("missing selector")
                    if report.get("widths") and str(options["width"]) not in report["widths"]:
                        raise ValueError("width outside QA scope")
                    row.update(
                        _audit(
                            folder / "motion-audits" / key, target, ref, report.get("implUrl", "")
                        )
                    )
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    RecursionError,
                    AttributeError,
                    ArithmeticError,
                    IndexError,
                ):
                    row["reason"] = "missing, invalid or unmatched input audit"
            else:
                row["reason"] = "requires separate trajectory review"
            rows.append(row)
        summary.update(plan="declared", declared=len(rows), rows=rows)
        for row in rows:
            summary[row["status"]] += 1
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        summary["plan"] = "invalid"
    return summary


def disclosure(report: Record) -> str:
    review_row = report.get("motionReview") or {}
    families = (report.get("completion") or {}).get("motionFamilies") or {}
    coverage = (
        "no separate motion families evaluated" if not families else "see scoped family outcomes"
    )
    discovery = review_row.get("discovery", "unavailable")
    signals = (
        f" ({review_row['starts']} starts, {review_row['inlineTargets']} inline targets across windows)"
        if discovery != "unavailable"
        else ""
    )
    prefix = f"Motion review — {coverage}. Discovery {discovery}{signals}."
    expected = review_row.get("declared")
    if expected is None:
        hint = (
            f" Review motion-targets.draft.json ({review_row['draftCandidates']} candidates, "
            f"{review_row['omittedGroups']} groups omitted)."
            if review_row.get("draftCandidates") else ""
        )
        return f"{prefix} Target coverage unknown ({review_row.get('plan', 'absent')} plan).{hint}"
    return (
        f"{prefix} Saved audits for {expected} declared targets, observed {review_row['observed']}, "
        f"different {review_row['different']}, unresolved {review_row['unresolved']}. "
        "Site-wide coverage unknown. Current build unverified by saved audits. Diagnostic only."
    )
