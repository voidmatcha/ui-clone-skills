"""Behavioral contracts for the repository-owned browser probes."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

PROBES = Path("skills/ui-reverse-engineering/scripts/probes")


def _run_node(tmp_path: Path, source: str, *args: str) -> dict[str, object]:
    harness = tmp_path / "probe-harness.js"
    harness.write_text(source, encoding="utf-8")
    result = subprocess.run(
        ["node", str(harness), *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, object], json.loads(result.stdout))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_surface_probe_instrumentation_is_idempotent_and_routes_gpu(tmp_path: Path) -> None:
    result = _run_node(
        tmp_path,
        r"""
const { instrumentGetContext, surfaceMap } = require(process.argv[2]);
class Canvas {
  constructor() { this.tagName = 'CANVAS'; this.id = 'hero:gpu'; this.parentElement = null; }
  getContext(kind) { return kind === 'webgl2' ? { kind } : null; }
  getBoundingClientRect() { return { x: 0, y: 0, left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600 }; }
  closest() { return null; }
  toDataURL() { return 'data:image/png;base64,stable'; }
}
global.HTMLCanvasElement = Canvas;
const canvas = new Canvas();
const empty = [];
global.window = {
  innerWidth: 800, innerHeight: 600, devicePixelRatio: 2,
  CSS: { supports() { return false; } },
};
global.document = {
  title: 'fixture', body: {}, styleSheets: [],
  documentElement: { classList: { contains() { return false; } } },
  querySelector() { return null; },
  querySelectorAll(selector) { return selector === 'canvas' || selector === "[id='hero:gpu']" ? [canvas] : empty; },
};
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ zIndex: '0', position: 'absolute', pointerEvents: 'none', scrollSnapType: 'none' });
instrumentGetContext();
const once = Canvas.prototype.getContext;
instrumentGetContext();
canvas.getContext('webgl2');
const report = surfaceMap();
process.stdout.write(JSON.stringify({
  wrapperStable: once === Canvas.prototype.getContext,
  surface: report.surfaces[0].surface,
  route: report.surfaces[0].route,
  gpuRebuild: report.routingSummary.gpuRebuild,
}));
""",
        str((PROBES / "surface-map.js").resolve()),
    )
    assert result == {
        "wrapperStable": True,
        "surface": "WEBGL2",
        "route": "gpu-rebuild",
        "gpuRebuild": ["[id='hero:gpu']"],
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_plain_blocks_are_sections_when_the_named_ones_cover_little(tmp_path: Path) -> None:
    result = _run_node(tmp_path, r"""
