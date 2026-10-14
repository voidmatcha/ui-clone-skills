"""
Tests for ui_clone.hooks.devtools_errors
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.hooks.devtools_errors import (
    _collect_errors,
    _extract_session_name,
    _fix_hint,
    _is_suppressed,
)

# ---------------------------------------------------------------------------
# _extract_session_name
# ---------------------------------------------------------------------------


def test_extract_session_name_basic() -> None:
    assert _extract_session_name("agent-browser --session my-sess eval '...'") == "my-sess"


def test_extract_session_name_quoted() -> None:
    assert _extract_session_name('agent-browser --session "my-session" eval') == "my-session"


def test_extract_session_name_missing() -> None:
    assert _extract_session_name("agent-browser eval 'something'") is None


def test_extract_session_name_with_other_flags() -> None:
    cmd = "agent-browser --session ref-session close"
    assert _extract_session_name(cmd) is None


def test_extract_session_name_single_quoted() -> None:
    assert _extract_session_name("agent-browser --session 'my-session' eval") == "my-session"


def test_extract_session_name_at_end_of_string() -> None:
    assert _extract_session_name("agent-browser --session trailing") is None


def test_extract_session_name_with_hyphens_and_numbers() -> None:
    assert _extract_session_name("agent-browser --session ref-2026-05 open https://example.com") == "ref-2026-05"


def test_extract_session_name_empty_quotes() -> None:
    """An empty session name cannot identify a live daemon."""
    result = _extract_session_name('agent-browser --session "" eval')
    assert result is None


# ---------------------------------------------------------------------------
# _is_suppressed
# ---------------------------------------------------------------------------


def test_suppressed_resize_observer() -> None:
    assert _is_suppressed("ResizeObserver loop limit exceeded")


@pytest.mark.parametrize("command", [
    'rg -n "agent-browser --session [^ ]+ close" docs/',
    "grep --session c1-site-main docs/example.txt",
    "echo agent-browser --session c1-site-main open",
    "agent-browser --session c1-site-main quit",
    "agent-browser --session c1-site-main session list",
    "agent-browser --session '../escape' eval '1'",
    "agent-browser --session 'my session' eval '1'",
    "agent-browser --session 'broken eval",
    "agent-browser --profile profile-dir --session c1-site-main close",
    "agent-browser --session c1-site-main eval 'close' && agent-browser --session c1-site-main close",
])
def test_non_browser_or_unsafe_command_is_ignored(command: str) -> None:
    assert _extract_session_name(command) is None


@pytest.fixture
def hook_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import ui_clone.hooks.devtools_errors as mod

    ref = tmp_path / "ref"
    ref.mkdir()
    monkeypatch.setattr(mod, "_find_ref_dir", lambda root: ref)
    monkeypatch.setattr(mod, "_find_project_root", lambda: tmp_path)
    socket_dir = tmp_path / "sockets"
    socket_dir.mkdir()
    monkeypatch.setenv("AGENT_BROWSER_SOCKET_DIR", str(socket_dir))
    return socket_dir


@pytest.mark.parametrize("command", [
    "agent-browser --session c1-site-main close",
    'rg -n "agent-browser --session [^ ]+ close" docs/',
    "grep --session c1-site-main docs/example.txt",
    "agent-browser --session dead-session open https://example.com",
])
def test_hook_skips_without_subprocess(
    command: str, hook_session: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ui_clone.hooks.devtools_errors as mod

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected subprocess"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"command": command}})))
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 0


def test_hook_live_session_makes_one_eval(
    hook_session: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ui_clone.hooks.devtools_errors as mod

    (hook_session / "c1-site-main.pid").write_text(str(os.getpid()))
    calls: list[list[str]] = []

    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, '{"errors": []}')

    monkeypatch.setattr(subprocess, "run", run)
    command = "agent-browser --session c1-site-main open https://example.com"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"command": command}})))
    with pytest.raises(SystemExit):
        mod.main()
    assert len(calls) == 1
    assert calls[0][:4] == ["agent-browser", "--session", "c1-site-main", "eval"]


@pytest.mark.parametrize("pid_text", ["0", "-1", "not-a-pid", "12345"])
def test_dead_or_invalid_pid_never_invokes_browser(
    pid_text: str, hook_session: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ui_clone.hooks.devtools_errors as mod

    (hook_session / "c1-site-main.pid").write_text(pid_text)

    def dead(pid: int, signal: int) -> None:
        raise ProcessLookupError(pid)

    monkeypatch.setattr(os, "kill", dead)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected subprocess"))
    command = "agent-browser --session c1-site-main open https://example.com"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"command": command}})))
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 0


def test_suppressed_hmr() -> None:
    assert _is_suppressed("[HMR] waiting for update signal")


def test_suppressed_ad_blocker() -> None:
    assert _is_suppressed("net::ERR_BLOCKED_BY_CLIENT")


def test_not_suppressed_real_error() -> None:
    assert not _is_suppressed("TypeError: Cannot read properties of null")


# ---------------------------------------------------------------------------
# _fix_hint
# ---------------------------------------------------------------------------


def test_fix_hint_undefined() -> None:
    msg = "ReferenceError: myVar is not defined"
    assert "import" in _fix_hint(msg) or "scope" in _fix_hint(msg)


def test_fix_hint_hydration() -> None:
    msg = "Hydration failed because the initial UI does not match"
    assert "SSR" in _fix_hint(msg) or "useEffect" in _fix_hint(msg)


def test_fix_hint_network() -> None:
    msg = "Failed to fetch https://api.example.com/data"
    assert "CORS" in _fix_hint(msg) or "network" in _fix_hint(msg).lower()


def test_fix_hint_chunk_load() -> None:
    msg = "ChunkLoadError: Loading chunk 42 failed"
    assert "chunk" in _fix_hint(msg).lower() or "build" in _fix_hint(msg).lower()


def test_fix_hint_unknown_falls_back() -> None:
    msg = "Some totally unknown error that matches nothing"
    hint = _fix_hint(msg)
    assert "DevTools" in hint or "console" in hint


# ---------------------------------------------------------------------------
# _collect_errors — with mocked agent-browser
# ---------------------------------------------------------------------------


def _make_agent_browser_mock(outputs: dict[str, str]) -> Any:
    """Return a mock for subprocess.run that maps JS snippet substrings to outputs."""

    def fake_run(cmd: Any, **kwargs: Any) -> Any:
        js_arg = cmd[-1] if cmd else ""
        for key, output in outputs.items():
            if key in js_arg:
                m = MagicMock()
                m.returncode = 0
                m.stdout = output
                return m
        m = MagicMock()
        m.returncode = 1
        m.stdout = ""
        return m

    return fake_run


def test_collect_errors_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """No errors in browser → empty list."""
    payload = json.dumps({"errors": [], "count": 0})
    monkeypatch.setattr(
        "subprocess.run",
        _make_agent_browser_mock({"__uiSkillsErrors": payload}),
    )
    result = _collect_errors("test-session")
    assert result == []


def test_collect_errors_returns_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Errors present → returned as list."""
    errors = [
        {
            "type": "uncaught",
            "message": "TypeError: x is not defined",
            "source": "app.js",
            "line": 10,
        },
        {"type": "console.error", "message": "Failed to fetch /api/data"},
    ]
    payload = json.dumps({"errors": errors, "count": 2})
    monkeypatch.setattr(
        "subprocess.run",
        _make_agent_browser_mock({"__uiSkillsErrors": payload}),
    )
    result = _collect_errors("test-session")
    assert len(result) == 2
    assert result[0]["type"] == "uncaught"


