"""ui_clone.fast.qa — pure-logic tests.

Covers the parts of the fast-flow final QA pass that don't require a live
browser: GPU-mask painting/projection on synthetic PIL images, slice
pass/fail thresholds, height parity, report assembly, and the no-recon.json
degrade path. Anything that shells out to ``agent-browser`` is monkeypatched
or exercised only through pure functions (``run_width``/``main`` end-to-end
live paths are covered by the manual smoke run documented in the task
report, not here).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast import (
    checker_limits,
    qa,
    qa_browser,
    qa_compare,
    qa_gpu,
    qa_health,
    qa_page_state,
    qa_report,
    qa_slice,
)

REAL_VISIBLE_VIDEO_STATE = qa_page_state._visible_video_state


@pytest.fixture(autouse=True)
def no_real_browser_in_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new QA probe must not silently start a browser from a unit test."""
    def forbidden(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("unexpected real agent-browser command in fast QA unit test")

    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})


@pytest.mark.parametrize("returncode,output,category", [
    (7, None, "command-failed"),
    (124, None, "timeout"),
    (0, None, "missing-file"),
    (0, b"", "empty-file"),
])
def test_screenshot_failure_retains_bounded_diagnostic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    returncode: int, output: bytes | None, category: str,
) -> None:
    path = tmp_path / "raw-ref.png"

    def fake_browser(_args: list[str]) -> subprocess.CompletedProcess[str]:
        if output is not None:
            path.write_bytes(output)
        return subprocess.CompletedProcess([], returncode, "stdout" * 500, "stderr" * 500)

    monkeypatch.setattr(qa_browser, "_run_agent_browser", fake_browser)
    assert qa._screenshot("ref-session", path) is False
    diagnostic = json.loads(qa_browser._screenshot_failure_path(path).read_text())
    assert diagnostic["session"] == "ref-session"
    assert diagnostic["target"] == str(path)
    assert diagnostic["returncode"] == returncode
    assert diagnostic["timeout"] is (returncode == 124)
    assert diagnostic["category"] == category
    assert diagnostic["fileExists"] is (output is not None)
    assert diagnostic["fileSize"] == (len(output) if output is not None else 0)
    assert len(diagnostic["stderrExcerpt"]) <= 2048


def test_successful_screenshot_has_no_failure_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "raw-ref.png"

    def fake_browser(_args: list[str]) -> subprocess.CompletedProcess[str]:
        path.write_bytes(b"valid")
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(qa_browser, "_run_agent_browser", fake_browser)
    assert qa._screenshot("ref-session", path) is True
    assert not qa_browser._screenshot_failure_path(path).exists()


@pytest.mark.parametrize("dom", [False, True])
def test_slice_capture_failure_identifies_failed_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dom: bool,
) -> None:
    def fake_shot(_session: str, path: Path) -> bool:
        failed = path.name.endswith("ref-dom.png" if dom else "ref.png")
        if failed:
            qa_browser._screenshot_failure_path(path).write_text('{"category":"command-failed"}')
        return not failed

    monkeypatch.setattr(qa_page_state, "_screenshot", fake_shot)
    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa_page_state, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})
    monkeypatch.setattr(qa_slice, "set_gpu_hidden", lambda *_args: None)
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=1440, slice_dir=tmp_path, toggle=dom,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.1,
        ssim_threshold=0.9, rendered_check=False,
    )
    side = "refDom" if dom else "ref"
    assert row["reason"] == "screenshot capture failed"
    assert row["diffFraction"] is None
    assert list(row["captureFailures"]) == [side]
    assert Path(row["captureFailures"][side]).is_file()


def test_visible_video_receipt_preserves_pixel_failure_and_phase_uncertainty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    states = {"ref": iter([1.0, 1.1]), "impl": iter([7.0, 7.1])}

    def fake_video(session: str) -> dict[str, Any]:
        return {"status": "captured", "videos": [{
            "src": "https://example.test/clip.mp4", "currentTime": next(states[session]),
            "paused": False, "seeking": False, "playbackRate": 1.0, "readyState": 4,
            "bounds": {"x": 0, "y": 0, "width": 20, "height": 20},
        }]}

    def fake_shot(session: str, path: Path) -> bool:
        color = (220, 20, 20) if session == "ref" else (20, 20, 220)
        Image.new("RGB", (20, 20), color).save(path)
        return True

    monkeypatch.setattr(qa_slice, "_visible_video_state", fake_video)
    monkeypatch.setattr(qa_page_state, "_screenshot", fake_shot)
    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa_page_state, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda *_args: [])
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=False,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.90,
    )
    assert row["pass"] is False
    assert row["diffFraction"] > 0.0
    assert row["mediaPhase"]["status"] == "visible-video-phase-unverified"
    assert row["mediaPhase"]["refBefore"]["videos"][0]["currentTime"] == 1.0
    assert row["mediaPhase"]["implAfter"]["videos"][0]["currentTime"] == 7.1
    assert "phase unverified" in qa.build_markdown({
        "component": "c", "pass": False, "widths": {"20": {
            "pass": False, "docHeightRef": 20, "docHeightImpl": 20,
            "slices": [{"offset": 0, **row}],
        }},
    })


def test_visible_video_missing_from_implementation_is_not_phase_uncertainty() -> None:
    video = {"status": "captured", "videos": [{"currentTime": 1.0}]}
    empty = {"status": "captured", "videos": []}
    receipt = qa_page_state._media_phase_receipt(video, video, empty, empty)
    assert receipt["status"] == "reference-video-missing-in-implementation"
    assert receipt["pixelVerdictUnchanged"] is True


def test_visible_video_probe_parses_bounded_receipt_without_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scripts: list[str] = []

    def fake_eval(_session: str, script: str) -> str:
        scripts.append(script)
        return json.dumps([{
            "src": "https://example.test/clip.mp4", "currentTime": 2.5,
            "paused": False, "seeking": False, "playbackRate": 1,
            "readyState": 4, "bounds": {"x": 0, "y": 0, "width": 120, "height": 80},
        }])

    monkeypatch.setattr(qa_page_state, "_eval_text", fake_eval)
    receipt = REAL_VISIBLE_VIDEO_STATE("ref")
    assert receipt["status"] == "captured"
    assert receipt["videos"][0]["currentTime"] == 2.5
    assert "el.tagName === 'VIDEO'" in scripts[0] and "ALL_VIDEOS" not in scripts[0]
    assert ".slice(0, 1024)" in scripts[0]


def test_video_appearing_during_capture_is_not_reported_absent() -> None:
    empty = {"status": "captured", "videos": []}
    video = {"status": "captured", "videos": [{"currentTime": 0.1}]}
    assert qa_page_state._media_phase_receipt(empty, video, empty, empty)["status"] == (
        "video-visibility-changed-during-capture"
    )


def test_scroll_to_uses_lenis_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_scroll(_session: str, script: str) -> str:
        scripts.append(script)
        return "0"

    monkeypatch.setattr(qa_browser, "_eval_text", record_scroll)

    qa._scroll_to("page", 900)

    assert "window.lenis.scrollTo" in scripts[0]
    assert "immediate: true" in scripts[0]
    assert "window.scrollTo({top: y, behavior: 'instant'})" in scripts[0]


def test_doc_height_includes_lenis_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_height(_session: str, script: str) -> str:
        scripts.append(script)
        return "17504"

    monkeypatch.setattr(qa_browser, "_eval_text", record_height)

    assert qa._doc_height("page") == 17504
    assert "l.limit + innerHeight" in scripts[0]
    assert "l.options.wrapper !== window" in scripts[0]


