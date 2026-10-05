"""Compact stdout must never become a different verification verdict."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts/verify/lib/result-excerpt.sh"
COMPARATOR = ROOT / "scripts/verify/video-transition-compare.sh"


def excerpt(text: str) -> str:
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; ui_clone_print_result_excerpt', "_", str(HELPER)],
        input=text, text=True, capture_output=True, check=True, timeout=10,
    )
    return result.stdout


@pytest.mark.parametrize("count", [0, 1, 10, 11, 1000])
def test_frame_output_is_bounded_without_losing_verdict_rows(count: int) -> None:
    frames = "".join(f"| f-{i:06d} | 0.1 | ❌ |\n" for i in range(count))
    before = "| arc-timing | mismatch | ❌ |\n"
    after = "| capture-phase | retryable-unmeasurable | ⚠ |\n"
    output = excerpt(before + frames + after)
    assert before in output and after in output
    assert output.count("| f-") == min(count, 10)
    if count > 10:
        assert f"{count - 10} additional frame rows omitted" in output
        assert "see result.txt" in output
    else:
        assert "omitted" not in output


def test_non_frame_rows_are_not_reclassified_or_filtered() -> None:
    text = "| distribution | pass-by-distribution | ✅ |\n| missing | UNMEASURABLE | ⚠ |\n"
    assert excerpt(text) == text


def test_comparator_retains_full_report_and_original_exit_verdict(tmp_path: Path) -> None:
    """Execute the real output section with 500 failures, without a browser."""
    source = COMPARATOR.read_text(encoding="utf-8")
    output_section = source.split("# ── Phase 5: Output results ──", 1)[1]
    frames = "".join(f"| f-{i:06d} | 0.1 | ❌ |\n" for i in range(500))
    # Remaining output branches use only these counters and labels.
    setup = '''
source "$1"
OUT_DIR="$2"; ORIG_URL=https://example.com; IMPL_URL=http://example.test
ACTION=splash; MIN_COUNT=500; PASS=0; FAIL=500; SSIM_THRESHOLD=0.90
CAPTURE_RETRYABLE=0; BOLD=; NC=; GREEN=; RED=; YELLOW=
RESULTS=$(printf '%s' "$3")
'''
    result = subprocess.run(
        ["bash", "-c", setup + output_section, "_", str(HELPER), str(tmp_path), frames],
        text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 1, result.stderr
    assert "500 FAIL" in result.stdout
    assert result.stdout.count("| f-") == 10
    report = (tmp_path / "result.txt").read_text(encoding="utf-8")
    assert "Fail: 500" in report
    assert report.count("| f-") == 500
    assert "omitted" not in report
