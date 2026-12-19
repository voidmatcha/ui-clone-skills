"""Tests for scripts/extract/capture-click.sh.

Click capture must use real agent-browser click commands in isolated sessions.
External/navigation clicks are guarded and classified; only same-page clicks
can claim observed DOM mutation.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "extract" / "capture-click.sh"


def _make_fake_agent_browser(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "agent-browser"
    state = tmp_path / "fake-state"
    state.mkdir()
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f"STATE='{state}'\n"
        f"echo \"$@\" >> '{tmp_path / 'calls.log'}'\n"
        "shift 2\n"
        "cmd=\"$1\"\n"
        "shift || true\n"
        "case \"$cmd\" in\n"
        "  open)\n"
        "    [ \"$#\" -eq 1 ] || exit 1\n"
        "    echo \"$1\" > \"$STATE/current_url\"\n"
        "    exit 0\n"
        "    ;;\n"
        "  eval)\n"
        "    count=$(cat \"$STATE/eval_count\" 2>/dev/null || echo 0)\n"
        "    count=$((count + 1))\n"
        "    echo \"$count\" > \"$STATE/eval_count\"\n"
        "    if [ \"$count\" = \"1\" ]; then\n"
        "      printf '%s\\n' '{\"candidates\":[{\"id\":\"ext\",\"name\":\"External\",\"selector\":\"a.external\",\"triggerType\":\"click-navigation\",\"href\":\"https://outside.test/\"},{\"id\":\"mailto\",\"name\":\"Email\",\"selector\":\"a.mail\",\"triggerType\":\"click-navigation\",\"href\":\"mailto:team@example.test\"},{\"id\":\"modal\",\"name\":\"Modal\",\"selector\":\"button.modal\",\"triggerType\":\"click-toggle\",\"href\":\"\"}]}'\n"
        "    else\n"
        "      clicked=$(cat \"$STATE/last_clicked\" 2>/dev/null || true)\n"
        "      if [ \"$clicked\" = \"button.modal\" ]; then\n"
        "        printf '%s\\n' '{\"url\":\"https://example.test/\",\"bodyClass\":\"modal-open\",\"htmlClass\":\"\",\"domHash\":222,\"domLength\":180,\"visibleTextHash\":2}'\n"
        "      else\n"
        "        printf '%s\\n' '{\"url\":\"https://example.test/\",\"bodyClass\":\"idle\",\"htmlClass\":\"\",\"domHash\":111,\"domLength\":100,\"visibleTextHash\":1}'\n"
        "      fi\n"
        "    fi\n"
        "    exit 0\n"
        "    ;;\n"
        "  click)\n"
        "    echo \"$1\" > \"$STATE/last_clicked\"\n"
        "    if [ \"$1\" = \"a.external\" ]; then\n"
        "      echo 'https://outside.test/' > \"$STATE/current_url\"\n"
        "    fi\n"
        "    exit 0\n"
        "    ;;\n"
        "  get)\n"
        "    cat \"$STATE/current_url\" 2>/dev/null || echo 'https://example.test/'\n"
        "    exit 0\n"
        "    ;;\n"
        "  back)\n"
        "    echo 'https://example.test/' > \"$STATE/current_url\"\n"
        "    exit 0\n"
        "    ;;\n"
        "  wait|close)\n"
        "    exit 0\n"
        "    ;;\n"
        "esac\n"
        "exit 0\n"
    )
    fake.chmod(0o755)
    return bin_dir


def _run_capture_click(ref_dir: Path, bin_dir: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return subprocess.run(
        [str(SCRIPT), "https://example.test/", "sess1", str(ref_dir)],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
    )


def test_click_capture_uses_isolated_agent_browser_sessions_and_navigation_guard(
    tmp_path: Path,
) -> None:
    ref_dir = tmp_path / "ref"
    bin_dir = _make_fake_agent_browser(tmp_path)

    proc = _run_capture_click(ref_dir, bin_dir)
    assert proc.returncode == 0, proc.stderr

    click_dir = ref_dir / "states" / "click"
    manifest = json.loads((click_dir / "manifest.json").read_text())
    summary = json.loads((click_dir / "summary.json").read_text())
    assert manifest["status"] == summary["status"] == "complete"
    assert summary["checked"] is True
    assert len(manifest["entries"]) == 3

    external_entry = next(entry for entry in manifest["entries"] if entry["id"] == "ext")
    mailto_entry = next(entry for entry in manifest["entries"] if entry["id"] == "mailto")
    modal_entry = next(entry for entry in manifest["entries"] if entry["id"] == "modal")
    assert external_entry["navigationType"] == "external"
    assert mailto_entry["navigationType"] == "non-http-navigation"
    assert modal_entry["navigationType"] == "same-page"

    external = json.loads((click_dir / external_entry["file"]).read_text())
    assert external["navigationOnly"] is True
    assert external["guard"]["isolatedSession"] is True
    assert external["guard"]["restored"] is True
    assert external["domMutation"]["changed"] is False

    mailto = json.loads((click_dir / mailto_entry["file"]).read_text())
    assert mailto["navigationOnly"] is True
    assert mailto["declaredOnly"] is True
    assert mailto["eventDriver"] == "agent-browser.click.skipped"
    assert mailto["guard"]["skippedReason"] == "non-http-scheme:mailto"

    modal = json.loads((click_dir / modal_entry["file"]).read_text())
    assert modal["navigationOnly"] is False
    assert modal["domMutation"]["changed"] is True
    assert modal["bodyClassAfter"] == "modal-open"

    calls = (tmp_path / "calls.log").read_text()
    for suffix in ("discovery", "0", "2"):
        session = f"--session sess1-click-{suffix}"
        assert f"{session} open https://example.test/\n{session} wait 1500\n" in calls
    assert "--session sess1-click-1 open https://example.test/" not in calls
    assert "--session sess1-click-1 click a.mail" not in calls
    assert "--session sess1-click-0 click a.external" in calls
    assert "--session sess1-click-0 back" in calls or (
        "--session sess1-click-0 open https://example.test/" in calls
    )


@pytest.mark.parametrize("failed_step", [None, "open", "wait"])
def test_navigation_restore_reopens_and_settles_in_same_session(
    monkeypatch: pytest.MonkeyPatch, failed_step: str | None,
) -> None:
    module = _capture_module()
    target, outside = "https://example.test/", "https://outside.test/"
    calls: list[tuple[str, ...]] = []

    def run(session: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        assert session == "owned" and not check
        calls.append(args)
        reopening = ("open", target) in calls
        rc = int(reopening and args[0] == failed_step)
        return subprocess.CompletedProcess(args, rc, target if reopening else outside, "")

    monkeypatch.setattr(module, "_run_agent", run)
    assert module._restore_if_needed("owned", target, outside) is (failed_step is None)
    expected = [("back",), ("wait", "500"), ("get", "url"), ("open", target)]
    if failed_step != "open":
        expected.append(("wait", "500"))
    if failed_step is None:
        expected.append(("get", "url"))
    assert calls == expected


@pytest.mark.parametrize("redirected", [False, True])
def test_mutation_budget_stops_after_comparable_click_not_first_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, redirected: bool,
) -> None:
    module = _capture_module()
    loaded_url = "https://www.example.test/" if redirected else "https://example.test/"
    calls: list[tuple[str, str]] = []
    clicked: dict[str, str] = {}
    monkeypatch.setenv("UI_CLONE_CLICK_DISCOVERY_MUTATIONS", "1")
    monkeypatch.setattr(module.shutil, "which", lambda command: "/fake/agent-browser")
    monkeypatch.setattr(
        module.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, "", ""),
    )

    def run(session: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        calls.append((session, args[0]))
        payload = ""
        if args[0] == "eval":
            if session.endswith("discovery"):
                payload = json.dumps({"candidates": [
                    {"id": "noop", "selector": "#noop"},
                    {"id": "mutation-a", "selector": "#a"},
                    {"id": "mutation-b", "selector": "#b"},
                ]})
            else:
                # A background animation can change the DOM even when the click fails.
                changed = clicked.get(session) in {"#a", "#b"} or (redirected and session in clicked)
                payload = json.dumps({
                    "url": loaded_url, "domHash": 2 if changed else 1,
                })
        elif args[0] == "click":
            clicked[session] = args[1]
            if redirected and args[1] == "#noop":
                return subprocess.CompletedProcess(args, 1, "", "not visible")
        elif args[0] == "get":
            payload = loaded_url
        return subprocess.CompletedProcess(args, 0, payload, "")

    monkeypatch.setattr(module, "_run_agent", run)
    assert module.capture("https://example.test/", "owned", tmp_path) == 0
    click_dir = tmp_path / "states" / "click"
    manifest = json.loads((click_dir / "manifest.json").read_text())
    summary = json.loads((click_dir / "summary.json").read_text())
    assert [entry["id"] for entry in manifest["entries"]] == ["noop", "mutation-a"]
    assert [entry["changedCount"] for entry in manifest["entries"]] == [0, 1]
    assert all(entry["navigationType"] == "same-page" for entry in manifest["entries"])
    mutation = json.loads((click_dir / manifest["entries"][1]["file"]).read_text())
    assert mutation["guard"]["urlBefore"] == mutation["guard"]["urlAfter"] == loaded_url
    assert manifest["status"] == "complete"
    assert manifest["sampling"] == summary["sampling"] == {
        "stoppedEarly": True,
        "reason": "same-page-mutation-budget",
        "requestedMutations": 1,
        "observedMutations": 1,
        "remainingCandidates": 1,
    }
    assert ("owned-click-2", "open") not in calls


def _capture_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "capture_click", REPO_ROOT / "scripts" / "extract" / "_capture_click.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("failed_command", ["open", "eval", "eval-after", "click"])
def test_second_candidate_timeout_retains_evidence_and_closes_owned_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed_command: str,
) -> None:
    module = _capture_module()
    calls: list[tuple[str, str]] = []
    snapshots = 0
    monkeypatch.setattr(module.shutil, "which", lambda command: "/fake/agent-browser")

    def run(session: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        nonlocal snapshots
        calls.append((session, args[0]))
        if session == "owned-click-1" and args[0] == "eval":
            snapshots += 1
        failed = args[0] == failed_command or (
            failed_command == "eval-after" and args[0] == "eval" and snapshots == 2
        )
        if session == "owned-click-1" and failed:
            click_dir = tmp_path / "states" / "click"
            manifest = json.loads((click_dir / "manifest.json").read_text())
            assert manifest["status"] == "incomplete"
            assert manifest["entries"][0]["id"] == "first"
            assert (click_dir / manifest["entries"][0]["file"]).is_file()
            raise subprocess.TimeoutExpired(["agent-browser", "SECRET-ARGUMENT"], 30)
        payload = ""
        if args[0] == "eval":
            if session.endswith("discovery"):
                payload = json.dumps({"candidates": [
                    {"id": "first", "selector": "#first"},
                    {"id": "second", "selector": "#second"},
                ]})
            else:
                payload = json.dumps({"url": "https://example.test/", "domHash": 1})
        if args[0] == "get":
            payload = "https://example.test/"
        return subprocess.CompletedProcess(args, 0, payload, "")

    monkeypatch.setattr(module, "_run_agent", run)
    assert module.capture("https://example.test/", "owned", tmp_path) == 2
    click_dir = tmp_path / "states" / "click"
    manifest = json.loads((click_dir / "manifest.json").read_text())
    summary = json.loads((click_dir / "summary.json").read_text())
    assert manifest["status"] == summary["status"] == "incomplete"
    assert summary["checked"] is False
    assert summary["candidatesProcessed"] == 1
    assert len(manifest["entries"]) == 1
    assert manifest["error"]["selector"] == "#second"
    expected_phase = "candidate-before-snapshot" if failed_command == "eval" else failed_command
    if failed_command == "eval-after":
        expected_phase = "candidate-after-snapshot"
    assert manifest["error"]["phase"] == expected_phase
    assert manifest["error"]["type"] == "TimeoutExpired"
    assert "SECRET-ARGUMENT" not in json.dumps(manifest)
    assert {session for session, command in calls if command == "close"} == {
        "owned-click-discovery", "owned-click-0", "owned-click-1",
    }


def test_discovery_error_closes_session_and_marks_capture_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _capture_module()
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(module.shutil, "which", lambda command: "/fake/agent-browser")

    def run(session: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        calls.append((session, args[0]))
        if args[0] == "eval":
            raise ValueError("invalid discovery payload")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(module, "_run_agent", run)
    assert module.capture("https://example.test/", "owned", tmp_path) == 2
    summary = json.loads((tmp_path / "states" / "click" / "summary.json").read_text())
    assert summary["checked"] is False
    assert summary["error"] == {"phase": "discovery-eval", "selector": None, "type": "ValueError"}
    assert calls[-1] == ("owned-click-discovery", "close")