const { tokensProbe } = require(process.argv[2]);
const make = (tag, name, top, height, children = [], position = 'static') => {
  const node = { nodeType: 1, tagName: tag.toUpperCase(), id: '', className: name, textContent: '', children, parentElement: null, position,
    contains(other) { return other === node || children.some((child) => child.contains(other)); },
    getBoundingClientRect() { return { x: 0, y: top, top, left: 0, width: 1440, height, bottom: top + height, right: 1440 }; } };
  children.forEach((child) => { child.parentElement = node; });
  return node;
};
const run = (body, height) => {
  const all = [];
  (function walk(node) { all.push(node); node.children.forEach(walk); })(body);
  const steps = (selector) => selector.split(' > ').map((part) => part.match(/^([a-z]+)((?:\[class~='[^']+'\])*)(?::nth-of-type\((\d+)\))?$/));
  const fits = (node, parts) => {
    for (let i = parts.length - 1, at = node; i >= 0; i -= 1, at = at.parentElement) {
      if (!at || !parts[i] || at.tagName.toLowerCase() !== parts[i][1]) return false;
      const names = Array.from(parts[i][2].matchAll(/'([^']+)'/g), (match) => match[1]);
      if (!names.every((name) => at.className.split(' ').includes(name))) return false;
      if (parts[i][3] && at.parentElement.children.filter((peer) => peer.tagName === at.tagName).indexOf(at) + 1 !== Number(parts[i][3])) return false;
    }
    return true;
  };
  global.document = { body, documentElement: { scrollHeight: height }, styleSheets: [],
    querySelector: (selector) => all.find((node) => fits(node, steps(selector))) || null,
    querySelectorAll: (selector) => selector === '*' ? all : /^main > /.test(selector) ? all.filter((node) => node.tagName === 'SECTION')
      : all.filter((node) => fits(node, steps(selector))) };
  body.querySelectorAll = document.querySelectorAll;
  return tokensProbe({ minCount: 1 }).page.sections.map((row) => [row.top, row.height, document.querySelector(row.selector).getBoundingClientRect().top]);
};
global.window = { innerWidth: 1440, innerHeight: 900, devicePixelRatio: 1, scrollY: 0 };
global.location = { href: 'https://example.test/' };
global.getComputedStyle = (node) => new Proxy({}, { get: (_t, key) => key === 'position' ? node.position : '0px' });
const page = () => make('body', '', 0, 4240, [make('div', 'menu', 0, 300, [], 'fixed'), make('div', 'wrap', 0, 4240, [
  make('div', 'row', 0, 900), make('div', 'gap', 900, 40), make('div', 'row', 940, 2800), make('section', 'foot', 3740, 500)])]);
const named = make('body', '', 0, 2000, [make('section', 'a', 0, 1200), make('div', 'b', 1200, 800)]);
const short = make('body', '', 0, 900, [make('div', 'error', 0, 900)]);
process.stdout.write(JSON.stringify({ blocks: run(page(), 4240), named: run(named, 2000), short: run(short, 900) }));
""", str((PROBES / "tokens-probe.js").resolve()))
    assert result == {
        "blocks": [[0, 900, 0], [940, 2800, 940], [3740, 500, 3740]],
        "named": [[0, 1200, 0]],
        "short": [],  # An empty error page must stay without sections.
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_surface_probe_enters_open_shadow_roots(tmp_path: Path) -> None:
    result = _run_node(tmp_path, r"""
const { surfaceMap } = require(process.argv[2]);
const box = () => ({ x: 0, y: 0, left: 0, top: 0, right: 52, bottom: 52, width: 52, height: 52 });
const canvas = { tagName: 'CANVAS', id: '', className: '', parentElement: null, getBoundingClientRect: box, closest() { return null; } };
const host = { tagName: 'DOTLOTTIE-WC', id: 'smiley', className: '', parentElement: null, getBoundingClientRect: box };
const inner = { tagName: 'X-INNER', id: '', className: '', parentElement: null };
inner.shadowRoot = { querySelectorAll: (s) => s === 'canvas' ? [canvas] : [] };
host.shadowRoot = { querySelectorAll: (s) => s === '*' ? [inner] : s === 'canvas' ? [canvas] : [] };
canvas.ownerDocument = null;
global.window = { innerWidth: 800, innerHeight: 600, devicePixelRatio: 1 };
global.document = { title: '', body: {}, documentElement: { classList: { contains() { return false; } } },
  querySelector() { return null; }, querySelectorAll: (s) => s === '*' || s === "[id='smiley']" ? [host] : [] };
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ zIndex: '0', position: 'static', pointerEvents: 'auto', scrollSnapType: 'none' });
const report = surfaceMap();
process.stdout.write(JSON.stringify({ counts: report.counts.shadowCanvas,
  hosts: report.surfaces.map((row) => row.inShadowRoot), selector: report.surfaces[0].selector }));
""", str((PROBES / "surface-map.js").resolve()))
    assert result == {"counts": 2, "hosts": ["dotlottie-wc", "x-inner"], "selector": "[id='smiley'] >> canvas"}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_surface_probe_does_not_create_a_context_on_an_unused_canvas(tmp_path: Path) -> None:
    result = _run_node(
        tmp_path,
        r"""
const { instrumentGetContext, surfaceMap } = require(process.argv[2]);
let calls = 0;
class Canvas {
  constructor() { this.tagName = 'CANVAS'; this.id = 'unused'; this.parentElement = null; }
  getContext(kind) { calls += 1; return kind === '2d' ? {} : null; }
  getBoundingClientRect() { return { x: 0, y: 0, left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600 }; }
  closest() { return null; }
}
global.HTMLCanvasElement = Canvas;
const canvas = new Canvas();
global.window = { innerWidth: 800, innerHeight: 600, devicePixelRatio: 1 };
global.document = {
  title: 'unused canvas', body: {}, documentElement: { classList: { contains() { return false; } } },
  querySelector() { return null; },
  querySelectorAll(selector) { return selector === 'canvas' || selector === "[id='unused']" ? [canvas] : []; },
};
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ zIndex: '0', position: 'absolute', pointerEvents: 'none', scrollSnapType: 'none' });
instrumentGetContext();
const report = surfaceMap();
const before = calls;
canvas.getContext('webgl2');
const rejected = surfaceMap().surfaces[0].surface;
canvas.getContext('2d');
const fallback = surfaceMap().surfaces[0].surface;
process.stdout.write(JSON.stringify({ before, calls, surface: report.surfaces[0].surface,
  requestedType: report.surfaces[0].requestedType, rejected, fallback }));
