"""Offline, diagnostic-only DCL clock comparison for fixed scroll captures."""

from __future__ import annotations

import math
from typing import Any

_SIDES = ("ref", "impl", "repeat")


def _finite(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _visit(sample: Any, wait: int | float, scheduled: int | float | None) -> dict[str, Any]:
    issues: list[str] = []
    visit: dict[str, Any] = {
        "status": "unresolved",
        "dclStartMs": None,
        "dclActionMs": None,
        "bracketMs": None,
        "commandBracketMs": None,
        "issues": issues,
    }
    if not isinstance(sample, dict):
        issues.append("Missing or malformed fixed capture")
        return visit
    # The full bracket remains in fixed.json. Only duplicate clock fields here.
    raw: dict[str, Any] = {}
    visit["raw"] = raw
    if sample.get("issue"):
        issues.append(str(sample["issue"]))
        raw["issue"] = str(sample["issue"])
    states: list[Any] = [sample.get(key) for key in ("before", "after")]
    for label, state in zip(("before", "after"), states, strict=True):
        if not isinstance(state, dict):
            issues.append(f"Missing or malformed {label} state")
            continue
        raw[label] = {}
        for key in ("ms", "dclStartMs", "dclActionMs"):
            value: Any = state.get(key)
            raw[label][key] = value if _finite(value) else None
            if not _finite(value) or value < 0:
                issues.append(f"{label}.{key} must be a finite nonnegative number")
    if issues:
        return visit
    before, after = states
    for key in ("dclStartMs", "dclActionMs"):
        if before[key] != after[key]:
            issues.append(f"{key} changed across the screenshot bracket")
    start, action = before["dclStartMs"], before["dclActionMs"]
    if action < start:
        issues.append("dclActionMs precedes dclStartMs")
    if after["ms"] < before["ms"]:
        issues.append("Screenshot bracket is reversed")
    if issues:
        return visit
    absolute = [start + state["ms"] for state in states]
    relative = [state["ms"] - (action - start) for state in states]
    if not all(_finite(value) for value in absolute + relative):
        issues.append("Derived screenshot clocks are nonfinite")
        return visit
    visit.update(
        dclStartMs=start,
        dclActionMs=action,
        bracketMs=absolute,
        commandBracketMs=relative,
    )
    if not max(0, wait - 5) <= relative[0] <= relative[1] <= wait + 100:
        issues.append(
            f"Command-relative screenshot bracket {relative} is outside "
            f"[{max(0, wait - 5)}, {wait + 100}] ms"
        )
    if scheduled is not None:
        visit["actionDeltaMs"] = action - scheduled
        if not scheduled - 5 <= action <= scheduled + 50:
            issues.append(
                f"DCL scroll action {action} is outside [{scheduled - 5}, {scheduled + 50}] ms"
            )
        if not scheduled + wait - 5 <= absolute[0] <= absolute[1] <= scheduled + wait + 100:
            issues.append(
                f"DCL screenshot bracket {absolute} is outside "
                f"[{scheduled + wait - 5}, {scheduled + wait + 100}] ms"
            )
    visit["status"] = "unresolved" if issues else "within-window"
    return visit


def command_bracket(sample: dict[str, Any], wait: int | float) -> tuple[float, float]:
    """Recover time after input, retaining legacy records without a document clock."""
    states = (sample["before"], sample["after"])
    if all(s.get(k) is None for s in states for k in ("dclStartMs", "dclActionMs")):
        return states[0]["ms"], states[1]["ms"]
    bracket = _visit(sample, wait, None)["commandBracketMs"]
    if bracket is None:
        raise ValueError("invalid command clock")
    return bracket[0], bracket[1]


def overlap(brackets: list[tuple[float, float]]) -> dict[str, Any]:
    """Intersect all visits. A shared instant is necessary, never proof of equal frames."""
    if len(brackets) != len(_SIDES):
        return dict(status="unavailable", commonMs=None, gapMs=None)
    start = max(b[0] for b in brackets)
    end = min(b[1] for b in brackets)
    if start > end:
        return dict(status="disjoint", commonMs=None, gapMs=start - end)
    return dict(status="overlap", commonMs=[start, end], gapMs=0)


def _entry_phase(samples: dict[str, Any], visits: dict[str, Any]) -> dict[str, Any]:
    brackets = {}
    for side, visit in visits.items():
        if visit["bracketMs"] is None:
            continue
        shot = samples[side]
        start, end = (shot[key].get("dclEntryMs") for key in ("before", "after"))
        if (_finite(start) and _finite(end) and start == end
                and 0 <= start <= visit["dclStartMs"]):
            a, b = visit["bracketMs"]
            brackets[side] = (a - start, b - start)
    return {**overlap(list(brackets.values())), "bracketsMs": brackets}


def compare(samples: dict[str, dict[str, Any]], plan: dict[str, Any], index: int) -> dict[str, Any]:
    """Compare unchanged raw brackets; never retime observations or grant acceptance.

    The caller validates the plan. ``ms`` measures time from probe start;
    ``dclStartMs`` and ``dclActionMs`` share the visit's DCL origin.
    """
    cadence = plan.get("cadenceMs")
    scheduled = None if cadence is None else plan["readyMs"] + index * cadence
    visits = {side: _visit(samples.get(side), plan["waitMs"], scheduled) for side in _SIDES}
    issues = [f"{side}: {issue}" for side, visit in visits.items() for issue in visit["issues"]]
    spread = span = None
    if all(visit["bracketMs"] is not None for visit in visits.values()):
        actions = [visit["dclActionMs"] for visit in visits.values()]
        spread = max(actions) - min(actions)
        span = max(visit["bracketMs"][1] for visit in visits.values()) - min(
            visit["bracketMs"][0] for visit in visits.values()
        )
        if spread > 50:
            issues.append(f"DCL scroll action spread {spread} ms exceeds 50 ms")
        if span > 100:
            issues.append(f"Outer DCL screenshot bracket span {span} ms exceeds 100 ms")
    phase = overlap([
        (v["bracketMs"][0], v["bracketMs"][1]) for v in visits.values() if v["bracketMs"] is not None
    ])
    if scheduled is not None and phase["status"] == "disjoint":
        issues.append("Scheduled screenshots have no shared document-relative time.")
    return {
        "status": "unresolved" if issues else "within-window",
        "documentPhase": phase,
        "entryPhase": _entry_phase(samples, visits) if plan.get("entryState") == "button" else None,
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "scheduledMs": scheduled,
        "actionSpreadMs": spread,
        "bracketSpanMs": span,
        "visits": visits,
        "issues": issues,
    }
