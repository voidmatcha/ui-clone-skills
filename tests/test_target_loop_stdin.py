"""Regression: hover/click target loops must not let a child process eat target lines.

In run4 the hover result headers read ``v-link``, ``con`` and ``xpertise-card``
for ``.nav-link``, ``.nav-icon`` and ``.expertise-card``: the per-target loop read
its target file on stdin, a command in the loop body (ffmpeg, a browser CLI)
consumed the first bytes of the next line, and ``read`` then split what was left.
The target loops read from file descriptor 3, so a body command that reads stdin
cannot reach them. These tests run the scripts' own ``while read`` and ``done``
lines around a stub body that reads stdin.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "visual-debug" / "scripts"

HOVER_NAMES = [".nav-link", ".nav-icon", ".expertise-card"]
# (script, read-loop header regex, loop footer prefix, variable holding the printed name, fields per line)
LOOPS = [
    ("hover-state-compare.sh", r"^\s*while IFS=\$'\\t' read -r NAME TTYPE SELECTOR[^\n]*; do$", "  done", "NAME", 3),
    ("click-state-compare.sh", r"^\s*while IFS=\$'\\t' read -r TARGET_ID NAME TTYPE SELECTOR[^\n]*; do$", "  done", "NAME", 4),
]


def _loop_lines(script: str, header_re: str, footer_prefix: str) -> tuple[str, str]:
    lines = (SCRIPTS / script).read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(header_re, line)]
    assert len(starts) == 1, f"{script}: expected one target loop"
    footer = next(line for line in lines[starts[0]:] if line.startswith(footer_prefix) and "TARGETS" in line)
    return lines[starts[0]], footer


def _run_loop(header: str, footer: str, var: str, fields: int, consume: str) -> list[str]:
    targets = "".join(
        "\t".join([f"id{i}", name, "synth-hover-css", name] if fields == 4 else [name, "synth-hover-css", name]) + "\n"
        for i, name in enumerate(HOVER_NAMES)
    )
    footer_file = footer.replace('"$VP_TARGETS"', '"$T"').replace('"$TARGETS_FILE"', '"$T"')
    script = f"T=$(mktemp)\nprintf '%s' \"$1\" > \"$T\"\n{header}\n  echo \"$" + var + f"\"\n  {consume}\n{footer_file}\n"
    proc = subprocess.run(["bash", "-c", script, "bash", targets], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.splitlines()


@pytest.mark.parametrize(("script", "header_re", "footer", "var", "fields"), LOOPS)
def test_target_names_survive_a_body_command_that_reads_stdin(
    script: str, header_re: str, footer: str, var: str, fields: int
) -> None:
    header, footer_line = _loop_lines(script, header_re, footer)

    names = _run_loop(header, footer_line, var, fields, "dd bs=1 count=5 of=/dev/null 2>/dev/null")

    assert names == HOVER_NAMES


def test_stdin_fed_loop_loses_the_name_prefix_which_the_harness_detects() -> None:
    header = "while IFS=$'\\t' read -r NAME TTYPE SELECTOR; do"

    names = _run_loop(header, 'done < "$T"', "NAME", 3, "dd bs=1 count=5 of=/dev/null 2>/dev/null")

    assert names[0] == ".nav-link"
    assert names[1:] != HOVER_NAMES[1:]
    assert names[1] != ".nav-icon" and ".nav-icon".endswith(names[1])
