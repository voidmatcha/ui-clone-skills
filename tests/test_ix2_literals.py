"""Static IX2 source recovery preserves associations without evaluating JS."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts/extract" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def extract(text: str) -> Any:
    return load("_bundle_extraction")._extract_webflow_ix2(text, [("app.js", 0)])


def control() -> dict[str, Any]:
    return {
        "events": {
            "e": {
                "eventTypeId": "SCROLLING_IN_VIEW",
                "target": {"selector": ".card"},
                "action": {"config": {"actionListId": "a"}},
                "config": [None, {"continuousParameterGroupId": "p", "smoothing": 65}],
            }
        },
        "actionLists": {
            "a": {
                "continuousParameterGroups": [
                    False,
                    {
                        "id": "other",
                        "continuousActionGroups": [
                            {
                                "keyframe": 0,
                                "actionItems": [
                                    {"actionTypeId": "WRONG", "config": {"duration": 999}}
                                ],
                            }
                        ],
                    },
                    {
                        "id": "p",
                        "continuousActionGroups": [
                            None,
                            {
                                "keyframe": 75,
                                "actionItems": [
                                    None,
                                    4,
                                    {"config": {}},
                                    {
                                        "actionTypeId": "TRANSFORM_MOVE",
                                        "config": {
                                            "duration": 500,
                                            "easing": "outQuart",
                                            "yValue": 48,
                                            "yUnit": "PX",
                                            "target": {"selector": ".card"},
                                        },
                                    },
                                ],
                            },
                        ],
                    },
                ]
            },
            "unrelated": {
                "actionItemGroups": [
                    {"actionItems": [{"actionTypeId": "WRONG", "config": {"duration": 999}}]}
                ]
            },
        },
    }


@pytest.mark.parametrize("style", ["json", "single", "unquoted"])
def test_inline_typed_associations(style: str) -> None:
    import re

    text = json.dumps(control())
    if style == "single":
        text = text.replace('"', "'")
    elif style == "unquoted":
        text = re.sub(r'"([A-Za-z_$][\w$]*)":', r"\1:", text)
    result = extract('Webflow.require("ix2").init(' + text + ");")
    rows = result["associations"]
    assert len(rows) == 1
    row = rows[0]
    assert (row["eventId"], row["actionListId"], row["parameterGroupId"], row["keyframe"]) == (
        "e",
        "a",
        "p",
        75,
    )
    assert row["config"] == {
        "duration": 500,
        "easing": "outQuart",
        "yValue": 48,
        "yUnit": "PX",
        "target": {"selector": ".card"},
    }
    assert row["parameterGroupConfig"]["smoothing"] == 65
    assert row["scrollLinked"] is True


@pytest.mark.parametrize(
    "text",
    [
        "{duration:compute()}",
        "{...other}",
        "{duration:1+2}",
        "{duration:NaN}",
        "{x:1,x:2}",
        "{x:`template`}",
        "[1,,2]",
    ],
)
def test_dynamic_and_ambiguous_rejected(text: str) -> None:
    module = load("_ix2_literals")
    with pytest.raises(module.LiteralError):
        module.parse_literal(text)


def test_dynamic_init_never_produces_associations() -> None:
    result = extract('Webflow.require("ix2").init({events:loadEvents(),actionLists:{}});')
    assert result["associations"] == []
    assert result["unresolvedConfigs"]


def test_discrete_list_and_legacy_ids() -> None:
    cfg = control()
    cfg["events"]["e"]["eventTypeId"] = "MOUSE_CLICK"
    cfg["actionLists"]["a"] = {
        "actionItemGroups": [
            {
                "actionItems": [
                    {"actionTypeId": "STYLE_OPACITY", "config": {"value": 1, "delay": 30}}
                ]
            }
        ]
    }
    source = 'Webflow.require("ix2").init(' + json.dumps(cfg) + ");"
    result = extract(source)
    assert result["associations"][0]["parameterGroupId"] is None
    assert result["associations"][0]["scrollLinked"] is False
    legacy = extract('eventTypeId:"PAGE_SCROLL";actionTypeId:"STYLE_OPACITY"')
    assert legacy["events"][0]["sourceId"] == "ix2:app.js:0"


def test_scalar_strings_and_limits() -> None:
    module = load("_ix2_literals")
    assert module.parse_literal("{key:'it\\'s fine', n:-1.5e2, yes:true, nested:[null,]} ") == {
        "key": "it's fine",
        "n": -150.0,
        "yes": True,
        "nested": [None],
    }
    with pytest.raises(module.LiteralError):
        module.parse_literal("[" * 40 + "0" + "]" * 40)


def test_exact_marker_key_only() -> None:
    assert extract('unrelatedactionTypeId:"WRONG";unrelatedeventTypeId:"WRONG";ix2') is None


def test_invalid_event_type_and_trailing_expression() -> None:
    cfg = control()
    cfg["events"]["e"]["eventTypeId"] = []
    result = extract('Webflow.require("ix2").init(' + json.dumps(cfg) + ");")
    assert result is None or result["associations"] == []
    result = extract('Webflow.require("ix2").init(' + json.dumps(control()) + " || other);")
    assert result["associations"] == []
    assert result["unresolvedConfigs"]


def test_cross_file_inline_argument_rejected() -> None:
    first = 'Webflow.require("ix2").init('
    second = json.dumps(control()) + ");"
    result = load("_bundle_extraction")._extract_webflow_ix2(
        first + second, [("one.js", 0), ("two.js", len(first))]
    )
    assert result["associations"] == []
    assert result["unresolvedConfigs"]
