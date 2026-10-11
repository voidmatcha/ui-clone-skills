"""Looping-video phase synchronization must gate, not weaken, pixel grading."""

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, cast

import pytest
from PIL import Image

from ui_clone.fast import qa


def _video(time: float = 0.5) -> dict[str, Any]:
    return {"index": 0, "autoplay": True, "loop": True, "duration": 12.0,
            "currentTime": time, "readyState": 4, "paused": True}


@pytest.mark.parametrize("mismatch", [False, True])
def test_synced_video_keeps_pixel_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch: bool,
) -> None:
    phase = {"ref": 0.5, "impl": 5.5}

    def state(session: str) -> dict[str, Any]:
        return {"status": "captured", "videos": [_video(phase[session])]}

    def seek(session: str, _index: int, target: float) -> dict[str, Any]:
        phase[session] = target
        return {"ok": True, "currentTime": target, "readyState": 4,
                "seeked": True, "paused": True}

    def screenshot(session: str, path: Path) -> bool:
        color = (200, 20, 20) if session == "ref" or not mismatch else (20, 20, 200)
        Image.new("RGB", (20, 20), color).save(path)
        return True

    monkeypatch.setattr(qa, "_visible_video_state", state)
    monkeypatch.setattr(qa, "_seek_looping_video", seek)
    monkeypatch.setattr(qa, "_screenshot", screenshot)
    monkeypatch.setattr(qa, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa, "live_canvas_rects", lambda *_args: [])
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=False,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90,
    )
    assert row["pass"] is not mismatch
    assert row["mediaPhase"]["status"] == "synced"
    assert row["mediaPhase"]["videoPhaseSync"]["pairs"][0]["targetTime"] == 2.0
    assert row["diffFraction"] == (1.0 if mismatch else 0.0)


def test_seek_failure_is_unmeasurable_before_screenshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa, "_visible_video_state", lambda _session: {"status": "captured", "videos": [_video()]})
    monkeypatch.setattr(qa, "_seek_looping_video", lambda *_args: {"ok": False, "reason": "seeked timeout"})
    monkeypatch.setattr(qa, "_screenshot", lambda *_args: pytest.fail("must not sample unsynced video"))
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=False,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90,
    )
    assert row["pass"] is False
    assert qa.slice_measurement_status(row) == "unmeasurable"
    assert "seek" in row["reason"]


def test_duration_mismatch_is_unmeasurable_without_seeking(monkeypatch: pytest.MonkeyPatch) -> None:
    def state(session: str) -> dict[str, Any]:
        return {"status": "captured", "videos": [{**_video(), "duration": 8.0 if session == "impl" else 12.0}]}

    monkeypatch.setattr(qa, "_seek_looping_video", lambda *_args: pytest.fail("durations differ"))
    receipt = qa.sync_looping_video_phase("ref", "impl", state("ref"), state("impl"))
    assert receipt["status"] == "unmeasurable"
    assert receipt["reason"] == "looping-video duration mismatch"


def test_missing_looping_video_cannot_pass_without_sync() -> None:
    ref = {"status": "captured", "videos": [_video()]}
    impl: dict[str, Any] = {"status": "captured", "videos": []}
    receipt = qa.sync_looping_video_phase("ref", "impl", ref, impl)
    assert receipt["status"] == "unmeasurable"
    assert receipt["reason"] == "looping-video missing on one side"


def test_synced_video_mismatch_is_not_downgraded_to_noise_bound() -> None:
    row = {"pass": False, "diffFraction": 0.2, "selfCalibration": {"pass": True},
           "mediaPhase": {"status": "synced"}}
    assert qa.needs_independent_calibration(row, 0.03, 0.9) is False


def test_no_video_keeps_existing_capture_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(qa, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})
    monkeypatch.setattr(qa, "_seek_looping_video", lambda *_args: pytest.fail("no video to seek"))

    def screenshot(session: str, path: Path) -> bool:
        calls.append(session)
        Image.new("RGB", (20, 20), (20, 20, 20)).save(path)
        return True

    monkeypatch.setattr(qa, "_screenshot", screenshot)
    monkeypatch.setattr(qa, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa, "live_canvas_rects", lambda *_args: [])
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=False,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90,
    )
    assert row["pass"] is True
    assert calls == ["ref", "ref", "impl"]
    assert row["mediaPhase"]["status"] == "no-visible-video"


def _captured_seek_script(monkeypatch: pytest.MonkeyPatch) -> str:
    captured: list[str] = []

    def eval_text(_session: str, script: str) -> str:
        captured.append(script)
        return json.dumps({"ok": True})

    monkeypatch.setattr(qa, "_eval_text", eval_text)
    monkeypatch.setattr(qa, "_unwrap_eval_json", lambda raw: json.loads(raw))
    qa._seek_looping_video("session", 0, 2.0)
    return captured[0]


def _run_seek_in_node(script: str, current_time: float) -> dict[str, object]:
    harness = f"""
    const video = {{
      currentTime: {current_time}, seeking: false, readyState: 4, paused: false,
      pause() {{ this.paused = true; }},
      // A paused video at the target phase presents no frame: never fire.
      requestVideoFrameCallback(cb) {{
        setTimeout(() => {{
          if (this.currentTime !== {current_time}) cb(0, {{mediaTime: this.currentTime}});
        }}, 5);
      }},
      addEventListener(_name, cb) {{ setTimeout(cb, 0); }},
    }};
    global.document = {{ querySelectorAll: () => [video] }};
    const run = {script};
    run.then((value) => console.log(value));
    """
    done = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=20, check=False)
    assert done.returncode == 0, done.stderr
    return cast(dict[str, object], json.loads(done.stdout.strip()))


@pytest.mark.skipif(shutil.which("node") is None, reason="node required")
def test_already_paused_at_phase_does_not_wait_for_a_new_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    script = _captured_seek_script(monkeypatch)
    started = time.monotonic()
    receipt = _run_seek_in_node(script, 2.0)
    assert receipt["ok"] is True
    assert time.monotonic() - started < 3.0


@pytest.mark.skipif(shutil.which("node") is None, reason="node required")
def test_seek_from_another_phase_waits_for_the_presented_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    script = _captured_seek_script(monkeypatch)
    receipt = _run_seek_in_node(script, 0.5)
    assert receipt["ok"] is True
