"""fast-qa.md labels unmeasurable checks and prints the real calibration receipt."""
from __future__ import annotations

from typing import Any

from ui_clone.fast.qa_report import build_markdown, noise_bound_calibration_text


def _report(width: dict[str, Any]) -> dict[str, Any]:
    base = {"docHeightRef": 900.0, "docHeightImpl": 900.0, "pass": False, "checks": [], "slices": []}
    return {"verdict": "FAIL", "refUrl": "r", "implUrl": "i", "pass": False, "widths": {"768": base | width}}


def test_unmeasurable_check_is_not_rendered_as_fail() -> None:
    report = _report({"checks": [
        {"name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": "3 candidates"},
        {"name": "content", "pass": False, "detail": "text differs"},
    ]})
    text = build_markdown(report)
    assert "check reveal-trigger: UNMEASURABLE — 3 candidates" in text
    assert "check content: FAIL — text differs" in text


def test_noise_bound_row_prints_the_independent_reload_receipt() -> None:
    receipt = {"source": "independentReload", "worstSsim": 0.2768, "worstPaletteDistance": 38.0,
               "samples": {"count": 3, "requested": 3, "items": [
                   {"path": "a.png", "ssim": 0.4493}, {"path": "b.png", "ssim": 0.2768}]}}
    row = {"offset": 0, "pass": False, "status": "noise-bound",
           "noiseBoundReason": "within reload variation", "rendered": {
               "status": "noise-bound", "independentCalibration": receipt}}
    text = build_markdown(_report({"slices": [row]}))
    line = next(item for item in text.splitlines() if "NOISE-BOUND — within" in item)
    assert "source=independentReload" in line and "samples=3/3" in line
    assert "worst ssim=0.2768" in line and "path=b.png" in line
    assert "None" not in line


def test_dom_layer_receipt_uses_its_own_path_and_ssim() -> None:
    row = {"independentCalibration": {"source": "independentReload", "ssim": 0.51, "path": "dom.png",
                                      "samples": {"count": 2, "requested": 3, "items": []}}}
    assert noise_bound_calibration_text(row) == (
        "calibration source=independentReload samples=2/3 worst ssim=0.51 path=dom.png")
