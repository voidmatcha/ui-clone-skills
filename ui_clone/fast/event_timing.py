"""Compare observed event intervals on raw and explicitly anchored clocks."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

BASES = ("navigation", "ready", "animation-start", "wheel", "scroll")


def _interval(value: Any) -> list[float] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in value):
        return None
    return [float(x) for x in value] if value[0] <= value[1] else None


def _subtract(a: list[float], b: list[float]) -> list[float]:
    return [a[0] - b[1], a[1] - b[0]]


def _index(report: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rows = report.get("anchors")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                result[row["id"]].append(row)
    return result


def compare_event_timing(reference: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Preserve event identity, interval uncertainty and missing observations.

    Input timestamps use milliseconds since navigation. Each anchor carries an
    id, kind, target, property, source, and intervalMs=[last_false, first_true].
    Event listeners may supply a point interval. Repeated ids remain ambiguous.
    Relative deltas describe timing only and never certify rendered fidelity.
    """
    indices = [_index(reference), _index(candidate)]
    issues: list[str] = []
    pairs: dict[str, tuple[list[float], list[float]]] = {}
    rows: list[dict[str, Any]] = []
    valid_schema = all(
        r.get("schemaVersion") == 1 and r.get("clock") == "navigation-performance-ms"
        for r in (reference, candidate)
    )
    requested: set[str] = set()
    for report in (reference, candidate):
        plan = report.get("requestedAnchors", [])
        if isinstance(plan, list) and all(isinstance(item, str) for item in plan):
            requested.update(plan)
        else:
            issues.append("invalid requested anchors")
    for name in sorted(set(indices[0]) | set(indices[1]) | requested):
        arms = [index.get(name, []) for index in indices]
        entry: dict[str, Any] = {"id": name, "status": "unresolved", "rawDeltaMs": None, "relative": {}}
        rows.append(entry)
        if not valid_schema:
            entry["reason"] = "unsupported clock or schema"
            continue
        if any(len(a) != 1 for a in arms):
            entry["reason"] = "missing anchor" if any(not a for a in arms) else "ambiguous repeated anchor"
            continue
        a, b = arms[0][0], arms[1][0]
        entry["observations"] = {"reference": a, "candidate": b}
        if any(not isinstance(a.get(k), str) or a.get(k) != b.get(k) for k in ("kind", "target", "property")):
            entry["reason"] = "anchor identity differs"
            continue
        if any(not isinstance(v.get("source"), str) or not v["source"] for v in (a, b)):
            entry["reason"] = "observation source missing"
            continue
        if any(v.get("samplingIssue") for v in (a, b)):
            entry["reason"] = "sparse progression samples"
            continue
        if a["kind"] == "animation-start" and (
            not a.get("eventType") or a.get("eventType") != b.get("eventType")
        ):
            entry["reason"] = "animation event types differ or are missing"
            continue
        if a["kind"] == "wheel" and (a.get("trusted") is not True or b.get("trusted") is not True):
            entry["reason"] = "wheel input is untrusted"
            continue
        if a["kind"] == "wheel" and any(
            a.get(k) != b.get(k) or a.get(k) is None
            for k in ("trusted", "deltaX", "deltaY", "deltaMode")
        ):
            entry["reason"] = "wheel input differs or is missing"
            continue
        intervals = [_interval(v.get("intervalMs")) for v in (a, b)]
        if any(v is None for v in intervals):
            entry["reason"] = "invalid observation interval"
            continue
        first, second = intervals
        assert first is not None and second is not None
        entry["status"] = "observed"
        entry["rawDeltaMs"] = _subtract(second, first)
        pairs[name] = (first, second)
    for row in rows:
        if row["id"] not in pairs:
            continue
        ref, impl = pairs[row["id"]]
        for basis in BASES:
            if basis not in pairs:
                row["relative"][basis] = {"status": "unresolved", "reason": "missing or ambiguous basis"}
                continue
            ref_basis, impl_basis = pairs[basis]
            # The same observed event subtracted from itself is exactly zero.
            rel = [[0.0, 0.0]] * 2 if row["id"] == basis else [_subtract(ref, ref_basis), _subtract(impl, impl_basis)]
            row["relative"][basis] = {
                "status": "observed", "referenceMs": rel[0], "candidateMs": rel[1],
                "deltaMs": _subtract(rel[1], rel[0]),
            }
    if reference.get("viewport") != candidate.get("viewport"):
        issues.append("viewport differs")
    for name, report in (("reference", reference), ("candidate", candidate)):
        if isinstance(report.get("issues"), list):
            issues.extend(name + ": " + str(issue) for issue in report["issues"])
        if report.get("truncated") is True:
            issues.append(name + " event buffer truncated")
        if report.get("complete") is not True:
            issues.append(name + " observation window incomplete")
    if not rows:
        issues.append("no observed anchors")
    unresolved = sum(r["status"] != "observed" for r in rows)
    return {
        "schemaVersion": 1, "scope": "event timing diagnostic", "acceptanceEligible": False,
        "wholeCloneCertified": False, "status": "incomplete" if unresolved or issues else "observed",
        "deltaConvention": "candidate minus reference", "anchors": rows, "issues": issues,
        "coverage": {"observed": len(rows) - unresolved, "unresolved": unresolved},
        "limitations": ["Relative alignment does not erase raw navigation delays.",
                        "No rendered pixel, cadence or interaction fidelity verdict is derived.",
                        "A missing event may occur after the recorded window."],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if any(args.out.resolve() == p.resolve() or (
            args.out.exists() and p.exists() and args.out.samefile(p)
        ) for p in (args.reference, args.candidate)):
            raise ValueError("Output must differ from input captures")
        documents = [json.loads(p.read_text()) for p in (args.reference, args.candidate)]
        if not all(isinstance(d, dict) for d in documents):
            raise ValueError("Expected capture objects")
        result = compare_event_timing(*documents)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        print(f"event timing {result['status']}: {args.out}")
        return 0 if result["status"] == "observed" else 2
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
