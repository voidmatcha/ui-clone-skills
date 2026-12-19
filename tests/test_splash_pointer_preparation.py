"""Splash pointer input must precede recording/navigation on every capture side."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/video-transition-compare.sh"


def run_capture(
    tmp_path: Path, side: str, failure: str = "", retry: bool = False
) -> subprocess.CompletedProcess[str]:
    source = SCRIPT.read_text()
    stop = source[source.index("stop_record_with_receipt() {") : source.index("bind_capture_retry_source_metadata() {")]
    functions = stop + source[
        source.index("_prepare_splash_pointer() {") : source.index(
            "# Self-calibration only applies"
        )
    ]
    harness = r"""
set -uo pipefail
VIEW_W=1440; VIEW_H=900; RECORD_DURATION=1
RED=''; NC=''
OUT_DIR="$TEST_DIR"
agent-browser() {
  printf '%s\n' "$*" >> "$TEST_DIR/calls.txt"
  case "$*" in
    *"open about:blank"*) [ "$FAILURE" != blank ] ;;
    *"set viewport"*) [ "$FAILURE" != viewport ] ;;
    *"mouse move"*) [ "$FAILURE" != pointer ] ;;
    *"--json record stop"*)
      if [ "$FAILURE" = stop ]; then
        echo '{"success":false,"error":"encoder fell behind"}'
        return 1
      fi
      echo '{"success":true}' ;;
    *) return 0 ;;
  esac
}
preflight_capture_space() { return 0; }
sleep() { :; }
ab_open_recover() { agent-browser --session "$1" open "$2"; }
freeze_videos() { :; }
_splash_mask_media() { :; }
_wait_nav_anchor() {
  if [ "$RETRY" = 1 ] && [ ! -f "$TEST_DIR/retried" ]; then
    touch "$TEST_DIR/retried"; return 1
  fi
}
retain_failed_splash_attempt() { :; }
_splash_navigation_receipt() { :; }
_recorded_duration() { echo 1; }
write_video_source_metadata() { return 0; }
"""
    return subprocess.run(
        [
            "bash",
            "-c",
            harness
            + functions
            + f'\n_splash_record "session-{side}" https://site.example "$TEST_DIR/raw.webm" {shlex.quote(side)}',
        ],
        env={**os.environ, "TEST_DIR": str(tmp_path), "FAILURE": failure, "RETRY": str(int(retry))},
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


@pytest.mark.parametrize("side", ["ref", "impl", "refcal"])
def test_splash_parks_native_pointer_on_blank_before_recording(tmp_path: Path, side: str) -> None:
    result = run_capture(tmp_path, side)
    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "calls.txt").read_text().splitlines()
    assert calls[:5] == [
        f"--session session-{side} open about:blank",
        f"--session session-{side} set viewport 1440 900",
        f"--session session-{side} mouse move -100 -100",
        f"--session session-{side} record start {tmp_path}/raw.webm",
        f"--session session-{side} open https://site.example",
    ]
    assert json.loads((tmp_path / "record-stop.json").read_text()) == {"success": True}
    receipt = json.loads((tmp_path / "splash-pointer-prepare-1.json").read_text())
    assert receipt["status"] == "prepared"
    assert receipt["side"] == side and receipt["session"] == f"session-{side}"
    assert receipt["phase"] == "blank-before-record-and-navigation"
    assert receipt["pointer"] == {"x": -100, "y": -100}
    assert receipt["steps"] == [
        {"stage": stage, "exitCode": 0} for stage in ("blank", "viewport", "pointer")
    ]


def test_encoder_failure_preserves_stop_error_and_blocks_capture(tmp_path: Path) -> None:
    result = run_capture(tmp_path, "ref", "stop")
    assert result.returncode == 2
    assert "UNMEASURABLE: recorder stop failed" in result.stderr
    assert json.loads((tmp_path / "record-stop.json").read_text())["error"] == "encoder fell behind"


@pytest.mark.parametrize("side", ["ref", "impl", "refcal"])
@pytest.mark.parametrize("failure", ["blank", "viewport", "pointer"])
def test_preparation_failure_retains_receipt_and_prevents_capture(
    tmp_path: Path, side: str, failure: str
) -> None:
    result = run_capture(tmp_path, side, failure)
    assert result.returncode == 2
    assert "UNMEASURABLE" in result.stderr
    calls = (tmp_path / "calls.txt").read_text()
    assert "record start" not in calls and "https://site.example" not in calls
    receipt = json.loads((tmp_path / "splash-pointer-prepare-1.json").read_text())
    assert receipt["status"] == "incomplete" and receipt["failedStage"] == failure
    assert receipt["steps"][-1] == {"stage": failure, "exitCode": 1}


def test_navigation_retry_repeats_pointer_preparation_and_retains_attempts(tmp_path: Path) -> None:
    result = run_capture(tmp_path, "refcal", retry=True)
    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "calls.txt").read_text()
    assert calls.count("mouse move -100 -100") == 2
    for attempt in (1, 2):
        receipt = json.loads((tmp_path / f"splash-pointer-prepare-{attempt}.json").read_text())
        assert receipt["attempt"] == attempt and receipt["status"] == "prepared"


def test_refcal_preparation_failure_cannot_fall_back_to_pixel_verdict() -> None:
    source = SCRIPT.read_text()
    start = source.index('      if [ "${SPLASH_POINTER_PREPARATION_FAILED:-0}" -eq 1 ]; then')
    end = source.index("      stop_on_resource_receipt", start)
    result = subprocess.run(
        [
            "bash",
            "-c",
            "SPLASH_POINTER_PREPARATION_FAILED=1\n" + source[start:end] + "\necho fallback",
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=5,
    )
    assert result.returncode == 2
    assert "UNMEASURABLE" in result.stderr and "fallback" not in result.stdout
