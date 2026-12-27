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
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh"


def _write_stub_compare(
    project_root: Path, exit_code: int, *, consume_stdin: bool = False, verdict: str | None = None, say: str = "",
) -> None:
    verify_dir = project_root / "scripts" / "verify"
    verify_dir.mkdir(parents=True, exist_ok=True)
    stub = verify_dir / "video-transition-compare.sh"
    stub.write_text(
        '#!/usr/bin/env bash\n'
        + ('IFS= read -r _ || true\n' if consume_stdin else '')
        + (f'printf "Verdict: {verdict}\\n" > "$4/result.txt"\n' if verdict else '')
        + (f"echo '{say}'\n" if say else '')
        + f'echo "stub compare called: $*"\nexit {exit_code}\n',
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)


def _run(
    tmp_path: Path, *, compare_exit_code: int, target_ids: str = "", two_targets: bool = False, more_targets: int = 0,
    consume_stdin: bool = False, verdict: str | None = None, say: str = "",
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
            *({"name": f"more-{n}", "triggerType": "click-toggle", "selector": f".more-{n}"} for n in range(more_targets)),
        ]
    }
    (ref_dir / "regions.json").write_text(json.dumps(regions), encoding="utf-8")

    project_root = tmp_path / "project"
    _write_stub_compare(project_root, compare_exit_code, consume_stdin=consume_stdin, verdict=verdict, say=say)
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
    result_text = (ref_dir / "transitions" / "click-state-result.txt").read_text(encoding="utf-8")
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


def test_recorder_without_a_frame_rate_option_records_one_target_only(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=2, two_targets=True,
                        say="UNMEASURABLE: this agent-browser has no record --fps option; use 0.45.0 or newer")
    assert code == 2
    assert "2/2 UNMEASURABLE" in result
    assert result.count("not recorded: this agent-browser has no record --fps option") == 1


BEHIND = "recorder stop failed: the recording encoder fell behind this page on this computer (see record-stop.json)"


def test_recording_stops_after_two_targets_the_encoder_could_not_keep_up_with(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=2, more_targets=3, say=f"UNMEASURABLE: {BEHIND}")
    assert code == 2 and "4/4 UNMEASURABLE" in result
    assert result.count("stub compare called") == 2
    assert result.count("not recorded: the recording encoder fell behind on two targets in a row") == 2


def test_other_recording_problems_do_not_stop_the_remaining_targets(tmp_path: Path) -> None:
    _, result = _run(tmp_path, compare_exit_code=2, more_targets=3, say="UNMEASURABLE: recorder stop failed")
    assert result.count("stub compare called") == 4


def test_recording_stops_after_three_targets_with_missing_frames(tmp_path: Path) -> None:
    _, result = _run(tmp_path, compare_exit_code=2, more_targets=4,
                     say="UNMEASURABLE: the clip around the action has no usable source cadence, or frames are missing while it moves")
    assert result.count("stub compare called") == 3 and "5/5 UNMEASURABLE" in result
    assert result.count("not recorded: recordings of three targets in a row lacked frames") == 2