def test_element_scroll_driver_is_used_without_lenis_scrollto(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_eval(_session: str, script: str) -> str:
        scripts.append(script)
        return "1800"

    monkeypatch.setattr(qa_browser, "_eval_text", record_eval)
    qa._scroll_to("page", 1800)
    assert "scroller.scrollTop = y" in scripts[0]
    assert "el.scrollHeight > el.clientHeight" in scripts[0]
    assert qa._scroll_position("page") == 1800
    assert "return scroller.scrollTop" in scripts[1]


def test_doc_height_considers_virtual_scroll_container(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_eval(_session: str, script: str) -> str:
        scripts.append(script)
        return "42936"

    monkeypatch.setattr(qa_browser, "_eval_text", record_eval)
    assert qa._doc_height("page") == 42936
    assert "scroller ? scroller.scrollHeight : nativeHeight" in scripts[0]
    assert "locomotive.scroll.instance.limit.y" in scripts[0]


def test_locomotive_driver_is_consistent_across_qa_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_eval(_session: str, script: str) -> str:
        scripts.append(script)
        return "1800"

    monkeypatch.setattr(qa_browser, "_eval_text", record_eval)
    qa._scroll_to("page", 1800)
    qa._doc_height("page")
    assert qa._scroll_position("page") == 1800
    assert all("locomotiveRoot" in script for script in scripts)
    assert "locomotive.scrollTo(y, { duration: 0, disableLerp: true })" in scripts[0]
    assert "locomotive.scroll.instance.limit.y" in scripts[1]
    assert "locomotive.scroll.instance.scroll.y" in scripts[2]

# --------------------------------------------------------------------------
# mask painting / GPU rect projection
# --------------------------------------------------------------------------


def test_gpu_rects_for_slice_projects_and_clips_to_viewport() -> None:
    gpu_surfaces = [
        {"selector": "#hero-canvas", "bbox": {"x": 100, "y": 500, "width": 200, "height": 300}}
    ]
    # width == reference width (1440): no scaling, slice starts at scroll=600,
    # so the bbox (500-800 in doc coords) should clip to [0, 200] in the slice.
    rects = qa_compare.gpu_rects_for_slice(
        gpu_surfaces, width=1440, scroll_offset=600, viewport_height=900
    )
    assert rects == [(100, 0, 300, 200)]


def test_gpu_rects_for_slice_scales_for_narrower_width() -> None:
    gpu_surfaces = [{"bbox": {"x": 0, "y": 0, "width": 1440, "height": 100}}]
    rects = qa_compare.gpu_rects_for_slice(gpu_surfaces, width=720, scroll_offset=0, viewport_height=900)
    # scale = 720/1440 = 0.5
    assert rects == [(0, 0, 720, 50)]


def test_gpu_rects_for_slice_drops_offscreen_surfaces() -> None:
    gpu_surfaces = [{"bbox": {"x": 0, "y": 5000, "width": 100, "height": 100}}]
    rects = qa_compare.gpu_rects_for_slice(gpu_surfaces, width=1440, scroll_offset=0, viewport_height=900)
    assert rects == []


def test_gpu_rects_for_slice_ignores_malformed_bbox() -> None:
    gpu_surfaces: list[dict[str, Any]] = [
        {"bbox": "not-a-dict"},
        {"nobbox": True},
        {"bbox": {"x": "nan-ish"}},
    ]
    rects = qa_compare.gpu_rects_for_slice(gpu_surfaces, width=1440, scroll_offset=0, viewport_height=900)
    assert rects == []


def test_paint_mask_paints_identical_rect_on_both_images() -> None:
    ref = Image.new("RGB", (100, 100), (255, 0, 0))
    impl = Image.new("RGB", (100, 100), (0, 255, 0))
    rects = [(10, 10, 50, 50)]
    ref_masked = qa_compare.paint_mask(ref, rects)
    impl_masked = qa_compare.paint_mask(impl, rects)
    ref_arr = np.asarray(ref_masked)
    impl_arr = np.asarray(impl_masked)
    # Inside the masked rect both sides are now identical (mask color).
    assert np.array_equal(ref_arr[15:45, 15:45], impl_arr[15:45, 15:45])
    assert tuple(ref_arr[20, 20]) == qa_compare.MASK_COLOR
    # Outside the mask, original colors are untouched.
    assert tuple(ref_arr[90, 90]) == (255, 0, 0)
    assert tuple(impl_arr[90, 90]) == (0, 255, 0)


def test_paint_mask_no_rects_returns_unmodified_copy() -> None:
    img = Image.new("RGB", (10, 10), (1, 2, 3))
    out = qa_compare.paint_mask(img, [])
    assert np.array_equal(np.asarray(out), np.asarray(img))
    assert out is not img


# --------------------------------------------------------------------------
# pixel diff fraction
# --------------------------------------------------------------------------


def test_pixel_diff_fraction_identical_is_zero() -> None:
    a = np.random.default_rng(0).random((20, 20, 3)).astype(np.float32)
    assert qa_compare.pixel_diff_fraction(a, a.copy()) == 0.0


def test_pixel_diff_fraction_detects_full_mismatch() -> None:
    a = np.zeros((10, 10, 3), dtype=np.float32)
    b = np.ones((10, 10, 3), dtype=np.float32)
    assert qa_compare.pixel_diff_fraction(a, b, threshold=0.1) == 1.0


def test_pixel_diff_fraction_tolerates_small_noise_below_fuzz() -> None:
    rng = np.random.default_rng(1)
    a = rng.random((10, 10, 3)).astype(np.float32) * 0.5
    noise = (rng.random((10, 10, 3)).astype(np.float32) - 0.5) * 0.01
    b = np.clip(a + noise, 0.0, 1.0)
    assert qa_compare.pixel_diff_fraction(a, b, threshold=qa_compare.PIXEL_FUZZ) == 0.0


def test_pixel_diff_fraction_shape_mismatch_raises() -> None:
    a = np.zeros((10, 10, 3), dtype=np.float32)
    b = np.zeros((5, 5, 3), dtype=np.float32)
    try:
        qa_compare.pixel_diff_fraction(a, b)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError on shape mismatch")


# --------------------------------------------------------------------------
# compare_slice (end-to-end on synthetic images, no browser)
# --------------------------------------------------------------------------


def test_compare_slice_identical_images_pass(tmp_path: Path) -> None:
    img = Image.new("RGB", (200, 200), (10, 20, 30))
    result = qa.compare_slice(
        img,
        img,
        gpu_rects=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png",
        impl_out=tmp_path / "impl.png",
        diff_out=tmp_path / "diff.png",
    )
    assert result["pass"] is True
    assert result["diffFraction"] == 0.0
    assert (tmp_path / "ref.png").is_file()
    assert (tmp_path / "impl.png").is_file()
    assert (tmp_path / "diff.png").is_file()


def test_compare_slice_masks_gpu_region_before_diffing(tmp_path: Path) -> None:
    ref = Image.new("RGB", (200, 200), (0, 0, 0))
    impl = Image.new("RGB", (200, 200), (0, 0, 0))
    # Only the GPU region differs (simulates an animating canvas frame delta).
    for x in range(50, 150):
        for y in range(50, 150):
            impl.putpixel((x, y), (255, 255, 255))
    result = qa.compare_slice(
        ref,
        impl,
        gpu_rects=[(40, 40, 160, 160)],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png",
        impl_out=tmp_path / "impl.png",
        diff_out=tmp_path / "diff.png",
    )
    # Masked out -> no diff remains, so this passes despite the raw images
    # being wildly different inside the GPU rect.
    assert result["pass"] is True
    assert result["diffFraction"] == 0.0


def test_compare_slice_unmasked_mismatch_fails(tmp_path: Path) -> None:
    ref = Image.new("RGB", (200, 200), (0, 0, 0))
    impl = Image.new("RGB", (200, 200), (255, 255, 255))
    result = qa.compare_slice(
        ref,
        impl,
        gpu_rects=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png",
        impl_out=tmp_path / "impl.png",
        diff_out=tmp_path / "diff.png",
    )
    assert result["pass"] is False
    assert result["diffFraction"] == 1.0


def test_compare_slice_uses_second_reference_as_bounded_noise_floor(tmp_path: Path) -> None:
    ref = Image.new("RGB", (100, 100), (0, 0, 0))
    refcal = ref.copy()
    impl = ref.copy()
    # Independent captures vary over the same small area. The static 3%
    # threshold would fail, but the measured 4% reference noise floor allows
    # the equivalent clone variance with a narrow margin.
    for image in (refcal, impl):
        for x in range(20):
            for y in range(20):
                image.putpixel((x, y), (255, 255, 255))
    result = qa.compare_slice(
        ref,
        impl,
        calibration_image=refcal,
        gpu_rects=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png",
        impl_out=tmp_path / "impl.png",
        diff_out=tmp_path / "diff.png",
    )
    assert result["selfCalibration"]["pass"] is True
    assert result["effectiveSliceThreshold"] > qa.DEFAULT_SLICE_THRESHOLD
    assert result["pass"] is True
    assert result["widened"] is True
    report = qa.build_report("noise", "https://ref", "http://impl", {
        "1440": {"width": 1440, "pass": True, "heightPass": True,
                 "docHeightRef": 900, "docHeightImpl": 900, "slices": [result],
                 "checks": [], "sections": []},
    }, [])
    assert report["widenedSlices"] == 1
    assert "1 slices passed under widened thresholds" in qa.build_markdown(report)


def test_compare_slice_rejects_unstable_reference_calibration(tmp_path: Path) -> None:
    ref = Image.new("RGB", (100, 100), (0, 0, 0))
    unstable = Image.new("RGB", (100, 100), (255, 255, 255))
    result = qa.compare_slice(
        ref,
        ref,
        calibration_image=unstable,
        gpu_rects=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png",
        impl_out=tmp_path / "impl.png",
        diff_out=tmp_path / "diff.png",
    )
    assert result["selfCalibration"]["pass"] is False
    assert result["pass"] is False
    assert qa_report.slice_measurement_status(result) == "unmeasurable"


def test_rendered_reference_instability_is_unmeasurable() -> None:
    row: dict[str, Any] = {
        "selfCalibration": {"pass": True, "diffFraction": 0.0},
        "rendered": {"selfCalibration": {"pass": False, "diffFraction": 0.31}},
        "pass": False,
    }
    assert qa_report.slice_measurement_status(row) == "unmeasurable"
    assert checker_limits.failed_reference_calibration(row) == row["rendered"]["selfCalibration"]


# --------------------------------------------------------------------------
# height parity
# --------------------------------------------------------------------------


def test_heights_match_within_tolerance() -> None:
    assert qa.heights_match(1000.0, 1030.0) is True  # 3% delta, under 5%
    assert qa.heights_match(1000.0, 1200.0) is False  # 20% delta


def test_heights_match_small_absolute_floor() -> None:
    # 100px ref: 5% would be 5px, but the 24px floor applies.
    assert qa.heights_match(100.0, 120.0) is True
    assert qa.heights_match(100.0, 130.0) is False


def test_heights_match_zero_or_nonfinite_is_unmeasurable() -> None:
    assert qa.heights_match(0.0, 0.0) is False
    assert qa.heights_match(0.0, 500.0) is False
    assert qa.heights_match(float("nan"), float("nan")) is False
    assert qa.heights_match(float("inf"), float("inf")) is False


def test_section_quick_results_attributes_overlapping_slice_evidence() -> None:
    sections = [
        {"index": 0, "slug": "hero", "selector": "#hero", "top": 0, "height": 700},
        {"index": 1, "slug": "story", "selector": "#story", "top": 700, "height": 1000},
    ]
    slices = [
        {"offset": 0, "diffFraction": 0.01, "ssim": 0.99, "pass": True, "diffPath": "d0"},
        {"offset": 900, "diffFraction": 0.08, "ssim": 0.88, "pass": False, "diffPath": "d1"},
    ]
    rows = qa.section_quick_results(sections, slices)
    assert rows[0]["slug"] == "hero" and rows[0]["pass"] is True
    assert rows[1]["slug"] == "story" and rows[1]["pass"] is False
    assert rows[1]["worstOffset"] == 900
    assert rows[1]["diffPath"] == "d1"


def test_section_quick_separates_unstable_reference_from_measured_failure() -> None:
    sections = [
        {"slug": "hero", "top": 0, "height": 800},
        {"slug": "choose", "top": 1200, "height": 700},
    ]
    unstable = {
        "offset": 0, "diffFraction": 0.44, "ssim": 0.75, "pass": False,
        "selfCalibration": {"pass": False, "diffFraction": 0.32, "ssim": 0.8, "path": "refcal.png"},
    }
    stable = {
        "offset": 1200, "diffFraction": 0.30, "ssim": 0.6, "pass": False,
        "selfCalibration": {"pass": True, "diffFraction": 0.0}, "diffPath": "choose-diff.png",
    }
    rows = qa.section_quick_results(sections, [unstable, stable])
    assert rows[0]["status"] == "unmeasurable" and rows[0]["pass"] is False
    assert rows[0]["unmeasurableOffsets"] == [0]
    assert rows[1]["status"] == "fail" and rows[1]["diffPath"] == "choose-diff.png"
    worst = qa_report.worst_slices({"1440": {"width": 1440, "slices": [unstable, stable]}})
    assert [row["offset"] for row in worst] == [1200]
    report = qa.build_report("demo", "https://ref.test", "http://impl.test", {
        "1440": {
            "width": 1440, "pass": False, "docHeightRef": 2000, "docHeightImpl": 2000,
            "slices": [unstable, stable], "sectionQuick": rows, "checks": [], "sections": [],
        }
    }, [])
    markdown = qa.build_markdown(report)
    assert "section-quick hero: UNMEASURABLE — reference unstable" in markdown
    assert "section-quick choose: FAIL" in markdown
    assert "slice offset=0: UNMEASURABLE" in markdown


# --------------------------------------------------------------------------
# recon.json loading / graceful degrade
# --------------------------------------------------------------------------


def test_load_recon_missing_returns_none(tmp_path: Path) -> None:
    assert qa.load_recon(tmp_path) is None


def test_load_recon_malformed_json_returns_none(tmp_path: Path) -> None:
    (tmp_path / "recon.json").write_text("{not valid json", encoding="utf-8")
    assert qa.load_recon(tmp_path) is None


def test_load_recon_reads_valid_file(tmp_path: Path) -> None:
    payload = {"url": "https://example.com", "widths": [1440, 768]}
    (tmp_path / "recon.json").write_text(json.dumps(payload), encoding="utf-8")
    assert qa.load_recon(tmp_path) == payload


def test_resolve_widths_prefers_override() -> None:
    recon = {"widths": [1440, 768, 390]}
    assert qa.resolve_widths(recon, [999]) == [999]


@pytest.mark.parametrize("recon_widths", [[1440], [390], [1440, 768], [999]])
def test_resolve_widths_keeps_final_defaults_despite_targeted_recon(recon_widths: list[int]) -> None:
    assert qa.resolve_widths({"widths": recon_widths}, None) == list(qa.DEFAULT_WIDTHS)


def test_resolve_widths_falls_back_to_defaults_when_no_recon() -> None:
    assert qa.resolve_widths(None, None) == list(qa.DEFAULT_WIDTHS)


def test_resolve_intro_settle_ms_from_recon() -> None:
    assert qa.resolve_intro_settle_ms({"introSettleMs": 2500}) == 2500


def test_resolve_intro_settle_ms_missing_or_invalid() -> None:
    assert qa.resolve_intro_settle_ms(None) is None
    assert qa.resolve_intro_settle_ms({}) is None
    assert qa.resolve_intro_settle_ms({"introSettleMs": -5}) is None
    assert qa.resolve_intro_settle_ms({"introSettleMs": "soon"}) is None


# --------------------------------------------------------------------------
# report assembly
# --------------------------------------------------------------------------


def test_build_report_pass_when_all_widths_and_gpu_pass() -> None:
    width_reports = {
        "1440": {"width": 1440, "pass": True, "slices": [], "docHeightRef": 1, "docHeightImpl": 1}
    }
    gpu_results = [{"selector": "#c", "verdict": "pass"}]
    report = qa.build_report("hero", "https://ref", "http://impl", width_reports, gpu_results)
    assert report["pass"] is True


def test_build_report_fails_when_any_width_fails() -> None:
    width_reports = {
        "1440": {"width": 1440, "pass": True, "slices": []},
        "768": {"width": 768, "pass": False, "slices": []},
    }
    report = qa.build_report("hero", "https://ref", "http://impl", width_reports, [])
    assert report["pass"] is False


def test_build_report_fails_when_gpu_fails() -> None:
    width_reports = {"1440": {"width": 1440, "pass": True, "slices": []}}
    gpu_results = [{"selector": "#c", "verdict": "fail", "reason": "static"}]
    report = qa.build_report("hero", "https://ref", "http://impl", width_reports, gpu_results)
    assert report["pass"] is False


def test_build_report_gpu_skip_does_not_fail_overall() -> None:
    width_reports = {"1440": {"width": 1440, "pass": True, "slices": []}}
    gpu_results = [{"selector": None, "verdict": "skip", "reason": "no selector"}]
    report = qa.build_report("hero", "https://ref", "http://impl", width_reports, gpu_results)
    assert report["pass"] is True


def _opaque_recon(**updates: Any) -> dict[str, Any]:
    return {
        "gpuSurfaces": [],
        "opaqueFrameInspectionStatus": "unresolved",
        "opaqueFrameInspections": [{
            "selector": "iframe.hero-effects", "rect": {"x": 0, "y": 0, "w": 1440, "h": 900},
            "src": "https://effects.test/hero", "classification": "unknown", "evidenceStatus": "unresolved",
            "evidence": {"artifact": "surface-map.json", "surfaceIndex": 0}, **updates,
        }],
    }


@pytest.mark.parametrize("updates", [
    {},
    {"classification": "content"},
    {"classification": "auxiliary"},
    {"classification": "auxiliary", "classificationEvidence": " "},
    {"classification": "auxiliary", "classificationEvidence": True},
    {"classification": "content", "classificationEvidence": "ref/frame-inspection.md",
     "evidenceStatus": "verified"},
    {"classification": "content", "classificationEvidence": "ref/frame-inspection.md",
     "verificationEvidence": ["qa/frame-receipt.json"]},
])
def test_unresolved_opaque_frames_block_empty_gpu_pass(updates: dict[str, Any]) -> None:
    report = qa.build_report("hero", "https://ref", "http://impl", {}, [], recon=_opaque_recon(**updates))
    assert report["pass"] is False
    assert report["opaqueFrames"]["frames"][0]["verdict"] == "incomplete"
    markdown = qa.build_markdown(report)
    assert "overall: FAIL" in markdown
    assert "iframe.hero-effects: incomplete" in markdown


@pytest.mark.parametrize("updates, verdict", [
    ({"classification": "auxiliary", "classificationEvidence": "ref/analytics-frame-inspection.md"}, "skip"),
    ({"classification": "content", "classificationEvidence": ["ref/frame-inspection.md"],
      "evidenceStatus": "verified", "verificationEvidence": ["qa/frame-render.json", "qa/frame-motion.json"]}, "pass"),
])
def test_evidence_backed_frame_resolution_can_pass(updates: dict[str, Any], verdict: str) -> None:
    report = qa.build_report("hero", "https://ref", "http://impl", {}, [], recon=_opaque_recon(**updates))
    assert report["pass"] is True
    assert report["opaqueFrames"]["frames"][0]["verdict"] == verdict


@pytest.mark.parametrize("recon", [
    {"opaqueFrameInspectionStatus": "unknown", "opaqueFrameInspections": []},
    {"opaqueFrameInspectionStatus": "not-required", "opaqueFrameInspections": {}},
    {"opaqueFrameInspectionStatus": "unresolved", "opaqueFrameInspections": []},
    {"opaqueFrameInspectionStatus": "unresolved", "opaqueFrameInspections": [None]},
])
def test_unknown_or_malformed_frame_inventory_is_incomplete(recon: dict[str, Any]) -> None:
    assert qa_report.opaque_frame_summary(recon)["pass"] is False


def test_explicit_no_opaque_frames_has_no_extra_gate() -> None:
    assert qa_report.opaque_frame_summary({"opaqueFrameInspectionStatus": "not-required", "opaqueFrameInspections": []})["pass"] is True
    assert qa_report.opaque_frame_summary(None)["status"] == "not-recorded"


@pytest.mark.parametrize("recon", [None, {"gpuSurfaces": []}])
def test_legacy_frame_scope_warning_is_not_silent(recon: dict[str, Any] | None) -> None:
    report = qa.build_report("hero", "https://ref", "http://impl", {}, [], recon=recon)
    assert report["pass"] is True  # preserve existing no-recon/legacy behavior
    assert report["opaqueFrames"]["status"] == "not-recorded"
    markdown = qa.build_markdown(report)
    assert "opaque frames: not-recorded" in markdown
    assert "frame coverage is not certified" in markdown


def test_worst_slices_sorted_descending_and_limited() -> None:
    width_reports = {
        "1440": {
            "width": 1440,
            "slices": [
                {"offset": 0, "diffFraction": 0.01},
                {"offset": 900, "diffFraction": 0.5},
            ],
        },
        "768": {
            "width": 768,
            "slices": [{"offset": 0, "diffFraction": 0.3}],
        },
    }
    worst = qa_report.worst_slices(width_reports, limit=2)
    assert [row["diffFraction"] for row in worst] == [0.5, 0.3]


def test_worst_slices_skips_failed_captures_with_none_diff() -> None:
    width_reports = {
        "1440": {
            "width": 1440,
            "slices": [{"offset": 0, "diffFraction": None, "reason": "screenshot capture failed"}],
        }
    }
    assert qa_report.worst_slices(width_reports) == []


def test_build_markdown_includes_component_and_status() -> None:
    report = qa.build_report(
        "hero",
        "https://ref",
        "http://impl",
        {"1440": {"width": 1440, "pass": True, "slices": [], "docHeightRef": 100, "docHeightImpl": 100, "sections": []}},
        [],
    )
    md = qa.build_markdown(report)
    assert "hero" in md
    assert "PASS" in md


def _passing_width(width: int) -> dict[str, Any]:
    return {
        "width": width,
        "pass": True,
        "docHeightRef": 900.0,
        "docHeightImpl": 900.0,
        "slices": [],
        "checks": [],
        "sections": [],
        "sectionQuick": [],
    }


@pytest.mark.parametrize("band_override", [None, "none", "1280", "1024,1280,1600"])
def test_responsive_qa_executes_declared_widths_despite_narrow_recon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    band_override: str | None,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    (out / "recon.json").write_text(json.dumps({"widths": [1440]}))
    executed: list[tuple[int, bool]] = []

    def run_width(*args: Any, **kwargs: Any) -> dict[str, Any]:
        executed.append((args[2], kwargs["band"]))
        return _passing_width(args[2])

    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", run_width)
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")

    argv = [
        "https://ref.test/", "http://impl.test/", "demo", "qa",
        "--ref-root", str(tmp_path), "--jobs", "1", "--scope", "responsive",
    ]
    if band_override is not None:
        argv.extend(["--band-widths", band_override])
    rc = qa.main(argv)

    assert rc == 0
    bands = [] if band_override == "none" else [1280] if band_override == "1280" else [1024, 1280, 1600]
    eligible = band_override in (None, "1024,1280,1600")
    assert executed == [(1440, False), (768, False), (390, False)] + [(width, True) for width in bands]
    stem = "fast-qa" if eligible else "fast-qa-iteration"
    report = json.loads((out / f"{stem}.json").read_text())
    assert report["pass"] is True
    assert report["scope"]["mode"] == ("final" if eligible else "iteration")
    assert report["scope"]["acceptanceEligible"] is eligible
    assert report["scope"]["requestedWidths"] == [1440, 768, 390]
    assert report["scope"]["executedWidths"] == [1440, 768, 390] + bands
    assert report["scope"]["bandWidths"] == bands
    assert list(report["widths"]) == [str(width) for width in [1440, 768, 390] + bands]
    if not eligible:
        assert not (out / "fast-qa.json").exists()


def test_targeted_qa_writes_iteration_report_without_overwriting_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    canonical = out / "fast-qa.json"
    canonical.write_text('{"sentinel": true}\n')
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: _passing_width(args[2]))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")

    rc = qa.run_qa(
        "https://ref.test/",
        "http://impl.test/",
        "demo",
        "qa",
        ref_root=tmp_path,
        widths_override=[390],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        band_widths=None,
        jobs=1,
    )

    assert rc == 0
    assert "worstSliceDiff=unmeasured" in capsys.readouterr().out
    assert json.loads(canonical.read_text()) == {"sentinel": True}
    iteration = json.loads((out / "fast-qa-iteration.json").read_text())
    scope = dict(iteration["scope"])
    assert (Path(scope.pop("artifactRoot")) / "fast-qa-iteration.json").is_file()
    assert scope == {
        "mode": "iteration",
        "acceptanceScope": "desktop",
        "requiredWidths": [1440],
        "requiredRenderedWidths": [1440],
        "requiredBandWidths": [],
        "primaryWidth": 1440,
        "acceptanceEligible": False,
        "wholeCloneCertified": False,
        "requiresSeparateChecks": ["full-motion", "interaction", "routes"],
        "requestedWidths": [390],
        "executedWidths": [390],
        "bandWidths": [],
        "completionTier": "PASS",
    }
    assert "does not certify full motion" in (out / "fast-qa-iteration.md").read_text()


def test_run_qa_records_unresolved_frame_failure_without_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    (out / "recon.json").write_text(json.dumps(_opaque_recon()))
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: _passing_width(args[2]))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    rc = qa.run_qa(
        "https://ref.test/", "http://impl.test/", "demo", "qa",
        ref_root=tmp_path, widths_override=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, band_widths=list(qa.DEFAULT_BAND_WIDTHS), jobs=1,
    )
    report = json.loads((out / "fast-qa.json").read_text())
    assert rc == 1
    assert report["pass"] is False
    assert report["gpu"] == []
    assert all(width["pass"] for width in report["widths"].values())
    assert report["opaqueFrames"]["frames"][0]["selector"] == "iframe.hero-effects"
    assert "iframe.hero-effects: incomplete" in (out / "fast-qa.md").read_text()


