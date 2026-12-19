"""Exercise generated DOM structure, not just source-string presence."""
from __future__ import annotations

import html
import json
import subprocess
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PRODUCER = ROOT / "skills/visual-debug/scripts/lib/scaffold_to_jsx.py"


class Tree(HTMLParser):
    def __init__(self, markup: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root: dict[str, Any] = {"tag": "root", "attrs": {}, "children": [], "text": ""}
        self.stack = [self.root]
        self.feed(markup)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = {"tag": tag, "attrs": dict(attrs), "children": [], "text": ""}
        self.stack[-1]["children"].append(node)
        if tag not in {"img", "br", "input", "source", "link"}:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1]["children"].append(
            {"tag": tag, "attrs": dict(attrs), "children": [], "text": ""})

    def handle_endtag(self, tag: str) -> None:
        assert self.stack[-1]["tag"] == tag
        self.stack.pop()

    def handle_data(self, data: str) -> None:
        self.stack[-1]["text"] += data


def _markup(source: str) -> str:
    """Read literal JSX while ignoring balanced style expressions (no eval)."""
    jsx = source.split("return (", 1)[1].rsplit(");", 1)[0]
    out = []
    i = 0
    while i < len(jsx):
        if jsx[i] != "{":
            out.append(jsx[i])
            i += 1
            continue
        start = i
        depth, quote, escaped = 0, "", False
        while i < len(jsx):
            char = jsx[i]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = ""
            elif char in "\"'`":
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            i += 1
        assert depth == 0
        value = jsx[start + 1:i - 1]
        try:
            literal = json.loads(value)
        except ValueError:
            literal = ""
        out.append('"' + html.escape(str(literal), quote=True) + '"' if out[-1:] == ["="] else html.escape(str(literal)))
    return "".join(out).replace("className=", "class=")


