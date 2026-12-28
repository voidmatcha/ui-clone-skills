"""Uniform slice frames: an invalid reference measurement is UNMEASURABLE, never FAIL or PASS.

Mirrors the real risk.film finding: the reference loader outlasted the harness
wait, so four DOM-layer reference slices were one flat colour (grayscale std 0,
value 18) while the clone showed content; Fast QA scored them diff 0.005 /
SSIM 0.025 and failed the rows.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw, ImageFont

from ui_clone.fast import checker_limits as cl
from ui_clone.fast import frame_uniformity as fu
from ui_clone.fast import (
    qa,
    qa_browser,
    qa_calibration,
    qa_gpu,
    qa_health,
    qa_page_state,
    qa_report,
    qa_slice,
)

SIZE = (96, 64)


def flat(value: int = 18) -> Image.Image:
    return Image.new("RGB", SIZE, (value, value, value))


def content(seed: int = 0) -> Image.Image:
    image = Image.new("RGB", SIZE, (0, 0, 0))
    draw = ImageDraw.Draw(image)
    for index in range(6):
        x = 8 + index * 12 + seed
        draw.rectangle((x, 10, x + 6, 50), fill=(230, 230, 230))
    return image


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError("unexpected real agent-browser command")

    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)
    monkeypatch.setattr(qa_slice, "_visible_video_state", lambda _session: {"status": "captured", "videos": []})
    monkeypatch.setattr(qa_page_state, "_visible_image_state", lambda _session: {"status": "captured", "images": [], "truncated": False})
    monkeypatch.setattr(qa_page_state, "normalize_perpetual_dom_animations", lambda _session: {"ok": True})
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda *_args: [])
    monkeypatch.setattr(qa_slice, "set_gpu_hidden", lambda *_args: None)
    for module in (qa, qa_slice):
        monkeypatch.setattr(module, "wait_slice_settled", lambda *_a, **_k: 0.0)


def rounds(toggle: bool, *frames: Image.Image) -> list[Image.Image]:
    """Reference frame per capture round: the GPU-toggle path takes a visible round before the DOM round."""
    return ([frames[0]] if toggle else []) + list(frames)


class Harness:
    """Fake reference/clone sessions: the reference serves ``ref_frames`` in order, one per screenshot."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, ref_frames: list[Image.Image], impl: Image.Image,
                 settled: bool = True) -> None:
        self.ref_frames = ref_frames
        self.settle_calls: list[int | None] = []
        self.shots = {"ref": 0, "impl": 0}
        self.settled = settled

        def shot(session: str, path: Path) -> bool:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.shots[session] += 1
            if session == "ref":
                # Frames advance per capture round: ref + refcal are taken from the same state.
                round_index = min((self.shots["ref"] - 1) // 2, len(self.ref_frames) - 1)
                self.ref_frames[round_index].save(path)
            else:
                impl.save(path)
            return True

        def settle(_session: str, _tmp: Path, settle_ms: int | None) -> bool:
            self.settle_calls.append(settle_ms)
            return self.settled

        for module in (qa, qa_page_state):
            monkeypatch.setattr(module, "_screenshot", shot)
        monkeypatch.setattr(qa_slice, "wait_intro_settle", settle)

    def slice(self, tmp_path: Path, *, toggle: bool, intro_settled: bool = True, settle_ms: int | None = 9000) -> dict[str, Any]:
        return qa.capture_and_compare_slice(
            "ref", "impl", 900, width=1280, slice_dir=tmp_path, toggle=toggle, gpu_selectors=[], gpu_surfaces=[],
            slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
            rendered_check=False, intro_settled=intro_settled, recapture_settle_ms=settle_ms,
        )


# --- detection and classification -------------------------------------------


def test_frame_stats_reports_flat_and_content_frames() -> None:
    flat_stats = fu.frame_stats(flat(), "x.png")
    assert flat_stats["uniform"] is True
    assert (flat_stats["stddev"], flat_stats["dominantValue"], flat_stats["dominantFraction"]) == (0.0, 18, 1.0)
    assert flat_stats["path"] == "x.png"
    content_stats = fu.frame_stats(content())
    assert content_stats["uniform"] is False and content_stats["stddev"] > 10


def test_classification_only_flags_a_flat_side_against_content_or_unsettled_intro() -> None:
    f, c = fu.frame_stats(flat()), fu.frame_stats(content())
    assert fu.classify(f, c) == fu.REASON_REFERENCE_UNIFORM
    assert fu.classify(c, f) == fu.REASON_IMPLEMENTATION_UNIFORM
    assert fu.classify(c, c) is None
    # Uniform by design: both flat and the intro settled -> an ordinary comparison.
    assert fu.classify(f, f, intro_settled=True) is None
    # Both flat but intro settle incomplete: the reference flat frame is suspect again.
    assert fu.classify(f, f, intro_settled=False) == fu.REASON_REFERENCE_UNIFORM
    # An incomplete intro never excuses a reference with content.
    assert fu.classify(c, c, intro_settled=False) is None


def test_recapture_wait_uses_the_larger_existing_settle_signal(tmp_path: Path) -> None:
    assert fu.recapture_wait_ms(tmp_path, None) is None
    assert fu.recapture_wait_ms(tmp_path, 4028) == 4028
    summary = {"status": "captured", "overlays": [
        {"selector": "div.overlay-load", "exitMs": 8203}, {"selector": "x", "exitMs": None},
        {"selector": "#unicorn-load", "exitMs": 9205}]}
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps(summary))
    assert fu.recapture_wait_ms(tmp_path, 4028) == 9205
    assert fu.recapture_wait_ms(tmp_path, 20000) == fu.RECAPTURE_WAIT_CAP_MS
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({**summary, "status": "failed"}))
    assert fu.recapture_wait_ms(tmp_path, 4028) == 4028


