"""Tests for the npm `ui-clone` wrapper."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN = REPO_ROOT / "bin" / "ui-clone"


def _node_available() -> bool:
    return (
        subprocess.run(
            ["node", "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).returncode
        == 0
    )


@pytest.mark.skipif(not _node_available(), reason="node is required for npm wrapper tests")
def test_ui_clone_wrapper_help() -> None:
    result = subprocess.run(["node", str(BIN), "--help"], capture_output=True, text=True)

    assert result.returncode == 0
    assert "ui-clone — agent-readable" in result.stdout
    assert "recon <url> <component> <session>" in result.stdout
    assert "gpu <impl-url> <component> <session>" in result.stdout
    assert "qa <ref-url> <impl-url> <component> <session>" in result.stdout
    assert "hooks enable|disable|status" in result.stdout


@pytest.mark.skipif(not _node_available(), reason="node is required for npm wrapper tests")
def test_removed_server_command_is_rejected() -> None:
    result = subprocess.run(
        ["node", str(BIN), "mcp"],
        env={**os.environ, "UI_CLONE_CLI_PYTHON_DIRECT": "1"},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2
    assert "unknown subcommand: mcp" in result.stderr.lower()


@pytest.mark.skipif(not _node_available(), reason="node is required for npm wrapper tests")
def test_ui_clone_wrapper_works_through_symlink(tmp_path: Path) -> None:
    link = tmp_path / "ui-clone"
    link.symlink_to(BIN)

    result = subprocess.run([str(link), "--help"], capture_output=True, text=True)

    assert result.returncode == 0
    assert "node bin/ui-clone" in result.stdout
    assert "npx ui-clone-cli" not in result.stdout
    assert "ui-clone diagnose" in result.stdout
    assert "ui-clone recon" in result.stdout


@pytest.mark.skipif(not _node_available(), reason="node is required for npm wrapper tests")
def test_ui_clone_wrapper_dispatches_project_hook_status(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "UI_CLONE_CLI_PYTHON_DIRECT": "1",
        "PYTHONPATH": str(REPO_ROOT),
    }

    result = subprocess.run(
        [
            "node",
            str(BIN),
            "hooks",
            "status",
            "--project-root",
            str(tmp_path),
            "--json",
        ],
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["active"] is False
    assert payload["routeCount"] == 0
    canonical = json.loads((REPO_ROOT / "hooks" / "codex-hooks.json").read_text(encoding="utf-8"))
    expected_routes = sum(
        "ui_clone.hooks" in hook.get("command", "")
        for entries in canonical["hooks"].values()
        for entry in entries
        for hook in entry["hooks"]
    )
    assert payload["canonicalRouteCount"] == expected_routes


def test_package_json_bin_and_version_match_pyproject() -> None:
    package = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert package["name"] == "ui-clone-cli"
    assert package["bin"]["ui-clone"] == "bin/ui-clone"
    assert package["version"] == pyproject["project"]["version"]


@pytest.mark.skipif(not _node_available(), reason="node is required for npm wrapper tests")
def test_help_only_documents_the_default_fast_surface() -> None:
    result = subprocess.run(["node", str(BIN), "--help"], capture_output=True, text=True)
    assert result.returncode == 0
    assert "ui-clone recon" in result.stdout
    assert "ui-clone qa" in result.stdout
    assert "ui-clone pipeline" not in result.stdout
    assert "ui-clone gate" not in result.stdout


@pytest.mark.skipif(not _node_available(), reason="node is required for npm wrapper tests")
@pytest.mark.parametrize("direct", ["0", "1"])
def test_workspace_package_cannot_shadow_wrapper_engine(tmp_path: Path, direct: str) -> None:
    package = tmp_path / "ui_clone"
    package.mkdir()
    (package / "__init__.py").write_text('raise RuntimeError("workspace package executed")\n')
    (package / "fast.py").write_text('print("workspace engine executed")\n')
    uv = tmp_path / "uv"
    uv.write_text(
        '#!/bin/sh\nif [ "$1" = --version ]; then exit 0; fi\n'
        'while [ "$1" != python ]; do shift; done\nshift\nexec "$TEST_PYTHON" "$@"\n'
    )
    uv.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "TEST_PYTHON": sys.executable,
        "UI_CLONE_CLI_PYTHON_DIRECT": direct,
        "PYTHONSAFEPATH": "",
    }
    result = subprocess.run(
        ["node", str(BIN), "fast", "--help"], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "python -m ui_clone.fast recon" in result.stdout
    assert "workspace" not in result.stdout + result.stderr
