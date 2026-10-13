"""agent-browser open/reload time out after a fixed ~25s wait; recover and record, never hide."""
from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from ui_clone.fast import click_probe, navigation_recovery, qa
from ui_clone.fast.navigation_recovery import NavigationTimeout, NavResult

TIMEOUT = "Operation timed out. The page may still be loading or the element may not exist."
COMMITTED = {"url": "https://example.com/", "readyState": "loading", "hasDocument": True}
BLANK = {"url": "about:blank", "readyState": "complete", "hasDocument": True}


@pytest.mark.parametrize("state,expected", [
    (COMMITTED, True),
    ({**COMMITTED, "readyState": "complete"}, True),
    (BLANK, False),
    ({"url": "chrome-error://chromewebdata/", "readyState": "complete", "hasDocument": True}, False),
    ({**COMMITTED, "hasDocument": False}, False),
    (None, False),
])
def test_has_document(state: dict[str, Any] | None, expected: bool) -> None:
    assert navigation_recovery.has_document(state) is expected


def test_navigation_succeeding_first_try_has_no_event() -> None:
    assert navigation_recovery.navigate_with_recovery(
        lambda: NavResult(True), lambda: None, command="open", url="https://example.com/") is None


def test_non_timeout_failure_raises_without_retry() -> None:
    calls: list[int] = []

    def run() -> NavResult:
        calls.append(1)
        return NavResult(False, False, "ERR_CONNECTION_REFUSED")

    with pytest.raises(RuntimeError, match="ERR_CONNECTION_REFUSED"):
        navigation_recovery.navigate_with_recovery(run, lambda: COMMITTED, command="open", url="https://example.com/")
    assert calls == [1]


def test_timeout_with_no_document_retries_once_with_backoff_then_raises() -> None:
    sleeps: list[float] = []
    calls: list[int] = []

    def run() -> NavResult:
        calls.append(1)
        return NavResult(False, True, TIMEOUT)

    with pytest.raises(NavigationTimeout, match="no document exists") as info:
        navigation_recovery.navigate_with_recovery(
            run, lambda: BLANK, command="open", url="https://example.com/", sleep=sleeps.append, backoff_s=2.5)
    assert len(calls) == 2 and sleeps == [2.5]
    assert info.value.event["recovery"] == "failed" and info.value.event["timeouts"] == 2


# -- Fast QA open/reload ---------------------------------------------------


class QaCli:
    def __init__(self, nav_rcs: list[int], doc_state: dict[str, Any]) -> None:
        self.nav_rcs, self.doc_state = list(nav_rcs), doc_state
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], **_k: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        if "eval" in args:
            return subprocess.CompletedProcess(args, 0, json.dumps(json.dumps(self.doc_state)), "")
        rc = self.nav_rcs.pop(0) if self.nav_rcs else 0
        return subprocess.CompletedProcess(args, rc, "", TIMEOUT if rc else "")


def test_qa_open_timeout_with_document_continues_and_records(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = QaCli([1], {**COMMITTED, "readyState": "complete"})
    monkeypatch.setattr(qa, "_run_agent_browser", cli)
    qa.NAVIGATION_EVENTS.clear()
    qa._open("ref", "https://example.com/")
    assert sum(1 for c in cli.calls if "open" in c) == 1
    assert qa.NAVIGATION_EVENTS[0]["recovery"] == "continued-without-retry"
    assert qa.NAVIGATION_EVENTS[0]["session"] == "ref"


def test_qa_reload_timeout_without_document_retries_then_records_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = QaCli([1, 1], BLANK)
    monkeypatch.setattr(qa, "_run_agent_browser", cli)
    monkeypatch.setattr(navigation_recovery.time, "sleep", lambda _s: None)
    qa.NAVIGATION_EVENTS.clear()
    qa._reload("ref")
    assert sum(1 for c in cli.calls if "reload" in c) == 2
    assert qa.NAVIGATION_EVENTS[0]["recovery"] == "failed"


# -- click probe -----------------------------------------------------------


def test_click_probe_open_timeout_without_document_reports_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(navigation_recovery.time, "sleep", lambda _s: None)

    def ab(session: str, *args: str) -> subprocess.CompletedProcess[str]:
        if args[0] == "eval":
            return subprocess.CompletedProcess(args, 0, json.dumps(json.dumps(BLANK)), "")
        if args[0] == "close":
            return subprocess.CompletedProcess(args, 0, "", "")
        assert args[0] == "open", args
        return subprocess.CompletedProcess(args, 1, "", TIMEOUT)

    monkeypatch.setattr(click_probe, "_ab", ab)
    out = click_probe.probe_side("s", "https://x/", "#btn", width=1440, height=900, intro_settle_ms=0)
    assert out["clicked"] is False and "no document exists" in out["error"]
    assert out["navigationTimeouts"][0]["recovery"] == "failed"
