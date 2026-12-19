from __future__ import annotations

import json
import re

from ui_clone.fast.motion_report import render_report


def _payload(document: str) -> dict:
    data = re.search(r'<script type="application/json" id="motion-data">(.*?)</script>', document)
    assert data is not None
    parsed = json.loads(data.group(1))
    assert isinstance(parsed, dict)
    return parsed


def test_report_keeps_actual_coordinates_and_missing_candidate_samples() -> None:
    document = render_report({
        "status": "different", "selector": ".hero", "referenceUrl": "https://source.test",
        "reference": {"samples": [
            {"index": 0, "elapsedMs": 0, "properties": {"opacity": 1}},
            {"index": 1, "elapsedMs": 500, "properties": {"opacity": 0.4}},
        ]},
        "candidate": {"samples": [{"index": 1, "elapsedMs": 500, "properties": {"opacity": 0.5}}]},
        "comparison": {"matchedPairs": 1, "totalPairs": 2, "failures": ["samples[1].opacity"]},
    })
    payload = _payload(document)
    assert payload["rows"][0]["candidate"] == {}
    assert payload["rows"][1]["candidate"]["properties.opacity"] == 0.5
    assert payload["rows"][1]["coordinate"] == 500
    assert payload["axis"] == "Elapsed time (ms)"
    assert "1 / 2 measured property and box pairs" in document
    assert "First recorded mismatch" in document
    assert "samples[1].opacity" in document


def test_report_escapes_untrusted_evidence_in_markup_and_json() -> None:
    hostile = '</script><script>alert("page")</script>&'
    document = render_report({
        "status": hostile, "selector": hostile, "referenceUrl": hostile, "reason": hostile,
        "reference": {"samples": [{"index": 0, "progress": 0,
                                  "properties": {"position": hostile}}]},
        "comparison": {"failures": [hostile]},
    })
    assert hostile not in document
    assert '&lt;/script&gt;' in document
    assert _payload(document)["rows"][0]["referenceState"]["position"] == hostile
    assert "UNMEASURABLE" in document
    assert '<script src=' not in document
    assert "innerHTML" not in document


def test_empty_observation_retains_scope_and_diagnostic_limits() -> None:
    document = render_report({"status": "unmeasurable", "reason": "Unsupported scroll transport"})
    assert "0 reference samples" in document
    assert "Unsupported scroll transport" in document
    assert _payload(document)["rows"] == []
    assert "whole-site completion" in document


def test_observation_flattens_numeric_transform_and_preserves_discrete_values() -> None:
    document = render_report({
        "status": "observed", "reference": {"samples": [{
            "index": 0, "progress": 0.25,
            "properties": {"transform": {"translateY": 40}, "position": "sticky", "bad": float("nan")},
            "box": {"height": 80},
        }]},
    })
    payload = _payload(document)
    assert payload["keys"] == ["box.height", "properties.transform.translateY"]
    assert payload["rows"][0]["coordinate"] == 0.25


def test_measured_timing_is_present_and_escaped_without_reference_track() -> None:
    document = render_report({
        "status": "unmeasurable", "reason": "No reference track",
        "timings": {"reference": [{
            "property": "<transform>", "durationMs": 500, "delayMs": 100,
            "easing": "ease-in", "keyframeEasings": ["linear", "<img onerror=alert(1)>"],
        }]},
    })
    assert "Observed animation timing" in document
    assert "&lt;transform&gt;" in document
    assert "<img onerror=" not in document
    assert "<td>500</td><td>100</td><td>ease-in</td>" in document
    assert _payload(document)["rows"] == []


def test_different_sample_times_retain_candidate_coordinate() -> None:
    document = render_report({
        "status": "different",
        "reference": {"samples": [{"index": 1, "elapsedMs": 50, "properties": {"opacity": 0.5}}]},
        "candidate": {"samples": [{"index": 1, "elapsedMs": 100, "properties": {"opacity": 0.4}}]},
    })
    row = _payload(document)["rows"][0]
    assert row["coordinate"] == 50
    assert row["candidateCoordinate"] == 100
    assert "Delta unavailable" in document


def test_report_preserves_discrete_box_states_outside_numeric_chart() -> None:
    ref = dict(index=2, progress=0.1, box=dict(x=40, visibility="hidden", zeroOpacity=True))
    impl = dict(index=2, progress=0.1, box=dict(x=40, visibility="visible", zeroOpacity=False))
    doc = render_report({
        "status": "different",
        "reference": {"samples": [ref]},
        "candidate": {"samples": [impl]},
        "comparison": {"failures": ["samples[2].box.visibility mismatch"]},
    })
    row = _payload(doc)["rows"][0]
    assert row["referenceBox"] == {"visibility": "hidden", "zeroOpacity": "yes"}
    assert row["candidateBox"] == {"visibility": "visible", "zeroOpacity": "no"}
    assert _payload(doc)["keys"] == ["box.x"]
    assert "Check inherited CSS visibility" in doc
    assert "Boxes include CSS visibility" in doc
    legacy = render_report({"reference": {"samples": [{"box": {"x": 0}}]}})
    assert "ancestor opacity evidence is incomplete" in legacy
    assert not _payload(legacy)["rows"][0]["referenceBox"]
