"""Regression: click-state-compare.sh must not report UNMEASURABLE as divergence.

video-transition-compare.sh's exit-code contract is 0=clean, 1=measured SSIM
divergence, 2=UNMEASURABLE (ROI/setup capture failed before any comparison
happened — no measurement was ever taken). click-state-compare.sh used to
collapse the non-zero cases with a single `if ... then clean else
divergence`, so a run where the implementation-side selector never resolved
(exit 2) was written to the result file and counted exactly like a real
SSIM failure (exit 1) — a false "the implementation is visually wrong"
verdict for a run that never measured anything.

These tests run click-state-compare.sh's dispatch loop against a stub
$COMPARE script that returns a chosen exit code, the same way
tests/gates/test_hover_state_skips.py isolates hover-state-compare.sh's
logic without needing agent-browser or a live page.
"""

from __future__ import annotations

import json
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh"


def _write_stub_compare(project_root: Path, exit_code: int) -> None:
    verify_dir = project_root / "scripts" / "verify"
    verify_dir.mkdir(parents=True, exist_ok=True)
    stub = verify_dir / "video-transition-compare.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "stub compare called: $*"\n'
        f"exit {exit_code}\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)


def _run(
    tmp_path: Path, *, compare_exit_code: int, target_ids: str = "", two_targets: bool = False
) -> tuple[int, str]:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    regions = {
        "regions": [
            {"name": "tab-1", "triggerType": "click-toggle", "selector": ".tab-1"},
            *(
                [{"name": "tab-2", "triggerType": "click-toggle", "selector": ".tab-2"}]
                if two_targets
                else []
            ),
        ]
    }
    (ref_dir / "regions.json").write_text(json.dumps(regions), encoding="utf-8")

    project_root = tmp_path / "project"
    _write_stub_compare(project_root, compare_exit_code)
    env = {
        "PLUGIN_ROOT": str(project_root),
        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        "CLICK_TARGET_IDS": target_ids,
    }
    proc = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "https://example.test/",
            "https://example.test/",
            "test-session",
            str(ref_dir),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    result_text = (ref_dir / "transitions" / "click-state-result.txt").read_text(
        encoding="utf-8"
    )
    return proc.returncode, result_text


def test_clean_run_exits_zero(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=0)
    assert code == 0
    assert "✅ tab-1 clean" in result


def test_unmeasurable_run_is_reported_as_unmeasurable_not_divergence(
    tmp_path: Path,
) -> None:
    code, result = _run(tmp_path, compare_exit_code=2)
    assert code == 2, "UNMEASURABLE must be a distinct exit code from divergence (1)"
    assert "UNMEASURABLE" in result
    assert "divergence" not in result
    assert "0/1 click target-run(s) diverged" in result
    assert "1/1 UNMEASURABLE" in result


def test_real_divergence_is_still_reported_as_divergence(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=1)
    assert code == 1
    assert "❌ tab-1 divergence" in result
    assert "tab-1 UNMEASURABLE" not in result
    assert "1/1 click target-run(s) diverged, 0/1 UNMEASURABLE" in result


def test_target_filter_reruns_only_requested_click(tmp_path: Path) -> None:
    code, result = _run(
        tmp_path, compare_exit_code=1, target_ids="tab-2", two_targets=True
    )
    assert code == 1
    assert "tab-1 (" not in result
    assert "❌ tab-2 divergence" in result
    assert "1/1 click target-run(s) diverged" in result


def test_missing_requested_target_is_unmeasurable(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=0, target_ids="missing")
    assert code == 2
    assert "requested click target ids were not found: missing" in result
