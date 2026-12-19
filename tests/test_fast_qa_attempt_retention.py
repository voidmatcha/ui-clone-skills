"""A later QA run must not rewrite images referenced by an earlier report."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ui_clone.fast import qa


def test_page_checks_read_motion_from_recon_root_and_write_to_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui_clone.fast import qa_content, qa_motion

    source_root = tmp_path / "source"
    source_root.mkdir()
    (source_root / "motion.json").write_text('{"motions":[{"name":"intro"}]}')
    artifact_root = tmp_path / "attempt"
    seen: dict[str, object] = {}

    def motion(_ref: str, _impl: str, *, out_dir: Path, motion: dict, **_kwargs: object) -> list:
        seen["motion"] = motion
        seen["out_dir"] = out_dir
        return []

    monkeypatch.setattr(qa_motion, "run_motion_checks", motion)
    monkeypatch.setattr(qa_content, "run_content_checks", lambda *_args, **_kwargs: [])
    qa.run_page_checks("ref", "impl", width=1440, ref_root=artifact_root, recon=None, source_root=source_root)
    assert seen["motion"] == {"motions": [{"name": "intro"}]}
    assert seen["out_dir"] == artifact_root / "checks" / "1440"


def test_final_iteration_and_interrupted_attempt_keep_prior_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(qa, "load_recon", lambda _root: None)
    monkeypatch.setattr(qa, "resolve_widths", lambda _recon, override: list(override or qa.DEFAULT_WIDTHS))
    monkeypatch.setattr(qa, "_run_agent_browser", lambda _args: None)
    monkeypatch.setattr(qa, "detect_dom_strategy", lambda _root: {"strategy": "components"})

    def health(_ref: str, _impl: str, _ref_url: str, _impl_url: str, out_root: Path, **_kwargs: object) -> dict:
        health_file = out_root / "_health" / "marker.txt"
        health_file.parent.mkdir(parents=True)
        health_file.write_text("healthy")
        return {"pass": True, "checks": []}

    monkeypatch.setattr(qa, "run_health", health)
    attempt = 0

    def width(_ref: str, _impl: str, width: int, *, ref_root: Path, source_root: Path, **_kwargs: object) -> dict:
        nonlocal attempt
        if width == 1440:
            attempt += 1
        assert source_root == tmp_path / "ref" / "page"
        image = ref_root / "slices" / str(width) / "dom-000000-ref.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(f"attempt-{attempt}".encode())
        if attempt == 3:
            raise RuntimeError("interrupted capture")
        return {
            "width": width,
            "docHeightRef": 900,
            "docHeightImpl": 900,
            "heightPass": True,
            "sections": [],
            "checks": [],
            "slices": [{"pass": True, "diffFraction": 0.0, "ssim": 1.0, "offset": 0,
                        "refPath": str(image), "implPath": str(image), "diffPath": str(image)}],
            "sectionQuick": [],
            "pass": True,
        }

    monkeypatch.setattr(qa, "run_width", width)

    def run(widths_override: list[int] | None) -> int:
        return qa.run_qa(
            "https://example.test/", "http://127.0.0.1:4173/", "page", "attempt-test",
            ref_root=tmp_path / "ref", widths_override=widths_override,
            slice_threshold=0.03, ssim_threshold=0.9,
            band_widths=list(qa.DEFAULT_BAND_WIDTHS) if widths_override is None else [], jobs=1,
            scope="responsive",
        )

    assert run(None) == 0
    final_report_path = tmp_path / "ref" / "page" / "fast-qa.json"
    final_bytes = final_report_path.read_bytes()
    final_report = json.loads(final_bytes)
    final_image = Path(final_report["widths"]["1440"]["slices"][0]["refPath"])
    assert final_image.read_bytes() == b"attempt-1"
    assert (Path(final_report["scope"]["artifactRoot"]) / "fast-qa.json").read_bytes() == final_bytes

    assert run([1440]) == 0
    iteration_report = json.loads((tmp_path / "ref" / "page" / "fast-qa-iteration.json").read_text())
    iteration_image = Path(iteration_report["widths"]["1440"]["slices"][0]["refPath"])
    assert iteration_image.read_bytes() == b"attempt-2"
    assert iteration_image != final_image
    assert final_image.read_bytes() == b"attempt-1"
    assert final_report_path.read_bytes() == final_bytes

    # A crashed sweep is recorded as a failing iteration report, never raised
    # past a stale or missing report.
    assert run([1440]) == 1
    crashed = json.loads((tmp_path / "ref" / "page" / "fast-qa-iteration.json").read_text())
    assert crashed["pass"] is False
    assert "interrupted capture" in crashed["scope"]["error"]
    assert final_image.read_bytes() == b"attempt-1"
    assert iteration_image.read_bytes() == b"attempt-2"
    assert final_report_path.read_bytes() == final_bytes
    assert len(list((tmp_path / "ref" / "page" / "qa-attempts").iterdir())) == 3
