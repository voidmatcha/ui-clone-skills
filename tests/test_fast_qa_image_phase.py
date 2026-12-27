"""Image phase receipts remain diagnostic, including timed non-video slides."""
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import qa, qa_page_state, qa_slice


def state(source: str = "slide-a.webp", **fields: Any) -> dict[str, Any]:
    return {"status": "captured", "truncated": False,
            "images": [{"source": source, "opacity": 1, **fields}]}


def shot(before: dict[str, Any], after: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"before": before, "after": before if after is None else after}


@pytest.mark.parametrize("other", [state("slide-b.webp"), state(opacity=0.5)])
def test_mismatched_image_state_is_attribution_unverified(other: dict[str, Any]) -> None:
    receipt = qa_page_state._image_phase_receipt(shot(state()), shot(state()), shot(other))
    assert receipt["status"] == "attribution-unverified"
    assert receipt["pixelVerdictUnchanged"] is True


def test_image_change_during_screenshot_and_before_selfcal_are_unverified() -> None:
    assert qa_page_state._image_phase_receipt(shot(state(), state("b")), shot(state()), shot(state()))["status"] == "attribution-unverified"
    receipt = qa_page_state._image_phase_receipt(shot(state()), shot(state("b")), shot(state()))
    assert "before self-calibration" in receipt["reason"]


def test_equal_source_receipts_do_not_certify_active_slide_or_pixels() -> None:
    receipt = qa_page_state._image_phase_receipt(shot(state()), shot(state()), shot(state()))
    assert receipt["status"] == "observed-state-equal"
    assert "do not certify" in receipt["reason"]


def test_same_asset_served_from_a_different_origin_is_the_same_observed_state() -> None:
    ref = state("https://cdn.example.com/a/1b2c_logo.svg?v=3", bounds={"x": 18, "y": 14})
    impl = state("http://127.0.0.1:8700/assets/1b2c_logo.svg", bounds={"x": 18, "y": 14})
    receipt = qa_page_state._image_phase_receipt(shot(ref), shot(ref), shot(impl))
    assert receipt["status"] == "observed-state-equal"


def test_background_url_and_other_asset_or_geometry_stay_unverified() -> None:
    ref = state('url("https://cdn.example.com/hero.jpg")', bounds={"x": 0})
    same = state('url("http://127.0.0.1:8700/img/hero.jpg")', bounds={"x": 0})
    assert qa_page_state._image_phase_receipt(shot(ref), shot(ref), shot(same))["status"] == "observed-state-equal"
    other_file = state('url("http://127.0.0.1:8700/img/hero-2.jpg")', bounds={"x": 0})
    moved = state('url("http://127.0.0.1:8700/img/hero.jpg")', bounds={"x": 40})
    for impl in (other_file, moved):
        assert qa_page_state._image_phase_receipt(shot(ref), shot(ref), shot(impl))["status"] == "attribution-unverified"


@pytest.mark.parametrize("incomplete", [
    {"status": "captured", "images": [], "truncated": True},
    state(sourceTruncated=True),
])
def test_truncated_receipt_cannot_claim_equal_state(incomplete: dict[str, Any]) -> None:
    assert qa_page_state._image_phase_receipt(shot(incomplete), shot(incomplete), shot(incomplete))["status"] == "attribution-unverified"


def test_unavailable_image_probe_is_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any) -> str:
        raise RuntimeError("unavailable")

    monkeypatch.setattr(qa_page_state, "_eval_text", fail)
    assert qa_page_state._visible_image_state("ref")["status"] == "unavailable"


def test_generic_browser_probe_captures_background_and_filters_hidden_ancestor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup = """
      global.innerWidth = 100; global.innerHeight = 100;
      const css = {display: 'block', visibility: 'visible', opacity: '1',
        backgroundImage: 'none', transform: 'none'};
      const bounds = {x: 0, y: 0, left: 0, top: 0, right: 50, bottom: 50, width: 50, height: 50};
      const image = {tagName: 'IMG', currentSrc: 'slide.webp', parentElement: null,
        css, getBoundingClientRect: () => bounds};
      const hidden = {...image, parentElement: {css: {...css, opacity: '0'}, parentElement: null}};
      const visibleOverride = {...image, currentSrc: 'override.webp',
        parentElement: {css: {...css, visibility: 'hidden'}, parentElement: null}};
      const background = {...image, tagName: 'DIV', css: {...css, backgroundImage: 'url("other.webp")'}};
      const offscreen = {...image, getBoundingClientRect: () => ({...bounds, left: 200})};
      global.document = {querySelectorAll: () => [image, hidden, visibleOverride, background, offscreen]};
      global.getComputedStyle = node => node.css;
    """

    def evaluate(_session: str, script: str) -> str:
        return subprocess.run(
            ["node", "-e", setup + "process.stdout.write(" + script + ");"],
            check=True, capture_output=True, text=True, timeout=10,
        ).stdout

    monkeypatch.setattr(qa_page_state, "_eval_text", evaluate)
    receipt = qa_page_state._visible_image_state("synthetic")
    assert receipt["status"] == "captured"
    assert [image["kind"] for image in receipt["images"]] == ["img", "img", "background"]
    assert receipt["images"][1]["source"] == "override.webp"
    assert receipt["truncated"] is False
    assert len(json.dumps(receipt)) < 1536


