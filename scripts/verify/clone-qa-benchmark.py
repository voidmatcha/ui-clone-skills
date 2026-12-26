#!/usr/bin/env python3
"""Compare immutable official QA reports against two repeat baseline captures.

Exit 0 means all compared fields agree, 1 means a review is required,
2 means invalid or incomparable inputs, 3 means existing variance is inconclusive. This command never certifies a clone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

MISSING = {"missing": True}
FIELDS = frozenset(
    {
        "pass",
        "status",
        "outcome",
        "verdict",
        "tier",
        "fastQaTier",
        "detail",
        "reason",
        "message",
        "unmeasurable",
        "ssim",
        "diffFraction",
        "heightPass",
        "scrollStatus",
        "scrollIssue",
        "scrollIssueCode",
        "docHeightRef",
        "docHeightImpl",
        "checked",
        "measured",
        "missing",
        "samples",
        "sliceCount",
        "coverage",
        "coverageText",
        "incompleteReasons",
        "notMeasured",
        "checkerLimits",
        "requiredWidths",
        "executedWidths",
        "mean",
        "worst",
        "trajectory",
        "endpointComparisons",
        "timingMatched",
        "applicable",
        "schemaVersion",
        "effectiveSsimThreshold",
        "effectiveSliceThreshold",
    }
)
TREES = ("health", "widths", "gpu", "gpuTrack", "opaqueFrames", "completion", "fidelity", "scope")


def read_report(path: Path) -> dict[str, Any]:
    def invalid_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON value {value}")

    def finite_float(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("non-finite JSON number")
        return result

    value = json.loads(path.read_text(), parse_constant=invalid_constant, parse_float=finite_float)
    if not isinstance(value, dict):
        raise ValueError(f"report is not an object: {path}")
    for key in (
        "component",
        "refUrl",
        "implUrl",
        "verdict",
        "pass",
        "widths",
        "health",
        "completion",
        "scope",
        "checker",
        "implementationInputs",
    ):
        if key not in value:
            raise ValueError(f"missing {key}: {path}")
    for key in ("completion", "scope", "health", "checker", "implementationInputs"):
        if not isinstance(value[key], dict):
            raise ValueError(f"invalid {key}: {path}")
    if not isinstance(value["widths"], dict) or not value["widths"]:
        raise ValueError(f"no executed widths: {path}")
    checker = value["checker"]
    if (
        not isinstance(checker, dict)
        or not checker.get("treeSha256")
        or value["completion"].get("gradedBy") != checker
    ):
        raise ValueError(f"missing or inconsistent checker binding: {path}")
    binding = value["implementationInputs"]
    if not isinstance(binding, dict) or not binding.get("files"):
        raise ValueError(f"missing implementation file hashes: {path}")
    for width, row in value["widths"].items():
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("checks"), list)
            or not isinstance(row.get("slices"), list)
        ):
            raise ValueError(f"missing checks or slices at width {width}: {path}")
        if any(not isinstance(check, dict) or not check.get("name") for check in row["checks"]):
            raise ValueError(f"invalid check at width {width}: {path}")
        for item in row["slices"]:
            if not isinstance(item, dict) or type(item.get("offset")) not in (int, float):
                raise ValueError(f"invalid slice at width {width}: {path}")
            if item.get("rendered") is not None and not isinstance(item["rendered"], dict):
                raise ValueError(f"invalid rendered slice at width {width}: {path}")
    return value


def evidence_kind(field: str) -> str:
    if "/selfCalibration/" in field or field.endswith("/referenceUnstable"):
        return "reference-calibration"
    if "/reference/" in field or "/mediaPhase/ref" in field:
        return "captured-reference"
    return "outcome-or-measurement"


def eligibility_binding(report: dict[str, Any]) -> str | bool | None:
    scope = report["scope"]
    # Final sweeps start eligible. apply_completion_scope can subsequently
    # veto eligibility without changing the request. Keep legacy bindings
    # when mode is unavailable, and require evidence for a final veto.
    if "acceptanceEligible" not in scope:
        return None
    eligible = scope["acceptanceEligible"]
    if not isinstance(eligible, bool):
        raise ValueError("invalid scope.acceptanceEligible")
    if scope.get("mode") != "final":
        return eligible
    if eligible is False:
        rows = scope.get("noiseBoundRows")
        widths = scope.get("stochasticWidths")
        noise = report.get("noiseBound")
        stochastic = report.get("stochastic")
        completion = report["completion"]
        if completion.get("fastQaTier", completion.get("tier")) == "PASS_WITH_CHECKER_LIMITS":
            raise ValueError("eligibility veto contradicts checker limits")
        if rows is None and widths is None:
            raise ValueError("unexplained final eligibility veto")
        if rows is not None and not (
            type(rows) is int
            and rows > 0
            and isinstance(noise, dict)
            and type(noise.get("rows")) is int
            and noise["rows"] == rows
        ):
            raise ValueError("inconsistent noise-bound veto")
        if widths is not None and not (
            isinstance(widths, list)
            and widths
            and isinstance(stochastic, dict)
            and stochastic.get("widths") == widths
            and all(type(w) is int and str(w) in report["widths"] for w in widths)
        ):
            raise ValueError("inconsistent stochastic veto")
    return "final"


def identity(report: dict[str, Any]) -> dict[str, Any]:
    scope = report["scope"]
    return {
        **{k: report[k] for k in ("component", "refUrl", "implUrl")},
        "implementationFiles": report["implementationInputs"]["files"],
        "eligibilityBinding": eligibility_binding(report),
        "scope": {
            k: scope.get(k)
            for k in (
                "entryTarget",
                "entrySelector",
                "mode",
                "acceptanceScope",
                "requiredWidths",
                "requiredRenderedWidths",
                "requiredBandWidths",
                "requestedWidths",
                "bandWidths",
                "primaryWidth",
                "diagnosticOnly",
                "hoverReplay",
            )
        },
    }


def identified_rows(rows: list[Any]) -> list[tuple[str, Any]]:
    """Use semantic identity and retain unresolved duplicates as one observation pool."""
    groups: dict[str, list[Any]] = {}
    for index, row in enumerate(rows):
        label = str(index)
        if isinstance(row, dict):
            for key in ("name", "offset", "surfaceIndex", "slug", "id", "selector"):
                if key in row:
                    label = str(row[key])
                    break
        groups.setdefault(label, []).append(row)
    result = []
    for label, group in groups.items():
        if len(group) == 1:
            result.append((label, group[0]))
            continue
        subgroups: dict[str, list[Any]] = {}
        for row in group:
            parts = {
                key: row[key]
                for key in ("selector", "property", "candidateId", "layer", "id")
                if isinstance(row, dict) and key in row
            }
            suffix = "@" + json.dumps(parts, sort_keys=True, separators=(",", ":")) if parts else ""
            subgroups.setdefault(label + suffix, []).append(row)
        for identity, subgroup in subgroups.items():
            result.append(
                (identity, subgroup[0] if len(subgroup) == 1 else {"__ambiguousRows": subgroup})
            )
    return result


def same_value(first: Any, second: Any) -> bool:
    # Boolean statuses must not compare equal to numeric metrics.
    if isinstance(first, bool) != isinstance(second, bool):
        return False
    return bool(first == second)


def numeric(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def classify_ambiguous(samples: list[Any]) -> tuple[str, list[str]]:
    """Compare numeric order statistics and category counts without pairing rows."""
    if not all(isinstance(sample, dict) and "ambiguousValues" in sample for sample in samples):
        return "novel-value", ["novel-value"] * (len(samples) - 2)
    pools = [sample["ambiguousValues"] for sample in samples]
    statuses = []
    for candidate in pools[2:]:
        baseline = pools[0] + pools[1]
        if baseline and candidate and all(numeric(value) for value in baseline + candidate):
            if len(pools[0]) == len(pools[1]) == len(candidate):
                # Sorted ranks are distribution observations, not target identities.
                changes = [
                    classify_samples(list(rank))[0]
                    for rank in zip(sorted(pools[0]), sorted(pools[1]), sorted(candidate))
                ]
            else:
                changes = [
                    classify_samples([reduce(pools[0]), reduce(pools[1]), reduce(candidate)])[0]
                    for reduce in (min, max)
                ]
            status = (
                "outside-baseline-range"
                if "outside-baseline-range" in changes
                else "stable-change"
                if "stable-change" in changes
                else "ambiguous-identity"
            )
        else:
            counts = [
                Counter(json.dumps(value, sort_keys=True) for value in pool)
                for pool in (pools[0], pools[1], candidate)
            ]
            status = (
                "novel-value"
                if any(
                    count < min(counts[0][key], counts[1][key])
                    or count > max(counts[0][key], counts[1][key])
                    for key in counts[0].keys() | counts[1].keys() | counts[2].keys()
                    for count in [counts[2][key]]
                )
                else "ambiguous-identity"
            )
        statuses.append(status)
    classification = next(
        (
            kind
            for kind in ("novel-value", "outside-baseline-range", "stable-change")
            if kind in statuses
        ),
        "ambiguous-identity",
    )
    return classification, statuses


def classify_samples(samples: list[Any]) -> tuple[str, list[str]]:
    if any(isinstance(sample, dict) and "ambiguousValues" in sample for sample in samples):
        return classify_ambiguous(samples)
    if any(isinstance(sample, dict) and "ambiguousRows" in sample for sample in samples):
        return "ambiguous-identity", ["ambiguous-identity"] * (len(samples) - 2)
    first, second, *candidates = samples
    if same_value(first, second):
        changed = [not same_value(first, item) for item in candidates]
        return (
            "stable-change" if any(changed) else "same",
            ["stable-change" if change else "same" for change in changed],
        )
    statuses = []
    for value in candidates:
        if numeric(first) and numeric(second) and numeric(value):
            statuses.append(
                "within-baseline-range"
                if min(first, second) <= value <= max(first, second)
                else "outside-baseline-range"
            )
        else:
            statuses.append(
                "observed-baseline-value"
                if any(same_value(value, before) for before in (first, second))
                else "novel-value"
            )
    classification = (
        "novel-value"
        if "novel-value" in statuses
        else "outside-baseline-range"
        if "outside-baseline-range" in statuses
        else "baseline-variable"
    )
    return classification, statuses


def fields(report: dict[str, Any]) -> dict[str, Any]:
    result = {k: report[k] for k in ("verdict", "pass")}

    def visit(value: Any, path: str, output: dict[str, Any] | None = None) -> None:
        output = result if output is None else output
        if isinstance(value, dict) and "__ambiguousRows" in value:
            observations = value["__ambiguousRows"]
            output[path + "/ambiguousCount"] = len(observations)
            output[path + "/rawObservations"] = {"ambiguousRows": observations}
            flattened: list[dict[str, Any]] = []
            for observation in observations:
                item: dict[str, Any] = {}
                visit(observation, "", item)
                flattened.append(item)
            for key in set().union(*(item.keys() for item in flattened)):
                output[path + key] = {
                    "ambiguousValues": [item.get(key, MISSING) for item in flattened]
                }
            return
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"reachableDiagnostics", "sequenceDiagnostics", "phaseDiagnosis"}:
                    continue
                target = f"{path}/{key}"
                if key in FIELDS and not isinstance(child, dict | list):
                    output[target] = child
                elif key in {"incompleteReasons", "notMeasured", "checkerLimits"}:
                    output[target] = child
                elif isinstance(child, dict | list):
                    visit(child, target, output)
        elif isinstance(value, list):
            output[path + "/count"] = len(value)
            if all(not isinstance(item, dict | list) for item in value):
                output[path] = value
                return
            for label, child in identified_rows(value):
                visit(child, f"{path}/{label}", output)

    for tree in TREES:
        visit(report.get(tree, MISSING), tree)
    for key in ("acceptanceEligible", "noiseBoundRows"):
        if key in report["scope"]:
            result[f"scope/{key}"] = report["scope"][key]
    for width, row in report["widths"].items():
        for label, slice_row in identified_rows(row["slices"]):

            def unstable(row: dict[str, Any]) -> bool:
                return any(
                    isinstance(layer.get("selfCalibration"), dict)
                    and layer["selfCalibration"].get("pass") is False
                    for layer in (row, row.get("rendered") or {})
                )

            result[f"widths/{width}/slices/{label}/referenceUnstable"] = (
                {"ambiguousValues": [unstable(item) for item in slice_row["__ambiguousRows"]]}
                if "__ambiguousRows" in slice_row
                else unstable(slice_row)
            )

    return result


def run_metadata(report: dict[str, Any], path: Path) -> dict[str, Any]:
    machine = report.get("machine", {})
    duration = None
    try:
        duration = (
            datetime.fromisoformat(machine["end"]["sampledAt"])
            - datetime.fromisoformat(machine["start"]["sampledAt"])
        ).total_seconds()
        if not math.isfinite(duration) or duration < 0:
            duration = None
    except (KeyError, TypeError, ValueError):
        pass
    return {
        "path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "checker": report["checker"],
        "machine": machine,
        "elapsedSeconds": duration,
    }


def compare(paths: list[Path]) -> dict[str, Any]:
    if len(paths) < 3:
        raise ValueError("two baseline reports and at least one candidate required")
    if len({(st.st_dev, st.st_ino) for st in map(Path.stat, paths)}) != len(paths):
        raise ValueError("each report must have a distinct path")
    reports = [read_report(p) for p in paths]
    identities = [identity(r) for r in reports]
    if any(item != identities[0] for item in identities[1:]):
        raise ValueError("reference, implementation file hashes or requested scope changed")
    if reports[0]["checker"] != reports[1]["checker"]:
        raise ValueError("baseline checker changed between repeats")
    values = [fields(r) for r in reports]
    rows = []
    for key in sorted(set().union(*(v.keys() for v in values))):
        samples = [v.get(key, MISSING) for v in values]
        classification, candidate_assessments = classify_samples(samples)
        rows.append(
            {
                "field": key,
                "values": samples,
                "classification": classification,
                "candidateAssessments": candidate_assessments,
                "evidenceKind": evidence_kind(key),
            }
        )
    counts = dict(Counter(row["classification"] for row in rows))
    return {
        "schemaVersion": 1,
        "diagnosticOnly": True,
        "identity": identities[0],
        "verdict": (
            "REVIEW"
            if any(
                counts.get(key)
                for key in ("stable-change", "outside-baseline-range", "novel-value")
            )
            else "INCONCLUSIVE"
            if counts.get("baseline-variable") or counts.get("ambiguous-identity")
            else "UNCHANGED"
        ),
        "counts": counts,
        "runs": [run_metadata(r, p) for r, p in zip(reports, paths)],
        "rows": rows,
        "limits": [
            "Two repeats do not bound all live-site variance.",
            "Within-range metrics and observed categorical values with existing variance remain inconclusive.",
            "Outside-range metrics and novel values require review, including improvements.",
            "Duplicate rows use semantic identity only. Unresolved duplicates retain all raw observations and require INCONCLUSIVE unless counts, category counts or sorted numeric ranks change.",
            "A stable change requires review, including an improved verdict.",
            "Reference instability is retained separately from clone mismatch.",
            "No timing causality, token cost, or whole-site certification is inferred.",
            "Captured-reference changes are observations, not proof of harmless noise.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, nargs=2, required=True)
    parser.add_argument("--candidate", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = compare([*args.baseline, *args.candidate])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"invalid benchmark inputs: {exc}\n")
    if args.out.resolve() in {p.resolve() for p in [*args.baseline, *args.candidate]}:
        parser.exit(2, "output must not overwrite input evidence\n")
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x") as out:
            out.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
    except OSError as exc:
        parser.exit(2, f"cannot create a fresh benchmark output: {exc}\n")
    print(
        json.dumps({"verdict": result["verdict"], "counts": result["counts"], "out": str(args.out)})
    )
    return {"UNCHANGED": 0, "REVIEW": 1, "INCONCLUSIVE": 3}[result["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