""",
        str((PROBES / "surface-map.js").resolve()),
    )
    assert result == {
        "before": 0, "calls": 2, "surface": "CANVAS_UNKNOWN", "requestedType": None,
        "rejected": "CANVAS_UNKNOWN", "fallback": "CANVAS2D",
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
@pytest.mark.parametrize("class_name", ["", "shared", "transient", "named-host"])
def test_surface_probe_distinguishes_canvases_in_separate_sections(tmp_path: Path, class_name: str) -> None:
    result = _run_node(tmp_path, r"""
const { surfaceMap } = require(process.argv[2]);
function element(tag, y = 0) {
  return { tagName: tag.toUpperCase(), id: '', className: '', children: [], parentElement: null,
    getContext(kind) { return kind === 'webgl2' ? {} : null; },
    getBoundingClientRect() { return { x: 20, y, left: 20, top: y, right: 820, bottom: y + 400, width: 800, height: 400 }; },
    closest() { return null; } };
}
function attach(parent, child) { parent.children.push(child); child.parentElement = parent; }
const html = element('html'), body = element('body');
html.classList = { contains() { return false; } };
attach(html, body);
const canvases = [element('canvas', 10), element('canvas', 600)];
canvases.forEach((canvas, index) => {
  canvas.className = process.argv[3] === 'transient'
    ? (index === 0 ? 'overlay is-front is-on' : 'background is-on') : process.argv[3];
  const section = element('section'); attach(body, section); attach(section, canvas);
  if (process.argv[3] === 'named-host') {
    canvas.className = '';
    section.id = index ? '' : 'portrait';
    section.className = index ? 'layer ribbon' : 'layer';
  }
});
const nodes = [html, body, ...body.children, ...canvases];
function matches(node, selector) {
  const parts = selector.split(' > ');
  let current = node;
  for (let i = parts.length - 1; i >= 0; i--) {
    if (!current) return false;
    const match = parts[i].match(/^([a-z]+)(?::nth-of-type\((\d+)\))?$/);
    if (!match || current.tagName.toLowerCase() !== match[1]) return false;
    if (match[2]) {
      const peers = current.parentElement.children.filter(peer => peer.tagName === current.tagName);
      if (peers.indexOf(current) + 1 !== Number(match[2])) return false;
    }
    current = current.parentElement;
  }
  return true;
}
global.document = { title: 'multiple surfaces', documentElement: html, body,
  querySelector() { return null; },
  querySelectorAll(selector) {
    if (selector === "[id='portrait'] > canvas") return [canvases[0]];
    if (selector === "section[class~='layer'] > canvas") return canvases;
    if (selector === "section[class~='ribbon'] > canvas") return [canvases[1]];
    if (selector.startsWith('canvas[class~=')) {
      const classes = Array.from(selector.matchAll(/\[class~='([^']+)'\]/g), match => match[1]);
      return canvases.filter(canvas => classes.every(name => canvas.className.split(/\s+/).includes(name)));
    }
    return nodes.filter(node => matches(node, selector));
  } };
nodes.forEach(node => { node.ownerDocument = document; });
global.window = { innerWidth: 1440, innerHeight: 900, devicePixelRatio: 1 };
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ zIndex: '0', position: 'absolute', pointerEvents: 'none', scrollSnapType: 'none' });
const first = surfaceMap();
canvases.forEach(canvas => { canvas.className = canvas.className.split(/\s+/).reverse().join(' '); });
const reordered = surfaceMap();
// Saved selectors must resolve after state classes disappear or change order.
canvases.forEach(canvas => { canvas.className = 'finished other-state'; });
const second = surfaceMap();
const resolves = first.surfaces.map((row, index) => document.querySelectorAll(row.selector).length === 1 && document.querySelectorAll(row.selector)[0] === canvases[index]);
const select = document.querySelectorAll;
document.querySelectorAll = function(selector) {
  return selector === second.surfaces[0].selector ? [canvases[1]] : select.call(this, selector);
};
const wrongNode = surfaceMap();
process.stdout.write(JSON.stringify({ surfaces: first.surfaces,
  stable: first.surfaces.every((row, index) => row.selector === second.surfaces[index].selector
    && row.selector === reordered.surfaces[index].selector),
  resolves, rejectsWrongNode: wrongNode.surfaces.length === 2 && wrongNode.surfaces[0].selector === null }));
