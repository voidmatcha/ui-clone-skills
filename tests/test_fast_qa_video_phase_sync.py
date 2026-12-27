"""Looping-video phase synchronization must gate, not weaken, pixel grading."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, cast

import pytest
from PIL import Image

from ui_clone.fast import qa, qa_calibration, qa_page_state, qa_report, qa_slice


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

    monkeypatch.setattr(qa_slice, "_visible_video_state", state)
    monkeypatch.setattr(qa_page_state, "_seek_looping_video", seek)
    monkeypatch.setattr(qa_page_state, "_screenshot", screenshot)
    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa_page_state, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda *_args: [])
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
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": [_video()]})
    monkeypatch.setattr(qa_page_state, "_seek_looping_video", lambda *_args: {"ok": False, "reason": "seeked timeout"})
    for module in (qa_page_state, qa_slice):
        monkeypatch.setattr(module, "_screenshot", lambda *_args: pytest.fail("must not sample unsynced video"))
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=False,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90,
    )
    assert row["pass"] is False
    assert qa_report.slice_measurement_status(row) == "unmeasurable"
    assert "seek" in row["reason"]


def test_duration_mismatch_is_unmeasurable_without_seeking(monkeypatch: pytest.MonkeyPatch) -> None:
    def state(session: str) -> dict[str, Any]:
        return {"status": "captured", "videos": [{**_video(), "duration": 8.0 if session == "impl" else 12.0}]}

    monkeypatch.setattr(qa_page_state, "_seek_looping_video", lambda *_args: pytest.fail("durations differ"))
    receipt = qa_page_state.sync_looping_video_phase("ref", "impl", state("ref"), state("impl"))
    assert receipt["status"] == "unmeasurable"
    assert receipt["reason"] == "looping-video duration mismatch"


def test_missing_looping_video_cannot_pass_without_sync() -> None:
    ref = {"status": "captured", "videos": [_video()]}
    impl: dict[str, Any] = {"status": "captured", "videos": []}
    receipt = qa_page_state.sync_looping_video_phase("ref", "impl", ref, impl)
    assert receipt["status"] == "unmeasurable"
    assert receipt["reason"] == "looping-video missing on one side"


def test_synced_video_mismatch_is_not_downgraded_to_noise_bound() -> None:
    row = {"pass": False, "diffFraction": 0.2, "selfCalibration": {"pass": True},
           "mediaPhase": {"status": "synced"}}
    assert qa_calibration.needs_independent_calibration(row, 0.03, 0.9) is False


def test_no_video_keeps_existing_capture_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})
    monkeypatch.setattr(qa_page_state, "_seek_looping_video", lambda *_args: pytest.fail("no video to seek"))

    def screenshot(session: str, path: Path) -> bool:
        calls.append(session)
        Image.new("RGB", (20, 20), (20, 20, 20)).save(path)
        return True

    monkeypatch.setattr(qa_page_state, "_screenshot", screenshot)
    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa_page_state, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda *_args: [])
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=False,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90,
    )
    assert row["pass"] is True
    assert sorted(calls) == ["impl", "ref", "ref"]
    assert row["mediaPhase"]["status"] == "no-visible-video"


def _captured_seek_script(monkeypatch: pytest.MonkeyPatch) -> str:
    captured: list[str] = []

    def eval_text(_session: str, script: str) -> str:
        captured.append(script)
        return json.dumps({"ok": True})

    monkeypatch.setattr(qa_page_state, "_eval_text", eval_text)
    monkeypatch.setattr(qa_page_state, "_unwrap_eval_json", lambda raw: json.loads(raw))
    qa_page_state._seek_looping_video("session", 0, 2.0)
    return captured[0]


def _run_seek_in_node(script: str, current_time: float) -> dict[str, object]:
    harness = f"""
    const video = {{
      tagName: 'VIDEO', currentTime: {current_time}, seeking: false, readyState: 4, paused: false,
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


def _quantized_timeout(presented: float) -> dict[str, Any]:
    return {"ok": False, "reason": "Error: decoded frame timeout", "currentTime": 2.0,
            "readyState": 4, "seeked": True, "paused": True, "seekedEventObserved": True,
            "decodedFrameObserved": False, "lastPresentedTime": presented, "playbackResumed": False}


@pytest.mark.parametrize("mode", [
    "same", "different", "one-sided", "unconfirmed", "wrong-frame", "stale", "resumed", "drifted",
])
def test_quantized_video_requires_identical_confirmed_frame(
    monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    calls: list[tuple[str, float]] = []
    observed = {"status": "captured", "videos": [_video()]}

    def seek(session: str, _index: int, target: float) -> dict[str, Any]:
        calls.append((session, target))
        if target == 2.0:
            receipt = _quantized_timeout(0.5 if mode == "stale" else 1.960292)
            if mode == "different" and session == "impl":
                receipt["lastPresentedTime"] = 1.918583
            if mode == "one-sided" and session == "impl":
                receipt["reason"] = "seeked timeout"
            return receipt
        return {"ok": True, "currentTime": target + (0.5 if mode == "drifted" else 0),
                "readyState": 4, "seeked": True, "playbackResumed": mode == "resumed",
                "paused": True, "decodedFrameObserved": mode != "unconfirmed",
                "seekedEventObserved": True,
                "lastPresentedTime": target - (0.04 if mode == "wrong-frame" else 0)}

    monkeypatch.setattr(qa_page_state, "_seek_looping_video", seek)
    receipt = qa_page_state.sync_looping_video_phase("ref", "impl", observed, observed)
    assert (receipt["status"] == "synced") is (mode == "same")
    if mode == "same":
        pair = receipt["pairs"][0]
        assert pair["requestedTime"] == 2.0
        assert pair["targetTime"] == 1.960292
        assert pair["quantizedSeek"]["ref"]["ok"] is False
        assert calls == [("ref", 2.0), ("impl", 2.0), ("ref", 1.960292), ("impl", 1.960292)]
    if mode in ("different", "one-sided", "stale"):
        assert len(calls) == 2


@pytest.mark.parametrize("side", ["ref", "impl"])
@pytest.mark.parametrize(("snapshot", "diagnosed"), [
    ({"status": "captured", "ranges": [[0, 0]], "truncated": False, "targetCovered": False}, True),
    ({"status": "captured", "ranges": [], "truncated": False, "targetCovered": False}, True),
    ({"status": "captured", "ranges": [[0, 1], [3, 10]], "truncated": False, "targetCovered": False}, True),
    ({"status": "captured", "ranges": [[0, 10]], "truncated": False, "targetCovered": True}, False),
    ({"status": "unavailable", "ranges": [], "truncated": False, "targetCovered": None}, False),
    ({"status": "captured", "ranges": [[0, 0]], "truncated": True, "targetCovered": False}, False),
    ({"status": "captured", "ranges": [[0, 10]], "truncated": False, "targetCovered": False}, False),
    ({"status": "captured", "ranges": [[3, 1]], "truncated": False, "targetCovered": False}, False),
    ({"status": "captured", "ranges": [[0, None]], "truncated": False, "targetCovered": False}, False),
    ({"status": "captured", "ranges": [[0, float("nan")]], "truncated": False, "targetCovered": False}, False),
    ({"status": "captured", "ranges": [[False, 0]], "truncated": False, "targetCovered": False}, False),
    ({"status": "captured", "ranges": [[0, 0]] * 17, "truncated": False, "targetCovered": False}, False),
    ({}, False),
])
def test_failed_seek_range_diagnosis_identifies_only_supported_side(
    monkeypatch: pytest.MonkeyPatch, side: str, snapshot: dict[str, Any], diagnosed: bool,
) -> None:
    observed = {"status": "captured", "videos": [_video()]}
    calls: list[tuple[str, float]] = []

    def seek(session: str, _index: int, target: float) -> dict[str, Any]:
        calls.append((session, target))
        return {"ok": session != side, "reason": "Error: decoded frame timeout",
                "currentTime": 0 if session == side else target, "readyState": 4,
                "seeked": True, "paused": True, "seekableAfter": snapshot}

    monkeypatch.setattr(qa_page_state, "_seek_looping_video", seek)
    receipt = qa_page_state.sync_looping_video_phase("ref", "impl", observed, observed)
    assert receipt["status"] == "unmeasurable"
    assert calls == [("ref", 2.0), ("impl", 2.0)]
    assert ("outside reported seekable ranges" in receipt["reason"]) is diagnosed
    if diagnosed:
        assert f"{side} requested video time" in receipt["reason"]
        assert "check media readiness and HTTP byte-range support in the local/static server" in receipt["reason"]
        assert "does not establish a unique cause" in receipt["reason"]
    else:
        assert receipt["reason"] == "looping-video seek or decoded frame failed"


@pytest.mark.parametrize("side", ["ref", "impl"])
def test_a_seek_that_fails_on_one_page_names_the_page_and_both_times(monkeypatch: pytest.MonkeyPatch, side: str) -> None:
    observed = {"status": "captured", "videos": [_video()]}
    monkeypatch.setattr(qa_page_state, "_seek_looping_video", lambda session, _index, target: {
        "ok": session != side, "reason": "Error: decoded frame timeout", "currentTime": target, "readyState": 4,
        "seeked": True, "paused": True, "lastPresentedTime": 1.5 if session == side else target})
    reason = qa_page_state.sync_looping_video_phase("ref", "impl", observed, observed)["reason"]
    assert f"only {side} failed: asked for the frame at 2.000000 s it showed the one at 1.500000 s" in reason
    assert ("repaired film" in reason) is (side == "impl")


def test_successful_seek_is_not_overridden_by_range_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    observed = {"status": "captured", "videos": [_video()]}
    monkeypatch.setattr(qa_page_state, "_seek_looping_video", lambda _session, _index, target: {
        "ok": True, "currentTime": target, "readyState": 4, "seeked": True, "paused": True,
        "seekableAfter": {"status": "captured", "ranges": [[0, 0]],
                          "truncated": False, "targetCovered": False},
    })
    receipt = qa_page_state.sync_looping_video_phase("ref", "impl", observed, observed)
    assert receipt["status"] == "synced"
    assert receipt["pairs"][0]["targetTime"] == 2.0


def _reel(at: float = 0.5, **changes: Any) -> dict[str, Any]:
    return {**_video(at), "autoplay": False, "paused": False, **changes}


def _sync_reels(monkeypatch: pytest.MonkeyPatch, ref: list[dict[str, Any]], impl: list[dict[str, Any]],
                *, seek_ok: bool = True) -> tuple[dict[str, Any], list[str]]:
    calls: list[str] = []

    def seek(_session: str, _index: int, target: float) -> dict[str, Any]:
        return {"ok": seek_ok, "reason": "seeked timeout", "currentTime": target, "readyState": 4,
                "seeked": True, "paused": True}

    monkeypatch.setattr(qa_page_state, "_seek_looping_video", seek)
    def evaluate(_session: str, script: str) -> str:
        calls.append("release" if "delete window.__uiCloneFilmHold" in script else "hold")
        return "true"

    monkeypatch.setattr(qa_page_state, "_eval_text", evaluate)
    receipt = qa_page_state.sync_looping_video_phase(
        "ref", "impl", {"status": "captured", "videos": ref}, {"status": "captured", "videos": impl})
    qa_page_state._FILM_HOLDS.clear()
    return receipt, calls


def test_reels_played_by_a_script_are_held_at_one_time(monkeypatch: pytest.MonkeyPatch) -> None:
    receipt, calls = _sync_reels(monkeypatch, [_reel(1.0), _reel(3.0, index=1)], [_reel(5.0), _reel(7.0, index=1)])
    assert (receipt["status"], receipt["scriptedReels"], calls) == ("synced", 2, ["hold", "hold"])
    assert [pair["targetTime"] for pair in receipt["pairs"]] == [2.0, 2.0]


@pytest.mark.parametrize("impl", [
    [], [_reel(paused=True)], [_reel(duration=8.0)], [_reel(duration=None)], [_reel(), _reel(index=1)], [_reel(loop=False)],
])
def test_reels_without_an_equal_partner_are_compared_as_before(
    monkeypatch: pytest.MonkeyPatch, impl: list[dict[str, Any]],
) -> None:
    receipt, calls = _sync_reels(monkeypatch, [_reel()], impl)
    assert (receipt["status"], calls) == ("no-paired-looping-video", [])
    assert receipt["scriptedReelsNotPaired"]


def test_a_reel_of_another_length_is_named_in_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    receipt, _ = _sync_reels(monkeypatch, [_reel(duration=5.143)], [_reel(duration=5.009)])
    row = {"offset": 1800, "pass": False, "status": "fail", "diffFraction": 0.2, "ssim": 0.8, "videoPhaseSync": receipt,
           "mediaPhase": {"status": "visible-video-phase-unverified"}}
    text = qa.build_markdown({"component": "site", "refUrl": "r", "implUrl": "i", "pass": False,
                              "widths": {"1440": {"width": 1440, "pass": False, "docHeightRef": 900,
                                                  "docHeightImpl": 900, "slices": [row]}}})
    assert "reference 5.143 s, implementation 5.009 s, limit 0.033 s" in text


def test_reels_that_cannot_be_held_play_on_and_are_compared_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    receipt, calls = _sync_reels(monkeypatch, [_reel()], [_reel()], seek_ok=False)
    assert (receipt["status"], calls) == ("no-paired-looping-video", ["hold", "hold", "release", "release"])
    assert "seek" in receipt["scriptedReelsNotHeld"]


@pytest.mark.parametrize(("bare", "status"), [
    (("ref", "impl"), "no-paired-looping-video"), (("ref",), "unmeasurable"), (("impl",), "unmeasurable")])
def test_a_reel_whose_source_was_removed_has_no_phase(monkeypatch: pytest.MonkeyPatch, bare: tuple[str, ...], status: str) -> None:
    unloaded = {**_video(0.0), "duration": None, "readyState": 0, "noSource": True}
    receipt, _ = _sync_reels(monkeypatch, *([unloaded] if side in bare else [_video()] for side in ("ref", "impl")))
    assert receipt["status"] == status


def test_a_reel_that_did_not_load_stays_unmeasurable(monkeypatch: pytest.MonkeyPatch) -> None:
    broken = {**_video(0.0), "duration": None, "readyState": 0, "noSource": False}
    receipt, _ = _sync_reels(monkeypatch, [broken], [broken])
    assert receipt["status"] == "unmeasurable"


def test_script_reels_do_not_excuse_a_missing_autoplay_reel(monkeypatch: pytest.MonkeyPatch) -> None:
    receipt, _ = _sync_reels(monkeypatch, [_video(), _reel(index=1)], [_reel(index=1)])
    assert (receipt["status"], receipt["reason"]) == ("unmeasurable", "looping-video missing on one side")


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("ffmpeg") is None
                    or shutil.which("agent-browser") is None, reason="needs agent-browser, ffmpeg and UI_CLONE_CHROMIUM_PATH")
def test_script_reels_match_only_when_the_film_is_the_same(tmp_path: Path) -> None:
    for name, source in (("same", "testsrc=s=640x480:r=25:d=6"), ("wrong", "mandelbrot=s=640x480:r=25")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-t", "6", "-c:v", "libvpx", "-g", "10",
                        str(tmp_path / f"{name}.webm")], check=True, timeout=60)
    sessions = {name: f"reel-{os.getpid()}-{name}" for name in ("reference", "same", "wrong")}

    def browser(name: str, *args: str) -> None:
        subprocess.run(["agent-browser", "--session", sessions[name], *args], check=True, capture_output=True, timeout=60)

    try:
        for name in sessions:
            film, start = ("same", 0) if name == "reference" else (name, 3)
            page = tmp_path / f"{name}.html"
            # The page restarts its film, so a plain pause does not hold it.
            page.write_text(f"""<body style="margin:0"><video id="v" src="{film}.webm" muted loop width="640" height="480"></video>
<script>v.currentTime={start};v.play();v.addEventListener('pause',()=>v.play())</script>""", encoding="utf-8")
            browser(name, "--allow-file-access", "open", page.as_uri())
            browser(name, "set", "viewport", "640", "480")
        for name, expected in (("same", True), ("wrong", False)):
            out = tmp_path / f"out-{name}"
            out.mkdir()
            row = qa.capture_and_compare_slice(
                sessions["reference"], sessions[name], 0, width=640, slice_dir=out, toggle=False,
                gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90)
            assert (row["videoPhaseSync"]["status"], row["pass"]) == ("synced", expected)
            assert qa_page_state._visible_video_state(sessions[name])["videos"][0]["paused"] is False
    finally:
        for name in sessions:
            browser(name, "close")


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("ffmpeg") is None
                    or shutil.which("agent-browser") is None, reason="needs ffmpeg, agent-browser and UI_CLONE_CHROMIUM_PATH")
