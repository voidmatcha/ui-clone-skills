"""GPU per-surface evidence must never fall back to whole viewport frames."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import qa, qa_browser, qa_gpu


@pytest.fixture
def capture_stubs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Path]:
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "_surface_shown", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "gpu_sample_context", lambda _s: {
        "status": "observed", "hidden": False, "visibilityState": "visible",
    })
    monkeypatch.setattr(qa_browser, "_run_agent_browser", lambda *_a: (_ for _ in ()).throw(
        AssertionError("unexpected real browser command in GPU crop fixture")
    ))
    monkeypatch.setattr(qa_gpu, "_open_at_width", lambda *args: None)
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda *args: None)
    monkeypatch.setattr(qa.time, "sleep", lambda *args: None)
    captures: list[Path] = []

    def frames(session: str, out_dir: Path, **kwargs: Any) -> list[Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "frame.png"
        Image.new("RGB", (1440, 900), "red").save(path)
        captures.append(path)
        return [path]

    monkeypatch.setattr(qa_gpu, "capture_motion_frames", frames)
    monkeypatch.setattr(qa_gpu.canvas_motion, "motion_summary_from_paths", lambda *args: {"animates": True})
    monkeypatch.setattr(qa_gpu.canvas_motion, "motion_verdict", lambda *args: ("pass", "synthetic matched surface"))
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
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *args: rect)
    result = qa.check_gpu_surface("ref", "impl", surface(), tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert capture_stubs == []
    assert qa.build_report("hero", "ref", "impl", {}, [result])["pass"] is False


def test_offscreen_gpu_target_retains_requested_and_observed_driver_evidence(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda _session, _script: '{"driver":"native","offset":0}')
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *a: {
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
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda session, y: scrolls.append(y))

    def live_rect(*args: Any) -> dict[str, Any]:
        assert scrolls  # live rect measured after activation, not before scrolling
        return {"x": 100, "y": 50, "width": 400, "height": 500}

    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", live_rect)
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
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *args: '{"count": ' + str(count) + '}')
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

    monkeypatch.setattr(qa_gpu, "_eval_text", eval_text)
    assert qa_gpu.surface_viewport_rect("ref", "canvas.hero") == {"x": 100, "y": 50, "width": 400, "height": 500}
    assert 'querySelectorAll("canvas.hero")' in scripts[0]
    assert "nodes.length !== 1" in scripts[0]
    assert "getBoundingClientRect" in scripts[0]


def test_crop_frames_never_returns_full_frames_on_invalid_crop(tmp_path: Path) -> None:
    frame = tmp_path / "small.png"
    Image.new("RGB", (100, 100), "blue").save(frame)
    assert qa_gpu.crop_frames([frame], (0, 900, 100, 1000)) == []
    valid = qa_gpu.crop_frames([frame], (-10, -10, 50, 50))
    with Image.open(valid[0]) as crop:
        assert crop.size == (50, 50)


def test_actual_frame_dimensions_cannot_trigger_full_viewport_fallback(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *args: {"x": 0, "y": 800, "width": 1440, "height": 100})
    frame = tmp_path / "short.png"
    Image.new("RGB", (1440, 500), "red").save(frame)
    monkeypatch.setattr(qa_gpu, "capture_motion_frames", lambda *args, **kwargs: [frame])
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
                     widths_override=[1440], slice_threshold=0.03, ssim_threshold=0.9, jobs=1,
                     scope="responsive") == 1
    assert indices == [0, 1]
    report = json.loads((out / "fast-qa-iteration.json").read_text(encoding="utf-8"))
    assert report["scope"]["acceptanceEligible"] is False
    assert len(report["gpu"]) == 2


def gpu_candidate(selector: str, kind: str = "WEBGL2", y: float = 0) -> dict[str, Any]:
    return {"selector": selector, "surface": kind, "rect": {"x": 0, "y": y, "w": 1440, "h": 900}}


def gpu_reference() -> dict[str, Any]:
    return {"selector": "[id='effect']",
            "contextType": "WEBGL2", "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900}}


def test_gpu_liveness_rejects_duplicate_exact_identity_even_if_only_one_overlaps() -> None:
    ref = gpu_reference()
    candidates = [gpu_candidate(ref["selector"]), gpu_candidate(ref["selector"], y=1800)]
    live, reason = qa_gpu.gpu_liveness(ref, candidates)
    assert live is False
    assert "ambiguous implementation surface identity" in reason


@pytest.mark.parametrize("second_kind", ["WEBGL1", "CANVAS2D", "CANVAS_UNKNOWN"])
@pytest.mark.parametrize("reverse", [False, True])
def test_gpu_liveness_rejects_ambiguous_geometry_independent_of_context_and_order(
    second_kind: str, reverse: bool,
) -> None:
    candidates = [gpu_candidate("canvas.live"), gpu_candidate("canvas.other", second_kind)]
    if reverse:
        candidates.reverse()
    live, reason = qa_gpu.gpu_liveness(gpu_reference(), candidates)
    assert live is False
    assert "ambiguous implementation surface geometry" in reason


@pytest.mark.parametrize(("kind", "y"), [("CANVAS2D", 0), ("CANVAS_UNKNOWN", 0), ("WEBGL2", 1800)])
def test_exact_structural_identity_still_requires_live_context_at_reference_position(kind: str, y: float) -> None:
    ref = gpu_reference()
    ref["selector"] = "html > body:nth-of-type(1) > canvas:nth-of-type(1)"
    # React wrappers can make a matching structural path address another canvas.
    # An unrelated live renderer cannot rescue that matched candidate.
    candidates = [gpu_candidate(ref["selector"], kind, y), gpu_candidate("canvas.unrelated")]
    candidates[0]["semanticAliases"] = ["canvas[class~='effect']"]
    assert qa_gpu.gpu_liveness(ref, candidates, validated_reference_aliases=["canvas[class~='effect']"])[0] is False


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_reference_aliases_are_revalidated_against_current_reference_node(monkeypatch: pytest.MonkeyPatch) -> None:
    def evaluate(_session: str, script: str) -> str:
        harness = """
