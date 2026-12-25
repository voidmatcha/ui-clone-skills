"""Offline endpoint reports keep unavailable evidence and subpixel measurements visible."""

from __future__ import annotations

import copy
from html.parser import HTMLParser
from typing import Any

from ui_clone.fast.scroll_settle_report import render


def _report() -> dict[str, Any]:
    phase = {
        "pairs": {
            key: {"changedPixels": value}
            for key, value in (("ref:impl", 13707), ("ref:repeat", 0), ("repeat:impl", 13707))
        },
        "referenceStable": True,
        "screenshotSha256": dict.fromkeys(("ref", "impl", "repeat"), "a" * 64),
        "elements": [
            {
                "selector": ".label",
                "index": 2,
                "status": "measured",
                "boxDeltas": {"ref:impl": [-1 / 64, 0, 0, 0]},
                "styleDifferences": {"ref:impl": ["line-height"]},
                "pixelChanges": {"ref:impl": {"changedPixels": 416}},
                "findings": ["ref:impl: subpixel geometry"],
            }
        ],
    }
    visit = {
        "fixedMs": [450.5, 492.75],
        "endpointMs": [1200.5, 1240.75],
        "fixedStable": False,
        "endpointStable": True,
        "frames": 90,
        "maxGapMs": 18.2,
        "animations": [
            {
                "name": "reveal",
                "delayMs": 300,
                "durationMs": 500,
                "firstObservedMs": 10,
                "lastActiveMs": 795,
                "state": "running",
            }
        ],
    }
    return {
        "status": "observed",
        "plan": {"ref": "https://private.invalid", "out": "/private/example"},
        "points": [
            {
                "position": 1744,
                "status": "observed",
                "signals": ["residual at endpoint"],
                "fixed": copy.deepcopy(phase),
                "endpoint": copy.deepcopy(phase),
                "visits": {side: copy.deepcopy(visit) for side in ("ref", "impl", "repeat")},
            }
        ],
    }


class _Tags(HTMLParser):
    def __init__(self, content: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.feed(content)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))


def test_nested_offsets_explain_coordinates_and_escape_the_root() -> None:
    report = _report()
    report["plan"]["scrollRoot"] = ".page > [data-name='<script>']"
    output = render(report)
    assert "scrollTop" in output and ".page &gt;" in output
    assert "&lt;script&gt;" in output and "<script>" not in output
    assert "private.invalid" not in output


def test_viewer_has_both_phases_independent_clocks_and_subpixel_precision() -> None:
    html = render(_report())
    assert "13,707" in html and ">416</td>" in html
    assert "-0.015625" in html and "+0.000000" in html
    assert "450.50 &ndash; 492.75 ms" in html
    assert "1,200.50 &ndash; 1,240.75 ms" in html
    assert "Diagnostic only" in html and "change final QA acceptance" in html
    assert "Declared delay ms" in html and "Declared duration ms" in html
    assert "795.00" in html and "Changed property line-height" in html
    tags = _Tags(html).tags
    assert {v["src"] for tag, v in tags if tag == "img"} == {
        f"{side}/0/{phase}.png"
        for side in ("ref", "impl", "repeat")
        for phase in ("fixed", "endpoint")
    }
    assert "private.invalid" not in html and "/private/example" not in html


def test_late_screenshots_keep_raw_pixels_and_separate_pending_fonts() -> None:
    report = _report()
    point = report["points"][0]
    point["fixedTiming"] = dict(status="outside-window", windowMs=[445, 550])
    point["visits"]["impl"]["fixedAssets"] = [dict(fonts="loading"), dict(fonts="loaded")]
    html = render(report)
    assert "Timing unresolved" in html and "raw observations only" in html
    assert "Clone had pending fonts" in html and "13,707" in html
    assert "All three screenshots fit" not in html


def test_late_start_and_long_screenshot_are_distinct() -> None:
    report = _report()
    point = report["points"][0]
    point["fixedTiming"] = dict(status="outside-window", windowMs=[445, 550], outside=["impl", "ref"])
    for side, reason, duration in (("impl", "late-start", 14), ("ref", "late-finish", 312)):
        point["visits"][side]["captureTiming"] = dict(
            status="outside-window", reasons=[reason], durationMs=duration,
        )
    point["visits"]["ref"]["captureTiming"]["hostMs"] = dict(
        beforeRead=7.25, screenshot=245.75, afterRead=62,
    )
    html = render(report)
    assert "Host durations including transport" in html
    assert "Original · before read 7.25 ms · screenshot 245.75 ms · after read 62.00 ms" in html
    assert "Clone capture started after the deadline (interval 14.00 ms)" in html
    assert "Original capture ended after the deadline (interval 312.00 ms)" in html
    assert "Timing unresolved" in html


