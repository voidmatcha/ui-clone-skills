"""Regressions for standalone CLI help and damaged local module resolution."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROUTER = Path("ui-reverse-engineering/scripts/ui-clone.mjs")
WINDOW = {"requestedMs": 450, "beforeMs": 460, "afterMs": 480, "earlyMs": 5, "lateMs": 100}


def invoke(
    home: Path, router: Path, *args: str, root: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    if root:
        env["UI_CLONE_ROOT"] = str(root)
    return subprocess.run(
        ["node", str(router), *args],
        env=env,
        input=json.dumps(WINDOW),
        capture_output=True,
        text=True,
        timeout=15,
    )


@pytest.mark.parametrize("command", ["diagnose", "doctor"])
@pytest.mark.parametrize("flag", ["--help", "-h", "help"])
def test_command_help_needs_no_engine_or_siblings(tmp_path: Path, command: str, flag: str) -> None:
    skill = tmp_path / "skills/ui-reverse-engineering"
    shutil.copytree(ROOT / "skills/ui-reverse-engineering", skill)
    result = invoke(tmp_path, tmp_path / "skills" / ROUTER, command, flag)
    assert result.returncode == 0, result.stderr
    assert "diagnose" in result.stdout and "doctor" in result.stdout
    assert not result.stderr


def test_dangling_sibling_is_a_damaged_installation(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    shutil.copytree(ROOT / "skills/ui-reverse-engineering", skills / "ui-reverse-engineering")
    target = skills / "ui-capture/scripts/capture-ready"
    target.parent.mkdir(parents=True)
    target.symlink_to(tmp_path / "removed-capture", target_is_directory=True)
    broken = invoke(tmp_path, skills / ROUTER, "diagnose", "-", root=ROOT)
    assert broken.returncode == 1
    assert "mismatch" in broken.stderr and not broken.stdout
    target.unlink()
    missing = invoke(tmp_path, skills / ROUTER, "diagnose", "-", root=ROOT)
    assert missing.returncode == 0, missing.stderr
    assert json.loads(missing.stdout)["status"] == "within-window"


def test_extra_help_arguments_do_not_silently_skip_input(tmp_path: Path) -> None:
    result = invoke(tmp_path, ROOT / "skills" / ROUTER, "diagnose", "--help", "-")
    assert result.returncode == 1 and not result.stdout