@pytest.mark.parametrize(("logs", "stopped"), [
    ("behind/behind behind/behind", True),
    ("behind/lost lost/behind", True),
    ("behind/behind behind/other", False),  # the retry got further
    ("behind/behind behind/none", False),  # not retried, so measured
    ("behind/behind other/other behind/behind", False),  # not in a row
])
def test_the_hover_recorder_stops_only_after_two_failed_retries_in_a_row(tmp_path: Path, logs: str, stopped: bool) -> None:
    source = (SCRIPT.parent / "hover-state-compare.sh").read_text(encoding="utf-8")
    start = source.index("    # The retry failed for the same reason")
    block = source[start:source.index("    # Calibration needs the full sequences", start)]
    say = {"behind": f"UNMEASURABLE: {BEHIND}", "other": "UNMEASURABLE: recorder stop failed",
           "lost": "UNMEASURABLE: the clip around the action has no usable source cadence, or frames are missing while it moves"}
    lines = ["set -euo pipefail", "ENCODER_BEHIND=0; RECORDER_LIMIT="]
    for index, pair in enumerate(logs.split()):
        first, again = pair.split("/")
        for name, text in ((f"t{index}", first), (f"r{index}", again)):
            (tmp_path / name).mkdir()
            (tmp_path / name / "capture.log").write_text(say.get(text, "") + "\n", encoding="utf-8")
        lines += [f"TARGET_DIR=t{index}; RETRY_DIR={'' if again == 'none' else f'r{index}'}", block]
    done = subprocess.run(["bash", "-c", "\n".join([*lines, 'echo "limit=$RECORDER_LIMIT"'])], cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    assert ("two targets in a row lacked frames" in done.stdout) is stopped


def test_noise_bound_roi_is_unmeasurable_by_noise_never_pass_or_divergence(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=2, verdict="NOISE-BOUND")
    assert code == 2
    assert "unmeasurable-by-noise" in result
    assert "never a pass" in result
    assert "divergence" not in result
    assert "clean" not in result
    assert "1/1 UNMEASURABLE" in result


def test_real_divergence_is_still_reported_as_divergence(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=1)
    assert code == 1
    assert "❌ tab-1 divergence" in result
    assert "tab-1 UNMEASURABLE" not in result
    assert "1/1 click target-run(s) diverged, 0/1 UNMEASURABLE" in result


def test_target_filter_reruns_only_requested_click(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=1, target_ids="tab-2", two_targets=True)
    assert code == 1
    assert "tab-1 (" not in result
    assert "❌ tab-2 divergence" in result
    assert "1/1 click target-run(s) diverged" in result


def test_child_consuming_stdin_does_not_skip_later_click_targets(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=0, two_targets=True, consume_stdin=True)
    assert code == 0
    assert "tab-1 clean" in result
    assert "tab-2 clean" in result
    assert "all 2 click target-run(s)" in result


def test_missing_requested_target_is_unmeasurable(tmp_path: Path) -> None:
    code, result = _run(tmp_path, compare_exit_code=0, target_ids="missing")
    assert code == 2
    assert "requested click target ids were not found: missing" in result


def test_missing_discovery_is_not_a_clean_skip(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    project_root = tmp_path / "project"
    _write_stub_compare(project_root, 0)
    proc = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "https://example.test",
            "https://example.test",
            "test-session",
            str(ref_dir),
        ],
        env={
            "PLUGIN_ROOT": str(project_root),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2
    result = (ref_dir / "transitions/click-state-result.txt").read_text()
    assert "UNMEASURABLE: click discovery produced no evidence" in result


def test_malformed_regions_is_not_a_clean_skip(tmp_path: Path) -> None:
    _run(tmp_path, compare_exit_code=0)
    ref_dir = tmp_path / "ref"
    (ref_dir / "regions.json").write_text("{broken")
    proc = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "https://example.test",
            "https://example.test",
            "test-session",
            str(ref_dir),
        ],
        env={
            "PLUGIN_ROOT": str(tmp_path / "project"),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2
    assert (
        "malformed click evidence" in (ref_dir / "transitions/click-state-result.txt").read_text()
    )


def test_valid_empty_discovery_remains_a_clean_skip(tmp_path: Path) -> None:
    _run(tmp_path, compare_exit_code=0)
    ref_dir = tmp_path / "ref"
    (ref_dir / "regions.json").write_text('{"regions": []}')
    proc = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "https://example.test",
            "https://example.test",
            "test-session",
            str(ref_dir),
        ],
        env={
            "PLUGIN_ROOT": str(tmp_path / "project"),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0
    assert "nothing to compare" in (ref_dir / "transitions/click-state-result.txt").read_text()


def test_declared_click_control_bypasses_discovery_sample_cap(tmp_path: Path) -> None:
    _run(tmp_path, compare_exit_code=0)
    ref_dir = tmp_path / "ref"
    (ref_dir / "regions.json").write_text('{"regions": []}')
    (ref_dir / "transition-spec.json").write_text(
        json.dumps(
            {
                "transitions": [
                    {"id": "custom-menu", "trigger": "click", "selector": ".custom-menu"}
                ]
            }
        )
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
        env={
            "PLUGIN_ROOT": str(tmp_path / "project"),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "MAX_CLICK_TARGETS": "0",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = (ref_dir / "transitions/click-state-result.txt").read_text()
    assert proc.returncode == 0
    assert "custom-menu clean" in result
    assert "all 1 click target-run(s)" in result


def test_declared_click_without_selector_is_unmeasurable(tmp_path: Path) -> None:
    _run(tmp_path, compare_exit_code=0)
    ref_dir = tmp_path / "ref"
    (ref_dir / "regions.json").write_text('{"regions": []}')
    (ref_dir / "transition-spec.json").write_text(
        json.dumps({"transitions": [{"id": "custom-menu", "trigger": "click"}]})
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
        env={
            "PLUGIN_ROOT": str(tmp_path / "project"),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2
    assert "declared click target has no selector" in (
        ref_dir / "transitions/click-state-result.txt"
    ).read_text()


def test_incomplete_click_manifest_cannot_be_a_clean_skip(tmp_path: Path) -> None:
    _run(tmp_path, compare_exit_code=0)
    ref_dir = tmp_path / "ref"
    (ref_dir / "regions.json").unlink()
    manifest = ref_dir / "states/click/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"status":"incomplete","entries":[]}')
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
        env={
            "PLUGIN_ROOT": str(tmp_path / "project"),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2
    assert "click discovery manifest is incomplete" in (
        ref_dir / "transitions/click-state-result.txt"
    ).read_text()


def test_incomplete_discovery_still_measures_declared_click_without_passing(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    (ref_dir / "transition-spec.json").write_text(
        json.dumps({"transitions": [{"id": "menu", "trigger": "click", "selector": ".menu"}]})
    )
    partial = ref_dir / "states/click/manifest.json"
    partial.parent.mkdir(parents=True)
    partial.write_text('{"status":"incomplete","entries":[]}')
    project_root = tmp_path / "project"
    _write_stub_compare(project_root, 0)
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
        env={
            "PLUGIN_ROOT": str(project_root),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = (ref_dir / "transitions/click-state-result.txt").read_text()
    assert proc.returncode == 2
    assert "click discovery manifest is incomplete" in result
    assert "menu clean" in result
    assert "discovery incomplete=1" in result
    assert "all 1 click target-run(s)" not in result


def test_failed_discovery_without_manifest_still_measures_declared_click(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    (ref_dir / "transition-spec.json").write_text(
        json.dumps({"transitions": [{"id": "menu", "trigger": "click", "selector": ".menu"}]})
    )
    project_root = tmp_path / "project"
    _write_stub_compare(project_root, 0)
    extractor = project_root / "scripts/extract/capture-click.sh"
    extractor.parent.mkdir(parents=True)
    extractor.write_text("#!/usr/bin/env bash\nexit 1\n")
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
        env={
            "PLUGIN_ROOT": str(project_root),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = (ref_dir / "transitions/click-state-result.txt").read_text()
    assert proc.returncode == 2
    assert "click discovery failed (exit 1)" in result
    assert "click discovery produced no evidence" in result
    assert "menu clean" in result
    assert "discovery incomplete=1" in result


def test_declared_only_click_runs_without_failed_broad_discovery(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref"
    ref_dir.mkdir()
    (ref_dir / "transition-spec.json").write_text(
        json.dumps({"transitions": [{"id": "project", "trigger": "click", "selector": ".project"}]})
    )
    partial = ref_dir / "states/click/manifest.json"
    partial.parent.mkdir(parents=True)
    partial.write_text('{"status":"incomplete","entries":[]}')
    project_root = tmp_path / "project"
    _write_stub_compare(project_root, 1)
    extractor = project_root / "scripts/extract/capture-click.sh"
    extractor.parent.mkdir(parents=True)
    extractor.write_text('#!/usr/bin/env bash\necho "unexpected discovery" >&2\nexit 2\n')
    proc = subprocess.run(
        ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
        env={
            "PLUGIN_ROOT": str(project_root),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "MAX_CLICK_TARGETS": "0",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    result = (ref_dir / "transitions/click-state-result.txt").read_text()
    assert proc.returncode == 1
    assert "discovery: skipped (declared click targets only)" in result
    assert "project divergence" in result
    assert "unexpected discovery" not in result
    assert partial.read_text() == '{"status":"incomplete","entries":[]}'


def test_discovery_budget_preserves_declared_targets_and_filtered_reruns(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    _write_stub_compare(project_root, 0)
    extractor = project_root / "scripts/extract/capture-click.sh"
    extractor.parent.mkdir(parents=True)
    extractor.write_text(
        '#!/usr/bin/env bash\n'
        'echo "$UI_CLONE_CLICK_DISCOVERY_MUTATIONS" > "$3/budget.txt"\n'
        'mkdir -p "$3/states/click"\n'
        'printf \'{"status":"complete","sampling":{"stoppedEarly":true,'
        '"observedMutations":1,"remainingCandidates":1},"entries":['
        '{"id":"a","selector":"#a","changedCount":1},'
        '{"id":"b","selector":"#b","changedCount":1}]}\' '
        '> "$3/states/click/manifest.json"\n'
    )
    for target_ids, expected_budget, expected_names in (
        ("", "1", ("declared-a", "declared-b", "a")),
        ("b", "0", ("b",)),
    ):
        ref_dir = tmp_path / ("all" if not target_ids else "filtered")
        ref_dir.mkdir()
        (ref_dir / "transition-spec.json").write_text(json.dumps({"transitions": [
            {"id": "declared-a", "trigger": "click", "selector": "#declared-a"},
            {"id": "declared-b", "trigger": "click", "selector": "#declared-b"},
        ]}))
        proc = subprocess.run(
            ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
            env={
                "PLUGIN_ROOT": str(project_root),
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "MAX_CLICK_TARGETS": "1", "CLICK_TARGET_IDS": target_ids,
            },
            capture_output=True, text=True, timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        assert (ref_dir / "budget.txt").read_text().strip() == expected_budget
        result = (ref_dir / "transitions/click-state-result.txt").read_text()
        for name in expected_names:
            assert f"{name} clean" in result
        assert result.count(" clean") == len(expected_names)
        assert "discovery: sampled after 1 same-page mutations" in result


def test_sampled_click_manifest_refreshes_on_same_directory_rerun(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    _write_stub_compare(project_root, 0)
    extractor = project_root / "scripts/extract/capture-click.sh"
    extractor.parent.mkdir(parents=True)
    extractor.write_text(
        '#!/usr/bin/env bash\n'
        'echo "$UI_CLONE_CLICK_DISCOVERY_MUTATIONS" > "$3/budget.txt"\n'
        'mkdir -p "$3/states/click"\n'
        'if [ "$UI_CLONE_CLICK_DISCOVERY_MUTATIONS" = "1" ]; then\n'
        '  printf \'{"status":"complete","sampling":{"stoppedEarly":true,'
        '"observedMutations":1,"remainingCandidates":1},"entries":['
        '{"id":"a","selector":"#a","changedCount":1}]}\' '
        '> "$3/states/click/manifest.json"\n'
        'else\n'
        '  printf \'{"status":"complete","sampling":{"stoppedEarly":false},'
        '"entries":[{"id":"a","selector":"#a","changedCount":1},'
        '{"id":"b","selector":"#b","changedCount":1}]}\' '
        '> "$3/states/click/manifest.json"\n'
        'fi\n'
    )
    cases = (
        ("filtered", "1", "b", "0", True, "b"),
        ("larger-cap", "2", "", "2", True, "b"),
        ("already-known", "5", "a", "1", False, "a"),
        ("declared", "5", "declared", "1", False, "declared"),
    )
    for label, rerun_max, rerun_ids, expected_budget, expect_refresh, expected_id in cases:
        ref_dir = tmp_path / label
        ref_dir.mkdir()
        if label == "declared":
            (ref_dir / "transition-spec.json").write_text(json.dumps({"transitions": [
                {"id": "declared", "trigger": "click", "selector": "#declared"},
            ]}))

        def invoke(max_targets: str, target_ids: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["bash", str(SCRIPT), "https://example.test", "https://example.test", "session", str(ref_dir)],
                env={
                    "PLUGIN_ROOT": str(project_root),
                    "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                    "MAX_CLICK_TARGETS": max_targets, "CLICK_TARGET_IDS": target_ids,
                },
                capture_output=True, text=True, timeout=30,
            )

        first = invoke("1", "")
        assert first.returncode == 0, first.stderr
        assert (ref_dir / "budget.txt").read_text().strip() == "1"
        second = invoke(rerun_max, rerun_ids)
        assert second.returncode == 0, second.stderr
        assert (ref_dir / "budget.txt").read_text().strip() == expected_budget, label
        result = (ref_dir / "transitions/click-state-result.txt").read_text()
        assert f"{expected_id} clean" in result
        archive_root = ref_dir / "states/click-attempts"
        if expect_refresh:
            archives = list(archive_root.iterdir())
            assert len(archives) == 1
            old = json.loads((archives[0] / "manifest.json").read_text())
            assert old["sampling"]["stoppedEarly"] is True
            assert [entry["id"] for entry in old["entries"]] == ["a"]
        else:
            assert not archive_root.exists()


def test_failed_discovery_with_partial_manifest_is_unmeasurable(tmp_path: Path) -> None:
    _run(tmp_path, compare_exit_code=0)
    ref_dir = tmp_path / "ref"
    (ref_dir / "regions.json").unlink()
    extract_dir = tmp_path / "project/scripts/extract"
    extract_dir.mkdir(parents=True)
    (extract_dir / "capture-click.sh").write_text(
        '#!/usr/bin/env bash\nmkdir -p "$3/states/click"\n'
        'printf \'{"entries": []}\' > "$3/states/click/manifest.json"\nexit 1\n'
    )
    proc = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "https://example.test",
            "https://example.test",
            "test-session",
            str(ref_dir),
        ],
        env={
            "PLUGIN_ROOT": str(tmp_path / "project"),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2
    assert (
        "click discovery failed (exit 1)"
        in (ref_dir / "transitions/click-state-result.txt").read_text()
    )
    assert (ref_dir / "transitions/click-state/click-discovery.log").exists()
