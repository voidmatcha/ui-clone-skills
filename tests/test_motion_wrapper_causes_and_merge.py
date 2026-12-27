"""Regression: motion wrapper results keep scoped-rerun rows and name the real UNMEASURABLE cause.

Found on oumahi.art run 4: a mobile-only click rerun overwrote ``click-state-result.txt`` so the desktop
cover row left the completion tier, ``coverageText`` called all-UNMEASURABLE families ``fail``, a splash that
could not certify strict temporal SSIM was reported as a setup/window error, and a click capture said
"hover target ROI". Stub recorders only; no live run.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ui_clone.fast import motion_receipts

ROOT = Path(__file__).resolve().parents[1]
CLICK = ROOT / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh"
VIDEO = ROOT / "skills" / "visual-debug" / "scripts" / "video-motion-compare.sh"
COMPARE = ROOT / "scripts" / "verify" / "video-transition-compare.sh"


def _stub(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _click_project(tmp_path: Path, compare_body: str) -> Path:
    """A plugin root holding only a stub recorder; the merge module comes from the script's own checkout."""
    project = tmp_path / "project"
    _stub(project / "scripts" / "verify" / "video-transition-compare.sh", compare_body)
    return project


def _ref_with_declared_clicks(tmp_path: Path) -> Path:
    ref = tmp_path / "ref"
    ref.mkdir(parents=True, exist_ok=True)
    (ref / "transition-spec.json").write_text(json.dumps({"transitions": [
        {"id": "cover-enter", "trigger": "click", "selector": "#coverScreen"},
        {"id": "mobile-burger", "trigger": "click", "selector": "#mobileBurgerBtn"},
    ]}), encoding="utf-8")
    return ref


def _run_click(project: Path, ref: Path, **env: str) -> tuple[int, str]:
    # A diverging click asks a real browser about the network, and that session could outlive the test.
    _stub(project / "bin" / "agent-browser", "exit 1\n")
    full = {"PLUGIN_ROOT": str(project), "PATH": f"{project / 'bin'}:{os.environ['PATH']}", "MAX_CLICK_TARGETS": "0", **env}
    proc = subprocess.run(["bash", str(CLICK), "https://r.test/", "http://i.test/", "s", str(ref)],
                          capture_output=True, text=True, timeout=60, env=full)
    return proc.returncode, (ref / "transitions" / "click-state-result.txt").read_text(encoding="utf-8")


NO_CHANGE = ('mkdir -p "$4"\n'
             'printf "\\033[0;31mUNMEASURABLE: reference selector interaction produced no visible target-local change\\033[0m\\n"\n'
             'exit 2\n')


