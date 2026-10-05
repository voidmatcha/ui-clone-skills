"""GPU per-surface evidence must never fall back to whole viewport frames."""

import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import qa


@pytest.fixture
def capture_stubs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Path]:
    monkeypatch.setattr(qa, "_open_at_width", lambda *args: None)
    monkeypatch.setattr(qa, "_scroll_to", lambda *args: None)
    monkeypatch.setattr(qa.time, "sleep", lambda *args: None)
    captures: list[Path] = []

    def frames(session: str, out_dir: Path, **kwargs: Any) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "frame.png"
        Image.new("RGB", (1440, 900), "red").save(path)
        captures.append(path)
        return [path]

    monkeypatch.setattr(qa, "capture_motion_frames", frames)
    monkeypatch.setattr(qa.canvas_motion, "motion_summary_from_paths", lambda *args: {"animates": True})
    monkeypatch.setattr(qa.canvas_motion, "motion_verdict", lambda *args: ("pass", "synthetic matched surface"))
    return captures


def surface() -> dict[str, Any]:
    return {"selector": "canvas", "bbox": {"x": 0, "y": 10914, "width": 1440, "height": 900},
            "fixed": True, "range": {"top": 10914, "bottom": 14000}}


@pytest.mark.parametrize("rect", [
    {"x": 0, "y": 10914, "width": 1440, "height": 900},
    {"x": 1440, "y": 0, "width": 400, "height": 900},
    {"x": 0, "y": 0, "width": 0, "height": 900},
    {"x": 0, "y": float("nan"), "width": 1440, "height": 900},
])
def test_invalid_live_region_cannot_pass(
    rect: dict[str, Any], capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "surface_viewport_rect", lambda *args: rect)
    result = qa.check_gpu_surface("ref", "impl", surface(), tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert capture_stubs == []
    assert qa.build_report("hero", "ref", "impl", {}, [result])["pass"] is False


def test_offscreen_gpu_target_retains_requested_and_observed_driver_evidence(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "_eval_text", lambda _session, _script: '{"driver":"native","offset":0}')
    monkeypatch.setattr(qa, "surface_viewport_rect", lambda *a: {
        "x": 0, "y": 4562, "width": 1440, "height": 900,
    })
    result = qa.check_gpu_surface("ref", "impl", surface(), tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert "reference target not reached" in result["reason"]
    assert result["scrollReachability"] == {
        "requestedOffset": 10914.0,
        "selectedDriver": "native",
        "observedOffset": 0.0,
        "liveReferenceRect": {"x": 0, "y": 4562, "width": 1440, "height": 900},
    }
    assert capture_stubs == []


def test_activated_sticky_surface_uses_live_rect_and_unique_paths(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    scrolls: list[float] = []
    monkeypatch.setattr(qa, "_scroll_to", lambda session, y: scrolls.append(y))

    def live_rect(*args: Any) -> dict[str, Any]:
        assert scrolls  # live rect measured after activation, not before scrolling
        return {"x": 100, "y": 50, "width": 400, "height": 500}

    monkeypatch.setattr(qa, "surface_viewport_rect", live_rect)
    results = [qa.check_gpu_surface("ref", "impl", surface(), tmp_path, ref_url="https://ref",
                                    impl_url="http://impl", surface_index=index) for index in (7, 8)]
    assert all(result["verdict"] == "pass" for result in results)
    assert all(result["captureRegion"] == [100, 50, 500, 550] for result in results)
    assert results[0]["artifactDir"] != results[1]["artifactDir"]
    assert len(set(capture_stubs)) == 4
    for path in capture_stubs:
        with Image.open(path.with_name("frame-crop.png")) as crop:
            assert crop.size == (400, 500)


@pytest.mark.parametrize("count", [0, 2])
def test_missing_or_ambiguous_reference_selector_fails_closed(
    count: int, capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "_eval_text", lambda *args: '{"count": ' + str(count) + '}')
    result = qa.check_gpu_surface("ref", "impl", surface(), tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert "missing, ambiguous" in result["reason"]
    assert capture_stubs == []


def test_reference_viewport_measurement_requires_one_match(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def eval_text(session: str, script: str) -> str:
        assert session == "ref"
        scripts.append(script)
        return json.dumps({"count": 1, "rect": {"x": 100, "y": 50, "width": 400, "height": 500}})

    monkeypatch.setattr(qa, "_eval_text", eval_text)
    assert qa.surface_viewport_rect("ref", "canvas.hero") == {"x": 100, "y": 50, "width": 400, "height": 500}
    assert 'querySelectorAll("canvas.hero")' in scripts[0]
    assert "nodes.length !== 1" in scripts[0]
    assert "getBoundingClientRect" in scripts[0]


def test_crop_frames_never_returns_full_frames_on_invalid_crop(tmp_path: Path) -> None:
    frame = tmp_path / "small.png"
    Image.new("RGB", (100, 100), "blue").save(frame)
    assert qa.crop_frames([frame], (0, 900, 100, 1000)) == []
    valid = qa.crop_frames([frame], (-10, -10, 50, 50))
    with Image.open(valid[0]) as crop:
        assert crop.size == (50, 50)


def test_actual_frame_dimensions_cannot_trigger_full_viewport_fallback(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa, "surface_viewport_rect", lambda *args: {"x": 0, "y": 800, "width": 1440, "height": 100})
    frame = tmp_path / "short.png"
    Image.new("RGB", (1440, 500), "red").save(frame)
    monkeypatch.setattr(qa, "capture_motion_frames", lambda *args, **kwargs: [frame])
    result = qa.check_gpu_surface("ref", "impl", surface(), tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert "invalid for one or more captured frames" in result["reason"]


def test_run_qa_assigns_distinct_surface_indices(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out = tmp_path / "hero"
    out.mkdir()
    (out / "recon.json").write_text(json.dumps({"gpuSurfaces": [surface(), surface()]}))
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"pass": True, "checks": []})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: {
        "pass": True, "width": 1440, "docHeightRef": 900, "docHeightImpl": 900, "slices": [],
    })
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    indices: list[int] = []

    def check(*args: Any, surface_index: int, **kwargs: Any) -> dict[str, Any]:
        indices.append(surface_index)
        return {"selector": "canvas", "verdict": "pass"}

    monkeypatch.setattr(qa, "check_gpu_surface", check)
    # A width override is diagnostic evidence, never a canonical six-width
    # acceptance pass, even when both GPU surface checks succeed.
    assert qa.run_qa("https://ref", "http://impl", "hero", "qa", ref_root=tmp_path,
                     widths_override=[1440], slice_threshold=0.03, ssim_threshold=0.9, jobs=1) == 1
    assert indices == [0, 1]
    report = json.loads((out / "fast-qa-iteration.json").read_text(encoding="utf-8"))
    assert report["scope"]["acceptanceEligible"] is False
    assert len(report["gpu"]) == 2
