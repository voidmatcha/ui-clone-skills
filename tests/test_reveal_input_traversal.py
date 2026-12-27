"""Real-input reveal evidence is bounded, state aligned and separate from pixels."""
from __future__ import annotations

import hashlib
import json
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.fast import qa_reveal, qa_reveal_traversal
from ui_clone.fast import scroll_input as si


def observer() -> dict[str, Any]:
    expression = "(() => ({travel: window.actualTravel}))()"
    return {"expression": expression, "sha256": hashlib.sha256(expression.encode()).hexdigest(),
            "provenance": "test measured getter", "readOnly": True}


def plan_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    (tmp_path / "action.sh").write_text("true\n")
    (tmp_path / "dependency.py").write_text("# explicit dependency\n")
    spec = tmp_path / "transition-spec.json"
    spec.write_text(json.dumps({"transitions": [{
        "id": "roundtrip", "trigger": "scroll-input", "observed": True, "affectedArea": "viewport",
        "actionScript": "action.sh", "dependencies": ["dependency.py"],
        "durationSeconds": 2, "timeoutSeconds": 1,
        "inputs": [{"type": "wheel", "deltaY": 100}, {"type": "wheel", "deltaY": -100}],
        "requiredCheckpoints": [{"id": "end", "afterInput": 1, "direction": "forward"},
                                {"id": "start", "afterInput": 2, "direction": "reverse"}],
    }]}))
    plan = si.resolve(spec, "roundtrip", 1440, 900)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    config = {"schemaVersion": 1, "ref": observer(), "impl": observer(), "traversal": {
        "planPath": "plan.json", "planSha256": si.digest(path), "samplePeriodMs": 16,
        "maxSampleGapMs": 250, "maxSamples": 1000, "maxBytes": 1024 * 1024,
    }}
    return config, plan


def capture(stamp: float, travel: float = 0) -> dict[str, Any]:
    return {"coordinateSpace": "document-css-px", "viewportWidth": 1440, "viewportHeight": 900,
            "scrollX": 0, "scrollY": 0, "hidden": False, "timeOrigin": 1000,
            "sampledAt": stamp, "observedState": {"travel": travel}}


def node(opacity: float = 0, visible: bool = False) -> dict[str, Any]:
    return {"opacity": opacity, "transform": "none", "filter": "none", "displayed": True,
            "rect": {"x": 0, "y": 10 if visible else 1000, "w": 100, "h": 20}, "inViewport": visible, "exposureKnown": True,
            "inputPhaseRange": [2, 2] if visible else ([1, 1] if opacity else [0, 0]),
            "checkpointIds": ["exposed"] if visible else (["released"] if opacity else [])}


