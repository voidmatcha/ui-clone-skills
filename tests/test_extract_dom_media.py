from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills" / "visual-debug" / "scripts" / "lib" / "extract-dom.js"


def _extract_iife(text: str) -> str:
    """Load the extraction IIFE and inject a selector,
    mirroring the sed substitution the shell wrapper does at runtime."""
    start = text.index("(() => {")
    end = text.index("})()", start) + len("})()")
    return text[start:end].replace("SELECTOR_PLACEHOLDER", '"#root"')


# Minimal DOM stub: a <picture><source/><img/> nested 12 <div>s deep — well past
# the HTML_DEPTH_CAP (10). A faithful extractor must still capture the media
# leaves (otherwise the clone has zero images — the diabrowser failure mode).
DOM_STUB = r"""
function cstyle() {
  return {
    getPropertyValue: (p) =>
      p === "display" ? "block" : p === "position" ? "static" : "",
    display: "block",
    position: "static",
  };
}
global.window = { scrollY: 0 };
global.getComputedStyle = (_el, _pseudo) => cstyle();
global.SVGElement = function () {};
function el(tag, children, attrs, text) {
  children = children || [];
  attrs = attrs || {};
  text = text || "";
  const node = {
    tagName: tag.toUpperCase(),
    className: attrs["class"] || "",
    children: children,
    childNodes: text ? [{ nodeType: 3, textContent: text }] : [],
    nextSibling: null,
    nodeType: 1,
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    getBoundingClientRect: () => ({ width: 100, height: 100, top: 0, left: 0 }),
  };
  Object.defineProperty(node, "textContent", {
    get() {
      let t = text;
      for (const c of children) t += c.textContent || "";
      return t;
    },
  });
  return node;
}
let node = el("picture", [
  el("source", [], { srcset: "https://cdn.example/images/x.avif 1x", media: "(min-width: 768px)", type: "image/avif" }),
  el("img", [], { src: "", "data-src": "https://cdn.example/images/x.webp", alt: "deep" }),
]);
// 10 wrapping divs put <picture> at depth 10 (== HTML_DEPTH_CAP, captured) and
// its <source>/<img> at depth 11 (dropped pre-fix) — the exact diabrowser case.
for (let i = 0; i < 10; i++) node = el("div", [node], { class: "w" + i });
const root = node;
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""


def _find(node: object, tag: str) -> dict | None:
    if not isinstance(node, dict):
        return None
    if (node.get("tag") or "") == tag:
        return node
    for c in node.get("children") or []:
        hit = _find(c, tag)
        if hit:
            return hit
    return None


def _find_class(node: object, class_name: str) -> dict | None:
    if not isinstance(node, dict):
        return None
    classes = str(node.get("class") or "").split()
    if class_name in classes:
        return node
    for c in node.get("children") or []:
        hit = _find_class(c, class_name)
        if hit:
            return hit
    return None


def _find_all(node: object, tag: str) -> list[dict]:
    if not isinstance(node, dict):
        return []
    hits = [node] if (node.get("tag") or "") == tag else []
    for c in node.get("children") or []:
        hits.extend(_find_all(c, tag))
    return hits


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_keeps_deep_media_leaves(tmp_path: Path) -> None:
    """U1: a <picture> nested past HTML_DEPTH_CAP must still have its
    <source>/<img> children captured — otherwise deeply-nested galleries (React/
    Tailwind trees) yield a clone with zero images."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    harness = tmp_path / "harness.js"
    harness.write_text(DOM_STUB + "\nconsole.log(" + iife + ");\n", encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    picture = _find(tree, "picture")
    assert picture is not None, "deep <picture> must be captured"
    kids = picture.get("children") or []
    assert len(kids) == 2, f"<picture> must keep its source+img leaves, got {len(kids)}: {kids}"

    img = _find(picture, "img")
    assert img is not None, "deep <img> leaf must survive the depth cap"
    assert img.get("data-src") == "https://cdn.example/images/x.webp", (
        f"lazy data-src must be captured: {img}"
    )
    source = _find(picture, "source")
    assert source is not None and source.get("srcset", "").startswith("https://cdn.example"), (
        f"<source srcset> must be captured: {source}"
    )
    # A3: the <source> media query routes desktop vs mobile art; dropping it makes
    # the browser serve the mobile <source> at every viewport.
    assert source.get("media") == "(min-width: 768px)", (
        f"<source media> query must be captured: {source}"
    )


# A text leaf nested 12 <div>s deep — past HTML_DEPTH_CAP (10). Deep React/
# Tailwind copy and split-text word spans live here; the flat cap dropped them
# (clone text 6521 vs ref 8202).
DOM_STUB_DEEP_TEXT = r"""
function cstyle() {
  return {
    getPropertyValue: (p) =>
      p === "display" ? "block" : p === "position" ? "static" : "",
    display: "block",
    position: "static",
  };
}
global.window = { scrollY: 0 };
global.getComputedStyle = (_el, _pseudo) => cstyle();
global.SVGElement = function () {};
function el(tag, children, attrs, text) {
  children = children || [];
  attrs = attrs || {};
  text = text || "";
  const node = {
    tagName: tag.toUpperCase(),
    className: attrs["class"] || "",
    children: children,
    childNodes: text ? [{ nodeType: 3, textContent: text }] : [],
    nextSibling: null,
    nodeType: 1,
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    getBoundingClientRect: () => ({ width: 100, height: 100, top: 0, left: 0 }),
  };
  Object.defineProperty(node, "textContent", {
    get() {
      let t = text;
      for (const c of children) t += c.textContent || "";
      return t;
    },
  });
  return node;
}
// deep EMPTY wrapper chain: innermost (EMPTY_DEEP_X) sits well past the cap with
// no text — must be dropped so capture bloat stays bounded.
let empty = el("div", [], { class: "EMPTY_DEEP_X" });
for (let i = 0; i < 16; i++) empty = el("div", [empty], { class: "e" + i });
// deep text leaf at depth 12 (must survive — carries copy)
let node = el("p", [], { class: "leaf" }, "DEEP_COPY_PROBE words here");
for (let i = 0; i < 12; i++) node = el("div", [node], { class: "w" + i });
const root = el("section", [node, empty], { class: "root" });
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_dia_regression_deep_capture_preserves_media_text_and_ids(tmp_path: Path) -> None:
    """#16 consolidated depth-cap regression (the dia '0 images' shape in ONE
    fixture): a component tree pushes a <picture> to exactly HTML_DEPTH_CAP
    with its <source>/<img alt> one level past it, a copy block nested past
    the cap, and an id on the deep section — ALL must survive capture. If any
    of Fix 66 (media leaves), Fix 67 (deep text), or Fix 69 (ids) regresses,
    this single test fails with a named assertion."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    stub_tail = r"""
