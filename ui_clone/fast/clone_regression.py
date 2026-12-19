"""Fail-closed, diagnostic-only comparison of paired clone measurements.

The caller must bind each build hash to its actual capture. This flat contract has
no timestamps or capture receipts, so this guard cannot establish freshness,
source authenticity, protocol completeness, or full-site acceptance.
"""

from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import urlsplit

Record = dict[str, Any]
Key = tuple[str, str, str]
_SHA = re.compile(r"[0-9a-fA-F]{64}\Z")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(_text(item) for item in value)


def _read(value: Any, side: str, holds: list[str]) -> tuple[Record, dict[Key, Record]]:
    if not isinstance(value, dict):
        holds.append(f"{side}:invalid-run")
        return {}, {}
    run = value
    try:
        url = urlsplit(run.get("site", ""))
        site_valid = url.scheme in {"http", "https"} and bool(url.hostname) and not url.username
    except (TypeError, ValueError, AttributeError):
        site_valid = False
    if not site_valid:
        holds.append(f"{side}:invalid-site")
    if not _text(run.get("profile")):
        holds.append(f"{side}:invalid-profile")
    if not isinstance(run.get("build"), str) or not _SHA.fullmatch(run["build"]):
        holds.append(f"{side}:invalid-build")
    actions = run.get("actions")
    if not isinstance(actions, dict) or not all(
        _text(key) and type(passed) is bool for key, passed in actions.items()
    ):
        holds.append(f"{side}:invalid-actions")
    if not _strings(run.get("errors")):
        holds.append(f"{side}:invalid-errors")
    rows = run.get("rows")
    result: dict[Key, Record] = {}
    if not isinstance(rows, list) or not rows:
        holds.append(f"{side}:empty-or-invalid-rows")
        return run, result
    for index, row in enumerate(rows):
        label = f"{side}:row-{index}"
        if not isinstance(row, dict) or not all(_text(row.get(k)) for k in ("id", "group")):
            holds.append(f"{label}:invalid-identity")
            continue
        ref, ssim, ae = row.get("ref"), row.get("ssim"), row.get("ae")
        if not isinstance(ref, str) or not _SHA.fullmatch(ref):
            holds.append(f"{label}:invalid-reference")
            continue
        if (
            not isinstance(ssim, float | int)
            or isinstance(ssim, bool)
            or not -1 <= ssim <= 1
            or not math.isfinite(ssim)
            or type(ae) is not int
            or not 0 <= ae <= 2**53 - 1
            or not _strings(row.get("issues"))
        ):
            holds.append(f"{label}:invalid-measurement")
            continue
        key = (row["group"], row["id"], ref.lower())
        if key in result:
            holds.append(f"{label}:duplicate-key")
            continue
        result[key] = row
        if row["issues"]:
            holds.append(f"{label}:uncertain:" + ",".join(row["issues"]))
    return run, result


