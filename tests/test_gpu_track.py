"""GPU reconstruction guidance preserves correspondence and evidence gaps."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import gpu_track


def surface(**updates: Any) -> dict[str, Any]:
    return {"id": "cubes", "selector": "#cubes canvas", "contextType": "WEBGL2", "driver": "three",
            "bbox": {"x": 0, "y": 900, "width": 1440, "height": 900}, "fixed": True,
            "range": {"top": 900, "bottom": 4500}, **updates}


def result(**updates: Any) -> dict[str, Any]:
    return {"surfaceIndex": 0, "selector": "#cubes canvas", "implLive": True, "verdict": "pass",
            "captureScrollY": 900, "refAnimates": False, "implAnimates": False,
            "motionSummaries": {"ref": {"frameCount": 6, "animates": False},
                                "impl": {"frameCount": 6, "animates": False}},
            "samplingContext": {"ref": {"visibility": "visible-at-boundaries"},
                                "impl": {"visibility": "visible-at-boundaries"}}, **updates}


def plan(s: dict[str, Any] | None = None, r: dict[str, Any] | None = None) -> dict[str, Any]:
    return gpu_track.build_track({"gpuSurfaces": [s or surface()]}, {"gpu": [r or result()]})


def test_stationary_palette_match_does_not_certify_gpu_fidelity() -> None:
    p = plan()
    row = p["surfaces"][0]
    assert p["informationalOnly"] and not p["wholeCloneCertified"]
    assert row["sourceVerdict"] == "pass"
    assert row["sampledMotion"]["status"] == "pass"
    assert row["runtimeContext"]["status"] == "pass"
    assert row["pixelFidelity"]["status"] == row["inputResponse"]["status"] == "unknown"
    assert row["scrollTrajectory"] == {"status": "unknown", "plannedOffsets": [900.0, 2250.0, 3600.0],
                                       "observedCaptureOffset": 900.0, "requiresReturn": True}
    assert "stationary reference sample" in " ".join(row["issues"])
    assert "Three.js" in " ".join(row["reconstructionSteps"])


def test_live_reference_with_static_clone_requests_renderer_rebuild() -> None:
    row = plan(r=result(implLive=False, verdict="fail"))["surfaces"][0]
    assert row["runtimeContext"]["status"] == "fail"
    assert row["sourceVerdict"] == "fail"
    assert "rebuild a live implementation renderer" in row["issues"]
    assert "shader programs" in " ".join(row["reconstructionSteps"])


@pytest.mark.parametrize("qa", [[], [result(selector="#other canvas")], [result(surfaceIndex=1)],
                                 [result(surfaceIndex=True)], [result(), result()]])
def test_mismatched_or_duplicate_correspondence_never_credits_a_result(qa: list[dict[str, Any]]) -> None:
    p = gpu_track.build_track({"gpuSurfaces": [surface()]}, {"gpu": qa})
    row = p["surfaces"][0]
    assert row["sourceVerdict"] == "unknown"
    assert row["runtimeContext"]["status"] == "unknown"
    assert row["sampledMotion"]["status"] == "unknown"
    assert any("result" in s for s in row["issues"])


def test_ordered_surfaces_cannot_reuse_qa_for_a_different_reference() -> None:
    p = gpu_track.build_track({"gpuSurfaces": [surface(selector="#other"), surface()]}, {"gpu": [result()]})
    assert p["unassignedResultCount"] == 1
    assert all(row["sourceVerdict"] == "unknown" for row in p["surfaces"])


@pytest.mark.parametrize("changes", [
    {"motionSummaries": {}},
    {"motionSummaries": {"ref": {"frameCount": 6}, "impl": {"frameCount": 1}}},
    {"motionSummaries": {"ref": {"frameCount": True}, "impl": {"frameCount": 6}}},
    {"samplingContext": {}},
    {"samplingContext": {"ref": {"visibility": "hidden"}, "impl": {"visibility": "visible-at-boundaries"}}},
])
def test_partial_or_hidden_samples_remain_unknown(changes: dict[str, Any]) -> None:
    row = plan(r=result(**changes))["surfaces"][0]
    assert row["sampledMotion"]["status"] == "unknown"
    assert row["sourceVerdict"] == "pass"
    assert "paired visible frame sampling incomplete" in row["issues"]


@pytest.mark.parametrize("raw", [None, {}, {"gpuSurfaces": "canvas"}])
def test_unknown_inventory_cannot_become_recorded_empty(raw: dict[str, Any] | None) -> None:
    p = gpu_track.build_track(raw)
    assert p["inventoryStatus"] == "unknown"
    assert p["surfaceCount"] == 0
    assert "No GPU surface inventory was recorded." in gpu_track.markdown(p)


def test_recorded_empty_inventory_is_distinct() -> None:
    p = gpu_track.build_track({"gpuSurfaces": []})
    assert p["inventoryStatus"] == "recorded"
    assert "The recorded inventory contains no GPU surfaces." in gpu_track.markdown(p)


@pytest.mark.parametrize("changes", [
    {"bbox": {"x": 0, "y": 0, "width": 0, "height": 900}},
    {"bbox": {"x": 0, "y": 0, "width": float("nan"), "height": 900}},
    {"bbox": {"x": 0, "y": 0, "width": True, "height": 900}},
    {"range": {"top": 900, "bottom": 1200}},
    {"range": {"top": True, "bottom": 4500}},
])
def test_invalid_geometry_cannot_produce_valid_capture_plan(changes: dict[str, Any]) -> None:
    row = plan(s=surface(**changes))["surfaces"][0]
    assert row["scrollTrajectory"]["plannedOffsets"] == []
    assert any("invalid" in text for text in row["issues"])


def test_nonfixed_canvas_position_and_source_type_are_preserved() -> None:
    row = plan(s=surface(contextType="2D", fixed=False, driver="unknown"))["surfaces"][0]
    assert row["track"] == "canvas"
    assert row["runtimeContext"]["status"] == "not-required"
    assert row["scrollTrajectory"]["plannedOffsets"] == [750.0]
    assert "Canvas 2D draw commands" in " ".join(row["reconstructionSteps"])


def test_video_reconstruction_is_not_routed_as_shader() -> None:
    row = plan(s=surface(contextType="VIDEO"))["surfaces"][0]
    assert row["track"] == "media"
    assert "video asset" in " ".join(row["reconstructionSteps"])
    assert "shader" not in " ".join(row["reconstructionSteps"])


def test_build_does_not_modify_saved_evidence() -> None:
    reference, qa = {"gpuSurfaces": [surface()]}, {"gpu": [result()]}
    a, b = copy.deepcopy(reference), copy.deepcopy(qa)
    gpu_track.build_track(reference, qa)
    assert reference == a and qa == b


def test_unknown_context_and_malformed_items_are_retained() -> None:
    p = gpu_track.build_track({"gpuSurfaces": [None, surface(contextType=["WEBGL2"])]}, {"gpu": [None]})
    assert len(p["surfaces"]) == 2
    assert p["surfaces"][1]["runtimeContext"]["status"] == "unknown"
    assert "identify the context" in " ".join(p["surfaces"][1]["reconstructionSteps"])


def test_cli_writes_plan_without_changing_inputs(tmp_path: Path) -> None:
    reference = tmp_path / "recon.json"
    qa = tmp_path / "qa.json"
    reference.write_text(json.dumps({"gpuSurfaces": [surface()]}))
    qa.write_text(json.dumps({"gpu": [result(implLive=False, verdict="fail")]}))
    output = tmp_path / "plan" / "gpu.json"
    before = reference.read_bytes(), qa.read_bytes()
    completed = subprocess.run([sys.executable, "-m", "ui_clone.fast.gpu_track", "--recon", str(reference),
                                "--qa", str(qa), "--out", str(output)], capture_output=True, text=True,
                               check=True, timeout=15)
    assert "1 surfaces" in completed.stdout
    assert json.loads(output.read_text())["counts"]["fail"] == 1
    assert "rebuild a live implementation renderer" in output.with_suffix(".md").read_text()
    assert before == (reference.read_bytes(), qa.read_bytes())


@pytest.mark.parametrize("collision", ["reference", "qa", "markdown", "alias", "sidecar"])
def test_plan_cannot_replace_evidence(tmp_path: Path, collision: str, monkeypatch: pytest.MonkeyPatch) -> None:
    reference, qa, output = (tmp_path / name for name in ("recon.json", "qa.json", "plan.json"))
    reference.write_text('{"gpuSurfaces":[]}')
    qa.write_text("{}")
    if collision == "alias":
        output.hardlink_to(qa)
    if collision == "sidecar":
        output.with_suffix(".md").symlink_to(reference)
    target = {"reference": reference, "qa": qa, "markdown": output.with_suffix(".md")}.get(collision, output)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    monkeypatch.setattr(sys, "argv", ["gpu_track", "--recon", str(reference), "--qa", str(qa), "--out", str(target)])
    with pytest.raises(SystemExit) as exc:
        gpu_track.main()
    assert exc.value.code == 2
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before