def test_health_failure_stops_before_visual_sweep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        qa,
        "run_health",
        lambda *args, **kwargs: {"checks": [{"name": "reachable", "pass": False}], "pass": False},
    )
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: pytest.fail("visual sweep must not run"))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")

    rc = qa.run_qa(
        "https://ref.test/",
        "http://impl.test/",
        "demo",
        "qa",
        ref_root=tmp_path,
        widths_override=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        band_widths=list(qa.DEFAULT_BAND_WIDTHS),
        jobs=1,
    )

    assert rc == 1
    report = json.loads((tmp_path / "demo" / "fast-qa.json").read_text())
    assert report["pass"] is False
    assert report["widths"] == {}
    assert report["scope"]["acceptanceEligible"] is True


def test_live_reference_gpu_fails_when_liveness_probe_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    wrapper = out / "init-wrapper.js"
    wrapper.write_text("// probe")
    (out / "recon.json").write_text(
        json.dumps(
            {
                "widths": [390],
                "artifacts": {"initWrapper": str(wrapper)},
                "gpuSurfaces": [
                    {
                        "selector": "canvas.hero",
                        "contextType": "WEBGL2",
                        "bbox": {"x": 0, "y": 0, "width": 100, "height": 100},
                    }
                ],
            }
        )
    )
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: _passing_width(args[2]))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    monkeypatch.setattr(qa, "impl_gpu_surfaces", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        qa,
        "check_gpu_surface",
        lambda *args, **kwargs: {
            "selector": "canvas.hero", "verdict": "pass", "reason": "frames match",
            "captureScrollY": 0, "liveReferenceRect": {"x": 0, "y": 0, "width": 100, "height": 100},
        },
    )

    rc = qa.run_qa(
        "https://ref.test/",
        "http://impl.test/",
        "demo",
        "qa",
        ref_root=tmp_path,
        widths_override=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        band_widths=list(qa.DEFAULT_BAND_WIDTHS),
        jobs=1,
    )

    assert rc == 1
    gpu = json.loads((out / "fast-qa.json").read_text())["gpu"][0]
    assert gpu["verdict"] == "fail"
    assert gpu["implLive"] is False
    assert "liveness probe failed" in gpu["reason"]


