"""Browser bridges terminate a stuck browser command under the shared timeout."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[1]


def _load(relative: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location("browser_timeout_test", REPO / relative)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("relative,function", [
    ("skills/visual-debug/scripts/transition_capture_hover.py", "_ab_command"),
    ("scripts/extract/capture-region-artifacts.py", "_run"),
])
def test_browser_bridge_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: str, function: str,
) -> None:
    fake = tmp_path / "agent-browser"
    fake.write_text("#!/bin/sh\nsleep 20\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("UI_CLONE_BROWSER_TIMEOUT_SEC", "0.05")
    for name in ("_TC_SESSION_REF", "_TC_SESSION_IMPL", "_TC_DIR"):
        monkeypatch.setenv(name, "timeout-test")
    module = _load(relative)
    result = getattr(module, function)("owned-session", "open", "about:blank")
    assert result.returncode == 124
    assert "process-group-killed" in result.stderr
