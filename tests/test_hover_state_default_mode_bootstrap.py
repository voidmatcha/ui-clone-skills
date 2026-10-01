"""Regression: hover-state-compare's default-mode (recon-only) bootstrap path.

Default-mode ref dirs (produced by `ui_clone.fast recon`, no strict pipeline)
never produce regions.json, verification-plan.json, hover-css-rules.json,
hover-candidates.json, or states/hover/manifest.json — all of those are
strict-pipeline-only artifacts. Before this fix, hover-state-compare.sh's
`if [ ! -f "$REGIONS" ]` guard fired unconditionally in that situation and the
script exited 0 with "hover-state compare skipped" WITHOUT ever attempting to
discover real hover behavior on the reference — a silent unverified-hover
pass on exactly the ref dirs final-qa.md runs this script against.

hover-state-compare.sh now, in that situation, shells out to
scripts/extract/extract-hover-css-rules.sh (a standalone, already-decoupled
extractor that queries the live reference URL) to bootstrap
hover-css-rules.json before falling through to the existing target-resolution
pass, and no longer exits early just because regions.json is missing.

This test extracts the bootstrap conditional as an isolated bash snippet (the
same technique tests/gates/test_hover_state_skips.py uses for this script's
python heredocs) and runs it against a stub extract-hover-css-rules.sh, so it
exercises the real gating logic without needing agent-browser or a live page.
"""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "hover-state-compare.sh"


def _extract_bootstrap_block() -> str:
    code = SCRIPT.read_text(encoding="utf-8")
    anchor = "if [ ! -f \"$REGIONS\" ] && [ ! -f \"$HOVER_CSS\" ]"
    start = code.index(anchor)
    end = code.index("\nfi\n", start) + len("\nfi")
    return code[start:end]


def _write_stub_extractor(project_root: Path, marker: Path) -> None:
    extract_dir = project_root / "scripts" / "extract"
    extract_dir.mkdir(parents=True, exist_ok=True)
    stub = extract_dir / "extract-hover-css-rules.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f"echo \"called: session=$1 ref_dir=$2 url=$3\" > {marker}\n"
        "echo '{\"rules\": []}' > \"$2/hover-css-rules.json\"\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)


def _run(tmp_path: Path, *, precreate: list[str]) -> tuple[int, Path, Path]:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    for name in precreate:
        (ref_dir / name).write_text("{}", encoding="utf-8")

    project_root = tmp_path / "project"
    marker = tmp_path / "bootstrap-called.txt"
    _write_stub_extractor(project_root, marker)

    body = _extract_bootstrap_block()
    script = (
        "set -uo pipefail\n"
        f'REGIONS="{ref_dir}/regions.json"\n'
        f'HOVER_CSS="{ref_dir}/hover-css-rules.json"\n'
        f'HOVER_CAND="{ref_dir}/hover-candidates.json"\n'
        f'HOVER_MANIFEST="{ref_dir}/states/hover/manifest.json"\n'
        f'PROJECT_ROOT="{project_root}"\n'
        f'REF_DIR="{ref_dir}"\n'
        'SESSION="test-session"\n'
        'ORIG_URL="https://example.test/"\n'
        + body
        + "\n"
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, marker, ref_dir


def test_bootstrap_runs_when_no_hover_artifact_exists(tmp_path: Path) -> None:
    code, marker, ref_dir = _run(tmp_path, precreate=[])
    assert code == 0
    assert marker.exists(), "extract-hover-css-rules.sh stub was never invoked"
    assert "url=https://example.test/" in marker.read_text(encoding="utf-8")
    assert (ref_dir / "hover-css-rules.json").exists()


def test_bootstrap_skipped_when_regions_json_present(tmp_path: Path) -> None:
    code, marker, _ref_dir = _run(tmp_path, precreate=["regions.json"])
    assert code == 0
    assert not marker.exists(), "must not re-derive hover signal when regions.json exists"


def test_bootstrap_skipped_when_hover_css_rules_present(tmp_path: Path) -> None:
    code, marker, _ref_dir = _run(tmp_path, precreate=["hover-css-rules.json"])
    assert code == 0
    assert not marker.exists()


def test_bootstrap_skipped_when_hover_candidates_present(tmp_path: Path) -> None:
    code, marker, _ref_dir = _run(tmp_path, precreate=["hover-candidates.json"])
    assert code == 0
    assert not marker.exists()