# --- capture flow (both layers) ---------------------------------------------


@pytest.mark.parametrize("toggle", [True, False])
def test_flat_reference_that_stays_flat_is_unmeasurable_after_one_recapture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toggle: bool,
) -> None:
    harness = Harness(monkeypatch, ref_frames=rounds(toggle, flat(), flat()), impl=content())
    row = harness.slice(tmp_path, toggle=toggle)
    assert row["pass"] is False and row["status"] == "unmeasurable"
    assert row["reason"] == fu.REASON_REFERENCE_UNIFORM
    assert row["diffFraction"] is None and row["ssim"] is None
    assert qa_report.slice_measurement_status(row) == "unmeasurable"
    assert harness.settle_calls == [9000]  # exactly one bounded recapture, using the supplied settle signal
    receipt = row["frameUniformity"]
    assert receipt["outcome"] == "unmeasurable" and receipt["width"] == 1280 and receipt["offset"] == 900
    assert receipt["ref"]["stddev"] == 0.0 and receipt["ref"]["dominantValue"] == 18
    assert [a["stage"] for a in receipt["attempts"]] == ["initial", "after-settle"]
    assert all(a["ref"]["uniform"] for a in receipt["attempts"])
    for kept in (receipt["ref"]["path"], receipt["impl"]["path"], receipt["attempts"][0]["ref"]["path"]):
        assert Path(kept).is_file()
    assert not list(tmp_path.glob("raw-*"))


@pytest.mark.parametrize("toggle", [True, False])
def test_flat_reference_that_shows_content_after_settle_is_a_real_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toggle: bool,
) -> None:
    harness = Harness(monkeypatch, ref_frames=rounds(toggle, flat(), content()), impl=content())
    row = harness.slice(tmp_path, toggle=toggle)
    assert row.get("status") != "unmeasurable" and row["pass"] is True
    assert row["diffFraction"] == 0.0 and row["ssim"] == 1.0
    receipt = row["frameUniformity"]
    assert receipt["outcome"] == "non-uniform-after-settle" and receipt["reason"] is None
    assert [a["stage"] for a in receipt["attempts"]] == ["initial", "after-settle"]
    assert receipt["attempts"][0]["ref"]["uniform"] is True and receipt["attempts"][1]["ref"]["uniform"] is False
    assert Path(receipt["attempts"][0]["ref"]["path"]).is_file()  # the flat first attempt stays as evidence


def test_recaptured_reference_that_still_differs_is_a_real_fail_not_unmeasurable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness(monkeypatch, ref_frames=rounds(True, flat(), content(seed=20)), impl=content())
    row = harness.slice(tmp_path, toggle=True)
    assert row["pass"] is False and row.get("status") != "unmeasurable"
    assert row["diffFraction"] > qa.DEFAULT_SLICE_THRESHOLD
    assert row["frameUniformity"]["outcome"] == "non-uniform-after-settle"


