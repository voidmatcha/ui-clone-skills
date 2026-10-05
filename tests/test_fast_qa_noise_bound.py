"""Independent-reload calibration and the noise-bound grade (synthetic images).

noise-bound is neither pass nor fail: a failing row whose clone differs from
the reference no more than the reference differs from an independent reload of
itself. It must never count toward a PASS or acceptance.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import qa, repair_plan


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("unexpected real agent-browser command")

    monkeypatch.setattr(qa, "_run_agent_browser", forbidden)


def patched(box: tuple[int, int, int, int]) -> Image.Image:
    image = Image.new("RGB", (100, 100), (0, 0, 0))
    image.paste((255, 255, 255), box)
    return image


def failing_row(tmp_path: Path, impl: Image.Image, **extra: Any) -> dict[str, Any]:
    ref = Image.new("RGB", (100, 100), (0, 0, 0))
    row = qa.compare_slice(
        ref, impl, calibration_image=ref.copy(), gpu_rects=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        ref_out=tmp_path / "ref.png", impl_out=tmp_path / "impl.png", diff_out=tmp_path / "diff.png",
    )
    row.update({"offset": 0, "maskRects": [], **extra})
    return row


def grade(row: dict[str, Any], reload_image: Image.Image) -> dict[str, Any]:
    return qa.apply_independent_calibration(
        row, reload_image, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )


def test_same_session_calibration_records_its_source_and_is_blind(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert row["selfCalibration"]["source"] == "sameSession"
    assert row["selfCalibration"]["diffFraction"] == 0.0
    assert row["pass"] is False
    assert qa.needs_independent_calibration(row, 0.03, 0.90) is True


def test_clone_within_reload_noise_is_noise_bound_never_pass(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, patched((60, 60, 80, 80)))
    assert row["status"] == "noise-bound"
    assert row["pass"] is False
    assert row["independentCalibration"]["source"] == "independentReload"
    assert qa.slice_measurement_status(row) == "noise-bound"


def test_clone_worse_than_reload_noise_stays_fail(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 40, 40)))
    grade(row, patched((60, 60, 80, 80)))
    assert "status" not in row
    assert row["pass"] is False
    assert qa.slice_measurement_status(row) == "measured"


def test_stable_reload_cannot_excuse_a_failure(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, Image.new("RGB", (100, 100), (0, 0, 0)))
    assert row["independentCalibration"]["informative"] is False
    assert "status" not in row


def test_wildly_unstable_reload_is_not_a_license(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, Image.new("RGB", (100, 100), (255, 255, 255)))
    assert row["independentCalibration"]["measurable"] is False
    assert "status" not in row


def test_ssim_must_also_be_within_the_noise(tmp_path: Path) -> None:
    # The pixel diff is within the reload noise, but the clone's structure is
    # far worse: a thin full-height stripe pattern scores a much lower SSIM
    # than a compact patch, so SSIM alone must keep this a FAIL.
    stripes = Image.new("RGB", (100, 100), (0, 0, 0))
    for x in range(0, 100, 10):
        stripes.paste((255, 255, 255), (x, 0, x + 1, 100))
    row = failing_row(tmp_path, stripes)
    grade(row, patched((50, 50, 90, 90)))
    calibration = row["independentCalibration"]
    assert row["diffFraction"] <= calibration["diffFraction"]
    assert row["ssim"] < calibration["ssim"] - qa.NOISE_BOUND_SSIM_MARGIN
    assert "status" not in row


def test_eligibility_excludes_rows_noise_bound_must_not_hide(tmp_path: Path) -> None:
    base = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert qa.needs_independent_calibration(base, 0.03, 0.90) is True
    widened = {**base, "effectiveSliceThreshold": 0.05}
    assert qa.needs_independent_calibration(widened, 0.03, 0.90) is False
    assert qa.needs_independent_calibration({**base, "rendered": {"pass": False}}, 0.03, 0.90) is False
    assert qa.needs_independent_calibration({**base, "reason": "screenshot capture failed"}, 0.03, 0.90) is False
    assert qa.needs_independent_calibration(
        {**base, "mediaPhase": {"status": "visible-video-phase-unverified"}}, 0.03, 0.90) is False
    assert qa.needs_independent_calibration(
        {**base, "selfCalibration": {"pass": False}}, 0.03, 0.90) is False
    assert qa.needs_independent_calibration({**base, "pass": True}, 0.03, 0.90) is False


def stub_browser(monkeypatch: pytest.MonkeyPatch, frame: Image.Image) -> dict[str, int]:
    calls = {"reload": 0, "shots": 0}

    def reload(_session: str) -> None:
        calls["reload"] += 1

    def shot(_session: str, path: Path) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        calls["shots"] += 1
        frame.save(path)
        return True, {"ok": True}, {}

    monkeypatch.setattr(qa, "_reload", reload)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_a, **_k: None)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *_a, **_k: False)
    monkeypatch.setattr(qa, "_scroll_to", lambda *_a, **_k: None)
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *_a, **_k: 0.0)
    monkeypatch.setattr(qa, "set_gpu_hidden", lambda *_a, **_k: None)
    monkeypatch.setattr(qa, "_image_observed_screenshot", shot)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    return calls


def run_cal(tmp_path: Path, rows: list[dict[str, Any]]) -> int:
    return qa.run_independent_calibration(
        "ref", rows, width=1440, slice_dir=tmp_path, ref_root=tmp_path, gpu_selectors=[],
        hidden=False, intro_settle_ms=None, slice_threshold=0.03, ssim_threshold=0.90,
    )


def test_reload_happens_once_per_width_and_only_when_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = stub_browser(monkeypatch, patched((60, 60, 80, 80)))
    clean = {"pass": True, "offset": 0, "diffFraction": 0.0}
    assert run_cal(tmp_path, [clean]) == 0
    assert calls == {"reload": 0, "shots": 0}
    first = failing_row(tmp_path / "a", patched((0, 0, 20, 20)), offset=0)
    second = failing_row(tmp_path / "b", patched((0, 0, 20, 20)), offset=900)
    assert run_cal(tmp_path, [clean, first, second]) == 2
    assert calls == {"reload": 1, "shots": 2}
    assert first["status"] == second["status"] == "noise-bound"


def test_failed_reload_capture_leaves_row_failing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_browser(monkeypatch, patched((60, 60, 80, 80)))
    monkeypatch.setattr(qa, "_image_observed_screenshot", lambda *_a: (False, {}, {}))
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert run_cal(tmp_path, [row]) == 0
    assert "status" not in row
    assert row["independentCalibration"]["measurable"] is False


def width_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    noise = [row["offset"] for row in rows if row.get("status") == "noise-bound"]
    return {
        "width": 1440, "pass": False, "heightPass": True, "docHeightRef": 2000, "docHeightImpl": 2000,
        "checks": [], "sections": [], "slices": rows,
        "noiseBound": {"offsets": noise, "count": len(noise), "only": True},
    }


def test_report_surfaces_noise_bound_and_never_reads_as_pass(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, patched((60, 60, 80, 80)))
    report = qa.build_report("c", "r", "i", {"1440": width_report([row])}, [], {"pass": True, "checks": []})
    assert report["pass"] is False
    assert report["verdict"] == "NOISE-BOUND"
    assert report["noiseBound"] == {"rows": 1, "widths": [1440], "onlyNoiseBound": True}
    assert qa.worst_slices({"1440": width_report([row])}) == []
    markdown = qa.build_markdown(report)
    assert "overall: NOISE-BOUND" in markdown
    assert "NOT a pass" in markdown
    assert "NOISE-BOUND — " in markdown
    assert "overall: PASS" not in markdown


def test_real_failure_beside_noise_bound_row_is_still_fail(tmp_path: Path) -> None:
    noisy = failing_row(tmp_path / "n", patched((0, 0, 20, 20)))
    grade(noisy, patched((60, 60, 80, 80)))
    bad = failing_row(tmp_path / "b", patched((0, 0, 40, 40)), offset=900)
    grade(bad, patched((60, 60, 80, 80)))
    only = qa.build_report("c", "r", "i", {"1440": {**width_report([noisy, bad]),
                           "noiseBound": {"count": 1, "offsets": [0], "only": False}}}, [], None)
    assert only["verdict"] == "FAIL"


def test_section_quick_marks_noise_bound_not_pass(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, patched((60, 60, 80, 80)))
    [section] = qa.section_quick_results([{"top": 0, "height": 800, "slug": "hero"}], [row])
    assert section["status"] == "noise-bound"
    assert section["pass"] is False
    assert section["noiseBoundOffsets"] == [0]


def test_repair_plan_names_checker_as_the_limit(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, patched((60, 60, 80, 80)))
    qa_json = {"pass": False, "health": {"pass": True, "checks": []},
               "widths": {"1440": width_report([row])}, "gpu": []}
    issues = repair_plan._failed_fast_qa(
        qa_json, qa_path=tmp_path / "fast-qa.json", ref_url="r", impl_url="i", component="c",
        session="s", ref_root=tmp_path, impl_root=None,
    )
    assert [issue["kind"] for issue in issues] == ["static-noise-bound"]
    assert issues[0]["measurementStatus"] == "noise-bound"
    assert "checker" in issues[0]["detail"]
