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

from ui_clone.fast import (
    qa,
    qa_browser,
    qa_calibration,
    qa_gpu,
    qa_health,
    qa_page_state,
    qa_report,
    repair_plan,
)


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("unexpected real agent-browser command")

    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)


@pytest.fixture(autouse=True)
def single_reload_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UI_CLONE_QA_RELOAD_SAMPLES", "1")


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
    return qa_calibration.apply_independent_calibration(
        row, reload_image, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )


def test_same_session_calibration_records_its_source_and_is_blind(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert row["selfCalibration"]["source"] == "sameSession"
    assert row["selfCalibration"]["diffFraction"] == 0.0
    assert row["pass"] is False
    assert qa_calibration.needs_independent_calibration(row, 0.03, 0.90) is True


def test_clone_within_reload_noise_is_noise_bound_never_pass(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade(row, patched((60, 60, 80, 80)))
    assert row["status"] == "noise-bound"
    assert row["pass"] is False
    assert row["independentCalibration"]["source"] == "independentReload"
    assert qa_report.slice_measurement_status(row) == "noise-bound"


def test_clone_worse_than_reload_noise_stays_fail(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 40, 40)))
    grade(row, patched((60, 60, 80, 80)))
    assert "status" not in row
    assert row["pass"] is False
    assert qa_report.slice_measurement_status(row) == "measured"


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
    assert row["ssim"] < calibration["ssim"] - qa_calibration.NOISE_BOUND_SSIM_MARGIN
    assert "status" not in row


def test_eligibility_excludes_rows_noise_bound_must_not_hide(tmp_path: Path) -> None:
    base = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert qa_calibration.needs_independent_calibration(base, 0.03, 0.90) is True
    widened = {**base, "effectiveSliceThreshold": 0.05}
    assert qa_calibration.needs_independent_calibration(widened, 0.03, 0.90) is False
    assert qa_calibration.needs_independent_calibration({**base, "rendered": {"pass": False}}, 0.03, 0.90) is False
    assert qa_calibration.needs_independent_calibration({**base, "reason": "screenshot capture failed"}, 0.03, 0.90) is False
    assert qa_calibration.needs_independent_calibration(
        {**base, "mediaPhase": {"status": "visible-video-phase-unverified"}}, 0.03, 0.90) is False
    assert qa_calibration.needs_independent_calibration(
        {**base, "selfCalibration": {"pass": False}}, 0.03, 0.90) is False
    assert qa_calibration.needs_independent_calibration({**base, "pass": True}, 0.03, 0.90) is False


def stub_browser(monkeypatch: pytest.MonkeyPatch, frame: Image.Image) -> dict[str, int]:
    calls = {"reload": 0, "shots": 0}

    def reload(_session: str) -> None:
        calls["reload"] += 1

    def shot(_session: str, path: Path) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        calls["shots"] += 1
        frame.save(path)
        return True, {"ok": True}, {}

    monkeypatch.setattr(qa_calibration, "_reload", reload)
    monkeypatch.setattr(qa_calibration, "wait_intro_settle", lambda *_a, **_k: None)
    monkeypatch.setattr(qa_calibration, "install_gpu_toggle", lambda *_a, **_k: False)
    monkeypatch.setattr(qa_calibration, "_scroll_to", lambda *_a, **_k: None)
    monkeypatch.setattr(qa_calibration, "wait_slice_settled", lambda *_a, **_k: 0.0)
    monkeypatch.setattr(qa_calibration, "set_gpu_hidden", lambda *_a, **_k: None)
    monkeypatch.setattr(qa_calibration, "_image_observed_screenshot", shot)
    monkeypatch.setattr(qa.time, "sleep", lambda _s: None)
    return calls


def run_cal(tmp_path: Path, rows: list[dict[str, Any]]) -> int:
    return qa.run_independent_calibration(
        "ref", rows, width=1440, slice_dir=tmp_path, ref_root=tmp_path, gpu_selectors=[],
        hidden=False, intro_settle_ms=None, slice_threshold=0.03, ssim_threshold=0.90,
    )