def test_scoped_mobile_rerun_keeps_the_desktop_row(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    first = _click_project(tmp_path, NO_CHANGE)
    code, full = _run_click(first, ref)
    assert code == 2 and "cover-enter UNMEASURABLE [single]" in full and "mobile-burger UNMEASURABLE [single]" in full
    code, result = _run_click(first, ref, CLICK_TARGET_IDS="mobile-burger", VIEWPORTS="390x844")
    assert code == 2
    assert "mobile-burger UNMEASURABLE [390x844]" in result
    assert "cover-enter UNMEASURABLE [single]" in result, "the earlier desktop row must survive a mobile-only rerun"
    assert "mobile-burger UNMEASURABLE [single]" in result
    assert "# merged: 2 row(s) retained" in result
    assert result.rstrip().endswith("0/3 click target-run(s) diverged, 3/3 UNMEASURABLE; discovery incomplete=0")
    coverage = motion_receipts.motion_coverage(ref)["families"]["click"]
    assert coverage["status"] == "unmeasurable"
    assert {p for p in motion_receipts.motion_coverage(ref)["unresolved"]} == {
        "motion click cover-enter: UNMEASURABLE", "motion click mobile-burger: UNMEASURABLE"}


def test_rerun_replaces_only_the_same_target_and_viewport(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    _run_click(_click_project(tmp_path, NO_CHANGE), ref)
    clean = _click_project(tmp_path / "clean", 'mkdir -p "$4"\nexit 0\n')
    code, result = _run_click(clean, ref, CLICK_TARGET_IDS="mobile-burger")
    assert code == 2, "the retained cover-enter row is still UNMEASURABLE"
    assert "✅ mobile-burger clean [single]" in result and "mobile-burger UNMEASURABLE" not in result
    assert "cover-enter UNMEASURABLE [single]" in result
    assert "1/2 UNMEASURABLE" in result.rstrip().splitlines()[-1]


def test_retained_divergence_still_fails_the_exit_code(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    _run_click(_click_project(tmp_path, 'mkdir -p "$4"\nexit 1\n'), ref)
    code, result = _run_click(_click_project(tmp_path / "clean", 'mkdir -p "$4"\nexit 0\n'), ref,
                              CLICK_TARGET_IDS="mobile-burger")
    assert code == 1 and "❌ cover-enter divergence [single]" in result


def test_unscoped_run_replaces_the_file(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    _run_click(_click_project(tmp_path, NO_CHANGE), ref, VIEWPORTS="390x844")
    code, result = _run_click(_click_project(tmp_path / "clean", 'mkdir -p "$4"\nexit 0\n'), ref)
    assert code == 0 and "[390x844]" not in result and "merged:" not in result
    assert result.rstrip().endswith("all 2 click target-run(s) within SSIM threshold")


def test_interrupted_scoped_rerun_inherits_no_closing_verdict(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    project = _click_project(tmp_path, 'mkdir -p "$4"\nexit 0\n')
    _run_click(project, ref)
    (ref / "transition-spec.json").write_text("not json", encoding="utf-8")
    code, result = _run_click(project, ref, CLICK_TARGET_IDS="mobile-burger")
    assert code == 2 and "all 2 click target-run(s)" not in result and "merged:" not in result


def test_compare_cause_replaces_the_generic_click_message(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    _, result = _run_click(_click_project(tmp_path, NO_CHANGE), ref)
    row = next(line for line in result.splitlines() if line.startswith("⚠️ mobile-burger UNMEASURABLE"))
    assert "reference selector interaction produced no visible target-local change (exit 2); never a pass" in row
    assert "ROI/setup capture failed" not in row
    _, fallback = _run_click(_click_project(tmp_path / "silent", 'mkdir -p "$4"\nexit 2\n'), _ref_with_declared_clicks(tmp_path / "x"))
    assert "ROI/setup capture failed before any comparison (exit 2)" in fallback


def test_row_older_than_the_implementation_is_stale_even_inside_a_fresh_file(tmp_path: Path) -> None:
    ref = _ref_with_declared_clicks(tmp_path)
    project = _click_project(tmp_path, NO_CHANGE)
    _run_click(project, ref)
    result = ref / "transitions" / "click-state-result.txt"
    old = (datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stamps = [line for line in result.read_text(encoding="utf-8").splitlines() if line.startswith("# row generated:")]
    assert len(stamps) == 2
    text = result.read_text(encoding="utf-8").replace(stamps[0], f"# row generated: {old}", 1)
    result.write_text(text, encoding="utf-8")  # the file itself is brand new; one row is two days old
    families = motion_receipts.motion_coverage(ref, not_before=time.time() - 3600)
    assert "motion click cover-enter: result row is older than the implementation it covers" in families["unresolved"]
    assert "motion click mobile-burger: UNMEASURABLE" in families["unresolved"]
    assert "motion click cover-enter: UNMEASURABLE" not in families["unresolved"]
    assert families["families"]["click"]["status"] == "unmeasurable"
    only_old = motion_receipts.motion_coverage(ref, not_before=time.time() + 3600)["families"]["click"]
    assert only_old["status"] == "stale"  # every row is older than the implementation: nothing current is claimed


def test_legacy_rows_take_the_prior_file_time_when_retained() -> None:
    prior = ("# click-state-compare\n# generated: 2026-01-02T03:04:05Z\n\n## Cover (click) [single] — id: cover\n"
             "selector: #c\n\n⚠️ cover UNMEASURABLE [single] — label: Cover; x\n\n\n❌ 0/1 click target-run(s) diverged, 1/1 UNMEASURABLE; discovery incomplete=0\n")
    current = ("# click-state-compare\n# generated: 2026-02-01T00:00:00Z\n# target ids: m\n\n## M (click) [390x844] — id: m\n"
               "selector: #m\n# row generated: 2026-02-01T00:00:01Z\n\n✅ m clean [390x844] — label: M\n\n\n"
               "✅ all 1 click target-run(s) within SSIM threshold\n")
    merged = motion_receipts.merge_click_result(prior, current)
    assert merged is not None
    text, counts = merged
    assert counts == {"retained": 1, "total": 2, "fail": 0, "unmeasurable": 1}
    assert "## Cover (click) [single] — id: cover\n# row generated: 2026-01-02T03:04:05Z\nselector: #c" in text
    assert text.rstrip().endswith("❌ 0/2 click target-run(s) diverged, 1/2 UNMEASURABLE; discovery incomplete=0")
    assert motion_receipts.merge_click_result(prior, "# click-state-compare\n## M (click) [x] — id: m\n") is None


def test_unmeasurable_only_families_are_named_unmeasurable(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    (ref / "transitions").mkdir(parents=True)
    (ref / "transitions" / "hover-state-result.txt").write_text(
        "⚠️ cover-hover unmeasurable-after-retry [single] — status 2\n⚠️ 1/1 hover target-run(s) unmeasurable\n", encoding="utf-8")
    (ref / "transitions" / "click-state-result.txt").write_text(
        "## B (click) [390x844] — id: b\n⚠️ b UNMEASURABLE [390x844] — label: B; x\n\n"
        "❌ 0/1 click target-run(s) diverged, 1/1 UNMEASURABLE; discovery incomplete=0\n", encoding="utf-8")
    coverage = motion_receipts.motion_coverage(ref)
    assert coverage["text"] == "Fast QA plus motion checks (click unmeasurable, hover unmeasurable)"
    # a measured divergence, a declared selector without a verdict, or a missing target id is still a failure
    (ref / "transitions" / "hover-state-result.txt").write_text(
        "⚠️ a unmeasurable-after-retry [single] — status 2\n❌ b divergence-after-retry [single] — x\n"
        "❌ 1/2 hover target-run(s) diverged\n", encoding="utf-8")
    (ref / "transitions" / "click-state-result.txt").write_text(
        "⚠️ requested click target ids were not found: zz\n❌ 0/0 click target-run(s) diverged, 0/0 UNMEASURABLE; discovery incomplete=0\n",
        encoding="utf-8")
    assert motion_receipts.motion_coverage(ref)["text"] == "Fast QA plus motion checks (click fail, hover fail)"


# --- video-motion-compare cause ------------------------------------------------------


def _run_video(tmp_path: Path, compare_body: str) -> str:
    ref = tmp_path / "ref" / "demo"
    (ref / "transitions").mkdir(parents=True)
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True},
                                                 "intersectionObservers": [], "waapi": []}), encoding="utf-8")
    stub = _stub(tmp_path / "compare.sh", compare_body)
    env = dict(os.environ, UI_CLONE_VMC_COMPARE_SCRIPT=str(stub))
    subprocess.run(["bash", str(VIDEO), "https://r.test", "http://i.test", "s", str(ref)],
                   capture_output=True, text=True, timeout=60, env=env)
    return (ref / "transitions" / "video-motion-result.txt").read_text(encoding="utf-8")


def test_splash_names_the_strict_temporal_ssim_cause(tmp_path: Path) -> None:
    result = _run_video(tmp_path, 'printf "\\033[0;33mUNMEASURABLE\\033[0m — splash structure resembles the reference, '
                                  'but strict temporal SSIM failed\\n"\nexit 2\n')
    assert ("❌ Splash / intro UNMEASURABLE (splash structure resembles the reference, but strict temporal SSIM failed; "
            "exit 2) — this is never a pass") in result
    assert "setup/extraction/window error" not in result and "must be re-run" not in result


@pytest.mark.parametrize(("intro_ms", "pinned", "scroll_wait"), [
    (None, None, "8"), (4227, None, "8"), (11200, None, "12"), (11200, "2", "2"),
])
def test_scroll_positions_start_after_the_intro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, intro_ms: int | None, pinned: str | None, scroll_wait: str,
) -> None:
    ref = tmp_path / "ref" / "demo"
    ref.mkdir(parents=True)
    (ref / "recon.json").write_text(json.dumps({"introSettleMs": intro_ms}), encoding="utf-8")
    (ref / "motion.json").write_text(json.dumps({"loadLifecycle": {"hasTransientOverlay": True}, "scrollTrigger": [{}],
                                                 "intersectionObservers": [], "waapi": []}), encoding="utf-8")
    passed = _stub(tmp_path / "trajectory.sh", "exit 0\n")
    stub = _stub(tmp_path / "compare.sh", f'echo "$5=$PRE_ACTION_WAIT" >> "{tmp_path}/waits"\necho "Pass: 1"\n')
    monkeypatch.delenv("PRE_ACTION_WAIT", raising=False)
    monkeypatch.delenv("UI_CLONE_INTRO_SETTLE_MS", raising=False)
    if pinned:
        monkeypatch.setenv("PRE_ACTION_WAIT", pinned)
    env = dict(os.environ, UI_CLONE_VMC_COMPARE_SCRIPT=str(stub), UI_CLONE_VMC_TRAJECTORY_SCRIPT=str(passed))
    subprocess.run(["bash", str(VIDEO), "https://r.test", "http://i.test", "s", str(ref)],
                   capture_output=True, text=True, timeout=60, env=env)
    assert (tmp_path / "waits").read_text().split() == [f"splash={pinned or ''}", f"scroll={scroll_wait}"]


def test_splash_colon_cause_and_generic_fallback(tmp_path: Path) -> None:
    result = _run_video(tmp_path / "a", 'echo "UNMEASURABLE: ref recorder start failed" >&2\nexit 2\n')
    assert "UNMEASURABLE (ref recorder start failed; exit 2)" in result
    result = _run_video(tmp_path / "b", "exit 2\n")
    assert "UNMEASURABLE (setup/extraction/window error, exit 2) — the recording must be re-run; this is never a pass" in result
    # the status parser still reads the row
    assert motion_receipts.VIDEO_RESULT_RE.search(result)


# --- compare wording -----------------------------------------------------------------


def test_compare_names_the_click_action_and_the_measured_selector() -> None:
    body = COMPARE.read_text(encoding="utf-8")
    assert 'click:*) TARGET_ROI_SELECTOR="${ACTION#click:}"; TARGET_ACTION_KIND="click" ;;' in body
    for side in ("reference", "implementation"):
        assert f"UNMEASURABLE: {side} ${{TARGET_ACTION_KIND}} target ROI capture failed" in body
    assert "hover target ROI capture failed" not in body
    assert "reference hover target match index" not in body and "reference hover target scroll state" not in body
    assert 'echo "  Measured over: $TARGET_MEASURE_SELECTOR (VIDEO_COMPARE_AFFECTED_SELECTOR)"' in body
    assert "widening the measured element cannot help" in body