const target = {getBoundingClientRect: () => ({x: 0, y: 0, width: 1440, height: 900})}, other = {};
const matches = {primary: [target], persistent: [target], expired: [], wrong: [other], ambiguous: [target, other]};
global.document = {querySelectorAll: selector => matches[selector] || []};
"""
        return subprocess.run(["node", "-e", harness + "process.stdout.write(JSON.stringify(" + script + "));"],
                              check=True, capture_output=True, text=True, timeout=15).stdout
    monkeypatch.setattr(qa_gpu, "_eval_text", evaluate)
    rect = qa_gpu.surface_viewport_rect("ref", "primary", ["persistent", "expired", "wrong", "ambiguous"])
    assert rect["validatedAliases"] == ["persistent"]


@pytest.mark.parametrize("validation", [None, "missing", [17], ["unrequested"]])
def test_missing_or_malformed_alias_validation_is_not_successful_empty_validation(
    validation: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = {"count": 1, "rect": {"x": 0, "y": 0, "width": 1440, "height": 900},
                "validatedAliases": validation}
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_args: json.dumps(response))
    with pytest.raises(ValueError, match="alias validation"):
        qa_gpu.surface_viewport_rect("ref", "canvas", ["effect"])


def test_unavailable_reference_alias_validation_leaves_surface_incomplete(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    ref = {**surface(), "semanticAliases": ["effect"]}
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *_args: {"x": 0, "y": 0, "width": 1440, "height": 900})
    result = qa.check_gpu_surface("ref", "impl", ref, tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert "alias validation is unavailable" in result["reason"]
    assert capture_stubs == []


def test_gpu_sample_carries_only_current_validated_reference_aliases(
    capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    ref = surface()
    ref["semanticAliases"] = ["persistent", "expired"]
    def measure(_session: str, _selector: str, aliases: list[str]) -> dict[str, Any]:
        assert aliases == ["persistent", "expired"]
        return {"x": 0, "y": 0, "width": 1440, "height": 900, "validatedAliases": ["persistent"]}
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", measure)
    result = qa.check_gpu_surface("ref", "impl", ref, tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["validatedReferenceAliases"] == ["persistent"]
    assert "validatedAliases" not in result["liveReferenceRect"]


@pytest.mark.parametrize("shown,expected", [({2700.0, 3600.0, 4500.0}, 4500.0), ({3600.0}, 0.0), (set(), 0.0)])
def test_a_surface_that_mounts_on_scroll_is_measured_where_it_shows(
    shown: set[float], expected: float, capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    at = {"ref": 0.0, "impl": 0.0}
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda session, y: at.update({session: float(y)}))
    monkeypatch.setattr(qa_gpu, "scroll_reachability", lambda *_a: {})
    monkeypatch.setattr(qa_gpu, "_surface_shown", lambda session, _names: True if at[session] in shown else None)

    def shoot(session: str, path: Path) -> bool:  # A section covers the layer at 3600.
        path.parent.mkdir(parents=True, exist_ok=True)
        level = {2700.0: 5, 4500.0: 40}.get(at[session], 0) if path.stem != "hidden" else 0
        Image.new("RGB", (8, 8), (level, level, level)).save(path)
        return True

    monkeypatch.setattr(qa_gpu, "_screenshot", shoot)
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a: "true")

    def measure(_session: str, selector: str, aliases: list[str]) -> dict[str, Any]:
        if at["ref"] not in shown:
            raise ValueError("reference surface selector is missing, ambiguous, or unmeasurable")
        assert selector == "canvas.ink"
        return {"x": 0, "y": 0, "width": 1440, "height": 900, "validatedAliases": aliases}

    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", measure)
    row = {"selector": "body > canvas:nth-of-type(2)", "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900}, "fixed": True,
           "range": {"top": 0, "bottom": 9000}, "semanticAliases": ["canvas.ink"]}
    result = qa.check_gpu_surface("ref", "impl", row, tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert (result["verdict"], result["captureScrollY"]) == ("pass" if expected else "incomplete", expected)
    assert result["selector"] == row["selector"]
    if expected:
        assert at == {"ref": expected, "impl": expected}


def test_an_alias_that_names_the_parent_finds_a_canvas_with_its_own_class(monkeypatch: pytest.MonkeyPatch) -> None:
    alias = "div[class~='Container'] > canvas"
    ref = {**gpu_reference(), "selector": "html > body > canvas", "semanticAliases": [alias]}
    rows = [aliased_candidate("canvas.one", "canvas[class~='h-full']")]
    assert qa_gpu.gpu_liveness(ref, rows, validated_reference_aliases=[alias])[0] is False
    for count, live in ((2, False), (1, True)):
        monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a, count=count: json.dumps([{"alias": alias, "count": count, "row": 0}]))
        qa_gpu._add_live_aliases("impl", rows, [alias])
        assert qa_gpu.gpu_liveness(ref, rows, validated_reference_aliases=[alias])[0] is live


def aliased_candidate(selector: str, *aliases: str, y: float = 0) -> dict[str, Any]:
    return {**gpu_candidate(selector, y=y), "semanticAliases": list(aliases),
            "semanticAliasMatches": [{"selector": alias, "count": 1} for alias in aliases]}


def test_validated_alias_maps_across_wrappers_without_trusting_structural_path_collision() -> None:
    ref = gpu_reference()
    ref["selector"] = "html > body > canvas"
    rows = [aliased_candidate(ref["selector"], "unrelated"), aliased_candidate("html > body > main > canvas", "effect")]
    live, _, matched = qa._gpu_liveness_match(ref, rows, validated_reference_aliases=["effect"])
    assert live is True
    assert matched is rows[1]
    assert qa_gpu.gpu_liveness(ref, rows)[0] is False


def test_stored_aliases_cannot_replace_current_reference_validation() -> None:
    ref = {**gpu_reference(), "selector": "html > body > canvas", "semanticAliases": ["effect"]}
    rows = [aliased_candidate("canvas.one", "effect"), aliased_candidate("canvas.two", "other")]
    assert qa_gpu.gpu_liveness(ref, rows)[0] is False
    assert qa_gpu.gpu_liveness(ref, rows, validated_reference_aliases=[])[0] is False


def test_conflicting_aliases_cannot_be_resolved_by_geometry_or_first_match() -> None:
    rows = [aliased_candidate("canvas.one", "first"), aliased_candidate("canvas.two", "second", y=1800)]
    for order in (rows, list(reversed(rows))):
        live, reason = qa_gpu.gpu_liveness(gpu_reference(), order, validated_reference_aliases=["first", "second"])
        assert live is False
        assert "conflicting aliases" in reason


def test_ambiguous_alias_cannot_be_ignored_when_another_alias_is_unique() -> None:
    row = aliased_candidate("canvas.one", "unique")
    row["semanticAliasMatches"].append({"selector": "shared", "count": 2})
    live, reason = qa_gpu.gpu_liveness(gpu_reference(), [row], validated_reference_aliases=["shared", "unique"])
    assert live is False
    assert "ambiguous implementation semantic alias" in reason


def test_missing_semantic_match_cannot_fall_back_to_unrelated_geometry() -> None:
    live, reason = qa_gpu.gpu_liveness(gpu_reference(), [aliased_candidate("canvas.one", "other")],
                                   validated_reference_aliases=["effect"])
    assert live is False
    assert "do not identify" in reason


def test_many_to_one_assignment_marks_both_reference_surfaces_incomplete() -> None:
    candidate = {**aliased_candidate("canvas.shared", "effect-a", "effect-b"),
                 "captureState": {"width": 1440, "height": 900, "scrollX": 0, "scrollY": 0}}
    first: dict[str, Any] = {"surfaceIndex": 0, "verdict": "pass", "implLive": True}
    second: dict[str, Any] = {"surfaceIndex": 1, "verdict": "pass", "implLive": True}
    assignments: dict[tuple[Any, ...], dict[str, Any]] = {}
    for result in (first, second):
        qa._record_gpu_assignment(result, candidate, viewport_width=1440, capture_scroll_y=0, assignments=assignments)
    assert all(result["verdict"] == "incomplete" and result["implLive"] is None for result in (first, second))
    assert first["matchedImplementation"]["selector"] == "canvas.shared"


def test_gpu_assignment_different_capture_states_are_not_conflated() -> None:
    assignments: dict[tuple[Any, ...], dict[str, Any]] = {}
    for offset in (0, 900):
        candidate = {**aliased_candidate("canvas.shared", "effect"),
                     "captureState": {"width": 1440, "height": 900, "scrollX": 0, "scrollY": offset}}
        result: dict[str, Any] = {"verdict": "pass", "implLive": True}
        qa._record_gpu_assignment(result, candidate, viewport_width=1440, capture_scroll_y=offset, assignments=assignments)
        assert result["verdict"] == "pass"
    assert len(assignments) == 2


def test_full_qa_carries_validated_aliases_and_rejects_many_to_one_mapping(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    out = tmp_path / "hero"
    out.mkdir()
    wrapper = out / "init-wrapper.js"
    wrapper.write_text("// Fixture only; browser calls are mocked.\n")
    references = [{**gpu_reference(), "id": f"reference-{index}", "selector": f"html > body > canvas:nth-of-type({index + 1})"}
                  for index in range(2)]
    (out / "recon.json").write_text(json.dumps({"gpuSurfaces": references, "artifacts": {"initWrapper": str(wrapper)}}))
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"pass": True, "checks": []})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: {
        "pass": True, "width": 1440, "docHeightRef": 900, "docHeightImpl": 900, "slices": [],
    })
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    def measured(*args: Any, surface_index: int, **kwargs: Any) -> dict[str, Any]:
        return {"selector": references[surface_index]["selector"], "surfaceIndex": surface_index,
                "verdict": "pass", "liveReferenceRect": {"x": 0, "y": 0, "width": 1440, "height": 900},
                "captureScrollY": 0, "validatedReferenceAliases": [f"effect-{surface_index}"]}
    monkeypatch.setattr(qa, "check_gpu_surface", measured)
    candidate = {**aliased_candidate("html > body > main > canvas", "effect-0", "effect-1"),
                 "captureState": {"width": 1440, "height": 900, "scrollX": 0, "scrollY": 0}}
    monkeypatch.setattr(qa, "impl_gpu_surfaces", lambda *args, **kwargs: [candidate])
    assert qa.run_qa("https://ref", "http://impl", "hero", "qa", ref_root=tmp_path,
                     widths_override=[1440], slice_threshold=0.03, ssim_threshold=0.9, jobs=1,
                     scope="responsive") == 1
    report = json.loads((out / "fast-qa-iteration.json").read_text())
    assert len(report["gpu"]) == 2
    for row in report["gpu"]:
        assert row["verdict"] == "incomplete"
        assert row["implLive"] is None
        assert "distinct reference surfaces" in row["reason"]
        assert row["matchedImplementation"]["selector"] == candidate["selector"]


def test_gpu_liveness_accepts_unique_identity_or_unique_geometry_only() -> None:
    ref = gpu_reference()
    assert qa_gpu.gpu_liveness(ref, [gpu_candidate(ref["selector"]), gpu_candidate("canvas.unrelated")])[0] is True
    assert qa_gpu.gpu_liveness(ref, [gpu_candidate("canvas.rebuilt"), gpu_candidate("canvas.distant", y=1800)])[0] is True


@pytest.mark.parametrize(("bottom", "draws", "expected", "verdict"), [
    (7690.0, True, 5093.0, "pass"), (7690.0, False, 3293.0, "incomplete"), (3000.0, True, 2300.0, "incomplete"),
])
def test_a_sticky_surface_below_the_top_of_its_section_is_scrolled_into_view(
    bottom: float, draws: bool, expected: float, verdict: str, capture_stubs: list[Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    at = {"ref": 0.0, "impl": 0.0}
    monkeypatch.setattr(qa_gpu, "_scroll_to", lambda session, y: at.update({session: float(y)}))
    monkeypatch.setattr(qa_gpu, "scroll_reachability", lambda *_a: {})
    monkeypatch.setattr(qa_gpu, "surface_viewport_rect", lambda *_a: {"x": 20, "y": max(0.0, 3293 - at["ref"]), "width": 1400, "height": 900})
    monkeypatch.setattr(qa_gpu, "_surface_shown", lambda *_a: True)
    monkeypatch.setattr(qa_gpu, "_surface_drawn", lambda *_a: 0.2 if draws and at["ref"] == 5093 else 0.0)
    row = {"selector": "#wheel", "bbox": {"x": 20, "y": 3293, "width": 1400, "height": 900}, "fixed": True, "range": {"top": 2300, "bottom": bottom}}
    result = qa.check_gpu_surface("ref", "impl", row, tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert (result["captureScrollY"], result["verdict"]) == (expected, verdict)
    if verdict == "pass":
        assert at == {"ref": expected, "impl": expected}


REGION = {"x": 0, "y": 0, "width": 1440, "height": 900}


def stack(*kinds: str, prefix: str = "ref", y: float = 0) -> list[dict[str, Any]]:
    return [{**gpu_candidate(f"{prefix}-{i}", kind, y), "captureState": {"width": 1440, "height": 900, "scrollX": 0, "scrollY": 0}}
            for i, kind in enumerate(kinds)]


@pytest.mark.parametrize("kinds,rank", [
    (("CANVAS2D", "WEBGL2"), 1), (("WEBGL2", "CANVAS2D"), 0), (("WEBGL2", "WEBGL2", "CANVAS2D"), 1),
])
def test_canvases_stacked_alike_on_both_pages_are_paired(kinds: tuple[str, ...], rank: int) -> None:
    ref = {**gpu_reference(), "selector": f"ref-{rank}"}
    candidate, record = qa_gpu.pair_stacked_canvases(ref, stack(*kinds), stack(*kinds, prefix="impl"), REGION)
    assert candidate is not None and candidate["selector"] == f"impl-{rank}"
    assert record["paired"] is True and (record["position"], record["count"]) == (rank + 1, len(kinds))


@pytest.mark.parametrize("ref_rows,impl_rows,selector", [
    (None, stack("CANVAS2D", "WEBGL2", prefix="impl"), "ref-1"),
    (stack("WEBGL2"), stack("WEBGL2", "CANVAS2D", prefix="impl"), "ref-0"),
    (stack("CANVAS2D", "WEBGL2"), stack("WEBGL2", "CANVAS2D", prefix="impl"), "ref-1"),
    (stack("CANVAS2D", "WEBGL2"), stack("CANVAS2D", "WEBGL2", "WEBGL2", prefix="impl"), "ref-1"),
    (stack("CANVAS2D", "WEBGL2"), stack("CANVAS2D", "CANVAS_UNKNOWN", prefix="impl"), "ref-1"),
    (stack("CANVAS_UNKNOWN", "WEBGL2"), stack("CANVAS_UNKNOWN", "WEBGL2", prefix="impl"), "ref-1"),
    (stack("CANVAS2D", "WEBGL2"), stack("CANVAS2D", "WEBGL2", prefix="impl"), "elsewhere"),
    (stack("CANVAS2D", "WEBGL2"), stack("CANVAS2D", "WEBGL2", prefix="impl"), "ref-0"),
    (stack("CANVAS2D", "WEBGL2"), [*stack("CANVAS2D", prefix="impl"), *stack("WEBGL2", prefix="impl", y=1800)], "ref-1"),
])
def test_any_difference_between_the_stacks_keeps_the_refusal(
    ref_rows: list[dict[str, Any]] | None, impl_rows: list[dict[str, Any]], selector: str,
) -> None:
    ref = {**gpu_reference(), "selector": selector}
    candidate, record = qa_gpu.pair_stacked_canvases(ref, ref_rows, impl_rows, REGION)
    assert candidate is None and record["paired"] is False and record["reason"]


@pytest.mark.parametrize("ref_kinds,motion,verdict,live", [
    (("CANVAS2D", "WEBGL2"), "pass", "pass", True),
    (("CANVAS2D", "WEBGL2"), "fail", "fail", True),
    (("WEBGL2",), "pass", "fail", False),
])
def test_full_qa_pairs_a_stack_only_when_the_reference_has_it_and_keeps_the_motion_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ref_kinds: tuple[str, ...], motion: str, verdict: str, live: bool,
) -> None:
    out = tmp_path / "hero"
    out.mkdir()
    wrapper = out / "init-wrapper.js"
    wrapper.write_text("// Fixture only; browser calls are mocked.\n")
    reference = {**gpu_reference(), "id": "scene", "selector": f"ref-{len(ref_kinds) - 1}"}
    (out / "recon.json").write_text(json.dumps({"gpuSurfaces": [reference], "artifacts": {"initWrapper": str(wrapper)}}))
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"pass": True, "checks": []})
    monkeypatch.setattr(qa, "run_width", lambda *args, **kwargs: {
        "pass": True, "width": 1440, "docHeightRef": 900, "docHeightImpl": 900, "slices": [],
    })
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    monkeypatch.setattr(qa, "check_gpu_surface", lambda *args, **kwargs: {
        "selector": reference["selector"], "surfaceIndex": 0, "verdict": motion, "reason": "measured motion",
        "liveReferenceRect": dict(REGION), "captureScrollY": 0,
    })
    opened: list[str] = []

    def surfaces(session: str, url: str, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        opened.append(url)
        return stack(*ref_kinds) if url == "https://ref" else stack("CANVAS2D", "WEBGL2", prefix="impl")

    monkeypatch.setattr(qa, "impl_gpu_surfaces", surfaces)
    qa.run_qa("https://ref", "http://impl", "hero", "qa", ref_root=tmp_path, widths_override=[1440],
              slice_threshold=0.03, ssim_threshold=0.9, jobs=1, scope="responsive")
    row = json.loads((out / "fast-qa-iteration.json").read_text())["gpu"][0]
    assert opened == ["http://impl", "https://ref"]
    assert (row["verdict"], row["implLive"], row["stackPairing"]["paired"]) == (verdict, live, live)
    if live:
        assert row["matchedImplementation"]["selector"] == "impl-1"
        assert row["reason"].startswith("measured motion") and "2 of 2" in row["reason"]
    else:
        assert "multiple canvases overlap" in row["reason"]
