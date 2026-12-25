"""Offline input reports retain raw differences, missing frames and safe links."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from ui_clone.fast.input_report import render_input_report


def payload(document: str) -> dict[str, Any]:
    match = re.search(r'<script type="application/json" id="input-data">(.*?)</script>', document)
    assert match
    value = json.loads(match[1])
    assert isinstance(value, dict)
    return value


def row(ms: int, ae: int = 0, ssim: float = 1.0) -> dict[str, Any]:
    return dict(
        ms=ms,
        phase="active",
        files={k: f"clock-{k}-{ms}.png" for k in "abc"},
        observations={
            k: dict(
                ms=ms, endMs=ms, top=12.0016, opacity=0.5, transform="matrix(1, 0, 0, 1, 0, 10)"
            )
            for k in "abc"
        },
        comparison=dict(
            exact=True,
            pairs={
                "ab": dict(ae=0, ssim=1),
                "ac": dict(ae=ae, ssim=ssim),
                "bc": dict(ae=ae, ssim=ssim),
            },
        ),
    )


def test_first_mismatch_keeps_all_frames_and_raw_precision() -> None:
    rows = [row(0), row(16, 4, 0.99999999877), row(32)]
    document = render_input_report(
        dict(
            status="different",
            clock=dict(
                requested=4, rows=rows, timing=dict(motionObserved={k: True for k in "abc"})
            ),
        )
    )
    data = payload(document)
    assert len(data["rows"]) == 3 and data["initial"] == 1
    assert data["rows"][1]["comparison"]["pairs"]["ac"]["ssim"] == 0.99999999877
    assert "2 / 4 exact frames" in document and "3 measured · 1 unresolved" in document
    assert "First measured mismatch at 16 ms" in document
    assert 'type="range"' in document and 'id="first-mismatch"' in document
    assert 'href="motion.json"' in document
    assert "cannot certify whole-site completion" in document


def test_reference_disagreement_remains_distinct_from_candidate() -> None:
    item = row(16)
    item["comparison"]["pairs"]["ab"] = dict(ae=1, ssim=0.999)
    item["comparison"]["pairs"]["bc"] = dict(ae=1, ssim=0.999)
    document = render_input_report(dict(clock=dict(rows=[item], requested=1)))
    assert "0 / 1 exact reference repeats" in document
    assert "0 / 1 exact frames" in document
    assert payload(document)["rows"][0]["comparison"]["pairs"]["ac"]["ae"] == 0


@pytest.mark.parametrize("ae,ssim", [(1, 1), (0, 0.999), (-1, 0.8), (True, 1), (1, float("nan"))])
def test_invalid_metric_is_unresolved(ae: Any, ssim: Any) -> None:
    document = render_input_report(dict(clock=dict(rows=[row(16, ae, ssim)], requested=1)))
    assert payload(document)["rows"][0]["comparison"] is None
    assert "0 measured · 1 unresolved" in document


def test_missing_motion_cannot_certify_active_frames() -> None:
    document = render_input_report(
        dict(
            clock=dict(
                rows=[row(16)],
                requested=1,
                timing=dict(motionObserved={k: False for k in "abc"}),
                active=dict(requested=1, measured=1, exact=1),
            )
        )
    )
    assert "0 / 1 exact active frames · 0 measured" in document


def test_unsafe_strings_and_files_cannot_create_script_or_remote_links() -> None:
    hostile = "</script><script>alert(1)</script>&"
    item = row(0)
    item["files"] = {"a": "javascript:alert(1).png", "b": "../x.png", "c": "//remote.test/x.png"}
    item["reason"] = hostile
    document = render_input_report(
        dict(
            status=hostile,
            reason=hostile,
            options=dict(selector=hostile),
            clock=dict(rows=[item]),
            events=dict(a=[dict(ms=0, type=hostile, detail=hostile)]),
            advice=[hostile],
            wheel=dict(coverage=dict(x=hostile)),
        )
    )
    assert hostile not in document and "&lt;/script&gt;" in document
    assert payload(document)["rows"][0]["files"] == dict(a=None, b=None, c=None)
    assert "innerHTML" not in document and "<script src=" not in document
    assert "UNMEASURABLE" in document


def test_wheel_and_callback_order_preserve_declared_scope() -> None:
    document = render_input_report(
        dict(
            clock={},
            wheel=dict(
                status="different",
                peakTopDeltaPx=1.25,
                peakScrollDeltaPx=2.5,
                onsetMs=dict(a=16, c=32),
                coverage=dict(reverse="missing"),
            ),
            events=dict(
                a=[
                    dict(type="input", ms=0),
                    dict(type="scroll", ms=0),
                    dict(type="raf-begin", ms=16),
                ]
            ),
        )
    )
    assert "peak target top difference 1.25 px" in document
    assert "Peak scroll difference 2.5 px" in document
    assert "reverse" in document and "missing" in document
    assert (
        document.index(">input</td>")
        < document.index(">scroll</td>")
        < document.index(">raf-begin</td>")
    )
    assert "0 / 0 exact frames" in document
    assert payload(document)["rows"] == []


def test_css_control_scope_distinguishes_requests_from_verified_ownership() -> None:
    options = {"controlCss": True}
    pending = render_input_report(dict(options=options))
    assert "CSS control requested" in pending
    assert "verified counts" not in pending
    html = render_input_report(
        dict(options=options, clock=dict(controlledAnimations=dict(a=1, b=2, c=0)))
    )
    assert "CSS control requested" in html
    assert "verified counts A/B/C 1/2/0" in html
    assert "CSS control off" in render_input_report(dict(options={"controlCss": False}))
