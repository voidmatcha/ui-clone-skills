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
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast import qa


def test_scroll_to_uses_lenis_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_scroll(_session: str, script: str) -> str:
        scripts.append(script)
        return "0"

    monkeypatch.setattr(qa, "_eval_text", record_scroll)

    qa._scroll_to("page", 900)

    assert "window.lenis.scrollTo" in scripts[0]
    assert "immediate: true" in scripts[0]
    assert "window.scrollTo(0, y)" in scripts[0]


def test_doc_height_includes_lenis_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def record_height(_session: str, script: str) -> str:
        scripts.append(script)
        return "17504"

    monkeypatch.setattr(qa, "_eval_text", record_height)

    assert qa._doc_height("page") == 17504
    assert "l.limit + innerHeight" in scripts[0]
    assert "l.options.wrapper !== window" in scripts[0]

# --------------------------------------------------------------------------
# mask painting / GPU rect projection
# --------------------------------------------------------------------------


def test_gpu_rects_for_slice_projects_and_clips_to_viewport() -> None:
    gpu_surfaces = [
        {"selector": "#hero-canvas", "bbox": {"x": 100, "y": 500, "width": 200, "height": 300}}
    ]
    # width == reference width (1440): no scaling, slice starts at scroll=600,
    # so the bbox (500-800 in doc coords) should clip to [0, 200] in the slice.
    rects = qa.gpu_rects_for_slice(
        gpu_surfaces, width=1440, scroll_offset=600, viewport_height=900
    )
    assert rects == [(100, 0, 300, 200)]


def test_gpu_rects_for_slice_scales_for_narrower_width() -> None:
    gpu_surfaces = [{"bbox": {"x": 0, "y": 0, "width": 1440, "height": 100}}]
    rects = qa.gpu_rects_for_slice(gpu_surfaces, width=720, scroll_offset=0, viewport_height=900)
    # scale = 720/1440 = 0.5
    assert rects == [(0, 0, 720, 50)]


def test_gpu_rects_for_slice_drops_offscreen_surfaces() -> None:
    gpu_surfaces = [{"bbox": {"x": 0, "y": 5000, "width": 100, "height": 100}}]
    rects = qa.gpu_rects_for_slice(gpu_surfaces, width=1440, scroll_offset=0, viewport_height=900)
    assert rects == []


def test_gpu_rects_for_slice_ignores_malformed_bbox() -> None:
    gpu_surfaces: list[dict[str, Any]] = [
        {"bbox": "not-a-dict"},
        {"nobbox": True},
        {"bbox": {"x": "nan-ish"}},
    ]
    rects = qa.gpu_rects_for_slice(gpu_surfaces, width=1440, scroll_offset=0, viewport_height=900)
    assert rects == []


def test_paint_mask_paints_identical_rect_on_both_images() -> None:
    ref = Image.new("RGB", (100, 100), (255, 0, 0))
    impl = Image.new("RGB", (100, 100), (0, 255, 0))
    rects = [(10, 10, 50, 50)]
    ref_masked = qa.paint_mask(ref, rects)
    impl_masked = qa.paint_mask(impl, rects)
    ref_arr = np.asarray(ref_masked)
    impl_arr = np.asarray(impl_masked)
    # Inside the masked rect both sides are now identical (mask color).
    assert np.array_equal(ref_arr[15:45, 15:45], impl_arr[15:45, 15:45])
    assert tuple(ref_arr[20, 20]) == qa.MASK_COLOR
    # Outside the mask, original colors are untouched.
    assert tuple(ref_arr[90, 90]) == (255, 0, 0)
    assert tuple(impl_arr[90, 90]) == (0, 255, 0)


def test_paint_mask_no_rects_returns_unmodified_copy() -> None:
    img = Image.new("RGB", (10, 10), (1, 2, 3))
    out = qa.paint_mask(img, [])
    assert np.array_equal(np.asarray(out), np.asarray(img))
    assert out is not img


# --------------------------------------------------------------------------
# pixel diff fraction
# --------------------------------------------------------------------------


def test_pixel_diff_fraction_identical_is_zero() -> None:
    a = np.random.default_rng(0).random((20, 20, 3)).astype(np.float32)
    assert qa.pixel_diff_fraction(a, a.copy()) == 0.0


