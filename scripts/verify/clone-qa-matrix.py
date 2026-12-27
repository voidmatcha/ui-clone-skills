#!/usr/bin/env python3
"""Compare saved QA reports for an explicit site, route and viewport matrix.

Run --manifest matrix.json --out fresh-result.json. No browser or URL is opened.
Manifest schemaVersion 1 requires cases with id, cohort (development/independent),
refUrl, implUrl, widths, baseline (two paths), candidate (one or more paths).
Paths are relative to the manifest. URL/width pairs cannot cross cohorts.
Copies and recognized capture runs cannot be reused across cases or arms.
Exit 0 UNCHANGED, 1 REVIEW, 2 INVALID, 3 INCONCLUSIVE. None certifies a clone.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

SPEC = importlib.util.spec_from_file_location(
    "clone_qa_comparator", Path(__file__).with_name("clone-qa-benchmark.py")
)
assert SPEC and SPEC.loader
COMPARATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPARATOR)
COHORTS = ("development", "independent")
NOT_MEASURED = frozenset(
    {
        "unmeasurable",
        "not-measured",
        "not-run",
        "skip",
        "skipped",
        "stale",
        "incomplete",
        "unknown",
        "error",
    }
)


def capture_identities(report: dict[str, Any]) -> set[str]:
    """Recognize existing run receipts without requiring new metadata."""
    result = set()
    for name in ("runId", "attemptId"):
        if isinstance(report.get(name), str) and report[name]:
            result.add(str(report[name]))
    scope = report.get("scope")
    artifact = scope.get("artifactRoot") if isinstance(scope, dict) else None
    if isinstance(artifact, str):
        parts = artifact.split("/")
        if "qa-attempts" in parts:
            index = parts.index("qa-attempts") + 1
            if index < len(parts) and parts[index]:
                result.add(parts[index])
    return result


def mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"invalid report object: {label}")
    return value


def verdict(values: list[str]) -> str:
    return next(
        (value for value in ("INVALID", "REVIEW", "INCONCLUSIVE") if value in values), "UNCHANGED"
    )


def manifest_cases(path: Path) -> list[dict[str, Any]]:
    manifest = json.loads(path.read_text())
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 1:
        raise ValueError("manifest schemaVersion must be 1")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("manifest must declare nonempty cases")
    ids: set[str] = set()
    scopes: set[tuple[Any, ...]] = set()
    inodes: set[tuple[int, int]] = set()
    digests: set[str] = set()
    captures: set[str] = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"]:
            raise ValueError("each case requires a nonempty id")
        if case["id"] in ids:
            raise ValueError(f"duplicate case id: {case['id']}")
        ids.add(case["id"])
        if case.get("cohort") not in COHORTS:
            raise ValueError(f"case {case['id']} requires development or independent cohort")
        for key in ("refUrl", "implUrl"):
            if not isinstance(case.get(key), str):
                raise ValueError(f"case {case['id']} requires string {key}")
            parsed = urlsplit(case[key])
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.netloc
                or parsed.username
                or parsed.password
            ):
                raise ValueError(
                    f"case {case['id']} requires a public-form {key} without credentials"
                )
        widths = case.get("widths")
        if (
            not isinstance(widths, list)
            or not widths
            or any(type(w) is not int or w < 1 for w in widths)
            or len(set(widths)) != len(widths)
        ):
            raise ValueError(f"case {case['id']} requires distinct positive widths")
        for width in widths:
            scope_key = (case["refUrl"], width)
            if scope_key in scopes:
                raise ValueError(f"duplicate URL/viewport case: {case['id']}")
            scopes.add(scope_key)
        for arm, minimum, maximum in (("baseline", 2, 2), ("candidate", 1, None)):
            values = case.get(arm)
            if (
                not isinstance(values, list)
                or len(values) < minimum
                or (maximum is not None and len(values) > maximum)
                or any(not isinstance(value, str) or not value for value in values)
            ):
                raise ValueError(f"case {case['id']} has invalid {arm} paths")
            for value in values:
                source = path.parent / value
                stat = source.stat()
                inode = (stat.st_dev, stat.st_ino)
                if inode in inodes:
                    raise ValueError(f"report reused across cases or arms: {source}")
                inodes.add(inode)
                raw = json.loads(source.read_text())
                digest = hashlib.sha256(
                    json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
                ).hexdigest()
                if digest in digests:
                    raise ValueError(f"copied report reused across cases or arms: {source}")
                digests.add(digest)
                for run in capture_identities(mapping(raw, "report")):
                    if run in captures:
                        raise ValueError(f"capture run reused across cases or arms: {source}")
                    captures.add(run)

    return cases


def coverage(report: dict[str, Any]) -> dict[str, Any]:
    """Retain measured mismatches and missing samples separately from passes."""
    fidelity = mapping(report.get("fidelity", {}), "fidelity")
    settled = mapping(fidelity.get("settled", {}), "fidelity.settled")
    fidelity_widths = mapping(settled.get("widths", {}), "fidelity.settled.widths")
    widths = {}
    for width, data in report["widths"].items():
        counts: Counter[str] = Counter()
        for row in data["slices"]:
            layers = [row, row.get("rendered") or {}]
            unstable = any(
                isinstance(layer.get("selfCalibration"), dict)
                and layer["selfCalibration"].get("pass") is False
                for layer in layers
            )
            missing = any(
                layer.get("unmeasurable") is True or layer.get("status") in NOT_MEASURED
                for layer in layers
            )
            if unstable or missing:
                counts["unmeasurable"] += 1
            elif any(layer.get("status") == "noise-bound" for layer in layers):
                counts["noiseBound"] += 1
            elif row.get("pass") is True and not any(
                layer.get("pass") is False for layer in layers
            ):
                counts["pass"] += 1
            else:
                counts["fail"] += 1
        checks = Counter(
            "unmeasurable"
            if row.get("unmeasurable") is True or row.get("status") in NOT_MEASURED
            else "pass"
            if row.get("pass") is True
            else "fail"
            for row in data["checks"]
        )
        widths[width] = {
            "slices": dict(counts),
            "sliceCount": len(data["slices"]),
            "checks": dict(checks),
            "scrollStatus": data.get("scrollStatus"),
            "scrollIssue": data.get("scrollIssue"),
            "heightPass": data.get("heightPass"),
            "scrollCoverage": data.get("scrollCoverage"),
            "docHeightRef": data.get("docHeightRef"),
            "ssim": mapping(fidelity_widths.get(width, {}), f"fidelity width {width}").get("ssim"),
        }
    expected = report["scope"].get(
        "requiredRenderedWidths", report["scope"].get("requiredWidths", [])
    )
    return {
        "officialVerdict": report["verdict"],
        "completionTier": report["completion"].get("tier"),
        "executedWidths": report["scope"].get("executedWidths"),
        "missingWidths": [w for w in expected if str(w) not in widths],
        "missingRequestedWidths": [
            w for w in report["scope"].get("requestedWidths", []) if str(w) not in widths
        ],
        "widths": widths,
    }


def compare_matrix(path: Path) -> dict[str, Any]:
    cases = manifest_cases(path)
    results = []
    for case in cases:
        paths = [path.parent / value for value in case["baseline"] + case["candidate"]]
        try:
            reports = [COMPARATOR.read_report(source) for source in paths]
            for report in reports:
                if (
                    report["refUrl"] != case["refUrl"]
                    or report["implUrl"] != case["implUrl"]
                    or set(report["scope"].get("requestedWidths", [])) != set(case["widths"])
                ):
                    raise ValueError("report URL or requested widths differ from manifest")
            comparison = COMPARATOR.compare(paths)
            result = {
                "id": case["id"],
                "cohort": case["cohort"],
                "refUrl": case["refUrl"],
                "implUrl": case["implUrl"],
                "widths": case["widths"],
                "verdict": comparison["verdict"],
                "comparison": comparison,
                "coverage": [coverage(report) for report in reports],
            }
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            result = {
                "id": case["id"],
                "cohort": case["cohort"],
                "verdict": "INVALID",
                "error": str(exc),
            }
        results.append(result)
    cohorts = {}
    for name in COHORTS:
        members = [result for result in results if result["cohort"] == name]
        cohorts[name] = {
            "caseCount": len(members),
            "verdict": verdict([result["verdict"] for result in members])
            if members
            else "NOT_MEASURED",
            "counts": dict(Counter(result["verdict"] for result in members)),
            "fieldChanges": dict(
                sum(
                    (Counter(result.get("comparison", {}).get("counts", {})) for result in members),
                    Counter(),
                )
            ),
        }
    return {
        "schemaVersion": 1,
        "diagnosticOnly": True,
        "manifest": str(path),
        "manifestSha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "verdict": verdict([result["verdict"] for result in results]),
        "cohorts": cohorts,
        "cases": results,
        "limits": [
            "Cohorts are declared by the manifest author. Independence and blindness are not established by labels.",
            "Development evidence is never pooled into independent evaluation.",
            "UNCHANGED compares reports and does not imply measured fidelity or a passing clone.",
            "Missing widths, unreachable scroll and unstable references retain their official coverage limits.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = compare_matrix(args.manifest)
        serialized = json.dumps(result, indent=2, allow_nan=False) + "\n"
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x") as stream:
            stream.write(serialized)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"invalid matrix or fresh output: {exc}\n")
    print(
        json.dumps(
            {"verdict": result["verdict"], "cohorts": result["cohorts"], "out": str(args.out)}
        )
    )
    return {"UNCHANGED": 0, "REVIEW": 1, "INVALID": 2, "INCONCLUSIVE": 3}[result["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
