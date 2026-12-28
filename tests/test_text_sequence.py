"""Bounded text transitions cannot turn phase observations into acceptance."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_text
from ui_clone.fast.qa_report import build_markdown
from ui_clone.fast.text_phase import MAX_SAMPLES, diagnose_phase

Row = dict[str, Any]


def timeline(labels: str, step: int = 100, origin: int = 0) -> Row:
    samples = [
        [dict(text=name, slot="title", initialViewport=False, tag="H1")]
        for name in ["offscreen", *labels]
    ]
    return dict(
        samples=samples,
        sampleTimesMs=[origin + i * step for i in range(len(samples))],
        phaseSampleStartIndex=1,
        blocks=[labels[-1]],
        records=samples[-1],
        captureReceipt=dict(responseStatus=200),
        sweep=dict(reachedEnd=True),
    )


@pytest.mark.parametrize(
    "order",
    ["AACCBBAACCBBAA", "AABBCCAACCAA"],
)
def test_equal_catalogs_retain_unpaired_transitions(order: str) -> None:
    ref = timeline("AABBCCAABBCCAA")
    impl = timeline(order)
    before = deepcopy((ref, impl))
    artifact = qa_text.compare_text(ref, impl)
    assert artifact["status"] == "pass" and artifact["violations"] == []
    report = artifact["phaseDiagnosis"]["sequence"]
    assert report["review"] is True and report["status"] == "unpaired-transitions"
    assert report["diagnosticOnly"] and not report["acceptanceEligible"]
    assert report["implOnlyCount"] >= 1
    assert report["dwell"] == "not-compared"
    assert before == (ref, impl)
    if order.startswith("AACC"):
        # State IDs 0 and 1 are local to each side and represent different titles.
        assert report["refOnlyExample"] == dict(fromSample=2, toSample=3, fromState=0, toState=1)
        assert report["implOnlyExample"] == report["refOnlyExample"]


def test_dwell_uses_interior_brackets_without_a_shared_clock() -> None:
    ref = timeline("AAAABBBBCCCC")
    slow = timeline("AAAABBBBCCCC", step=300, origin=58000)
    report = diagnose_phase(ref, slow)["sequence"]
    assert report["status"] == "same-observed-runs" and report["review"]
    assert report["dwell"] == "separate-windows"
    assert report["comparedRuns"] == report["separatedRuns"] == 1
    assert report["firstSeparated"] == dict(run=1, refWindowMs=[300, 500], implWindowMs=[900, 1500])
    shifted = timeline("AAAABBBBCCCC", origin=88000)
    assert diagnose_phase(ref, shifted)["sequence"]["dwell"] == "overlapping-windows"
    touching = timeline("AAAABBBBBBCCCC")
    assert not diagnose_phase(ref, touching)["sequence"]["review"]


def test_incomplete_phase_does_not_compare_dwell_or_infer_a_missing_loop() -> None:
    ref = timeline("AABBCCAA")
    for peer in (timeline("BBCCAABB"), timeline("AABBCCAABBCCAA"), timeline("AABBCC")):
        report = diagnose_phase(ref, peer)["sequence"]
        assert not report["review"] and report["status"] == "different-run-window"
    for times in ([], [5] * 9, [1, 3, 4, 5, 6, 2, 1, 0, 2]):
        report = diagnose_phase(ref, dict(ref, sampleTimesMs=times))["sequence"]
        assert not report["review"] and report["dwell"] == "not-compared"
    for peer in ({}, timeline("AA"), timeline("X" * (MAX_SAMPLES + 1))):
        report = diagnose_phase(ref, peer)["sequence"]
        assert report["status"] == "insufficient-evidence" and not report["review"]
    assert diagnose_phase(ref, timeline("AABBXXAA"))["sequence"]["status"] == "different-observed-states"


def test_phase_rotation_at_both_window_edges_needs_no_review() -> None:
    report = diagnose_phase(timeline("AABBCC"), timeline("BBCCAA"))["sequence"]
    assert report["status"] == "different-run-window" and not report["review"]


def test_same_clock_tick_during_scroll_does_not_discard_later_dwell_times() -> None:
    ref = timeline("AAAABBBBCCCC")
    slow = timeline("AAAABBBBCCCC", step=300)
    slow["samples"][:0] = [slow["samples"][0]]
    slow["phaseSampleStartIndex"] = 2
    times = slow["sampleTimesMs"]
    times.insert(0, 0)
    assert diagnose_phase(ref, slow)["sequence"]["dwell"] == "separate-windows"
    times[0] = 1
    assert diagnose_phase(ref, slow)["sequence"]["dwell"] == "not-compared"
    times[0] = 0
    times[3] = times[2]
    assert diagnose_phase(ref, slow)["sequence"]["dwell"] == "not-compared"


def test_full_strings_determine_state_even_when_previews_match() -> None:
    ref, impl = timeline("ABCABCA"), timeline("ACBACBA")
    for capture in (ref, impl):
        for sample in capture["samples"]:
            sample[0]["text"] = "x" * 450 + sample[0]["text"]
    report = diagnose_phase(ref, impl)["sequence"]
    assert report["status"] == "unpaired-transitions" and report["review"]


def test_markdown_shows_review_even_when_text_catalog_passes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def capture(url: str, *_: Any) -> Row:
        return timeline("AABBCCAA" if "ref" in url else "AACCBBAA")

    monkeypatch.setattr(qa_text, "_capture_url", capture)
    check = qa_text.check_urls("https://ref.test/", "https://copy.test/", tmp_path)
    artifact = json.loads((tmp_path / "runtime-text-sequence.json").read_bytes())
    assert check["pass"] and check["status"] == "pass"
    assert check["phaseReview"] == "unpaired-transitions"
    assert artifact["phaseDiagnosis"]["sequence"]["review"] is True
    width = {"docHeightRef": 900, "docHeightImpl": 900, "pass": True, "checks": [check], "slices": []}
    markdown = build_markdown(
        {"verdict": "PASS", "refUrl": "r", "implUrl": "i", "pass": True, "widths": {"768": width}}
    )
    assert "unpaired-transitions" in markdown and "phaseDiagnosis.sequence" in markdown
    assert "diagnostic only" in markdown and "check runtime-text-sequence: FAIL" not in markdown
