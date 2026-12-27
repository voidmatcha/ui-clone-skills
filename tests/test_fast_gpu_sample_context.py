"""GPU motion verdicts require observed sampling visibility, never assumed focus."""

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import qa, qa_browser, qa_gpu, qa_health


def browser_context(**updates: Any) -> dict[str, Any]:
    return {
        "hidden": False, "visibilityState": "visible", "readyState": "complete",
        "documentAgeMs": 12000, "timeOriginMs": 1700000000000, "wallTimeMs": 1700000012000,
        "loadEventAgeMs": 4000, "viewport": {"width": 1440, "height": 900, "devicePixelRatio": 1},
        "scroll": {"x": 0, "y": 900}, **updates,
    }


@pytest.fixture(autouse=True)
def no_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("unit tests must not invoke agent-browser")
    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)


def test_probe_records_age_without_inventing_readiness_age(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []

    def evaluate(_session: str, script: str) -> str:
        scripts.append(script)
        return json.dumps(browser_context())

    monkeypatch.setattr(qa_gpu, "_eval_text", evaluate)
    result = qa_gpu.gpu_sample_context("ref")
    assert result["status"] == "observed"
    assert result["documentAgeMs"] == 12000
    assert result["loadEventAgeMs"] == 4000
    assert result["scroll"] == {"x": 0, "y": 900}
    assert result["viewport"]["width"] == 1440
    assert result["hostMonotonicSeconds"] > 0
    assert result["hostWallTime"]
    assert result["probeDurationMs"] >= 0
    assert not any("readinessAge" in key or "SinceReadiness" in key for key in result)
    assert scripts[0].startswith("(() => {")
    assert "document.hidden" in scripts[0] and "performance.now()" in scripts[0]


@pytest.mark.parametrize("updates", [
    {"hidden": None}, {"hidden": "false"}, {"visibilityState": None}, {"readyState": "unknown"},
    {"documentAgeMs": float("nan")}, {"timeOriginMs": -1}, {"wallTimeMs": True},
    {"viewport": {"width": 0, "height": 900, "devicePixelRatio": 1}},
    {"scroll": {"x": 0, "y": float("inf")}}, {"loadEventAgeMs": "soon"},
])
def test_partial_or_malformed_probe_is_not_verified_visible(
    updates: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a: json.dumps(browser_context(**updates)))
    result = qa_gpu.gpu_sample_context("impl")
    assert result["status"] == "unavailable"
    assert result["error"]


def test_failed_eval_is_retained_and_does_not_assume_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    def failed(*_args: Any) -> str:
        raise RuntimeError("browser disconnected")
    monkeypatch.setattr(qa_gpu, "_eval_text", failed)
    result = qa_gpu.gpu_sample_context("impl")
    assert result["status"] == "unavailable"
    assert result["error"] == "browser disconnected"
    assert "hidden" not in result


@pytest.fixture
def gpu_stubs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    order: list[str] = []
    monkeypatch.setattr(qa_gpu, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda *_a: None)
    monkeypatch.setattr(qa.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(qa_gpu, "scroll_reachability", lambda *_a: {})
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *_a: {"x": 0, "y": 0, "width": 8, "height": 8})

    def capture(session: str, out_dir: Path, *, count: int, window_s: float) -> list[Path]:
        order.append(f"{session}:frames")
        assert count == qa_gpu.GPU_FRAME_COUNT and window_s == qa_gpu.GPU_FRAME_WINDOW_S
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "frame.png"
        Image.new("RGB", (8, 8), "red").save(path)
        return [path]

    monkeypatch.setattr(qa_gpu, "capture_motion_frames", capture)
    monkeypatch.setattr(qa_gpu.canvas_motion, "motion_summary_from_paths", lambda paths: {
        "frameCount": len(paths), "meanFrameDelta": 2.74 if "ref" in str(paths[0]) else 0,
        "animates": "ref" in str(paths[0]), "palettes": [],
    })
    return order


def check(tmp_path: Path) -> dict[str, Any]:
    return qa.check_gpu_surface("ref", "impl", {
        "selector": "canvas", "bbox": {"x": 0, "y": 0, "width": 8, "height": 8}, "fixed": True,
    }, tmp_path, ref_url="https://ref", impl_url="http://impl")


@pytest.mark.parametrize("side,phase", [("ref", 0), ("ref", 1), ("impl", 0), ("impl", 1)])
@pytest.mark.parametrize("condition", ["hidden", "unavailable"])
def test_unmeasurable_context_cannot_be_classified_as_product_freeze(
    side: str, phase: int, condition: str, gpu_stubs: list[str],
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    calls = {"ref": 0, "impl": 0}

    def evaluate(session: str, _script: str) -> str:
        index = calls[session]
        calls[session] += 1
        gpu_stubs.append(f"{session}:context-{index}")
        if session == side and index == phase:
            if condition == "unavailable":
                raise RuntimeError("probe unavailable")
            return json.dumps(browser_context(hidden=True, visibilityState="hidden"))
        return json.dumps(browser_context())

    monkeypatch.setattr(qa_gpu, "_eval_text", evaluate)
    monkeypatch.setattr(qa_gpu.canvas_motion, "motion_verdict", lambda *_a: pytest.fail("unmeasurable samples cannot grade"))
    result = check(tmp_path)
    assert result["verdict"] == "incomplete"
    assert "UNMEASURABLE" in result["reason"]
    expected = "hidden" if condition == "hidden" else "unverified"
    assert result["samplingContext"][side]["visibility"] == expected
    assert result["refAnimates"] is True and result["implAnimates"] is False
    assert result["motionSummaries"]["ref"]["meanFrameDelta"] == 2.74
    assert result["motionSummaries"]["impl"]["meanFrameDelta"] == 0
    assert qa.build_report("hero", "ref", "impl", {}, [result])["pass"] is False
    for name in ("ref", "impl"):
        assert [row for row in gpu_stubs if row.startswith(name)] == [f"{name}:context-0", f"{name}:frames", f"{name}:context-1"]
    receipt = json.loads(Path(result["samplingContext"][side]["path"]).read_text())
    assert receipt["sampleEndedMonotonicSeconds"] >= receipt["sampleStartedMonotonicSeconds"]
    assert receipt["sampleStartedWallTime"] and receipt["sampleEndedWallTime"]
    assert receipt["capturedFrameCount"] == 1


@pytest.mark.parametrize("verdict", ["pass", "fail"])
def test_visible_context_preserves_existing_motion_verdict(
    verdict: str, gpu_stubs: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a: json.dumps(browser_context()))
    monkeypatch.setattr(qa_gpu.canvas_motion, "motion_verdict", lambda *_a: (verdict, "existing motion verdict"))
    result = check(tmp_path)
    assert result["verdict"] == verdict
    assert result["reason"] == "existing motion verdict"
    assert all(row["visibility"] == "visible-at-boundaries" for row in result["samplingContext"].values())


def test_known_hidden_is_not_lost_when_other_context_fields_fail(
    gpu_stubs: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a: '{"hidden": true}')
    result = check(tmp_path)
    assert result["verdict"] == "incomplete"
    assert result["samplingContext"]["ref"]["visibility"] == "hidden"


def test_both_pages_are_sampled_at_the_same_time(
    gpu_stubs: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    together = threading.Barrier(2, timeout=5)
    plain = qa_gpu.capture_motion_frames

    def capture(session: str, out_dir: Path, *, count: int, window_s: float) -> list[Path]:
        together.wait()  # Breaks when one side waits for the other to finish.
        return plain(session, out_dir, count=count, window_s=window_s)

    monkeypatch.setattr(qa_gpu, "capture_motion_frames", capture)
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a: json.dumps(browser_context()))
    monkeypatch.setattr(qa_gpu.canvas_motion, "motion_verdict", lambda *_a: ("pass", "same"))
    assert check(tmp_path)["verdict"] == "pass"