def compare_runs(before: dict, after: dict) -> dict:
    """Compare exact paired rows; any HOLD takes precedence over known losses.

    No tolerance or cross-frame compensation is applied. Summary means use only
    valid exact pairs within each group. Empty action sets mean visual-only
    coverage, never an assertion that site interactions passed. A repeated build
    with changed observations is held as unattributable measurement drift.
    """
    holds: list[str] = []
    losses: list[str] = []
    left, old = _read(before, "before", holds)
    right, new = _read(after, "after", holds)
    for field in ("site", "profile"):
        if left.get(field) != right.get(field):
            holds.append(f"different-{field}")
    actions_before, actions_after = left.get("actions"), right.get("actions")
    action_deltas = []
    if isinstance(actions_before, dict) and isinstance(actions_after, dict):
        if set(actions_before) != set(actions_after):
            holds.append("different-action-set")
        for name in sorted(set(actions_before) & set(actions_after), key=str):
            a, b = actions_before[name], actions_after[name]
            if type(a) is not bool or type(b) is not bool:
                continue
            action_deltas.append({"id": name, "before": a, "after": b})
            if a and not b:
                losses.append(f"action-loss:{name}")
            elif not b:
                holds.append(f"action-still-failing:{name}")
    if _strings(left.get("errors")) and left["errors"]:
        holds.append("before:errors")
    if _strings(right.get("errors")) and right["errors"]:
        losses.append("after:errors")
    # Distances are non-negative, lower-is-better measurements. A null
    # observation is a coverage gap, never a zero-error match.
    distances = []
    left_gaps, right_gaps = left.get("distances", {}), right.get("distances", {})
    if not isinstance(left_gaps, dict) or not isinstance(right_gaps, dict):
        holds.append("invalid-distances")
    elif set(left_gaps) != set(right_gaps):
        holds.append("different-distance-set")
    else:
        for name in sorted(left_gaps, key=str):
            d0, d1 = left_gaps[name], right_gaps[name]
            if not _text(name) or not all(
                type(v) in (int, float) and 0 <= v <= 2**53 - 1 and math.isfinite(v)
                for v in (d0, d1)
            ):
                holds.append("unmeasured-distance")
                continue
            distances.append(dict(id=name, before=d0, after=d1))
            if d1 > d0:
                losses.append(f"distance-loss:{name}")
    rows: list[Record] = []
    paired: list[Record] = []
    for key in sorted(old.keys() | new.keys()):
        group, identity, ref = key
        row: Record = {"id": identity, "group": group, "ref": ref}
        a, b = old.get(key), new.get(key)
        if a is None or b is None:
            row["status"] = "extra" if a is None else "missing"
            holds.append(f"{row['status']}-row:{group}:{identity}:{ref}")
        else:
            ds, da = b["ssim"] - a["ssim"], b["ae"] - a["ae"]
            lost = ds < 0 or da > 0
            exact_lost = a["ssim"] == 1 and a["ae"] == 0 and (b["ssim"] != 1 or b["ae"] != 0)
            valid = not a["issues"] and not b["issues"]
            row.update(
                before={k: a[k] for k in ("ssim", "ae", "issues")},
                after={k: b[k] for k in ("ssim", "ae", "issues")},
                delta={"ssim": ds, "ae": da},
                exactLost=exact_lost,
                status="uncertain"
                if not valid
                else "loss"
                if lost
                else "gain"
                if ds > 0 or da < 0
                else "unchanged",
            )
            if lost:
                losses.append(f"frame-loss:{group}:{identity}:{ref}")
            if valid:
                paired.append(row)
        rows.append(row)
    if (
        isinstance(left.get("build"), str)
        and isinstance(right.get("build"), str)
        and left["build"].lower() == right["build"].lower()
        and (
            old != new
            or left_gaps != right_gaps
            or actions_before != actions_after
            or left.get("errors") != right.get("errors")
        )
    ):
        holds.append("same-build-observation-drift")
    groups: Record = {}
    for group in sorted({row["group"] for row in rows}):
        matched = [row for row in paired if row["group"] == group]
        summary: Record = {
            "rows": sum(row["group"] == group for row in rows),
            "validPairs": len(matched),
        }
        if matched:
            summary.update(
                before={
                    k: math.fsum(row["before"][k] for row in matched) / len(matched)
                    for k in ("ssim", "ae")
                },
                after={
                    k: math.fsum(row["after"][k] for row in matched) / len(matched)
                    for k in ("ssim", "ae")
                },
                losses=sum(row["status"] == "loss" for row in matched),
                gains=sum(row["status"] == "gain" for row in matched),
                exactLost=sum(row["exactLost"] for row in matched),
            )
        groups[group] = summary
    improved = any(row["status"] == "gain" for row in paired) or any(
        not row["before"] and row["after"] for row in action_deltas
    )
    improved = improved or any(row["before"] > row["after"] for row in distances)
    decision = (
        "HOLD" if holds else "REGRESSION" if losses else "IMPROVED" if improved else "UNCHANGED"
    )
    return {
        "decision": decision,
        "acceptanceEligible": False,
        "reasons": holds + losses,
        "rows": rows,
        "actions": action_deltas,
        "distances": distances,
        "summary": {"groups": groups, "validPairs": len(paired), "held": bool(holds)},
    }


def main() -> int:
    """Compare two explicit JSON records without writing to the capture tree."""
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()

    def unique(entries: list[tuple[str, Any]]) -> Record:
        result: Record = {}
        for key, value in entries:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    report: Record
    try:
        before, after = (
            json.loads(p.read_bytes(), object_pairs_hook=unique)
            for p in (args.baseline, args.candidate)
        )
        report = compare_runs(before, after)
    except (OSError, ValueError, OverflowError, RecursionError):
        report = dict(
            decision="HOLD", reasons=["invalid-or-unreadable-json"], acceptanceEligible=False
        )
    print(json.dumps(report, allow_nan=False))
    return {"HOLD": 2, "REGRESSION": 1}.get(report["decision"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
