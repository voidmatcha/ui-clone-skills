"""Repeatability claims need complete, unchanged sets of local controls."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/motion-soak.py"
spec = importlib.util.spec_from_file_location("motion_soak", SCRIPT)
assert spec and spec.loader
soak = importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak)


def run(number: int, outcome: str, digest: str = "a") -> dict[str, Any]:
    return {
        "round": number,
        "before": digest,
        "after": digest,
        "exitCode": int(outcome == "fail"),
        "planned": ["control", "mutant"],
        "observed": {"control": "pass", "mutant": outcome},
    }


def test_same_case_with_inconsistent_outcomes_stays_flaky() -> None:
    result = soak.summarize([run(1, "pass"), run(2, "fail"), run(3, "pass")], 3)
    assert result["status"] == "failed"
    group = result["groups"][0]
    assert group["flaky"] == ["mutant"]
    assert group["repeatedFailures"] == []
    assert not result["acceptanceEligible"]


def test_different_revisions_are_never_pooled() -> None:
    result = soak.summarize([run(1, "fail"), run(2, "pass", "b"), run(3, "fail", "b")], 3)
    first, second = result["groups"]
    assert first["unconfirmedFailures"] == ["mutant"]
    assert second["flaky"] == ["mutant"]
    assert first["repeatedFailures"] == second["repeatedFailures"] == []
    assert soak.summarize([run(1, "pass"), run(2, "pass", "b")], 2)["status"] == "incomplete"


def test_identical_failure_and_clean_run() -> None:
    failed = soak.summarize([run(1, "fail"), run(2, "fail")], 2)
    assert failed["groups"][0]["repeatedFailures"] == ["mutant"]
    good = soak.summarize([run(1, "pass"), run(2, "pass")], 2)
    assert good["status"] == "passed" and good["wholeCloneCertified"] is False


@pytest.mark.parametrize(
    "defect", ["skip", "error", "missing", "extra", "edited", "timeout", "empty", "cutoff"]
)
def test_incomplete_rounds_cannot_contribute_a_green(defect: str) -> None:
    row = run(1, "pass")
    if defect in ("skip", "error"):
        row["observed"]["mutant"] = defect
    elif defect == "missing":
        row["observed"].pop("mutant")
    elif defect == "extra":
        row["observed"]["other"] = "pass"
    elif defect == "edited":
        row["after"] = "new"
    elif defect == "timeout":
        row["exitCode"] = 124
    elif defect == "empty":
        row.update(planned=[], observed={})
    count = 2 if defect == "cutoff" else 1
    summary = soak.summarize([row], count)
    assert summary["status"] == "incomplete"
    if defect != "cutoff":
        assert summary["excludedRounds"] == [1] and not summary["groups"]


def test_collect_and_junit_keep_parameterized_names(tmp_path: Path) -> None:
    name = "test_scene[param.1::a]"
    path = tmp_path / "result.xml"
    path.write_text(
        f'<testsuite><testcase classname="tests.test_input_wheel" name="{name}"/></testsuite>'
    )
    assert soak.read_cases(path) == {"tests.test_input_wheel::" + name: "pass"}
    assert soak.test_ids("tests/test_input_wheel.py::" + name + "\n1 test collected") == [
        "tests.test_input_wheel::" + name
    ]


def test_duplicate_or_broken_junit_is_incomplete(tmp_path: Path) -> None:
    path = tmp_path / "result.xml"
    case = '<testcase classname="tests.test_input_wheel" name="test_scene"/>'
    path.write_text(f"<testsuite>{case}{case}</testsuite>")
    assert soak.read_cases(path) == {}
    path.write_text("<testsuite>")
    assert soak.read_cases(path) == {}


def test_partial_round_keeps_failures_without_pooling_them() -> None:
    row = run(1, "fail")
    row["observed"]["control"] = "skip"
    result = soak.summarize([row], 1)
    assert result["status"] == "incomplete" and not result["groups"]
    assert result["coverageGaps"] == [
        {
            "round": 1,
            "missing": [],
            "extra": [],
            "skipped": ["control"],
            "errors": [],
            "failures": ["mutant"],
            "changedInputs": False,
            "exitCode": 1,
        }
    ]


@pytest.mark.parametrize(
    "relative",
    [
        "tests/conftest.py",
        "tests/test_scroll_settle_browser.py",
        "skills/ui-reverse-engineering/scripts/probes/motion-probe.js",
    ],
)
def test_fingerprint_includes_browser_controls_and_loaded_probes(
    relative: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(soak, "ROOT", tmp_path)
    source = tmp_path / relative
    source.parent.mkdir(parents=True)
    source.write_text("old")
    old = soak.fingerprint()
    source.write_text("new")
    assert old != soak.fingerprint()


def test_timeout_cleans_owned_group_even_after_leader_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    leader = Mock(pid=701)
    leader.wait.side_effect = [soak.subprocess.TimeoutExpired("pytest", 1), 0, 0]
    signals: list[tuple[int, int]] = []
    monkeypatch.setattr(soak.subprocess, "Popen", lambda *args, **kwargs: leader)
    monkeypatch.setattr(soak.os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    assert soak._pytest([], tmp_path / "pytest.log", 1) == 124
    assert signals == [(701, soak.signal.SIGTERM), (701, soak.signal.SIGKILL)]