@pytest.mark.parametrize("count,offscreen,truncated", [
    (3100, True, False), (3100, False, True), (20001, True, True),
])
def test_image_probe_budgets_visible_nodes_without_hiding_total_scan_limit(
    monkeypatch: pytest.MonkeyPatch, count: int, offscreen: bool, truncated: bool,
) -> None:
    setup = """
      global.innerWidth = 100; global.innerHeight = 100;
      const css = {display:'block', visibility:'visible', opacity:'1', backgroundImage:'none', transform:'none'};
      const box = {x:0,y:0,left:0,top:0,right:50,bottom:50,width:50,height:50};
      const node = {tagName:'DIV',parentElement:null,css,getBoundingClientRect:()=>(BOX)};
      const image = {...node,tagName:'IMG',currentSrc:'late.webp',getBoundingClientRect:()=>box};
      global.document = {querySelectorAll:()=>[...Array(COUNT).fill(node),image]};
      global.getComputedStyle = node=>node.css;
    """.replace("BOX", "{...box,left:200}" if offscreen else "box").replace("COUNT", str(count))

    def evaluate(_session: str, script: str) -> str:
        return subprocess.run(
            ["node", "-e", setup + "process.stdout.write(" + script + ");"],
            check=True, capture_output=True, text=True, timeout=10,
        ).stdout

    monkeypatch.setattr(qa_page_state, "_eval_text", evaluate)
    receipt = qa_page_state._visible_image_state("synthetic")
    assert receipt["truncated"] is truncated
    assert len(receipt["images"]) == (0 if truncated else 1)


def test_image_probe_observes_only_post_normalization_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    def normalize(_session: str) -> dict[str, bool]:
        events.append("normalize")
        return {"ok": True}

    def probe(_session: str) -> dict[str, Any]:
        events.append("probe")
        return state()

    def screenshot(_session: str, _path: Path) -> bool:
        events.append("shot")
        return True

    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", normalize)
    monkeypatch.setattr(qa_page_state, "_visible_image_state", probe)
    monkeypatch.setattr(qa_page_state, "_screenshot", screenshot)
    captured, normalization, observed = qa_page_state._image_observed_screenshot("ref", tmp_path / "shot.png")
    assert captured and normalization == {"ok": True}
    assert observed["before"] == observed["after"]
    assert events == ["normalize", "probe", "shot", "probe"]


@pytest.mark.parametrize("toggle", [False, True])
def test_different_timed_slides_retain_pixel_failure_and_video_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toggle: bool,
) -> None:
    monkeypatch.setattr(qa_page_state, "_visible_image_state", lambda session: state(session + ".webp"))
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})
    monkeypatch.setattr(qa_slice, "set_gpu_hidden", lambda *_args: None)
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda *_args: [])

    def capture(session: str, path: Path) -> bool:
        Image.new("RGB", (20, 20), "red" if session == "ref" else "blue").save(path)
        return True

    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa_page_state, "_screenshot", capture)
    row = qa.capture_and_compare_slice(
        "ref", "impl", 0, width=20, slice_dir=tmp_path, toggle=toggle,
        gpu_selectors=[], gpu_surfaces=[], slice_threshold=0.03, ssim_threshold=0.9,
        rendered_check=False,
    )
    assert row["pass"] is False
    assert row["diffFraction"] > 0.03
    assert row["selfCalibration"]["pass"] is True
    assert row["imagePhase"]["status"] == "attribution-unverified"
    assert row["mediaPhase"]["status"] == "no-visible-video"
    markdown = qa.build_markdown({"component": "synthetic", "pass": False, "widths": {"20": {
        "pass": False, "docHeightRef": 20, "docHeightImpl": 20, "slices": [row],
    }}})
    assert "FAIL — image attribution unverified" in markdown
    assert "raw pixel metrics remain failures" in markdown
