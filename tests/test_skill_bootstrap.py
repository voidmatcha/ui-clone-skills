"""Run the shipped shell preflights with isolated roots and offline tools."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = (
    "skills/ui-reverse-engineering/references/session-setup.md",
    "skills/ui-capture/SKILL.md",
)
ROOT_KEYS = ("UI_CLONE_ROOT", "PLUGIN_ROOT", "CODEX_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT")


def _run(
    tmp_path: Path, guide: str, first: int, *, valid: bool = True, capture_exit: int = 0
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    home, tools = tmp_path / "home", tmp_path / "bin"
    home.mkdir()
    tools.mkdir()
    log = tmp_path / "uv-args"
    env = {"HOME": str(home), "PATH": f"{tools}:/usr/bin:/bin", "BOOTSTRAP_UV_LOG": str(log)}
    for key in ROOT_KEYS[first:]:
        directory = tmp_path / key.lower()
        directory.mkdir()
        partial_plugin = first == 0 and valid and key == "PLUGIN_ROOT"
        if (key != ROOT_KEYS[first] or valid) and not partial_plugin:
            marker = directory / "ui_clone/fast/recon.py"
            marker.parent.mkdir(parents=True)
            marker.touch()
        env[key] = str(directory)
    for name in ("agent-browser", "ffmpeg", "dssim", "magick", "node", "uv"):
        tool = tools / name
        body = (
            'printf "%s\\n" "$@" > "$BOOTSTRAP_UV_LOG"\n'
            f"exit {capture_exit}\n" if name == "uv" else "exit 0\n"
        )
        tool.write_text("#!/bin/sh\n" + body)
        tool.chmod(0o755)
    text = (ROOT / guide).read_text()
    script = text.split("```bash\n", 1)[1].split("```", 1)[0]
    script += '\nprintf "selected=%s\\n" "$UI_CLONE_ROOT"\n'
    result = subprocess.run(
        ["/bin/bash", "-c", script], cwd=home, env=env,
        capture_output=True, text=True, timeout=10,
    )
    return result, Path(env[ROOT_KEYS[first]]), log


@pytest.mark.parametrize("guide", GUIDES)
@pytest.mark.parametrize("first", range(len(ROOT_KEYS)), ids=ROOT_KEYS)
def test_documented_bootstrap_prefers_explicit_root(
    tmp_path: Path, guide: str, first: int
) -> None:
    result, selected, log = _run(tmp_path, guide, first)
    assert result.returncode == 0, result.stderr
    assert f"selected={selected}" in result.stdout
    if guide.endswith("/SKILL.md"):
        arguments = log.read_text().splitlines()
        assert arguments[arguments.index("--project") + 1] == str(selected)
        assert arguments[-2:] == ["--intent", "capture"]
    else:
        assert not log.exists()


@pytest.mark.parametrize("guide", GUIDES)
def test_invalid_explicit_root_reports_failure_without_falling_back(
    tmp_path: Path, guide: str
) -> None:
    result, _, log = _run(tmp_path, guide, 0, valid=False)
    assert result.returncode in (1, 2)
    assert "ui_clone-package" in result.stderr or "root is unavailable" in result.stderr
    assert not log.exists()


def test_capture_bootstrap_preserves_driver_failure(tmp_path: Path) -> None:
    result, _, log = _run(tmp_path, GUIDES[1], 0, capture_exit=7)
    assert result.returncode == 7
    assert log.exists()
    assert "selected=" not in result.stdout
