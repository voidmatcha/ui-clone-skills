"""Bounded local observations expose response gaps without widening QA gates."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_hover


def sample(values: dict[str, dict[str, str]], *, hovered: bool = False) -> dict[str, Any]:
    return {"_response": {"samples": [{"key": key, "values": style} for key, style in values.items()],
                          "events": [], "truncated": False}, "_probe": {"hover": hovered}}


def receipt(*, effect: str = "subject::before", unstable: bool = False, intermediate: bool = False) -> dict[str, Any]:
    base = {effect: {"opacity": "0"}}
    active = {effect: {"opacity": "1"}}
    value: dict[str, Any] = {"initial": sample(active if unstable else base), "before": sample(base),
             "after": sample(base if intermediate else active, hovered=True), "reset": sample(base)}
    if intermediate:
        value["inFlight"] = [sample(active, hovered=True)]
    return value


@pytest.mark.parametrize("effect", ["subject::before", "descendant-0-0", "input-parent", "subject-next"])
def test_nearby_response_is_diagnostic_only(effect: str) -> None:
    result = qa_hover._hover_response_diagnostic(receipt(effect=effect))
    assert result["status"] == "observed-response"
    assert result["endpointChanges"] == [effect]
    assert "diagnostic only" in result["scope"]


def test_no_input_drift_cannot_be_attributed_to_hover() -> None:
    result = qa_hover._hover_response_diagnostic(receipt(unstable=True))
    assert result["status"] == "unstable-neighborhood"
    assert result["baselineDrift"] == ["subject::before"]


def test_return_drift_and_missing_receipts_remain_unproven() -> None:
    value = receipt()
    value["reset"] = value["after"]
    assert qa_hover._hover_response_diagnostic(value)["status"] == "unstable-neighborhood"
    assert qa_hover._hover_response_diagnostic({})["status"] == "not-measured"


def test_intermediate_change_and_short_transition_metadata_are_retained() -> None:
    value = receipt(intermediate=True)
    result = qa_hover._hover_response_diagnostic(value)
    assert result["endpointChanges"] == []
    assert result["intermediateChanges"] == ["subject::before"]
    value["inFlight"] = []
    event = {"stage": "enter", "key": "subject", "pseudo": "::before", "property": "opacity"}
    value["reset"]["_response"]["events"] = [event]
    assert qa_hover._hover_response_diagnostic(value)["transitionEvents"] == [event]


def test_inert_target_is_explicit_and_not_claimed_complete() -> None:
    value = receipt(intermediate=True)
    value["inFlight"] = []
    value["before"]["_response"]["truncated"] = True
    result = qa_hover._hover_response_diagnostic(value)
    assert result["status"] == "no-observed-response"
    assert result["truncated"] is True


@pytest.mark.parametrize("clone_change", [True, False])
def test_reference_endpoint_skip_replays_clone_diagnostic_without_scrolling_or_passing(
    monkeypatch: pytest.MonkeyPatch, clone_change: bool,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def measure(session: str, _selector: str, _qa: Any, **options: Any) -> tuple:
        calls.append((session, options))
        fired = session == "impl" and clone_change
        evidence = {"status": "measured", "response": {"status": "observed-response" if fired else "no-observed-response"}}
        return fired, {"opacity": "1", "_hover": evidence}, {"opacity": "0" if fired else "1"}

    monkeypatch.setenv("UI_CLONE_HOVER_REPLAY", "1")
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measure)
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", None)
    assert entry["outcome"] == "skip"
    assert entry["reason"] == "no measurable ref-side hover delta"
    assert calls[1][1]["reference"]["_diagnosticNoScroll"] is True
    response = entry["responseDiagnostic"]["implementation"]
    assert "implementation" not in entry
    assert response["subjectEndpointChanged"] is clone_change
    assert response["measurementStatus"] == "measured"


def test_unreachable_clone_diagnostic_keeps_reference_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    def measure(session: str, *_: Any, **__: Any) -> tuple:
        if session == "impl":
            return False, {"_hover": {"status": "unmeasurable", "reason": "covered"}}, {}
        return False, {"opacity": "1", "_hover": {"status": "measured"}}, {"opacity": "1"}

    monkeypatch.setenv("UI_CLONE_HOVER_REPLAY", "1")
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measure)
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", None)
    assert entry["outcome"] == "skip"
    assert entry["responseDiagnostic"]["implementation"]["measurementStatus"] == "unmeasurable"


def test_offline_node_neighborhood_includes_pseudo_sibling_and_bounded_children() -> None:
    if not shutil.which("node"):
        pytest.skip("Node required for offline DOM fixture")
    fixture = r"""
      const make=()=>({children:[],parentElement:null,previousElementSibling:null,nextElementSibling:null});
      const el=make(),input=el,parent=make(),sibling=make();
      el.parentElement=parent;el.nextElementSibling=sibling;
      el.children=Array.from({length:80},make);
      const getComputedStyle=(node,pseudo)=>({opacity:node===sibling?'0.4':'1',
        content:pseudo==='::before'?'""':'none',transform:'none'});
    """
    script = "(()=>{" + fixture + qa_hover._hover_response_scope_js() + (
        "console.log(JSON.stringify({samples:responseSamples,truncated:responseTruncated}));})()"
    )
    result = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True, timeout=5)
    value = json.loads(result.stdout)
    keys = {row["key"] for row in value["samples"]}
    assert {"subject", "subject::before", "input-parent", "subject-next", "descendant-0-0"} <= keys
    assert "subject::after" not in keys
    assert len(value["samples"]) <= 48
    assert value["truncated"] is True


@pytest.mark.parametrize("reference", [{"centered": [0, 0]}, {"ownerCentered": [0, 0]}, {"scrollY": 80}])
def test_diagnostic_preparation_refuses_any_required_scroll(reference: dict[str, Any]) -> None:
    if not shutil.which("node"):
        pytest.skip("Node required for offline DOM fixture")
    script = "globalThis.scrollY=0;" + "(async()=>{console.log(JSON.stringify(await " + qa_hover._hover_prepare_js(
        ".card", {"scrollY": 0, "_diagnosticNoScroll": True, **reference}
    ) + "));})()"
    result = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True, timeout=5)
    assert json.loads(result.stdout) == {"status": "unmeasurable", "reason": "diagnostic replay would require scrolling"}


def test_offline_node_snapshots_capture_short_pseudo_and_sibling_events() -> None:
    if not shutil.which("node"):
        pytest.skip("Node required for offline DOM fixture")
    fixture = r"""
      globalThis.window={};globalThis.scrollY=0;globalThis.innerWidth=500;globalThis.innerHeight=500;
      globalThis.requestAnimationFrame=cb=>cb();globalThis.setTimeout=cb=>cb();
      globalThis.CSSTransition=class {};
      let hovered=false,handler;
      const make=()=>({children:[],parentElement:null,previousElementSibling:null,nextElementSibling:null,
        getBoundingClientRect:()=>({x:0,y:0,width:100,height:40}),contains:()=>false,
        getAnimations:()=>[],matches:()=>hovered});
      const el=make(),sibling=make();el.nextElementSibling=sibling;
      globalThis.document={querySelector:()=>el,elementFromPoint:()=>el,
        addEventListener:(_event,cb)=>{handler=cb},removeEventListener:()=>{}};
      globalThis.getComputedStyle=(node,pseudo)=>({opacity:node===sibling&&hovered?'0':'1',
        content:pseudo==='::before'?'""':'none',transitionProperty:'none',transitionDuration:'0s',
        getPropertyValue:()=>'',pointerEvents:'auto',transform:'none'});
    """
    script = "(async()=>{" + fixture + "await " + qa_hover._hover_style_js(".card") + ";" + (
        "handler({target:sibling,pseudoElement:'',propertyName:'opacity'});"
    ) + "await " + qa_hover._hover_style_js(".card", timing_phase="enter") + ";" + (
        "const item=make();el.children.unshift(item);"
        "handler({target:item,pseudoElement:'',propertyName:'color'});"
        "hovered=true;handler({target:el,pseudoElement:'::before',propertyName:'opacity'});"
        "handler({target:sibling,pseudoElement:'',propertyName:'opacity'});"
        "const result=JSON.parse(await "
    ) + qa_hover._hover_style_js(".card", timing_phase="exit") + (
        ");const repeated=JSON.parse(await " + qa_hover._hover_style_js(".card") +
        ");result.repeatedEvents=repeated._response.events;console.log(JSON.stringify(result));})()"
    )
    result = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True, timeout=5)
    value = json.loads(result.stdout)
    assert value["_probe"]["hover"] is True
    assert value["_response"]["events"] == [
        {"stage": "baseline", "key": "subject-next", "pseudo": "", "property": "opacity"},
        {"stage": "enter", "key": "descendant-0-0", "pseudo": "", "property": "color"},
        {"stage": "enter", "key": "subject", "pseudo": "::before", "property": "opacity"},
        {"stage": "enter", "key": "subject-next", "pseudo": "", "property": "opacity"},
    ]
    assert value["repeatedEvents"] == []
    assert next(row for row in value["_response"]["samples"] if row["key"] == "subject-next")["values"]["opacity"] == "0"


def test_transition_events_without_native_hover_are_an_unstable_control() -> None:
    value = receipt()
    event = {"stage": "baseline", "key": "subject-next", "pseudo": "", "property": "opacity"}
    value["reset"]["_response"]["events"] = [event]
    result = qa_hover._hover_response_diagnostic(value)
    assert result["status"] == "unstable-neighborhood"
    assert result["noInputTransitionEvents"] == [event]
    assert result["transitionEvents"] == []


@pytest.mark.parametrize("enable", [True, False])
def test_inert_hover_preserves_skip_and_default_input_count(monkeypatch: pytest.MonkeyPatch, enable: bool) -> None:
    calls = []

    def measure(session: str, *_: Any, **__: Any) -> tuple:
        calls.append(session)
        if session == "impl":
            raise OSError("browser failure")
        return False, {"opacity": "1", "_hover": {"status": "measured"}}, {"opacity": "1"}

    monkeypatch.setenv("UI_CLONE_HOVER_REPLAY", "1" if enable else "0")
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measure)
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", None)
    assert entry["outcome"] == "skip"
    assert entry["responseDiagnostic"]["classification"] == "inconclusive"
    assert calls == (["ref", "impl"] if enable else ["ref"])


@pytest.mark.parametrize("uncertain", [{"truncated": True}, {"status": "unstable-neighborhood"}, {"status": "not-measured"}])
def test_clone_only_requires_stable_complete_local_evidence(uncertain: dict[str, Any]) -> None:
    ref = {"status": "no-observed-response"}
    impl = {"status": "observed-response", "measurementStatus": "measured", "subjectEndpointChanged": True}
    assert qa_hover._response_classification(ref, impl) == "clone-only-observed-response"
    assert qa_hover._response_classification({**ref, **uncertain}, impl) == "inconclusive"
    assert qa_hover._response_classification(ref, {**impl, **uncertain}) == "inconclusive"


def test_replay_cannot_overwrite_canonical_qa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import qa

    folder = tmp_path / "demo"
    folder.mkdir()
    canonical = folder / "fast-qa.json"
    canonical.write_text("preserved")
    monkeypatch.setenv("UI_CLONE_HOVER_REPLAY", "1")
    monkeypatch.setattr(qa, "_run_agent_browser", lambda *args, **kwargs: "")
    monkeypatch.setattr(qa, "run_health", lambda *args, **kwargs: {"checks": [{"name": "reachable", "pass": False}], "pass": False})
    rc = qa.run_qa("https://ref.test/", "http://impl.test/", "demo", "replay",
                    ref_root=tmp_path, widths_override=None, slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
                    ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD, jobs=1)
    assert rc == 1 and canonical.read_text() == "preserved"
    scope = json.loads((folder / "fast-qa-iteration.json").read_text())["scope"]
    assert scope["hoverReplay"] and scope["diagnosticOnly"] and not scope["acceptanceEligible"]
