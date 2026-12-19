"""Evaluate a frozen measurement plan and keep a diagnostic build selection."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from .clone_cycle import repair_cycle
from .clone_regression import compare_runs

Record = dict[str, Any]
_PLAN = {"site", "profile", "frames", "actions", "distances"}
_RUN = {"site", "profile", "build", "rows", "actions", "distances", "errors"}
_ROW = {"id", "group", "ref", "ssim", "ae", "issues"}


def _object(items: list[tuple[str, Any]]) -> Record:
    result: Record = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _load(path: Path) -> tuple[Record, str]:
    raw = path.read_bytes()
    data = json.loads(raw, object_pairs_hook=_object)
    if not isinstance(data, dict):
        raise ValueError(f"expected an object in {path}")
    return data, hashlib.sha256(raw).hexdigest()


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_plan(plan: Record) -> None:
    if set(plan) != _PLAN or not all(_text(plan[k]) for k in ("site", "profile")):
        raise ValueError("expected site, profile, frames, actions and distances")
    frames = plan["frames"]
    if (
        not isinstance(frames, dict)
        or not frames
        or not all(_text(k) and _text(v) for k, v in frames.items())
    ):
        raise ValueError("frames must map distinct frame IDs to groups")
    for field in ("actions", "distances"):
        names = plan[field]
        if (
            not isinstance(names, list)
            or not names
            or not all(_text(v) for v in names)
            or len(set(names)) != len(names)
        ):
            raise ValueError(f"expected distinct required {field}")


def _guard(record: Record, plan: Record) -> Record:
    """Route any missing or unsupported evidence to HOLD, including bilateral gaps."""
    issues = []
    if set(record) != _RUN:
        issues.append("unknown-or-missing-fields")
    for field in ("site", "profile"):
        if record.get(field) != plan[field]:
            issues.append(f"plan-{field}")
    for field in ("actions", "distances"):
        values = record.get(field)
        if not isinstance(values, dict) or set(values) != set(plan[field]):
            issues.append(f"plan-{field}")
    rows = record.get("rows")
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and set(row) == _ROW and _text(row["id"]) for row in rows
    ):
        issues.append("invalid-row-schema")
    elif (
        len(rows) != len(plan["frames"])
        or {row["id"]: row["group"] for row in rows} != plan["frames"]
    ):
        issues.append("plan-frames")
    if issues:
        # Preserve the raw record. Reject the complete submission when its
        # schema drifts, even if both arms omit the same measurements.
        return {
            "site": plan["site"],
            "profile": plan["profile"],
            "build": record.get("build"),
            "rows": [],
            "actions": {},
            "distances": {},
            "errors": issues,
        }
    return record


def evaluate(plan_path: Path, baseline: Path, candidates: list[Path], digest: str) -> Record:
    """Read each receipt once, in proposal order. Never write into a build."""
    if not 1 <= len(candidates) <= 3:
        raise ValueError("provide one to three candidates")
    plan, actual = _load(plan_path)
    if actual != digest:
        raise ValueError("protocol SHA-256 mismatch")
    _check_plan(plan)
    inputs = []
    records = {}
    for i, path in enumerate([baseline, *candidates]):
        label = f"candidate-{i}" if i else "baseline"
        try:
            raw, sha = _load(path)
            record = _guard(raw, plan)
            problems = record["errors"] if raw is not record else []
        except (ValueError, OSError) as exc:
            record = {}
            sha = None
            problems = [str(exc)]
        records[label] = record
        inputs.append({"id": label, "file": str(path), "sha256": sha, "issues": problems})
    original = records.pop("baseline")
    report = repair_cycle(original, records, records.__getitem__)
    baseline_check = compare_runs(original, original)
    selected = "baseline" if baseline_check["decision"] != "HOLD" else None
    for attempt, receipt in zip(report["attempts"], inputs[1:], strict=True):
        if attempt["decision"] == "IMPROVED":
            selected = attempt["proposal"]
        if receipt["issues"]:
            attempt["reasons"].extend(receipt["issues"])
    report.update(
        protocolSha256=actual,
        inputs=inputs,
        selected=selected,
        wholeCloneCertified=False,
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ui_clone.fast repair-cycle", description=__doc__
    )
    parser.add_argument("protocol", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidates", nargs="+", type=Path)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.protocol, args.baseline, args.candidates, args.protocol_sha256)
        payload = json.dumps(report, allow_nan=False, indent=2)
        # Publish a complete file without replacing any existing evidence.
        with NamedTemporaryFile(dir=args.out.parent, mode="w") as temp:
            temp.write(payload + "\n")
            temp.flush()
            os.link(temp.name, args.out)
    except (OSError, ValueError) as exc:
        print(f"repair-cycle: {exc}", file=sys.stderr)
        return 2
    for attempt in report["attempts"]:
        print(attempt["proposal"], attempt["decision"])
    if any(a["decision"] == "HOLD" for a in report["attempts"]):
        return 2
    return 0 if report["selected"] != "baseline" else 1