def test_k1_reload_happens_once_per_width_and_only_when_needed(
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
    monkeypatch.setattr(qa_calibration, "_image_observed_screenshot", lambda *_a: (False, {}, {}))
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
    assert qa_report.worst_slices({"1440": width_report([row])}) == []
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


# --- geometry-only unverified rows -------------------------------------------

def img(name: str, x: int = 46, y: int = 701, w: int = 200, h: int = 300, *,
        opacity: float = 1, transform: str = "none") -> dict[str, Any]:
    return {"kind": "img", "source": f"https://cdn.example/a/{name}?v=1", "sourceTruncated": False,
            "opacity": opacity, "transform": transform, "bounds": {"x": x, "y": y, "width": w, "height": h}}


def state(images: list[dict[str, Any]]) -> dict[str, Any]:
    return {"before": {"status": "captured", "images": images, "truncated": False},
            "after": {"status": "captured", "images": images, "truncated": False}}


def geo_phase(ref: list[dict[str, Any]], impl: list[dict[str, Any]], reason: str = "paired visible image state differs",
              ) -> dict[str, Any]:
    return {"status": "attribution-unverified", "reason": reason, "pixelVerdictUnchanged": True,
            "ref": state(ref), "refSelfcal": state(ref), "impl": state(impl)}


def geo_row(tmp_path: Path, impl_images: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    ref_images = [img("a.png"), img("b.png", 300, 100)]
    return failing_row(tmp_path, patched((0, 0, 20, 20)), imagePhase=geo_phase(ref_images, impl_images), **extra)


def reload_state(images: list[dict[str, Any]]) -> dict[str, Any]:
    return state(images)


def test_geometry_only_row_is_eligible(tmp_path: Path) -> None:
    row = geo_row(tmp_path, [img("a.png", 45, 689, 202, 299), img("b.png", 300, 100)])
    assert qa_page_state.geometry_only_delta(row) == 12
    assert qa_calibration.needs_independent_calibration(row, 0.03, 0.90) is True
    assert qa_page_state.is_geometry_noise_candidate(row) is True


@pytest.mark.parametrize("impl,reason", [
    ([img("a.png"), img("c.png", 300, 100)], "paired visible image state differs"),  # different asset
    ([img("a.png", opacity=0.5), img("b.png", 300, 100)], "paired visible image state differs"),
    ([img("a.png", transform="matrix(0,1,-1,0,0,0)"), img("b.png", 300, 100)], "paired visible image state differs"),
    ([img("b.png", 300, 100), img("a.png")], "paired visible image state differs"),  # order mismatch
    ([img("a.png")], "paired visible image state differs"),  # count differs
    ([img("a.png", 45), img("b.png", 300, 100)], "bounded image-state receipt truncated"),
    ([img("a.png", 45), img("b.png", 300, 100)], "visible image state changed during capture"),
    ([img("a.png", 45), img("b.png", 300, 100)], "reference image state changed before self-calibration"),
])
def test_other_unverified_reasons_stay_ineligible(tmp_path: Path, impl: list[dict[str, Any]], reason: str) -> None:
    row = geo_row(tmp_path, impl)
    row["imagePhase"]["reason"] = reason
    assert qa_calibration.needs_independent_calibration(row, 0.03, 0.90) is False
    assert qa_page_state.is_geometry_noise_candidate(row) is False


def test_small_transform_difference_is_tolerated(tmp_path: Path) -> None:
    ref = [img("a.png", transform="matrix(1,0.1,-0.1,1,0,0)")]
    impl = [img("a.png", 45, 701, transform="matrix(1,0.12,-0.12,1,2,1)")]
    row = failing_row(tmp_path, patched((0, 0, 20, 20)), imagePhase=geo_phase(ref, impl))
    assert qa_page_state.geometry_only_delta(row) == 1


def test_geometry_within_reload_noise_is_noise_bound(tmp_path: Path) -> None:
    row = geo_row(tmp_path, [img("a.png", 45, 689), img("b.png", 300, 100)])  # impl delta 12
    reload = reload_state([img("a.png", 46, 690), img("b.png", 300, 100)])  # reload delta 11
    qa_calibration.apply_independent_calibration(row, patched((60, 60, 80, 80)), slice_threshold=0.03,
                                     ssim_threshold=0.90, reload_images=reload)
    geometry = row["independentCalibration"]["geometry"]
    assert (geometry["implDelta"], geometry["reloadDelta"]) == (12, 11)
    assert row["status"] == "noise-bound"
    assert row["pass"] is False


def test_geometry_beyond_reload_noise_stays_fail(tmp_path: Path) -> None:
    row = geo_row(tmp_path, [img("a.png", 45, 689), img("b.png", 300, 100)])
    reload = reload_state([img("a.png", 46, 705), img("b.png", 300, 100)])  # reload delta 4 -> 12 > 4+2
    reload["before"]["images"][0]["bounds"]["y"] = 697
    reload["after"] = reload["before"]
    qa_calibration.apply_independent_calibration(row, patched((60, 60, 80, 80)), slice_threshold=0.03,
                                     ssim_threshold=0.90, reload_images=reload)
    assert row["independentCalibration"]["geometry"]["reloadDelta"] == 4
    assert "status" not in row
    assert qa_page_state.is_geometry_noise_candidate(row) is False


def test_reload_without_geometry_variation_cannot_excuse(tmp_path: Path) -> None:
    row = geo_row(tmp_path, [img("a.png", 45, 689), img("b.png", 300, 100)])
    reload = reload_state([img("a.png"), img("b.png", 300, 100)])  # identical to first ref frame
    qa_calibration.apply_independent_calibration(row, patched((60, 60, 80, 80)), slice_threshold=0.03,
                                     ssim_threshold=0.90, reload_images=reload)
    assert row["independentCalibration"]["geometry"]["reloadDelta"] == 0
    assert "status" not in row


def test_ambiguous_reload_pairing_cannot_excuse(tmp_path: Path) -> None:
    row = geo_row(tmp_path, [img("a.png", 45, 689), img("b.png", 300, 100)])
    for reload in (reload_state([img("a.png", 46, 690)]), reload_state([img("b.png", 300, 100), img("a.png")]),
                   {"before": {"status": "unavailable"}, "after": {"status": "unavailable"}}, None):
        qa_calibration.apply_independent_calibration(row, patched((60, 60, 80, 80)), slice_threshold=0.03,
                                         ssim_threshold=0.90, reload_images=reload)
        assert row["independentCalibration"]["geometry"]["measurable"] is False
        assert "status" not in row


def test_pixel_criteria_still_apply_to_geometry_rows(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 40, 40)), imagePhase=geo_phase(
        [img("a.png")], [img("a.png", 45, 689)]))
    reload = reload_state([img("a.png", 46, 690)])
    qa_calibration.apply_independent_calibration(row, patched((60, 60, 80, 80)), slice_threshold=0.03,
                                     ssim_threshold=0.90, reload_images=reload)
    assert "status" not in row


