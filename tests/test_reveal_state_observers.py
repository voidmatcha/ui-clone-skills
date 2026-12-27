"""Observer receipts enable correspondence, never manufacture reveal coverage."""

import hashlib
import json
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.fast import qa_motion as qm
from ui_clone.fast import qa_reveal, qa_reveal_traversal


def observer_config() -> dict[str, Any]:
    expression = "(() => ({travel: window.actualTravel}))()"
    observer = {"expression": expression, "sha256": hashlib.sha256(expression.encode()).hexdigest(),
                "readOnly": True, "provenance": "fixture: source getter actualTravel"}
    return {"schemaVersion": 1, "ref": deepcopy(observer), "impl": deepcopy(observer)}


def capture(stamp: int = 100, travel: float = 0) -> dict[str, Any]:
    return {"coordinateSpace": "document-css-px", "viewportWidth": 1440, "viewportHeight": 900,
            "scrollX": 0, "scrollY": 0, "hidden": False, "timeOrigin": 1000,
            "sampledAt": stamp, "observedState": {"travel": travel}}


def envelope(rows: Any, stamp: int = 100, travel: float = 0) -> dict[str, Any]:
    return {"candidates": rows, "before": capture(stamp, travel), "captureState": capture(stamp, travel)}


def rows(base: int = 0) -> list[dict[str, Any]]:
    return [{"idx": base + i, "text": "repeated", "tag": "p", "sectionKey": "section",
             "x": i * 20, "y": 1000, "w": 10, "h": 10, "opacity": 0, "transform": "none"}
            for i in range(2)]


@pytest.mark.parametrize("change", [
    {"sha256": "0" * 64}, {"readOnly": False}, {"readOnly": 1}, {"provenance": ""},
    {"expression": ""}, {"expression": "x" * 65537},
])
def test_observer_requires_bound_code_and_explicit_provenance(change: dict[str, Any]) -> None:
    config = observer_config()
    config["impl"].update(change)
    with pytest.raises(ValueError):
        qa_reveal_traversal._reveal_observers(config)


@pytest.mark.parametrize("config", [{"_loadError": "invalid JSON"}, {}, [], "bad", {"schemaVersion": 1},
                                    {"schemaVersion": True}])
def test_declared_invalid_config_is_unmeasurable(config: Any, tmp_path: Path) -> None:
    qa = MagicMock()
    result = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa, reveal_state_observers=config)
    assert result["status"] == "unmeasurable"
    assert result["pass"] is False
    assert Path(result["evidencePath"]).is_file()
    qa._scroll_to.assert_not_called()


def test_state_and_candidates_are_measured_in_one_javascript_evaluation() -> None:
    observer = observer_config()["ref"]
    code = qa_reveal_traversal._state_capture_js(observer, "(() => JSON.stringify([{idx: 7}]))()")
    setup = "const window={actualTravel: 42}, innerWidth=1440, innerHeight=900, scrollX=0, scrollY=0; const document={hidden:false};"
    raw = subprocess.check_output(["node", "-e", setup + "console.log(" + code + ")"], text=True, timeout=10)
    value = json.loads(raw)
    assert value["candidates"] == [{"idx": 7}]
    assert qa_reveal_traversal._validated_state_capture(value)["observedState"] == {"travel": 42}


def test_same_eval_detects_state_drift_during_inventory() -> None:
    observer = observer_config()["ref"]
    code = qa_reveal_traversal._state_capture_js(observer, "(() => {window.actualTravel++; return '[]';})()")
    setup = "const window={actualTravel: 42}, innerWidth=1440, innerHeight=900, scrollX=0, scrollY=0; const document={hidden:false};"
    value = json.loads(subprocess.check_output(["node", "-e", setup + "console.log(" + code + ")"], text=True, timeout=10))
    with pytest.raises(ValueError, match="changed during"):
        qa_reveal_traversal._validated_state_capture(value)