""", str((PROBES / "surface-map.js").resolve()), class_name)
    rows = result["surfaces"]
    assert isinstance(rows, list)
    assert [row["id"] for row in rows] == ["canvas-0", "canvas-1"]
    assert len({row["selector"] for row in rows}) == 2
    assert [row["rect"]["y"] for row in rows] == [10, 600]
    assert result["stable"] is True
    assert result["resolves"] == [True, True]
    assert result["rejectsWrongNode"] is True
    if class_name == "transient":
        assert rows[0]["semanticAliases"] == ["canvas[class~='is-front']", "canvas[class~='overlay']"]
        assert {"selector": "canvas[class~='is-on']", "count": 2} in rows[0]["semanticAliasMatches"]
    elif class_name == "shared":
        assert rows[0]["semanticAliases"] == []
        assert rows[0]["semanticAliasMatches"] == [{"selector": "canvas[class~='shared']", "count": 2}]
    elif class_name == "named-host":
        assert rows[0]["semanticAliases"] == ["[id='portrait'] > canvas"]
        assert rows[1]["semanticAliases"] == ["section[class~='ribbon'] > canvas"]
        assert {"selector": "section[class~='layer'] > canvas", "count": 2} in rows[0]["semanticAliasMatches"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_motion_probe_instrumentation_is_idempotent_and_summarizes_inputs(tmp_path: Path) -> None:
    result = _run_node(
        tmp_path,
        r"""
const { instrumentMotion, motionSummary } = require(process.argv[2]);
const listeners = [];
const target = { addEventListener(type) { listeners.push(type); } };
global.window = Object.assign(target, {
  innerWidth: 1000, innerHeight: 700, devicePixelRatio: 1,
  requestAnimationFrame(callback) { callback(0); return 1; },
  gsapVersions: ['3.12'],
});
global.document = Object.assign({}, target, {
  body: {}, styleSheets: [],
  querySelector() { return null; }, querySelectorAll() { return []; },
  getAnimations() { return []; },
});
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ transitionDuration: '0s', animationTimeline: 'auto' });
instrumentMotion();
const trace = window.__uiCloneMotionTrace;
instrumentMotion();
window.addEventListener('scroll', () => {}, { passive: true });
window.requestAnimationFrame(() => {});
const summary = motionSummary();
process.stdout.write(JSON.stringify({
  sameTrace: trace === window.__uiCloneMotionTrace,
  instrumented: summary.instrumented,
  animationStack: summary.animationStack,
  gsapVersion: summary.libraries.gsap,
  drivers: summary.inputDrivers,
  observers: summary.counts.intersectionObservers,
  rafCalls: window.__uiCloneMotionTrace.animationFrames,
}));
""",
        str((PROBES / "motion-probe.js").resolve()),
    )
    assert result == {
        "sameTrace": True,
        "instrumented": True,
        "animationStack": ["gsap"],
        "gsapVersion": "3.12 (bundled)",
        "drivers": ["scroll"],
        "observers": 0,
        "rafCalls": 1,
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_motion_probe_detects_bundled_lenis_without_instance(tmp_path: Path) -> None:
    """Regression: a bundled Lenis (no window.lenis) was summarized as no smooth scroll."""
    result = _run_node(
        tmp_path,
        r"""