def test_geometry_row_end_to_end_through_reload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_browser(monkeypatch, patched((60, 60, 80, 80)))
    reload = reload_state([img("a.png", 46, 690), img("b.png", 300, 100)])
    def reload_shot(_session: str, path: Path) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        patched((60, 60, 80, 80)).save(path)
        return True, {"ok": True}, reload

    monkeypatch.setattr(qa_calibration, "_image_observed_screenshot", reload_shot)
    row = geo_row(tmp_path, [img("a.png", 45, 689), img("b.png", 300, 100)])
    assert run_cal(tmp_path, [row]) == 1
    assert row["status"] == "noise-bound" and row["pass"] is False
    report = qa.build_report("c", "r", "i", {"1440": width_report([row])}, [], {"pass": True, "checks": []})
    assert report["verdict"] == "NOISE-BOUND" and report["pass"] is False


def test_repair_plan_targets_non_noise_row_first(tmp_path: Path) -> None:
    scatter = geo_row(tmp_path / "s", [img("a.png", 45, 689), img("b.png", 300, 100)], offset=100)
    scatter["diffPath"] = str(tmp_path / "scatter.png")
    scatter["diffFraction"] = 0.2
    real = failing_row(tmp_path / "r", patched((0, 0, 20, 20)), offset=900)
    real["diffPath"] = str(tmp_path / "real.png")
    real["diffFraction"] = 0.05
    noisy = failing_row(tmp_path / "n", patched((0, 0, 20, 20)), offset=1800)
    grade(noisy, patched((60, 60, 80, 80)))
    qa_json = {"pass": False, "health": {"pass": True, "checks": []},
               "widths": {"1440": width_report([noisy, scatter, real])}, "gpu": []}
    issues = repair_plan._failed_fast_qa(
        qa_json, qa_path=tmp_path / "fast-qa.json", ref_url="r", impl_url="i", component="c",
        session="s", ref_root=tmp_path, impl_root=None,
    )
    assert [issue["kind"] for issue in issues] == ["static-width", "static-noise-bound"]
    assert "slice_diagnosis" in issues[0]["diagnosisCommand"]
    assert str(real["refPath"]) in issues[0]["diagnosisCommand"]
    assert "SCROLL_Y=900" in issues[0]["followupDiagnosisCommand"]
    assert "real.png" in issues[0]["followupDiagnosisCommand"]


