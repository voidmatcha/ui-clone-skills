"""Regression: a page that tilts cards at random fails against its own second visit, so no clone can match it there."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from ui_clone.fast import motion_receipts

SCRIPT = Path(__file__).resolve().parents[1] / "skills/visual-debug/scripts/transition-trajectory-compare.sh"

FAKE_AB = """#!/usr/bin/env bash
for last; do :; done
case "$*" in
  *" screenshot "*) echo png > "$last" ;;
  *innerWidth*) echo 1440 ;;
  *scrollHeight*) echo 5000 ;;
  *) echo 0 ;;
esac
"""
# The amount that differs is read from the environment: implementation and second visit, per position.
FAKE_MAGICK = """#!/usr/bin/env bash
case "$*" in
  identify*) printf 1000x1000 ;;
  *ref-again/50.png*) echo "$SELF_50" >&2 ;;
  *compare*impl/50.png*) echo "$IMPL_50" >&2 ;;
  *compare*impl/100.png*) echo "$IMPL_100" >&2 ;;
  *) echo 0 >&2 ;;
esac
"""


def _run(tmp_path: Path, impl: int, itself: int, end: int = 0) -> tuple[int, str]:
    (tmp_path / "bin").mkdir()
    for name, body in (("agent-browser", FAKE_AB), ("magick", FAKE_MAGICK)):
        (tmp_path / "bin" / name).write_text(body, encoding="utf-8")
        (tmp_path / "bin" / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "WAIT_REF": "0", "WAIT_IMPL": "0", "WAIT_SCROLL_SETTLE_MS": "0",
           "TRAJECTORY_POINTS": "0 50 100", "IMPL_50": str(impl), "SELF_50": str(itself), "IMPL_100": str(end)}
    done = subprocess.run(["bash", str(SCRIPT), "http://ref.invalid", "http://impl.invalid", "s", str(tmp_path / "ref")],
                          capture_output=True, text=True, timeout=60, env=env, check=False)
    return done.returncode, (tmp_path / "ref/transitions/trajectory-result.txt").read_text(encoding="utf-8")


def test_a_position_where_the_reference_differs_from_itself_is_unmeasurable(tmp_path: Path) -> None:
    code, text = _run(tmp_path, impl=13000, itself=11000)
    assert code == 3 and "⚪ 1 sample point(s) unmeasurable" in text and "❌" not in text
    assert not motion_receipts.TRAJECTORY_FAIL_RE.search(text)


@pytest.mark.parametrize(("impl", "itself"), [
    (13000, 0),  # the reference repeats itself
    (13000, 4000),  # it differs, but within the ceiling
    (60000, 11000),  # the implementation differs far more
])
def test_a_real_difference_still_fails(tmp_path: Path, impl: int, itself: int) -> None:
    code, text = _run(tmp_path, impl=impl, itself=itself)
    assert code == 1 and "❌ 1/3 sample point(s) exceeded ceiling" in text


def test_another_position_that_differs_is_still_a_failure(tmp_path: Path) -> None:
    code, text = _run(tmp_path, impl=13000, itself=11000, end=9000)
    assert code == 1 and "❌ 1/3 sample point(s) exceeded ceiling" in text and "⚪ 1 sample point(s)" in text


@pytest.mark.parametrize(("row", "state"), [("⚪ 1 sample point(s) unmeasurable — x\n", "incomplete"), ("", "pass")])
def test_an_unjudged_position_keeps_the_scroll_motion_incomplete(tmp_path: Path, row: str, state: str) -> None:
    (tmp_path / "transitions").mkdir()
    (tmp_path / "transitions/trajectory-result.txt").write_text(row, encoding="utf-8")
    text = "## pre-filter: settled-position trajectory probe\n\n⚪ trajectory pre-filter: x\n\n## Scroll-driven motion (scroll)\n\n✅ Scroll-driven motion clean\n"
    assert motion_receipts._scroll_status(tmp_path, text)[0]["status"] == state
