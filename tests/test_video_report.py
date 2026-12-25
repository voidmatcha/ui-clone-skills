from __future__ import annotations

import json
import re

from ui_clone.fast.video_report import render_video_report


def _payload(document: str) -> list[dict]:
    match = re.search(r'<script type="application/json" id="video-data">(.*?)</script>', document)
    assert match is not None
    rows = json.loads(match[1])
    assert isinstance(rows, list)
    return rows


def test_video_report_retains_missing_sample_as_plot_gap() -> None:
    document = render_video_report(
        {
            "axis": "y",
            "status": "observed",
            "samples": [
                {"ms": 0, "px": 0, "expectedPx": 0, "deltaPx": 0},
                {"ms": 50, "px": None, "reason": "occluded", "expectedPx": 30},
                {"ms": 100, "px": 70, "expectedPx": 80, "deltaPx": -10},
            ],
            "comparison": {"maxAbsPx": 10, "worstMs": 100},
            "curve": {"name": "ease", "rmsePx": 2},
        }
    )
    assert "3 sampled frames · 2 measured · 1 missing" in document
    assert "Worst measured delta 10 px at 100 ms" in document
    assert "RMSE 2 px" in document
    observed = re.search(r'data-series="px" d="([^"]*)"', document)
    assert observed is not None and observed[1].count("M") == 2
    assert "L" not in observed[1]
    expected = re.search(r'data-series="expectedPx" d="([^"]*)"', document)
    assert expected is not None and expected[1].count("L") == 2
    assert _payload(document)[1]["px"] is None
    assert "occluded" in document
    assert 'id="sample" type="range" min="0" max="2"' in document


def test_video_report_escapes_evidence_and_has_no_remote_runtime() -> None:
    hostile = '</script><script>alert("x")</script>&__AXIS__'
    document = render_video_report(
        {
            "axis": "x",
            "status": "observed",
            "scope": hostile,
            "issues": [hostile],
            "curve": {"name": hostile, "rmsePx": float("nan")},
            "samples": [{"ms": 0, "px": 1, "reason": hostile}],
        }
    )
    assert hostile not in document
    assert "&lt;/script&gt;" in document
    assert _payload(document)[0]["reason"] == hostile
    assert "&amp;__AXIS__" in document
    assert "innerHTML" not in document
    assert "<script src=" not in document
    assert "whole-site completion" in document


def test_video_report_empty_and_nonfinite_observations_remain_unresolved() -> None:
    document = render_video_report({"axis": "y", "status": "unresolved", "samples": []})
    assert "UNRESOLVED" in document
    assert "0 sampled frames · 0 measured · 0 missing" in document
    assert "Worst measured delta unavailable" in document
    assert _payload(document) == []
    assert 'value="0" disabled' in document
    document = render_video_report(
        {
            "axis": "x",
            "samples": [{"ms": 5, "px": float("inf"), "deltaPx": float("nan")}],
        }
    )
    assert _payload(document)[0]["px"] is None
    assert "1 sampled frames · 0 measured · 1 missing" in document


def test_xy_uses_shared_timestamps_and_keeps_missing_axis_frames() -> None:
    document = render_video_report(
        {
            "axis": "xy",
            "status": "unresolved",
            "samples": [{"ms": 0}, {"ms": 50}, {"ms": 100}],
            "axes": {
                "x": {
                    "samples": [{"ms": 0, "px": 0}, {"ms": 100, "px": 20}],
                    "comparison": {"maxAbsPx": 3, "worstMs": 100},
                },
                "y": {
                    "samples": [
                        {"ms": 0, "px": 0},
                        {"ms": 50, "px": 12},
                        {"ms": 100, "px": None, "reason": "occluded"},
                    ],
                    "issues": ["occluded"],
                },
            },
        }
    )
    match = re.search(r'<script type="application/json" id="video-data">(.*?)</script>', document)
    assert match
    payload = json.loads(match[1])
    assert payload["timeline"] == [0, 50, 100]
    assert [row["ms"] for row in payload["axes"]["x"]] == [0, 50, 100]
    assert payload["axes"]["x"][1]["px"] is None
    assert payload["axes"]["y"][2]["reason"] == "occluded"
    assert document.count('type="range"') == 1
    assert document.count("<svg ") == 2
    assert 'id="cursor-x"' in document and 'id="cursor-y"' in document
    assert "Worst measured delta 3 px at 100 ms" in document
    assert "No X sample at this timestamp" in document


