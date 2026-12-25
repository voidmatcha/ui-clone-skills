import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

VIDEO_COMPARE = (
    Path(__file__).resolve().parents[1] / "scripts" / "verify" / "video-transition-compare.sh"
)


def test_click_actions_use_target_roi_and_restore_it_before_dispatch() -> None:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    action_case = script.split('TARGET_ROI_SELECTOR=""', 1)[1].split("esac", 1)[0]
    click_branch = script.split('elif [[ "$action" == click:* ]]', 1)[1].split(
        'elif [[ "$action" == hover:* ]]', 1
    )[0]

    assert 'click:*) TARGET_ROI_SELECTOR="${ACTION#click:}"' in action_case
    assert (
        'restore_visible_target_rect "$session" "$selector" "$TARGET_MEASURE_SELECTOR" "$target_rect"'
        in click_branch
    )
    assert 'capture_action_onset "$session" "$action_onset_file"' in click_branch
    assert click_branch.index("restore_visible_target_rect") < click_branch.index("mouse down left")
    assert click_branch.index("capture_action_onset") < click_branch.index("mouse down left")


def test_click_actions_press_real_pointer_when_center_hits_target() -> None:
    # Pointer-gesture handlers (Framer/motion onTap) ignore a synthetic
    # el.click(); the recorder must press the real pointer when it can.
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    click_branch = script.split('elif [[ "$action" == click:* ]]', 1)[1].split(
        'elif [[ "$action" == hover:* ]]', 1
    )[0]

    assert 'target_center_from_rect "$target_rect" "$VIEW_W" "$VIEW_H"' in click_branch
    assert "document.elementFromPoint(pointX, pointY)" in click_branch
    assert "el.click()" not in click_branch
    assert "window.__uiCloneVideoClickTarget === el" in click_branch
    assert "sameTarget && el.isConnected" in click_branch
    assert "for click_phase in before-move after-move" in click_branch
    assert 'value.get("pointerHit") is True' in click_branch
    assert 'value.update(clicked=True, dispatch="pointer")' in click_branch
    move = click_branch.index('mouse move "$click_x" "$click_y"')
    down = click_branch.index("mouse down left")
    up = click_branch.index("mouse up left")
    recheck = click_branch.index("const sameTarget")
    assert click_branch.index("capture_action_onset") < move < recheck < down < up
    assert "UNMEASURABLE: pointer click dispatch failed" in click_branch


@pytest.mark.parametrize("blocked", ["initial", "after-move", "none"])
def test_click_shell_only_presses_after_both_hit_tests(tmp_path: Path, blocked: str) -> None:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    function = "perform_action() {" + script.split("perform_action() {", 1)[1].split(
        "\n}\n\nparse_record_timing_eval()", 1
    )[0] + "\n}\n"
    rect = tmp_path / "rect.json"
    rect.write_text('{"matchIndex": 0}')
    receipt = tmp_path / "receipt.json"
    calls = tmp_path / "calls.txt"
    harness = tmp_path / "click.sh"
    harness.write_text(
        "set -euo pipefail\n"
        'TARGET_MEASURE_SELECTOR=""; VIEW_W=1440; VIEW_H=900; PRE_ACTION_WAIT=0; RECORD_DURATION=0\n'
        'restore_visible_target_rect() { return 0; }\n'
        'capture_action_onset() { return 0; }\n'
        'target_center_from_rect() { printf "10\\t20\\n"; }\n'
        'agent-browser() {\n'
        '  shift 2; printf "%s\\n" "$1 ${2:-}" >> "$CALLS"\n'
        '  if [ "$1" = eval ]; then\n'
        '    local hit=true\n'
        '    if [ "$BLOCKED" = initial ] || { [ "$BLOCKED" = after-move ] && [[ "$2" == *"const sameTarget = \'after-move\'"* ]]; }; then hit=false; fi\n'
        '    printf \'{"found":true,"clicked":false,"pointerHit":%s,"selector":"#btn","matchIndex":0,"matchCount":1}\\n\' "$hit"\n'
        '  fi\n'
        '}\n'
        + function + 'perform_action test "click:#btn" "$1" "$2"\n'
    )
    result = subprocess.run(
        ["bash", str(harness), str(rect), str(receipt)], capture_output=True, text=True,
        env={**os.environ, "BLOCKED": blocked, "CALLS": str(calls)}, check=False, timeout=10,
    )
    recorded = calls.read_text()
    value = json.loads(receipt.read_text())
    if blocked == "none":
        assert result.returncode == 0, result.stdout + result.stderr
        assert "mouse down" in recorded and "mouse up" in recorded
        assert value["clicked"] is True and value["dispatch"] == "pointer"
    else:
        assert result.returncode == 2, result.stdout + result.stderr
        assert "UNMEASURABLE" in result.stdout
        assert "mouse down" not in recorded and "mouse up" not in recorded
        assert value["clicked"] is False
        assert ("mouse move" in recorded) == (blocked == "after-move")