def test_collect_errors_suppresses_noise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Suppressed errors (ResizeObserver, HMR) are filtered out."""
    errors = [
        {"type": "uncaught", "message": "ResizeObserver loop limit exceeded"},
        {"type": "console.error", "message": "[HMR] waiting for update"},
        {"type": "uncaught", "message": "ReferenceError: myFunc is not defined"},
    ]
    payload = json.dumps({"errors": errors, "count": 3})
    monkeypatch.setattr(
        "subprocess.run",
        _make_agent_browser_mock({"__uiSkillsErrors": payload}),
    )
    result = _collect_errors("test-session")
    assert len(result) == 1
    assert "myFunc" in result[0]["message"]


def test_collect_errors_agent_browser_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """agent-browser not installed → returns empty list (no crash)."""

    def raise_fnf(*args: Any, **kwargs: Any) -> None:
        raise FileNotFoundError("agent-browser not found")

    monkeypatch.setattr("subprocess.run", raise_fnf)
    result = _collect_errors("test-session")
    assert result == []


def test_collect_errors_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """Malformed JSON from agent-browser → returns empty list."""
    monkeypatch.setattr(
        "subprocess.run",
        _make_agent_browser_mock({"__uiSkillsErrors": "not valid json {{{"}),
    )
    result = _collect_errors("test-session")
    assert result == []


# ---------------------------------------------------------------------------
# Hook main() — subprocess integration
# ---------------------------------------------------------------------------


def run_hook(stdin_data: str = "", env: dict | None = None) -> Any:
    merged_env = {**os.environ, **(env or {})}
    return subprocess.run(
        [sys.executable, "-m", "ui_clone.hooks.devtools_errors"],
        input=stdin_data,
        capture_output=True,
        text=True,
        env=merged_env,
        timeout=10,
    )


@pytest.mark.parametrize("command,live,expected_calls", [
    ("agent-browser --session c1-site-main close", True, 0),
    ('rg -n "agent-browser --session [^ ]+ close" docs/', True, 0),
    ("grep --session c1-site-main docs/example.txt", True, 0),
    ("agent-browser --session c1-site-main open https://example.com", False, 0),
    ("agent-browser --session c1-site-main open https://example.com", True, 1),
])
def test_hook_executable_stub_logs_only_live_eval(
    tmp_path: Path, command: str, live: bool, expected_calls: int,
) -> None:
    ref = tmp_path / "tmp" / "ref" / "comp"
    ref.mkdir(parents=True)
    (ref / "recon.json").write_text('{"schemaVersion": 1}')
    socket_dir = tmp_path / "sockets"
    socket_dir.mkdir()
    if live:
        (socket_dir / "c1-site-main.pid").write_text(str(os.getpid()))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "argv.jsonl"
    stub = bin_dir / "agent-browser"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "with open(os.environ['DEVTOOLS_ARGV_LOG'], 'a') as output:\n"
        "    output.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "print(json.dumps({'errors': []}))\n"
    )
    stub.chmod(0o700)
    payload = json.dumps({"tool_input": {"command": command}})
    result = run_hook(payload, env={
        "CLAUDE_PROJECT_DIR": str(tmp_path),
        "AGENT_BROWSER_SOCKET_DIR": str(socket_dir),
        "DEVTOOLS_ARGV_LOG": str(log),
        "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
    })
    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    assert len(calls) == expected_calls
    if calls:
        assert calls[0][:3] == ["--session", "c1-site-main", "eval"]


def test_hook_no_wip_marker_exits_0(tmp_path: Path) -> None:
    """No WIP marker → exits 0 immediately."""
    sr = tmp_path / "tmp" / "ref"
    sr.mkdir(parents=True)
    ref = sr / "comp"
    ref.mkdir()
    # No .ui-re-active marker
    stdin = json.dumps({"tool_input": {"command": "agent-browser --session foo eval '1'"}})
    result = run_hook(stdin, env={"CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert result.returncode == 0


def test_hook_no_session_in_command_exits_0(tmp_path: Path) -> None:
    """Bash command without --session → exits 0 (not a browser command)."""
    sr = tmp_path / "tmp" / "ref"
    sr.mkdir(parents=True)
    ref = sr / "comp"
    ref.mkdir()
    (ref / ".ui-re-active").touch()
    stdin = json.dumps({"tool_input": {"command": "npm run dev"}})
    result = run_hook(stdin, env={"CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert result.returncode == 0


def test_hook_always_exits_0(tmp_path: Path) -> None:
    """Hook is advisory — always exits 0 even when it encounters errors."""
    sr = tmp_path / "tmp" / "ref"
    sr.mkdir(parents=True)
    ref = sr / "comp"
    ref.mkdir()
    (ref / ".ui-re-active").touch()
    # agent-browser not available in test env → will return empty errors → exit 0
    stdin = json.dumps({"tool_input": {"command": "agent-browser --session my-sess eval '...'"}})
    result = run_hook(stdin, env={"CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert result.returncode == 0


# ---------------------------------------------------------------------------
# Hook main() — output formatting with mocked errors
# ---------------------------------------------------------------------------


class TestDevtoolsMainOutput:
    """Tests for main() output formatting when errors are present."""

    def test_errors_printed_with_fix_hints(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When errors exist, main() prints formatted error lines with fix hints."""
        import importlib
        import io
        from unittest.mock import patch

        import ui_clone.hooks.devtools_errors as mod

        importlib.reload(mod)

        # Mock _collect_errors to return errors without needing agent-browser
        fake_errors = [
            {"type": "uncaught", "message": "ReferenceError: x is not defined", "source": "app.js", "line": 42},
            {"type": "console.error", "message": "Failed to fetch https://api.example.com"},
        ]
        monkeypatch.setattr(mod, "_collect_errors", lambda session: fake_errors)
        monkeypatch.setattr(mod, "_session_is_live", lambda session: True)

        # Set up the environment so main() reaches _collect_errors
        ref_dir: Path | None = None

        def fake_find_project_root() -> Path:
            assert ref_dir is not None
            return ref_dir.parent.parent.parent

        import tempfile
        with tempfile.TemporaryDirectory() as td:
            from pathlib import Path
            base = Path(td)
            sr = base / "tmp" / "ref"
            sr.mkdir(parents=True)
            rd = sr / "comp"
            rd.mkdir()
            (rd / ".ui-re-active").touch()
            (rd / "recon.json").write_text('{"schemaVersion": 1}')
            ref_dir = rd

            monkeypatch.setattr(mod, "_find_project_root", fake_find_project_root)

            captured = io.StringIO()
            stdin_data = json.dumps({"tool_input": {"command": "agent-browser --session test-sess eval '1'"}})

            try:
                with patch("sys.stdin", io.StringIO(stdin_data)):
                    with patch("sys.stdout", captured):
                        mod.main()
            except SystemExit:
                pass

        output = captured.getvalue()
        # Should contain error count
        assert "2 console error" in output
        # Should contain the error messages
        assert "is not defined" in output
        assert "Failed to fetch" in output
        # Should contain fix hints
        assert "→" in output  # fix hint arrow

    def test_more_than_10_errors_shows_truncation_notice(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When >10 errors, prints truncation notice."""
        import importlib
        import io
        from unittest.mock import patch

        import ui_clone.hooks.devtools_errors as mod

        importlib.reload(mod)

        fake_errors = [
            {"type": "uncaught", "message": f"Error #{i}"} for i in range(15)
        ]
        monkeypatch.setattr(mod, "_collect_errors", lambda session: fake_errors)
        monkeypatch.setattr(mod, "_session_is_live", lambda session: True)

        import tempfile
        ref_dir: Path | None = None

        def fake_find_project_root() -> Path:
            assert ref_dir is not None
            return ref_dir.parent.parent.parent

        with tempfile.TemporaryDirectory() as td:
            from pathlib import Path
            base = Path(td)
            sr = base / "tmp" / "ref"
            sr.mkdir(parents=True)
            rd = sr / "comp"
            rd.mkdir()
            (rd / ".ui-re-active").touch()
            (rd / "recon.json").write_text('{"schemaVersion": 1}')
            ref_dir = rd

            monkeypatch.setattr(mod, "_find_project_root", fake_find_project_root)

            captured = io.StringIO()
            stdin_data = json.dumps({"tool_input": {"command": "agent-browser --session test-sess eval '1'"}})

            try:
                with patch("sys.stdin", io.StringIO(stdin_data)):
                    with patch("sys.stdout", captured):
                        mod.main()
            except SystemExit:
                pass

        output = captured.getvalue()
        assert "15 console error" in output
        assert "5 more" in output  # "and 5 more errors"
