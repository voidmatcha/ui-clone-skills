"""Local, browser-free regressions for shell and process ownership helpers."""
from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _module() -> ModuleType:
    path = ROOT / "scripts/lib/agent_browser_owned.py"
    spec = importlib.util.spec_from_file_location("owned_browser_prefix_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_owned_pid_prefix_excludes_numeric_sibling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _module()
    (tmp_path / "ucs-bench-1.pid").write_text("100")
    (tmp_path / "ucs-bench-1-x.pid").write_text("110")
    (tmp_path / "ucs-bench-10-x.pid").write_text("200")
    monkeypatch.setattr(module, "processes", lambda: {
        100: (1, "daemon"), 101: (100, "Chrome --user-data-dir=/tmp/agent-browser-chrome-one"),
        110: (1, "daemon"), 111: (110, "Chrome --user-data-dir=/tmp/agent-browser-chrome-child"),
        200: (1, "daemon"), 201: (200, "Chrome --user-data-dir=/tmp/agent-browser-chrome-ten"),
    })
    manifest = tmp_path / "manifest.json"
    module.record(manifest, tmp_path, "ucs-bench-1")
    assert json.loads(manifest.read_text()) == {
        "101": "/tmp/agent-browser-chrome-one",
        "111": "/tmp/agent-browser-chrome-child",
    }


def test_cleanup_dry_run_excludes_numeric_sibling(tmp_path: Path) -> None:
    browser = tmp_path / "agent-browser"
    browser.write_text("#!/bin/sh\nprintf 'Active sessions:\\n  ucs-bench-1\\n  ucs-bench-1-x\\n  ucs-bench-10-x\\n'\n")
    browser.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "UI_CLONE_SESSION_SETTLE_SEC": "0"}
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/verify/cleanup-sessions.sh"), "ucs-bench-1", "--dry"],
        env=env, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "matched 2 session(s)" in result.stdout
    assert "ucs-bench-10-x" not in result.stdout


def test_freeze_failed_eval_preserves_session(tmp_path: Path) -> None:
    calls = tmp_path / "calls"
    browser = tmp_path / "agent-browser"
    browser.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\nexit 7\n')
    browser.chmod(0o755)
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/verify/freeze-animations.sh"), "caller-session"],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 7
    assert "close" not in calls.read_text()


@pytest.mark.parametrize(
    ("ending", "status", "marked"),
    [("exit 9", 9, True), ("kill -TERM $$", 143, True),
     ("HOVER_RESULT_CLOSED=1; exit 0", 0, False)],
)
def test_hover_exit_trap_marks_header_only_result(
    tmp_path: Path, ending: str, status: int, marked: bool,
) -> None:
    source = (ROOT / "skills/visual-debug/scripts/hover-state-compare.sh").read_text()
    start = source.index("cleanup_hover_state_on_exit()")
    end = source.index("capture_retry_reason()", start)
    result = tmp_path / "result.txt"
    result.write_text("# hover-state-compare\n")
    snippet = (
        f'RESULT="{result}"\nHOVER_RESULT_STARTED=1\nACTIVE_HOVER_SESSION_PREFIXES=()\nTEMP_FILES=()\n'
        f'{source[start:end]}\n{ending}\n'
    )
    proc = subprocess.run(["bash", "-c", snippet], capture_output=True, text=True, timeout=10)
    assert proc.returncode == status
    assert result.read_text().count(
        f"INCOMPLETE: run did not finish (exit {status}) — UNMEASURABLE"
    ) == int(marked)


def test_zero_frames_reaches_explicit_error(tmp_path: Path) -> None:
    source = (ROOT / "scripts/verify/video-transition-compare.sh").read_text()
    start = source.index("  local count\n  count=$(find")
    end = source.index('  _video_md5 "$video"', start)
    block = source[start:end].replace("  local count\n", "")
    frames = tmp_path / "frames"
    frames.mkdir()
    log = tmp_path / "ffmpeg.log"
    log.write_text("")
    snippet = (
        'set -euo pipefail\n'
        f'frames_dir="{frames}" side=ref fflog="{log}" RED="" NC=""\n'
        f'{block}'
    )
    result = subprocess.run(["bash", "-c", snippet], capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    assert "produced 0 frames" in result.stdout

    out_dir = tmp_path / "out"
    (out_dir / "ref-frames").mkdir(parents=True)
    (out_dir / "impl-frames").mkdir()
    start = source.index('REF_COUNT=$(find "$OUT_DIR/ref-frames"')
    end = source.index("# ── Phase 3.5:", start)
    count_block = source[start:end]
    result = subprocess.run(
        ["bash", "-c", f'set -euo pipefail\nOUT_DIR="{out_dir}" RED="" NC=""\n{count_block}'],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2
    assert "No frames to compare" in result.stdout


def test_timeout_wrapper_sigterm_kills_child_group(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    term_file = tmp_path / "child.terminated"
    child = tmp_path / "child.py"
    child.write_text(
        "import os, signal, sys, time\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "def stop(sig, frame):\n"
        "    Path(sys.argv[2]).write_text('terminated')\n"
        "    raise SystemExit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "while True: time.sleep(0.1)\n"
    )
    wrapper = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts/lib/run_with_timeout.py"), "30", sys.executable,
         str(child), str(pid_file), str(term_file)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    child_pid = None
    try:
        for _ in range(100):
            if pid_file.exists():
                child_pid = int(pid_file.read_text())
                break
            time.sleep(0.02)
        assert child_pid is not None
        wrapper.send_signal(signal.SIGTERM)
        wrapper.communicate(timeout=8)
        assert wrapper.returncode == 143
        assert term_file.read_text() == "terminated"
    finally:
        if child_pid is not None and not term_file.exists():
            try:
                os.kill(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if wrapper.poll() is None:
            wrapper.kill()
            wrapper.communicate(timeout=5)
