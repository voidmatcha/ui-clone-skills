"""State obligations catch behavioral omissions that settled pixels cannot prove."""
from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

import pytest

from ui_clone.fast.runtime_states import capture, compare_case, sample_script, validate_spec


def style_case() -> dict[str, Any]:
    return {"id": "header-scroll", "sourceEvidence": "reference recording 0s/1s/2s",
            "selector": "header", "attributes": ["class"], "styles": ["background-color"],
            "steps": [{"action": "wait"}, {"action": "scroll", "direction": "down", "pixels": 51},
                      {"action": "scroll", "direction": "up", "pixels": 51}]}


def state(value: str) -> dict[str, Any]:
    return {"count": 1, "attributes": {"class": value}, "styles": {"background-color": value}}


def video(time: float, paused: bool) -> dict[str, Any]:
    return {"count": 1, "video": {"currentTime": time, "paused": paused, "ended": False,
                                  "loop": True, "duration": 10., "playbackRate": 1., "readyState": 4}}


def video_case() -> dict[str, Any]:
    return {"id": "card-media", "sourceEvidence": "reference hover playback and leave reset recording",
            "selector": "video", "video": True,
            "steps": [{"action": "wait"}, {"action": "hover", "selector": ".card"},
                      {"action": "wait", "waitMs": 1000}, {"action": "move", "x": 0, "y": 0},
                      {"action": "wait", "waitMs": 1000}]}


def test_scroll_active_and_reset_state_must_match() -> None:
    reference = {"samples": [state("base"), state("scrolled"), state("base")]}
    assert compare_case(style_case(), reference, reference)["status"] == "PASS"
    clone = {"samples": [state("base"), state("base"), state("base")]}
    result = compare_case(style_case(), reference, clone)
    assert result["status"] == "MISMATCH"
    assert "step 1" in str(result["issues"])
    clone["samples"][1] = state("scrolled")
    clone["samples"][2] = state("scrolled")
    assert compare_case(style_case(), reference, clone)["status"] == "MISMATCH"


@pytest.mark.parametrize("reference,implementation,status", [
    ({"error": "load failed"}, {}, "UNMEASURABLE"),
    ({"samples": [state("a"), state("b"), state("a")]}, {}, "MISSING"),
    ({"samples": [{"count": 0}] * 3}, {"samples": [state("a")] * 3}, "UNMEASURABLE"),
    ({"samples": [state("a"), state("b"), state("a")]}, {"samples": [{"count": 2}] * 3}, "MISSING"),
    ({"samples": [state("a")] * 3}, {"samples": [state("a")] * 3}, "UNMEASURABLE"),
    ({"samples": [None] * 3}, {"samples": [state("a")] * 3}, "UNMEASURABLE"),
])
def test_incomplete_or_vacuous_evidence_never_passes(reference: dict[str, Any],
                                                   implementation: dict[str, Any], status: str) -> None:
    assert compare_case(style_case(), reference, implementation)["status"] == status


def test_video_elapsed_times_tolerant_and_leave_really_stops_progress() -> None:
    ref = {"samples": [video(0, True), video(1, False), video(2, False), video(2.1, True), video(2.1, True)]}
    clone = {"samples": [video(0, True), video(3, False), video(4.15, False), video(4.2, True), video(4.2, True)]}
    assert compare_case(video_case(), ref, clone)["status"] == "PASS"
    clone["samples"][4] = video(4.9, True)
    result = compare_case(video_case(), ref, clone)
    assert result["status"] == "MISMATCH"
    assert "paused video progresses" in str(result["issues"])


def test_video_claims_playing_but_frozen_fails() -> None:
    ref = {"samples": [video(0, True), video(1, False), video(2, False), video(2.1, True), video(2.1, True)]}
    clone = copy.deepcopy(ref)
    clone["samples"][2] = video(1, False)
    assert compare_case(video_case(), ref, clone)["status"] == "MISMATCH"


def test_video_loop_wrap_supported_but_unready_source_is_not_a_failure() -> None:
    case = {**video_case(), "steps": [{"action": "wait"}, {"action": "wait"}]}
    ref = {"samples": [video(9.8, False), video(.8, False)]}
    clone = {"samples": [video(4, False), video(5, False)]}
    assert compare_case(case, ref, clone)["status"] == "PASS"
    ref["samples"][1]["video"]["readyState"] = 0
    assert compare_case(case, ref, clone)["status"] == "UNMEASURABLE"


