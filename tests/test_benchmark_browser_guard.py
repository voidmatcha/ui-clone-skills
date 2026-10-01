"""Regression tests for the comparative benchmark browser boundary."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GUARD = REPO / "scripts" / "verify" / "benchmark-browser-guard.sh"


def _fake_agent_browser(bin_dir: Path) -> Path:
    script = bin_dir / "agent-browser"
    script.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "$AGENT_BROWSER_LOG"
case " $* " in
  *" screenshot "*)
    if [ "${AGENT_BROWSER_SCREENSHOT_EMPTY:-0}" != "1" ]; then
      printf 'png' > "${@: -1}"
    fi
    ;;
  *" session list "*)
    if [ "${AGENT_BROWSER_LIST_FAIL_ONCE:-0}" = "1" ] && [ ! -f "$AGENT_BROWSER_LIST_STATE" ]; then
      : > "$AGENT_BROWSER_LIST_STATE"
      exit 1
    fi
    printf 'Active sessions:\\n'
    ;;
esac
""",
        encoding="utf-8",
    )
    script.chmod(0o755)
    for name in ("pgrep", "pkill"):
        fake_process_tool = bin_dir / name
        fake_process_tool.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        fake_process_tool.chmod(0o755)
    return script


def _run_guard(tmp_path: Path, *args: str, empty_screenshot: bool = False) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_agent_browser(bin_dir)
    log = tmp_path / "agent-browser.log"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:{env['PATH']}",
            "HOME": str(tmp_path / "home"),
            "AGENT_BROWSER_LOG": str(log),
            "UI_CLONE_BROWSER_GUARD_TIMEOUT_SEC": "2",
            "AGENT_BROWSER_SCREENSHOT_EMPTY": "1" if empty_screenshot else "0",
            "AGENT_BROWSER_LIST_STATE": str(tmp_path / "list-state"),
        }
    )
    return subprocess.run(
        ["bash", str(GUARD), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=env,
    )


def test_before_requires_explicit_exclusive_boundary(tmp_path: Path) -> None:
    proc = _run_guard(tmp_path, "before", "bench-run")
    assert proc.returncode == 2
    assert "--exclusive" in proc.stderr


def test_guard_rejects_disabled_reap(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_agent_browser(bin_dir)
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:{env['PATH']}",
            "HOME": str(tmp_path / "home"),
            "AGENT_BROWSER_LOG": str(tmp_path / "agent-browser.log"),
            "UI_CLONE_AB_REAP": "0",
        }
    )
    proc = subprocess.run(
        ["bash", str(GUARD), "before", "bench-run", "--exclusive"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=env,
    )
    assert proc.returncode == 2
    assert "disables the required exclusive reap" in proc.stderr


def test_before_proves_open_viewport_screenshot_and_close(tmp_path: Path) -> None:
    proc = _run_guard(tmp_path, "before", "bench-run", "--exclusive")
    assert proc.returncode == 0, proc.stderr
    log = (tmp_path / "agent-browser.log").read_text(encoding="utf-8")
    assert "--session bench-run-browser-health open about:blank" in log
    assert "--session bench-run-browser-health set viewport 1440 900" in log
    assert "--session bench-run-browser-health screenshot" in log
    assert "--session bench-run-browser-health close" in log


def test_before_rejects_empty_screenshot(tmp_path: Path) -> None:
    proc = _run_guard(
        tmp_path,
        "before",
        "bench-run",
        "--exclusive",
        empty_screenshot=True,
    )
    assert proc.returncode == 1
    assert "produced no bytes" in proc.stderr


def test_after_runs_prefix_cleanup(tmp_path: Path) -> None:
    proc = _run_guard(tmp_path, "after", "bench-run", "--exclusive")
    assert proc.returncode == 0, proc.stderr
    log = (tmp_path / "agent-browser.log").read_text(encoding="utf-8")
    assert "session list" in log
    assert "post-run cleanup passed" in proc.stdout


def test_after_reaps_even_when_initial_scoped_cleanup_fails(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_agent_browser(bin_dir)
    log = tmp_path / "agent-browser.log"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:{env['PATH']}",
            "HOME": str(tmp_path / "home"),
            "AGENT_BROWSER_LOG": str(log),
            "AGENT_BROWSER_LIST_FAIL_ONCE": "1",
            "AGENT_BROWSER_LIST_STATE": str(tmp_path / "list-state"),
            "UI_CLONE_SESSION_SETTLE_SEC": "0",
        }
    )
    proc = subprocess.run(
        ["bash", str(GUARD), "after", "bench-run", "--exclusive"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert log.read_text(encoding="utf-8").count("session list") == 2
    assert "recovered failed scoped cleanup" in proc.stdout