def test_unreachable_reference_gpu_crop_stays_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    wrapper = out / "init-wrapper.js"
    wrapper.write_text("// probe")
    (out / "recon.json").write_text(json.dumps({
        "artifacts": {"initWrapper": str(wrapper)},
        "gpuSurfaces": [{"selector": "canvas.footer", "contextType": "WEBGL2",
                         "bbox": {"x": 0, "y": 2000, "width": 1440, "height": 900}}],
    }))
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: _passing_width(args[2]))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    monkeypatch.setattr(qa, "impl_gpu_surfaces", lambda *args, **kwargs: pytest.fail("must not probe impl"))
    monkeypatch.setattr(qa, "check_gpu_surface", lambda *args, **kwargs: {
        "selector": "canvas.footer", "verdict": "incomplete",
        "reason": "reference target not reached", "captureScrollY": 1850,
        "liveReferenceRect": {"x": 0, "y": 1060, "width": 1440, "height": 900},
    })
    rc = qa.run_qa(
        "https://ref.test/", "http://impl.test/", "demo", "qa", ref_root=tmp_path,
        widths_override=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, band_widths=list(qa.DEFAULT_BAND_WIDTHS), jobs=1,
    )
    assert rc == 1
    gpu = json.loads((out / "fast-qa.json").read_text())["gpu"][0]
    assert gpu["verdict"] == "incomplete"
    assert gpu["implLive"] is None
    assert gpu["reason"] == "reference target not reached"


# --------------------------------------------------------------------------
# section_height_report (mocks the agent-browser eval helpers)
# --------------------------------------------------------------------------


def test_section_height_report_pass_and_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    heights = {
        ("ref-sess", "#a"): 500.0,
        ("impl-sess", "#a"): 505.0,
        ("ref-sess", "#b"): 300.0,
        ("impl-sess", "#b"): 900.0,
    }

    def fake_exists(session: str, selector: str) -> bool:
        return True

    def fake_height(session: str, selector: str) -> float:
        return heights[(session, selector)]

    monkeypatch.setattr(qa, "_selector_exists", fake_exists)
    monkeypatch.setattr(qa, "_element_height", fake_height)

    sections = [
        {"slug": "a", "selector": "#a"},
        {"slug": "b", "selector": "#b"},
    ]
    rows = qa.section_height_report("ref-sess", "impl-sess", sections)
    assert rows[0]["status"] == "pass"
    assert rows[1]["status"] == "fail"


def test_section_height_report_missing_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa, "_selector_exists", lambda session, selector: False)
    rows = qa.section_height_report("ref-sess", "impl-sess", [{"slug": "a", "selector": "#missing"}])
    assert rows[0]["status"] == "missing"


def test_section_height_report_no_selector_recorded() -> None:
    rows = qa.section_height_report("ref-sess", "impl-sess", [{"slug": "a", "selector": None}])
    assert rows[0]["status"] == "skip"


# --------------------------------------------------------------------------
# intro settle: recon delay is followed by live readiness observations
# --------------------------------------------------------------------------


def test_wait_intro_settle_observes_readiness_after_recon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    probes: list[str] = []
    def evaluate(_session: str, script: str) -> str:
        probes.append(script)
        return '{"ready":true,"overlays":[]}'
    monkeypatch.setattr(qa_browser, "_eval_text", evaluate)
    monkeypatch.setattr(qa_browser, "_screenshot", lambda *_a: pytest.fail("stable pixels are not readiness"))
    slept: list[float] = []
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: slept.append(seconds))
    assert qa.wait_intro_settle("sess", tmp_path, settle_ms=1200) is True
    assert slept == [1.2, .3]
    assert len(probes) == 2


def test_wait_intro_settle_requires_two_clear_observations(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    samples = iter([False, True, False, True, True])
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: json.dumps({"ready": next(samples), "overlays": []}))
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    assert qa.wait_intro_settle("sess", tmp_path, settle_ms=None) is True
    receipt = json.loads((tmp_path / "intro-readiness.json").read_text())
    assert len(receipt["observations"]) == 5


@pytest.mark.parametrize("contents", ["{corrupt", "[]", "null"])
def test_corrupt_motion_receipt_is_unmeasurable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contents: str,
) -> None:
    from ui_clone.fast import qa_content, qa_motion

    (tmp_path / "motion.json").write_text(contents, encoding="utf-8")
    monkeypatch.setattr(qa_motion, "run_motion_checks", lambda *_a, **_k: [
        {"name": "transition-fires", "pass": True, "detail": "no CSS transitions recorded on ref"},
    ])
    monkeypatch.setattr(qa_content, "run_content_checks", lambda *_a, **_k: [])
    rows = qa.run_page_checks("ref", "impl", width=1440, ref_root=tmp_path, recon=None)
    transition = next(row for row in rows if row["name"] == "transition-fires")
    assert transition["pass"] is False and transition["status"] == "unmeasurable"


def test_incomplete_completion_never_keeps_pass_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa_report.motion_receipts, "final_completion", lambda *_a: {
        "tier": "INCOMPLETE", "incompleteReasons": ["applicable splash failed"],
    })
    report = {"component": "story", "pass": True, "widths": {}, "verdict": "PASS"}
    qa.refresh_completion(report, tmp_path)
    assert report["pass"] is True
    assert report["verdict"] != "PASS"
    assert "overall: INCOMPLETE" in qa.build_markdown(report)


def test_build_report_labels_applicable_missing_splash_incomplete(tmp_path: Path) -> None:
    (tmp_path / "motion.json").write_text(
        json.dumps({"loadLifecycle": {"hasTransientOverlay": True}}), encoding="utf-8",
    )
    width = {"width": 1440, "pass": True, "heightPass": True,
             "docHeightRef": 900, "docHeightImpl": 900, "slices": [], "checks": [], "sections": []}
    report = qa.build_report("story", "https://ref", "http://impl", {"1440": width}, [],
                             health={"pass": True, "checks": []}, ref_dir=tmp_path)
    assert report["pass"] is True
    assert report["completion"]["tier"] == "INCOMPLETE"
    assert report["verdict"] == "INCOMPLETE"
    assert "overall: INCOMPLETE" in qa.build_markdown(report)


@pytest.mark.parametrize("mode", ["same", "near_same", "sparse_distinct", "distinct", "two_same", "flat_short", "no_picture"])
def test_run_width_repeated_slices_guard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str,
) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda _s: 390)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa, "_doc_height", lambda _s: 900.0 if mode == "flat_short" else
                        2700.0 if mode in ("near_same", "sparse_distinct") else 6773.0)
    monkeypatch.setattr(qa, "_scroll_driver", lambda _s: {"kind": "window"})
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *_a: False)
    monkeypatch.setattr(qa, "run_page_checks", lambda *_a, **_k: [])
    positions: dict[str, float] = {}
    def scroll(session: str, offset: int) -> None:
        height = qa._doc_height(session)
        positions[session] = min(offset, max(0.0, height - qa.DEFAULT_VIEWPORT_HEIGHT))
    monkeypatch.setattr(qa, "_scroll_to", scroll)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: positions[session])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *_a, **_k: 0.0)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    graded: list[int] = []
    monkeypatch.setattr(qa, "run_independent_calibration", lambda _s, slices, **_k: graded.append(len(slices)))
    monkeypatch.setattr(qa, "run_rendered_reload_calibration", lambda *_a, **_k: None)

    def capture(_ref: str, _impl: str, offset: int, **kwargs: Any) -> dict[str, Any]:
        index = offset // 900
        if mode == "no_picture" and index == 3:
            return {"pass": False, "status": "unmeasurable", "reason": "looping-video duration mismatch"}
        slice_dir = kwargs["slice_dir"]
        slice_dir.mkdir(parents=True, exist_ok=True)
        ref = slice_dir / f"dom-{offset:06d}-ref.png"
        impl = slice_dir / f"dom-{offset:06d}-impl.png"
        if mode in ("near_same", "sparse_distinct"):
            image = Image.new("RGB", (64, 64), "white")
            image.putpixel((index, index), (254, 254, 254) if mode == "near_same" else (0, 0, 0))
        else:
            value = 0 if mode in ("same", "flat_short") or (mode == "two_same" and index < 2) else index
            image = Image.new("RGB", (8, 8), (value, 20, 30))
        image.save(ref)
        image.save(impl)
        return {"pass": True, "diffFraction": 0.0, "ssim": 1.0,
                "refPath": str(ref), "implPath": str(impl)}

    monkeypatch.setattr(qa, "capture_and_compare_slice", capture)
    width = qa.run_width("ref", "impl", 390, ref_url="https://ref", impl_url="http://impl",
                         ref_root=tmp_path, recon=None, intro_settle_ms=None,
                         slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
                         ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD)
    report = qa.build_report("modal", "https://ref", "http://impl", {"390": width}, [])
    # A slice without a picture leaves the other slices open to the check for random content.
    assert len(graded) == (0 if mode in ("same", "near_same") else 1)
    if mode == "no_picture":
        assert width["pass"] is False and width["scrollIssueCode"] == "slice-evidence-unreadable"
    elif mode == "same":
        assert width["pass"] is False and width["scrollStatus"] == "unmeasurable"
        assert width["scrollIssueCode"] == "repeated-slices"
        assert "8 slices are pixel-identical" in width["scrollIssue"]
        assert report["completion"]["tier"] == "INCOMPLETE"
    elif mode == "near_same":
        assert [row["offset"] for row in width["slices"]] == [0, 900, 1800]
        assert width["pass"] is False and width["scrollStatus"] == "unmeasurable"
        assert width["scrollIssueCode"] == "repeated-slices"
        assert "3 slices are perceptually identical" in width["scrollIssue"]
        assert report["completion"]["tier"] == "INCOMPLETE"
    else:
        assert width["pass"] is True and width["scrollStatus"] == "measured"


def test_repeated_slice_guard_fails_closed_on_missing_image() -> None:
    rows = [{"offset": offset, "refPath": "/missing.png", "implPath": "/missing.png"}
            for offset in (0, 900, 1800)]
    code, detail = qa.repeated_slice_issue(rows, 4000.0)
    assert code == "slice-evidence-unreadable"
    assert detail is not None and "unreadable refPath" in detail


def test_a_slice_without_a_picture_gives_the_reason_of_the_slice() -> None:
    rows: list[dict[str, Any]] = [{"offset": offset, "reason": "quantized video frame not confirmed"} for offset in (0, 900, 1800)]
    assert qa.repeated_slice_issue(rows, 4000.0) == (
        "slice-evidence-unreadable", "no picture of scroll slice 0: quantized video frame not confirmed")


# --------------------------------------------------------------------------
# graceful no-recon path through run_width's pieces
# --------------------------------------------------------------------------


