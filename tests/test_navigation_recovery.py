"""agent-browser open/reload time out after a fixed ~25s wait; recover and record, never hide."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import click_probe, navigation_recovery, qa, qa_browser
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


def test_open_timeout_does_not_accept_the_previous_document() -> None:
    calls: list[int] = []

    def run() -> NavResult:
        calls.append(1)
        return NavResult(False, True, TIMEOUT)

    old = {"url": "https://old.example/", "readyState": "complete", "hasDocument": True}
    with pytest.raises(NavigationTimeout):
        navigation_recovery.navigate_with_recovery(
            run, lambda: old, command="open", url="https://new.example/", sleep=lambda _: None)
    assert len(calls) == 2


def test_reload_timeout_does_not_accept_the_same_document() -> None:
    calls: list[int] = []
    old = {**COMMITTED, "readyState": "complete", "timeOrigin": 1000}

    def run() -> NavResult:
        calls.append(1)
        return NavResult(False, True, TIMEOUT)

    with pytest.raises(NavigationTimeout):
        navigation_recovery.navigate_with_recovery(
            run, lambda: old, command="reload", url=None, sleep=lambda _: None)
    assert len(calls) == 2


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
    monkeypatch.setattr(qa_browser, "_run_agent_browser", cli)
    qa.NAVIGATION_EVENTS.clear()
    qa_browser._open("ref", "https://example.com/")
    assert sum(1 for c in cli.calls if "open" in c) == 1
    assert qa.NAVIGATION_EVENTS[0]["recovery"] == "continued-without-retry"
    assert qa.NAVIGATION_EVENTS[0]["session"] == "ref"


def test_qa_reload_timeout_without_document_retries_then_records_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    cli = QaCli([1, 1], BLANK)
    monkeypatch.setattr(qa_browser, "_run_agent_browser", cli)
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


# -- CLI for the shell wrappers ----------------------------------------------


def _fake_ab(monkeypatch: pytest.MonkeyPatch, *, open_results: list[tuple[int, str]], state: dict[str, Any] | None,
             calls: list[str]) -> None:
    monkeypatch.setattr(navigation_recovery.time, "sleep", lambda _s: None)
    opens = iter(open_results)

    def ab(session: str, args: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
        calls.append(args[0])
        if args[0] == "open":
            code, text = next(opens)
            return subprocess.CompletedProcess(args, code, text if code == 0 else "", "" if code == 0 else text)
        if args[0] == "eval":
            return subprocess.CompletedProcess(args, 0, json.dumps(json.dumps(state)), "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(navigation_recovery, "_ab", ab)


def test_cli_recovers_a_committed_document_and_records_the_timeout(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []
    _fake_ab(monkeypatch, open_results=[(1, "✗ " + TIMEOUT)], state={**COMMITTED, "readyState": "complete"}, calls=calls)
    events = tmp_path / "navigation-recovery.json"
    assert navigation_recovery.main(["open", "s", "https://example.com/", "--label", "ref", "--events", str(events)]) == 0
    out = capsys.readouterr().out
    assert TIMEOUT in out and "navigation-recovery [ref]" in out and "continued-without-retry" in out
    assert calls.count("open") == 1  # a committed document is never re-opened
    [event] = json.loads(events.read_text())["events"]
    assert event["label"] == "ref" and event["recovery"] == "continued-without-retry" and event["timeouts"] == 1


def test_cli_without_a_document_retries_once_then_fails_and_closes_the_session(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []
    _fake_ab(monkeypatch, open_results=[(1, TIMEOUT), (1, TIMEOUT)], state=BLANK, calls=calls)
    events = tmp_path / "events.json"
    assert navigation_recovery.main(["open", "s", "https://example.com/", "--events", str(events)]) == 2
    assert "no document exists" in capsys.readouterr().out
    assert calls.count("open") == 2 and calls[-1] == "close"
    assert json.loads(events.read_text())["events"][0]["recovery"] == "failed"


def test_cli_does_not_retry_a_non_timeout_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []
    _fake_ab(monkeypatch, open_results=[(1, "net::ERR_CONNECTION_REFUSED")], state=COMMITTED, calls=calls)
    assert navigation_recovery.main(["open", "s", "https://example.com/"]) == 1
    assert calls == ["open"]
    assert "ERR_CONNECTION_REFUSED" in capsys.readouterr().out


def test_cli_quiet_drops_only_the_clean_success_line(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_ab(monkeypatch, open_results=[(0, "✓ Title\n✓ Done"), (0, "✓ Title")], state=None, calls=[])
    assert navigation_recovery.main(["open", "s", "https://example.com/", "--quiet"]) == 0
    assert capsys.readouterr().out == ""
    assert navigation_recovery.main(["open", "s", "https://example.com/"]) == 0
    assert capsys.readouterr().out == "✓ Title\n"


def test_cli_open_exceeding_the_ceiling_counts_as_a_timeout(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(navigation_recovery.time, "sleep", lambda _s: None)
    calls: list[str] = []

    def ab(session: str, args: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
        calls.append(args[0])
        if args[0] == "open":
            raise subprocess.TimeoutExpired(args, timeout_s)
        return subprocess.CompletedProcess(args, 0, json.dumps(json.dumps(COMMITTED)), "")

    monkeypatch.setattr(navigation_recovery, "_ab", ab)
    monkeypatch.setenv(navigation_recovery.OPEN_TIMEOUT_ENV, "7")
    assert navigation_recovery.main(["open", "s", "https://example.com/"]) == 0
    out = capsys.readouterr().out
    assert "exceeded 7s" in out and "continued-without-retry" in out


# -- shell wrappers --------------------------------------------------------------

REPO = Path(__file__).resolve().parents[1]
FAKE_AB = """#!/usr/bin/env bash
# fake agent-browser: `open` times out like the real CLI; `eval` reports the document state.
args=("$@"); sub=""
for ((i = 0; i < ${#args[@]}; i++)); do
  case "${args[$i]}" in --session) i=$((i + 1)) ;; *) sub="${args[$i]}"; break ;; esac
done
echo "$sub" >> "$FAKE_AB_LOG"
case "$sub" in
  open) echo "✗ Operation timed out. The page may still be loading or the element may not exist." >&2; exit 1 ;;
  eval) printf '%s\\n' "$FAKE_AB_STATE" ;;
  *) exit 0 ;;
