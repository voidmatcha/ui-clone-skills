"""Timing failures retain browser diagnostics and cannot dispatch a click."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/verify/video-transition-compare.sh"


def _run(
    tmp_path: Path, output: str, *, exit_code: int = 0, phase: str = "onset"
) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    source = SCRIPT.read_text()
    timing = source.split("parse_record_timing_eval() {", 1)[1].split(
        "# ── Time-coupled media freeze", 1
    )[0]
    action = source.split("perform_action() {", 1)[1].split("\n}\n\nparse_record_timing_eval", 1)[0]
    browser = tmp_path / "agent-browser"
    browser.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$MOCK_OUTPUT"\n'
        'printf "browser diagnostic\\n" >&2\nexit "$MOCK_EXIT"\n'
    )
    browser.chmod(0o755)
    harness = tmp_path / "harness.sh"
    harness.write_text(
        "set -euo pipefail\nPRE_ACTION_WAIT=0\nRECORD_DURATION=0\nTARGET_MEASURE_SELECTOR=button\n"
        "restore_visible_target_rect() { return 0; }\n"
        f"parse_record_timing_eval() {{{timing}\n"
        f"perform_action() {{{action}\n}}\n"
        'if [ "$1" = epoch ]; then start_record_epoch test "$2"; '
        'elif [ "$1" = click ]; then perform_action test click:button "$2/target.json" '
        '"$2/click.json" "$2/onset.txt"; '
        'else capture_action_onset test "$2/onset.txt"; fi\n'
    )
    (tmp_path / "target.json").write_text('{"found":true,"matchIndex":0}')
    env = dict(os.environ, MOCK_OUTPUT=output, MOCK_EXIT=str(exit_code))
    env["PATH"] = f"{tmp_path}:{env['PATH']}"
    result = subprocess.run(
        ["bash", str(harness), phase, str(tmp_path)],
        text=True,
        capture_output=True,
        env=env,
        timeout=10,
    )
    prefix = "record-epoch" if phase == "epoch" else "action-onset"
    receipt = json.loads((tmp_path / f"{prefix}.receipt.json").read_text())
    assert (tmp_path / f"{prefix}.stdout").read_text() == output + "\n"
    assert (tmp_path / f"{prefix}.stderr").read_text() == "browser diagnostic\n"
    assert (tmp_path / f"{prefix}.exit-code.txt").read_text() == f"{exit_code}\n"
    return result, receipt


@pytest.mark.parametrize(
    "output",
    ["1.25", '"1.250000"', '{"success":true,"data":{"result":"1.250000"}}'],
)
def test_numeric_and_enveloped_onset(tmp_path: Path, output: str) -> None:
    result, receipt = _run(tmp_path, output)
    assert result.returncode == 0, result.stdout + result.stderr
    assert receipt["parseStatus"] == "valid"
    assert (tmp_path / "onset.txt").read_text() == "1.250000\n"


@pytest.mark.parametrize("output", ['""', "0", "-1", "NaN", "true", "garbage"])
def test_bad_onset_prevents_click(tmp_path: Path, output: str) -> None:
    (tmp_path / "onset.txt").write_text("stale")
    result, receipt = _run(tmp_path, output, phase="click")
    assert result.returncode == 2
    assert receipt["parseStatus"] == "invalid"
    assert receipt["error"]
    assert not (tmp_path / "onset.txt").exists()
    assert not (tmp_path / "click.json").exists()


@pytest.mark.parametrize("phase", ["onset", "epoch"])
def test_cli_failure_rejects_valid_looking_stdout(tmp_path: Path, phase: str) -> None:
    output = "1.25" if phase == "onset" else '{"performanceMs":0,"wallMs":123}'
    result, receipt = _run(tmp_path, output, exit_code=7, phase=phase)
    assert result.returncode == 2
    assert receipt["cliExitCode"] == 7
    assert receipt["parseStatus"] == "invalid"


def test_epoch_clock_receipt(tmp_path: Path) -> None:
    result, receipt = _run(
        tmp_path,
        '{"success":true,"data":{"result":{"performanceMs":0,"wallMs":123}}}',
        phase="epoch",
    )
    assert result.returncode == 0
    assert receipt["value"] == {"performanceMs": 0, "wallMs": 123}


@pytest.mark.parametrize(
    "output",
    ['"ok"', '{"performanceMs":null,"wallMs":123}', '{"success":false,"data":{"result":1}}'],
)
def test_invalid_epoch_is_unmeasurable(tmp_path: Path, output: str) -> None:
    result, receipt = _run(tmp_path, output, phase="epoch")
    assert result.returncode == 2
    assert receipt["parseStatus"] == "invalid"