@pytest.mark.parametrize("field,value", [
    ("hidden", True), ("viewportWidth", 0), ("scrollY", float("nan")),
    ("observedState", {}), ("observedState", {"travel": True}),
    ("observedState", {"travel": float("inf")}), ("observedState", {"travel": "0"}),
])
def test_invalid_state_measurements_fail_closed(field: str, value: Any) -> None:
    payload = envelope(rows())
    payload["before"][field] = payload["captureState"][field] = value
    with pytest.raises(ValueError):
        qa_reveal_traversal._validated_state_capture(payload)


@pytest.mark.parametrize("value", [None, "viewport-css-px"])
def test_missing_or_wrong_coordinate_space_is_explicit_measurement_failure(value: Any) -> None:
    payload = envelope(rows())
    for key in ("before", "captureState"):
        if value is None:
            del payload[key]["coordinateSpace"]
        else:
            payload[key]["coordinateSpace"] = value
    with pytest.raises(ValueError, match="coordinate system"):
        qa_reveal_traversal._validated_state_capture(payload)


def test_retry_keeps_only_final_complete_inventory_receipt() -> None:
    qa = MagicMock()
    qa._unwrap_eval_json.side_effect = lambda value: value
    qa._eval_text.side_effect = [envelope(rows(), 10, 5), True, envelope(rows()[:1], 20, 7)]
    receipt: dict[str, Any] = {}
    candidates, limit, complete = qa_reveal_traversal._candidate_inventory(
        "ref", qa, lambda _: "(() => '[]')()", "cleanup", 2,
        observer=observer_config()["ref"], receipt=receipt,
    )
    assert (len(candidates or []), limit, complete) == (1, 4, True)
    assert receipt["sampledAt"] == 20
    assert receipt["observedState"] == {"travel": 7}
    assert receipt["candidateCount"] == 1 and receipt["inventoryComplete"] is True


def test_saturated_inventory_never_gets_complete_receipt() -> None:
    qa = MagicMock()
    qa._unwrap_eval_json.side_effect = lambda value: value
    payloads: list[Any] = []
    for attempt in range(4):
        if attempt:
            payloads.append(True)
        payloads.append(envelope([rows()[0]] * (2 ** (attempt + 1))))
    qa._eval_text.side_effect = payloads
    receipt: dict[str, Any] = {}
    _, _, complete = qa_reveal_traversal._candidate_inventory("ref", qa, lambda _: "(() => '[]')()", "cleanup", 2,
                                           observer=observer_config()["ref"], receipt=receipt)
    assert complete is False
    assert receipt["inventoryComplete"] is False


def configured_qa(monkeypatch: Any, *, drift: bool = False, different: bool = False,
                  reveal: bool = False) -> MagicMock:
    qa = MagicMock()
    qa.DEFAULT_VIEWPORT_HEIGHT = 900
    qa._doc_height.return_value = 1800 if reveal else 900
    qa._unwrap_eval_json.side_effect = lambda value: value

    def evaluate(session: str, script: str) -> Any:
        if "const observe =" not in script:
            return True
        stability = "const candidates = null;" in script
        travel = 1 if (different and session == "impl") or (drift and stability) else 0
        return envelope(None if stability else rows(0 if session == "ref" else 10),
                        200 if stability else 100, travel)

    qa._eval_text.side_effect = evaluate
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    def samples(*_: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        sequence = [{"opacity": 0, "transform": "none"}]
        if reveal:
            sequence.append({"opacity": 1, "transform": "none"})
        return ({str(i): sequence for i in (0, 1)}, {str(i): sequence for i in (10, 11)})
    monkeypatch.setattr(qa_reveal, "_sample_reveal_states_pair", samples)
    return qa


def test_real_caller_uses_state_receipts_but_zero_coverage_remains_incomplete(monkeypatch: Any, tmp_path: Path) -> None:
    qa = configured_qa(monkeypatch)
    result = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa,
                                   reveal_state_observers=observer_config())
    assert result["status"] == "unmeasurable" and result["checked"] == 0
    recorded = json.loads(Path(result["evidencePath"]).read_text())["passes"][0]
    assert recorded["matched"] == 2
    assert recorded["diagnostics"]["geometryEvidence"]["ref"]["stabilityCapture"]["sampledAt"] == 200
    assert "no reference reveal transition" in result["unresolved"][0]["reason"]


