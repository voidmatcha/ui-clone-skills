"""Proven nonvisual siblings retain CSS child positions without source runtime."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_dom_scaffold_nonvisual import _run_dom_scaffold
from test_scaffold_structure_preservation import Tree, _markup, _nodes, _run


def _hidden(tag: str = "script") -> dict:
    return {
        "tag": tag, "display": "none", "id": "original-runtime",
        "src": "https://original.invalid/runtime.js", "onload": "executeOriginal()",
        "text": "executeOriginal()", "children": [{"tag": "p", "text": "Detached payload"}],
    }


@pytest.mark.parametrize("tag", ["script", "style", "noscript", "template"])
def test_scaffold_keeps_only_verified_empty_slot(tmp_path: Path, tag: str) -> None:
    scaffold = _run_dom_scaffold(tmp_path, {
        "tag": "main", "children": [_hidden(tag), {"tag": "section", "text": "Visible copy"}],
    }, [{"tag": "main"}])
    serialized = json.dumps(scaffold)
    assert '"structuralSlot"' in serialized
    assert '"sourceTag": "' + tag + '"' in serialized
    assert "executeOriginal" not in serialized
    assert "original.invalid" not in serialized
    assert "Detached payload" not in serialized


@pytest.mark.parametrize("proof", ["display", "styles", "scaffold"])
def test_generated_dom_retains_hidden_sibling_positions(tmp_path: Path, proof: str) -> None:
    hidden = _hidden()
    if proof == "styles":
        hidden.pop("display")
        hidden["styles"] = {"display": "none"}
    elif proof == "scaffold":
        hidden = {"tag": "template", "structuralSlot": {"sourceTag": "script", "display": "none"}}
    tree = {"tag": "body", "children": [{
        "tag": "main", "class": "page", "children": [
            hidden, {"tag": "section", "class": "dive-track", "text": "Dive"},
            _hidden("style"), {"tag": "footer", "text": "End"},
        ],
    }]}
    proc, _, impl = _run(tmp_path, tree, [{"tag": "main", "className": "page"}],
                        css=".page>:first-child{flex:1 1 0%}.dive-track{height:2700px}")
    assert proc.returncode == 0, proc.stderr
    source = "\n".join(p.read_text() for p in (impl / "src/components").glob("*.tsx"))
    parsed = Tree(_markup(source)).root
    page = next(n for n in _nodes(parsed) if n["attrs"].get("class") == "page")
    # The dive track must not accidentally become :first-child and flex-shrink.
    assert [n["tag"] for n in page["children"]] == ["template", "section", "template", "footer"]
    assert page["children"][1]["attrs"]["class"] == "dive-track"
    for marker in page["children"][::2]:
        assert marker["text"] == "" and marker["children"] == []
        assert set(marker["attrs"]) == {"data-ui-clone-structural-slot", "style"}
    assert 'display: "none"' in source
    for payload in ("executeOriginal", "original.invalid", "Detached payload", "<script", "<style"):
        assert payload not in source


@pytest.mark.parametrize("display", [None, "block", "contents", "", "hidden"])
def test_missing_or_visible_evidence_does_not_invent_slots(tmp_path: Path, display: str | None) -> None:
    hidden = _hidden()
    hidden["display"] = display
    tree = {"tag": "body", "children": [{"tag": "main", "class": "page", "children": [
        hidden, {"tag": "p", "text": "Visible"},
    ]}]}
    proc, _, impl = _run(tmp_path, tree, [{"tag": "main", "className": "page"}])
    assert proc.returncode == 0, proc.stderr
    source = "\n".join(p.read_text() for p in (impl / "src/components").glob("*.tsx"))
    assert "structural-slot" not in source
    assert "executeOriginal" not in source


def test_slots_keep_exact_text_sequence_indices(tmp_path: Path) -> None:
    tree = {"tag": "body", "children": [{
        "tag": "main", "class": "page", "children": [{
            "tag": "p", "text": "Before after", "textSeq": ["Before ", 0, 1, " after"],
            "children": [_hidden(), {"tag": "strong", "text": "middle"}],
        }],
    }]}
    proc, _, impl = _run(tmp_path, tree, [{"tag": "main", "className": "page"}])
    assert proc.returncode == 0, proc.stderr
    source = "\n".join(p.read_text() for p in (impl / "src/components").glob("*.tsx"))
    assert source.index("Before") < source.index("<template") < source.index("<strong") < source.index("after")
    parsed = Tree(_markup(source)).root
    paragraph = next(n for n in _nodes(parsed) if n["tag"] == "p")
    assert [n["tag"] for n in paragraph["children"]] == ["template", "strong"]
    assert " ".join(paragraph["text"].split()) == "Before after"
