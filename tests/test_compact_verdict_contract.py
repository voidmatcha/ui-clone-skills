"""Compact reports retain scope, root causes, and interrupted-run status."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa, repair_plan


def _plan(tmp_path: Path, report: dict[str, Any]) -> dict[str, Any]:
    ref = tmp_path / "demo"
    ref.mkdir(exist_ok=True)
    (ref / "fast-qa.json").write_text(json.dumps(report), encoding="utf-8")
    return repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair",
        ref_root=tmp_path, impl_root=tmp_path / "impl root",
    )


def _report() -> dict[str, Any]:
    return {
        "component": "demo", "pass": True,
        "health": {"pass": True, "checks": []},
        "widths": {"390": {"pass": True, "docHeightRef": 900, "docHeightImpl": 900}},
        "gpu": [],
    }


@pytest.mark.parametrize("passed", [True, False])
def test_iteration_markdown_exposes_scope_without_dropping_failures(passed: bool) -> None:
    report = _report()
    report["pass"] = passed
    report["scope"] = {"mode": "iteration", "acceptanceEligible": False}
    report["widths"]["390"]["pass"] = passed
    report["widths"]["390"]["checks"] = [{
        "name": "typography-parity", "pass": False, "detail": "wrong font",
    }]
    text = qa.build_markdown(report)
    assert "scope: iteration; acceptanceEligible: false" in text
    assert "not final acceptance" in text
    assert "typography-parity: FAIL" in text
    assert "wrong font" in text
    assert f"overall: {'PASS' if passed else 'FAIL'}" in text


def test_final_markdown_exposes_eligibility_without_claiming_motion_pass() -> None:
    report = _report()
    report["scope"] = {"mode": "final", "acceptanceEligible": True}
    text = qa.build_markdown(report)
    assert "scope: final; acceptanceEligible: true" in text
    assert "not final acceptance" not in text


@pytest.mark.parametrize("name", ["impl-reachable", "stale-build", "unresolved-imports"])
def test_health_stop_routes_actual_cause_and_rerun(tmp_path: Path, name: str) -> None:
    report = _report()
    report["pass"] = False
    report["widths"] = {}
    report["health"] = {
        "pass": False,
        "checks": [{"name": name, "pass": False, "detail": "specific root cause"}],
    }
    plan = _plan(tmp_path, report)
    assert plan["queueEmpty"] is False
    assert plan["needsFullVerification"] is True
    assert len(plan["issues"]) == 1
    issue = plan["issues"][0]
    assert issue["kind"] == "health"
    assert issue["target"] == name
    assert issue["detail"] == "specific root cause"
    assert plan["nextCommand"] == issue["rerunCommand"]
    assert "ui_clone.fast qa" in issue["rerunCommand"]
    assert "--impl-root" in issue["rerunCommand"]


@pytest.mark.parametrize("health", [
    {}, {"pass": True, "checks": []}, {"pass": False, "checks": []},
    {"pass": False, "checks": "invalid"},
    {"pass": False, "checks": [{"name": "bad", "pass": True}]},
])
def test_empty_widths_without_valid_health_stop_remain_missing(
    tmp_path: Path, health: dict[str, Any],
) -> None:
    report = _report()
    report.update({"pass": False, "widths": {}, "health": health})
    plan = _plan(tmp_path, report)
    assert plan["issues"][0]["kind"] == "missing-evidence"


@pytest.mark.parametrize("text", [
    "", "## Splash / intro\n✅ Splash / intro clean\n",
    "✅ Splash / intro clean\n# video-motion-compare: INCOMPLETE\n",
    "✅ Splash / intro clean\n# video-motion-compare: COMPLETE truncated\n",
    "❌ Splash / intro divergence — inspect diff-frames/\n",
])
def test_partial_video_wrapper_is_unmeasurable_and_raw_text_retained(
    tmp_path: Path, text: str,
) -> None:
    _plan(tmp_path, _report())
    path = tmp_path / "demo" / "transitions" / "video-motion-result.txt"
    path.parent.mkdir()
    path.write_text(text, encoding="utf-8")
    plan = _plan(tmp_path, _report())
    assert plan["queueEmpty"] is False
    issues = [i for i in plan["issues"] if i.get("measurementStatus") == "unmeasurable"]
    assert len(issues) == 1
    assert issues[0]["kind"] == "video-motion-unmeasurable"
    assert "completion sentinel" in issues[0]["detail"]
    assert "video-motion-compare.sh" in issues[0]["rerunCommand"]
    assert path.read_text(encoding="utf-8") == text


def test_complete_single_video_mode_does_not_require_other_modes(tmp_path: Path) -> None:
    _plan(tmp_path, _report())
    path = tmp_path / "demo" / "transitions" / "video-motion-result.txt"
    path.parent.mkdir()
    path.write_text(
        "✅ Splash / intro clean\n✅ all 1 mode(s) within SSIM threshold\n"
        "# video-motion-compare: COMPLETE\n", encoding="utf-8",
    )
    assert _plan(tmp_path, _report())["queueEmpty"] is True


def test_incomplete_discovery_keeps_specific_unmeasurable_cause(tmp_path: Path) -> None:
    _plan(tmp_path, _report())
    path = tmp_path / "demo" / "transitions" / "video-motion-result.txt"
    path.parent.mkdir()
    path.write_text(
        "❌ motion evidence is unknown: run fast recon again before motion QA\n"
        "# video-motion-compare: INCOMPLETE\n", encoding="utf-8",
    )
    plan = _plan(tmp_path, _report())
    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["measurementStatus"] == "unmeasurable"
    assert "ui_clone.fast recon" in plan["nextCommand"]