def test_document_clock_keeps_missed_slots_distinct_from_scroll_waits() -> None:
    report = _report()
    point = report["points"][0]
    point["fixedTiming"] = dict(status="within-window", windowMs=[445, 550])
    point["fixedClock"] = dict(
        status="unresolved",
        scheduledMs=3250,
        actionSpreadMs=178,
        bracketSpanMs=None,
        issues=["Missed <slot>"],
    )
    html = render(report)
    assert "3,250.00 ms after DOMContentLoaded" in html
    assert "Scroll start spread 178.00 ms" in html
    assert "Combined screenshot span unknown" in html
    assert "Missed &lt;slot&gt;" in html
    assert "scroll-relative window" in html and "Document timing unresolved" in html


def test_disjoint_screenshots_do_not_imply_phase_agreement() -> None:
    report = _report()
    point = report["points"][0]
    point["fixedTiming"] = dict(status="disjoint", windowMs=[445, 550], gapMs=40, commonMs=None)
    point["fixedClock"] = dict(
        status="within-window",
        documentPhase=dict(status="overlap", commonMs=[1450, 1460]),
        entryPhase=dict(status="disjoint", gapMs=180),
    )
    html = render(report)
    assert "Timing unresolved" in html and "Minimum gap 40.00 ms" in html
    assert "Entry click clock: disjoint by 180.00 ms" in html
    assert "Document clock: shared interval 1,450.00–1,460.00 ms" in html


def test_missing_capture_never_has_an_image_or_an_invented_zero() -> None:
    report = _report()
    point = report["points"][0]
    point["endpoint"] = {"referenceStable": None}
    point["visits"]["ref"]["issue"] = "no stable visible endpoint before timeout"
    point["visits"]["ref"]["missing"] = [".card"]
    point["issues"] = ["endpoint ref unavailable"]
    report["status"] = "incomplete"
    html = render(report)
    assert html.count("Screenshot unavailable") == 3
    assert "Reference repeat unavailable" in html
    assert "no stable visible endpoint before timeout" in html
    assert "Missing target .card" in html and "endpoint ref unavailable" in html
    assert len([tag for tag, _ in _Tags(html).tags if tag == "img"]) == 3


def test_untrusted_text_is_escaped_and_never_drives_image_paths() -> None:
    report = _report()
    payload = '<script src="https://attack.invalid/a.js"></script>'
    report["status"] = payload
    point = report["points"][0]
    point["position"] = "../../evil"
    point["issues"] = [payload]
    point["endpoint"]["elements"][0]["selector"] = payload
    point["visits"]["ref"]["animations"][0]["name"] = payload
    html = render(report)
    assert "&lt;script" in html
    tags = _Tags(html).tags
    assert not any(tag in ("script", "iframe", "object", "link") for tag, _ in tags)
    for tag, attrs in tags:
        if tag in ("img", "a"):
            assert ".." not in str(attrs.get("src", attrs.get("href")))
            assert "https:" not in str(attrs.get("src", attrs.get("href")))


def test_empty_report_is_offline_and_reports_absent_observations() -> None:
    html = render({"status": "incomplete", "issues": ["capture failed"]})
    assert "No scroll points were observed" in html and "capture failed" in html
    assert not any(tag in ("img", "script", "link") for tag, _ in _Tags(html).tags)


def _history_report() -> dict[str, Any]:
    report = _report()
    report["points"] += [copy.deepcopy(report["points"][0]) for _ in range(2)]
    report["points"][1]["position"] = 1800
    report["history"] = {
        "status": "partial",
        "issues": ["One intervening observation is missing"],
        "steps": [
            {
                "index": 0,
                "position": 1744,
                "leg": "start",
                "status": "observed",
                "referenceStable": True,
            },
            {
                "index": 1,
                "position": 1800,
                "leg": "down",
                "status": "incomplete",
                "referenceStable": None,
            },
            {
                "index": 2,
                "position": 1744,
                "leg": "up",
                "status": "observed",
                "referenceStable": False,
            },
        ],
        "events": [
            {
                "kind": "return-state",
                "selector": ".art",
                "index": 0,
                "passive": True,
                "start": 0,
                "end": 2,
                "property": "opacity",
                "status": "different",
                "values": {"ref": [1, 0.9], "impl": [0.9, 0.9], "repeat": [1, 0.9]},
                "reason": "Return state differs",
                "gaps": [1],
            },
            {
                "kind": "scroll-motion",
                "selector": ".card",
                "index": 0,
                "passive": False,
                "start": 0,
                "end": 1,
                "property": "y",
                "status": "same",
                "values": {"ref": [276, 236], "impl": [276, 236], "repeat": [276, 236]},
                "reason": "Equal observed displacement",
                "gaps": [],
            },
        ],
    }
    return report


