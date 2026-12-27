from __future__ import annotations

import json
from pathlib import Path

import pytest

from ui_clone.fast import gpu


def test_gpu_check_requires_recon(tmp_path: Path) -> None:
    assert gpu.run_gpu_check("http://impl", "demo", "sess", ref_root=tmp_path) == 2
    result = json.loads((tmp_path / "demo" / "gpu-composite.json").read_text())
    assert result["pass"] is False


def test_gpu_check_reuses_final_qa_liveness_matcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    wrapper = out / "init-wrapper.js"
    wrapper.write_text("// probe", encoding="utf-8")
    (out / "recon.json").write_text(
        json.dumps(
            {
                "introSettleMs": 0,
                "artifacts": {"initWrapper": str(wrapper)},
                "gpuSurfaces": [
                    {
                        "selector": "#hero",
                        "contextType": "WEBGL2",
                        "bbox": {"x": 0, "y": 0, "width": 100, "height": 100},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        gpu,
        "impl_gpu_surfaces",
        lambda *a, **k: [
            {"surface": "WEBGL2", "rect": {"x": 0, "y": 0, "w": 100, "h": 100}}
        ],
    )
    assert gpu.run_gpu_check("http://impl", "demo", "sess", ref_root=tmp_path) == 0
    result = json.loads((out / "gpu-composite.json").read_text())
    assert result["pass"] is True
    assert result["status"] == "PASS"
    assert result["otherReferenceSurfaceCount"] == 0
    assert result["checks"][0]["selector"] == "#hero"


@pytest.mark.parametrize(
    ("surfaces", "implementation", "status", "exit_code"),
    [
        ([], [], "NO_TARGETS", 0),
        ([{"contextType": "CANVAS2D"}], [], "NO_TARGETS", 0),
        ([{"contextType": "CANVAS2D"}, {"contextType": "CANVAS_UNKNOWN"}], [], "NO_TARGETS", 0),
        (None, [], "NO_TARGETS", 0),
        ([], None, "FAIL", 1),
    ],
)
def test_composite_reports_empty_coverage_without_certifying_pixels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    surfaces: list[dict[str, str]] | None,
    implementation: list[object] | None,
    status: str,
    exit_code: int,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    (out / "init-wrapper.js").write_text("// probe", encoding="utf-8")
    (out / "recon.json").write_text(json.dumps({"gpuSurfaces": surfaces}), encoding="utf-8")
    monkeypatch.setattr(gpu, "impl_gpu_surfaces", lambda *args: implementation)
    assert gpu.run_gpu_check("http://impl", "demo", "sess", ref_root=tmp_path) == exit_code
    result = json.loads((out / "gpu-composite.json").read_text())
    assert result["pass"] is (exit_code == 0)
    assert result["status"] == status
    assert result["referenceLiveSurfaceCount"] == 0
    assert result["otherReferenceSurfaceCount"] == len(surfaces or [])
    output = capsys.readouterr().out
    assert status in output and "PASS" not in output
    if implementation is not None:
        assert result["checks"] == []
        assert "WebGL" in output and "WebGPU" in output
    else:
        assert "probe failed" in result["checks"][0]["reason"]