const { motionSummary } = require(process.argv[2]);
const target = { addEventListener() {} };
global.window = Object.assign(target, {
  innerWidth: 1440, innerHeight: 900, devicePixelRatio: 1,
  requestAnimationFrame(callback) { callback(0); return 1; },
  lenisVersion: '1.3.17',
});
global.document = Object.assign({}, target, {
  body: {}, styleSheets: [],
  documentElement: { classList: { contains: (name) => name === 'lenis' } },
  querySelector() { return null; }, querySelectorAll() { return []; },
  getAnimations() { return []; },
});
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ transitionDuration: '0s', animationTimeline: 'auto' });
const summary = motionSummary();
process.stdout.write(JSON.stringify({
  smooth: summary.hasSmoothScroll,
  stack: summary.animationStack,
  lenis: summary.libraries.Lenis,
}));
""",
        str((PROBES / "motion-probe.js").resolve()),
    )
    assert result == {"smooth": True, "stack": ["Lenis"], "lenis": "1.3.17 (bundled)"}


_IO_TRACE_HARNESS = r"""
const { instrumentMotion, motionProbe } = require(process.argv[2]);
global.location = { href: 'about:blank' };
const mode = process.argv[3];
const assert = require('node:assert/strict');
const listeners = new Map(), pending = new Set();
let disconnects = 0;
let clock = 100;
global.performance = { now() { return clock++; } };
const document = global.document = { addEventListener(type, callback) { listeners.set(type, callback); } };
class NativeMutationObserver {
  constructor(callback) { this.callback = callback; this.records = []; }
  observe(node, options) {
    if (mode === 'probe-error') throw new Error('Probe setup failed');
    assert.equal(node, document);
    assert.equal(options.attributeOldValue, undefined);
    pending.add(this);
  }
  takeRecords() { const records = this.records; this.records = []; return records; }
  disconnect() { disconnects++; pending.delete(this); }
}
const mutate = target => {
  for (const observer of pending) observer.records.push({ target, type: 'attributes', attributeName: 'class', oldValue: 'must not leak' });
};
let ctorTarget, receiverGood = true, argumentGood = true;
class NativeObserver {
  static marker = 'native static';
  constructor(callback, options = {}) {
    if (typeof callback !== 'function') throw new TypeError('Expected callback');
    ctorTarget = new.target;
    this.callback = callback;
    this.root = options.root || null;
    this.rootMargin = options.rootMargin || '0px 0px 0px 0px';
    const threshold = options.threshold;
    this.thresholds = Array.isArray(threshold) ? [...threshold].sort((a,b) => a-b) : [threshold || 0];
  }
  observe(target) {
    if (!(this instanceof NativeObserver) || !target?.tagName) throw new TypeError('Invalid observe');
    this.lastArguments = Array.from(arguments);
    return 77;
  }
  deliver(entries) { return this.callback.call(this, entries, this); }
}
const window = global.window = { IntersectionObserver: NativeObserver, MutationObserver: NativeMutationObserver,
  requestAnimationFrame() { return 1; }, addEventListener() {} };
const target = () => ({ tagName: 'LI', className: 'label', id: '' });
const label = target(), otherLabel = target(), artwork = { tagName: 'DIV', className: 'artwork', id: '' };
const rect = { x: 12, y: 50, width: 100, height: 20 };
const entry = node => ({ target: node, time: 8, intersectionRatio: .5, isIntersecting: true,
  boundingClientRect: rect, rootBounds: { x: 0, y: 0, width: 320, height: 220 }, intersectionRect: rect });