def grade_samples(row: dict[str, Any], frames: list[Image.Image], requested: int | None = None) -> dict[str, Any]:
    return qa_calibration.apply_independent_calibration_samples(
        row, [(frame, None) for frame in frames], slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, requested=requested,
    )


def test_sample_count_env_defaults_to_three_and_floors_at_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UI_CLONE_QA_RELOAD_SAMPLES")
    assert qa.reload_sample_count() == 3
    monkeypatch.setenv("UI_CLONE_QA_RELOAD_SAMPLES", "0")
    assert qa.reload_sample_count() == 1
    monkeypatch.setenv("UI_CLONE_QA_RELOAD_SAMPLES", "junk")
    assert qa.reload_sample_count() == 3


def test_single_sample_matches_old_result(tmp_path: Path) -> None:
    one = failing_row(tmp_path / "a", patched((0, 0, 20, 20)))
    many = failing_row(tmp_path / "b", patched((0, 0, 20, 20)))
    grade(one, patched((60, 60, 80, 80)))
    grade_samples(many, [patched((60, 60, 80, 80))])
    assert one["status"] == many["status"] == "noise-bound"
    for key in ("diffFraction", "ssim", "measurable", "informative"):
        assert one["independentCalibration"][key] == many["independentCalibration"][key]
    assert many["independentCalibration"]["samples"]["count"] == 1


def test_row_failing_best_sample_but_within_worst_is_noise_bound(tmp_path: Path) -> None:
    small, large = patched((60, 60, 70, 70)), patched((60, 60, 90, 90))
    best_only = failing_row(tmp_path / "a", patched((0, 0, 25, 25)))
    grade(best_only, small)
    assert "status" not in best_only
    row = failing_row(tmp_path / "b", patched((0, 0, 25, 25)))
    grade_samples(row, [small, large, small], requested=3)
    samples = row["independentCalibration"]["samples"]
    assert row["status"] == "noise-bound" and row["pass"] is False
    assert samples["count"] == 3 and samples["shortfall"] == 0 and len(samples["items"]) == 3
    assert row["independentCalibration"]["diffFraction"] == max(i["diffFraction"] for i in samples["items"])


def test_row_beyond_every_sample_stays_fail(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 60, 60)))
    grade_samples(row, [patched((60, 60, 70, 70)), patched((60, 60, 90, 90))])
    assert "status" not in row


