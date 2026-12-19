"""Validate bounded, predeclared repeated-input measurement plans."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

MAX_PLAN_BYTES = 65536
_ACTION_KEYS = {
    "id", "type", "x", "y", "deltaX", "deltaY", "durationMs", "metric", "metricSelector",
    "timesMs", "phases", "settled",
}


def _object(value: Any, allowed: set[str], name: str) -> dict[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        raise ValueError(f"{name} must be an object")
    if value.keys() - allowed:
        raise ValueError(f"{name} contains unknown fields")
    return dict(value)


def _int(value: Any, low: int, high: int, name: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer in {low}..{high}")
    return int(value)


def _number(value: Any, low: float, high: float, name: str) -> float:
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number in {low}..{high}")
    return float(value)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f"{name} must be a nonempty string of at most 512 characters without controls")
    return value


def _list(value: Any, maximum: int, name: str, minimum: int = 0) -> list[Any]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError(f"{name} requires {minimum}..{maximum} entries")
    return value


def _phases(value: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for raw in _list(value, 5, "phases"):
        phase = _object(raw, {"value", "tolerance", "direction"}, "phase")
        direction = phase.get("direction")
        if direction not in ("up", "down"):
            raise ValueError("phase direction must be up or down")
        phase["value"] = _number(phase.get("value"), -1_000_000, 1_000_000, "phase value")
        phase["tolerance"] = _number(phase.get("tolerance"), 0, 1_000_000, "phase tolerance")
        if result:
            previous = result[-1]
            delta = phase["value"] - previous["value"]
            if direction != previous["direction"] or (delta <= 0 if direction == "up" else delta >= 0):
                raise ValueError("phase values must strictly follow one direction")
        result.append(phase)
    return result


def validate_plan(plan: Any, *, width: int, height: int) -> dict[str, Any]:
    """Return a normalized copy or reject a malformed or excessive plan."""
    _int(width, 1, 10000, "width")
    _int(height, 1, 10000, "height")
    normalized = _object(plan, {"schemaVersion", "stateSelector", "readySelector", "actions", "controlled"}, "plan")
    _int(normalized.get("schemaVersion"), 1, 1, "schemaVersion")
    for field in ("stateSelector", "readySelector"):
        if field in normalized:
            normalized[field] = _text(normalized[field], field)
    actions = []
    identifiers: set[str] = set()
    previous: dict[str, Any] | None = None
    for raw in _list(normalized.get("actions"), 8, "actions", minimum=1):
        action = _object(raw, _ACTION_KEYS, "action")
        name = action.get("id")
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", name)
                or name in {"initial", "controlled", "constructor", "prototype", "__proto__", "toString",
                            "toLocaleString", "valueOf", "hasOwnProperty", "isPrototypeOf", "propertyIsEnumerable"}
                or name in identifiers):
            raise ValueError("action id must be unique, safe and contain 1..32 ASCII identifier characters")
        identifiers.add(name)
        kind = action.get("type")
        if kind not in ("wheel", "press", "release", "click"):
            raise ValueError("action type must be wheel, press, release or click")
        action["x"] = _int(action.get("x"), 0, width - 1, "x")
        action["y"] = _int(action.get("y"), 0, height - 1, "y")
        if previous is not None and previous["type"] == "press" and kind != "release":
            raise ValueError("press must be followed immediately by release")
        if kind == "release" and (previous is None or previous["type"] != "press"
                                  or any(action[k] != previous[k] for k in ("x", "y"))):
            raise ValueError("release requires the immediately preceding press at the same coordinates")
        axes = [key for key in ("deltaX", "deltaY") if key in action]
        if kind == "wheel":
            if len(axes) != 1:
                raise ValueError("wheel requires exactly one of deltaX or deltaY")
            axis = axes[0]
            if _int(action[axis], -1_000_000, 1_000_000, axis) == 0:
                raise ValueError(f"wheel {axis} must be nonzero")
        elif axes:
            raise ValueError("deltaX and deltaY are allowed only for wheel actions")
        duration = _int(action.get("durationMs"), 200, 4800, "durationMs")
        metric = action.get("metric")
        if metric not in ("stateNumber", "radius", "opacity", "left", "top", "scrollY", "scrollTop", "scrollLeft"):
            raise ValueError("unsupported observation metric")
        if metric == "stateNumber" and "stateSelector" not in normalized:
            raise ValueError("stateNumber requires stateSelector")
        if metric in ("scrollTop", "scrollLeft") and "metricSelector" not in action:
            raise ValueError(f"{metric} requires metricSelector for the inner scroller")
        if metric == "scrollY" and "metricSelector" in action:
            raise ValueError("scrollY measures the window. Use scrollTop for metricSelector")
        if "metricSelector" in action:
            action["metricSelector"] = _text(action["metricSelector"], "metricSelector")
        times = [_int(t, 0, duration, "time") for t in _list(action.get("timesMs", []), 5, "timesMs")]
        if any(a >= b for a, b in zip(times, times[1:])):
            raise ValueError("timesMs must strictly increase")
        action["timesMs"] = times
        action["phases"] = _phases(action.get("phases", []))
        if type(action.get("settled", True)) is not bool:
            raise ValueError("settled must be boolean")
        action.setdefault("settled", True)
        actions.append(action)
        previous = action
    if previous is not None and previous["type"] == "press":
        raise ValueError("press must be followed immediately by release")
    normalized["actions"] = actions
    if "controlled" in normalized:
        controlled = _object(normalized["controlled"], {"kind", "name", "selector", "fractions"}, "controlled")
        if controlled.get("kind") not in ("waapi", "gsap"):
            raise ValueError("controlled kind must be waapi or gsap")
        for field in ("name", "selector"):
            controlled[field] = _text(controlled.get(field), "controlled " + field)
        fractions = [_number(f, 0, 1, "fraction") for f in _list(controlled.get("fractions"), 8, "fractions", minimum=1)]
        if any(a >= b for a, b in zip(fractions, fractions[1:])):
            raise ValueError("fractions must strictly increase")
        controlled["fractions"] = fractions
        normalized["controlled"] = controlled
    return normalized


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("repeat plan contains duplicate JSON keys")
        result[key] = value
    return result


def read_plan(path: Path, *, width: int, height: int) -> dict[str, Any]:
    """Read at most 64 KiB and reject duplicate fields before validation."""
    with path.open("rb") as stream:
        raw = stream.read(MAX_PLAN_BYTES + 1)
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError("repeat plan exceeds 64 KiB")
    try:
        plan = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("repeat plan must be valid UTF-8 JSON") from exc
    return validate_plan(plan, width=width, height=height)