instrumentMotion();
const first = window.IntersectionObserver;
instrumentMotion();
assert.equal(window.IntersectionObserver, first);
assert.equal(first.marker, 'native static');
assert.throws(() => first(() => {}), TypeError);
assert.throws(() => new first(null), TypeError);
const reads = { root: 0, rootMargin: 0, threshold: 0 };
const options = Object.fromEntries(Object.keys(reads).map(key => [key, null]));
for (const key of Object.keys(reads)) Object.defineProperty(options, key, { get() {
  reads[key]++;
  if (reads[key] > 1) throw new Error('Caller getter read twice');
  return key === 'root' ? label : key === 'rootMargin' ? '0px 0px -20% 0px' : [.5, 0];
} });
const thrown = new Error('Page callback failed');
let watcher, expectedEntries, calls = 0;
class ChildObserver extends window.IntersectionObserver {}
watcher = new ChildObserver(function(entries, observer) {
  calls++;
  receiverGood &&= this === watcher;
  argumentGood &&= entries === expectedEntries && observer === watcher && arguments.length === 2;
  const count = mode === 'bounds' ? 40 : 1;
  for (let i=0; i<count; i++) mutate(artwork);
  if (mode === 'throw') throw thrown;
  return 'native callback return';
}, options);
assert.equal(ctorTarget, ChildObserver);
assert.ok(watcher instanceof ChildObserver && watcher instanceof first && watcher instanceof NativeObserver);
assert.equal(watcher.observe(label, 'extra'), 77);
assert.deepEqual(watcher.lastArguments, [label, 'extra']);
watcher.observe(otherLabel);
watcher.observe(label);
assert.throws(() => watcher.observe(null), TypeError);
const trace = window.__uiCloneMotionTrace;
if (mode === 'bounds') {
  for (let i=0; i<68; i++) watcher.observe(target());
  const longTarget = {tagName:'DIV',id:'x'.repeat(1000)};
  watcher.observe(longTarget);
  for (let i=0; i<130; i++) {
    expectedEntries = Array.from({length:i === 0 ? 60 : i === 1 ? 152 : 40}, () => entry(longTarget));
    watcher.deliver(expectedEntries);
  }
  for (let i=0; i<32; i++) new first(() => {}, {threshold:Array.from({length:40}, (_,i)=>i/40)});
} else {
  expectedEntries = [entry(label), entry(otherLabel)];
  if (mode === 'throw') assert.throws(() => watcher.deliver(expectedEntries), error => error === thrown);
  else assert.equal(watcher.deliver(expectedEntries), 'native callback return');
  listeners.get('transitionrun')({ isTrusted: true, type: 'transitionrun', target: artwork,
    propertyName: 'opacity', timeStamp: 200 });
}
assert.equal(pending.size, 0);
const exposed = motionProbe();
assert.equal(exposed.intersectionTrace, trace.intersectionTrace);
assert.equal(exposed.intersectionObservers, trace.intersectionObservers);
assert.equal(exposed.notes.some(note => note.includes('intersectionTrace.dropped')),
  mode === 'bounds' || mode === 'probe-error');
