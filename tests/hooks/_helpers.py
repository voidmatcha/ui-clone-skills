"""Shared subprocess helper for hook tests."""

from __future__ import annotations

import os
import subprocess
import sys


def run_hook(
    module: str, stdin_data: str = "", env: dict | None = None
) -> subprocess.CompletedProcess[str]:
    merged_env = {**os.environ, **(env or {})}
    for key in ("CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"):
        if env is None or key not in env:
            merged_env.pop(key, None)
    return subprocess.run(
        [sys.executable, "-m", module],
        input=stdin_data,
        capture_output=True,
        text=True,
        env=merged_env,
    )


__all__ = ["run_hook"]