def test_xy_missing_and_duplicate_evidence_remains_visible() -> None:
    document = render_video_report(
        {
            "axis": "xy",
            "samples": [{"ms": 0}, {"ms": 20}],
            "axes": {
                "x": {"samples": [{"ms": 0, "px": 1}, {"ms": 0, "px": 2}, {"ms": None, "px": 3}]},
            },
        }
    )
    assert "Missing Y axis evidence" in document
    assert "Duplicate timestamps are ambiguous" in document
    assert "Invalid sample timestamp" in document
    assert "Ambiguous duplicate timestamp" in document
    assert "0 measured · 2 missing" in document
    assert document.count("UNRESOLVED") >= 3


def test_spring_candidate_escapes_values_and_displays_units_and_limits() -> None:
    hostile = '</script><script>alert("spring")</script>'
    spring = {
        "model": hostile,
        "omegaNPerSecond": 14,
        "dampingRatio": 0.12,
        "stiffnessPerUnitMass": 196,
        "dampingPerUnitMass": 3.36,
        "rmsePx": 0.025,
        "sampleCount": 241,
        "assumptions": [hostile],
        "limitations": ["Frequency aliases cannot be excluded", hostile],
    }
    document = render_video_report({"axis": "x", "spring": spring, "samples": [{"ms": 0, "px": 0}]})
    assert hostile not in document
    assert "&lt;/script&gt;" in document
    assert "Stiffness per unit mass" in document
    assert "1/s²" in document and "rad/s" in document
    assert "0.025" in document and "RMSE" in document
    assert "Assumptions" in document and "Frequency aliases cannot be excluded" in document
    assert "does not identify the implementation" in document
    assert "not exact recovered settings" in document
    xy = render_video_report(
        {
            "axis": "xy",
            "axes": {
                "x": {"samples": [{"ms": 0, "px": 0}], "spring": spring},
                "y": {"samples": [{"ms": 0, "px": 0}], "spring": None},
            },
        }
    )
    assert xy.count("Spring diagnostic candidate") == 1
    assert "Unavailable: no supported spring candidate" in xy


def test_xy_script_payload_is_escaped_and_no_values_are_inferred() -> None:
    hostile = '</script><script>alert("xy")</script>&__AXIS__'
    document = render_video_report(
        {
            "axis": "xy",
            "scope": hostile,
            "issues": [hostile],
            "axes": {
                "x": {
                    "samples": [{"ms": 0, "px": float("nan"), "reason": hostile}],
                    "spring": {"omegaNPerSecond": 10**1000},
                },
                "y": {"samples": [{"ms": 0, "px": None}]},
            },
        }
    )
    assert hostile not in document
    assert "&lt;/script&gt;" in document
    assert "innerHTML" not in document
    assert "<script src=" not in document
    assert "no interpolation or time shift" in document
    assert "Independent per-axis spring candidates do not establish coupled XY dynamics" in document


def test_sparse_reference_breaks_expected_plot_without_hiding_observed_motion() -> None:
    document = render_video_report(
        {
            "axis": "x",
            "status": "unresolved",
            "issues": ["track-sampling-gap"],
            "samples": [
                {"ms": 0, "px": 0, "expectedPx": 0},
                {"ms": 100, "px": 2, "expectedPx": 2, "expectedGapBefore": True},
                {"ms": 200, "px": 4, "expectedPx": 4, "expectedGapBefore": True},
            ],
        }
    )
    observed = re.search(r'data-series="px" d="([^"]*)"', document)
    expected = re.search(r'data-series="expectedPx" d="([^"]*)"', document)
    assert observed is not None and observed[1].count("L") == 2
    assert expected is not None and expected[1].count("M") == 3
    assert "L" not in expected[1]
    assert "track-sampling-gap" in document
    assert _payload(document)[1]["expectedGapBefore"] is True
