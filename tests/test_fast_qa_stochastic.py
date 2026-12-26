"""Stochastic-width detection, envelope verdict, guards, repair order, source scan.

envelope-consistent is range-consistent, never a pass.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from ui_clone.fast import qa, qa_calibration, repair_plan, stochastic


def row(offset: int, clone: float, reloads: list[float] | None = None, *, graded: bool = True,
        clone_reloads: list[float] | None = None) -> dict[str, Any]:
    """clone_reloads defaults to the ref reloads (a clone as variable as the reference)."""
    out: dict[str, Any] = {"offset": offset, "diffFraction": clone, "pass": clone <= 0.03}
    if reloads is not None:
        key = "independentCalibration" if graded else "reloadEnvelope"
        out[key] = {"samples": {"items": [{"diffFraction": d} for d in reloads]}}
        both = reloads if clone_reloads is None else clone_reloads
        out["cloneReload"] = {"samples": {"items": [{"diffFraction": d} for d in both]}}
    return out


def stochastic_rows(scale: float = 1.0) -> list[dict[str, Any]]:
    """Real-shaped data (1280 band): clone ~ worst reload on active rows, static rows 0."""
    rows = [row(0, 0.0, [0.0, 0.0, 0.0], graded=False), row(2700, 0.0, [0.0, 0.0, 0.0], graded=False)]
    rows += [row(900, 0.1233 * scale, [0.1569, 0.1098, 0.1676]), row(1800, 0.145 * scale, [0.1467, 0.1388, 0.1596]),
             row(9000, 0.0377 * scale, [0.0309, 0.0214, 0.0324])]
    return rows


def test_constant_margin_matches_noise_bound_margin() -> None:
    assert stochastic.NOISE_BOUND_DIFF_MARGIN == qa_calibration.NOISE_BOUND_DIFF_MARGIN


def test_detection_true_on_real_shaped_rows() -> None:
    det = stochastic.detect_stochastic(stochastic_rows())
    assert det["stochastic"] is True and det["comparableRows"] == det["reloadMeasuredRows"] == 3


def test_detection_false_when_reload_is_quiet_deterministic_defect() -> None:
    rows = [row(0, 0.12, [0.0, 0.001, 0.0]), row(900, 0.2, [0.002, 0.0, 0.001]), row(1800, 0.09, [0.0, 0.0, 0.0])]
    assert stochastic.detect_stochastic(rows)["stochastic"] is False


def test_detection_false_when_both_noises_are_zero_or_too_few_rows() -> None:
    assert stochastic.detect_stochastic([row(0, 0.0, [0.0]), row(900, 0.0, [0.0])])["stochastic"] is False
    assert stochastic.detect_stochastic([row(0, 0.1, [0.1])])["stochastic"] is False
    assert stochastic.detect_stochastic([row(0, 0.1)])["stochastic"] is False


def test_detection_needs_clear_majority() -> None:
    rows = [row(0, 0.1, [0.1]), row(900, 0.3, [0.01]), row(1800, 0.3, [0.01])]
    assert stochastic.detect_stochastic(rows)["stochastic"] is False


def test_detection_ignores_envelope_only_reloads() -> None:
    assert stochastic.detect_stochastic([row(0, 0.1, [0.1], graded=False), row(9, 0.1, [0.1], graded=False)]
                                        )["stochastic"] is False


def test_envelope_consistent_for_clone_inside_reload_variation() -> None:
    env = stochastic.envelope_verdict(stochastic_rows(), requested=3)
    assert env["status"] == "envelope-consistent"
    assert env["activeSlices"] == 3 and env["reloadSamples"] == 3
    assert set(env["quantiles"]) == {"p50", "p90"} and "not a pass" in env["note"]


def test_envelope_exceeded_for_clone_beyond_reload_variation() -> None:
    env = stochastic.envelope_verdict(stochastic_rows(scale=2.0), requested=3)
    assert env["status"] == "envelope-exceeded"


def test_envelope_exceeded_when_one_slice_is_a_deterministic_defect_among_many() -> None:
    rows = [row(i * 900, 0.1, [0.1, 0.09, 0.11]) for i in range(5)] + [row(9000, 0.6, [0.0, 0.0, 0.0])]
    rows += [row(9900, 0.55, [0.0, 0.0, 0.0])]
    assert stochastic.envelope_verdict(rows)["status"] == "envelope-exceeded"


def test_envelope_unmeasurable_with_too_few_active_slices() -> None:
    rows = [row(0, 0.1, [0.1]), row(900, 0.1, [0.1]), row(1800, 0.0, [0.0])]
    env = stochastic.envelope_verdict(rows)
    assert env["status"] == "unmeasurable" and env["activeSlices"] == 2


def test_source_scanner_counts_files_and_ranges_and_skips_vendor_dirs(tmp_path: Path) -> None:
    (tmp_path / "bundles").mkdir()
    (tmp_path / "bundles" / "a.js").write_text(
        "gsap.utils.random(1.5, 3, 0.1); Math.random(); gsap.to(x,{rotate:'random(-40, 40)'});"
        "crypto.getRandomValues(b)")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "b.js").write_text("Math.random()")
    (tmp_path / "plain.ts").write_text("const x = 1")
    found = stochastic.scan_random_sources(tmp_path)
    assert found["count"] == 4 and found["files"] == [{"file": "bundles/a.js", "count": 4}]
    assert "1.5..3" in found["ranges"] and "-40..40" in found["ranges"]
    assert stochastic.scan_random_sources(None)["count"] == 0
    both = stochastic.stochastic_source(tmp_path, tmp_path / "missing")
    assert both["evidenceOnly"] is True and both["impl"]["count"] == 0


def width_with(envelope: dict[str, Any] | None, rows: list[dict[str, Any]], width: int = 1280) -> dict[str, Any]:
    return {"width": width, "pass": False, "heightPass": True, "docHeightRef": 2000, "docHeightImpl": 2000,
            "checks": [], "sections": [], "slices": rows, "envelope": envelope,
            "noiseBound": {"offsets": [], "count": 0, "only": False}}


def test_guards_envelope_consistent_is_not_a_pass() -> None:
    env = stochastic.envelope_verdict(stochastic_rows(), requested=3)
    report = qa.build_report("c", "r", "i", {"1280": width_with(env, stochastic_rows())}, [],
                             {"pass": True, "checks": []})
    assert report["pass"] is False and report["verdict"] == "FAIL"
    assert report["stochastic"]["envelope-consistent"] == [1280] and report["stochastic"]["widths"] == [1280]
    markdown = qa.build_markdown(report)
    assert "range-consistent, not frame-equal, not a pass" in markdown
    assert "stochastic envelope: envelope-consistent" in markdown


def test_deterministic_width_has_no_stochastic_block() -> None:
    report = qa.build_report("c", "r", "i", {"768": {**width_with(None, []), "pass": True, "width": 768}}, [],
                             {"pass": True, "checks": []})
    assert report["pass"] is True and report["stochastic"]["widths"] == []


def test_envelope_extra_reload_records_diffs_without_grading(tmp_path: Path) -> None:
    ref = Image.new("RGB", (100, 100), (0, 0, 0))
    ref.save(tmp_path / "ref.png")
    frame = Image.new("RGB", (100, 100), (0, 0, 0))
    frame.paste((255, 255, 255), (0, 0, 50, 20))
    target: dict[str, Any] = {"offset": 0, "diffFraction": 0.0, "refPath": str(tmp_path / "ref.png"), "maskRects": [], "pass": True}
    qa.record_envelope_reloads(target, [(frame, None)])
    assert target["reloadEnvelope"]["samples"]["items"][0]["diffFraction"] == 0.1
    assert "status" not in target and target["pass"] is True
    assert qa.envelope_candidates([target]) == [target]
    assert qa.envelope_candidates([{**target, "independentCalibration": {"x": 1}}]) == []


def qa_json(width_report: dict[str, Any], width: str = "1280") -> dict[str, Any]:
    return {"pass": False, "health": {"pass": True, "checks": []}, "gpu": [], "widths": {width: width_report}}


def plan(widths: dict[str, Any], tmp_path: Path) -> list[dict[str, Any]]:
    data = {"pass": False, "health": {"pass": True, "checks": []}, "gpu": [], "widths": widths}
    return repair_plan._failed_fast_qa(
        data, qa_path=tmp_path / "fast-qa.json", ref_url="r", impl_url="i", component="c",
        session="s", ref_root=tmp_path, impl_root=None)


def test_repair_plan_consistent_width_is_a_single_checker_limit(tmp_path: Path) -> None:
    rows = [{**r, "pass": False, "diffPath": "d.png"} for r in stochastic_rows()[2:]]
    consistent = width_with({"status": "envelope-consistent"}, rows)
    issues = plan({"1280": consistent}, tmp_path)
    assert [i["kind"] for i in issues] == ["checker-limit-stochastic"]
    assert issues[0]["measurementStatus"] == "envelope-consistent" and "not a pass" in issues[0]["detail"]


def test_repair_plan_exceeded_rows_stay_repairable_and_come_first(tmp_path: Path) -> None:
    rows = [{**r, "pass": False, "diffPath": "d.png"} for r in stochastic_rows()[2:]]
    consistent = width_with({"status": "envelope-consistent"}, rows, 1280)
    exceeded = width_with({"status": "envelope-exceeded"}, rows, 1600)
    plain = width_with(None, rows, 1024)
    issues = plan({"1280": consistent, "1024": plain, "1600": exceeded}, tmp_path)
    kinds = [(i["kind"], i["target"]) for i in issues]
    assert kinds == [("static-width", "1600"), ("static-width", "1024"), ("checker-limit-stochastic", "1280")]
    assert issues[0]["envelopeStatus"] == "envelope-exceeded"


def test_repair_plan_consistent_width_keeps_non_slice_failures(tmp_path: Path) -> None:
    rows = [{**r, "pass": False, "diffPath": "d.png"} for r in stochastic_rows()[2:]]
    width = {**width_with({"status": "envelope-consistent"}, rows),
             "checks": [{"name": "stale-build", "pass": False, "detail": "x"}]}
    kinds = [i["kind"] for i in plan({"1280": width}, tmp_path)]
    assert "check" in kinds and "checker-limit-stochastic" in kinds


def test_clone_own_randomness_widens_the_expected_spread() -> None:
    quiet = [0.005, 0.004, 0.006]
    normal = [row(i * 900, 0.1, [0.1, 0.09, 0.11]) for i in range(1, 3)]
    # Three slices where the ref is steady but clone-vs-ref is 0.07.
    def variant(clone_reloads: list[float]) -> list[dict[str, Any]]:
        return normal + [row(i * 900, 0.07, quiet, clone_reloads=clone_reloads) for i in range(10, 13)]
    assert stochastic.envelope_verdict(variant(quiet))["status"] == "envelope-exceeded"
    assert stochastic.envelope_verdict(variant([0.14, 0.13, 0.15]))["status"] == "envelope-consistent"


def test_envelope_unmeasurable_without_clone_reloads() -> None:
    rows = stochastic_rows()
    for r in rows:
        r.pop("cloneReload", None)
    assert stochastic.envelope_verdict(rows)["status"] == "unmeasurable"
    assert stochastic.expected_spread([0.1, 0.2], [0.3]) == [0.2]


def test_clone_reload_diffs_are_recorded_against_the_clone_frame(tmp_path: Path) -> None:
    Image.new("RGB", (100, 100), (0, 0, 0)).save(tmp_path / "impl.png")
    frame = Image.new("RGB", (100, 100), (0, 0, 0))
    frame.paste((255, 255, 255), (0, 0, 50, 20))
    target: dict[str, Any] = {"implPath": str(tmp_path / "impl.png"), "maskRects": []}
    qa.record_clone_reloads(target, [(frame, None)])
    assert target["cloneReload"]["samples"]["items"][0]["diffFraction"] == 0.1


def test_envelope_verdict_is_off_by_default_but_detection_is_reported(monkeypatch: Any) -> None:
    monkeypatch.delenv(qa_calibration.ENVELOPE_ENV, raising=False)
    assert qa.envelope_enabled() is False
    monkeypatch.setenv(qa_calibration.ENVELOPE_ENV, "1")
    assert qa.envelope_enabled() is True
    wr = {**width_with(None, stochastic_rows()), "stochastic": {"stochastic": True}}
    report = qa.build_report("c", "r", "i", {"1280": wr}, [], {"pass": True, "checks": []})
    assert report["stochastic"]["widths"] == [1280] and "envelope-consistent" not in report["stochastic"]
    assert "Envelope verdict is off" in qa.build_markdown(report)
    assert report["pass"] is False