def test_pixel_diff_fraction_detects_full_mismatch() -> None:
    a = np.zeros((10, 10, 3), dtype=np.float32)
    b = np.ones((10, 10, 3), dtype=np.float32)
    assert qa.pixel_diff_fraction(a, b, threshold=0.1) == 1.0


def test_pixel_diff_fraction_tolerates_small_noise_below_fuzz() -> None:
    rng = np.random.default_rng(1)
    a = rng.random((10, 10, 3)).astype(np.float32) * 0.5
    noise = (rng.random((10, 10, 3)).astype(np.float32) - 0.5) * 0.01
    b = np.clip(a + noise, 0.0, 1.0)
    assert qa.pixel_diff_fraction(a, b, threshold=qa.PIXEL_FUZZ) == 0.0


def test_pixel_diff_fraction_shape_mismatch_raises() -> None:
    a = np.zeros((10, 10, 3), dtype=np.float32)
    b = np.zeros((5, 5, 3), dtype=np.float32)
    try:
        qa.pixel_diff_fraction(a, b)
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


def test_heights_match_both_zero() -> None:
    assert qa.heights_match(0.0, 0.0) is True
    assert qa.heights_match(0.0, 500.0) is False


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


def test_resolve_widths_falls_back_to_recon() -> None:
    recon = {"widths": [1440, 768]}
    assert qa.resolve_widths(recon, None) == [1440, 768]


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
    worst = qa.worst_slices(width_reports, limit=2)
    assert [row["diffFraction"] for row in worst] == [0.5, 0.3]


def test_worst_slices_skips_failed_captures_with_none_diff() -> None:
    width_reports = {
        "1440": {
            "width": 1440,
            "slices": [{"offset": 0, "diffFraction": None, "reason": "screenshot capture failed"}],
        }
    }
    assert qa.worst_slices(width_reports) == []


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


def test_targeted_qa_writes_iteration_report_without_overwriting_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    assert json.loads(canonical.read_text()) == {"sentinel": True}
    iteration = json.loads((out / "fast-qa-iteration.json").read_text())
    assert iteration["scope"] == {
        "mode": "iteration",
        "acceptanceEligible": False,
        "requestedWidths": [390],
        "executedWidths": [390],
        "bandWidths": [],
    }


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
        band_widths=[],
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
        lambda *args, **kwargs: {"selector": "canvas.hero", "verdict": "pass", "reason": "frames match"},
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
        band_widths=[],
        jobs=1,
    )

    assert rc == 1
    gpu = json.loads((out / "fast-qa.json").read_text())["gpu"][0]
    assert gpu["verdict"] == "fail"
    assert gpu["implLive"] is False
    assert "liveness probe failed" in gpu["reason"]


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
# intro settle: recon value short-circuits the poll loop
# --------------------------------------------------------------------------


def test_wait_intro_settle_uses_recon_value_without_polling(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    called = {"screenshot": 0}

    def fake_screenshot(*a: object, **k: object) -> bool:
        called["screenshot"] += 1
        return True

    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
    slept: list[float] = []
    monkeypatch.setattr(qa.time, "sleep", lambda s: slept.append(s))
    qa.wait_intro_settle("sess", tmp_path, settle_ms=1200)
    assert slept == [1.2]
    assert called["screenshot"] == 0  # never polled — recon value trusted directly


def test_wait_intro_settle_polls_until_stable_without_recon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    frames = iter(
        [
            (10, 10, 10),  # initial screenshot
            (200, 200, 200),  # 1st poll: different -> not settled
            (200, 200, 200),  # 2nd poll: same -> settled
        ]
    )

    def fake_screenshot(session: str, path: Path) -> bool:
        rgb = next(frames, (200, 200, 200))
        Image.new("RGB", (8, 8), rgb).save(path)
        return True

    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa.time, "sleep", lambda s: None)
    qa.wait_intro_settle("sess", tmp_path, settle_ms=None)
    # Should have returned once two consecutive frames matched, well before
    # the 15s poll cap logic would need to give up.


# --------------------------------------------------------------------------
# graceful no-recon path through run_width's pieces
# --------------------------------------------------------------------------


def test_run_width_without_recon_skips_sections_and_gpu(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Fully mock the agent-browser boundary so run_width exercises only its
    # own control flow (recon=None -> no sections, no GPU rects).
    monkeypatch.setattr(qa, "_set_viewport", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_open", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_reload", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "live_canvas_rects", lambda session, selectors: [])
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: False)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(
        qa,
        "normalize_perpetual_dom_animations",
        lambda session: {"found": 0, "normalized": 0, "ok": True},
    )
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)

    def fake_screenshot(session: str, path: Path) -> bool:
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1440, 900), (5, 5, 5)).save(path)
        return True

    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)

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