@pytest.mark.parametrize("drift,different,reason", [(True, False, "remain stable"), (False, True, "different measured states")])
def test_unstable_or_unaligned_state_blocks_caller(monkeypatch: Any, tmp_path: Path,
                                                 drift: bool, different: bool, reason: str) -> None:
    qa = configured_qa(monkeypatch, drift=drift, different=different)
    result = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa,
                                   reveal_state_observers=observer_config())
    assert result["status"] == "unmeasurable" and reason in result["detail"]
    recorded = json.loads(Path(result["evidencePath"]).read_text())["passes"][0]
    assert recorded["diagnostics"]["geometryEvidence"]["ref"]["inventoryComplete"] is True


def test_measured_reveal_can_pass_and_retains_observer_receipts(monkeypatch: Any, tmp_path: Path) -> None:
    qa = configured_qa(monkeypatch, reveal=True)
    result = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa,
                                   reveal_state_observers=observer_config())
    assert result["pass"] is True and result["checked"] == 2
    recorded = json.loads(Path(result["evidencePath"]).read_text())["passes"][0]
    assert recorded["diagnostics"]["stateObservers"]["ref"]["sha256"] == observer_config()["ref"]["sha256"]


def test_partial_receipts_survive_later_capture_failure(monkeypatch: Any, tmp_path: Path) -> None:
    qa = configured_qa(monkeypatch)
    normal = qa._eval_text.side_effect

    def evaluate(session: str, script: str) -> Any:
        if session == "impl" and "const observe =" in script:
            return envelope(None)
        return normal(session, script)

    qa._eval_text.side_effect = evaluate
    result = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa,
                                   reveal_state_observers=observer_config())
    assert result["status"] == "unmeasurable"
    assert "inventory unavailable" in result["detail"]
    recorded = json.loads(Path(result["evidencePath"]).read_text())["passes"][0]
    assert recorded["diagnostics"]["geometryEvidence"]["ref"]["inventoryComplete"] is True
    assert recorded["diagnostics"]["geometryEvidence"]["impl"]["inventoryComplete"] is False


def test_no_candidates_does_not_certify_opt_in_reveal_coverage(monkeypatch: Any, tmp_path: Path) -> None:
    qa = configured_qa(monkeypatch)
    normal = qa._eval_text.side_effect
    qa._eval_text.side_effect = lambda session, script: envelope([]) if "const observe =" in script else normal(session, script)
    result = qm._run_reveal_trigger("ref", "impl", None, tmp_path, qa,
                                   reveal_state_observers=observer_config())
    assert result["pass"] is False and result["checked"] == 0
    recorded = json.loads(Path(result["evidencePath"]).read_text())["passes"][0]
    assert recorded["diagnostics"]["geometryEvidence"]["ref"]["candidateCount"] == 0


def test_public_entry_passes_explicit_configuration(monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setattr(qm, "_run_keyframes_diff", lambda *_: {})
    monkeypatch.setattr(qm, "_run_transition_fires", lambda *_: {})
    reveal = MagicMock(return_value={"name": "reveal-trigger", "pass": False})
    monkeypatch.setattr(qm, "_run_reveal_trigger", reveal)
    from ui_clone.fast import qa
    monkeypatch.setattr(qa, "_scroll_to", lambda *_: None)
    config = observer_config()
    qm.run_motion_checks("ref", "impl", width=1440, out_dir=tmp_path, recon=None, motion=None,
                         reveal_state_observers=config)
    assert reveal.call_args.kwargs == {"reveal_state_observers": config}