process.stdout.write(JSON.stringify({ trace, reads, calls, receiverGood, argumentGood, disconnects }));
"""


def _intersection_trace(tmp_path: Path, mode: str) -> dict[str, object]:
    return _run_node(
        tmp_path, _IO_TRACE_HARNESS, str((PROBES / "motion-probe.js").resolve()), mode,
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_io_trace_keeps_distinct_observed_and_changed_elements(tmp_path: Path) -> None:
    result = _intersection_trace(tmp_path, "normal")
    assert result["reads"] == {"root": 1, "rootMargin": 1, "threshold": 1}
    assert result["receiverGood"] and result["argumentGood"]
    trace = cast(dict, result["trace"])
    row = trace["intersectionObservers"][0]
    assert row["options"] == {
        "root": "li[class~='label']", "rootMargin": "0px 0px -20% 0px", "threshold": [0, .5],
    }
    assert row["targets"] == ["li[class~='label']", "li[class~='label']"]
    first, second = row["targetRecords"]
    assert first["id"] != second["id"]
    delivery = row["deliveries"][0]
    one, two = delivery["entries"]
    assert [one["id"], two["id"]] == [first["id"], second["id"]]
    assert one["timeMs"] == 8 < delivery["deliveredMs"] < delivery["endedMs"]
    assert one["ratio"] == .5 and one["isIntersecting"]
    assert one["box"] == {"x": 12, "y": 50, "width": 100, "height": 20}
    assert one["rootBounds"] == {"x": 0, "y": 0, "width": 320, "height": 220}
    mutation = delivery["synchronousMutations"][0]
    assert mutation["attribute"] == "class" and mutation["target"] == "div[class~='artwork']"
    assert mutation["id"] not in (first["id"], second["id"])
    assert trace["starts"]["events"][0]["id"] == mutation["id"]
    assert delivery["mutationScope"] == "synchronous callback batch; association is not causal"
    assert delivery["mutationStatus"] == "observed" and not delivery["callbackThrew"]
    assert result["disconnects"] == 1
    assert trace["mutationObservers"] == 0
    assert "must not leak" not in json.dumps(trace)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_io_trace_keeps_callback_errors_and_disconnects_private_probe(tmp_path: Path) -> None:
    result = _intersection_trace(tmp_path, "throw")
    trace = cast(dict, result["trace"])
    delivery = trace["intersectionObservers"][0]["deliveries"][0]
    assert result["calls"] == 1 and result["disconnects"] == 1
    assert delivery["callbackThrew"] and delivery["mutationStatus"] == "observed"
    assert delivery["synchronousMutations"]
    assert result["receiverGood"] and result["argumentGood"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_io_probe_error_cannot_prevent_the_page_callback(tmp_path: Path) -> None:
    result = _intersection_trace(tmp_path, "probe-error")
    trace = cast(dict, result["trace"])
    assert result["calls"] == 1 and result["disconnects"] == 1
    assert trace["intersectionTrace"]["dropped"]["errors"] == 1
    delivery = trace["intersectionObservers"][0]["deliveries"][0]
    assert not delivery["callbackThrew"]
    assert delivery["mutationStatus"] == "unavailable"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_io_trace_limits_do_not_change_callback_delivery(tmp_path: Path) -> None:
    result = _intersection_trace(tmp_path, "bounds")
    trace = cast(dict, result["trace"])
    limits = trace["intersectionTrace"]["limits"]
    dropped = trace["intersectionTrace"]["dropped"]
    assert result["calls"] == 130 and result["disconnects"] == 128
    assert result["receiverGood"] and result["argumentGood"]
    assert len(trace["intersectionObservers"]) == limits["observers"] == 32
    row = trace["intersectionObservers"][0]
    assert len(row["targets"]) == len(row["targetRecords"]) == limits["targets"] == 64
    assert len(row["deliveries"]) == limits["deliveries"] == 128
    lengths = [len(d["entries"]) for d in row["deliveries"]]
    assert lengths[:2] == [60, limits["entries"]] == [60, 128]
    assert sum(lengths) == limits["totalEntries"] == trace["intersectionTrace"]["entryCount"] == 4096
    assert lengths[-1] == 0
    assert all(len(d["synchronousMutations"]) == limits["mutations"] == 32 for d in row["deliveries"])
    assert dropped["observers"] == 1 and dropped["targets"] == 7 and dropped["deliveries"] == 2
    assert dropped["entries"] == 60 + 152 + 126 * 40 - 4096
    assert dropped["mutations"] == 1024
    assert dropped["thresholds"] == 31 * 8
    assert dropped["strings"] > 0
    assert all(len(entry["target"]) == limits["string"]
               for delivery in row["deliveries"] for entry in delivery["entries"])
    assert dropped["errors"] == 0