def test_history_preserves_step_order_duplicates_and_separate_reference_limits() -> None:
    html = render(_history_report())
    assert html.index('id="history-title"') < html.index('id="step-0"')
    tags = _Tags(html).tags
    anchors = [attrs["id"] for tag, attrs in tags if tag == "article"]
    assert anchors == ["step-0", "step-1", "step-2"]
    links = {attrs["href"] for tag, attrs in tags if tag == "a"}
    assert {"#step-0", "#step-1", "#step-2"} <= links
    assert html.count("Scroll 1744 px") == 2
    assert "Per-target comparisons are separate from whole-frame reference variation" in html
    assert "same-position change may also reflect elapsed time" in html
    assert "Passive layer. Visibility unverified." in html
    assert "Only the endpoints were compared" in html
    assert "Return state differs" in html and "0.900000" in html
    assert "up</td>" in html and "varied</td>" in html and "unknown</td>" in html


def test_matching_motion_is_collapsed_without_removing_any_event() -> None:
    html = render(_history_report())
    start = html.index("<details><summary>Matching scroll motion observations (1)")
    assert html.index("Equal observed displacement", start) < html.index("</details>", start)
    assert "276.000000 &rarr; +236.000000" in html
    assert "Return state differs" in html[:start]
    assert 'aria-label="Scroll capture steps"' in html
    assert "<caption>Ordered capture steps</caption>" in html
    assert '<th scope="col">Comparison</th>' in html


def test_history_missing_values_remain_unknown_and_untrusted_fields_cannot_create_links() -> None:
    report = _history_report()
    payload = '<img src="https://attack.invalid/b" onerror="alert(1)">'
    history = report["history"]
    event = history["events"][0]
    event.update(selector=payload, property=payload, reason=payload, status="unresolved", values={})
    event["start"] = payload
    event["end"] = -1
    event["gaps"] = [payload, 999]
    history["steps"][0]["index"] = payload
    history["steps"][0]["leg"] = payload
    html = render(report)
    assert "&lt;img" in html and "Step unavailable" in html
    assert '<td class="number">unknown</td>' in html
    tags = _Tags(html).tags
    assert len([tag for tag, _ in tags if tag == "img"]) == 18
    assert not any("onerror" in attrs for _, attrs in tags)
    for tag, attrs in tags:
        if tag == "a":
            assert attrs["href"] in {
                "#step-0",
                "#step-1",
                "#step-2",
                *(
                    f"{side}/{i}/{phase}.png"
                    for side in ("ref", "impl", "repeat")
                    for i in range(3)
                    for phase in ("fixed", "endpoint")
                ),
            }


def test_history_without_events_keeps_insufficient_status_and_issues() -> None:
    report = _report()
    report["history"] = {
        "status": "insufficient",
        "issues": ["No comparable return observations"],
        "events": [],
        "steps": [],
    }
    html = render(report)
    assert "No target history comparisons available" in html
    assert "insufficient</strong>" in html and "No comparable return observations" in html
    assert "Matching scroll motion observations" not in html


def test_viewer_keeps_first_and_revisit_disagreements_distinct() -> None:
    report = _report()
    assert "Where both originals agree" not in render(report)
    report["points"][0]["fixed"]["pixelAgreement"] = {
        "allEqual": 2035,
        "referenceAgreesCloneDiffers": 12,
        "matchesFirstOnly": 3,
        "matchesRevisitOnly": 2,
        "allDifferent": 7,
    }
    html = render(report)
    assert "differs at <strong>12</strong> pixels" in html
    assert "only the first at 3 pixels, only the revisit at 2, and neither at 7" in html


def test_flat_frame_and_local_rgb_counts_are_diagnostic_only() -> None:
    report = _report()
    fixed = report["points"][0]["fixed"]
    fixed["uniformRGB"] = {"ref": True, "repeat": False, "impl": True}
    fixed["localDifference"] = dict(
        x=210, y=85, width=72, height=60, changedPixels=113, referenceVaried=302
    )
    output = render(report)
    assert output.count("Single RGB color") == 2
    assert "113 of 4,320" in output and "302" in output and "(210, 85)" in output
    assert "Diagnostic only" in output
    fixed["localDifference"]["x"] = "<script>"
    assert "<script>" not in render(report)


def test_reveal_check_preserves_raw_measurements_and_escapes_invalid_fields() -> None:
    report = _report()
    fixed = report["points"][0]["fixed"]
    fixed["revealCheck"] = {"dominantPixels": 9950, "totalPixels": 10000}
    html = render(report)
    assert "9,950 of 10,000 clone pixels" in html and "loader exit" in html
    fixed["revealCheck"]["dominantPixels"] = "<script>"
    assert "<script>" not in render(report)