@pytest.mark.parametrize("toggle", [True, False])
def test_flat_clone_over_reference_content_stays_a_fail_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toggle: bool,
) -> None:
    harness = Harness(monkeypatch, ref_frames=[content()], impl=flat())
    row = harness.slice(tmp_path, toggle=toggle)
    assert row["pass"] is False and row.get("status") != "unmeasurable"
    assert row["diffFraction"] is not None and row["diffFraction"] > 0.0
    assert row["frameUniformity"]["reason"] == fu.REASON_IMPLEMENTATION_UNIFORM
    assert row["frameUniformity"]["outcome"] == "fail-candidate"
    assert harness.settle_calls == []  # nothing to recapture on the reference side
    assert qa_report.slice_measurement_status(row) == "measured"
    # noise-bound must never hide a flat clone frame, even with a blind calibration.
    assert qa_calibration.needs_independent_calibration(row, qa.DEFAULT_SLICE_THRESHOLD, qa.DEFAULT_SSIM_THRESHOLD) is False
    text = qa.build_markdown({"component": "c", "pass": False, "widths": {"1280": {
        "width": 1280, "pass": False, "heightPass": True, "docHeightRef": 1800.0, "docHeightImpl": 1800.0,
        "slices": [{**row, "offset": 900}]}}})
    assert f"FAIL — {fu.REASON_IMPLEMENTATION_UNIFORM}" in text


@pytest.mark.parametrize("toggle", [True, False])
@pytest.mark.parametrize("mark", ["heading", "band", "faint"])
def test_sparse_content_over_blank_clone_fails_every_report_layer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toggle: bool, mark: str,
) -> None:
    reference = Image.new("RGB", (1440, 900), "white")
    draw = ImageDraw.Draw(reference)
    if mark == "heading":
        draw.text((80, 340), "Our story", fill="black", font=ImageFont.load_default(size=72))
    elif mark == "faint":
        draw.rectangle((0, 0, 719, 899), fill=(253, 253, 253))
    else:
        draw.rectangle((0, 440, 1439, 457), fill="black")
    harness = Harness(monkeypatch, ref_frames=[reference], impl=Image.new("RGB", reference.size, "white"))
    row = harness.slice(tmp_path, toggle=toggle)
    if mark == "faint":
        assert row["frameUniformity"]["ref"]["stddev"] > fu.UNIFORM_MAX_STDDEV
    assert row["frameUniformity"]["reason"] == fu.REASON_IMPLEMENTATION_UNIFORM
    assert row["diffFraction"] < qa.DEFAULT_SLICE_THRESHOLD
    assert row["pass"] is False and row["status"] == "fail"
    width = {"width": 1440, "pass": row["pass"], "heightPass": True,
             "docHeightRef": 1800, "docHeightImpl": 1800, "checks": [], "sections": [],
             "slices": [{**row, "offset": 900}]}
    report = qa.build_report("story", "https://ref", "http://impl", {"1440": width}, [])
    assert width["pass"] is False and report["pass"] is False
    assert report["completion"]["tier"] == cl.TIER_INCOMPLETE
    markdown = qa.build_markdown(report)
    assert "overall: FAIL" in markdown
    assert "slice offset=900: FAIL — implementation-frame-uniform" in markdown


@pytest.mark.parametrize("toggle", [True, False])
def test_uniform_by_design_page_compares_normally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toggle: bool,
) -> None:
    harness = Harness(monkeypatch, ref_frames=[flat(40)], impl=flat(40))
    row = harness.slice(tmp_path, toggle=toggle)
    assert row["pass"] is True and row["diffFraction"] == 0.0 and row.get("status") != "unmeasurable"
    assert harness.settle_calls == []
    assert row["frameUniformity"]["outcome"] == "uniform-by-design"
    # A flat page whose colour differs is a plain failure, not an unmeasurable reference.
    other = Harness(monkeypatch, ref_frames=[flat(40)], impl=flat(200))
    differing = other.slice(tmp_path / "other", toggle=toggle)
    assert differing["pass"] is False and differing["diffFraction"] == 1.0
    assert differing.get("status") != "unmeasurable"


def test_both_flat_with_incomplete_intro_settle_gets_one_recapture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Recapture settles -> both still flat -> uniform by design, compared normally.
    harness = Harness(monkeypatch, ref_frames=rounds(True, flat(40), flat(40)), impl=flat(40), settled=True)
    row = harness.slice(tmp_path, toggle=True, intro_settled=False)
    assert harness.settle_calls == [9000]
    assert row["pass"] is True and row["frameUniformity"]["outcome"] == "uniform-by-design"
    # Recapture still cannot settle -> the reference flat frame stays suspect.
    stuck = Harness(monkeypatch, ref_frames=rounds(True, flat(40), flat(40)), impl=flat(40), settled=False)
    row = stuck.slice(tmp_path / "stuck", toggle=True, intro_settled=False)
    assert row["status"] == "unmeasurable" and row["reason"] == fu.REASON_REFERENCE_UNIFORM


