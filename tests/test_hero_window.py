"""Offline controls for explicitly partial, shared DCL observation windows."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]


def compare(data: dict[str, Any]) -> dict[str, Any]:
    program = """
import { compareHeroWindows } from './scripts/extract/hero-window.mjs';
import fs from 'node:fs';
(() => { console.log(JSON.stringify(compareHeroWindows(JSON.parse(fs.readFileSync(0, 'utf8'))))); })();
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        input=json.dumps(data),
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    return cast(dict[str, Any], json.loads(result.stdout))


def report() -> dict[str, Any]:
    run = dict(
        done=True,
        issues=[],
        preDclSamples=[],
        cssEvents=[],
        samples=[
            dict(
                ms=ms,
                elapsedMs=1,
                hidden=False,
                targets=[
                    dict(
                        count=1,
                        identity=1,
                        visible=True,
                        x=min(ms, 500) / 5,
                        y=0,
                        opacity=1,
                        tiltX=0,
                        tiltY=0,
                        tiltOwner=1,
                    )
                ],
            )
            for ms in range(0, 1001, 20)
        ],
    )
    return dict(
        schemaVersion=2,
        durationMs=1000,
        selectors=[".hero"],
        runs={arm: copy.deepcopy(run) for arm in ("r1", "c1", "r2")},
    )


@pytest.mark.parametrize("sample", [None, {}, dict(ms=0, elapsedMs=0, targets=[])])
def test_unreadable_samples_keep_the_visit_unresolved(sample: Any) -> None:
    data = report()
    data["runs"]["c1"]["samples"][0] = sample
    subject = compare(data)["subjects"][0]
    assert subject["issue"] == "unresolved-visit"
    assert subject["windows"] == []


def test_late_attachment_preserves_dcl_and_reveals_only_observed_range() -> None:
    data = report()
    for row in data["runs"]["c1"]["samples"]:
        if row["ms"] < 200:
            row["targets"] = [dict(count=0)]
        else:
            row["targets"][0]["x"] = 100
    original = copy.deepcopy(data)
    result = compare(data)
    assert data == original
    assert result["diagnosticOnly"] is True
    assert result["acceptanceEligible"] is False
    assert result["retimed"] is False
    assert result["clock"] == "domContentLoadedEventStart"
    window = result["subjects"][0]["windows"][0]
    assert window["intervalMs"] == [200, 1000]
    x = next(p for p in window["properties"] if p["property"] == "x")
    assert x["visits"]["r1"]["first"] == 40
    assert x["visits"]["c1"]["range"] == 0
    assert x["difference"] == "smaller-observed-range"
    assert "stationary" not in json.dumps(result)


@pytest.mark.parametrize("defect", ["missing", "duplicate", "replacement", "gap", "hidden"])
def test_invalid_intervals_split_windows_instead_of_joining_extrema(defect: str) -> None:
    data = report()
    rows = data["runs"]["c1"]["samples"]
    if defect == "missing":
        rows[25]["targets"] = [dict(count=0)]
    elif defect == "duplicate":
        rows[25]["targets"] = [dict(count=2)]
    elif defect == "replacement":
        for row in rows[25:]:
            row["targets"][0]["identity"] = 2
    elif defect == "gap":
        del rows[23:28]
    else:
        rows[25]["hidden"] = True
    subject = compare(data)["subjects"][0]
    assert len(subject["windows"]) == 2
    left, right = subject["windows"]
    assert left["intervalMs"][1] < right["intervalMs"][0]
    assert subject["visits"]["c1"]["excluded"]
    assert all(w["issue"] is None for w in subject["windows"])


@pytest.mark.parametrize("defect", ["truncated", "interrupted", "nonmonotonic", "missing-all"])
def test_unavailable_visits_never_become_comparable(defect: str) -> None:
    data = report()
    run = data["runs"]["c1"]
    if defect == "truncated":
        run["preDclTruncated"] = True
    elif defect == "interrupted":
        run["issues"] = ["navigation"]
    elif defect == "nonmonotonic":
        run["samples"][5]["ms"] = 0
    else:
        for row in run["samples"]:
            row["targets"] = [dict(count=0)]
    subject = compare(data)["subjects"][0]
    assert subject["issue"]
    assert not subject["windows"]


def test_small_windows_reference_variation_and_unreliable_tilt_withhold_claims() -> None:
    data = report()
    data["runs"]["c1"]["samples"] = data["runs"]["c1"]["samples"][-4:]
    assert compare(data)["subjects"][0]["windows"][0]["properties"] == []
    data = report()
    for row in data["runs"]["r2"]["samples"]:
        row["targets"][0]["x"] *= 3
    for row in data["runs"]["c1"]["samples"]:
        row["targets"][0]["x"] = 0
        row["targets"][0]["tiltIssue"] = "unresolved"
    properties = compare(data)["subjects"][0]["windows"][0]["properties"]
    x = next(p for p in properties if p["property"] == "x")
    assert x["referenceRangeStable"] is False
    assert x["difference"] is None
    assert not any(p["property"].startswith("tilt") for p in properties)


def test_elapsed_acquisition_holes_are_excluded_and_never_time_shifted() -> None:
    data = report()
    data["runs"]["c1"]["samples"][0]["elapsedMs"] = 100
    subject = compare(data)["subjects"][0]
    assert subject["visits"]["c1"]["excluded"][0]["reason"] == "sampling-gap"
    assert subject["windows"][0]["intervalMs"][0] == 100


def test_report_validation_is_conservative() -> None:
    assert compare({})["issue"] == "invalid-report"
