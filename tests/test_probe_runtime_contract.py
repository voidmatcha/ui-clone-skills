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
def test_surface_probe_does_not_create_a_context_on_an_unused_canvas(tmp_path: Path) -> None:
    result = _run_node(
        tmp_path,
        r"""
const { instrumentGetContext, surfaceMap } = require(process.argv[2]);
let calls = 0;
class Canvas {
  constructor() { this.tagName = 'CANVAS'; this.id = 'unused'; this.parentElement = null; }
  getContext() { calls += 1; return {}; }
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
process.stdout.write(JSON.stringify({ calls, surface: report.surfaces[0].surface, requestedType: report.surfaces[0].requestedType }));
""",
        str((PROBES / "surface-map.js").resolve()),
    )
    assert result == {"calls": 0, "surface": "CANVAS_UNKNOWN", "requestedType": None}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
@pytest.mark.parametrize("class_name", ["", "shared"])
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
canvases.forEach(canvas => { canvas.className = process.argv[3]; const section = element('section'); attach(body, section); attach(section, canvas); });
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
    if (selector === "canvas[class~='shared']") return canvases;
    return nodes.filter(node => matches(node, selector));
  } };
nodes.forEach(node => { node.ownerDocument = document; });
global.window = { innerWidth: 1440, innerHeight: 900, devicePixelRatio: 1 };
global.location = { href: 'https://example.test/' };
global.getComputedStyle = () => ({ zIndex: '0', position: 'absolute', pointerEvents: 'none', scrollSnapType: 'none' });
const first = surfaceMap(), second = surfaceMap();
process.stdout.write(JSON.stringify({ surfaces: first.surfaces,
  stable: JSON.stringify(first.surfaces) === JSON.stringify(second.surfaces),
  resolves: first.surfaces.map((row, index) => document.querySelectorAll(row.selector).length === 1 && document.querySelectorAll(row.selector)[0] === canvases[index]) }));
""", str((PROBES / "surface-map.js").resolve()), class_name)
    rows = result["surfaces"]
    assert isinstance(rows, list)
    assert [row["id"] for row in rows] == ["canvas-0", "canvas-1"]
    assert len({row["selector"] for row in rows}) == 2
    assert [row["rect"]["y"] for row in rows] == [10, 600]
    assert result["stable"] is True
    assert result["resolves"] == [True, True]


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