def test_paused_only_video_does_not_establish_hover_behavior() -> None:
    case = {**video_case(), "steps": [{"action": "wait"}, {"action": "wait"}]}
    ref = {"samples": [video(0, True), video(0, True)]}
    assert compare_case(case, ref, ref)["status"] == "UNMEASURABLE"


def test_spec_requires_explicit_evidence_and_native_inputs() -> None:
    assert validate_spec({"schemaVersion": 1, "cases": [style_case()]})
    for field, value in (("sourceEvidence", ""), ("steps", []), ("styles", "color")):
        bad = {**style_case(), field: value}
        with pytest.raises(ValueError):
            validate_spec({"schemaVersion": 1, "cases": [bad]})
    with pytest.raises(ValueError):
        validate_spec({"schemaVersion": 1, "cases": [style_case(), style_case()]})


def test_capture_uses_real_inputs_and_does_not_play_or_pause_media() -> None:
    class Browser:
        def __init__(self) -> None:
            self.commands: list[list[str]] = []
        def open(self, _url: str) -> None:
            pass
        def set_viewport(self, _width: int, _height: int) -> None:
            pass
        def reload(self) -> None:
            pass
        def wait_ms(self, _ms: int) -> None:
            pass
        def eval_json(self, _script: str) -> dict[str, Any]:
            return state("a")
        def _run(self, args: list[str]) -> Any:
            self.commands.append(args)
            return SimpleNamespace(returncode=0, stderr="")
    browser = Browser()
    trace = capture(browser, "https://example.com", style_case(), 1440, 900)
    assert len(trace["samples"]) == 3
    assert browser.commands == [["scroll", "down", "51"], ["scroll", "up", "51"]]
    script = sample_script(video_case())
    assert script.startswith("(() => {")
    assert ".play(" not in script and ".pause(" not in script


def test_source_evidence_is_hash_bound_and_missing_file_rejected(tmp_path: Any) -> None:
    from ui_clone.fast.runtime_states import bind_source_evidence
    source = tmp_path / "reference.json"
    source.write_text('{"observation":"scroll changes header"}')
    case = {**style_case(), "sourceEvidence": "reference.json#header at 51px"}
    first = bind_source_evidence([case], tmp_path)
    assert first[case["id"]]["locator"] == "header at 51px"
    source.write_text("changed")
    assert first != bind_source_evidence([case], tmp_path)
    source.unlink()
    with pytest.raises(OSError):
        bind_source_evidence([case], tmp_path)


def test_cli_records_provenance_and_rejects_mid_capture_source_edit(tmp_path: Any, monkeypatch: Any) -> None:
    import json

    from ui_clone.fast import runtime_states
    impl = tmp_path / "impl"
    impl.mkdir()
    source = impl / "main.js"
    source.write_text("original")
    observation = tmp_path / "reference.json"
    observation.write_text("observed source scroll states")
    spec = tmp_path / "runtime-state-spec.json"
    spec.write_text(json.dumps({"schemaVersion": 1, "cases": [
        {**style_case(), "sourceEvidence": "reference.json"}]}))
    output = tmp_path / "runtime-states.json"
    monkeypatch.setattr(runtime_states, "AgentBrowser", lambda _session: SimpleNamespace(close=lambda: None))
    trace = {"samples": [state("base"), state("scrolled"), state("base")]}
    def captured(*_args: Any) -> dict[str, Any]:
        return copy.deepcopy(trace)
    monkeypatch.setattr(runtime_states, "capture", captured)
    args = ["https://original.example", "http://clone.example", str(spec), str(output),
            "--session", "states-unit", "--impl-root", str(impl)]
    assert runtime_states.main(args) == 0
    report = json.loads(output.read_text())
    assert report["scope"] == "declared-cases-only"
    assert report["implementationFingerprint"]["root"] == str(impl)
    assert report["sourceEvidence"]["header-scroll"]["sha256"]
    def captured_with_edit(*_args: Any) -> dict[str, Any]:
        source.write_text("edited during capture")
        return copy.deepcopy(trace)
    monkeypatch.setattr(runtime_states, "capture", captured_with_edit)
    assert runtime_states.main(args) == 1
    assert json.loads(output.read_text())["inputsStable"] is False


def test_lazy_hover_video_can_start_unloaded_then_play_and_pause() -> None:
    ref = {"samples": [video(0, True), video(0, False), video(1, False), video(1, True), video(1, True)]}
    ref["samples"][0]["video"]["readyState"] = 0
    assert compare_case(video_case(), ref, copy.deepcopy(ref))["status"] == "PASS"