def test_run_width_without_recon_skips_sections_and_gpu(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Fully mock the agent-browser boundary so run_width exercises only its
    # own control flow (recon=None -> no sections, no GPU rects).
    monkeypatch.setattr(qa_browser, "_set_viewport", lambda *a, **k: None)
    monkeypatch.setattr(qa_browser, "_open", lambda *a, **k: None)
    monkeypatch.setattr(qa_browser, "_reload", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda session, selectors: [])
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: False)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(
        qa_page_state,
        "normalize_perpetual_dom_animations",
        lambda session: {"found": 0, "normalized": 0, "ok": True},
    )
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: 0.0)

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1440, 900), (5, 5, 5)).save(path)
        return True

    monkeypatch.setattr(qa_page_state, "_screenshot", fake_screenshot)

    report = qa.run_width(
        "ref-sess",
        "impl-sess",
        1440,
        ref_url="https://ref",
        impl_url="http://impl",
        ref_root=tmp_path,
        recon=None,
        intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert report["sections"] == []
    assert report["pass"] is True
    assert len(report["slices"]) == 1  # single 900px-tall page -> one slice


def test_run_width_stops_when_virtual_scroll_does_not_advance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda _session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a: None)
    monkeypatch.setattr(qa, "_doc_height", lambda _session: 42936.0)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a: False)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "_scroll_to", lambda *a: None)
    monkeypatch.setattr(qa, "_scroll_position", lambda _session: 0.0)
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa.time, "sleep", lambda _seconds: None)
    captures: list[int] = []

    def capture(*_args: Any, **kwargs: Any) -> dict[str, Any]:
        captures.append(kwargs["offset"] if "offset" in kwargs else _args[2])
        return {"pass": True}

    monkeypatch.setattr(qa, "capture_and_compare_slice", capture)
    result = qa.run_width(
        "ref", "impl", 1440, ref_url="https://ref", impl_url="http://impl",
        ref_root=tmp_path, recon=None, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert result["pass"] is False
    assert result["scrollStatus"] == "unmeasurable"
    assert captures == [0]
    assert "reference did not reach" in result["scrollIssue"]


def test_observed_section_extent_requires_multiple_lower_content_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sections = [{"selector": "section.hero"}, {"selector": "section.slider"}, {"selector": "section.form"}]
    monkeypatch.setattr(qa, "_eval_text", lambda _session, _script: json.dumps([
        {"selector": "section.hero", "top": 0, "bottom": 1545},
        {"selector": "section.slider", "top": 1545, "bottom": 2402},
        {"selector": "section.form", "top": 4562, "bottom": 5462},
    ]))
    coverage = qa.observed_section_extent("ref", sections, 900)
    assert coverage == {
        "driverHeight": 900,
        "observedContentExtent": 5462.0,
        "uncoveredSelectors": ["section.slider", "section.form"],
    }
    assert qa.observed_section_extent("ref", sections, 5500) is None
    monkeypatch.setattr(qa, "_eval_text", lambda _session, _script: json.dumps([
        {"selector": "section.slider", "top": 1545, "bottom": 2402},
    ]))
    assert qa.observed_section_extent("ref", sections, 900) is None


def test_observed_section_extent_ignores_hidden_ancestor_in_executable_js(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scripts: list[str] = []

    def capture_script(_session: str, script: str) -> str:
        scripts.append(script)
        return "[]"

    monkeypatch.setattr(qa, "_eval_text", capture_script)
    qa.observed_section_extent("ref", [{"selector": "#first"}, {"selector": "#second"}], 900)
    setup = """
const hiddenParent = {parentElement: null, hidden: false, inert: true, getAttribute: () => 'true'};
function section(top) { return {
  parentElement: hiddenParent, hidden: false, inert: false, tagName: 'SECTION',
  getAttribute: () => null, querySelector: () => null,
  getBoundingClientRect: () => ({top, bottom: top + 400, left: 0, right: 390, width: 390, height: 400})
}; }
const nodes = {'#first': section(1500), '#second': section(2400)};
global.document = {querySelector: selector => nodes[selector]};
global.innerWidth = 390;
let ancestorOpacity = '0';
global.getComputedStyle = node => ({display: 'block', visibility: 'visible',
  opacity: node === hiddenParent ? ancestorOpacity : '1', position: 'static'});
console.log(eval(process.argv[1]));
ancestorOpacity = '1';
console.log(eval(process.argv[1]));
"""
    completed = subprocess.run(["node", "-e", setup, scripts[0]], capture_output=True, text=True, check=True)
    hidden_rows, visible_rows = (json.loads(line) for line in completed.stdout.splitlines())
    assert hidden_rows == []
    assert [row["selector"] for row in visible_rows] == ["#first", "#second"]


def test_run_width_marks_uncovered_virtual_content_without_erasing_top_slice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda _session: 390)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a: None)
    monkeypatch.setattr(qa, "_doc_height", lambda _session: 900.0)
    monkeypatch.setattr(qa, "observed_section_extent", lambda *a: {
        "driverHeight": 900.0,
        "observedContentExtent": 5462.0,
        "uncoveredSelectors": ["section.slider", "section.form"],
    })
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a: False)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "_scroll_to", lambda *a: None)
    monkeypatch.setattr(qa, "_scroll_position", lambda _session: 0.0)
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(qa, "capture_and_compare_slice", lambda *a, **k: {"pass": True, "diffFraction": 0.0})
    result = qa.run_width(
        "ref", "impl", 390, ref_url="https://ref", impl_url="http://impl",
        ref_root=tmp_path, recon={"sections": [{"selector": "section.slider"}]},
        intro_settle_ms=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert result["heightPass"] is True
    assert result["slices"][0]["pass"] is True
    assert result["scrollStatus"] == "unmeasurable"
    assert result["scrollCoverage"]["measuredOffsets"] == [0]
    assert result["pass"] is False


def test_scroll_coverage_lists_only_captured_offsets_after_driver_stalls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda _session: 390)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a: None)
    monkeypatch.setattr(qa, "_doc_height", lambda _session: 2700.0)
    monkeypatch.setattr(qa, "observed_section_extent", lambda *a: {
        "driverHeight": 2700.0, "observedContentExtent": 5000.0, "uncoveredSelectors": ["section.lower"],
    })
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a: False)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "_scroll_to", lambda *a: None)
    monkeypatch.setattr(qa, "_scroll_position", lambda _session: 0.0)
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(qa, "capture_and_compare_slice", lambda *a, **k: {"pass": True})
    result = qa.run_width(
        "ref", "impl", 390, ref_url="https://ref", impl_url="http://impl",
        ref_root=tmp_path, recon={"sections": [{"selector": "section.lower"}]},
        intro_settle_ms=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert result["scrollCoverage"]["measuredOffsets"] == [0]
    assert "reference did not reach" in result["scrollIssue"]


def test_section_quick_keeps_uncovered_and_partial_sections() -> None:
    sections = [
        {"selector": "section.hero", "top": 0, "height": 1545},
        {"selector": "section.form", "top": 4562, "height": 900},
    ]
    rows = qa.section_quick_results(sections, [{"offset": 0, "pass": True, "diffFraction": 0.01, "ssim": 0.99}])
    assert rows[0]["coverage"] == "partial"
    assert rows[1]["coverage"] == "none"
    assert rows[1]["status"] == "unmeasurable"
    assert rows[1]["sliceCount"] == 0
    assert rows[1]["worstDiffFraction"] is None


def test_check_gpu_surface_is_incomplete_without_selector(tmp_path: Path) -> None:
    result = qa.check_gpu_surface(
        "ref-sess", "impl-sess", {"bbox": {}}, tmp_path, ref_url="https://ref", impl_url="http://impl"
    )
    assert result["verdict"] == "incomplete"


def test_check_gpu_surface_compares_the_region_not_the_selector(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A clone's canvas rarely keeps the original selector path; the check
    crops the same screen region on both sides instead of requiring it."""
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "gpu_sample_context", lambda _s: {
        "status": "observed", "hidden": False, "visibilityState": "visible",
    })
    monkeypatch.setattr(qa_gpu, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)

    def no_selector_gate(*_a: object) -> bool:
        raise AssertionError("selector must not gate the check")

    monkeypatch.setattr(qa, "_selector_exists", no_selector_gate)

    def fake_frames(session: str, out_dir: Path, *, count: int, window_s: float) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        for i in range(count):
            path = out_dir / f"frame-{i:02d}.png"
            Image.new("RGB", (1440, 900), (10 * i, 40, 200)).save(path)
            paths.append(path)
        return paths

    monkeypatch.setattr(qa_gpu, "capture_motion_frames", fake_frames)
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *args: {"x": 0, "y": 0, "width": 1440, "height": 600})
    surface = {
        "selector": "#hero-canvas",
        "bbox": {"x": 0, "y": 0, "width": 1440, "height": 600},
        "fixed": True,
        "range": {"top": 0, "bottom": 2000},
    }
    result = qa.check_gpu_surface(
        "ref-sess", "impl-sess", surface, tmp_path, ref_url="https://ref", impl_url="http://impl"
    )
    assert result["verdict"] in {"pass", "fail"}
    crops = sorted((tmp_path / "gpu").rglob("*-crop.png"))
    assert crops
    with Image.open(crops[0]) as crop:
        assert crop.size == (1440, 600)


def test_fixed_surface_is_masked_across_its_section() -> None:
    surface = {
        "bbox": {"x": 0, "y": 0, "width": 1440, "height": 633},
        "fixed": True,
        "range": {"top": 0, "bottom": 2700},
    }
    inside = qa_compare.gpu_rects_for_slice([surface], width=1440, scroll_offset=1800, viewport_height=900)
    outside = qa_compare.gpu_rects_for_slice([surface], width=1440, scroll_offset=2700, viewport_height=900)
    assert inside == [(0, 0, 1440, 633)]
    assert outside == []


def test_align_reference_variant_reloads_until_theme_matches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The reference picks a random theme per load; reload it until it shows
    the implementation's theme instead of failing a faithful clone."""
    loads = iter([(255, 161, 34), (255, 103, 107), (52, 146, 255)])
    current: dict[str, tuple[int, int, int]] = {"ref": next(loads)}
    reloads: list[str] = []

    def fake_reload(session: str) -> None:
        reloads.append(session)
        current["ref"] = next(loads)

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        color = (52, 146, 255) if session == "impl" else current["ref"]
        Image.new("RGB", (64, 40), color).save(path)
        return True

    monkeypatch.setattr(qa_browser, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_browser, "_reload", fake_reload)
    monkeypatch.setattr(qa_browser, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    result = qa.align_reference_variant("ref", "impl", tmp_path, 0)
    assert result["aligned"] is True
    assert result["reloads"] == 2
    assert reloads == ["ref", "ref"]


def test_variants_flag_reads_recon() -> None:
    assert qa.has_reference_variants({"referenceVariants": {"distinct": 3}})
    assert not qa.has_reference_variants({"referenceVariants": {"distinct": 1}})
    assert not qa.has_reference_variants(None)


def test_missing_section_selector_does_not_fail_width(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda session, selectors: [])
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: False)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: 0.0)
    monkeypatch.setattr(
        qa_page_state,
        "normalize_perpetual_dom_animations",
        lambda session: {"found": 0, "normalized": 0, "ok": True},
    )
    monkeypatch.setattr(
        qa, "section_height_report", lambda ref, impl, sections: [{"slug": "hero", "status": "missing"}]
    )

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1440, 900), (5, 5, 5)).save(path)
        return True

    monkeypatch.setattr(qa_page_state, "_screenshot", fake_screenshot)
    report = qa.run_width(
        "ref-sess",
        "impl-sess",
        1440,
        ref_url="https://ref",
        impl_url="http://impl",
        ref_root=tmp_path,
        recon={"sections": [{"slug": "hero", "selector": "section.hero"}]},
        intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert report["pass"] is True


def test_slice_checks_dom_layer_and_rendered_canvas_separately(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Canvas-drawn content must not vanish from QA: the DOM layer is diffed
    with canvases hidden, and the rendered slice is checked loosely when a
    canvas is on screen. A clone whose canvas shows something else fails."""
    state: dict[str, bool] = {"hidden": False}

    def fake_hidden(session: str, hidden: bool) -> None:
        state["hidden"] = hidden

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        color = (255, 255, 255)
        if not state["hidden"]:
            # Canvas content fills the slice; same shape, different hue.
            color = (255, 120, 0) if session == "ref" else (20, 40, 160)
        Image.new("RGB", (200, 100), color).save(path)
        return True

    monkeypatch.setattr(qa_slice, "set_gpu_hidden", fake_hidden)
    monkeypatch.setattr(qa_page_state, "_screenshot", fake_screenshot)
    media_calls = {"ref": 0, "impl": 0}

    def fake_video(session: str) -> dict[str, Any]:
        media_calls[session] += 1
        return {"status": "captured", "videos": [{"src": "clip.mp4", "currentTime": media_calls[session]}]}

    monkeypatch.setattr(qa_slice, "_visible_video_state", fake_video)
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda session, selectors: [(0, 0, 200, 100)])
    monkeypatch.setattr(
        qa_page_state,
        "normalize_perpetual_dom_animations",
        lambda session: {"found": 0, "normalized": 0, "ok": True},
    )
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=200, slice_dir=tmp_path, toggle=True, gpu_selectors=[], gpu_surfaces=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert row["layer"] == "dom"
    assert row["diffFraction"] == 0.0
    assert row["rendered"]["pass"] is False
    assert row["pass"] is False
    assert row["rendered"]["mediaPhase"]["refBefore"]["videos"][0]["currentTime"] == 1
    assert row["mediaPhase"]["refBefore"]["videos"][0]["currentTime"] == 3


def test_unaligned_variant_makes_palette_inconclusive(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: 0.0)
    monkeypatch.setattr(
        qa, "align_reference_variant", lambda *a, **k: {"aligned": False, "reloads": 10, "distance": 95.0}
    )
    seen: dict[str, Any] = {}

    def fake_slice(*a: object, **k: Any) -> dict[str, Any]:
        seen["palette_check"] = k["palette_check"]
        return {"diffFraction": 0.0, "ssim": 1.0, "pass": True}

    monkeypatch.setattr(qa, "capture_and_compare_slice", fake_slice)
    report = qa.run_width(
        "ref-sess", "impl-sess", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon={"referenceVariants": {"distinct": 2, "palettes": []}}, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert seen["palette_check"] is False
    assert report["referenceVariant"]["paletteInconclusive"] is True


def test_align_rejects_a_neighbouring_theme(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Orange (#FF9921) and pink (#FF6878) FEConf heroes sit ~46 Lab units
    apart; alignment must keep reloading instead of accepting the wrong one."""
    loads = iter([(255, 153, 33), (255, 104, 120)])
    current = {"ref": next(loads)}

    def fake_reload(session: str) -> None:
        current["ref"] = next(loads)

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        color = (255, 106, 120) if session == "impl" else current["ref"]
        Image.new("RGB", (64, 40), color).save(path)
        return True

    monkeypatch.setattr(qa_browser, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_browser, "_reload", fake_reload)
    monkeypatch.setattr(qa_browser, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    result = qa.align_reference_variant("ref", "impl", tmp_path, 0)
    assert result["aligned"] is True
    assert result["reloads"] == 1


def test_dom_strategy_labels_captured_markup(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "site.html").write_text("<div>" + "x" * 20_000 + "</div>")
    (src / "App.tsx").write_text(
        "import siteHtml from './site.html?raw'\n"
        "export default () => <div dangerouslySetInnerHTML={{ __html: siteHtml }} />\n"
    )
    result = qa.detect_dom_strategy(tmp_path)
    assert result["strategy"] == "captured-markup"
    assert result["injectedBy"] == ["src/App.tsx"]
    assert "captured markup" in qa.build_markdown({"component": "c", "domStrategy": result, "widths": {}})


def test_dom_strategy_labels_captured_root_index_without_injector(tmp_path: Path) -> None:
    captured_body = "".join(f"<div><span>item {index}</span></div>" for index in range(30))
    (tmp_path / "index.html").write_text(
        "<html><head><style>" + "x" * 12_000 + "</style></head><body>"
        + captured_body + "<div id='app'></div></body></html>"
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "App.tsx").write_text("export default () => <div />")
    assert qa.detect_dom_strategy(tmp_path) == {
        "strategy": "captured-markup", "markup": ["index.html"],
    }


@pytest.mark.parametrize(("case", "strategy"), [("authored", "components"), ("other-words", "unknown"), ("stored-markup", "unknown")])
def test_dom_strategy_of_a_prerendered_page_follows_its_source(tmp_path: Path, case: str, strategy: str) -> None:
    words = [first + second for first in ("river", "lodge", "stone", "cloud", "amber") for second in ("light", "field", "house", "waters", "grove")]
    (tmp_path / "dist").mkdir()
    (tmp_path / "src").mkdir()
    rows = "".join(f"<section><p>{word}</p></section>" for word in words)
    (tmp_path / "dist" / "index.html").write_text("<html><body>" + rows * 20 + "</body></html>")
    written = rows if case == "authored" else "<section><p>nothing</p></section>" * 25
    (tmp_path / "src" / "App.tsx").write_text(f"export default () => <main>{written}</main>")
    if case == "stored-markup":
        (tmp_path / "src" / "page.ts").write_text("export const page = `" + rows + "`")
    assert qa.detect_dom_strategy(tmp_path)["strategy"] == strategy


def test_dom_strategy_distinguishes_built_html_from_authored_source(tmp_path: Path) -> None:
    (tmp_path / "dist").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "entry.ts").write_text("export function attach() {}")
    page = "<html><body>" + "<section>content</section>" * 500 + "</body></html>"
    (tmp_path / "dist" / "index.html").write_text(page)
    result = qa.detect_dom_strategy(tmp_path)
    assert result == {"strategy": "unknown", "builtMarkup": ["dist/index.html"]}
    report = qa.build_markdown({"component": "c", "domStrategy": result, "widths": {}})
    assert "DOM strategy: unknown" in report
    (tmp_path / "index.html").write_text(page)
    result = qa.detect_dom_strategy(tmp_path)
    assert result == {"strategy": "captured-markup", "markup": ["index.html"]}
    report = qa.build_markdown({"component": "c", "domStrategy": result, "widths": {}})
    assert "captured markup in index.html" in report
    assert "injected" not in report


def test_dom_strategy_ignores_inert_built_markup(tmp_path: Path) -> None:
    (tmp_path / "dist").mkdir()
    fake = "<body>" + "<section>content</section>" * 500 + "</body>"
    (tmp_path / "dist" / "index.html").write_text(
        f"<html><head><script>const tpl = '{fake}';</script></head>"
        f"<body><!--{fake}--><div id='app'></div></body></html>"
    )
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}


def test_dom_strategy_ignores_large_css_in_empty_root_shell(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(
        "<html><head><style>" + "x" * 12_000 + "</style></head><body><div id='app'></div></body></html>"
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "App.tsx").write_text("export default () => <div />")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}


def test_dom_strategy_labels_public_fetched_markup(tmp_path: Path) -> None:
    src = tmp_path / "src"
    public = tmp_path / "public"
    src.mkdir()
    public.mkdir()
    (public / "captured.html").write_text("<main>" + "x" * 20_000 + "</main>")
    (src / "App.tsx").write_text(
        "fetch('/captured.html').then(r => r.text()).then(html => "
        "<div dangerouslySetInnerHTML={{__html: html}} />)"
    )
    result = qa.detect_dom_strategy(tmp_path)
    assert result == {
        "strategy": "captured-markup",
        "injectedBy": ["src/App.tsx"],
        "markup": ["public/captured.html"],
    }


def test_dom_strategy_labels_json_stored_captured_markup(tmp_path: Path) -> None:
    src = tmp_path / "src"
    public = tmp_path / "public"
    src.mkdir()
    public.mkdir()
    (public / "page-1440.json").write_text(json.dumps({
        "height": 30000,
        "html": "<main>" + "<section><p>Joby</p></section>" * 500 + "</main>",
    }))
    (src / "main.jsx").write_text(
        "fetch('/page-1440.json').then(r => r.json()).then(page => "
        "root.render(<div dangerouslySetInnerHTML={{__html: page.html}} />))"
    )
    result = qa.detect_dom_strategy(tmp_path)
    assert result == {
        "strategy": "captured-markup",
        "injectedBy": ["src/main.jsx"],
        "markup": ["public/page-1440.json"],
    }


def test_dom_strategy_does_not_treat_large_motion_json_as_markup(tmp_path: Path) -> None:
    src = tmp_path / "src"
    public = tmp_path / "public"
    src.mkdir()
    public.mkdir()
    (public / "motion.json").write_text(json.dumps({"frames": [1] * 20_000}))
    (src / "App.tsx").write_text(
        "const App = () => <div dangerouslySetInnerHTML={{__html: payload}} />"
    )
    assert qa.detect_dom_strategy(tmp_path) == {
        "strategy": "unknown", "injectedBy": ["src/App.tsx"],
    }
    report = qa.build_markdown({"component": "c", "domStrategy": qa.detect_dom_strategy(tmp_path), "widths": {}})
    assert "unknown — src/App.tsx sets HTML from a string" in report


def test_dom_strategy_components_and_unknown(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "Hero.tsx").write_text("export const Hero = () => <section>Hi</section>\n")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}
    assert qa.detect_dom_strategy(None) == {"strategy": "unknown"}
    report = qa.build_markdown({"component": "c", "domStrategy": {"strategy": "components"}, "widths": {}})
    assert "found only when a source comment says so" in report


