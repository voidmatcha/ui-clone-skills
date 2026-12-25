"""A natural scroll endpoint must not supersede a timed comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import scroll_settle as settle


def _args(out: Path, url: str = "http://127.0.0.1:1/") -> list[str]:
    return [url, url, "--selector", "#card", "--positions", "600", "--out", str(out)]


@pytest.mark.parametrize(
    "options",
    [
        ["--positions", "-1"],
        ["--positions", "4,"],
        ["--positions", ",".join(["0"] * 25)],
        ["--wait-ms", "3200"],
        ["--quiet-ms", "0"],
        ["--cadence-ms", "590"],
        ["--cadence-ms", "30001"],
        ["--from-y", "-3"],
        ["--scroll-root", "  "],
        ["--scroll-root", "x" * 513],
        ["--selector", "#card"],
        ["--inspect", "#card"],
        ["--selector", " "],
        ["--width", "0"],
        ["--entry-selector=-unsafe"],
        ["--return"],
        ["--return", "--positions", "10,20,10"],
        ["--return", "--positions", "10,10"],
        ["--return", "--positions", ",".join(map(str, range(13)))],
    ],
)
def test_reject_bad_plan_before_launch(tmp_path: Path, options: list[str]) -> None:
    out = tmp_path / "case"
    assert settle.main(_args(out) + options) == 2
    assert not out.exists()


@pytest.mark.parametrize("url", ["file:///test.html", "https://a:b@example.test", "http:///"])
def test_browser_targets_are_http_without_credentials(tmp_path: Path, url: str) -> None:
    out = tmp_path / "case"
    assert settle.main(_args(out, url)) == 2
    assert not out.exists()


def test_saved_qa_cannot_supply_consent_or_other_destinations(tmp_path: Path) -> None:
    out, qa = tmp_path / "case", tmp_path / "qa.json"
    args = [*_args(out), "--qa", str(qa)]
    qa.write_text(json.dumps({"scope": {"entrySelector": "button"}}))
    assert settle.main(args) == 2
    assert settle.main(args + ["--entry-selector", "#different"]) == 2
    qa.write_text(json.dumps({"refUrl": "https://wrong.test/", "scope": {}}))
    assert settle.main(args) == 2
    assert not out.exists()


def test_fresh_directory_only(tmp_path: Path) -> None:
    previous = tmp_path / "report.json"
    previous.write_text("keep")
    assert settle.main(_args(tmp_path)) == 2
    assert previous.read_text() == "keep"


@pytest.mark.parametrize(
    "field,value",
    [
        ("quietMs", 99),
        ("quietFrames", 2),
        ("hit", False),
        ("stable", False),
        ("pending", [2]),
        ("opacity", 0),
    ],
)
def test_never_trust_aggregate_stability(field: str, value: Any) -> None:
    plan = dict(
        quietMs=100,
        waitMs=60,
        timeoutMs=900,
        viewport=dict(width=320, height=220),
        selectors=["#card"],
    )
    element = dict(
        selector="#card", quietMs=108, quietFrames=6, hit=True, stable=True, pending=[], opacity=1
    )
    state = dict(
        ms=300,
        frames=15,
        revision=2,
        scrollY=600,
        viewport=[320, 220],
        elements=[element],
        stable=True,
        missing=[],
        issue=None,
    )
    shot = dict(before=state, after={**state, "ms": 330})
    settle._bracket(shot, plan, 600, True)
    shot["after"]["elements"] = [{**element, field: value}]
    with pytest.raises(ValueError, match="incomplete endpoint"):
        settle._bracket(shot, plan, 600, True)


@pytest.mark.parametrize(
    "change",
    [
        {"selector": ".other"},
        {"scrollTop": 0},
        {"clientHeight": 0},
        {"clientWidth": False},
        {"scrollHeight": 260},
        {"windowX": 2},
        {"windowY": float("nan")},
    ],
)
def test_verify_inner_scroll_coordinates(change: dict[str, Any]) -> None:
    plan = dict(waitMs=60, timeoutMs=900, viewport=dict(width=320, height=220), scrollRoot="#pane")
    root = dict(
        selector="#pane",
        scrollTop=420,
        scrollHeight=830,
        clientHeight=220,
        clientWidth=320,
        windowX=0,
        windowY=18,
    )
    state = dict(ms=85, scrollY=420, viewport=[320, 220], issue=None, scrollRoot=root)
    shot = dict(before=state, after={**state, "ms": 101})
    settle._bracket(shot, plan, 420, False)
    with pytest.raises(ValueError, match="scroll root"):
        settle._bracket(shot, {**plan, "scrollRoot": None}, 420, False)
    with pytest.raises(ValueError, match="scroll root"):
        settle._bracket(shot, {**plan, "scrollRoot": "#missing"}, 420, False)
    shot["after"]["scrollRoot"] = {**root, **change}
    with pytest.raises(ValueError, match="scroll root|window moved"):
        settle._bracket(shot, plan, 420, False)


def test_missing_browser_is_incomplete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "case"
    monkeypatch.setenv("PATH", "")
    assert settle.main(_args(out)) == 2
    report = json.loads((out / "report.json").read_bytes())
    assert report["status"] == "incomplete" and report["issues"]
    assert "Screenshot unavailable" in (out / "report.html").read_text()
    assert report["points"][0]["signals"] == ["incomplete observation"]
    assert not report["acceptanceEligible"]


@pytest.mark.parametrize(
    "options,mode,cadence",
    [([], "relative", None), (["--cadence-ms", "2200"], "scheduled", 2200),
     (["--cadence-ms", "auto"], "auto", 2900)],
)
def test_document_schedule_is_fixed_before_launch_and_counts_missing_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, options: list[str], mode: str,
    cadence: int | None,
) -> None:
    monkeypatch.setenv("PATH", "")
    out = tmp_path / "case"
    args = _args(out) + ["--positions", "0,600", "--return", "--timeout-ms", "1900"]
    assert settle.main(args + options) == 2
    report = json.loads((out / "report.json").read_bytes())
    assert report["plan"]["cadenceMs"] == cadence
    assert report["plan"]["cadenceMode"] == mode
    assert report["documentTiming"] == {"withinWindow": 0, "total": 3, "unresolved": [0, 1, 2]}
    assert report["points"][2]["fixedClock"]["scheduledMs"] == (
        2500 + 2 * cadence if cadence else None
    )
    html = (out / "report.html").read_text()
    assert "0/3 scroll steps" in html
    assert ("--cadence-ms auto" in html) is (mode == "relative")
    assert report["acceptanceEligible"] is False


@pytest.mark.parametrize("endpoint", [True, False])
@pytest.mark.parametrize(
    "issue,reason",
    [
        ("target disappeared", "target disappeared"),
        ("target replaced", "target replaced"),
        ("page changed", "page changed"),
        ("unsupported detail", "target sampling failed"),
        (None, "viewport changed"),
    ],
)
def test_target_sampling_failures_are_distinct_from_viewport_changes(
    endpoint: bool,
    issue: str | None,
    reason: str,
) -> None:
    plan = dict(viewport=dict(width=320, height=220), waitMs=200, timeoutMs=1000)
    state = dict(ms=300, issue=issue, viewport=[320, 220 if issue else 250])
    with pytest.raises(ValueError, match=f"^{reason}$"):
        settle._bracket(dict(before=state, after=state), plan, 0, endpoint)


@pytest.mark.parametrize(
    "start,end,reasons",
    [(445, 550, []), (444, 557, ["early-start", "late-finish"]), (551, 567, ["late-start"])],
)
def test_host_costs_never_change_page_timing(start: int, end: int, reasons: list[str]) -> None:
    sample = dict(
        before=dict(ms=start), after=dict(ms=end),
        hostMs=dict(beforeRead=101, screenshot=217, afterRead=18),
        timing=dict(status="within-window", acceptanceEligible=True),
    )
    timing = settle._capture_timing(sample, 450)
    assert timing["reportedTimingMismatch"]
    assert timing["durationMs"] == end - start and timing["reasons"] == reasons
    assert not timing["acceptanceEligible"] and timing["hostMs"] == sample["hostMs"]


@pytest.mark.parametrize("invalid", [None, True, -1, "100", float("inf"), float("nan")])
def test_invalid_host_duration_is_never_used(invalid: Any) -> None:
    sample = dict(
        before=dict(ms=450), after=dict(ms=651),
        hostMs=dict(beforeRead=0, screenshot=invalid, afterRead=0),
    )
    timing = settle._capture_timing(sample, 450)
    assert "hostMs" not in timing and timing["reasons"] == ["late-finish"]
