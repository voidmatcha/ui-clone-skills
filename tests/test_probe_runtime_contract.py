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
  querySelectorAll(selector) { return selector === 'canvas' ? [canvas] : empty; },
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
        "drivers": ["scroll"],
        "observers": 0,
        "rafCalls": 1,
    }
