from __future__ import annotations

import json
import re

from ui_clone.fast.repeat_report import render_repeat


def payload(document: str) -> dict:
    match = re.search(r'<script type="application/json" id="repeat-data">(.*?)</script>', document)
    assert match
    data = json.loads(match.group(1))
    assert isinstance(data, dict)
    return data


def test_report_retains_all_pairs_and_timing_without_acceptance() -> None:
    pairs = [
        {"left": "r1", "right": "r2", "group": "reference", "ae": 3, "ssim": .99, "eligible": True},
        {"left": "r1", "right": "c1", "group": "cross", "ae": 4, "ssim": .98, "eligible": False},
    ]
    report = {
        "status": "incomplete", "slots": [{"id": "wheel-450", "kind": "time", "frames": {
            "r1": {"file": "r1/frame.png", "eligible": False, "window": [4266, 6161], "state": "08"},
            "c1": {"file": "c1/frame.png", "eligible": True, "window": [1713, 1934], "state": "08"},
        }, "measurement": {"pairs": pairs, "status": "incomplete"}}],
        "actions": [{"id": "reverse", "runs": {"c1": {"onsetMs": 30, "lastChangeMs": 642}},
                     "pairs": [{"alignment": {"maxLagMs": 216}, "state": {"sameSequence": True}}]}],
    }
    document = render_repeat(report)
    saved = payload(document)
    assert saved["slots"][0]["measurement"]["pairs"] == pairs
    assert saved["slots"][0]["frames"]["r1"]["window"] == [4266, 6161]
    assert saved["actions"][0]["pairs"][0]["alignment"]["maxLagMs"] == 216
    assert "whole-site completion" in document
    assert "Static" in document and "Controlled pose" in document
    assert "Fixed input time" in document and "Input timing and trajectory" in document
    assert "best" not in document.lower()


def test_report_escapes_text_script_breakout_and_rejects_unsafe_image_paths() -> None:
    attack = '</script><script>alert("x")</script>'
    slots = []
    for name in ("https://bad/frame.png", "//bad/a.png", "../secret.png", "a/%2e.png", "a\\b.png", "a.png?x"):
        slots.append({"id": attack, "kind": attack, "frames": {"r1": {"file": name, "state": attack}}})
    document = render_repeat({"status": attack, "issues": [attack], "slots": slots})
    saved = payload(document)
    assert attack not in document
    assert saved["issues"] == [attack]
    assert all(s["frames"]["r1"]["file"] is None for s in saved["slots"])
    assert all(s["kind"] == "unknown" for s in saved["slots"])
    assert "innerHTML" not in document
    assert "<script src=" not in document
    assert saved["status"] == "incomplete"


def test_report_preserves_missing_evidence_and_sanitizes_nonfinite_numbers() -> None:
    document = render_repeat({"slots": [{"kind": "static", "measurement": {"pairs": [
        {"left": "r1", "right": "c1", "ssim": float("nan"), "ae": None},
    ]}}], "actions": [{"id": "hold", "runs": {"r1": {"onsetMs": float("inf")}}}]})
    saved = payload(document)
    assert saved["slots"][0]["measurement"]["pairs"][0]["ssim"] is None
    assert saved["actions"][0]["runs"]["r1"]["onsetMs"] is None
    assert "No screenshot available" in document
    assert "No input timing or trajectory observations were recorded." in document
    assert payload(render_repeat({}))["slots"] == []


def test_report_keeps_local_png_path_and_ignores_unknown_visit_keys() -> None:
    document = render_repeat({"status": "observed", "slots": [{"id": "home", "kind": "static", "frames": {
        "r1": {"file": "r1/0-s.png", "eligible": True}, "remote": {"file": "unexpected.png"},
    }}]})
    saved = payload(document)
    assert saved["slots"][0]["frames"] == {"r1": {"file": "r1/0-s.png", "eligible": True}}
    assert saved["status"] == "observed"


def test_report_keeps_state_timing_separate_from_sequence_and_numeric_error() -> None:
    from ui_clone.fast.repeat_trace import compare_traces

    def rows(switch: int) -> list[dict]:
        return [dict(ms=t, value=min(1, t / 300), state="closed" if t < switch else "open")
                for t in range(0, 401, 16)]

    pair = dict(left="r1", right="c1", **compare_traces(
        rows(80), rows(240), duration_ms=400, window_ms=200,
    ))
    document = render_repeat({"actions": [{"id": "open", "pairs": [pair]}]})
    saved = payload(document)["actions"][0]["pairs"][0]
    assert saved["trajectory"]["maxAbsoluteError"] == 0
    assert saved["state"]["sameSequence"] is True
    assert saved["state"]["sameTime"]["mismatchedDurationMs"] == 160
    assert saved["state"]["sameTime"]["missingSamples"] == 0
    assert saved["timing"]["a"]["stateTransitions"][0]["bracketMs"] == [64, 80]
    assert "State samples compared / requested" in document
    assert "State mismatches / missing" in document
    assert "State mismatch / covered / missing (ms)" in document
    assert "raw 16 ms grid" in document
    assert "State transition uncertainty (ms)" in document
    assert saved["state"]["sameTime"]["transitionUncertaintyDurationMs"] == 32
    assert "an exact transition time" in document
    assert "State timing / lag bounds (ms)" in document
    assert saved["state"]["transitionTiming"]["changes"][0]["lagBoundsMs"] == [144, 176]


def test_report_retains_off_grid_missing_duration_with_complete_grid_counts() -> None:
    from ui_clone.fast.repeat_trace import compare_traces

    rows = [dict(ms=t, value=t / 400, state="closed") for t in range(0, 401, 16)]
    other = [rows[0], dict(ms=1, value=1 / 400, state=""),
             dict(ms=2, value=2 / 400, state="closed"), *rows[1:]]
    pair = compare_traces(rows, other, duration_ms=400, window_ms=96)
    document = render_repeat({"actions": [{"id": "open", "pairs": [pair]}]})
    saved = payload(document)["actions"][0]["pairs"][0]["state"]["sameTime"]
    assert saved["missingSamples"] == 0
    assert saved["missingDurationMs"] == 2
    assert saved["status"] == "incomplete"
    assert "Off-grid blanks reduce duration coverage" in document
