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


RETURNS_HARNESS = r"""
const fs = require('fs');
let tick, mutation, autoStop, clock = 0;
global.performance = { now: () => clock };
global.setInterval = fn => { tick = fn; return 1; };
global.clearInterval = () => {};
global.setTimeout = fn => { autoStop = fn; return 1; };
global.MutationObserver = class {
  constructor(fn) { mutation = fn; } observe() {} disconnect() {}
};
global.innerWidth = 1440; global.innerHeight = 900;
global.CSS = { escape: value => value };
function makeOverlay() {
  return { id: 'loader', nodeType: 1, tagName: 'DIV', classList: [],
    attributes: [], childNodes: [], isConnected: true, display: 'block',
    visibility: 'visible', opacity: '1', inViewport: true,
    getBoundingClientRect() {
      if (!this.isConnected) throw new Error('detached layout read');
      return { left: 0, top: 0, right: 1440, bottom: this.inViewport ? 900 : 0 };
    } };
}
const overlay = makeOverlay();
let nodes = [overlay];
global.getComputedStyle = el => {
  if (!el.isConnected) throw new Error('detached style read');
  return { position: 'fixed', display: el.display, visibility: el.visibility,
    opacity: el.opacity, transform: 'none', zIndex: '1' };
};
global.document = { documentElement: {}, body: {}, createTreeWalker: () => {
  let i = 0; return { nextNode: () => nodes[i++] || null }; } };
eval(fs.readFileSync(process.argv[1], 'utf8'));
clock = 100; tick();
function sample(ms) { clock = ms; tick(); }
eval(process.argv[2]);
"""


def _post_exit_evidence(actions: str) -> dict:
    result = subprocess.run(["node", "-e", RETURNS_HARNESS, str(PROBE), actions],
                            capture_output=True, text=True, check=True, timeout=10)
    record = json.loads(result.stdout)
    assert isinstance(record, dict)
    return record


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_post_exit_tracks_same_node_return_without_rewriting_first_exit() -> None:
    evidence = _post_exit_evidence("""
overlay.display = 'none'; sample(200);
overlay.display = 'block'; sample(400); sample(500);
overlay.display = 'none'; sample(800);
console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));
""")
    row = evidence["overlays"][0]
    assert evidence["hasTransientOverlay"] is True
    assert (row["firstSeenMs"], row["lastSeenMs"], row["exitMs"]) == (100, 100, 200)
    assert (row["markup"], row["markupSamples"], row["markupSampleMs"]) == ("<div></div>", 1, 100)
    assert row["identity"]["id"] == "loader"
    assert row["postExit"] == {
        "schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
        "events": [{"ms": 200, "visible": False, "reason": "display"},
                   {"ms": 400, "visible": True, "reason": "visible"},
                   {"ms": 800, "visible": False, "reason": "display"}],
        "truncated": False, "visibleAtStop": False,
        "firstReturnMs": 400, "lastReturnMs": 400, "returnCount": 1,
        "lastSampleMs": 800, "maxGapMs": 300, "visibleSamples": 0,
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.parametrize("reconnect", [False, True])
def test_post_exit_detachment_requires_same_node_for_return(reconnect: bool) -> None:
    actions = """
overlay.isConnected = false; nodes = []; sample(200);
const replacement = makeOverlay(); nodes = [replacement]; mutation(); sample(300);
"""
    if reconnect:
        actions += "overlay.isConnected = true; nodes.push(overlay); mutation(); sample(400);"
    actions += "console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));"
    evidence = _post_exit_evidence(actions)
    original, replacement = evidence["overlays"]
    assert original["exitMs"] == 200
    assert replacement["exitMs"] is None
    assert "postExit" not in replacement
    post_exit = original["postExit"]
    assert post_exit["events"][0] == {"ms": 200, "visible": False, "reason": "detached"}
    assert post_exit["returnCount"] == int(reconnect)
    assert post_exit["firstReturnMs"] == (400 if reconnect else None)
    assert post_exit["visibleAtStop"] is reconnect


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.parametrize("property_name,value,reason", [
    ("display", "none", "display"), ("visibility", "hidden", "visibility"),
    ("opacity", "0", "opacity"), ("inViewport", False, "viewport"),
])
def test_post_exit_preserves_visibility_reason_rules(property_name: str, value: object, reason: str) -> None:
    evidence = _post_exit_evidence(
        f"overlay[{json.dumps(property_name)}] = {json.dumps(value)}; sample(200);"
        "console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));"
    )
    post_exit = evidence["overlays"][0]["postExit"]
    assert post_exit["events"] == [{"ms": 200, "visible": False, "reason": reason}]
    assert post_exit["firstReturnMs"] is None
    assert post_exit["lastReturnMs"] is None
    assert post_exit["visibleSamples"] == 0


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_post_exit_caps_events_while_retaining_return_totals_and_stop_snapshot() -> None:
    evidence = _post_exit_evidence("""
overlay.display = 'none'; sample(200);
for (let i = 1; i <= 30; i++) {
  overlay.display = i % 2 ? 'block' : 'none'; sample(200 + i * 100);
}
overlay.display = 'block'; sample(3400);
const first = global.__uiCloneLoadLifecycle.stop();
const frozen = JSON.stringify(first);
overlay.display = 'none'; sample(5000); autoStop();
console.log(JSON.stringify({ first, second: global.__uiCloneLoadLifecycle.stop(), frozen }));
""")
    assert evidence["first"] == evidence["second"] == json.loads(evidence["frozen"])
    row = evidence["first"]["overlays"][0]
    assert (row["lastSeenMs"], row["exitMs"]) == (100, 200)
    post_exit = row["postExit"]
    assert len(post_exit["events"]) == 12
    assert post_exit["events"][0] == {"ms": 200, "visible": False, "reason": "display"}
    assert post_exit["truncated"] is True
    assert post_exit["returnCount"] == 16
    assert (post_exit["firstReturnMs"], post_exit["lastReturnMs"]) == (300, 3400)
    assert post_exit["visibleAtStop"] is True
    assert post_exit["visibleSamples"] == 2
    assert post_exit["lastSampleMs"] == 3400
    assert post_exit["maxGapMs"] == 200


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_post_exit_hidden_reason_changes_reset_visible_run() -> None:
    evidence = _post_exit_evidence("""
overlay.display = 'none'; sample(200);
overlay.display = 'block'; sample(300); sample(400); sample(500);
overlay.visibility = 'hidden'; sample(600);
overlay.visibility = 'visible'; overlay.opacity = '0'; sample(700);
overlay.opacity = '1'; sample(900);
console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));
""")
    post_exit = evidence["overlays"][0]["postExit"]
    assert [event["reason"] for event in post_exit["events"]] == [
        "display", "visible", "visibility", "opacity", "visible",
    ]
    assert post_exit["returnCount"] == 2
    assert (post_exit["firstReturnMs"], post_exit["lastReturnMs"]) == (300, 900)
    assert post_exit["visibleSamples"] == 2
    assert post_exit["truncated"] is False
