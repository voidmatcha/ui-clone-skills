"""Integration tests for the default fast CLI surface."""

import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent


def test_fast_cli_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "ui_clone.fast", "--help"],
        capture_output=True,
        cwd=PROJECT_ROOT,
        timeout=30,
    )
    assert result.returncode == 0


def test_no_python3_inline_in_scripts() -> None:
    pattern = re.compile(r'python3\s+-c\s+["\']import json')
    content = (PROJECT_ROOT / "hooks" / "shim.sh").read_text()
    assert not pattern.search(content)