def measurements(plan: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    frames = [{"before": capture(stamp, travel), "captureState": capture(stamp, travel),
               "nodes": {"0": node(0 if i == 0 else 1, i >= 2)}}
              for i, (stamp, travel) in enumerate([(100, 0), (250, 1), (350, 1), (550, 0), (650, 0), (800, 0)])]
    action = {"startedMonotonicSeconds": 10.02, "finishedMonotonicSeconds": 10.68}
    raw = {"session": "test", "inputs": [
        {**event, "startedMonotonicSeconds": 10.05 + i * .35,
         "finishedMonotonicSeconds": 10.1 + i * .35, "exitCode": 0}
        for i, event in enumerate(plan["contract"]["inputs"])],
        "checkpoints": [{**c, "state": {"travel": 1 if i == 0 else 0}, "matched": True,
                         "hidden": False, "viewport": plan["viewport"],
                         "observedMonotonicSeconds": 10.2 + i * .35}
                        for i, c in enumerate(plan["contract"]["requiredCheckpoints"])]}
    return {"token": "test", "complete": True, "frames": frames}, action, raw


def validate(value: dict[str, Any], traversal: dict[str, Any], action: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    return qa_reveal_traversal._validate_traversal_samples(value, ["0"], traversal, capture(100), action, raw,
                                         (10, 10.01), (10.7, 10.71), "test")


def test_plan_resolves_only_from_sidecar_directory_and_hashes_dependencies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _ = plan_config(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    with pytest.raises(ValueError, match="configuration directory"):
        qa_reveal_traversal._reveal_traversal(config, None)
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    assert traversal and traversal["planPath"] == str(tmp_path / "plan.json")
    assert traversal["configurationSha256"] == hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    (tmp_path / "dependency.py").write_text("# changed\n")
    with pytest.raises(ValueError, match="changed"):
        qa_reveal_traversal._reveal_traversal(config, tmp_path)


@pytest.mark.parametrize("change", [
    {"samplePeriodMs": True}, {"samplePeriodMs": float("inf")}, {"samplePeriodMs": 0},
    {"samplePeriodMs": 1001}, {"maxSampleGapMs": 15}, {"maxSampleGapMs": 5001},
    {"maxSamples": True}, {"maxSamples": 1}, {"maxSamples": 10001},
    {"maxBytes": 100}, {"maxBytes": 64 * 1024 * 1024 + 1},
    {"planSha256": "0" * 64}, {"planPath": ""},
])
def test_declared_bounds_fail_closed(change: dict[str, Any], tmp_path: Path) -> None:
    config, _ = plan_config(tmp_path)
    config["traversal"].update(change)
    with pytest.raises(ValueError):
        qa_reveal_traversal._reveal_traversal(config, tmp_path)


def test_verified_frames_are_inside_actual_input_checkpoint_windows(tmp_path: Path) -> None:
    config, plan = plan_config(tmp_path)
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    assert traversal
    value, action, raw = measurements(plan)
    si.validate_action(plan, raw, "test", **{ "started": 10.02, "ended": 10.68})
    result = validate(value, traversal, action, raw)
    assert result["checkpoints"][0]["sampleIndices"] == [1, 2]
    assert result["samples"]["0"][1]["inViewport"] is False
    assert result["samples"]["0"][2]["inViewport"] is True


@pytest.mark.parametrize("defect", ["hidden", "origin", "viewport", "gap", "state_schema", "numeric", "missing_node", "style",
                                    "baseline", "checkpoint_state", "checkpoint_time", "wrong_token", "truncated", "overflow", "clock"])
def test_invalid_temporal_or_identity_evidence_is_incomplete(defect: str, tmp_path: Path) -> None:
    config, plan = plan_config(tmp_path)
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    assert traversal
    value, action, raw = measurements(plan)
    if defect in ("hidden", "origin", "viewport", "gap", "state_schema", "numeric"):
        key, bad = {"hidden": ("hidden", True), "origin": ("timeOrigin", 999),
                    "viewport": ("viewportWidth", 1441), "gap": ("sampledAt", 1000),
                    "state_schema": ("observedState", {"other": 1}), "numeric": ("scrollX", float("nan"))}[defect]
        for name in ("before", "captureState"):
            value["frames"][2][name][key] = bad
    elif defect == "missing_node":
        value["frames"][2]["nodes"] = {}
    elif defect == "style":
        value["frames"][2]["nodes"]["0"]["opacity"] = float("inf")
    elif defect == "baseline":
        for name in ("before", "captureState"):
            value["frames"][0][name]["observedState"] = {"travel": 2}
    elif defect == "checkpoint_state":
        raw["checkpoints"][0]["state"] = {"travel": 1.00001}
    elif defect == "checkpoint_time":
        raw["inputs"][0]["finishedMonotonicSeconds"] = 10.39
    elif defect == "wrong_token":
        value["token"] = "other"
    elif defect == "truncated":
        value["complete"] = False
    elif defect == "overflow":
        traversal["maxBytes"] = 1024
    elif defect == "clock":
        value["frames"][-1]["before"]["sampledAt"] = 799
        value["frames"][-1]["captureState"]["sampledAt"] = 799
        action["finishedMonotonicSeconds"] = 10.8
    with pytest.raises(ValueError):
        validate(value, traversal, action, raw)


@pytest.mark.parametrize("sequence,status,reason", [
    ([node(0), node(1), node(1, True)], "pass", "style release"),
    ([node(0), node(1)], "missing", "later viewport"),
    ([node(1, True), node(1, True)], "missing", "hidden-to-released"),
    ([{**node(1), "transform": "matrix(1,0,0,1,10,0)"}] * 2, "missing", "hidden-to-released"),
])
def test_offscreen_release_and_later_exposure_are_separate(sequence: list[dict[str, Any]], status: str, reason: str) -> None:
    actual, detail, observations = qa_reveal_traversal._traversal_reveal_verdict(sequence, deepcopy(sequence))
    assert actual == status and reason in detail
    if status == "pass":
        assert observations["ref"]["initiallyHidden"] is True
        assert observations["ref"]["styleReleaseIndex"] == 1
        assert observations["ref"]["viewportExposureIndex"] == 2
        assert observations["ref"]["releasedOffscreen"] is True


@pytest.mark.parametrize("impl", [[node(1, True)] * 3, [node(0)] * 3, [node(0), node(1), node(1)]])
def test_clone_static_never_released_or_never_exposed_fails(impl: list[dict[str, Any]]) -> None:
    assert qa_reveal_traversal._traversal_reveal_verdict([node(0), node(1), node(1, True)], impl)[0] == "fail"


def run_sampler(tmp_path: Path, mutation: str = "", bounds: dict[str, Any] | None = None) -> dict[str, Any]:
    config, _ = plan_config(tmp_path)
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    assert traversal
    traversal.update(bounds or {})
    start = qa_reveal_traversal._traversal_start_js(observer(), "data-ui-clone-reveal-probe", ["0"], traversal, "test")
    stop = qa_reveal_traversal._traversal_stop_js("test")
    setup = """
let stamp=100,tick;const performance={now:()=>stamp,timeOrigin:1000};
const window={actualTravel:0},innerWidth=1440,innerHeight=900,scrollX=0,scrollY=0;
let opacity='0',y=1000,styleOverrides={};
const el={isConnected:true,parentElement:null,getAttribute:()=> '0',
 getBoundingClientRect:()=>({x:0,y,left:0,right:100,top:y,bottom:y+20,width:100,height:20})};
let elements=[el];const document={hidden:false,querySelectorAll:()=>elements};
const getComputedStyle=()=>({opacity,transform:'none',filter:'none',display:'block',visibility:'visible',overflowX:'visible',overflowY:'visible',...styleOverrides});
const setInterval=(f)=>{tick=f;return 1},clearInterval=()=>{},setTimeout=()=>2,clearTimeout=()=>{};
"""
    script = setup + "const started=" + start + ";stamp=130;opacity='1';window.actualTravel=1;" + mutation + ";tick();stamp=160;y=10;console.log(" + stop + ");"
    result = json.loads(subprocess.check_output(["node", "-e", script], text=True, timeout=10))
    assert isinstance(result, dict)
    return result


def test_browser_sampler_measures_live_opacity_rect_and_observer_together(tmp_path: Path) -> None:
    result = run_sampler(tmp_path)
    assert result["complete"] is True
    assert result["frames"][0]["nodes"]["0"]["opacity"] == 0
    assert result["frames"][1]["nodes"]["0"]["opacity"] == 1
    assert result["frames"][1]["captureState"]["observedState"] == {"travel": 1}
    assert result["frames"][1]["nodes"]["0"]["inViewport"] is False
    assert result["frames"][2]["nodes"]["0"]["inViewport"] is True


@pytest.mark.parametrize("mutation", ["elements=[]", "elements=[el,el]", "elements=[{...el}]", "el.isConnected=false"])
def test_browser_sampler_rejects_missing_duplicated_or_replaced_nodes(mutation: str, tmp_path: Path) -> None:
    result = run_sampler(tmp_path, mutation)
    assert result["complete"] is False and result["error"]


@pytest.mark.parametrize("bound", [{"maxSamples": 2}, {"maxBytes": 1024}])
def test_browser_sampler_fails_instead_of_truncating(bound: dict[str, Any], tmp_path: Path) -> None:
    result = run_sampler(tmp_path, bounds=bound)
    assert result["complete"] is False and "budget" in result["error"]


def test_one_measured_reveal_does_not_hide_static_or_parallax_candidates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _ = plan_config(tmp_path)
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    qa = MagicMock()
    qa._unwrap_eval_json.side_effect = lambda value: value
    qa._eval_text.return_value = {"before": capture(200), "captureState": capture(200)}
    qa._doc_height.return_value = 900
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    candidates = [{"idx": i, "text": str(i), "signature": f"p{i}", "parallaxOnly": i == 2} for i in range(3)]

    def inventory(*args: Any, **kwargs: Any) -> tuple[list[dict[str, Any]], int, bool]:
        kwargs["receipt"].update(capture(100), inventoryComplete=True, candidateCount=3)
        return candidates, 100, True

    monkeypatch.setattr(qa_reveal, "_candidate_inventory", inventory)
    monkeypatch.setattr(qa_reveal, "match_reveal_by_text", lambda *args, **kw: {0: 0, 1: 1, 2: 2})
    samples = {"0": [node(0), node(1), node(1, True)], "1": [node(1, True)] * 3, "2": [node(1, True)] * 3}
    monkeypatch.setattr(qa_reveal, "_sample_reveal_traversal", lambda *args: (samples, samples))
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    result = qa_reveal._reveal_trigger_pass("ref", "impl", None, qa, state_observers=qa_reveal_traversal._reveal_observers(config),
                                     traversal=traversal, traversal_directory=tmp_path)
    assert result["checked"] == 1
    assert [row["status"] for row in result["outcomes"]] == ["pass", "missing", "routed"]
    assert len(result["unresolved"]) == 2
    assert result["diagnostics"]["requestedScrollOffsets"] == []


def phased_sequence(release_phase: int) -> list[dict[str, Any]]:
    return [{**node(0 if phase < release_phase else 1, phase >= release_phase),
             "inputPhaseRange": [phase, phase], "checkpointIds": ["endpoint"] if phase == 3 else []}
            for phase in range(4)]


def test_same_endpoint_does_not_pass_a_late_wrong_input_reveal() -> None:
    ref, impl = phased_sequence(1), phased_sequence(3)
    status, reason, observations = qa_reveal_traversal._traversal_reveal_verdict(ref, impl)
    assert observations["ref"]["checkpoints"] == observations["impl"]["checkpoints"]
    assert status == "fail" and "different verified real-input phase" in reason
    assert qa_reveal_traversal._traversal_group_verdict([ref, deepcopy(ref)], [impl, deepcopy(impl)])[0] == "fail"


def test_overlapping_phase_intervals_or_missed_inputs_are_not_aligned() -> None:
    ref, impl = phased_sequence(1), phased_sequence(1)
    impl[0]["inputPhaseRange"] = [1, 1]
    assert qa_reveal_traversal._traversal_reveal_verdict(ref, impl)[0] == "missing"
    impl[0]["inputPhaseRange"] = [0, 0]
    impl[1]["inputPhaseRange"] = [3, 3]
    assert qa_reveal_traversal._traversal_reveal_verdict(ref, impl)[0] == "missing"


def test_checkpoint_style_and_exposure_are_compared_at_exact_measured_phase() -> None:
    ref, impl = phased_sequence(1), phased_sequence(1)
    for sequence in (ref, impl):
        sequence[2]["checkpointIds"] = ["middle"]
    impl[2]["inViewport"] = False
    assert qa_reveal_traversal._traversal_reveal_verdict(ref, impl)[0] == "fail"


@pytest.mark.parametrize("clipping", ["clipPath:'inset(100%)'", "maskImage:'url(mask.svg)'", "clip:'rect(0px,0px,0px,0px)'"])
def test_browser_unknown_css_clipping_cannot_prove_exposure(clipping: str, tmp_path: Path) -> None:
    result = run_sampler(tmp_path, "styleOverrides={" + clipping + "}")
    assert result["complete"] is True
    assert result["frames"][2]["nodes"]["0"]["exposureKnown"] is False
    sequence = [node(0), {**node(1, True), "exposureKnown": False}]
    assert qa_reveal_traversal._traversal_reveal_verdict(sequence, deepcopy(sequence))[0] == "missing"


def test_shared_action_requires_no_recording_epoch_and_preserves_input_validation(tmp_path: Path) -> None:
    _, plan = plan_config(tmp_path)
    script = tmp_path / "action.sh"
    script.write_text("""python - "$1" "$2" <<'ACTION'
import json,sys,time
inputs=[];checks=[]
for index,delta in enumerate((100,-100)):
    start=time.monotonic();finish=time.monotonic()
    inputs.append(dict(type='wheel',deltaY=delta,startedMonotonicSeconds=start,
      finishedMonotonicSeconds=finish,exitCode=0))
    checks.append(dict(id='end' if index==0 else 'start',afterInput=index+1,
      direction='forward' if index==0 else 'reverse',observedMonotonicSeconds=time.monotonic(),
      matched=True,hidden=False,viewport=dict(width=1440,height=900),state=dict(travel=1-index)))
open(sys.argv[2],'w').write(json.dumps(dict(session=sys.argv[1],inputs=inputs,checkpoints=checks)))
ACTION
""")
    plan = si.resolve(Path(plan["spec"]), plan["id"], **plan["viewport"])
    directory = tmp_path / "action"
    receipt: dict[str, Any] = {}
    raw = si.execute_action(plan, "session", directory, receipt=receipt, max_state_bytes=8192)
    assert receipt["status"] == "pass" and len(raw["inputs"]) == 2
    assert receipt["stateSha256"] == si.digest(directory / "scroll-input-state.json")
    assert "recordEpoch" not in receipt and "recordingWindowEndedMonotonicSeconds" not in receipt
    assert not (directory / "record-epoch.receipt.json").exists()


def test_shared_action_output_budget_fails_closed(tmp_path: Path) -> None:
    _, plan = plan_config(tmp_path)
    (tmp_path / "action.sh").write_text("python -c 'print(chr(120)*4096)'\n")
    plan = si.resolve(Path(plan["spec"]), plan["id"], **plan["viewport"])
    with pytest.raises(ValueError, match="output exceeds"):
        si.execute_action(plan, "session", tmp_path / "action", receipt={}, max_state_bytes=1024)


def checkpoint_observer() -> dict[str, Any]:
    expression = "(() => ({open: window.actualOpen}))()"
    return {"expression": expression, "sha256": hashlib.sha256(expression.encode()).hexdigest(),
            "provenance": "fixture actual lifecycle flag", "readOnly": True}


def phase_measurements(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    config, plan = plan_config(tmp_path)
    config["traversal"]["checkpointObservers"] = {side: checkpoint_observer() for side in ("ref", "impl")}
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    assert traversal
    value, action, raw = measurements(plan)
    for frame in value["frames"]:
        for field in ("before", "captureState"):
            frame[field]["observedPhase"] = {"open": frame[field]["observedState"]["travel"] == 1}
    for index, checkpoint in enumerate(raw["checkpoints"]):
        checkpoint["phase"] = {"open": index == 0}
    return traversal, value, action, raw


def test_different_eased_values_can_share_exact_observed_lifecycle_phase(tmp_path: Path) -> None:
    traversal, value, action, raw = phase_measurements(tmp_path)
    # This checkpoint has stable exposure throughout its measured phase window.
    # The separate unstable-exposure regression must continue to reject changes.
    value["frames"][1]["nodes"]["0"].update(inViewport=True, rect={"x": 0, "y": 10, "w": 100, "h": 20})
    ref = deepcopy(validate(value, traversal, action, raw))
    # Different actual eased floats in both the canonical samples and later action
    # readback; initial full numeric geometry state remains exactly unchanged.
    for index, frame in enumerate(value["frames"][1:], 1):
        for field in ("before", "captureState"):
            frame[field]["observedState"]["travel"] += index * .000000000001
    for checkpoint in raw["checkpoints"]:
        checkpoint["state"]["travel"] += .000000000123
    impl = validate(value, traversal, action, raw)
    assert [c["observedPhase"] for c in ref["checkpoints"]] == [c["observedPhase"] for c in impl["checkpoints"]]
    assert ref["checkpoints"][0]["observedState"] != impl["checkpoints"][0]["observedState"]
    assert impl["frames"][1]["captureState"]["observedState"] != ref["samples"]["0"][1]["observedState"]
    assert qa_reveal_traversal._traversal_reveal_verdict(ref["samples"]["0"], impl["samples"]["0"])[0] == "pass"
    legacy = {key: item for key, item in traversal.items() if key != "checkpointObservers"}
    with pytest.raises(ValueError, match="no canonical same-state frame"):
        validate(value, legacy, action, raw)


@pytest.mark.parametrize("defect", ["missing", "numeric", "wrong", "schema", "within_frame", "constant", "same_endpoints", "raw_invalid", "initial_geometry"])
def test_checkpoint_phase_cannot_replace_missing_or_incompatible_evidence(defect: str, tmp_path: Path) -> None:
    traversal, value, action, raw = phase_measurements(tmp_path)
    if defect == "missing":
        del raw["checkpoints"][0]["phase"]
    elif defect == "numeric":
        raw["checkpoints"][0]["phase"] = {"open": 1}
    elif defect == "wrong":
        raw["checkpoints"][0]["phase"] = {"open": False}
    elif defect == "schema":
        raw["checkpoints"][0]["phase"] = {"other": True}
    elif defect == "within_frame":
        value["frames"][1]["before"]["observedPhase"] = {"open": False}
    elif defect == "constant":
        for frame in value["frames"]:
            for field in ("before", "captureState"):
                frame[field]["observedPhase"] = {"open": True}
        for checkpoint in raw["checkpoints"]:
            checkpoint["phase"] = {"open": True}
    elif defect == "same_endpoints":
        for frame in value["frames"][3:]:
            for field in ("before", "captureState"):
                frame[field]["observedPhase"] = {"open": True}
        raw["checkpoints"][1]["phase"] = {"open": True}
    elif defect == "raw_invalid":
        raw["checkpoints"][0]["state"] = {"travel": float("nan")}
    elif defect == "initial_geometry":
        for field in ("before", "captureState"):
            value["frames"][0][field]["observedState"] = {"travel": .000000000001}
    with pytest.raises(ValueError):
        validate(value, traversal, action, raw)


@pytest.mark.parametrize("change", [{"sha256": "0" * 64}, {"readOnly": False}, {"provenance": ""}])
def test_checkpoint_observers_require_hash_and_provenance(change: dict[str, Any], tmp_path: Path) -> None:
    config, _ = plan_config(tmp_path)
    config["traversal"]["checkpointObservers"] = {side: checkpoint_observer() for side in ("ref", "impl")}
    config["traversal"]["checkpointObservers"]["impl"].update(change)
    with pytest.raises(ValueError):
        qa_reveal_traversal._reveal_traversal(config, tmp_path)


def test_bool_phase_producer_reads_actual_flags_in_same_frame(tmp_path: Path) -> None:
    config, _ = plan_config(tmp_path)
    traversal = qa_reveal_traversal._reveal_traversal(config, tmp_path)
    assert traversal
    script = qa_reveal_traversal._traversal_start_js(observer(), "probe", ["0"], traversal, "test",
                                    checkpoint_observer=checkpoint_observer())
    setup = """
let stamp=100,tick; const performance={now:()=>stamp,timeOrigin:1000};
const window={actualTravel:0,actualOpen:false},innerWidth=1440,innerHeight=900,scrollX=0,scrollY=0;
const el={isConnected:true,parentElement:null,getAttribute:()=> '0',getBoundingClientRect:()=>({x:0,y:0,left:0,right:100,top:0,bottom:20,width:100,height:20})};
const document={hidden:false,querySelectorAll:()=>[el]};
const getComputedStyle=()=>({opacity:'0',transform:'none',filter:'none',display:'block',visibility:'visible',overflowX:'visible',overflowY:'visible'});
const setInterval=(f)=>{tick=f;return 1},clearInterval=()=>{},setTimeout=()=>2,clearTimeout=()=>{};
"""
    code = setup + "const installed=" + script + ";stamp=130;window.actualTravel=.99999991;window.actualOpen=true;tick();stamp=160;console.log(" + qa_reveal_traversal._traversal_stop_js("test") + ");"
    result = json.loads(subprocess.check_output(["node", "-e", code], text=True, timeout=10))
    assert result["frames"][0]["captureState"]["observedPhase"] == {"open": False}
    frame = result["frames"][1]
    assert frame["before"]["observedPhase"] == frame["captureState"]["observedPhase"] == {"open": True}
    assert frame["captureState"]["observedState"] == {"travel": .99999991}

@pytest.mark.parametrize("failure", [PermissionError, ProcessLookupError])
@pytest.mark.parametrize("trigger", ["output", "deadline"])
def test_action_exit_race_preserves_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[OSError], trigger: str,
) -> None:
    _, plan = plan_config(tmp_path)
    child = MagicMock(pid=121)
    child.poll.return_value = 0
    child.wait.side_effect = [subprocess.TimeoutExpired("action", 1), 0] if trigger == "deadline" else [0]

    def spawn(*args: Any, **kwargs: Any) -> MagicMock:
        if trigger == "output":
            kwargs["stdout"].write(b"x" * 4096)
            kwargs["stdout"].flush()
        return child

    stop = MagicMock(side_effect=failure())
    monkeypatch.setattr(si.subprocess, "Popen", spawn)
    monkeypatch.setattr(si.os, "killpg", stop)
    receipt: dict[str, Any] = {}
    with pytest.raises(ValueError, match="output exceeds" if trigger == "output" else "exceeded deadline"):
        si.execute_action(plan, "session", tmp_path / "action", receipt=receipt,
                          max_state_bytes=1024 if trigger == "output" else None)
    stop.assert_called_once_with(child.pid, si.signal.SIGKILL)
    child.wait.assert_called_with(timeout=5)
    assert "status" not in receipt


def test_action_cleanup_denial_for_running_process_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, plan = plan_config(tmp_path)
    child = MagicMock(pid=123)
    child.poll.return_value = None
    child.wait.side_effect = subprocess.TimeoutExpired("action", 1)
    monkeypatch.setattr(si.subprocess, "Popen", MagicMock(return_value=child))
    monkeypatch.setattr(si.os, "killpg", MagicMock(side_effect=PermissionError("still alive")))
    with pytest.raises(PermissionError, match="still alive"):
        si.execute_action(plan, "session", tmp_path / "action", receipt={})