def test_dom_strategy_reads_a_declared_capture_converted_to_components(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "About.tsx").write_text("// Captured markup of the About region.\nexport const About = () => <section />\n")
    (src / "Nav.tsx").write_text("export const Nav = () => <nav />\n// Captured markup is not used here.\n")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "captured-markup", "markup": ["src/About.tsx"]}


def test_gpu_liveness_rejects_dead_canvas_over_a_shader() -> None:
    """2024.feconf.kr's clone kept the captured three.js canvases but drew the
    sun with CSS; frame checks passed. A live context must cover the region."""
    ref = {"contextType": "WEBGL2", "bbox": {"x": 0, "y": 420, "width": 1440, "height": 1718}}
    dead = [{"surface": "CANVAS_UNKNOWN", "rect": {"x": 0, "y": 420, "w": 1440, "h": 1718}}]
    live, why = qa_gpu.gpu_liveness(ref, dead)
    assert live is False
    assert "CANVAS_UNKNOWN" in why
    ok, _ = qa_gpu.gpu_liveness(ref, [{"surface": "WEBGL2", "rect": {"x": 0, "y": 500, "w": 1440, "h": 1600}}])
    assert ok is True


def test_gpu_liveness_ignores_far_canvases_and_2d_references() -> None:
    ref = {"contextType": "WEBGL2", "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900}}
    far = [{"surface": "WEBGL2", "rect": {"x": 0, "y": 5000, "w": 1440, "h": 900}}]
    assert qa_gpu.gpu_liveness(ref, far)[0] is False
    assert qa_gpu.gpu_liveness({"contextType": "CANVAS2D", "bbox": {}}, [])[0] is True


def test_gpu_liveness_uses_live_reference_rect_at_matching_scroll_state() -> None:
    ref = {"contextType": "WEBGL2", "bbox": {"x": 0, "y": 17808, "width": 1440, "height": 900}}
    impl = [{"surface": "WEBGL2", "rect": {"x": 0, "y": 161, "w": 1440, "h": 900}}]
    assert qa_gpu.gpu_liveness(ref, impl)[0] is False
    assert qa_gpu.gpu_liveness(
        ref, impl, live_reference_rect={"x": 0, "y": 161, "width": 1440, "height": 900},
    )[0] is True
    shifted = [{"surface": "WEBGL2", "rect": {"x": 0, "y": 1061, "w": 1440, "h": 900}}]
    live, reason = qa_gpu.gpu_liveness(
        ref, shifted, live_reference_rect={"x": 0, "y": 161, "width": 1440, "height": 900},
    )
    assert live is False
    assert "y=+900px" in reason


def test_gpu_liveness_does_not_credit_an_unrelated_overlapping_canvas() -> None:
    ref = {"selector": "canvas.orbit", "contextType": "WEBGL2", "bbox": {}}
    live_rect = {"x": 0, "y": 161, "width": 1440, "height": 900}
    surfaces: list[dict[str, Any]] = [
        {"selector": "canvas.hero", "surface": "WEBGL2",
         "rect": {"x": 0, "y": 0, "w": 1440, "h": 900}},
        {"selector": "canvas.orbit", "surface": "WEBGL2",
         "rect": {"x": 0, "y": 1061, "w": 1440, "h": 900}},
    ]
    live, reason = qa_gpu.gpu_liveness(ref, surfaces, live_reference_rect=live_rect)
    assert live is False
    assert "y=+900px" in reason
    surfaces[1]["rect"]["y"] = 161
    assert qa_gpu.gpu_liveness(ref, surfaces, live_reference_rect=live_rect)[0] is True


def test_impl_gpu_surfaces_samples_requested_scroll_offset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []
    scrolls: list[float] = []
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "_run_agent_browser", lambda args: commands.append(args))
    monkeypatch.setattr(qa_gpu, "_set_viewport", lambda *_args: None)
    monkeypatch.setattr(qa_gpu, "_reload", lambda *_args: None)
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda _session, offset: scrolls.append(offset))
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_args: '{"surfaces":[{"surface":"WEBGL2","rect":{"x":0,"y":161,"w":1440,"h":900}}]}')
    monkeypatch.setattr(qa.time, "sleep", lambda *_args: None)
    surfaces = qa.impl_gpu_surfaces("gpu-test", "http://impl.test", tmp_path / "init.js", 0, scroll_y=17658.0)
    assert surfaces is not None and surfaces[0]["surface"] == "WEBGL2"
    assert scrolls == [17658.0]
    assert commands[0][:4] == ["agent-browser", "--session", "gpu-test", "--init-script"]
    assert commands[-1][-1] == "close"


