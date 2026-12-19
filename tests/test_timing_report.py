"""Timing evidence keeps native playback and aligned coverage explicit."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from ui_clone.fast.timing_report import render_timing_report


def payload(document: str) -> dict[str, Any]:
    match = re.search(r'<script type="application/json" id="timing-data">(.*?)</script>', document)
    assert match
    data = json.loads(match.group(1))
    assert isinstance(data, dict)
    return data


def row(ae: int = 0, ssim: float = 1.0) -> dict[str, Any]:
    return {
        "ms": 100,
        "phase": "active",
        "files": {"a": "a.png", "b": "b.png", "c": "c.png"},
        "observations": {"a": {"ms": 103.5, "endMs": 170.2, "top": 51.125, "opacity": 0.25}},
        "comparison": {
            "exact": True,
            "pairs": {
                "ab": {"ae": 0, "ssim": 1},
                "ac": {"ae": ae, "ssim": ssim},
                "bc": {"ae": ae, "ssim": ssim},
            },
        },
    }


def test_native_and_aligned_evidence_have_independent_counts() -> None:
    missing = row()
    missing.pop("comparison")
    document = render_timing_report(
        {
            "status": "different",
            "pixelChecks": {"native": [row(14, 0.99999912345), missing], "pose": [row()]},
        }
    )
    assert "0 / 1 exact evaluated frames" in document
    assert "1 unresolved frames" in document
    assert "1 / 1 exact evaluated frames" in document
    assert "0.99999912345" in document
    assert "Aligned pose results cannot certify native playback timing" in document
    assert payload(document)["native"][0]["observations"]["a"]["ms"] == 103.5
    assert payload(document)["native"][0]["observations"]["a"]["endMs"] == 170.2
    assert 'href="motion.json"' in document


def test_zero_rgb_on_all_three_pairs_is_required_for_exact_count() -> None:
    sample = row()
    sample["comparison"]["pairs"]["ab"] = {"ae": 9, "ssim": 0.99}
    document = render_timing_report({"pixelChecks": {"pose": [sample]}})
    assert "0 / 1 exact evaluated frames" in document
    assert not payload(document)["pose"][0]["comparison"]["exact"]


@pytest.mark.parametrize("ae,ssim", [(1, 1), (0, 0.99), (-1, 0.5), (True, 1), (1, float("nan"))])
def test_inconsistent_comparisons_remain_unresolved(ae: Any, ssim: Any) -> None:
    document = render_timing_report({"pixelChecks": {"native": [row(ae, ssim)]}})
    assert payload(document)["native"][0]["comparison"] is None
    assert "1 unresolved frames" in document


def test_untrusted_values_cannot_inject_html_or_active_image_links() -> None:
    hostile = '</script><script>alert("page")</script>&'
    sample = row()
    sample["files"] = {
        "a": "javascript:alert(1).png",
        "b": "../outside.png",
        "c": "https://remote.test/c.png",
    }
    sample["reason"] = hostile
    document = render_timing_report(
        {
            "status": hostile,
            "reason": hostile,
            "options": {"selector": hostile},
            "advice": [hostile],
            "pixelChecks": {"native": [sample]},
        }
    )
    assert hostile not in document
    assert "&lt;/script&gt;" in document
    assert "innerHTML" not in document
    assert "<script src=" not in document
    assert payload(document)["native"][0]["files"] == {"a": None, "b": None, "c": None}
    assert "UNMEASURABLE" in document


def test_empty_and_nonfinite_evidence_remains_unknown() -> None:
    document = render_timing_report(
        {
            "timing": {
                "entry": {
                    "onsetMs": {"a": float("nan"), "c": 18.75},
                    "deltaMs": -8.25,
                    "referenceSpreadMs": 0.5,
                }
            }
        }
    )
    assert "Unknown" in document
    assert "18.75 ms" in document
    assert "-8.25 ms" in document
    assert "0 / 0 exact evaluated frames" in document
    assert payload(document) == {"native": [], "pose": []}


def test_crop_counts_are_kept_separate_and_no_remote_scheme_can_escape() -> None:
    sample = row(5, 0.96)
    sample["files"] = {"a": "frames/a.png", "b": "//remote.test/b.png", "c": "%2e%2e/out.png"}
    sample["comparison"]["crop"] = row()["comparison"]
    document = render_timing_report({"pixelChecks": {"pose": [sample]}})
    normalized = payload(document)["pose"][0]
    assert normalized["files"] == {"a": "frames/a.png", "b": None, "c": None}
    assert normalized["cropComparison"]["exact"]
    assert not normalized["comparison"]["exact"]