def test_check_gpu_surface_skips_without_selector(tmp_path: Path) -> None:
    result = qa.check_gpu_surface(
        "ref-sess", "impl-sess", {"bbox": {}}, tmp_path, ref_url="https://ref", impl_url="http://impl"
    )
    assert result["verdict"] == "skip"


def test_check_gpu_surface_compares_the_region_not_the_selector(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A clone's canvas rarely keeps the original selector path; the check
    crops the same screen region on both sides instead of requiring it."""
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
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

    monkeypatch.setattr(qa, "capture_motion_frames", fake_frames)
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
    inside = qa.gpu_rects_for_slice([surface], width=1440, scroll_offset=1800, viewport_height=900)
    outside = qa.gpu_rects_for_slice([surface], width=1440, scroll_offset=2700, viewport_height=900)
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

    monkeypatch.setattr(qa, "_reload", fake_reload)
    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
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
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "live_canvas_rects", lambda session, selectors: [])
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: False)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
    monkeypatch.setattr(
        qa,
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

    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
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

    monkeypatch.setattr(qa, "set_gpu_hidden", fake_hidden)
    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa, "live_canvas_rects", lambda session, selectors: [(0, 0, 200, 100)])
    monkeypatch.setattr(
        qa,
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


def test_unaligned_variant_makes_palette_inconclusive(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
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

    monkeypatch.setattr(qa, "_reload", fake_reload)
    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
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


def test_dom_strategy_components_and_unknown(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "Hero.tsx").write_text("export const Hero = () => <section>Hi</section>\n")
    assert qa.detect_dom_strategy(tmp_path) == {"strategy": "components"}
    assert qa.detect_dom_strategy(None) == {"strategy": "unknown"}


def test_gpu_liveness_rejects_dead_canvas_over_a_shader() -> None:
    """2024.feconf.kr's clone kept the captured three.js canvases but drew the
    sun with CSS; frame checks passed. A live context must cover the region."""
    ref = {"contextType": "WEBGL2", "bbox": {"x": 0, "y": 420, "width": 1440, "height": 1718}}
    dead = [{"surface": "CANVAS_UNKNOWN", "rect": {"x": 0, "y": 420, "w": 1440, "h": 1718}}]
    live, why = qa.gpu_liveness(ref, dead)
    assert live is False
    assert "CANVAS_UNKNOWN" in why
    ok, _ = qa.gpu_liveness(ref, [{"surface": "WEBGL2", "rect": {"x": 0, "y": 500, "w": 1440, "h": 1600}}])
    assert ok is True


def test_gpu_liveness_ignores_far_canvases_and_2d_references() -> None:
    ref = {"contextType": "WEBGL2", "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900}}
    far = [{"surface": "WEBGL2", "rect": {"x": 0, "y": 5000, "w": 1440, "h": 900}}]
    assert qa.gpu_liveness(ref, far)[0] is False
    assert qa.gpu_liveness({"contextType": "CANVAS2D", "bbox": {}}, [])[0] is True


# --------------------------------------------------------------------------
# health phase (ported strict runtime checks)
# --------------------------------------------------------------------------


def test_check_impl_reachable_pass() -> None:
    result = qa.check_impl_reachable(200, "<html>hi</html>")
    assert result["pass"] is True
    assert result["name"] == "impl-reachable"


def test_check_impl_reachable_fails_on_bad_status_empty_body_or_error() -> None:
    assert qa.check_impl_reachable(500, "oops")["pass"] is False
    assert qa.check_impl_reachable(200, "")["pass"] is False
    result = qa.check_impl_reachable(None, "", "connection refused")
    assert result["pass"] is False
    assert "connection refused" in result["detail"]


def test_find_hashed_assets_extracts_vite_style_paths() -> None:
    html = (
        '<script type="module" src="/assets/index-a1b2c3d4.js"></script>'
        '<link rel="stylesheet" href="/assets/index-a1b2c3d4.css?v=2">'
        '<script src="/src/main.tsx"></script>'
    )
    assert qa.find_hashed_assets(html) == ["/assets/index-a1b2c3d4.css", "/assets/index-a1b2c3d4.js"]


def test_find_hashed_assets_empty_for_dev_server_markup() -> None:
    html = '<script type="module" src="/src/main.tsx"></script>'
    assert qa.find_hashed_assets(html) == []


def test_check_stale_build_skips_without_impl_root_or_hashed_assets() -> None:
    assert qa.check_stale_build("<html></html>", None)["pass"] is True
    assert qa.check_stale_build('<script src="/src/main.tsx"></script>', Path("/nonexistent"))["pass"] is True


def test_check_stale_build_skips_when_dist_missing(tmp_path: Path) -> None:
    html = '<script src="/assets/index-abc123.js"></script>'
    result = qa.check_stale_build(html, tmp_path)
    assert result["pass"] is True
    assert "not found" in result["detail"]


def test_check_stale_build_fails_when_served_asset_missing_from_dist(tmp_path: Path) -> None:
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "assets" / "index-abc123.js").write_text("x")
    html = (
        '<script src="/assets/index-abc123.js"></script>'
        '<link rel="stylesheet" href="/assets/index-def456.css">'
    )
    result = qa.check_stale_build(html, tmp_path)
    assert result["pass"] is False
    assert "index-def456.css" in result["detail"]


def test_check_stale_build_passes_when_all_assets_present(tmp_path: Path) -> None:
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "assets" / "index-abc123.js").write_text("x")
    html = '<script src="/assets/index-abc123.js"></script>'
    assert qa.check_stale_build(html, tmp_path)["pass"] is True


def test_check_unresolved_imports_skips_without_impl_root() -> None:
    assert qa.check_unresolved_imports(None)["pass"] is True


def test_check_unresolved_imports_fails_on_dangling_relative_import(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "App.tsx").write_text("import { Missing } from './does-not-exist';\nexport default Missing;\n")
    result = qa.check_unresolved_imports(tmp_path)
    assert result["pass"] is False
    assert "does-not-exist" in result["detail"]


def test_check_unresolved_imports_passes_when_all_resolve(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "lib.ts").write_text("export const x = 1;\n")
    (src / "App.tsx").write_text("import { x } from './lib';\nexport default x;\n")
    result = qa.check_unresolved_imports(tmp_path)
    assert result["pass"] is True


def test_compute_std_dev_flat_vs_noisy(tmp_path: Path) -> None:
    flat = tmp_path / "flat.png"
    Image.new("RGB", (20, 20), (10, 10, 10)).save(flat)
    assert qa.compute_std_dev(flat) < qa.BLANK_STD_DEV_THRESHOLD

    noisy_arr = (np.random.default_rng(0).integers(0, 255, size=(20, 20, 3))).astype(np.uint8)
    noisy = tmp_path / "noisy.png"
    Image.fromarray(noisy_arr).save(noisy)
    assert qa.compute_std_dev(noisy) > qa.BLANK_STD_DEV_THRESHOLD


def test_check_blank_viewport_pass_when_both_render() -> None:
    result = qa.check_blank_viewport(ref_std=40.0, impl_std=35.0, ref_opacity=1.0, impl_opacity=1.0)
    assert result["pass"] is True


def test_check_blank_viewport_fails_on_blank_impl_with_content_ref() -> None:
    result = qa.check_blank_viewport(ref_std=40.0, impl_std=0.5, ref_opacity=1.0, impl_opacity=1.0)
    assert result["pass"] is False
    assert "blank" in result["detail"]


def test_check_blank_viewport_fails_on_opacity_lock_without_unlock() -> None:
    result = qa.check_blank_viewport(ref_std=40.0, impl_std=40.0, ref_opacity=1.0, impl_opacity=0.0)
    assert result["pass"] is False
    assert "opacity" in result["detail"]


def test_normalize_console_message_strips_volatile_bits() -> None:
    a = qa.normalize_console_message("Error at http://localhost:5173/foo at line 42")
    b = qa.normalize_console_message("Error at http://localhost:9999/foo at line 7")
    assert a == b


def test_check_console_errors_passes_when_impl_errors_also_on_ref() -> None:
    ref_lines = ["TypeError: x is not a function at http://localhost:1234/a.js:10"]
    impl_lines = ["TypeError: x is not a function at http://localhost:5678/a.js:99"]
    result = qa.check_console_errors(ref_lines, impl_lines)
    assert result["pass"] is True


def test_check_console_errors_fails_on_new_impl_error() -> None:
    result = qa.check_console_errors([], ["Uncaught TypeError: cannot read properties of undefined"])
    assert result["pass"] is False
    assert result["hydration"] is False


def test_check_console_errors_flags_hydration_explicitly() -> None:
    result = qa.check_console_errors([], ["Text content did not match. Server: \"a\" Client: \"b\""])
    assert result["pass"] is False
    assert result["hydration"] is True
    assert "hydration" in result["detail"].lower()


def test_check_console_errors_ignores_favicon_404() -> None:
    result = qa.check_console_errors([], ["GET http://localhost/favicon.ico 404 (Not Found)"])
    assert result["pass"] is True


def test_compute_overflow_and_mobile_overflow_check() -> None:
    assert qa.compute_overflow(scroll_width=500.0, inner_width=390.0) is True
    assert qa.compute_overflow(scroll_width=390.0, inner_width=390.0) is False
    assert qa.check_mobile_overflow(ref_overflows=False, impl_overflows=True)["pass"] is False
    assert qa.check_mobile_overflow(ref_overflows=True, impl_overflows=True)["pass"] is True
    assert qa.check_mobile_overflow(ref_overflows=False, impl_overflows=False)["pass"] is True


def test_run_health_skips_browser_checks_when_impl_unreachable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_fetch_impl_page", lambda url, timeout=5.0: (None, "", "connection refused"))
    opened = []
    monkeypatch.setattr(qa, "_open_at_width", lambda session, url, width: opened.append((session, width)))
    health = qa.run_health("ref-s", "impl-s", "https://ref", "http://impl", tmp_path, impl_root=None, intro_settle_ms=None)
    assert health["pass"] is False
    names = {c["name"]: c for c in health["checks"]}
    assert names["impl-reachable"]["pass"] is False
    assert names["blank-viewport"]["detail"].startswith("skipped")
    assert names["console-errors"]["detail"].startswith("skipped")
    assert names["mobile-overflow"]["detail"].startswith("skipped")
    assert opened == []  # never opened a browser session once unreachable


def test_run_health_runs_all_checks_when_reachable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_fetch_impl_page", lambda url, timeout=5.0: (200, "<html>hi</html>", None))
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)

    def fake_screenshot(session: str, path: Path) -> bool:
        color = (10, 10, 10) if "impl" in session else (200, 30, 30)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (20, 20), color).save(path)
        return True

    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
    monkeypatch.setattr(qa, "_root_opacity", lambda session: 1.0)
    monkeypatch.setattr(qa, "_console_and_error_lines", lambda session: [])
    monkeypatch.setattr(qa, "_overflow_metrics", lambda session: (390.0, 390.0))

    health = qa.run_health("ref-s", "impl-s", "https://ref", "http://impl", tmp_path, impl_root=None, intro_settle_ms=100)
    names = {c["name"] for c in health["checks"]}
    assert names == {
        "impl-reachable", "stale-build", "unresolved-imports",
        "blank-viewport", "console-errors", "mobile-overflow",
    }
    assert health["pass"] is True


def test_band_width_checks_dom_layer_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Desktop-band widths (1024/1280/1600) catch layouts that break between
    breakpoints; they skip the loose rendered-canvas check."""
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1280)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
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
    assert qa._resolve_band_widths(args.band_widths, args.widths) == [1024, 1280, 1600]
    targeted = parser.parse_args(["https://ref", "http://impl", "c", "s", "--widths", "390"])
    assert qa._resolve_band_widths(targeted.band_widths, targeted.widths) is None
    explicit = parser.parse_args(
        ["https://ref", "http://impl", "c", "s", "--widths", "390", "--band-widths", "1280"]
    )
    assert qa._resolve_band_widths(explicit.band_widths, explicit.widths) == [1280]
    assert parser.parse_args(["https://ref", "http://impl", "c", "s", "--band-widths", "none"]).band_widths == "none"


def test_failing_page_check_fails_the_width(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda session, selectors: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda session: 900.0)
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
    monkeypatch.setattr(qa, "set_gpu_hidden", lambda *a: None)

    def fake_screenshot(session: str, path: Path) -> bool:
        Image.new("RGB", (40, 30), (next(frames),) * 3).save(path)
        return True

    monkeypatch.setattr(qa, "_screenshot", fake_screenshot)
    waited = qa.wait_slice_settled("s", tmp_path, hide_gpu=True)
    assert 0.8 < waited < qa.SLICE_SETTLE_CAP_S