def test_impl_gpu_surfaces_waits_for_delayed_gpu_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "_run_agent_browser", lambda *_args: None)
    monkeypatch.setattr(qa_gpu, "_set_viewport", lambda *_args: None)
    monkeypatch.setattr(qa_gpu, "_reload", lambda *_args: None)
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda *_args: None)
    monkeypatch.setattr(qa.time, "sleep", lambda *_args: None)
    samples = iter([
        '{"surfaces":[{"surface":"CANVAS_UNKNOWN","rect":{"x":0,"y":161,"w":1440,"h":900}}]}',
        '{"surfaces":[{"surface":"WEBGL2","rect":{"x":0,"y":161,"w":1440,"h":900}}]}',
    ])
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_args: next(samples))
    surfaces = qa.impl_gpu_surfaces(
        "gpu-delayed", "http://impl.test", tmp_path / "init.js", 0,
        scroll_y=17658.0, target_rect={"x": 0, "y": 161, "width": 1440, "height": 900},
    )
    assert surfaces is not None and surfaces[0]["surface"] == "WEBGL2"


# --------------------------------------------------------------------------
# health phase (ported strict runtime checks)
# --------------------------------------------------------------------------


def test_check_impl_reachable_pass() -> None:
    result = qa_health.check_impl_reachable(200, "<html>hi</html>")
    assert result["pass"] is True
    assert result["name"] == "impl-reachable"


def test_check_impl_reachable_fails_on_bad_status_empty_body_or_error() -> None:
    assert qa_health.check_impl_reachable(500, "oops")["pass"] is False
    assert qa_health.check_impl_reachable(200, "")["pass"] is False
    result = qa_health.check_impl_reachable(None, "", "connection refused")
    assert result["pass"] is False
    assert "connection refused" in result["detail"]


def test_find_hashed_assets_extracts_vite_style_paths() -> None:
    html = (
        '<script type="module" src="/assets/index-a1b2c3d4.js"></script>'
        '<link rel="stylesheet" href="/assets/index-a1b2c3d4.css?v=2">'
        '<script src="/src/main.tsx"></script>'
    )
    assert qa_health.find_hashed_assets(html) == ["/assets/index-a1b2c3d4.css", "/assets/index-a1b2c3d4.js"]


def test_find_hashed_assets_empty_for_dev_server_markup() -> None:
    html = '<script type="module" src="/src/main.tsx"></script>'
    assert qa_health.find_hashed_assets(html) == []


def test_check_stale_build_skips_without_impl_root_or_hashed_assets() -> None:
    assert qa_health.check_stale_build("<html></html>", None)["pass"] is True
    assert qa_health.check_stale_build('<script src="/src/main.tsx"></script>', Path("/nonexistent"))["pass"] is True


def test_check_stale_build_skips_when_dist_missing(tmp_path: Path) -> None:
    html = '<script src="/assets/index-abc123.js"></script>'
    result = qa_health.check_stale_build(html, tmp_path)
    assert result["pass"] is True
    assert "not found" in result["detail"]


def test_check_stale_build_fails_when_served_asset_missing_from_dist(tmp_path: Path) -> None:
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "assets" / "index-abc123.js").write_text("x")
    html = (
        '<script src="/assets/index-abc123.js"></script>'
        '<link rel="stylesheet" href="/assets/index-def456.css">'
    )
    result = qa_health.check_stale_build(html, tmp_path)
    assert result["pass"] is False
    assert "index-def456.css" in result["detail"]


def test_check_stale_build_passes_when_all_assets_present(tmp_path: Path) -> None:
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "assets" / "index-abc123.js").write_text("x")
    html = '<script src="/assets/index-abc123.js"></script>'
    assert qa_health.check_stale_build(html, tmp_path)["pass"] is True


def test_check_unresolved_imports_skips_without_impl_root() -> None:
    assert qa_health.check_unresolved_imports(None)["pass"] is True


def test_check_unresolved_imports_fails_on_dangling_relative_import(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "App.tsx").write_text("import { Missing } from './does-not-exist';\nexport default Missing;\n")
    result = qa_health.check_unresolved_imports(tmp_path)
    assert result["pass"] is False
    assert "does-not-exist" in result["detail"]


def test_check_unresolved_imports_passes_when_all_resolve(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "lib.ts").write_text("export const x = 1;\n")
    (src / "App.tsx").write_text("import { x } from './lib';\nexport default x;\n")
    result = qa_health.check_unresolved_imports(tmp_path)
    assert result["pass"] is True


def test_compute_std_dev_flat_vs_noisy(tmp_path: Path) -> None:
    flat = tmp_path / "flat.png"
    Image.new("RGB", (20, 20), (10, 10, 10)).save(flat)
    assert qa_health.compute_std_dev(flat) < qa_health.BLANK_STD_DEV_THRESHOLD

    noisy_arr = (np.random.default_rng(0).integers(0, 255, size=(20, 20, 3))).astype(np.uint8)
    noisy = tmp_path / "noisy.png"
    Image.fromarray(noisy_arr).save(noisy)
    assert qa_health.compute_std_dev(noisy) > qa_health.BLANK_STD_DEV_THRESHOLD


def test_check_blank_viewport_pass_when_both_render() -> None:
    result = qa_health.check_blank_viewport(ref_std=40.0, impl_std=35.0, ref_opacity=1.0, impl_opacity=1.0)
    assert result["pass"] is True


def test_check_blank_viewport_fails_on_blank_impl_with_content_ref() -> None:
    result = qa_health.check_blank_viewport(ref_std=40.0, impl_std=0.5, ref_opacity=1.0, impl_opacity=1.0)
    assert result["pass"] is False
    assert "blank" in result["detail"]


def test_check_blank_viewport_fails_on_opacity_lock_without_unlock() -> None:
    result = qa_health.check_blank_viewport(ref_std=40.0, impl_std=40.0, ref_opacity=1.0, impl_opacity=0.0)
    assert result["pass"] is False
    assert "opacity" in result["detail"]


def test_normalize_console_message_strips_volatile_bits() -> None:
    a = qa_health.normalize_console_message("Error at http://localhost:5173/foo at line 42")
    b = qa_health.normalize_console_message("Error at http://localhost:9999/foo at line 7")
    assert a == b


def test_check_console_errors_passes_when_impl_errors_also_on_ref() -> None:
    ref_lines = ["TypeError: x is not a function at http://localhost:1234/a.js:10"]
    impl_lines = ["TypeError: x is not a function at http://localhost:5678/a.js:99"]
    result = qa_health.check_console_errors(ref_lines, impl_lines)
    assert result["pass"] is True


def test_check_console_errors_fails_on_new_impl_error() -> None:
    result = qa_health.check_console_errors([], ["Uncaught TypeError: cannot read properties of undefined"])
    assert result["pass"] is False
    assert result["hydration"] is False


def test_check_console_errors_flags_hydration_explicitly() -> None:
    result = qa_health.check_console_errors([], ["Text content did not match. Server: \"a\" Client: \"b\""])
    assert result["pass"] is False
    assert result["hydration"] is True
    assert "hydration" in result["detail"].lower()


def test_check_console_errors_ignores_favicon_404() -> None:
    result = qa_health.check_console_errors([], ["GET http://localhost/favicon.ico 404 (Not Found)"])
    assert result["pass"] is True


def test_compute_overflow_and_mobile_overflow_check() -> None:
    assert qa_health.compute_overflow(scroll_width=500.0, inner_width=390.0) is True
    assert qa_health.compute_overflow(scroll_width=390.0, inner_width=390.0) is False
    assert qa_health.check_mobile_overflow(ref_overflows=False, impl_overflows=True)["pass"] is False
    assert qa_health.check_mobile_overflow(ref_overflows=True, impl_overflows=True)["pass"] is True
    assert qa_health.check_mobile_overflow(ref_overflows=False, impl_overflows=False)["pass"] is True


def test_run_health_skips_browser_checks_when_impl_unreachable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa_health, "_fetch_impl_page", lambda url, timeout=5.0: (None, "", "connection refused"))
    opened = []
    monkeypatch.setattr(qa_health, "_open_at_width", lambda session, url, width: opened.append((session, width)))
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    health = qa.run_health("ref-s", "impl-s", "https://ref", "http://impl", tmp_path, impl_root=None, intro_settle_ms=None)
    assert health["pass"] is False
    names = {c["name"]: c for c in health["checks"]}
    assert names["impl-reachable"]["pass"] is False
    assert names["blank-viewport"]["detail"].startswith("skipped")
    assert names["console-errors"]["detail"].startswith("skipped")
    assert names["mobile-overflow"]["detail"].startswith("skipped")
    assert opened == []  # never opened a browser session once unreachable