def _nodes(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield node
    for child in node["children"]:
        yield from _nodes(child)


def _run(tmp_path: Path, tree: dict[str, Any], sections: list[dict[str, Any]],
         css: str | None = None, css_complete: bool | None = None,
         ) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    ref, impl = tmp_path / "ref", tmp_path / "impl"
    ref.mkdir()
    out = impl / "src/components"
    out.mkdir(parents=True)
    (ref / "structure.json").write_text(json.dumps(tree))
    (ref / "section-map.json").write_text(json.dumps({"sections": sections}))
    if css is not None:
        (ref / "css").mkdir()
        (ref / "css/main.css").write_text(css)
    if css_complete is not None:
        (ref / "head.json").write_text(json.dumps({"cssCoverage": {"complete": css_complete}}))
    proc = subprocess.run(["python3", str(PRODUCER), str(ref / "structure.json"),
                           str(ref / "section-map.json"), str(out)],
                          capture_output=True, text=True, timeout=30)
    return proc, ref, impl


@pytest.mark.parametrize("guard", [None, "partial", "missing-css", "missing-coverage", "inline",
                                  "inline-block", "flex-parent", "grid-parent", "absolute", "float", "css-width"])
def test_allan_normal_flow_wrappers_release_only_proven_auto_width(
    tmp_path: Path, guard: str | None,
) -> None:
    # Reduced from Allan's retained body -> #root -> .page-shell -> .page-stage.
    # Their authored CSS omits width; getComputedStyle captured 1440px on each.
    styles = {"display": "block", "position": "relative", "width": "1440px"}
    stage = {"tag": "div", "class": "page-stage is-in", "styles": dict(styles),
             "children": [{"tag": "section", "class": "work", "children": [{"tag": "p", "text": "Work"}]}]}
    shell: dict[str, Any] = {"tag": "div", "class": "page-shell", "styles": dict(styles), "children": [stage]}
    root: dict[str, Any] = {"tag": "div", "id": "root", "styles": dict(styles), "children": [shell]}
    tree: dict[str, Any] = {"tag": "body", "styles": dict(styles), "children": [root]}
    css = ("html,body{width:100%}.page-shell{height:100dvh;position:relative;overflow:hidden}"
           ".page-stage{height:100%;position:relative}")
    if guard == "inline":
        root["inlineProps"] = ["width"]
    elif guard in {"inline-block", "absolute", "float"}:
        prop = {"inline-block": "display", "absolute": "position", "float": "float"}[guard]
        root["styles"][prop] = "left" if guard == "float" else guard
    elif guard in {"flex-parent", "grid-parent"}:
        tree["styles"]["display"] = guard.split("-")[0]
    elif guard == "css-width":
        css += "#root{width:1440px}"
    proc, _, impl = _run(
        tmp_path, tree, [{"tag": "section", "className": "work"}],
        css=None if guard == "missing-css" else css,
        css_complete=None if guard == "missing-coverage" else guard != "partial",
    )
    assert proc.returncode == 0, proc.stderr
    app = (impl / "src/App.tsx").read_text()
    root_line = next(line for line in app.splitlines() if 'id={"root"}' in line)
    assert ('width: "1440px"' in root_line) == (guard is not None), root_line
    if guard is None:
        for cls in ("page-shell", "page-stage is-in"):
            line = next(line for line in app.splitlines() if f'className="{cls}"' in line)
            assert 'width: "1440px"' not in line, line


@pytest.mark.parametrize("guard", [None, "partial", "missing-css", "inline", "one-inset", "auto-inset", "css-width"])
def test_allan_absolute_face_restores_css_opposing_inset_stretch(
    tmp_path: Path, guard: str | None,
) -> None:
    face: dict[str, Any] = {
        "tag": "div", "class": "page-face", "styles": {
            "display": "block", "position": "absolute", "width": "1440px", "height": "900px",
        },
        "children": [{"tag": "section", "class": "work", "children": [{"tag": "p", "text": "Work"}]}],
    }
    if guard == "inline":
        face["inlineProps"] = ["width"]
    tree = {"tag": "body", "styles": {"width": "1440px"}, "children": [
        {"tag": "div", "class": "page-stage", "styles": {"position": "relative"}, "children": [face]},
    ]}
    insets = "left:0" if guard == "one-inset" else "left:0;right:auto" if guard == "auto-inset" else "inset:0"
    css = f".page-face{{position:absolute;{insets};overflow:hidden}}"
    if guard == "css-width":
        css += ".page-face[data-role=from]{width:1440px}"
    proc, _, impl = _run(
        tmp_path, tree, [{"tag": "section", "className": "work"}],
        css=None if guard == "missing-css" else css, css_complete=guard != "partial",
    )
    assert proc.returncode == 0, proc.stderr
    line = next(line for line in (impl / "src/App.tsx").read_text().splitlines() if 'className="page-face"' in line)
    assert ('width: "1440px"' in line) == (guard is not None), line
    assert 'position: "absolute"' in line


@pytest.mark.parametrize("guard", [None, "partial", "inline", "unknown-media"])
def test_allan_fixed_ribbon_ancestor_uses_css_mobile_anchor_and_scale(
    tmp_path: Path, guard: str | None,
) -> None:
    ribbon = {
        "tag": "div", "class": "awwwards-ribbon is-live", "inlineProps": ["top", "transform"] if guard == "inline" else [],
        "styles": {"display": "block", "position": "fixed", "top": "450px", "right": "1386.92px",
                   "bottom": "278.656px", "width": "53.0781px", "transform": "matrix(1, 0, 0, 1, 0, -85.6719)"},
        "children": [{"tag": "section", "class": "badge", "children": [{"tag": "p", "text": "Awwwards"}]}],
    }
    media = "(hover:hover)" if guard == "unknown-media" else "(width<=720px)"
    css = (".awwwards-ribbon{position:fixed;top:50%;left:0;transform:translate(-100%,-50%)}"
           f"@media {media}{{.awwwards-ribbon{{top:0;transform:translate(-100%)scale(.52)}}}}")
    proc, _, impl = _run(tmp_path, {"tag": "body", "children": [ribbon]},
                         [{"tag": "section", "className": "badge"}], css=css, css_complete=guard != "partial")
    assert proc.returncode == 0, proc.stderr
    line = next(line for line in (impl / "src/App.tsx").read_text().splitlines() if 'className="awwwards-ribbon is-live"' in line)
    assert ('top: "450px"' in line) == (guard in {"partial", "inline"}), line
    assert ("transform:" in line) == (guard is not None), line
    # The unscaled intrinsic width remains; the source's .52 mobile transform
    # computes the smaller visual box instead of an invented numeric width.
    assert 'width: "53.0781px"' in line, line


def test_char_density_does_not_erase_section_media_or_semantic_copy(tmp_path: Path) -> None:
    tree = {"tag": "body", "children": [{"tag": "div", "class": "section_safety", "children": [
        {"tag": "h2", "class": "heading", "children": [
            {"tag": "span", "text": char} for char in "Safety comes first"]},
        {"tag": "p", "text": "CoMinVi protects its people."},
        {"tag": "a", "href": "/safety", "text": "Read safety policies"},
        {"tag": "img", "src": "/safety.webp", "alt": "CoMinVi safety equipment"},
        {"tag": "svg", "viewBox": "0 0 10 10", "children": [{"tag": "path", "d": "M0 0L10 10"}]},
    ]}]}
    proc, _, impl = _run(tmp_path, tree, [{"tag": "div", "className": "section_safety"}])
    assert proc.returncode == 0, proc.stderr
    parsed = Tree(_markup((impl / "src/components/SectionSafety.tsx").read_text())).root
    nodes = list(_nodes(parsed))
    assert [n["tag"] for n in nodes] == ["root", "div", "h2", "p", "a", "img", "svg", "path"]
    assert next(n for n in nodes if n["tag"] == "h2")["text"].strip() == "Safety comes first"
    assert next(n for n in nodes if n["tag"] == "p")["text"].strip() == "CoMinVi protects its people."
    assert next(n for n in nodes if n["tag"] == "img")["attrs"]["alt"] == "CoMinVi safety equipment"
    assert next(n for n in nodes if n["tag"] == "a")["attrs"]["href"] == "/safety"


def test_nested_scrollers_and_equal_span_wrappers_keep_real_ancestry(tmp_path: Path) -> None:
    def section(text: str) -> dict[str, Any]:
        return {"tag": "div", "class": "dynamic shared", "children": [{"tag": "p", "text": text}]}
    tree = {"tag": "body", "children": [{"tag": "div", "class": "page-wrap", "id": "page", "data-barba": "container",
        "styles": {"height": "900px", "overflow-y": "auto"}, "children": [
            {"tag": "main", "class": "content-wrap", "aria-label": "CoMinVi content", "children": [
                {"tag": "div", "class": "nested-scroller", "styles": {"overflow-y": "scroll", "height": "400px"},
                 "children": [section("First dynamic section"), section("Second dynamic section")]},
            ]},
        ]}]}
    proc, _, impl = _run(tmp_path, tree, [{"tag": "div", "className": "dynamic shared"}] * 2)
    assert proc.returncode == 0, proc.stderr
    parsed = Tree(_markup((impl / "src/App.tsx").read_text())).root
    root = parsed["children"][0]
    page = next(n for n in root["children"] if n["attrs"].get("id") == "page")
    main = page["children"][0]
    scroller = main["children"][0]
    assert page["tag"] == "div" and page["attrs"]["data-barba"] == "container"
    assert main["tag"] == "main" and main["attrs"]["aria-label"] == "CoMinVi content"
    assert scroller["attrs"]["class"] == "nested-scroller"
    assert [n["tag"] for n in scroller["children"]] == ["dynamic", "dynamic2"]
    texts = []
    for name in ["Dynamic", "Dynamic2"]:
        component = Tree(_markup((impl / f"src/components/{name}.tsx").read_text())).root
        texts.append(next(n for n in _nodes(component) if n["tag"] == "p")["text"].strip())
    assert texts == ["First dynamic section", "Second dynamic section"]
    app = (impl / "src/App.tsx").read_text()
    assert 'height: "900px"' in app and 'height: "400px"' in app


@pytest.mark.parametrize("broken,reason", [
    ({"tag": "body", "truncated": True, "children": []}, "truncated structure"),
    ({"tag": "body", "children": [{"tag": "div", "childrenTruncated": True}]}, "truncated structure"),
    ({"tag": "body", "children": [{"tag": "div", "children": "preview"}]}, "children must be a list"),
    ({"tag": "body", "children": []}, "section Missing not found"),
])
def test_insufficient_structure_fails_without_success_stamp(tmp_path: Path, broken: dict[str, Any], reason: str) -> None:
    proc, ref, impl = _run(tmp_path, broken, [{"tag": "div", "className": "missing"}])
    assert proc.returncode == 2
    assert reason in proc.stderr
    assert not (ref / "scaffold-base-stamp.json").exists()
    assert not (impl / "src/App.tsx").exists()