def test_a_page_that_restarts_its_paused_films_is_still_compared(tmp_path: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=200x120:rate=30:duration=6",
                    "-pix_fmt", "yuv420p", "-g", "15", str(tmp_path / "film.mp4")], check=True, timeout=60)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:size=200x120:rate=30:duration=6",
                    "-pix_fmt", "yuv420p", "-g", "15", str(tmp_path / "other.mp4")], check=True, timeout=60)
    sessions = {name: f"revive-{os.getpid()}-{name}" for name in ("film", "copy", "other")}

    def browser(name: str, *args: str) -> str:
        return subprocess.run(["agent-browser", "--session", sessions[name], *args],
                              check=True, capture_output=True, text=True, timeout=60).stdout

    def compare(name: str) -> dict[str, Any]:
        out = tmp_path / f"out-{name}"
        out.mkdir()
        return qa.capture_and_compare_slice(
            sessions["film"], sessions[name], 0, width=640, slice_dir=out, toggle=False,
            gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90)

    try:
        for name in sessions:
            page = tmp_path / f"{name}.html"
            page.write_text(f"""<body style="margin:0"><video src="{'other' if name == 'other' else 'film'}.mp4" width="600" height="360" autoplay loop muted playsinline></video>
<script>const film = document.querySelector('video'); setInterval(() => {{ if (film.paused) film.play().catch(() => {{}}); }}, 50)</script>""", encoding="utf-8")
            browser(name, "--allow-file-access", "open", page.as_uri())
            browser(name, "set", "viewport", "640", "480")
        same, other = compare("copy"), compare("other")
        assert same["pass"] is True and same["videoPhaseSync"]["status"] == "synced"
        assert other["pass"] is False and other.get("status") != "unmeasurable"  # Another film is still a failure.
        time.sleep(0.4)
        assert "false" in browser("film", "eval", "document.querySelector('video').paused")  # The page has its film back.
    finally:
        for name in sessions:
            browser(name, "close")


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("agent-browser") is None,
                    reason="needs agent-browser and UI_CLONE_CHROMIUM_PATH")
