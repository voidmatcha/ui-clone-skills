"""Endpoint parity must not conceal observed CSS transition timing differences."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from ui_clone.fast import qa_hover


def effect(**changes: Any) -> dict[str, Any]:
    return {"property": "opacity", "duration": 200, "delay": 0, "easing": "linear",
            "keyframeEasing": ["ease", "linear"], **changes}


def observation(enter: list[dict[str, Any]], exit: list[dict[str, Any]]) -> tuple[Any, ...]:
    return True, {"opacity": "0", "_hover": {"timing": {"enter": enter, "exit": exit}}}, {"opacity": "1"}


@pytest.mark.parametrize("direction", ["enter", "exit"])
@pytest.mark.parametrize("change", [{"duration": 800}, {"delay": 300}, {"easing": "ease-in"},
                                     {"keyframeEasing": ["linear", "linear"]}, {"property": "transform"}, None])
def test_observed_timing_mismatch_rejects_equal_endpoints(
    monkeypatch: pytest.MonkeyPatch, direction: str, change: dict[str, Any] | None,
) -> None:
    ref = observation([effect()], [effect()])
    impl = copy.deepcopy(ref)
    impl[1]["_hover"]["timing"][direction] = [effect(**change)] if change else []
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda session, *_a, **_k: ref if session == "ref" else impl)
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", object())
    assert entry["outcome"] == "fail"
    assert "timing" in entry["reason"]
    assert entry["coverage"]["endpoints"] is True


def test_unobserved_transitions_do_not_prove_timing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda *_a, **_k: observation([], []))
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", object())
    assert entry["outcome"] == "pass"
    assert entry["coverage"]["timing"] == "not-measured"
    assert entry["coverage"]["trajectory"] == "not-measured"


def test_equal_native_timing_does_not_certify_trajectory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda *_a, **_k: observation([effect()], [effect()]))
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", object())
    assert entry["outcome"] == "pass"
    assert entry["coverage"]["timing"] == "matched"
    assert entry["coverage"]["trajectory"] == "not-measured"


def test_zero_measurable_rows_are_labelled() -> None:
    row = qa_hover.transition_fires_result([{"outcome": "skip"}])
    assert row["status"] == "not-measured"
    assert row["coverage"]["timingMatched"] == 0


def test_one_observed_direction_is_partial() -> None:
    receipt = {"timing": {"enter": [effect()], "exit": []}}
    row = qa_hover._compare_hover_timing(receipt, receipt)
    assert row["status"] == "partial"
    assert row["directions"] == {"enter": "matched", "exit": "not-measured"}


def test_style_probe_records_only_native_subject_transitions() -> None:
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is unavailable")
    script = qa_hover._hover_style_js(".subject", timing_phase="enter")
    exit_script = qa_hover._hover_style_js(".subject", timing_phase="exit")
    done_script = qa_hover._hover_style_js(".subject", timing_phase="done")
    fixture = r"""
      globalThis.window=globalThis;globalThis.scrollY=0;globalThis.innerWidth=1440;globalThis.innerHeight=900;
      let handler;const rect={x:20,y:20,width:30,height:30};
      const subject={getBoundingClientRect:()=>rect,getAnimations:()=>effects,
        matches:()=>false,contains:()=>false};
      globalThis.document={querySelector:()=>subject,elementFromPoint:()=>subject,
        addEventListener:(name,fn)=>{handler=fn},removeEventListener:()=>{}};
      globalThis.getComputedStyle=()=>({opacity:'0',pointerEvents:'auto'});
      globalThis.CSSTransition=class {constructor(){this.transitionProperty='opacity';this.playState='finished';
        this.effect={getTiming:()=>({duration:200,delay:30,easing:'linear'}),
        getKeyframes:()=>[{easing:'ease'},{easing:'linear'}]};}};
      const effects=[new CSSTransition()];
      globalThis.requestAnimationFrame=done=>setTimeout(done);
    """
    program = ("(async()=>{" + fixture + "const first=await " + script + ";"
               "handler({target:{},propertyName:'opacity'});"
               "handler({target:subject,pseudoElement:'::before',propertyName:'opacity'});"
               "handler({target:subject,propertyName:'opacity'});const second=await " + exit_script + ";"
               "handler({target:subject,propertyName:'opacity'});console.log(await " + done_script + ");})()")
    run = subprocess.run([node], input=program, text=True, capture_output=True, timeout=10)
    assert run.returncode == 0, run.stderr
    timing = json.loads(run.stdout)["_timing"]
    expected = effect(delay=30)
    assert timing == {"enter": [expected], "exit": [expected]}


def test_hover_record_waits_for_a_frame_and_keeps_finished_transitions() -> None:
    script = qa_hover._hover_style_js(".subject", timing_phase="exit")
    # Without a drawn frame the caller must read again, not accept an empty record.
    assert script.index("requestAnimationFrame") < script.index("document.querySelector")
    assert "transitioning=!framed ||" in script
    # A finished transition is no longer listed by getAnimations().
    assert "e.animation?[e.animation]:el.getAnimations()" in script


def test_a_transition_missing_from_one_page_still_fails() -> None:
    fired = {"timing": {"enter": [{"property": "fill", "duration": 20}], "exit": []}}
    assert qa_hover._compare_hover_timing(fired, {"timing": {"enter": [], "exit": []}})["status"] == "fail"
