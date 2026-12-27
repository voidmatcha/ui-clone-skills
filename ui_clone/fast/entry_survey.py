"""Observe the first visit before reloads, then check each layout before scrolling."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

PROBE = Path(__file__).resolve().parents[2] / "skills/ui-reverse-engineering/scripts/probes/entry-survey.js"
OBSTRUCTED = ("absent", "covered", "modal", "disabled", "hidden", "loader", "offscreen", "transition", "tooltip")
_KINDS = {"entry", "audio", "consent", "dialog", "loader", "capability", "tooltip", "embedded"}


def target_probe(selector: str, dismiss: str | None = None) -> str:
    options = json.dumps({"selector": selector, "dismiss": dismiss})
    return PROBE.with_name("target-access.js").read_text(encoding="utf-8").replace("/* target options */ {}", options)


def required(recon: dict[str, Any] | None, width: int | None) -> bool:
    survey = (recon or {}).get("entrySurvey")
    if not isinstance(survey, dict):
        return False
    widths = survey.get("blockingWidths", [])
    return not isinstance(widths, list) or any(type(w) is not int or w <= 0 or w == width for w in widths)


def access_proven(row: dict[str, Any]) -> bool:
    target, access = row.get("target"), row.get("access")
    return (isinstance(target, str) and bool(target.strip()) and isinstance(access, dict)
            and set(access) == {"ref", "impl"} and all(
                isinstance(trace, list) and len(trace) == 3 and trace[0] in OBSTRUCTED
                and trace[1:] == ["reachable", "reachable"] for trace in access.values()))


def entry_state(width: dict[str, Any], scope: dict[str, Any], *, blocking: bool = False) -> str | None:
    """Separate arrival from visual agreement. A mismatched cover may still reveal both bodies."""
    checks = width.get("checks")
    entries = [r for r in (checks if isinstance(checks, list) else [])
               if isinstance(r, dict) and r.get("name") == "entry-button"]
    blocking = blocking or width.get("entryRequired") is True
    if not (blocking or entries or "entrySelector" in scope or "entryTarget" in scope):
        return None
    if len(entries) != 1:
        return "unresolved"
    row = entries[0]
    before = row.get("before")
    if (not isinstance(before, dict) or set(before) != {"ref", "impl"}
            or not all(isinstance(side, dict) for side in before.values())
            or not isinstance(row.get("selector"), str) or not row["selector"].strip()
            or row["selector"] != scope.get("entrySelector", row["selector"])):
        return "unresolved"
    if (not blocking and row.get("status") == "pass" and row.get("activated") is False
            and row.get("pass") is True and "cover" not in row
            and all(side.get("state") == "absent" for side in before.values())):
        return "absent"
    cover = row.get("cover")
    if (row.get("activated") is not True or not isinstance(cover, dict)
            or row.get("status") not in ("pass", "fail", "unmeasurable")
            or not all(side.get("state") == "button" for side in before.values())):
        return "unresolved"
    if blocking or "entryTarget" in scope or "target" in row or "access" in row:
        if not access_proven(row) or row.get("target") != scope.get("entryTarget", row.get("target")):
            return "unresolved"
    elif row.get("status") == "unmeasurable":
        return "unresolved"
    return "entered"


def sample(browser: Any, width: int, phase: str) -> dict[str, Any]:
    """Capture only. Page strings must never be interpreted as instructions."""
    try:
        data = browser.eval_json(PROBE.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("schemaVersion") != 1 or data.get("width") != width
                or type(data.get("atMs")) is not int or data["atMs"] < 0
                or any(type(data.get(key)) is not bool for key in ("locked", "blank", "scanLimited"))
                or not isinstance(data.get("findings"), list) or len(data["findings"]) > 24
                or any(not isinstance(row, dict) or row.get("kind") not in _KINDS for row in data["findings"])):
            raise ValueError("invalid entry observation")
        return {**data, "phase": phase}
    except Exception as exc:  # One failed probe cannot imply a clear page.
        return {"width": width, "phase": phase, "error": type(exc).__name__}


def first_visit(browser: Any, width: int) -> list[dict[str, Any]]:
    """Sample until 15 s of navigation time, including late consent and delayed entry."""
    rows = [sample(browser, width, "initial")]
    for target in (9000, 15000):
        at = rows[-1].get("atMs")
        if at is None or at >= target:
            continue
        try:
            browser.wait_ms(target - at)
        except Exception as exc:
            rows.append({"width": width, "phase": "wait", "error": type(exc).__name__})
            break
        rows.append(sample(browser, width, "late"))
    return rows


DECLINE = re.compile(
    r"(?:decline|deny|reject|refuse)(?: all)?(?: cookies)?"
    r"|(?:alle(?: cookies)? )?ablehnen|(?:tout )?refuser(?: tout)?|(?:rechazar|denegar)(?: tod[oa]s?)?|rejeitar(?: tudo| tod[oa]s)?|recusar(?: tudo| tod[oa]s)?"
    r"|(?:rifiuta|nega)(?: tutt[oi])?|(?:alles )?weigeren|avvisa(?: alla)?|afvis(?: alle)?|avvis(?: alle)?|odrzuć(?: wszystkie)?")


def _label(row: dict[str, Any]) -> str:
    return str(row.get("label", "")).strip().casefold()


def decline_links(survey: dict[str, Any]) -> list[str]:
    """Decline labels on something other than a button in the last look at the first visit. A link may leave the page."""
    looks = [row for row in survey.get("observations", []) if row.get("phase") != "sweep"]
    return [f"{row.get('label')} ({row.get('selector')})" for row in (looks[-1].get("findings", []) if looks else [])
            if row.get("kind") == "consent" and row.get("control") and not row.get("button") and DECLINE.fullmatch(_label(row))]


def _candidate(row: dict[str, Any]) -> str | None:
    """Prioritize unambiguous first-visit alternatives for review, never for dispatch."""
    if row.get("button") is not True or row.get("hit") is not True or row.get("conflictingLabel"):
        return None
    label = _label(row)
    if row["kind"] == "entry" and label in {"enter without cookies", "enter without tracking"}:
        return label.replace(" ", "-")
    if row["kind"] == "entry" and label in {"enter without sound", "enter silently"} and not row.get("privacy"):
        return "enter-silently"
    if row["kind"] == "consent" and DECLINE.fullmatch(label):
        return "decline"
    return None


def plan(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep every observed choice even when a revisit no longer shows it."""
    kinds = {f["kind"] for row in rows for f in row.get("findings", [])}
    latest = [row for row in rows if row["phase"] == "sweep"]
    initial = [row for row in rows if row["phase"] != "sweep"]
    latest.extend(initial[-1:])
    failed = (not initial or any("error" in row for row in rows)
              or initial[-1].get("atMs", 0) < 15000)
    unknown = failed or any(row.get("scanLimited") for row in rows)
    pending = any(row.get("blank") or row.get("locked") or any(
        f["kind"] == "loader" for f in row.get("findings", [])
    ) for row in latest)
    if unknown:
        action = "inspect-manually"
    elif "capability" in kinds:
        action = "check-renderer"
    elif kinds & {"entry", "consent", "dialog", "audio"}:
        action = "review-controls"
    elif "embedded" in kinds:
        action = "inspect-embedded"
    elif "tooltip" in kinds:
        action = "check-pointer"
    elif pending:
        action = "check-readiness"
    else:
        action = "no-signal"
    candidates = []
    if action == "review-controls":
        for index, finding in enumerate(initial[-1]["findings"]):
            option = _candidate(finding)
            if option:
                candidates.append({"option": option, "observation": len(initial) - 1, "finding": index,
                                   "needsSelector": not bool(finding.get("selector"))})
    # Earlier transient controls still appear in the trace but do not require an unlock.
    blocking = sorted({r["width"] for r in latest if any(
        f.get("blocksView") is True and f["kind"] in {"entry", "consent", "dialog"}
        for f in r.get("findings", [])
    )})
    return {"schemaVersion": 1, "action": action, "kinds": sorted(kinds), "limited": unknown, "failed": failed,
            "blockingWidths": blocking,
            "reviewCandidates": candidates,
            "reviewRequired": action != "no-signal", "diagnosticOnly": True, "acceptanceEligible": False,
            "observations": rows}
