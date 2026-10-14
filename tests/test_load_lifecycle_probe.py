from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROBE = Path(__file__).resolve().parents[1] / "skills/ui-reverse-engineering/scripts/probes/load-lifecycle.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.parametrize("exit_kind", ["removed", "hidden", "slide", "persistent", "late-content"])
def test_preload_keeps_ephemeral_markup_and_rejects_persistent_hero(exit_kind: str) -> None:
    # Run the shipped probe, not a Python reconstruction of its classifier.
    harness = r"""
const fs = require('fs');
let tick, mutation, clock = 0;
global.performance = { now: () => clock };
global.setInterval = fn => { tick = fn; return 1; };
global.clearInterval = () => {};
global.setTimeout = () => 1;
global.MutationObserver = class {
  constructor(fn) { mutation = fn; }
  observe() {} disconnect() {}
};
global.innerWidth = 1440; global.innerHeight = 900;
global.CSS = { escape: value => value };
const overlay = {
  id: '', nodeType: 1, tagName: 'DIV', classList: ['fruit-loader'], isConnected: true,
  attributes: [{name:'class', value:'fruit-loader'}],
  childNodes: [{nodeType:1, tagName:'svg', attributes:[], childNodes:[]},
    {nodeType:1, tagName:'script', attributes:[], childNodes:[]}],
  getBoundingClientRect: () => ({left: 0, top: 0, right: 1440,
    bottom: process.argv[2] === 'slide' && clock >= 500 ? 0 : 900}),
};
let display = 'block';
global.getComputedStyle = () => ({position:'fixed', display, visibility:'visible',
  opacity:'1', transform:'none', zIndex:'10000'});
let nodes = [];
global.document = {documentElement: {}, body: {}, createTreeWalker: () => {
  let i = 0; return {nextNode: () => nodes[i++] || null};
}};
eval(fs.readFileSync(process.argv[1], 'utf8'));
if (process.argv[2] === 'late-content') overlay.childNodes = [];
clock = 100; nodes = [overlay]; mutation(); tick();
if (process.argv[2] === 'late-content') {
  clock = 200; overlay.childNodes.push({nodeType:1, tagName:'svg', attributes:[], childNodes:[]});
  mutation(); tick();
}
clock = 500;
if (process.argv[2] === 'removed') { overlay.isConnected = false; nodes = []; }
if (process.argv[2] === 'hidden') display = 'none';
tick();
console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));
"""
    result = subprocess.run(["node", "-e", harness, str(PROBE), exit_kind],
                            capture_output=True, text=True, check=True, timeout=10)
    evidence = json.loads(result.stdout)
    persistent = exit_kind in {"persistent", "late-content"}
    assert evidence["hasTransientOverlay"] is (not persistent)
    overlay = evidence["overlays"][0]
    assert overlay["selector"] == "div.fruit-loader"
    assert overlay["firstSeenMs"] == 100
    assert overlay["exitMs"] == (None if persistent else 500)
    assert "<svg>" in overlay["markup"]
    assert "<script>" not in overlay["markup"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.parametrize("exit_ms,self_stop", [(20000, True), (12500, False)])
def test_stop_freezes_the_observation_window(exit_ms: int, self_stop: bool) -> None:
    harness = r"""
const fs = require('fs');
let tick, autoStop, clock = 0, display = 'none', nodes = [];
global.performance = { now: () => clock };
global.setInterval = fn => { tick = fn; return 1; };
global.clearInterval = () => {};
global.setTimeout = fn => { autoStop = fn; return 1; };
global.MutationObserver = class { constructor(fn) { this.changed = fn; } observe() {} disconnect() {} };
global.innerWidth = 1440; global.innerHeight = 900;
global.CSS = { escape: value => value };
const overlay = { id: 'loader', nodeType: 1, tagName: 'DIV', classList: [],
  attributes: [], childNodes: [], isConnected: true,
  getBoundingClientRect: () => ({ left: 0, top: 0, right: 1440, bottom: 900 }) };
global.getComputedStyle = () => ({ position: 'fixed', display, visibility: 'visible',
  opacity: '1', transform: 'none', zIndex: '1' });
global.document = { documentElement: {}, body: {}, createTreeWalker: () => {
  let i = 0; return { nextNode: () => nodes[i++] || null }; } };
eval(fs.readFileSync(process.argv[1], 'utf8'));
clock = 1000; display = 'block'; nodes = [overlay]; tick();
if (process.argv[3] === 'auto') { clock = 15000; autoStop(); clock = 20000; display = 'none'; tick(); clock = 29000; }
else { clock = Number(process.argv[2]); display = 'none'; tick(); clock = 13000; }
const first = global.__uiCloneLoadLifecycle.stop();
const second = global.__uiCloneLoadLifecycle.stop();
console.log(JSON.stringify({ first, second }));
"""
    result = subprocess.run(["node", "-e", harness, str(PROBE), str(exit_ms),
                             "auto" if self_stop else "manual"],
                            capture_output=True, text=True, check=True, timeout=10)
    records = json.loads(result.stdout)
    first = records["first"]
    assert records["second"] == first
    assert first["selfStopped"] is self_stop
    assert first["observedUntilMs"] == (15000 if self_stop else 13000)
    assert first["hasTransientOverlay"] is (not self_stop)
    assert first["overlays"][0]["exitMs"] == (None if self_stop else 12500)
