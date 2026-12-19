"""Diagnose sampled scroll behavior while retaining direction and observation gaps."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from bisect import bisect_left, bisect_right
from pathlib import Path
from typing import Any

Record = dict[str, Any]
_PROPERTIES = {
    "opacity": ("opacity", "op"),
    "transformOrigin": ("transformOrigin", "o"),
    "clipPath": ("clipPath", "clip"),
    "inset": ("inset",),
    "transform": ("transform", "t"),
}
_TOKEN = re.compile(r"([-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?)(px|%|deg)?")


def _number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int | float) and math.isfinite(value)


def _value(value: Any, prop: str) -> str | float | None:
    if prop == "opacity":
        if isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (ValueError, TypeError):
            return None
        return number if math.isfinite(number) and 0 <= number <= 1 else None
    if not isinstance(value, str) or not value or len(value) > 2048 or re.search(r"\b(?:nan|inf(?:inity)?)\b", value, re.I):
        return None
    return value


def _signature(value: str | float) -> tuple[str, tuple[float, ...]]:
    if isinstance(value, float):
        return "number", (value,)
    matches = list(_TOKEN.finditer(value))
    numbers = tuple(float(match[1]) for match in matches)
    skeleton = _TOKEN.sub(lambda m: "#" + (m[2] or ""), value)
    return re.sub(r"\s+", " ", skeleton.strip()), numbers


def _same(a: str | float, b: str | float, tolerance: float) -> bool:
    sa, na = _signature(a)
    sb, nb = _signature(b)
    return sa == sb and len(na) == len(nb) and all(
        math.isfinite(x) and math.isfinite(y) and abs(x - y) <= tolerance
        for x, y in zip(na, nb, strict=True)
    )


def _normalize(rows: Any) -> tuple[list[Record], list[str]]:
    if not isinstance(rows, list) or not 2 <= len(rows) <= 10000:
        raise ValueError("Expected 2 to 10000 ordered scroll observations")
    result: list[Record] = []
    issues: list[str] = []
    direction, sweep = "stationary", 0
    previous: float | None = None
    last_time: float | None = None
    selectors: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not _number(row.get("y")):
            raise ValueError(f"Sample {index} requires finite numeric y")
        y = float(row["y"])
        if previous is not None and y != previous:
            leg = "forward" if y > previous else "return"
            if direction != "stationary" and leg != direction:
                sweep += 1
            direction = leg
        explicit = row.get("leg")
        if explicit is not None:
            if explicit not in ("forward", "return", "stationary"):
                raise ValueError(f"Sample {index} has an invalid leg")
            if previous is not None and y != previous and explicit != direction:
                issues.append(f"sample {index}: declared leg conflicts with position order")
        at = row.get("ms", row.get("ts"))
        if at is not None:
            if not _number(at) or at < 0:
                raise ValueError(f"Sample {index} requires a finite nonnegative timestamp")
            if last_time is not None and at <= last_time:
                raise ValueError("Timestamps must increase in acquisition order")
            last_time = float(at)
        elements = row.get("elements", row.get("out"))
        if not isinstance(elements, dict) or len(elements) > 1000:
            raise ValueError(f"Sample {index} requires an elements object (maximum 1000)")
        normalized: Record = {}
        for selector, raw in elements.items():
            if not isinstance(selector, str) or not selector or not isinstance(raw, dict):
                raise ValueError(f"Sample {index} has an invalid element")
            selectors.add(selector)
            if len(selectors) > 1000:
                raise ValueError("At most 1000 distinct selectors are supported")
            values = {}
            for prop, names in _PROPERTIES.items():
                value = next((raw[name] for name in names if name in raw), None)
                values[prop] = _value(value, prop)
            normalized[selector] = values
        result.append({"index": index, "y": y, "ms": at,
                       "leg": explicit or direction, "sweep": sweep,
                       "elements": normalized, "gap": bool(row.get("gapBefore") or row.get("reason"))})
        previous = y
    # The initial endpoint belongs to the first observed direction when unspecified.
    if result[0]["leg"] == "stationary" and rows[0].get("leg") is None:
        result[0]["leg"] = next((r["leg"] for r in result if r["leg"] != "stationary"), "stationary")
    return result, issues


def _property(samples: list[Record], prop: str, tolerance: float, bracket: float) -> Record:
    valid = [r for r in samples if r["value"] is not None]
    changes: list[Record] = []
    continuous: list[Record] = []
    for before, after in zip(samples, samples[1:]):
        a, b = before["value"], after["value"]
        if a is None or b is None or before["sweep"] != after["sweep"] or _same(a, b, tolerance):
            continue
        gap = after["index"] != before["index"] + 1 or before["gap"] or after["gap"]
        span = abs(after["y"] - before["y"])
        state = "unresolved-gap" if gap else "same-position-change" if span == 0 else "observed-change"
        if prop == "opacity" and not gap and 0 < span <= bracket and abs(a - b) >= 0.8:
            state = "switch-candidate"
        changes.append({"before": before["index"], "after": after["index"],
                        "positionBracketPx": [before["y"], after["y"]],
                        "spanPx": span, "from": a, "to": b, "leg": after["leg"], "kind": state})
    if prop == "opacity":
        for sweep in sorted({r["sweep"] for r in valid}):
            group = [r for r in valid if r["sweep"] == sweep]
            middle = [r for r in group if tolerance < r["value"] < 1 - tolerance and not r["gap"]]
            distinct = {round(r["value"], 4) for r in middle}
            positions = {r["y"] for r in middle}
            if len(distinct) >= 3 and len(positions) >= 3:
                continuous.append({"sweep": sweep, "leg": middle[0]["leg"],
                                   "sampleIndices": [r["index"] for r in middle],
                                   "kind": "intermediate-values-observed"})
    labels = {c["kind"] for c in changes}
    classification = "unmeasured" if not valid else "insufficient-observations" if len(valid) < 2 else "no-observed-change" if not changes else "varying"
    if prop == "opacity" and changes:
        classification = "mixed-observations" if continuous and "switch-candidate" in labels else (
            "continuous-candidate" if continuous else "switch-candidate" if "switch-candidate" in labels else "unresolved")
    return {"classification": classification, "measured": len(valid),
            "missing": len(samples) - len(valid), "changes": changes,
            "continuousObservations": continuous,
            "sampledValues": [{k: r[k] for k in ("index", "y", "ms", "leg", "value")} for r in samples]}


def infer_scroll(
    rows: list[Record], *, position_tolerance_px: float = 2.0,
    value_tolerance: float = 0.01, max_bracket_px: float = 32.0,
) -> Record:
    """Return observation bounds and competing explanations, without fidelity acceptance.

    Normalize browser computed values under ``elements`` or historical ``out``.
    Acquisition order is significant. Equal positions in different directions
    are compared without interpolation. A discrepancy can also reflect time,
    loading or previous input, so it cannot identify hysteresis by itself.
    """
    for name, value, high in [("position_tolerance_px", position_tolerance_px, 10),
                              ("value_tolerance", value_tolerance, 0.1),
                              ("max_bracket_px", max_bracket_px, 1000)]:
        if not _number(value) or not 0 <= value <= high:
            raise ValueError(f"Invalid {name}")
    samples, issues = _normalize(rows)
    comparisons = 0
    pair_limit_reached = False
    targets: dict[str, Any] = {}
    for selector in sorted({s for row in samples for s in row["elements"]}):
        props = {}
        differences: list[Record] = []
        target_comparisons = 0
        target_gap_pairs = 0
        for prop in _PROPERTIES:
            observations = [{**{k: row[k] for k in ("index", "y", "ms", "leg", "sweep", "gap")},
                             "value": row["elements"].get(selector, {}).get(prop)} for row in samples]
            props[prop] = _property(observations, prop, value_tolerance, max_bracket_px)
            # Pair order follows direction, which can oppose acquisition order.
            # Count missing values and gap markers over the full inclusive span.
            gap_prefix = [0]
            for observation in observations:
                gap_prefix.append(gap_prefix[-1] + int(
                    observation["gap"] or observation["value"] is None))
            forward = [r for r in observations if r["leg"] == "forward" and r["value"] is not None]
            backward = [r for r in observations if r["leg"] == "return" and r["value"] is not None]
            backward.sort(key=lambda row: row["y"])
            positions = [row["y"] for row in backward]
            for a in forward:
                left = bisect_left(positions, a["y"] - position_tolerance_px)
                right = bisect_right(positions, a["y"] + position_tolerance_px)
                for b in backward[left:right]:
                    if comparisons >= 100000:
                        pair_limit_reached = True
                        break
                    comparisons += 1
                    target_comparisons += 1
                    start, end = sorted((a["index"], b["index"]))
                    gap_affected = gap_prefix[end + 1] > gap_prefix[start]
                    target_gap_pairs += int(gap_affected)
                    if not _same(a["value"], b["value"], value_tolerance):
                        differences.append({"property": prop, "forwardIndex": a["index"],
                                            "returnIndex": b["index"], "positionsPx": [a["y"], b["y"]],
                                            "forward": a["value"], "return": b["value"],
                                            "gapAffected": gap_affected})
        targets[selector] = {"properties": props, "directionDifferences": differences,
                             "historyDependentCandidate": bool(differences),
                             "directionComparison": {
                                 "status": "budget-exhausted" if pair_limit_reached else
                                 "differences-observed" if differences else
                                 "no-observed-difference" if target_comparisons else "no-overlap",
                                 "propertyPairsCompared": target_comparisons,
                                 "gapAffectedPairs": target_gap_pairs,
                             }}
    if pair_limit_reached:
        issues.append("direction comparison budget exhausted; remaining pairs are unknown")
    return {"schemaVersion": 1, "status": "diagnostic", "diagnosticOnly": True,
            "acceptanceEligible": False, "wholeCloneCertified": False,
            "sampleCount": len(samples), "targets": targets, "issues": issues,
            "comparisonPairs": comparisons, "pairLimitReached": pair_limit_reached,
            "thresholds": {"positionTolerancePx": position_tolerance_px,
                           "valueTolerance": value_tolerance, "maxSwitchBracketPx": max_bracket_px},
            "limitations": ["Observed brackets do not locate an exact trigger.",
                            "Intermediate values do not prove linear interpolation or easing.",
                            "A switch candidate can be a continuous transition between samples.",
                            "Direction differences may reflect elapsed time, loading or input history.",
                            "Unobserved positions and properties remain unknown.",
                            "CSS values do not establish rendered pixel equivalence."]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--position-tolerance-px", type=float, default=2.0)
    parser.add_argument("--max-bracket-px", type=float, default=32.0)
    args = parser.parse_args()
    try:
        if args.input.resolve() == args.out.resolve() or (args.out.exists() and args.input.samefile(args.out)):
            raise ValueError("Output must differ from the source observations")
        if args.input.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Input exceeds 32 MiB")
        raw = args.input.read_bytes()
        report = infer_scroll(json.loads(raw), position_tolerance_px=args.position_tolerance_px,
                              max_bracket_px=args.max_bracket_px)
        report["sourceSha256"] = hashlib.sha256(raw).hexdigest()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"scroll-inference: {exc}", file=sys.stderr)
        return 2
    print(f"scroll-inference: diagnostic, {report['sampleCount']} samples, {len(report['targets'])} targets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