def test_failed_recapture_keeps_the_flat_first_frame_and_stays_unmeasurable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness(monkeypatch, ref_frames=rounds(True, flat(), content()), impl=content())
    real_shot = qa._screenshot

    def failing_second_round(session: str, path: Path) -> bool:
        if session == "ref" and harness.shots["ref"] >= 4:
            harness.shots["ref"] += 1
            return False
        return real_shot(session, path)

    monkeypatch.setattr(qa_page_state, "_screenshot", failing_second_round)
    row = harness.slice(tmp_path, toggle=True)
    assert row["status"] == "unmeasurable" and row["reason"] == fu.REASON_REFERENCE_UNIFORM
    assert row["frameUniformity"]["attempts"][1]["captured"] is False
    assert fu.frame_stats(row["frameUniformity"]["ref"]["path"])["uniform"] is True


# --- completion tier ---------------------------------------------------------


def uniform_row(offset: int = 900) -> dict[str, Any]:
    return {"offset": offset, "pass": False, "status": "unmeasurable", "reason": fu.REASON_REFERENCE_UNIFORM,
            "diffFraction": None, "ssim": None}


def noise_limit_row(offset: int = 0) -> dict[str, Any]:
    samples = [{"cloneDiff": 0.0, "cloneSsim": 1.0, "baselineDiff": 0.06, "baselineSsim": 0.88}] * 3
    receipt = cl.baseline_outlier_receipt(samples, requested=3, slice_threshold=0.03, ssim_threshold=0.9)
    return {"offset": offset, "pass": False, "status": "noise-bound", "diffFraction": 0.06,
            "independentCalibration": {"samples": {"requested": 3, "items": [
                {"cloneDiff": sample["cloneDiff"], "cloneSsim": sample["cloneSsim"],
                 "diffFraction": sample["baselineDiff"], "ssim": sample["baselineSsim"]}
                for sample in samples
            ]}},
            "checkerLimit": {"reason": cl.REASON_BASELINE_OUTLIER, "receipt": receipt}}


def tier_report(slices: list[dict[str, Any]]) -> dict[str, Any]:
    return {"pass": False, "health": {"pass": True}, "opaqueFrames": {"pass": True},
            "gpu": [{"selector": "canvas", "verdict": "pass"}],
            "widths": {"1280": {"width": 1280, "pass": False, "heightPass": True, "scrollIssue": None,
                                "checks": [], "sections": [], "slices": slices}}}


def test_reference_uniform_row_is_incomplete_without_a_checker_limit_reason() -> None:
    tier = cl.completion_tier(tier_report([uniform_row()]))
    assert tier["tier"] == cl.TIER_INCOMPLETE and tier["checkerLimits"] == []
    assert any("reference-frame-uniform" in reason and "no checker-limit reason" in reason
               for reason in tier["incompleteReasons"])


def test_reference_uniform_row_blocks_the_limit_tier_of_receipted_neighbours() -> None:
    assert cl.completion_tier(tier_report([noise_limit_row()]))["tier"] == cl.TIER_LIMITS
    mixed = cl.completion_tier(tier_report([noise_limit_row(0), uniform_row(900)]))
    assert mixed["tier"] == cl.TIER_INCOMPLETE
    # A stored limit on the unmeasurable row itself is ignored: unmeasurable is not noise-bound.
    stored = {**uniform_row(), "checkerLimit": noise_limit_row()["checkerLimit"]}
    assert cl.completion_tier(tier_report([stored]))["tier"] == cl.TIER_INCOMPLETE


def test_unmeasurable_slice_markdown_carries_the_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(monkeypatch, ref_frames=rounds(True, flat(), flat()), impl=content())
    row = {**harness.slice(tmp_path, toggle=True), "offset": 900}
    text = qa.build_markdown({"component": "c", "pass": False, "widths": {"1280": {
        "width": 1280, "pass": False, "heightPass": True, "docHeightRef": 1800.0, "docHeightImpl": 1800.0,
        "slices": [row]}}})
    line = next(line for line in text.splitlines() if "slice offset=900" in line)
    assert "UNMEASURABLE — reference-frame-uniform" in line
    assert "width=1280" in line and "stddev=0.0" in line and "dominant=18" in line and "attempts=2" in line
    assert "dom-000900-ref.png" in line


