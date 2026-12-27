"""Regression coverage for deterministic perpetual-animation slice capture."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from ui_clone.fast import qa, qa_browser, qa_gpu, qa_health, qa_page_state, qa_slice


@pytest.fixture(autouse=True)
def no_real_browser_in_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Synthetic captures must never invoke an unmocked browser probe."""
    def forbidden(_args: list[str]) -> object:
        raise AssertionError("unexpected real agent-browser command in animation-settle test")

    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})


def test_staggered_perpetual_sprites_share_capture_phase(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Identical infinite sprites started at different epochs compare equally."""
    phase = {"ref": 8, "impl": 31}
    normalized_sessions: list[str] = []

    def fake_eval(session: str, script: str) -> str:
        assert "timing.iterations !== Infinity" in script
        assert "animation.currentTime = 0" in script
        phase[session] = 0
        normalized_sessions.append(session)
        return '{"found":1,"normalized":1,"ok":true}'

    captured_x: list[int] = []

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGB", (64, 32), "white")
        x = phase[session]
        ImageDraw.Draw(image).rectangle((x, 8, x + 7, 15), fill="black")
        image.save(path)
        captured_x.append(x)
        return True

    monkeypatch.setattr(qa_page_state, "_eval_text", fake_eval)
    monkeypatch.setattr(qa_page_state, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda session, selectors: [])

    row = qa.capture_and_compare_slice(
        "ref",
        "impl",
        0,
        width=64,
        slice_dir=tmp_path,
        toggle=False,
        gpu_selectors=[],
        gpu_surfaces=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )

    assert row["pass"] is True
    assert row["diffFraction"] == 0.0
    assert captured_x == [0, 0, 0]
    assert sorted(normalized_sessions) == ["impl", "ref", "ref"]
    assert row["animationNormalization"]["ref"]["normalized"] == 1


def test_finite_reveal_is_allowed_to_settle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Finite reveals keep advancing until the settled-frame poll completes."""
    frames = iter([40, 120, 200, 255, 255])
    now = [0.0]
    seen: list[int] = []
    monkeypatch.setattr(qa.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(qa_slice, "set_gpu_hidden", lambda *args: None)

    def fake_screenshot(session: str, path: Path) -> bool:
        value = next(frames)
        seen.append(value)
        Image.new("RGB", (40, 30), (value,) * 3).save(path)
        return True

    monkeypatch.setattr(qa_slice, "_screenshot", fake_screenshot)
    waited = qa.wait_slice_settled("finite", tmp_path, hide_gpu=True)

    assert seen == [40, 120, 200, 255, 255]
    assert 0.8 < waited < qa_slice.SLICE_SETTLE_CAP_S


def test_normalization_failure_is_reported_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        qa_page_state,
        "normalize_perpetual_dom_animations",
        lambda session: {"found": 2, "normalized": 1, "ok": False},
    )

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(path)
        return True

    monkeypatch.setattr(qa_page_state, "_screenshot", fake_screenshot)
    row = qa.capture_and_compare_slice(
        "ref",
        "impl",
        0,
        width=8,
        slice_dir=tmp_path,
        toggle=False,
        gpu_selectors=[],
        gpu_surfaces=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )

    assert row["pass"] is False
    assert row["reason"] == "failed to normalize all perpetual DOM animations"
    assert row["animationNormalization"]["ref"]["found"] == 2