@pytest.mark.parametrize("required_widths", [None, [1440, 768, 390], [390], [1280, 375]])
def test_run_health_runs_all_checks_when_reachable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, required_widths: list[int] | None,
) -> None:
    opened: list[int] = []
    monkeypatch.setattr(qa_health, "_fetch_impl_page", lambda url, timeout=5.0: (200, "<html>hi</html>", None))
    monkeypatch.setattr(qa_health, "_open_at_width", lambda session, url, width: opened.append(width))
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa_health, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)

    def fake_screenshot(session: str, path: Path) -> bool:
        color = (10, 10, 10) if "impl" in session else (200, 30, 30)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (20, 20), color).save(path)
        return True

    monkeypatch.setattr(qa_health, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa_health, "_root_opacity", lambda session: 1.0)
    monkeypatch.setattr(qa_health, "_console_and_error_lines", lambda session: [])
    monkeypatch.setattr(qa_health, "_overflow_metrics", lambda session: (390.0, 390.0))

    health = qa.run_health("ref-s", "impl-s", "https://ref", "http://impl", tmp_path, impl_root=None, intro_settle_ms=100,
                           required_widths=required_widths)
    names = {c["name"] for c in health["checks"]}
    assert names == {
        "impl-reachable", "stale-build", "unresolved-imports",
        "blank-viewport", "console-errors", "mobile-overflow",
    }
    assert health["pass"] is True
    expected_widths = required_widths or [1440]
    assert opened == [width for width in expected_widths for _ in range(2)]
    overflow = next(check for check in health["checks"] if check["name"] == "mobile-overflow")
    assert overflow["widths"] == expected_widths


def test_band_width_checks_dom_layer_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Desktop-band widths (1024/1280/1600) catch layouts that break between
    breakpoints; they skip the loose rendered-canvas check."""
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1280)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: 0.0)
    seen: dict[str, object] = {}

    def fake_slice(*a: object, **k: object) -> dict[str, object]:
        seen["rendered_check"] = k["rendered_check"]
        return {"diffFraction": 0.0, "ssim": 1.0, "pass": True}

    monkeypatch.setattr(qa, "capture_and_compare_slice", fake_slice)
    report = qa.run_width(
        "ref-sess", "impl-sess", 1280, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, band=True,
    )
    assert seen["rendered_check"] is False
    assert report["pass"] is True


def test_band_widths_parse_and_disable() -> None:
    parser = qa.build_parser()
    args = parser.parse_args(["https://ref", "http://impl", "c", "s"])
    assert args.band_widths is None
    assert args.scope == "desktop"
    assert qa._resolve_band_widths(args.band_widths, args.widths) is None
    assert qa._resolve_band_widths(None, None, "responsive") == [1024, 1280, 1600]
    targeted = parser.parse_args(["https://ref", "http://impl", "c", "s", "--widths", "390"])
    assert qa._resolve_band_widths(targeted.band_widths, targeted.widths) is None
    explicit = parser.parse_args(
        ["https://ref", "http://impl", "c", "s", "--widths", "390", "--band-widths", "1280"]
    )
    assert qa._resolve_band_widths(explicit.band_widths, explicit.widths) == [1280]
    assert parser.parse_args(["https://ref", "http://impl", "c", "s", "--band-widths", "none"]).band_widths == "none"


@pytest.mark.parametrize(("settles", "passes"), [(True, True), (False, False)])
def test_slices_start_from_a_new_visit_when_checks_scrolled_the_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settles: bool, passes: bool,
) -> None:
    """A scene that remembers its scroll history looks different after unequal check scrolling."""
    history: dict[str, list[int]] = {"ref": [], "impl": []}
    captured: list[dict[str, list[int]]] = []

    def checks(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        history["ref"].append(9000)  # only the reference was searched for a hover target
        return [{"name": "transition-fires", "pass": True, "detail": ""}]

    def settle(_session: str, out: Path, *_a: Any) -> bool:
        return settles or not out.name.endswith("-slices")

    def capture(*_a: Any, **_k: Any) -> dict[str, Any]:
        captured.append(json.loads(json.dumps(history)))
        return {"diffFraction": 0.0, "ssim": 1.0, "pass": True}

    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_reload", lambda session: history[session].clear())
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", settle)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda session, y: history[session].append(y))
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: 0.0)
    monkeypatch.setattr(qa, "run_page_checks", checks)
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "capture_and_compare_slice", capture)
    report = qa.run_width(
        "ref", "impl", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    if settles:
        assert captured[0]["ref"] == captured[0]["impl"] == [0]
    assert report["pass"] is passes
    assert report["sliceVisit"] == ("settled" if settles else "not-settled")


def test_failing_page_check_fails_the_width(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_reload", lambda _session: None)
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: 0.0)
    monkeypatch.setattr(
        qa, "run_page_checks", lambda *a, **k: [{"name": "typography-parity", "pass": False, "detail": "h1 weight"}]
    )
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(
        qa, "capture_and_compare_slice", lambda *a, **k: {"diffFraction": 0.0, "ssim": 1.0, "pass": True}
    )
    report = qa.run_width(
        "ref-sess", "impl-sess", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert report["pass"] is False
    assert "typography-parity" in qa.build_markdown({"component": "c", "widths": {"1440": report}})


def test_slice_settle_waits_for_a_reveal_to_finish(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A reveal still fading in must not be captured; stop once two shots match."""
    frames = iter([40, 120, 200, 255, 255])
    now = [0.0]
    monkeypatch.setattr(qa.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(qa.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(qa_slice, "set_gpu_hidden", lambda *a: None)

    def fake_screenshot(session: str, path: Path) -> bool:
        Image.new("RGB", (40, 30), (next(frames),) * 3).save(path)
        return True

    monkeypatch.setattr(qa_slice, "_screenshot", fake_screenshot)
    waited = qa.wait_slice_settled("s", tmp_path, hide_gpu=True)
    assert 0.8 < waited < qa_slice.SLICE_SETTLE_CAP_S


@pytest.mark.parametrize(
    ("options", "expected", "eligible", "declaration"),
    [
        ([], [(1440, False)], True, "desktop"),
        (["--scope", "responsive"], [(1440, False), (768, False), (390, False),
                                    (1024, True), (1280, True), (1600, True)], True, "responsive"),
        (["--scope", "responsive", "--widths", "1440"], [(1440, False)], False, "responsive"),
        (["--widths", "390"], [(390, False)], False, "desktop"),
        (["--scope", "custom", "--required-widths", "390"], [(390, False)], True, "custom"),
        (["--scope", "custom", "--required-widths", "1280,390", "--widths", "1280"],
         [(1280, False)], False, "custom"),
        (["--scope", "responsive", "--widths", "1440", "--band-widths", "768,390,1024,1280,1600"],
         [(1440, False), (768, True), (390, True), (1024, True), (1280, True), (1600, True)], False, "responsive"),
    ],
)
def test_qa_declared_scope_controls_capture_and_acceptance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    options: list[str], expected: list[tuple[int, bool]], eligible: bool, declaration: str,
) -> None:
    executed: list[tuple[int, bool]] = []
    health_widths: list[int] = []

    def width(*args: Any, **kwargs: Any) -> dict[str, Any]:
        executed.append((args[2], kwargs["band"]))
        return _passing_width(args[2])

    def health(*args: Any, **kwargs: Any) -> dict[str, Any]:
        health_widths.extend(kwargs["required_widths"])
        return {"pass": True, "checks": []}

    monkeypatch.setattr(qa, "run_health", health)
    monkeypatch.setattr(qa, "run_width", width)
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    assert qa.main(["https://ref", "http://impl", "demo", "qa", "--ref-root", str(tmp_path),
                    "--jobs", "1", *options]) == 0
    assert executed == expected
    stem = "fast-qa" if eligible else "fast-qa-iteration"
    report = json.loads((tmp_path / "demo" / f"{stem}.json").read_text())
    assert report["scope"]["acceptanceScope"] == declaration
    assert report["scope"]["acceptanceEligible"] is eligible
    assert health_widths == report["scope"]["requiredRenderedWidths"]
    assert report["scope"]["primaryWidth"] == health_widths[0]


@pytest.mark.parametrize("options", [
    ["--scope", "custom"], ["--scope", "custom", "--required-widths", "0"],
    ["--required-widths", "390"], ["--scope", "responsive", "--required-widths", "1440"],
])
def test_qa_rejects_invalid_acceptance_contract(tmp_path: Path, options: list[str]) -> None:
    assert qa.main(["https://ref", "http://impl", "demo", "qa", "--ref-root", str(tmp_path), *options]) == 2
    assert not (tmp_path / "demo").exists()


def test_custom_primary_width_runs_motion_checks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ui_clone.fast import qa_content, qa_motion

    (tmp_path / "motion.json").write_text('{"motions":[]}')
    calls: list[str] = []
    def motion_checks(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        calls.append("motion")
        return []

    monkeypatch.setattr(qa_motion, "run_motion_checks", motion_checks)
    monkeypatch.setattr(qa_content, "run_content_checks", lambda *args, **kwargs: [])
    qa.run_page_checks("ref", "impl", width=390, primary_width=390, ref_root=tmp_path, recon=None)
    assert calls == ["motion"]
    qa.run_page_checks("ref", "impl", width=1440, primary_width=390, ref_root=tmp_path, recon=None)
    assert calls == ["motion"]


def test_overflow_failure_names_actual_scoped_width() -> None:
    result = qa_health.check_mobile_overflow(False, True, width=1440)
    assert result["pass"] is False
    assert "1440px" in result["detail"]
    assert "390px" not in result["detail"]


@pytest.mark.parametrize("context", ["CANVAS2D", "2D", "VIDEO", "CANVAS_UNKNOWN"])
@pytest.mark.parametrize("verdict", ["pass", "fail", "incomplete"])
def test_gpu_qa_never_claims_a_live_context_for_raster_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, context: str, verdict: str,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    (out / "init-wrapper.js").write_text("// probe")
    box = dict(x=0, y=0, width=120, height=160)
    (out / "recon.json").write_text(json.dumps({
        "gpuSurfaces": [dict(selector="#hero", contextType=context, bbox=box)],
    }))
    monkeypatch.setattr(qa, "run_health", lambda *a, **kw: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *a, **kw: _passing_width(a[2]))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *a, **kw: "")
    monkeypatch.setattr(qa, "impl_gpu_surfaces", lambda *a, **kw: pytest.fail("unneeded GL check"))
    monkeypatch.setattr(qa, "check_gpu_surface", lambda *a, **kw: {
        "surfaceIndex": 0, "selector": "#hero", "verdict": verdict, "reason": "frame evidence",
        "refAnimates": True, "implAnimates": verdict == "pass",
        "captureScrollY": 0, "liveReferenceRect": box,
    })
    qa.run_qa(
        "https://ref.test/", "http://impl.test/", "demo", "qa", ref_root=tmp_path,
        widths_override=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, band_widths=list(qa.DEFAULT_BAND_WIDTHS), jobs=1,
    )
    report = json.loads((out / "fast-qa.json").read_bytes())
    row = report["gpu"][0]
    assert row["implLive"] is None
    unknown = context == "CANVAS_UNKNOWN"
    assert row["implLiveRequired"] is (None if unknown else False)
    if unknown and verdict == "pass":
        assert row["verdict"] == "incomplete" and "unknown" in row["reason"]
    else:
        assert (row["verdict"], row["reason"]) == (verdict, "frame evidence")
    assert row["implAnimates"] is (verdict == "pass")
    status = report["gpuTrack"]["surfaces"][0]["runtimeContext"]["status"]
    assert status == ("unknown" if unknown else "not-required")


def test_the_verdict_line_names_the_checks_that_did_not_pass() -> None:
    checks = [{"name": "reveal-trigger", "pass": False}, {"name": "keyframes-diff", "pass": True}]
    assert qa.unmet_checks({"checks": checks}) == " notPassing=reveal-trigger"
    assert not qa.unmet_checks({"checks": checks[1:]}) and not qa.unmet_checks({})
