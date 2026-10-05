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
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "video-motion-compare.sh"


def _extract_motion_block() -> str:
    code = SCRIPT.read_text(encoding="utf-8")
    anchor = 'if [ -f "$REF_DIR/motion.json" ]; then'
    start = code.index(anchor)
    heredoc_start = code.index("<<'PY'\n", start) + len("<<'PY'\n")
    heredoc_end = code.index("\nPY\n", heredoc_start)
    return code[heredoc_start:heredoc_end]


def _run(tmp_path: Path, motion: dict) -> tuple[str, str, str, str, str]:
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
    status, scroll, splash, io_, waapi = proc.stdout.strip().split()
    return status, scroll, splash, io_, waapi


def test_motion_block_is_present() -> None:
    assert "scrollTrigger" in _extract_motion_block()


def test_intersection_observers_are_candidates_not_confirmed_reveals(tmp_path: Path) -> None:
    status, scroll, splash, io_, waapi = _run(
        tmp_path,
        {"intersectionObservers": [{"targets": [".card"]}]},
    )
    assert status == "valid"
    assert io_ == "true"
    assert scroll == "false"
    assert splash == "false"
    assert waapi == "false"


def test_scroll_trigger_signals_scroll_scrub(tmp_path: Path) -> None:
    _status, scroll, splash, io_, waapi = _run(
        tmp_path,
        {"scrollTrigger": [{"trigger": ".pin"}]},
    )
    assert scroll == "true"
    assert splash == "false"
    assert io_ == "false"
    assert waapi == "false"


def test_lenis_signals_scroll_scrub(tmp_path: Path) -> None:
    _status, scroll, _splash, _io, _waapi = _run(tmp_path, {"lenis": {"duration": 1.2}})
    assert scroll == "true"


def test_waapi_is_candidate_not_confirmed_splash(tmp_path: Path) -> None:
    _status, scroll, splash, io_, waapi = _run(
        tmp_path,
        {"waapi": [{"target": "div.hero", "delay": 1500, "duration": 400}]},
    )
    assert splash == "false"
    assert scroll == "false"
    assert io_ == "false"
    assert waapi == "true"


def test_empty_motion_json_yields_all_false(tmp_path: Path) -> None:
    assert _run(tmp_path, {}) == ("valid", "false", "false", "false", "false")


def test_native_transient_overlay_signals_splash_without_waapi(tmp_path: Path) -> None:
    assert _run(tmp_path, {"waapi": [], "loadLifecycle": {"hasTransientOverlay": True}}) == (
        "valid", "false", "true", "false", "false"
    )


def test_persistent_hero_does_not_signal_splash(tmp_path: Path) -> None:
    assert _run(tmp_path, {"loadLifecycle": {"hasTransientOverlay": False}}) == (
        "valid", "false", "false", "false", "false"
    )


def test_failed_lifecycle_capture_does_not_allow_clean_motion_skip(tmp_path: Path) -> None:
    assert _run(tmp_path, {"loadLifecycle": {"status": "unknown"}}) == (
        "invalid", "false", "false", "false", "false"
    )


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
    assert proc.stdout.split() == ["invalid", "false", "false", "false", "false"]


@pytest.mark.parametrize("motion", [
    {"waapi": [{"sourceType": "CSSAnimation", "animationName": "marquee", "timing": {"iterations": "Infinity"}}]},
    {"intersectionObservers": [{"targets": ["a.preload"]}]},
    {"intersectionObservers": [{"targets": ["video.hero"]}]},
])
def test_wrapper_requires_classification_of_ambiguous_motion(
    tmp_path: Path, motion: dict,
) -> None:
    project, _compare = _wrapper_project(tmp_path)
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "motion.json").write_text(json.dumps(motion), encoding="utf-8")
    calls = tmp_path / "compare.calls"
    env = dict(os.environ, PLUGIN_ROOT=str(project), PRE_FILTER="0", UI_CLONE_FAKE_COMPARE_CALLS=str(calls))
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "http://impl.test", "stub", str(ref)],
        capture_output=True, text=True, timeout=30, env=env,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert not calls.exists()
    result = (ref / "transitions" / "video-motion-result.txt").read_text()
    assert "unclassified motion candidates" in result
    assert "# video-motion-compare: INCOMPLETE" in result


def test_observed_splash_remains_confirmed_with_waapi_candidate(tmp_path: Path) -> None:
    project, _compare = _wrapper_project(tmp_path)
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "motion.json").write_text(json.dumps({"waapi": [{"target": ".intro"}]}), encoding="utf-8")
    calls = tmp_path / "compare.calls"
    env = dict(os.environ, PLUGIN_ROOT=str(project), PRE_FILTER="0", UI_CLONE_OBSERVED_SPLASH="1",
               UI_CLONE_FAKE_COMPARE_CALLS=str(calls))
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "http://impl.test", "stub", str(ref)],
        capture_output=True, text=True, timeout=30, env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls.read_text().strip() == "called"


def _wrapper_project(tmp_path: Path) -> tuple[Path, Path]:
    project = tmp_path / "project"
    position_lib = project / "scripts" / "verify" / "lib"
    position_lib.mkdir(parents=True)
    (position_lib / "position-compare.sh").write_text(
        "dynamic_selectors_from_spec() { printf '%s' ''; }\n", encoding="utf-8"
    )
    lock_lib = project / "scripts" / "lib"
    lock_lib.mkdir()
    shutil.copy(ROOT / "scripts" / "lib" / "exclusive-lock.sh", lock_lib)
    compare = project / "scripts" / "verify" / "video-transition-compare.sh"
    compare.write_text(
        "#!/usr/bin/env bash\n"
        "echo called >> \"$UI_CLONE_FAKE_COMPARE_CALLS\"\n"
        "echo 'Total frames compared: 1'\n"
        "echo 'Pass: 1, Fail: 0'\n",
        encoding="utf-8",
    )
    compare.chmod(0o755)
    return project, compare


@pytest.mark.parametrize("motion_text,status", [(None, "missing"), ("not json", "invalid")])
def test_wrapper_rejects_absent_or_malformed_motion_evidence(
    tmp_path: Path, motion_text: str | None, status: str
) -> None:
    project, _compare = _wrapper_project(tmp_path)
    ref = tmp_path / "ref"
    ref.mkdir()
    if motion_text is not None:
        (ref / "motion.json").write_text(motion_text, encoding="utf-8")
    env = dict(os.environ, PLUGIN_ROOT=str(project), PRE_FILTER="0")
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "http://impl.test", "stub", str(ref)],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    result = (ref / "transitions" / "video-motion-result.txt").read_text()
    assert f"motion evidence is {status}" in result
    assert "INCOMPLETE" in result


def test_wrapper_runs_scroll_check_for_sweep_observed_motion(tmp_path: Path) -> None:
    project, _compare = _wrapper_project(tmp_path)
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "motion.json").write_text("{}", encoding="utf-8")
    calls = tmp_path / "compare.calls"
    env = dict(
        os.environ,
        PLUGIN_ROOT=str(project),
        PRE_FILTER="0",
        UI_CLONE_OBSERVED_SCROLL="1",
        UI_CLONE_FAKE_COMPARE_CALLS=str(calls),
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "http://impl.test", "stub", str(ref)],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls.read_text().strip() == "called"