def test_unmeasurable_sample_blocks_grading(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade_samples(row, [patched((60, 60, 80, 80)), Image.new("RGB", (100, 100), (255, 255, 255))])
    assert row["independentCalibration"]["measurable"] is False
    assert "status" not in row


def test_geometry_uses_largest_sample_delta_and_ambiguity_blocks(tmp_path: Path) -> None:
    row = geo_row(tmp_path, [img("a.png", 45, 689), img("b.png", 300, 100)])  # impl delta 12
    small = reload_state([img("a.png", 46, 690), img("b.png", 300, 100)])  # delta 11
    large = reload_state([img("a.png", 46, 675), img("b.png", 300, 100)])  # larger
    ambiguous = reload_state([img("a.png", 46, 690)])
    frame = patched((60, 60, 80, 80))
    qa_calibration.apply_independent_calibration_samples(row, [(frame, small), (frame, large)], slice_threshold=0.03,
                                             ssim_threshold=0.90)
    geometry = row["independentCalibration"]["geometry"]
    assert geometry["reloadDelta"] > 11 and row["status"] == "noise-bound"
    row2 = geo_row(tmp_path / "x", [img("a.png", 45, 689), img("b.png", 300, 100)])
    qa_calibration.apply_independent_calibration_samples(row2, [(frame, small), (frame, ambiguous)], slice_threshold=0.03,
                                             ssim_threshold=0.90)
    assert row2["independentCalibration"]["geometry"]["measurable"] is False
    assert "status" not in row2


def test_k3_reloads_three_times_and_records_samples(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UI_CLONE_QA_RELOAD_SAMPLES", "3")
    calls = stub_browser(monkeypatch, patched((60, 60, 80, 80)))
    rows = [failing_row(tmp_path / "a", patched((0, 0, 20, 20)), offset=0),
            failing_row(tmp_path / "b", patched((0, 0, 20, 20)), offset=900)]
    stats: dict[str, Any] = {}
    graded = qa.run_independent_calibration(
        "ref", rows, width=1440, slice_dir=tmp_path, ref_root=tmp_path, gpu_selectors=[],
        hidden=False, intro_settle_ms=None, slice_threshold=0.03, ssim_threshold=0.90, stats=stats)
    assert graded == 2 and calls == {"reload": 3, "shots": 6}
    assert stats == {"reloads": 3, "requested": 3, "rows": 2}
    assert rows[0]["independentCalibration"]["samples"]["count"] == 3


def test_one_failed_sample_grades_from_the_rest_and_records_shortfall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UI_CLONE_QA_RELOAD_SAMPLES", "3")
    stub_browser(monkeypatch, patched((60, 60, 80, 80)))
    seen = {"n": 0}

    def shot(_session: str, path: Path) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        seen["n"] += 1
        if seen["n"] == 2:
            return False, {}, {}
        patched((60, 60, 80, 80)).save(path)
        return True, {"ok": True}, {}

    monkeypatch.setattr(qa_calibration, "_image_observed_screenshot", shot)
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert run_cal(tmp_path, [row]) == 1
    samples = row["independentCalibration"]["samples"]
    assert (samples["count"], samples["requested"], samples["shortfall"]) == (2, 3, 1)


def test_all_samples_failing_fabricates_no_grade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UI_CLONE_QA_RELOAD_SAMPLES", "3")
    stub_browser(monkeypatch, patched((60, 60, 80, 80)))
    monkeypatch.setattr(qa_calibration, "_image_observed_screenshot", lambda *_a: (False, {}, {}))
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    assert run_cal(tmp_path, [row]) == 0
    assert "status" not in row
    assert row["independentCalibration"]["samples"]["shortfall"] == 3


def test_markdown_reports_reload_count(tmp_path: Path) -> None:
    row = failing_row(tmp_path, patched((0, 0, 20, 20)))
    grade_samples(row, [patched((60, 60, 80, 80))] * 2, requested=2)
    wr = {**width_report([row]), "independentReloads": {"reloads": 2, "requested": 2, "rows": 1}}
    report = qa.build_report("c", "r", "i", {"1440": wr}, [], {"pass": True, "checks": []})
    assert "independent reloads: 2 of 2 requested" in qa.build_markdown(report)
