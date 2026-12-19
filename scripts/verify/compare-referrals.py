#!/usr/bin/env python3
"""Compare declared release referral windows from saved GitHub traffic snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


class InvalidSnapshot(ValueError):
    """The saved evidence cannot support a paired comparison."""


def timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise InvalidSnapshot("Timestamps must be ISO 8601 strings with a UTC offset")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidSnapshot("Invalid timestamp") from exc
    if result.utcoffset() != timedelta(0):
        raise InvalidSnapshot("Use UTC timestamps")
    return result


def count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise InvalidSnapshot("Counts must be nonnegative integers")
    return value


def validate(snapshot: dict[str, Any]) -> dict[str, Any]:
    try:
        for key in ("repository", "version", "revision"):
            if not isinstance(snapshot[key], str) or not snapshot[key].strip():
                raise InvalidSnapshot(f"Missing {key}")
        published = timestamp(snapshot["published_at"])
        retrieved = timestamp(snapshot["retrieved_at"])
        period = snapshot["period"]
        first, last = timestamp(period["first"]), timestamp(period["last"])
        if first.time() != datetime.min.time() or last.time() != datetime.min.time():
            raise InvalidSnapshot("Daily windows must start at UTC midnight")
        if count(period["days"]) != 14 or last - first != timedelta(days=13):
            raise InvalidSnapshot("Require 14 consecutive UTC dates")
        if first.date() <= published.date():
            raise InvalidSnapshot("Exclude the publication date from measured traffic")
        if retrieved.date() != last.date() + timedelta(days=1):
            raise InvalidSnapshot("Retrieve immediately after the 14 complete UTC days")
        if count(period["uniques"]) > count(period["count"]):
            raise InvalidSnapshot("Unique visitors exceed views")
        referrals = snapshot["referrers"]
        if (
            referrals["window_first"] != period["first"]
            or referrals["window_last"] != period["last"]
        ):
            raise InvalidSnapshot("Declared referrer window differs from view window")
        if abs(timestamp(referrals["retrieved_at"]) - retrieved) > timedelta(minutes=5):
            raise InvalidSnapshot("Views and referrers must be collected within five minutes")
        if not isinstance(referrals["selected"], list):
            raise InvalidSnapshot("Selected referrers must be an array")
        sources: dict[str, dict[str, int]] = {}
        for row in referrals["selected"]:
            name = row["referrer"]
            if not isinstance(name, str) or not name.strip() or name.casefold() in sources:
                raise InvalidSnapshot("Referrer names must be nonempty and unique")
            views, unique = count(row["count"]), count(row["uniques"])
            if unique > views:
                raise InvalidSnapshot("Unique referrals exceed referral views")
            sources[name.casefold()] = {"count": views, "uniques": unique}
        if count(referrals["reported_sources"]) < len(sources):
            raise InvalidSnapshot("Selected sources exceed the reported source count")
    except (KeyError, TypeError) as exc:
        raise InvalidSnapshot("Snapshot is missing required fields or has invalid types") from exc
    return {"first": first, "last": last, "published": published, "sources": sources}


def compare(baseline: dict[str, Any], candidate: dict[str, Any] | None) -> dict[str, Any]:
    before = validate(baseline)
    result: dict[str, Any] = {
        "status": "INCOMPLETE",
        "baseline": {key: baseline[key] for key in ("repository", "version", "revision", "period")},
        "measurement": "Observed referral visits under collector-declared 14-day windows",
        "limitations": [
            "Top-referrer absence is unknown, not zero.",
            "GitHub aggregate referrers do not independently establish daily attribution.",
            "Visits do not measure search rank, impressions or AI-answer citations.",
            "Before/after differences do not establish causality.",
        ],
    }
    if candidate is None:
        result["reason"] = "No complete post-release candidate snapshot"
        return result
    after = validate(candidate)
    if baseline["repository"] != candidate["repository"]:
        raise InvalidSnapshot("Repository mismatch")
    if baseline["version"] == candidate["version"] or baseline["revision"] == candidate["revision"]:
        raise InvalidSnapshot("Require distinct public release versions and revisions")
    if before["last"].date() >= after["published"].date():
        raise InvalidSnapshot("Baseline must end before candidate publication")
    if before["last"] >= after["first"]:
        raise InvalidSnapshot("Comparison windows overlap or are reversed")
    names = sorted(before["sources"].keys() | after["sources"].keys())
    rows = []
    for name in names:
        old, new = before["sources"].get(name), after["sources"].get(name)
        rows.append(
            {
                "referrer": name,
                "baseline": old,
                "candidate": new,
                "count_delta": new["count"] - old["count"]
                if old is not None and new is not None
                else None,
            }
        )
    result.update(
        status="COMPLETE",
        candidate={key: candidate[key] for key in ("version", "revision", "period")},
        referrers=rows,
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    evidence: dict[str, str] = {}
    try:
        inputs: list[dict[str, Any] | None] = []
        for path in (args.baseline, args.candidate):
            if path is None:
                inputs.append(None)
                continue
            raw = path.read_bytes()
            evidence[str(path)] = hashlib.sha256(raw).hexdigest()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise InvalidSnapshot("Snapshot must be a JSON object")
            inputs.append(data)
        baseline = inputs[0]
        if baseline is None:
            raise InvalidSnapshot("Baseline snapshot is required")
        result = compare(baseline, inputs[1])
    except (OSError, ValueError) as exc:
        result = {"status": "INCOMPLETE", "reason": str(exc)}
    result["evidenceSHA256"] = evidence
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "COMPLETE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
