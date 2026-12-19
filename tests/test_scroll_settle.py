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
