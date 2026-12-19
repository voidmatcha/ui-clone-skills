"""Input plans are bounded and normalized before browser work starts."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.repeat_plan import MAX_PLAN_BYTES, read_plan, validate_plan


def plan() -> dict[str, Any]:
    return {"schemaVersion": 1, "actions": [{
        "id": "forward", "type": "wheel", "x": 100, "y": 200,
        "deltaY": 720, "durationMs": 1000, "metric": "scrollY",
    }]}


def validate(raw: Any) -> dict[str, Any]:
    return validate_plan(raw, width=1440, height=900)


def test_scroll_metrics_distinguish_inner_and_document_targets() -> None:
    raw = plan()
    action = raw["actions"][0]
    action["metric"] = "scrollTop"
    with pytest.raises(ValueError, match="requires metricSelector"):
        validate(raw)
    action["metricSelector"] = "#home"
    assert validate(raw)["actions"][0]["metricSelector"] == "#home"
    action["metric"] = "scrollY"
    with pytest.raises(ValueError, match="measures the window"):
        validate(raw)


def test_normalizes_optional_arrays_and_preserves_original() -> None:
    source = plan()
    saved = copy.deepcopy(source)
    result = validate(source)
    assert result["actions"][0]["timesMs"] == []
    assert result["actions"][0]["phases"] == []
    assert result["actions"][0]["settled"] is True
    assert source == saved


def test_valid_pair_and_controlled_poses() -> None:
    raw = plan()
    press = {**raw["actions"][0], "id": "hold", "type": "press"}
    del press["deltaY"]
    raw["actions"] += [press, {**press, "id": "return", "type": "release"}]
    raw["controlled"] = {"kind": "waapi", "selector": ".box", "name": "fade", "fractions": [0, 0.5, 1]}
    assert validate(raw)["controlled"]["fractions"] == [0.0, 0.5, 1.0]


def test_directional_phases_and_fixed_times() -> None:
    raw = plan()
    raw["actions"][0].update(timesMs=[0, 20, 1000], phases=[
        {"direction": "down", "value": 200, "tolerance": 5},
        {"direction": "down", "value": 100, "tolerance": 0},
    ])
    result = validate(raw)
    assert result["actions"][0]["phases"][1]["value"] == 100


@pytest.mark.parametrize("key,value", [
    ("id", "../image"), ("id", "constructor"), ("id", "initial"), ("id", "controlled"),
    ("id", "__proto__"), ("id", "toString"), ("id", "hasOwnProperty"), ("id", "a" * 33), ("id", "시작"),
    ("x", True), ("x", -1), ("x", 1440), ("y", 900),
    ("deltaY", 0), ("deltaY", True), ("deltaY", 1_000_001),
    ("durationMs", 199), ("durationMs", 4801), ("durationMs", True),
    ("durationMs", float("nan")), ("metric", "unrecognized"), ("metric", "stateNumber"),
    ("type", "mousedown"), ("settled", 1), ("timesMs", [20, 20]),
    ("timesMs", [20, 10]), ("timesMs", [1001]), ("timesMs", [True]),
    ("timesMs", list(range(6))), ("metricSelector", ""), ("metricSelector", "a\n"),
    ("unexpected", 5),
])
def test_invalid_action_rejected(key: str, value: Any) -> None:
    raw = plan()
    raw["actions"][0][key] = value
    with pytest.raises(ValueError):
        validate(raw)


@pytest.mark.parametrize("phases", [
    [{"direction": "sideways", "value": 2, "tolerance": 0}],
    [{"direction": "up", "value": 2, "tolerance": -1}],
    [{"direction": "up", "value": float("inf"), "tolerance": 0}],
    [{"direction": "up", "value": 10 ** 1000, "tolerance": 0}],
    [{"direction": "up", "value": True, "tolerance": 0}],
    [{"direction": "up", "value": 2}],
    [{"direction": "up", "value": 2, "tolerance": 0, "unknown": 1}],
    [{"direction": "up", "value": 2, "tolerance": 0}] * 6,
    [{"direction": "up", "value": 2, "tolerance": 0}, {"direction": "down", "value": 3, "tolerance": 0}],
    [{"direction": "up", "value": 2, "tolerance": 0}, {"direction": "up", "value": 2, "tolerance": 0}],
])
def test_invalid_phases_rejected(phases: Any) -> None:
    raw = plan()
    raw["actions"][0]["phases"] = phases
    with pytest.raises(ValueError):
        validate(raw)


@pytest.mark.parametrize("actions", [[], [{}] * 9, None])
def test_action_count_bounded(actions: Any) -> None:
    raw = plan()
    raw["actions"] = actions
    with pytest.raises(ValueError):
        validate(raw)


def test_duplicate_action_ids_rejected() -> None:
    raw = plan()
    raw["actions"] *= 2
    with pytest.raises(ValueError, match="unique"):
        validate(raw)


@pytest.mark.parametrize("kinds,positions", [
    (["release"], [100]), (["press"], [100]),
    (["press", "click", "release"], [100, 100, 100]),
    (["press", "release"], [100, 101]),
])
def test_pointer_pairing_rejected(kinds: list[str], positions: list[int]) -> None:
    raw = plan()
    base = raw["actions"][0]
    raw["actions"] = [{k: v for k, v in {**base, "id": f"a{i}", "type": kind, "x": x}.items()
                       if k != "deltaY"} for i, (kind, x) in enumerate(zip(kinds, positions))]
    with pytest.raises(ValueError):
        validate(raw)


@pytest.mark.parametrize("key,value", [
    ("kind", "css"), ("selector", ""), ("name", ""), ("fractions", []),
    ("fractions", [0] * 9), ("fractions", [0.5, 0.25]), ("fractions", [0, 0]),
    ("fractions", [True]), ("fractions", [1.01]), ("fractions", [float("nan")]),
    ("unexpected", 1),
])
def test_controlled_contract_rejected(key: str, value: Any) -> None:
    raw = plan()
    raw["controlled"] = {"kind": "gsap", "name": "reveal", "selector": ".box", "fractions": [0, 1], key: value}
    with pytest.raises(ValueError):
        validate(raw)


@pytest.mark.parametrize("key,value", [("schemaVersion", True), ("schemaVersion", 2), ("stateSelector", ""), ("readySelector", None), ("unknown", 0)])
def test_invalid_plan_fields_rejected(key: str, value: Any) -> None:
    raw = plan()
    raw[key] = value
    with pytest.raises(ValueError):
        validate(raw)


def test_state_metric_requires_declared_state_selector() -> None:
    raw = plan()
    raw["stateSelector"] = "#state"
    raw["actions"][0]["metric"] = "stateNumber"
    assert validate(raw)["actions"][0]["metric"] == "stateNumber"


def test_read_valid_plan(tmp_path: Path) -> None:
    target = tmp_path / "plan.json"
    target.write_text(json.dumps(plan()))
    assert read_plan(target, width=1440, height=900) == validate(plan())


@pytest.mark.parametrize("content", [
    b'{"schemaVersion":1,"schemaVersion":1,"actions":[]}',
    b'{"schemaVersion":1,"actions":[{"id":"a","id":"b"}]}',
    b'not-json', b'\xff', b' ' * (MAX_PLAN_BYTES + 1),
])
def test_read_rejects_duplicate_or_invalid_json(tmp_path: Path, content: bytes) -> None:
    target = tmp_path / "plan.json"
    target.write_bytes(content)
    with pytest.raises(ValueError):
        read_plan(target, width=1440, height=900)


@pytest.mark.parametrize("width,height", [(True, 900), (0, 900), (1440, 10001)])
def test_invalid_viewports_rejected(width: int, height: int) -> None:
    with pytest.raises(ValueError):
        validate_plan(plan(), width=width, height=height)


def test_wheel_can_target_a_horizontal_scroll_container() -> None:
    raw = plan()
    action = raw["actions"][0]
    action.update(deltaX=-360, metric="scrollLeft")
    del action["deltaY"]
    with pytest.raises(ValueError, match="requires metricSelector"):
        validate(raw)
    action["metricSelector"] = ".rail"
    assert validate(raw)["actions"][0]["deltaX"] == -360
    action.update(metric="left", metricSelector=".track")
    action["deltaY"] = action.pop("deltaX")
    assert validate(raw)["actions"][0]["metric"] == "left"


@pytest.mark.parametrize("delta", [None, False, 1.5, 0, 1_000_001, -1_000_001])
def test_invalid_horizontal_delta(delta: Any) -> None:
    raw = plan()
    del raw["actions"][0]["deltaY"]
    raw["actions"][0]["deltaX"] = delta
    with pytest.raises(ValueError, match="deltaX"):
        validate(raw)


def test_reject_unplanned_additional_wheel_axis() -> None:
    raw = plan()
    action = raw["actions"][0]
    action["deltaX"] = 80
    with pytest.raises(ValueError, match="exactly one"):
        validate(raw)
    del action["deltaY"]
    action["type"] = "click"
    with pytest.raises(ValueError, match="wheel"):
        validate(raw)
