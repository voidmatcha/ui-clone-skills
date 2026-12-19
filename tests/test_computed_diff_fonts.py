"""Check complete computed font stacks through the diagnostic shell command."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/visual-debug/scripts/computed-diff.sh"


@pytest.mark.parametrize(
    "original,implementation,equal",
    [
        ('"Missing", Arial', '"Missing", serif', False),
        ('"Missing", Arial', '"Missing", Arial', True),
        ('"Missing", Arial, serif', '"Missing", serif, Arial', False),
        ('"Missing", Arial', '"Missing"', False),
        ('"Open Sans", Arial', "  'open sans' , arial  ", True),
        ('Open   Sans, Arial', '"Open Sans", Arial', True),
        ('"Font, Name", Arial', "'font, name', Arial", True),
        ('"Font, Name", Arial', 'Font, Name, Arial', False),
        (r'"Font\, Name", Arial', '"Font, Name", Arial', True),
        (r'"Open\20 Sans", Arial', '"Open Sans", Arial', True),
        ('"serif", Arial', 'serif, Arial', False),
        ('"Font  Name", Arial', '"Font Name", Arial', False),
        ('Font\u00a0Name, Arial', 'Font Name, Arial', False),
        ('"Invalid', '"Other', False),
    ],
)
def test_compares_complete_font_family_sequences(
    tmp_path: Path, original: str, implementation: str, equal: bool,
) -> None:
    browser = tmp_path / "agent-browser"
    browser.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "if len(sys.argv) > 3 and sys.argv[3] == 'eval':\n"
        "    arm = 'ORIGINAL' if sys.argv[2].endswith('-orig') else 'IMPLEMENTATION'\n"
        "    print(json.dumps({'h1': {'fontFamily': os.environ[arm]}}))\n",
        encoding="utf-8",
    )
    browser.chmod(0o755)
    result = subprocess.run(
        ["bash", str(SCRIPT), "fonts", "https://reference.example/",
         "http://127.0.0.1:4173/", "h1"],
        text=True, capture_output=True, timeout=10,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
             "ORIGINAL": original, "IMPLEMENTATION": implementation},
    )
    assert result.returncode == (0 if equal else 1), result.stdout + result.stderr
    assert f"**{0 if equal else 1} mismatches found**" in result.stdout
    if not equal:
        assert "| fontFamily |" in result.stdout
        assert "does not establish which font rendered the glyphs" in result.stdout
