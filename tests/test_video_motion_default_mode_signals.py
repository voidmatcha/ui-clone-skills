"""Regression: video-motion-compare's recon signal derivation.

video-motion-compare.sh reads motion.json (a recon artifact) directly.
This test extracts that embedded python block and runs it in isolation
against fixture motion.json payloads — the same technique
tests/gates/test_hover_state_skips.py uses for hover-state-compare.sh's
embedded heredocs — so it exercises the real derivation code, not a
reimplementation of it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "video-motion-compare.sh"


def _extract_motion_block() -> str:
    code = SCRIPT.read_text(encoding="utf-8")
    anchor = 'if [ -f "$REF_DIR/motion.json" ]; then'
    start = code.index(anchor)
    heredoc_start = code.index("<<'PY'\n", start) + len("<<'PY'\n")
    heredoc_end = code.index("\nPY\n", heredoc_start)
    return code[heredoc_start:heredoc_end]


def _run(tmp_path: Path, motion: dict) -> tuple[str, str, str]:
    body = _extract_motion_block()
    motion_path = tmp_path / "motion.json"
    motion_path.write_text(json.dumps(motion), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-c", body, str(motion_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    scroll, splash, io_ = proc.stdout.strip().split()
    return scroll, splash, io_


def test_motion_block_is_present() -> None:
    assert "scrollTrigger" in _extract_motion_block()


def test_intersection_observers_signal_io_reveal(tmp_path: Path) -> None:
    scroll, splash, io_ = _run(
        tmp_path,
        {"intersectionObservers": [{"targets": [".card"]}]},
    )
    assert io_ == "true"
    assert scroll == "false"
    assert splash == "false"


def test_scroll_trigger_signals_scroll_scrub(tmp_path: Path) -> None:
    scroll, splash, io_ = _run(
        tmp_path,
        {"scrollTrigger": [{"trigger": ".pin"}]},
    )
    assert scroll == "true"
    assert splash == "false"
    assert io_ == "false"


def test_lenis_signals_scroll_scrub(tmp_path: Path) -> None:
    scroll, _splash, _io = _run(tmp_path, {"lenis": {"duration": 1.2}})
    assert scroll == "true"


def test_waapi_signals_splash(tmp_path: Path) -> None:
    scroll, splash, io_ = _run(
        tmp_path,
        {"waapi": [{"target": "div.hero", "delay": 1500, "duration": 400}]},
    )
    assert splash == "true"
    assert scroll == "false"
    assert io_ == "false"


def test_empty_motion_json_yields_all_false(tmp_path: Path) -> None:
    assert _run(tmp_path, {}) == ("false", "false", "false")


def test_malformed_motion_json_fails_closed(tmp_path: Path) -> None:
    motion_path = tmp_path / "motion.json"
    motion_path.write_text("not json", encoding="utf-8")
    body = _extract_motion_block()
    proc = subprocess.run(
        [sys.executable, "-c", body, str(motion_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert proc.stdout.split() == ["false", "false", "false"]
