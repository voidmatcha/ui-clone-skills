"""Ownership cleanup excludes sibling browsers and reused PIDs."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest


def _module() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "scripts/lib/agent_browser_owned.py"
    spec = importlib.util.spec_from_file_location("owned_browser_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_record_uses_session_daemon_ancestry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _module()
    (tmp_path / "owned-ref.pid").write_text("100")
    (tmp_path / "sibling.pid").write_text("200")
    monkeypatch.setattr(module, "processes", lambda: {
        100: (1, "daemon"), 101: (100, "Chrome --user-data-dir=/tmp/agent-browser-chrome-own"),
        200: (1, "daemon"), 201: (200, "Chrome --user-data-dir=/tmp/agent-browser-chrome-sibling"),
    })
    manifest = tmp_path / "manifest.json"
    module.record(manifest, tmp_path, "owned")
    assert json.loads(manifest.read_text()) == {"101": "/tmp/agent-browser-chrome-own"}


def test_reap_only_signals_recorded_pid_with_matching_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _module()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"101": "/tmp/agent-browser-chrome-own", "102": "/tmp/agent-browser-chrome-old"}))
    rows = {
        101: (1, "Chrome --user-data-dir=/tmp/agent-browser-chrome-own"),
        102: (1, "Chrome --user-data-dir=/tmp/agent-browser-chrome-reused"),
        201: (1, "Chrome --user-data-dir=/tmp/agent-browser-chrome-sibling"),
    }
    monkeypatch.setattr(module, "processes", lambda: dict(rows))
    killed = []
    def kill(pid: int, sig: int) -> None:
        killed.append(pid)
        del rows[pid]
    monkeypatch.setattr(module.os, "kill", kill)
    assert module.reap(manifest) == 0
    assert killed == [101]
    assert set(rows) == {102, 201}


def test_reap_warns_when_nothing_was_recorded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    module = _module()
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")
    assert module.reap(manifest) == 0
    assert "WARNING no owned browser processes were recorded" in capsys.readouterr().err
