"""One reviewed denominator for QA and the optional per-target diagnostic loop."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from .command_inputs import validate_url

Row = dict[str, Any]
MAX_TARGETS = 64


def _unique(items: list[tuple[str, Any]]) -> Row:
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate motion plan field")
    return obj


def read_plan(path: Path) -> tuple[Row, str]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4_000_000:
        raise ValueError("missing or invalid motion plan")
    raw = path.read_bytes()
    data = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(data, dict) or not isinstance(data.get("reference"), str):
        raise ValueError("invalid reference plan")
    validate_url(data["reference"])
    targets = data.get("targets")
    if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_TARGETS:
        raise ValueError("expected 1..64 targets")
    seen: set[str] = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("invalid target")
        key = target.get("id")
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", key)
            or key in seen
            or not isinstance(target.get("trigger"), str)
            or not target["trigger"].strip()
        ):
            raise ValueError("invalid or duplicate target")
        seen.add(key)
    return data, hashlib.sha256(raw).hexdigest()


def _physical(target: Row, options: Row) -> None:
    from .input_audit import schedule, validate_trace
    from .motion import validate_options

    required = set(
        "selector width height startPx endPx readyWaitMs durationMs setupMs stepMs controlCss".split()
    )
    if missing := required - options.keys():
        raise ValueError("missing " + ", ".join(sorted(missing)))
    if options.keys() - required - {"viaPx", "wheelBoundaryPx"} or target.keys() - {
        "id",
        "trigger",
        "options",
        "inputs",
    }:
        raise ValueError("unsupported input-audit fields")
    validate_options(
        mode="scroll-action",
        driver="input-audit",
        transport="native",
        selector=options["selector"],
        width=options["width"],
        height=options["height"],
        start_px=options["startPx"],
        end_px=options["endPx"],
        via_px=options.get("viaPx"),
        ready_wait_ms=options["readyWaitMs"],
        duration_ms=options["durationMs"],
    )
    schedule(options["durationMs"], options["stepMs"])
    if (
        type(options["setupMs"]) is not int
        or not 0 <= options["setupMs"] <= 10000
        or type(options["controlCss"]) is not bool
    ):
        raise ValueError("invalid setupMs or controlCss")
    if "wheelBoundaryPx" in options and not (
        type(options["wheelBoundaryPx"]) is int
        and options["startPx"] < options["wheelBoundaryPx"] < options["endPx"]
    ):
        raise ValueError("invalid wheelBoundaryPx")
    if target.get("inputs") is not None:
        validate_trace(target["inputs"])


def route(target: Row) -> Row:
    """Describe the possible experiment. Never infer document travel from a wheel event."""
    trigger = target["trigger"]
    if trigger not in ("scroll-input", "hover", "wheel"):
        return {
            "driver": "separate",
            "nextAction": "Keep open for separate trajectory or state evidence.",
        }
    try:
        options = target.get("options", {})
        if not isinstance(options, dict):
            raise ValueError("invalid options")
        selector = options.get("selector", target.get("selector"))
        if (
            not isinstance(selector, str)
            or not selector.strip()
            or len(selector) > 4096
            or "\x00" in selector
        ):
            raise ValueError("review a unique response selector")
        if trigger == "scroll-input" and "inputs" not in options:
            _physical(target, options)
            return {
                "driver": "input-audit",
                "nextAction": "Check physical travel and both clock and wheel arms.",
            }
        allowed = {"selector", "width", "height", "durationMs", "readyWaitMs"}
        fields = {"id", "trigger", "selector", "options"}
        if trigger != "hover" and "wrapPx" in options:
            period = options["wrapPx"]
            if type(period) not in (int, float) or not math.isfinite(period) or period <= 0:
                raise ValueError("review the positive gallery period in CSS pixels")
            allowed.add("wrapPx")
        deltas = None
        if trigger == "scroll-input":
            # Only one immediate vertical impulse maps losslessly to a native action.
            allowed.update(("inputs", "setupMs", "stepMs"))
            events = options["inputs"]
            if not isinstance(events, list) or len(events) != 1 or not isinstance(events[0], dict):
                raise ValueError("timed inputs need separate replay")
            event = events[0]
            if (
                set(event) != {"atMs", "deltaX", "deltaY"}
                or any(type(v) is not int for v in event.values())
                or event["atMs"] != 0
                or event["deltaX"] != 0
            ):
                raise ValueError("only a single vertical input at zero can use native-wheel")
            deltas = [event["deltaY"]]
        if trigger == "wheel":
            fields.add("deltas")
            deltas = target.get("deltas")
        if (
            options.keys() - allowed
            or target.keys() - fields
            or ("selector" in target and target["selector"] != selector)
            or any(
                type(v) is not int
                for k, v in options.items()
                if k not in {"selector", "inputs", "wrapPx"}
            )
        ):
            raise ValueError("ambiguous or unsupported native fields")
        if trigger != "hover" and (
            not isinstance(deltas, list)
            or not 1 <= len(deltas) <= 8
            or any(type(v) is not int or not 1 <= abs(v) <= 50000 for v in deltas)
        ):
            raise ValueError("review signed vertical wheel deltas")
        return {
            "driver": "native-hover" if trigger == "hover" else "native-wheel",
            "selector": selector,
            "deltas": deltas,
            "nextAction": "Review the pointer, moving axis and timing. Use native-trace separately from input-audit.",
        }
    except (ValueError, OverflowError) as exc:
        return {"driver": "blocked", "nextAction": str(exc)}
