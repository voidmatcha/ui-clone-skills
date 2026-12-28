"""Regression tests for fast-flow review fixes (qa crash handling, eligibility,
unmeasurable measurements, component validation, recon failures, repair routing)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import gpu, qa, qa_browser, qa_gpu, qa_health, recon, repair_plan


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", lambda _a, **_k: subprocess.CompletedProcess([], 0, "", ""))


def _passing_width(width: int) -> dict[str, Any]:
    return {
        "width": width, "pass": True, "docHeightRef": 900.0, "docHeightImpl": 900.0,
        "slices": [], "checks": [], "sections": [], "sectionQuick": [],
    }


# -- finding 2: crashed sweep always saves a failing report ----------------


def test_crashed_sweep_saves_failing_report_and_replaces_stale_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    (out / "fast-qa.json").write_text(json.dumps({"pass": True}))
    monkeypatch.setattr(qa, "run_health", lambda *a, **k: {"checks": [], "pass": True})

    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise ValueError("sweep exploded")

    monkeypatch.setattr(qa, "run_width", boom)
    rc = qa.main(["https://ref.test/", "http://impl.test/", "demo", "qa", "--ref-root", str(tmp_path), "--jobs", "1"])
    assert rc == 1
    report = json.loads((out / "fast-qa.json").read_text())
    assert report["pass"] is False
    assert "sweep exploded" in report["scope"]["error"]
    assert any(c["name"] == "qa-run" and c["pass"] is False for c in report["health"]["checks"])


def test_stale_report_removed_when_run_aborts_before_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "demo"
    out.mkdir()
    (out / "fast-qa.json").write_text(json.dumps({"pass": True}))
    monkeypatch.setattr(qa, "resolve_intro_settle_ms", lambda _recon: (_ for _ in ()).throw(RuntimeError("no recon")))
    rc = qa.main(["https://ref.test/", "http://impl.test/", "demo", "qa", "--ref-root", str(tmp_path)])
    assert rc == 2
    assert not (out / "fast-qa.json").exists()


# -- finding 3: eligibility on the effective width set ---------------------


def test_explicit_default_widths_stay_acceptance_eligible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa, "run_health", lambda *a, **k: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *a, **k: _passing_width(a[2]))
    rc = qa.main([
        "https://ref.test/", "http://impl.test/", "demo", "qa", "--ref-root", str(tmp_path),
        "--jobs", "1", "--widths", "1440,768,390",
    ])
    assert rc == 0
    report = json.loads((tmp_path / "demo" / "fast-qa.json").read_text())
    assert report["scope"]["acceptanceEligible"] is True


def test_reduced_widths_remain_iteration_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa, "run_health", lambda *a, **k: {"checks": [], "pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *a, **k: _passing_width(a[2]))
    rc = qa.main([
        "https://ref.test/", "http://impl.test/", "demo", "qa", "--ref-root", str(tmp_path),
        "--jobs", "1", "--widths", "390",
    ])
    assert rc == 0
    assert not (tmp_path / "demo" / "fast-qa.json").exists()
    report = json.loads((tmp_path / "demo" / "fast-qa-iteration.json").read_text())
    assert report["scope"]["acceptanceEligible"] is False


@pytest.mark.parametrize("change_during_qa", [False, True])
def test_qa_records_inputs_and_rejects_changes_during_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change_during_qa: bool,
) -> None:
    impl = tmp_path / "impl"
    impl.mkdir()
    asset = impl / "hero.png"
    asset.write_bytes(b"original")
    monkeypatch.setattr(qa, "run_health", lambda *a, **k: {"checks": [], "pass": True})

    def width(*args: Any, **kwargs: Any) -> dict[str, Any]:
        if change_during_qa:
            asset.write_bytes(b"changed")
        return _passing_width(args[2])

    monkeypatch.setattr(qa, "run_width", width)
    rc = qa.main([
        "https://ref.test/", "http://impl.test/", "demo", "qa", "--ref-root", str(tmp_path / "ref"),
        "--impl-root", str(impl), "--jobs", "1",
    ])
    assert rc == (1 if change_during_qa else 0)
    report = json.loads((tmp_path / "ref/demo/fast-qa.json").read_text())
    assert report["pass"] is (not change_during_qa)
    assert report["implementationInputs"]["root"] == str(impl)
    assert "hero.png" in report["implementationInputs"]["files"]
    check = next(c for c in report["health"]["checks"] if c["name"] == "implementation-inputs")
    assert check["pass"] is (not change_during_qa)


@pytest.mark.parametrize("linked", [False, True])
def test_qa_evidence_inside_impl_does_not_make_its_own_report_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linked: bool,
) -> None:
    from ui_clone.hooks.default_done import _qa_problem

    impl = tmp_path / "impl"
    impl.mkdir()
    (impl / "index.html").write_text("authored")
    artifacts = impl / "artifacts"
    if linked:
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        artifacts.symlink_to(scratch, target_is_directory=True)
    out = artifacts / "demo"

    def health(*args: Any, **kwargs: Any) -> dict[str, Any]:
        (out / "evidence.png").write_bytes(b"generated")
        return {"checks": [], "pass": True}

    monkeypatch.setattr(qa, "run_health", health)
    monkeypatch.setattr(qa, "run_width", lambda *a, **k: _passing_width(a[2]))
    assert qa.main([
        "https://ref.test/", "http://impl.test/", "demo", "qa", "--ref-root", str(artifacts),
        "--impl-root", str(impl), "--jobs", "1",
    ]) == 0
    assert _qa_problem(out, impl) is None
    (out / "later-capture.png").write_bytes(b"generated")
    assert _qa_problem(out, impl) is None
    (impl / "index.html").write_text("changed")
    assert "stale" in (_qa_problem(out, impl) or "")


# -- finding 4: zero heights / widths are unmeasurable ---------------------


def _patch_run_width(monkeypatch: pytest.MonkeyPatch, *, height: float, inner: int) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda _s: inner)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a, **k: False)
    monkeypatch.setattr(qa, "_scroll_to", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_doc_height", lambda _s: height)
    monkeypatch.setattr(
        qa, "capture_and_compare_slice",
        lambda *a, **k: {"diffFraction": 0.0, "ssim": 1.0, "pass": True},
    )


@pytest.mark.parametrize("height,inner", [(0.0, 1440), (900.0, 0)])
def test_unmeasurable_height_or_width_fails_width(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, height: float, inner: int,
) -> None:
    _patch_run_width(monkeypatch, height=height, inner=inner)
    report = qa.run_width(
        "r", "i", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert report["pass"] is False
    assert report["scrollStatus"] == "unmeasurable"
    assert "unmeasurable" in report["scrollIssue"]


def test_timeout_output_preserves_partial_diagnostics() -> None:
    assert qa_browser._timeout_output(None) == ""
    assert qa_browser._timeout_output("partial") == "partial"
    assert qa_browser._timeout_output(b"context\xff") == "context\ufffd"


@pytest.mark.parametrize(("text", "code"), [
    ("", 0), ("null", 0), ("false", 0), ("NaN", 0), ("Infinity", 0),
    ("3261", 124), ("3261", 1), ("{}", 0), ("9" * 400, 0),
])
def test_unreadable_scroll_does_not_become_zero(
    monkeypatch: pytest.MonkeyPatch, text: str, code: int,
) -> None:
    import math

    result = subprocess.CompletedProcess([], code, text, "")
    monkeypatch.setattr(qa_browser, "_run_agent_browser", lambda _args: result)
    assert math.isnan(qa._scroll_position("test"))


@pytest.mark.parametrize("stuck", [False, True])
@pytest.mark.parametrize("last", [3261.0, float("nan")])
def test_renamed_scroll_elements_measure_lower_slices_and_still_require_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stuck: bool, last: float,
) -> None:
    _patch_run_width(monkeypatch, height=4161, inner=1440)

    def capture(_ref: str, _impl: str, offset: int, **kwargs: Any) -> dict[str, Any]:
        slice_dir = kwargs["slice_dir"]
        slice_dir.mkdir(parents=True, exist_ok=True)
        ref = slice_dir / f"dom-{offset:06d}-ref.png"
        impl = slice_dir / f"dom-{offset:06d}-impl.png"
        image = Image.new("RGB", (8, 8), (offset // 900, 20, 30))
        image.save(ref)
        image.save(impl)
        return {"diffFraction": 0.0, "ssim": 1.0, "pass": True,
                "refPath": str(ref), "implPath": str(impl)}

    monkeypatch.setattr(qa, "capture_and_compare_slice", capture)
    positions: dict[str, float] = {}
    monkeypatch.setattr(qa, "_scroll_to", lambda session, offset: positions.update({session: offset}))
    def read_position(session: str) -> float:
        if stuck:
            return 0.0
        if positions[session] == 3600:
            return last if session == "r" else 3261.0
        return positions[session]

    monkeypatch.setattr(qa, "_scroll_position", read_position)
    monkeypatch.setattr(qa, "_scroll_driver", lambda session: {
        "driver": "element", "via": "dominant", "descriptor": {
            "tag": "div", "id": session, "classes": f"{session}-content", "dataSlot": "",
        },
    })
    report = qa.run_width(
        "r", "i", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    passed = not stuck and last == 3261
    assert report["pass"] is passed
    assert [row["offset"] for row in report["slices"]] == (
        [0] if stuck else [0, 900, 1800, 2700] + ([3600] if passed else [])
    )
    readings = report["scrollObservations"][-2:]
    json.dumps(readings, allow_nan=False)
    if stuck:
        assert "did not reach requested scroll offset" in report["scrollIssue"]
        assert readings[0]["observedOffset"] == 0.0
        assert report["scrollStatus"] == "unmeasurable"
    elif not passed:
        assert "reference scroll offset unavailable" in report["scrollIssue"]
        assert readings[0]["observedOffset"] is None
        assert readings[1]["observedOffset"] == 3261
        assert report["scrollStatus"] == "unmeasurable"
    else:
        assert readings[0] == {
            "side": "reference", "requestedOffset": 3600, "expectedOffset": 3261, "observedOffset": 3261,
        }
        assert report["scrollStatus"] == "measured"
        assert report["scrollIssueCode"] is None


@pytest.mark.parametrize(("impl_stop", "offsets"), [
    (2059.0, [0, 900, 1800, 2700, 3261]),  # Both pages carry the visitor to the same stop.
    (2300.0, [0, 900]),  # The clone stops somewhere else.
    (1800.0, [0, 900]),  # The clone stays.
])
def test_a_page_that_takes_over_the_scroll_is_scored_where_it_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, impl_stop: float, offsets: list[int],
) -> None:
    _patch_run_width(monkeypatch, height=4161, inner=1440)
    positions: dict[str, float] = {}

    def scroll(session: str, offset: float) -> None:
        stop = 2059.0 if session == "r" else impl_stop
        positions[session] = stop if offset == 1800 else min(offset, 3261.0)

    monkeypatch.setattr(qa, "_scroll_to", scroll)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: positions[session])
    monkeypatch.setattr(qa, "repeated_slice_issue", lambda *a: (None, None))
    monkeypatch.setattr(qa, "run_independent_calibration", lambda *a, **k: None)
    report = qa.run_width(
        "r", "i", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert [min(row["offset"], 3261) for row in report["slices"]] == offsets
    taken = [row["scrollTakenOver"] for row in report["slices"] if "scrollTakenOver" in row]
    if impl_stop == 2059:
        assert report["scrollIssue"] is None and taken == [{"reference": 2059.0, "implementation": 2059.0}]
    else:
        assert "did not reach requested scroll offset 1800" in report["scrollIssue"] and taken == []
        assert ("the clone does not" in report["scrollIssue"]) is (impl_stop == 1800)


@pytest.mark.parametrize("grown,issue,expected", [
    ({"r": 3000.0, "i": 3000.0}, None, [0, 900, 1800, 2700]),
    ({"r": 3000.0, "i": 2000.0}, "document heights differ after scrolling", [0, 900, 1800]),
    ({"r": 2000.0, "i": 2000.0}, None, [0, 900, 1800]),
])
def test_a_page_that_grows_while_scrolling_is_measured_to_its_new_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grown: dict[str, float], issue: str | None, expected: list[int],
) -> None:
    _patch_run_width(monkeypatch, height=2000.0, inner=1440)
    positions = {"r": 0.0, "i": 0.0}

    def height(session: str) -> float:
        # A pinned section below 900 px adds its length once the page has reached it.
        return grown[session] if positions[session] >= 900 else 2000.0

    def scroll(session: str, offset: float) -> None:
        positions[session] = offset
        positions[session] = min(offset, height(session) - 900)

    monkeypatch.setattr(qa, "_doc_height", height)
    monkeypatch.setattr(qa, "_scroll_to", scroll)
    monkeypatch.setattr(qa, "_scroll_position", lambda session: positions[session])
    monkeypatch.setattr(qa, "repeated_slice_issue", lambda *a: (None, None))
    monkeypatch.setattr(qa, "run_independent_calibration", lambda *a, **k: None)
    report = qa.run_width(
        "r", "i", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
        recon=None, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert [row["offset"] for row in report["slices"]] == expected
    if expected[-1] == 2700:
        assert report["finalDocHeights"] == {"ref": grown["r"], "impl": grown["i"]}
    if issue is None:
        assert report["scrollIssue"] is None and report["scrollStatus"] == "measured"
    else:
        assert issue in report["scrollIssue"] and report["pass"] is False


# -- finding 5: failed screenshots are not a 0.0 stddev --------------------


def test_run_health_fails_when_screenshot_capture_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa_health, "_fetch_impl_page", lambda url, timeout=5.0: (200, "<html>hi</html>", None))
    monkeypatch.setattr(qa_health, "_open_at_width", lambda *a, **k: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa_health, "wait_intro_settle", lambda *a, **k: None)

    def shot(session: str, path: Path) -> bool:
        if "impl" in session:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), (200, 30, 30)).save(path)
        return True

    monkeypatch.setattr(qa_health, "_screenshot", shot)
    monkeypatch.setattr(qa_health, "_root_opacity", lambda _s: 1.0)
    monkeypatch.setattr(qa_health, "_console_and_error_lines", lambda _s: [])
    monkeypatch.setattr(qa_health, "_overflow_metrics", lambda _s: (390.0, 390.0))
    health = qa.run_health("ref-s", "impl-s", "https://ref", "http://impl", tmp_path, impl_root=None, intro_settle_ms=None)
    row = next(c for c in health["checks"] if c["name"] == "blank-viewport")
    assert row["pass"] is False and "screenshot capture failed" in row["detail"]
    assert health["pass"] is False


# -- finding 10: component traversal ---------------------------------------


def test_entry_points_reject_traversal_components(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        qa.run_qa("https://r", "http://i", "../evil", "s", ref_root=tmp_path, widths_override=None,
                  slice_threshold=0.1, ssim_threshold=0.9)
    with pytest.raises(ValueError):
        gpu.run_gpu_check("http://i", "../evil", "s", ref_root=tmp_path)
    with pytest.raises(ValueError):
        repair_plan.build_repair_plan("https://r", "http://i", "../evil", "s", ref_root=tmp_path)
    assert gpu.main(["http://i", "../evil", "s", "--ref-root", str(tmp_path)]) == 2
    assert repair_plan.main(["https://r", "http://i", "../evil", "s", "--ref-root", str(tmp_path)]) == 2
    assert not (tmp_path.parent / "evil").exists()


# -- finding 14: missing agent-browser -------------------------------------


def test_recon_missing_agent_browser_writes_error_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(*_a: Any, **_k: Any) -> Any:
        raise FileNotFoundError("agent-browser")

    monkeypatch.setattr(recon.subprocess, "run", missing)
    with pytest.raises(recon.ReconError):
        recon.AgentBrowser("s").open("https://example.com")
    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    rc = recon.main(["https://example.com", "demo", "sess", "--ref-root", str(tmp_path)])
    assert rc == 1
    manifest = json.loads((tmp_path / "demo" / "recon.json").read_text())
    assert manifest["captureStatus"] == "error"


# -- finding 15: repair plan routes check and section rows -----------------


def test_repair_plan_routes_failing_checks_and_sections(tmp_path: Path) -> None:
    ref_dir = tmp_path / "demo"
    ref_dir.mkdir()
    qa_json = {
        "pass": False, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"1440": {
            "pass": False, "heightPass": True, "docHeightRef": 900, "docHeightImpl": 900, "slices": [],
            "checks": [
                {"name": "typography-parity", "pass": False, "detail": "font mismatch"},
                {"name": "keyframes-diff", "pass": False, "detail": "missing keyframes"},
                {"name": "reveal-trigger", "pass": False, "detail": "stuck"},
                {"name": "transition-fires", "pass": False, "detail": "no fire"},
                {"name": "runtime-image-validity", "pass": False, "detail": "broken img"},
                {"name": "ok-check", "pass": True, "detail": ""},
            ],
            "sections": [
                {"slug": "hero", "selector": ".hero", "status": "fail", "reason": "height delta"},
                {"slug": "foot", "selector": ".foot", "status": "pass"},
            ],
        }},
    }
    (ref_dir / "fast-qa.json").write_text(json.dumps(qa_json))
    plan = repair_plan.build_repair_plan("https://ref", "http://impl", "demo", "sess", ref_root=tmp_path)
    by_target = {i["target"]: i for i in plan["issues"]}
    for name, script in (
        ("typography-parity", "typography-parity-check.sh"),
        ("keyframes-diff", "keyframes-diff.sh"),
        ("reveal-trigger", "reveal-trigger-check.sh"),
        ("transition-fires", "transition-compare.sh"),
        ("runtime-image-validity", "runtime-image-validity-check.sh"),
    ):
        assert script in by_target[f"{name}@1440"]["diagnosisCommand"]
    assert "ok-check@1440" not in by_target
    assert "section-compare.sh" in by_target["hero@1440"]["diagnosisCommand"]
    assert "foot@1440" not in by_target


# -- finding 24: slice cap truncation --------------------------------------


def test_sweep_slice_cap_marks_truncated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_fast_recon import FakeBrowser

    monkeypatch.setattr(recon, "build_bundle", lambda path: path.write_text("function motionProbe() {}"))
    monkeypatch.setattr(recon, "measure_intro_settle", lambda browser: 123)
    monkeypatch.setattr(recon, "detect_reference_variants", lambda *args: {"loads": 4, "distinct": 1})

    class TallBrowser(FakeBrowser):
        def __init__(self, session: str, timeout_ms: int = 0) -> None:
            super().__init__(session, timeout_ms)
            self._doc_height = 900 * 200

    manifest = recon.run_recon(
        "https://example.com", "tall", "s", ref_root=tmp_path, widths=[390], timeout_ms=5000,
        browser_factory=TallBrowser,
    )
    assert manifest["artifacts"]["sweep-390"]["truncated"] is True
    assert manifest["captureStatus"] != "ok"


# -- misc: _selector_exists unwraps eval JSON ------------------------------


@pytest.mark.parametrize("raw,expected", [("true", True), ('"true"', True), ("false", False), ("null", False)])
def test_selector_exists_unwraps_eval_json(monkeypatch: pytest.MonkeyPatch, raw: str, expected: bool) -> None:
    monkeypatch.setattr(qa_browser, "_eval_text", lambda _s, _js: raw)
    assert qa._selector_exists("s", ".x") is expected