let gallery = el("picture", [
  el("source", [], { srcset: "https://cdn.example/images/d/pic.avif 1x", type: "image/avif" }),
  el("img", [], { src: "", "data-src": "https://cdn.example/images/d/pic.webp", alt: "Dia gallery shot" }),
]);
let copy = el("p", [], { "class": "copy" }, "DIA_DEEP_COPY body text");
let inner = el("section", [gallery, copy], { "class": "deepsec", id: "gallery" });
for (let i = 0; i < 10; i++) inner = el("div", [inner], { "class": "lvl" + i });
const root = inner;
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""
    # reuse the shared el()/getComputedStyle stub, replace the tree construction
    base_stub = DOM_STUB.split("let node = el(")[0]
    harness = tmp_path / "harness.js"
    harness.write_text(base_stub + stub_tail + "\nconsole.log(" + iife + ");\n", encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    sec = _find(tree, "section")
    assert sec is not None and sec.get("id") == "gallery", "deep section id must survive (Fix 69)"
    picture = _find(tree, "picture")
    assert picture is not None and len(picture.get("children") or []) == 2, (
        "deep <picture> must keep source+img past the cap (Fix 66 — the dia 0-images shape)"
    )
    img = _find(picture, "img")
    assert img is not None and img.get("data-src", "").endswith("pic.webp"), (
        "lazy data-src must be captured on the deep img (Fix 66)"
    )
    assert img.get("alt") == "Dia gallery shot", "alt text must survive"
    copy = _find(tree, "p")
    assert copy is not None and "DIA_DEEP_COPY" in (copy.get("text") or ""), (
        "copy nested past the cap must survive (Fix 67)"
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_captures_html_id(tmp_path: Path) -> None:
    """Section anchors: section-map identifies sections by their HTML `id`
    (#problem, #pyramid, ...), and section-compare locates impl sections by the
    same id — but ATTR_KEYS never captured `id` on HTML nodes (only the SVG
    capture-everything path kept them), so the clone had no ids and 11/14
    sections reported MISSING impl in the canonical visual diff."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    stub = DOM_STUB.replace(
        'el("img", [], { src: "", "data-src": "https://cdn.example/images/x.webp", alt: "deep" })',
        'el("img", [], { src: "", "data-src": "https://cdn.example/images/x.webp", alt: "deep", id: "hero-img" })',
    )
    harness = tmp_path / "harness.js"
    harness.write_text(stub + "\nconsole.log(" + iife + ");\n", encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())
    img = _find(tree, "img")
    assert img is not None and img.get("id") == "hero-img", (
        f"HTML id attribute must be captured: {img}"
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_keeps_deep_text(tmp_path: Path) -> None:
    """#6: real copy nested past HTML_DEPTH_CAP (deep React/Tailwind trees,
    split-text word spans) must still be captured so clone text reaches the ref;
    empty wrapper subtrees past the cap stay dropped to bound capture bloat."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    harness = tmp_path / "harness.js"
    harness.write_text(DOM_STUB_DEEP_TEXT + "\nconsole.log(" + iife + ");\n", encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    leaf = _find(tree, "p")
    assert leaf is not None, "deep text <p> past the cap must be captured"
    assert "DEEP_COPY_PROBE" in (leaf.get("text") or ""), f"deep copy must survive: {leaf}"
    # empty wrapper subtree past the cap is still pruned (bloat control)
    assert "EMPTY_DEEP_X" not in json.dumps(tree), (
        "empty wrapper nested past the cap should be dropped to bound capture bloat"
    )
    assert "childrenTruncated" not in tree


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.parametrize("content", ["paragraph", "media", "painted", "semantic"])
def test_hard_depth_loss_is_reported_and_refused_by_producer(
    tmp_path: Path, content: str,
) -> None:
    """Actual extractor output must fail generation after meaningful DOM loss."""
    base_stub = DOM_STUB.split("let node = el(")[0]
    stub_tail = r"""
const makeEl = el;
el = (tag, children, attrs, text) => {
  const node = makeEl(tag, children, attrs, text);
  node.querySelector = (selector) => {
    const tags = selector.split(',');
    for (const child of node.children) {
      if (tags.includes(child.tagName.toLowerCase())) return child;
      const hit = child.querySelector(selector);
      if (hit) return hit;
    }
    return null;
  };
  return node;
};
global.getComputedStyle = (node) => ({
  ...cstyle(), backgroundColor: node.className === 'painted' ? 'rgb(1, 2, 3)' : '',
});
const kind = CONTENT_PLACEHOLDER;
const leaves = {
  paragraph: () => el('p', [], {}, 'Deep meaningful copy'),
  media: () => el('img', [], { src: '/deep.webp', alt: 'Deep image' }),
  painted: () => el('div', [], { class: 'painted' }),
  semantic: () => el('section', []),
};
let node = leaves[kind]();
// At depth 18, the parent's direct text keeps the final wrapper reachable;
// the meaningful child at depth 19 must be reported, never silently omitted.
node = el('div', [node], {}, 'Boundary wrapper');
for (let i = 0; i < 18; i++) node = el('div', [node]);
const root = node;
global.document = {
  querySelector: () => root, querySelectorAll: () => [], styleSheets: [],
  body: { children: [root] },
};
""".replace("CONTENT_PLACEHOLDER", json.dumps(content))
    harness = tmp_path / "harness.js"
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    harness.write_text(base_stub + stub_tail + "\nconsole.log(" + iife + ");\n")
    extracted = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False,
    )
    assert extracted.returncode == 0, extracted.stderr
    tree = json.loads(extracted.stdout)
    assert tree["childrenTruncated"] is True
    assert tree["depthTruncation"] == {
        "reason": "depth-limit", "droppedSubtrees": 1, "maxDepth": 19,
    }
    ref, impl = tmp_path / "ref", tmp_path / "impl"
    ref.mkdir()
    impl.mkdir()
    (ref / "structure.json").write_text(extracted.stdout)
    (ref / "section-map.json").write_text('{"sections": []}')
    producer = SCRIPT.with_name("scaffold_to_jsx.py")
    generated = subprocess.run(
        [sys.executable, str(producer), str(ref / "structure.json"),
         str(ref / "section-map.json"), str(impl / "src/components")],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert generated.returncode == 2, generated.stdout + generated.stderr
    assert "truncated structure at root" in generated.stderr
    assert not list(impl.rglob("*.tsx"))
    assert not (ref / "scaffold-base-stamp.json").exists()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_promotes_text_when_only_child_crosses_hard_cap(
    tmp_path: Path,
) -> None:
    """A kept heading must not become empty when its text span is one level deeper."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    stub_tail = r"""
let node = el("h3", [
  el("span", [], { class: "translated-title" }, "깊은 카드 제목"),
], { class: "card-title" });
for (let i = 0; i < 18; i++) node = el("div", [node], { class: "w" + i });
const root = node;
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""
    base_stub = DOM_STUB.split("let node = el(")[0]
    harness = tmp_path / "harness.js"
    harness.write_text(
        base_stub + stub_tail + "\nconsole.log(" + iife + ");\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", str(harness)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    heading = _find(tree, "h3")
    assert heading is not None
    assert heading.get("children") == []
    assert heading.get("text") == "깊은 카드 제목"


DOM_STUB_DEEP_STRUCTURED_ITEM = r"""
function cstyle() {
  return {
    getPropertyValue: (p) =>
      p === "display" ? "block" : p === "position" ? "static" : "",
    display: "block",
    position: "static",
    backgroundColor: "",
    backgroundImage: "none",
    borderTopWidth: "0px",
    borderRightWidth: "0px",
    borderBottomWidth: "0px",
    borderLeftWidth: "0px",
  };
}
global.window = { scrollY: 0 };
global.getComputedStyle = (_el, _pseudo) => cstyle();
global.SVGElement = function () {};
function el(tag, children, attrs, text) {
  children = children || [];
  attrs = attrs || {};
  text = text || "";
  const node = {
    tagName: tag.toUpperCase(),
    className: attrs["class"] || "",
    children: children,
    childNodes: text ? [{ nodeType: 3, textContent: text }] : [],
    nextSibling: null,
    nodeType: 1,
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    getBoundingClientRect: () => ({ width: 100, height: 100, top: 0, left: 0 }),
  };
  Object.defineProperty(node, "textContent", {
    get() {
      let t = text;
      for (const c of children) t += c.textContent || "";
      return t;
    },
  });
  node.querySelector = (selector) => {
    const wanted = selector.split(",").map((s) => s.trim().toUpperCase());
    const visit = (n) => {
      for (const child of n.children || []) {
        if (wanted.includes(child.tagName)) return child;
        const hit = visit(child);
        if (hit) return hit;
      }
      return null;
    };
    return visit(node);
  };
  return node;
}
let detail = el("span", [], { class: "detail-text" }, "첫 번째 항목");
for (let i = 0; i < 4; i++) detail = el("span", [detail], { class: "detail-wrap-" + i });
const itemData = el("div", [
  el("picture", [
    el("source", [], { srcset: "https://cdn.example/naver/card.avif 1x", type: "image/avif" }),
    el("img", [], { src: "https://cdn.example/naver/card.webp", alt: "card" }),
  ], { class: "thumb-picture" }),
  el("h3", [el("span", [], { class: "title-text" }, "카드 제목")], { class: "item-title" }),
  el("ol", [el("li", [detail], { class: "feature-item" })], { class: "feature-list" }),
  el("div", [el("div", [], { class: "EMPTY_DEEP_BRANCH" })], { class: "empty-branch" }),
], { class: "item-data" });
let root = itemData;
for (let i = 0; i < 18; i++) root = el("div", [root], { class: "wrap-" + i });
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_keeps_deep_structured_item_data(tmp_path: Path) -> None:
    """A deep item-data card must keep its media, heading, and list structure."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    harness = tmp_path / "harness.js"
    harness.write_text(
        DOM_STUB_DEEP_STRUCTURED_ITEM + "\nconsole.log(" + iife + ");\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    item = _find_class(tree, "item-data")
    assert item is not None, "deep item-data container must survive"
    picture = _find(item, "picture")
    assert picture is not None and _find(picture, "img") is not None
    heading = _find(item, "h3")
    assert heading is not None and "카드 제목" in json.dumps(heading, ensure_ascii=False)
    ordered = _find(item, "ol")
    assert ordered is not None and _find(ordered, "li") is not None
    assert "첫 번째 항목" in json.dumps(ordered, ensure_ascii=False)
    assert "EMPTY_DEEP_BRANCH" not in json.dumps(tree), (
        "empty deep branch must remain pruned inside structured allowance"
    )


# #10 — a PAINTED structural wrapper past HTML_DEPTH_CAP with no text and no
# media descendant (stat-grid bars, card-parallax layers, footer column backers
# are empty divs whose only content is a fill/border). Each node carries its own
# computed style so the paint signal can be exercised per-node.
DOM_STUB_PAINTED = r"""
global.window = { scrollY: 0 };
global.SVGElement = function () {};
global.getComputedStyle = (el) => el.__cs;
function cs(extra) {
  const base = {
    display: "block", position: "static",
    backgroundColor: "", backgroundImage: "none",
    borderTopWidth: "0px", borderRightWidth: "0px",
    borderBottomWidth: "0px", borderLeftWidth: "0px",
    getPropertyValue: (p) =>
      p === "display" ? "block" : p === "position" ? "static" : "",
  };
  return Object.assign(base, extra || {});
}
function el(tag, children, attrs, text) {
  children = children || [];
  attrs = attrs || {};
  text = text || "";
  const node = {
    tagName: tag.toUpperCase(),
    className: attrs["class"] || "",
    children: children,
    childNodes: text ? [{ nodeType: 3, textContent: text }] : [],
    nextSibling: null,
    nodeType: 1,
    __cs: cs(attrs.__style),
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    getBoundingClientRect: () => ({ width: 100, height: 100, top: 0, left: 0 }),
  };
  Object.defineProperty(node, "textContent", {
    get() {
      let t = text;
      for (const c of children) t += c.textContent || "";
      return t;
    },
  });
  return node;
}
// depth-11 holder (has text -> survives) with two empty siblings at depth 12:
const painted = el("div", [], {
  class: "PAINTED_BAR", __style: { backgroundColor: "rgb(0, 128, 0)" },
});
const transparent = el("div", [], {
  class: "TRANSPARENT_GAP", __style: { backgroundColor: "rgba(0, 0, 0, 0)" },
});
let node = el("div", [painted, transparent], {}, "x");
for (let i = 0; i < 11; i++) node = el("div", [node], { class: "w" + i }, "x");
const root = el("section", [node], { class: "root" });
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_keeps_deep_painted_wrapper(tmp_path: Path) -> None:
    """#10: a painted structural wrapper past HTML_DEPTH_CAP (empty div with a
    non-transparent fill/border — stat bars, parallax layers, footer columns)
    must survive capture; an empty transparent wrapper at the same depth stays
    dropped so capture bloat remains bounded. This change only ADDS reachable
    painted nodes past the cap — it never removes a node the text/media test
    already kept (see the deep-text and deep-media tests above, unchanged)."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    harness = tmp_path / "harness.js"
    harness.write_text(DOM_STUB_PAINTED + "\nconsole.log(" + iife + ");\n", encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    dumped = json.dumps(tree)
    assert "PAINTED_BAR" in dumped, (
        "painted structural wrapper nested past the cap must survive capture"
    )
    assert "TRANSPARENT_GAP" not in dumped, (
        "empty transparent wrapper past the cap should stay dropped (bloat control)"
    )


DOM_STUB_DEEP_BREAKS = r"""
global.window = { scrollY: 0 };
global.SVGElement = function () {};
function cs(extra) {
  const base = {
    display: "block", position: "static",
    backgroundColor: "", backgroundImage: "none",
    borderTopWidth: "0px", borderRightWidth: "0px",
    borderBottomWidth: "0px", borderLeftWidth: "0px",
    getPropertyValue: function (p) {
      if (p === "display") return this.display;
      if (p === "position") return this.position;
      return "";
    },
  };
  return Object.assign(base, extra || {});
}
global.getComputedStyle = (el) => el.__cs;
function textNode(text) {
  return { nodeType: 3, textContent: text };
}
function el(tag, children, attrs, childNodes) {
  children = children || [];
  attrs = attrs || {};
  childNodes = childNodes || children;
  const node = {
    tagName: tag.toUpperCase(),
    className: attrs["class"] || "",
    children: children,
    childNodes: childNodes,
    nextSibling: null,
    nodeType: 1,
    __cs: cs(attrs.__style),
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    getBoundingClientRect: () => ({ width: 100, height: 20, top: 0, left: 0 }),
  };
  Object.defineProperty(node, "textContent", {
    get() {
      let t = "";
      for (const n of childNodes) {
        if (n.nodeType === 3) t += n.textContent || "";
        else t += n.textContent || "";
      }
      return t;
    },
  });
  return node;
}
const brPc = el("br", [], { class: "br_pc", __style: { display: "block" } });
const brTab = el("br", [], { class: "br_tab", __style: { display: "none" } });
const copy = el("p", [brPc, brTab], { class: "deep-copy" }, [
  textNode("첫 줄"),
  brPc,
  textNode("두 번째 줄"),
  brTab,
  textNode("세 번째 줄"),
]);
let root = copy;
for (let i = 0; i < 12; i++) root = el("div", [root], { class: "wrap-" + i });
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_keeps_deep_responsive_break_nodes(tmp_path: Path) -> None:
    """Deep responsive BRs must remain classed structural children, not just
    collapse into unclassed newlines on the parent text."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    harness = tmp_path / "harness.js"
    harness.write_text(
        DOM_STUB_DEEP_BREAKS + "\nconsole.log(" + iife + ");\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", str(harness)], capture_output=True, text=True, timeout=20, check=False
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())

    copy = _find_class(tree, "deep-copy")
    assert copy is not None, "deep text container must survive the depth cap"
    assert copy.get("text") == "첫 줄\n두 번째 줄\n세 번째 줄"

    breaks = _find_all(copy, "br")
    assert [br.get("class") for br in breaks] == ["br_pc", "br_tab"]
    assert [br.get("display") for br in breaks] == ["block", "none"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_extract_dom_preserves_trailing_space_inside_inline_child(
    tmp_path: Path,
) -> None:
    """Keep the boundary space in ``<span>Version: </span><span>Free…</span>``."""
    iife = _extract_iife(SCRIPT.read_text(encoding="utf-8"))
    base_stub = DOM_STUB.split("let node = el(")[0]
    stub_tail = r"""
const first = el("span", [], {}, "Version: ");
const second = el("span", [], {}, "Free, Pro, & Team");
first.nextSibling = second;
first.nextElementSibling = second;
const root = el("div", [first, second], { id: "root" });
global.document = {
  querySelector: () => root,
  querySelectorAll: () => [],
  styleSheets: [],
  body: { children: [root] },
};
"""
    harness = tmp_path / "harness.js"
    harness.write_text(
        base_stub + stub_tail + "\nconsole.log(" + iife + ");\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", str(harness)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tree = json.loads(proc.stdout.strip())
    first_capture = (tree.get("children") or [])[0]
    assert first_capture.get("text") == "Version:"
    assert first_capture.get("wsAfter") is True, first_capture


def test_capture_preserves_authored_media_units_and_fit(tmp_path: Path) -> None:
    if not shutil.which('node'):
        pytest.skip('node required')
    iife = _extract_iife(SCRIPT.read_text())
    stub = DOM_STUB + r'''
const findImage = (n) => n.tagName === 'IMG' ? n : n.children.map(findImage).find(Boolean);
const image = findImage(root);
const authored = {'width':'100%','height':'100%','object-fit':'contain','object-position':'20% 50%'};
image.style = {length:4, getPropertyValue:(p)=>authored[p] || '', getPropertyPriority:(p)=>p === 'object-fit' ? 'important' : ''};
global.getComputedStyle = (_el) => ({display:'block', position:'static',
    getPropertyValue:(p)=> p === 'width' ? '65.3281px' : p === 'height' ? '135.75px' : authored[p] || ''});
'''
    proc = subprocess.run(['node', '-e', stub + '\nconsole.log(' + iife + ');'],
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    image = _find(json.loads(proc.stdout), 'img')
    assert image is not None
    assert image['authoredMediaStyles'] == {'width':'100%', 'height':'100%', 'object-fit':'contain', 'object-position':'20% 50%'}
    assert image['styles']['object-fit'] == 'contain'
    assert image['authoredMediaPriorities'] == {'object-fit': 'important'}

    # Exercise the actual capture -> reconciled structure -> forensic generator
    # path, rather than only supplying the new metadata directly to a renderer.
    ref = tmp_path / 'ref'
    ref.mkdir()
    tree = {'tag': 'body', 'children': [{'tag': 'section', 'class': 'hero', 'children': [json.loads(proc.stdout)]}]}
    (ref / 'structure.json').write_text(json.dumps(tree))
    (ref / 'revealed.json').write_text('[]')
    (ref / 'section-map.json').write_text(json.dumps({'sections': [{'index': 0, 'tag': 'section', 'cls': 'hero'}]}))
    (ref / 'generation-plan.json').write_text(json.dumps({'forensicPreservation': {'strategy': 'ref-derived-jsx-with-local-css'}}))
    (ref / 'css').mkdir()
    (ref / 'css' / 'main.css').write_text('img{object-fit:cover}')
    merge = subprocess.run(['python3', str(REPO / 'scripts/extract/_reconcile_spec_targets.py'),
                            'merge', str(ref), str(ref / 'revealed.json')],
                           capture_output=True, text=True, timeout=15)
    assert merge.returncode == 0, merge.stderr
    merged_image = _find(json.loads((ref / 'structure.merged.json').read_text()), 'img')
    assert merged_image is not None
    assert merged_image['authoredMediaStyles'] == image['authoredMediaStyles']
    impl = tmp_path / 'impl'
    generated = subprocess.run(['bash', str(REPO / 'skills/visual-debug/scripts/scaffold-to-jsx.sh'), str(ref), str(impl)],
                               capture_output=True, text=True, timeout=30)
    assert generated.returncode == 0, generated.stderr
    output = ''.join(p.read_text() for p in (impl / 'src').rglob('*.tsx'))
    assert 'width: "100%"' in output and 'height: "100%"' in output
    assert 'objectFit: "contain"' in output
    assert 'element.style.setProperty("object-fit", "contain", "important")' in output
