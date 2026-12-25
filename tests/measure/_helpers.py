"""Shared test helpers for measure/.

Extracted from test_section_compare.py so split test files import from a
single source of truth instead of duplicating ~100 lines of
prelude each. (Codex Item-6 follow-up.)
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]



def _run_script(script_rel: str, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    script = _project_root() / script_rel
    assert script.is_file(), f"missing {script}"
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True, text=True, timeout=timeout,
    )


__all__ = ["_project_root", "_run_script"]
