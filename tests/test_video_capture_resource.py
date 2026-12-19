"""Resource-stop and inner splash retry evidence contracts."""

import importlib.util
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/video-transition-compare.sh"


def _guard(
    tmp_path: Path,
    mode: str,
    source: Path,
    free: list[int],
    *command: str,
    pixel_format: str = "yuv420p",
) -> subprocess.CompletedProcess[str]:
    body = (
        SCRIPT.read_text()
        .split("guard_materialization() {", 1)[1]
        .split("<<'PY'\n", 1)[1]
        .split("\nPY\n", 1)[0]
    )
    mock = (
        "import shutil\nfrom types import SimpleNamespace\n"
        f"free = iter({free!r})\nlast = {free[-1]}\n"
        "shutil.disk_usage = lambda _: SimpleNamespace(free=next(free, last))\n"
    )
    if mode == "video":
        mock += (
            "import subprocess\n"
            'subprocess.check_output = lambda _: b\'{"streams":[{"width":1440,"height":900,"pix_fmt":"yuv420p"}],"format":{"duration":"5"}}\'\n'
        )
        mock = mock.replace('"pix_fmt":"yuv420p"', f'"pix_fmt":"{pixel_format}"')
    return subprocess.run(
        [
            sys.executable,
            "-c",
            mock + body,
            str(tmp_path),
            "ref-extraction" if mode == "video" else "ref-delta-frames",
            mode,
            str(source),
            "60",
            "1024",
            *command,
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_normalization_requires_projected_bytes_plus_reserve(tmp_path: Path) -> None:
    frames = tmp_path / "frames"
    frames.mkdir()
    for index in range(3):
        Image.new("RGB", (1440, 900)).save(frames / f"f-{index:06d}.png")
    raw = tmp_path / "ref-video" / "raw.webm"
    raw.parent.mkdir()
    raw.write_bytes(b"preserve raw evidence")
    largest_png = max(path.stat().st_size for path in frames.glob("*.png"))
    projected = 3 * (largest_png * 4 + 65536)
    result = _guard(tmp_path, "frames", frames, [projected + 1023])
    assert result.returncode == 2
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["projectedAdditionalBytes"] == projected
    assert receipt["requiredFreeBytes"] == projected + 1024
    assert receipt["phase"] == "ref-delta-frames"
    assert receipt["recordingStarted"] is True
    assert raw.read_bytes() == b"preserve raw evidence"


def test_family_projection_counts_all_new_sides(tmp_path: Path) -> None:
    sources = []
    for side in ("ref", "impl", "refcal"):
        directory = tmp_path / side
        directory.mkdir()
        Image.new("RGB", (40, 32)).save(directory / "f-000001.png")
        sources.append(directory)
    largest_png = max(next(directory.glob("*.png")).stat().st_size for directory in sources)
    projected = 4 * (largest_png * 4 + 65536)
    result = _guard(
        tmp_path, "family", sources[0], [projected + 1023], *(str(path) for path in sources[1:])
    )
    assert result.returncode == 2
    assert (
        json.loads((tmp_path / "resource-status.json").read_text())["projectedAdditionalBytes"]
        == projected
    )


def test_family_projection_bounds_each_frame_by_its_own_size(tmp_path: Path) -> None:
    # One noisy outlier among many small deltas must not price every frame at the
    # outlier's size (a hover run projected 6.3 GB for ~0.6 GB of real output).
    frames = tmp_path / "ref"
    frames.mkdir()
    Image.frombytes("RGB", (120, 120), os.urandom(120 * 120 * 3)).save(frames / "f-000001.png")
    for index in range(2, 41):
        Image.new("RGB", (120, 120)).save(frames / f"f-{index:06d}.png")
    sizes = [path.stat().st_size for path in frames.glob("f-*.png")]
    raster = 120 * 120 * 8 + 65536
    bounds = [min(raster, size * 4 + 65536) for size in sizes]
    projected = sum(bounds) + max(bounds)  # plus the temporary union mask
    assert projected < len(sizes) * max(bounds) * 0.5
    passing = _guard(tmp_path, "family", frames, [projected + 1024])
    assert passing.returncode == 0, passing.stderr
    blocked = _guard(tmp_path, "family", frames, [projected + 1023])
    assert blocked.returncode == 2
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["projectedAdditionalBytes"] == projected


def test_seeded_extraction_uses_native_dimensions_and_duration(tmp_path: Path) -> None:
    video = tmp_path / "ref-video" / "raw.webm"
    video.parent.mkdir()
    video.write_bytes(b"seeded recording")
    projected = 301 * (1440 * 900 * 4 + 65536)
    result = _guard(tmp_path, "video", video, [projected + 1023])
    assert result.returncode == 2
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["phase"] == "ref-extraction"
    assert receipt["projectedAdditionalBytes"] == projected
    assert receipt["recordingStarted"] is True
    assert video.read_bytes() == b"seeded recording"


def test_full_range_eight_bit_yuv_uses_rgb24_extraction_bound(tmp_path: Path) -> None:
    video = tmp_path / "raw.mp4"
    video.write_bytes(b"seeded recording")
    projected = 301 * (1440 * 900 * 4 + 65536)
    result = _guard(tmp_path, "video", video, [projected + 1023], pixel_format="yuvj420p")
    assert result.returncode == 2
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["projectedAdditionalBytes"] == projected


def test_normalization_observed_budget_avoids_raster_false_block(tmp_path: Path) -> None:
    frames = tmp_path / "frames"
    frames.mkdir()
    for index in range(299):
        Image.new("RGB", (1440, 900)).save(frames / f"f-{index:06d}.png")
    result = _guard(tmp_path, "frames", frames, [int(1.3 * 1024**3)])
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "resource-status.json").exists()


def test_unverified_pixel_format_keeps_eight_byte_extraction_bound(tmp_path: Path) -> None:
    video = tmp_path / "raw.webm"
    video.write_bytes(b"seeded recording")
    result = _guard(tmp_path, "video", video, [0], pixel_format="yuv420p10le")
    assert result.returncode == 2
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["projectedAdditionalBytes"] == 301 * (1440 * 900 * 8 + 65536)


def test_materialization_stops_running_writer_when_reserve_is_consumed(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    Image.new("RGB", (40, 32)).save(frame)
    finished = tmp_path / "finished"
    result = _guard(
        tmp_path,
        "single",
        frame,
        [10**9, 0],
        sys.executable,
        "-c",
        f"import time; from pathlib import Path; time.sleep(5); Path({str(finished)!r}).touch()",
    )
    assert result.returncode == 2
    assert not finished.exists()
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["projectedAdditionalBytes"] == 0
    assert receipt["requiredFreeBytes"] == 1024


def test_sufficient_projection_runs_producer_without_changing_output(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    Image.new("RGB", (40, 32)).save(frame)
    output = tmp_path / "copy.png"
    result = _guard(
        tmp_path,
        "single",
        frame,
        [10**9],
        sys.executable,
        "-c",
        f"import shutil; shutil.copyfile({str(frame)!r}, {str(output)!r})",
    )
    assert result.returncode == 0, result.stderr
    assert output.read_bytes() == frame.read_bytes()
    assert not (tmp_path / "resource-status.json").exists()


def test_resource_stop_is_not_swallowed_by_refcal_fallbacks() -> None:
    source = SCRIPT.read_text()
    assert 'guard_materialization "${side}-extraction" reserve "$video"' in source
    assert "lib/stream_video_frames.py" in source
    for marker in ("refcal frame extraction failed", "refcal recording failed"):
        before = source.split(marker, 1)[0].rsplit("else", 1)[1]
        assert "stop_on_resource_receipt" in before


def test_guard_resource_stop_survives_best_effort_subshell(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    Image.new("RGB", (40, 32)).save(frame)
    source = SCRIPT.read_text()
    helpers = (
        "guard_materialization() {"
        + source.split("guard_materialization() {", 1)[1].split(
            '\nif [[ "${UI_CLONE_VMC_SKIP_RECORD', 1
        )[0]
    )
    harness = (
        "set -euo pipefail\n"
        f"OUT_DIR={shlex.quote(str(tmp_path))}\n"
        "FPS=60 UI_CLONE_VMC_MIN_FREE_BYTES=9999999999999999\n"
        + helpers
        + f"\nif ( guard_materialization refcal-extraction single {shlex.quote(str(frame))} ); then :; else stop_on_resource_receipt; echo strict-fallback; fi\n"
    )
    result = subprocess.run(["bash", "-c", harness], capture_output=True, text=True, timeout=20)
    assert result.returncode == 2
    assert "strict-fallback" not in result.stdout
    assert (
        json.loads((tmp_path / "resource-status.json").read_text())["phase"] == "refcal-extraction"
    )


def test_motion_wrapper_preserves_resource_exit_two_only(tmp_path: Path) -> None:
    wrapper = SCRIPT.parents[2] / "skills/visual-debug/scripts/video-motion-compare.sh"
    source = wrapper.read_text()
    function = (
        "run_mode() {" + source.split("run_mode() {", 1)[1].split('\nif [ "$HAS_SPLASH"', 1)[0]
    )
    comparator = tmp_path / "compare.sh"
    comparator.write_text(
        'if [ "${WRITE_RESOURCE:-0}" = 1 ]; then\n'
        "python3 - \"$4/resource-status.json\" <<'PY'\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text(json.dumps({'status': 'INCOMPLETE_RESOURCE_BLOCKED', 'invocationId': os.environ['UI_CLONE_VMC_INVOCATION_ID']}))\n"
        "PY\nfi\nexit 2\n"
    )
    for state in ("none", "current", "stale"):
        resource = state == "current"
        out = tmp_path / state
        mode_dir = out / "splash"
        mode_dir.mkdir(parents=True)
        if state == "stale":
            (mode_dir / "resource-status.json").write_text(
                json.dumps(
                    {
                        "status": "INCOMPLETE_RESOURCE_BLOCKED",
                        "phase": "old-extraction",
                        "invocationId": "old",
                    }
                )
            )
        result_path = out / "result.txt"
        harness = (
            f"OUT_DIR={shlex.quote(str(out))} RESULT={shlex.quote(str(result_path))} COMPARE={shlex.quote(str(comparator))}\n"
            "SESSION=test ORIG_URL=https://ref.invalid IMPL_URL=https://impl.invalid FAIL_COUNT=0 RUN_COUNT=0\n"
            + function
            + '\nrun_mode splash Splash\nif [ "$FAIL_COUNT" -gt 0 ]; then exit 1; fi\n'
        )
        result = subprocess.run(
            ["bash", "-c", harness],
            capture_output=True,
            text=True,
            timeout=20,
            env=dict(os.environ, WRITE_RESOURCE="1" if resource else "0"),
        )
        assert result.returncode == (2 if resource else 1)
        report = result_path.read_text()
        if resource:
            assert "INCOMPLETE_RESOURCE_BLOCKED" in report
            assert "# video-motion-compare: INCOMPLETE" in report
            assert "UNMEASURABLE" not in report
        else:
            assert "UNMEASURABLE" in report


@pytest.mark.parametrize("stale_receipt", [False, True])
def test_archive_low_capacity_replaces_stale_receipt_and_preserves_it(
    tmp_path: Path, stale_receipt: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = {
        "status": "INCOMPLETE_RESOURCE_BLOCKED",
        "phase": "old-extraction",
        "invocationId": "old",
    }
    if stale_receipt:
        (tmp_path / "resource-status.json").write_text(json.dumps(stale))
    raw = tmp_path / "ref-video" / "raw.webm"
    raw.parent.mkdir()
    raw.write_bytes(b"keep raw")
    spec = importlib.util.spec_from_file_location("attempt_archive", SCRIPT.parent / "lib/attempt_archive.py")
    assert spec and spec.loader
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    monkeypatch.setattr(helper.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    monkeypatch.setenv("UI_CLONE_VMC_INVOCATION_ID", "current")
    assert helper.main(["attempt_archive.py", str(tmp_path)]) != 0
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["phase"] == "archive"
    assert receipt["invocationId"] == "current"
    assert receipt["recordingStarted"] is False
    if stale_receipt:
        assert json.loads((tmp_path / "resource-status-prior-current.json").read_text()) == stale
    assert raw.read_bytes() == b"keep raw"


def test_final_material_iteration_detects_reserve_crossing(tmp_path: Path) -> None:
    for side in ("ref", "impl"):
        directory = tmp_path / side
        directory.mkdir()
        Image.new("RGB", (40, 32)).save(directory / "f-000001.png")
    final = tmp_path / "impl-out" / "f-000001.png"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    python = fake_bin / "python3"
    python.write_text(
        f"#!{sys.executable}\nimport sys, shutil\nfrom pathlib import Path\nfrom types import SimpleNamespace\n"
        f"shutil.disk_usage = lambda _: SimpleNamespace(free=0 if Path({str(final)!r}).exists() else 10**9)\n"
        "body = sys.stdin.read(); sys.argv = sys.argv[1:]; exec(compile(body, '<guard>', 'exec'))\n"
    )
    python.chmod(0o755)
    magick = fake_bin / "magick"
    magick.write_text('#!/usr/bin/env bash\ncp "$1" "${!#}"\n')
    magick.chmod(0o755)
    source = SCRIPT.read_text()
    guard = (
        "guard_materialization() {"
        + source.split("guard_materialization() {", 1)[1].split("\nstop_on_resource_receipt()", 1)[
            0
        ]
    )
    material = (
        "build_target_roi_material_delta_frames() {"
        + source.split("build_target_roi_material_delta_frames() {", 1)[1].split(
            "\ntarget_dimensions_close()", 1
        )[0]
    )
    harness = (
        f"set -euo pipefail\nOUT_DIR={shlex.quote(str(tmp_path))}\nFPS=60 UI_CLONE_VMC_MIN_FREE_BYTES=1024\n"
        # This test drives the Python guard's mocked free-space sequence.
        "UI_CLONE_VMC_GUARD_PYTHON=1\n"
        + guard
        + material
        + f"\nif build_target_roi_material_delta_frames '{tmp_path / 'ref'}' '{tmp_path / 'impl'}' '{tmp_path / 'ref-out'}' '{tmp_path / 'impl-out'}' '6%' 0 0 1; then echo pass; fi\n"
    )
    result = subprocess.run(
        ["bash", "-c", harness],
        capture_output=True,
        text=True,
        timeout=20,
        env=dict(os.environ, PATH=f"{fake_bin}{os.pathsep}{os.environ['PATH']}"),
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "pass" not in result.stdout
    assert final.exists()
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["phase"] == "material-impl"
    assert receipt["projectedAdditionalBytes"] == 0


def test_refcal_navigation_failure_falls_back_to_strict_comparison(tmp_path: Path) -> None:
    source = SCRIPT.read_text()
    start = source.index('if [[ "$SELF_CAL_ELIGIBLE" -eq 1 ]]; then')
    end = source.index("\nfi  # UI_CLONE_VMC_SKIP_RECORD", start)
    block = source[start:end]
    calls = tmp_path / "browser-calls.txt"
    harness = (
        "set -euo pipefail\n"
        f"OUT_DIR={shlex.quote(str(tmp_path))}\n"
        f"CALLS={shlex.quote(str(calls))}\n"
        "SESSION=test ORIG_URL=https://example.test SELF_CAL_ELIGIBLE=1 SELECTOR_SETUP_ENABLED=0\n"
        "BOLD='' YELLOW='' NC='' PRE_ACTION_WAIT=0 VIEW_W=1440 VIEW_H=900\n"
        "RECORD_FPS_ARGS=()\n"
        "preflight_capture_space() { return 0; }\n"
        'ab_open_recover() { agent-browser --session "$1" open "$2"; }\n'
        'agent-browser() { echo "$*" >> "$CALLS"; '
        "if [[ \" $* \" == *' open '* ]]; then echo 'network unavailable'; return 1; fi; }\n"
        f"{block}\n"
        "printf 'eligible=%s\\n' \"$SELF_CAL_ELIGIBLE\"\n"
    )
    proc = subprocess.run(["bash", "-c", harness], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    assert "continuing without self-calibration (strict verdict)" in proc.stdout
    assert "eligible=0" in proc.stdout
    assert "record start" not in calls.read_text()


def test_first_capture_low_space_stops_before_recording(tmp_path: Path) -> None:
    out = tmp_path / "fresh"
    env = dict(os.environ, UI_CLONE_VMC_MIN_FREE_BYTES="9999999999999999")
    result = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "lowspace",
            "https://example.test",
            "http://impl.test",
            str(out),
            "splash",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    receipt = json.loads((out / "resource-status.json").read_text())
    assert receipt["status"] == "INCOMPLETE_RESOURCE_BLOCKED"
    assert receipt["phase"] == "initial"
    assert receipt["recordingStarted"] is False
    assert not list(out.rglob("raw.*"))


def test_failed_splash_retries_keep_distinct_raw_bytes(tmp_path: Path) -> None:
    source = SCRIPT.read_text()
    start = source.index("retain_failed_splash_attempt() {")
    end = source.index("\n_splash_record() {", start)
    helper = source[start:end]
    out = tmp_path / "attempt"
    video = out / "ref-video" / "raw.webm"
    video.parent.mkdir(parents=True)
    harness = tmp_path / "retain.sh"
    harness.write_text(
        "set -euo pipefail\n"
        f"OUT_DIR='{out}'\n"
        f"{helper}\n"
        f"printf first > '{video}'\n"
        f"retain_failed_splash_attempt '{video}' ref 1 truncated 0.5\n"
        f"printf second > '{video}'\n"
        f"retain_failed_splash_attempt '{video}' ref 2 navigation-anchor-timeout 0\n"
    )
    result = subprocess.run(["bash", str(harness)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    kept = sorted((out / "recording-attempts").glob("ref-*/raw.webm"))
    assert [path.read_bytes() for path in kept] == [b"first", b"second"]
    receipts = [
        json.loads(path.read_text())
        for path in sorted((out / "recording-attempts").glob("ref-*/receipt.json"))
    ]
    assert [receipt["reason"] for receipt in receipts] == ["truncated", "navigation-anchor-timeout"]
    assert source.count('retain_failed_splash_attempt "$out_video" "$side" "$attempt"') == 2