esac
"""


def _shell(tmp_path: Path, script: str, state: dict[str, Any]) -> tuple[subprocess.CompletedProcess[str], Path]:
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "agent-browser").write_text(FAKE_AB)
    (fake / "agent-browser").chmod(0o755)
    log = tmp_path / "ab.log"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "FAKE_AB_LOG": str(log),
           "FAKE_AB_STATE": json.dumps(json.dumps(state)), "UI_CLONE_NAV_EVENTS": str(tmp_path / "events.json")}
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, cwd=REPO, timeout=60, check=False)
    return proc, log


def test_shell_helper_continues_on_a_committed_document_and_logs_the_timeout(tmp_path: Path) -> None:
    proc, log = _shell(tmp_path, 'source scripts/lib/nav-recovery.sh; ab_open_recover ref-session https://slow.test/ ref',
                       {**COMMITTED, "url": "https://slow.test/", "readyState": "complete"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Operation timed out" in proc.stdout and "continued-without-retry" in proc.stdout
    assert log.read_text().split().count("open") == 1
    [event] = json.loads((tmp_path / "events.json").read_text())["events"]
    assert event["label"] == "ref" and event["recovery"] == "continued-without-retry"


def test_wrapper_open_helper_recovers_instead_of_reporting_unmeasurable(tmp_path: Path) -> None:
    source = (REPO / "scripts/verify/video-transition-compare.sh").read_text()
    body = "open_session_or_unmeasurable() {" + source.split("open_session_or_unmeasurable() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
    script = f'source scripts/lib/nav-recovery.sh; RED=; NC=\n{body}\nopen_session_or_unmeasurable s https://slow.test/'
    proc, _log = _shell(tmp_path, script, {**COMMITTED, "url": "https://slow.test/", "readyState": "complete"})
    assert proc.returncode == 0 and "UNMEASURABLE" not in proc.stdout
    assert "navigation-recovery" in proc.stdout


def test_wrapper_open_helper_stays_unmeasurable_when_no_document_ever_commits(tmp_path: Path) -> None:
    source = (REPO / "scripts/verify/video-transition-compare.sh").read_text()
    body = "open_session_or_unmeasurable() {" + source.split("open_session_or_unmeasurable() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
    script = f'source scripts/lib/nav-recovery.sh; RED=; NC=\n{body}\nopen_session_or_unmeasurable s https://slow.test/'
    proc, _log = _shell(tmp_path, script, BLANK)
    assert proc.returncode == 2
    assert "UNMEASURABLE: browser navigation failed for selector recording" in proc.stdout
    assert "no document exists" in proc.stdout
