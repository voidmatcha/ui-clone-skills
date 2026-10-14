"""Regression checks for the subprocess timeout review ratchet."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKS_PATH = ROOT / "scripts" / "ci" / "review_checks.py"
SPEC = importlib.util.spec_from_file_location("review_checks_timeouts", CHECKS_PATH)
assert SPEC is not None and SPEC.loader is not None
review_checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review_checks)


def test_timeout_count_covers_subprocess_apis_and_aliases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_calls.py").write_text(
        "import subprocess as sp\n"
        "from subprocess import check_output as output, Popen as spawn\n"
        "sp.run(['true'])\n"
        "sp.check_output(['true'])\n"
        "sp.check_call(['true'])\n"
        "sp.call(['true'])\n"
        "sp.Popen(['true'])\n"
        "output(['true'])\n"
        "spawn(['true'])\n"
        "sp.run(['true'], timeout=2)\n"
        "output(['true'], timeout=2)\n",
        encoding="utf-8",
    )
    integration = tests / "integration"
    integration.mkdir()
    (integration / "test_ignored.py").write_text(
        "import subprocess\nsubprocess.Popen(['true'])\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)

    assert review_checks.count_subprocess_without_timeout() == 0
    assert capsys.readouterr().out == "7\n"


def test_timeout_count_ignores_unrelated_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_calls.py").write_text(
        "from subprocess import run as execute\n"
        "from other import Popen\n"
        "execute(['true'])\n"
        "Popen(['true'])\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    assert review_checks.count_subprocess_without_timeout() == 0
    assert capsys.readouterr().out == "1\n"


def test_timeout_ratchet_rejects_stale_high_baseline() -> None:
    script = (ROOT / "scripts" / "ci" / "review.sh").read_text(encoding="utf-8")
    ratchet = script.split('section "Subprocess timeouts"', 1)[1].split(
        '# ── 10. Language consistency ──', 1
    )[0]
    baseline = int(ratchet.split("SUBPROCESS_NO_TIMEOUT_BASELINE=", 1)[1].splitlines()[0])
    harness = (
        "section() { :; }; ok() { echo ok; }; warn() { echo warn; }; "
        'err() { echo err; }; python3() { echo "$TEST_COUNT"; }; '
        f"{ratchet}"
    )
    result = subprocess.run(
        ["bash", "-c", harness],
        env={"TEST_COUNT": str(baseline - 1)},
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "err"