def test_layers_that_follow_the_pointer_are_compared_at_one_position(tmp_path: Path) -> None:
    sessions = {name: f"pointer-{os.getpid()}-{name}" for name in ("reference", "same", "still")}

    def browser(name: str, *args: str) -> None:
        subprocess.run(["agent-browser", "--session", sessions[name], *args], check=True, capture_output=True, timeout=60)

    def compare(name: str, step: str) -> bool:
        out = tmp_path / f"{name}-{step}"
        out.mkdir()
        return bool(qa.capture_and_compare_slice(
            sessions["reference"], sessions[name], 0, width=640, slice_dir=out, toggle=False,
            gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90)["pass"])

    try:
        for name in sessions:
            page = tmp_path / f"{name}.html"
            follow = "" if name == "still" else "onmousemove=e=>{s.style.left=e.clientX/2+'px';s.style.top=e.clientY/2+'px'}"
            page.write_text(f"""<body style="margin:0;background:#fff"><div id="s" style="position:absolute;left:150px;top:150px;
width:300px;height:200px;background:repeating-linear-gradient(45deg,#036 0 12px,#fc3 12px 24px)"></div><script>{follow}</script>""", encoding="utf-8")
            browser(name, "--allow-file-access", "open", page.as_uri())
            browser(name, "set", "viewport", "640", "480")
            browser(name, "mouse", "move", *(("500", "20") if name == "reference" else ("20", "400")))
        assert compare("same", "before") is False
        assert qa._align_pointer(*sessions.values()) is True
        assert compare("same", "after") is True
        assert compare("still", "after") is False  # a copy without the behaviour still fails
    finally:
        for name in sessions:
            browser(name, "close")


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_film_in_a_player_element_is_found_in_page_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    survey = (root / "skills/ui-reverse-engineering/scripts/probes/entry-survey.js").read_text(encoding="utf-8")
    video = '<video width="200" height="100" loop autoplay title="{}"></video>'
    html = (f"<mux-video id=player></mux-video>{video.format('light')}<script>player.attachShadow({{mode:'open'}}).innerHTML=`{video.format('shadow')}`;</script>")
    script = f"import {{loadMotionRuntime}} from {json.dumps((root / 'scripts/extract/motion-runtime.mjs').as_uri())};" + """
import {readFileSync} from 'node:fs';
const {html, scripts} = JSON.parse(readFileSync(0, 'utf8'));
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
const page = await browser.newPage(); await page.setContent(html);
const found = []; for (const js of scripts) found.push(await page.evaluate(js));
process.stdout.write(JSON.stringify(found)); await browser.close();"""
    (tmp_path / "probe.mjs").write_text(script, encoding="utf-8")

    def evaluate(*scripts: str) -> list[Any]:
        done = subprocess.run(["node", str(tmp_path / "probe.mjs")], input=json.dumps({"html": html, "scripts": scripts}),
                              capture_output=True, text=True, timeout=60, check=True)
        return list(json.loads(done.stdout))

    monkeypatch.setattr(qa_page_state, "_eval_text", lambda _session, js: evaluate(js)[0])
    state = qa_page_state._visible_video_state("ref")
    assert [(video["index"], video["bounds"]["width"]) for video in state["videos"]] == [(0, 200), (1, 200)]
    names, found = evaluate(f"({qa_page_state._ALL_VIDEOS_JS}).map(video => video.title)", survey)
    assert names == ["shadow", "light"]
    assert [row for row in found["findings"] if row["kind"] == "embedded"] == []