# --- intro-settle plumbing ---------------------------------------------------


def test_wait_intro_settle_reports_whether_the_intro_settled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0.0]
    monkeypatch.setattr(qa.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setenv("UI_CLONE_INTRO_READY_TIMEOUT_MS", "1500")
    monkeypatch.setattr(qa_browser, "_screenshot", lambda *_a: pytest.fail("pixels cannot certify readiness"))
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: "null")
    assert qa.wait_intro_settle("s", tmp_path, 1200) is False
    receipt = json.loads((tmp_path / "intro-readiness.json").read_text())
    assert receipt["status"] == "unmeasurable" and "error" in receipt["observations"][-1]

    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: json.dumps(
        {"ready": False, "overlays": [{"selector": "div.overlay-load"}]}))
    assert qa.wait_intro_settle("s", tmp_path, None) is False
    receipt = json.loads((tmp_path / "intro-readiness.json").read_text())
    assert receipt["status"] == "unmeasurable" and receipt["waitedMs"] == 1500

    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: json.dumps({"ready": True, "overlays": []}))
    assert qa.wait_intro_settle("s", tmp_path, None) is True
    receipt = json.loads((tmp_path / "intro-readiness.json").read_text())
    assert receipt["status"] == "ready" and len(receipt["observations"]) == 2


@pytest.mark.parametrize("intro_ready", [False, True])
def test_run_width_passes_intro_state_and_recapture_wait_to_every_slice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, intro_ready: bool,
) -> None:
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps(
        {"status": "captured", "overlays": [{"selector": "div.overlay-load", "exitMs": 8203}]}))
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda _s: 1280)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *_a: True)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda _s: 900.0)
    monkeypatch.setattr(qa, "_scroll_position", lambda _s: 0.0)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_a: intro_ready)
    seen: dict[str, Any] = {}

    def fake_slice(*_a: object, **k: Any) -> dict[str, Any]:
        seen.update(k)
        return {"diffFraction": 0.0, "ssim": 1.0, "pass": True}

    monkeypatch.setattr(qa, "capture_and_compare_slice", fake_slice)
    result = qa.run_width(
        "ref", "impl", 1280, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path, recon=None,
        intro_settle_ms=4028, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        band=True,
    )
    if intro_ready:
        assert seen["intro_settled"] is True and seen["recapture_settle_ms"] == 8203
    else:
        assert seen == {}
        assert result["pass"] is False
        assert result["scrollIssueCode"] == "intro-not-ready"
        assert result["slices"][0]["status"] == "unmeasurable"


@pytest.mark.parametrize("visible", [True, False])
def test_hidden_canvas_keeps_visible_evidence_without_a_dom_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, visible: bool,
) -> None:
    harness = Harness(monkeypatch, ref_frames=[content() if visible else flat(), flat(), flat()], impl=content())
    monkeypatch.setattr(qa_slice, "live_canvas_rects", lambda *_: [(0, 0, *SIZE)])
    row = qa.capture_and_compare_slice(
        "ref", "impl", 900, width=1280, slice_dir=tmp_path, toggle=True, gpu_selectors=[], gpu_surfaces=[],
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, rendered_check=True,
    )
    assert row["reason"] == fu.REASON_REFERENCE_UNIFORM and row["ssim"] is None
    assert row["status"] == "unmeasurable" and row["pass"] is False and "rendered" not in row
    assert harness.shots == {"ref": 6, "impl": 2}
    diag = row["visibleCompositeDiagnostic"]
    assert diag["acceptanceEligible"] is False and "pass" not in diag
    assert diag["ref"]["uniform"] is not visible
    assert all(Path(diag[key]["path"]).is_file() for key in ("ref", "repeat", "impl"))
    if visible:
        assert diag["ssim"] == diag["referenceRepeatSsim"] == pytest.approx(1)
    else:
        assert diag["ssim"] is None
    text = qa.build_markdown({"component": "c", "pass": False, "widths": {"1280": {
        "width": 1280, "pass": False, "heightPass": True, "docHeightRef": 1800, "docHeightImpl": 1800,
        "slices": [dict(row, offset=900)]}}})
    assert "UNMEASURABLE" in text and "Visible composite" in text


def test_missing_visible_frame_never_produces_a_diagnostic_score(tmp_path: Path) -> None:
    path = tmp_path / "content.png"
    content().save(path)
    result = qa_slice._visible_diagnostic(path, tmp_path / "missing.png", path)
    assert result["acceptanceEligible"] is False and result["ssim"] is None and result["reason"]