def test_selector_scroll_settle_waits_for_lenis_to_stop() -> None:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")

    assert script.count("stableScrollSamples") >= 2
    assert "Math.abs(window.scrollY - lastScrollY) < 0.5" in script
    assert "performance.now() - settleStartedAt < 3000" in script


def test_selector_tail_trim_does_not_duplicate_final_fps_resampling() -> None:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    trim_block = script.split("_selector_working_video()", 1)[1].split(
        "build_target_roi_delta_frames()", 1
    )[0]

    assert '-vf "fps=$FPS"' not in trim_block
    assert 'local filter="fps=$FPS"' in script


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="ffmpeg and ffprobe are required for the recorded-window fixture",
)
def test_hover_exit_working_video_keeps_exit_and_rejects_truncation(tmp_path: Path) -> None:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    function = (
        "_selector_working_video() {"
        + script.split("_selector_working_video() {", 1)[1].split(
            "\n}\n\nbuild_target_roi_delta_frames()", 1
        )[0]
        + "\n}\n"
    )
    window_config = (
        'RECORD_DURATION="${RECORD_DURATION:-5}"'
        + script.split('RECORD_DURATION="${RECORD_DURATION:-5}"', 1)[1].split("SSIM_THRESHOLD=", 1)[
            0
        ]
    )
    harness = tmp_path / "working-video.sh"
    harness.write_text(
        "set -euo pipefail\n"
        'RED=""; NC=""; TARGET_ROI_SELECTOR=".card"\n'
        "RECORD_DURATION=1; VIDEO_COMPARE_ACTION_BASELINE_SECONDS=0.25; FPS=20\n"
        'UI_CLONE_VMC_SKIP_RECORD=0; OUT_DIR="$1"; ACTION="$2"\n'
        + window_config
        + '_raw_video_path() { printf "%s\\n" "$OUT_DIR/ref-video/raw.mp4"; }\n'
        "_recorded_duration() { ffprobe -v error -show_entries format=duration "
        '-of default=noprint_wrappers=1:nokey=1 "$1"; }\n'
        "write_video_source_metadata() { return 0; }\n"
        'guard_materialization() { shift 3; "$@"; }\n'
        + function
        + "_selector_working_video ref\n",
        encoding="utf-8",
    )

    full = tmp_path / "full"
    (full / "ref-video").mkdir(parents=True)
    (full / "ref-video" / "action-onset-seconds.txt").write_text("0.5\n")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=32x32:r=20:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=32x32:r=20:d=1.5",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(full / "ref-video" / "raw.mp4"),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )

    def run_window(out: Path, action: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(harness), str(out), action],
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    exit_run = run_window(full, "hover-and-out:.card")
    assert exit_run.returncode == 0, exit_run.stdout + exit_run.stderr
    receipt = json.loads((full / "ref-video" / "working-video.json").read_text())
    assert receipt["recordDurationSeconds"] == 2
    assert receipt["workingDurationSeconds"] >= 1.75
    assert receipt["workingCodec"] == "ffv1"
    assert receipt["workingLossless"] is True
    # Compare every decoded pixel with the same window of the retained source.
    def decoded(path: Path, start: str = "0") -> bytes:
        return subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", start, "-i", str(path),
             "-t", "2", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            check=True, capture_output=True, timeout=30,
        ).stdout

    assert decoded(full / "ref-video" / "working.mkv") == decoded(
        full / "ref-video" / "raw.mp4", str(receipt["trimStartSeconds"])
    )
    late_pixel = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            "1.8",
            "-i",
            str(full / "ref-video" / "working.mkv"),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout[:3]
    assert late_pixel[2] > late_pixel[0]  # The blue exit interval survived.

    short = tmp_path / "short"
    (short / "ref-video").mkdir(parents=True)
    (short / "ref-video" / "action-onset-seconds.txt").write_text("0.5\n")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=32x32:r=20:d=1.3",
            "-c:v",
            "libx264",
            str(short / "ref-video" / "raw.mp4"),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    entry_run = run_window(short, "hover:.card")
    assert entry_run.returncode == 0, entry_run.stdout + entry_run.stderr
    exit_truncated = run_window(short, "hover-and-out:.card")
    assert exit_truncated.returncode == 2
    assert "ended before the hover exit window" in exit_truncated.stdout
