"""Loading-order evidence stays bounded and cannot award motion fidelity."""
from __future__ import annotations

import copy
from typing import Any

from ui_clone.fast.load_lifecycle import MAX_ROWS, MAX_STRING, summarize_timeline


def timeline() -> dict[str, Any]:
    return {
        "schemaVersion": 1, "observedUntilMs": 1500, "selfStopped": False,
        "sampleIntervalMs": 100, "coordinateSpace": "document", "layoutShiftStatus": "unsupported",
        "nodes": [{"nodeIndex": 0, "selector": "#cards", "firstObservedMs": 100}],
        "insertions": [{"nodeIndex": 0, "observedMs": 100, "sequence": 1, "batch": 1}],
        "geometryChanges": [{"nodeIndex": 0, "observedMs": 400, "previousSampleMs": 300,
                             "before": {"y": 200}, "after": {"y": 480}}],
        "milestones": [{"kind": "window-load", "observedMs": 20, "sequence": 0}],
        "layoutShifts": [], "truncated": [], "limits": {"nodes": 128},
    }


def test_timeline_retains_order_and_position_without_awarding_acceptance() -> None:
    raw = timeline()
    previous = copy.deepcopy(raw)
    report = summarize_timeline(raw)
    assert raw == previous
    assert report["diagnosticOnly"] and not report["acceptanceEligible"]
    assert report["nodes"][0]["rawIndex"] == 0
    assert report["insertions"][0]["sequence"] == 1
    assert report["geometryChanges"][0]["previousSampleMs"] == 300
    assert report["geometryChanges"][0]["after"]["y"] == 480
    assert report["layoutShiftStatus"] == "unsupported"
    assert report["layoutShiftsCount"] == 0
    assert "pass" not in report and "complete" not in report


def test_timeline_reports_old_absent_malformed_and_short_observation() -> None:
    assert summarize_timeline(None)["status"] == "not-recorded"
    assert summarize_timeline([])["status"] == "invalid"
    raw = timeline()
    del raw["geometryChanges"]
    raw["selfStopped"] = True
    raw["insertions"] = "unavailable"
    raw["nodes"] = [None]
    report = summarize_timeline(raw)
    assert report["status"] == "partial"
    assert report["missingFields"] == ["geometryChanges"]
    assert report["invalidFields"] == ["insertions"]
    assert report["nodes"] == [{"rawIndex": 0, "invalidEntry": True}]


def test_timeline_exposes_probe_limits_and_summary_truncation() -> None:
    raw = timeline()
    raw["nodes"] = [{"selector": "x" * 2000, "nested": {"name": "y" * 2000}}] * 100
    raw["truncated"] = ["nodes", "mutationCandidates"]
    report = summarize_timeline(raw)
    assert report["nodesCount"] == 100 and report["nodesTruncated"]
    assert len(report["nodes"]) == MAX_ROWS
    assert len(report["nodes"][0]["selector"]) == MAX_STRING
    assert report["nodes"][0]["valuesTruncated"]
    assert report["probeTruncated"] == ["nodes", "mutationCandidates"]
    assert len(raw["nodes"][0]["selector"]) == 2000


def test_probe_limits_dom_observations_and_geometry_changes() -> None:
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which("node") is None:
        pytest.skip("node not available")
    probe = Path(__file__).resolve().parents[1] / "skills/ui-reverse-engineering/scripts/probes/load-lifecycle.js"
    script = r"""
const fs=require('fs');let now=0,tick,mutate;
global.performance={now:()=>now};
global.setInterval=fn=>{tick=fn;return 1};global.clearInterval=()=>{};global.setTimeout=()=>1;
global.MutationObserver=class{constructor(fn){mutate=fn}observe(){}disconnect(){}};
global.CSS={escape:s=>s};global.innerWidth=1440;global.innerHeight=900;
global.document={documentElement:{},body:null,readyState:'loading'};
const node=(id)=>({nodeType:1,tagName:'ARTICLE',id,classList:[],isConnected:true,
getBoundingClientRect:()=>({left:0,top:now,right:100,bottom:now+50,width:100,height:50})});
eval(fs.readFileSync(process.argv[1],'utf8'));
const first=node('first'),second=node('second');
now=10;mutate([{addedNodes:[first]}]);now=20;mutate([{addedNodes:[second]}]);now=100;tick();
now=110;mutate([{addedNodes:Array.from({length:200},(_,i)=>node('extra'+i))}]);
for(let i=2;i<6;i++){now=i*100;tick()}
console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));
"""
    result = subprocess.run(["node", "-e", script, str(probe)], capture_output=True,
                            text=True, check=True, timeout=10)
    data = json.loads(result.stdout)["lifecycleTimeline"]
    assert data["nodes"][0]["firstObservedMs"] == 10
    assert data["nodes"][1]["firstObservedMs"] == 20
    assert data["insertions"][0]["sequence"] < data["insertions"][1]["sequence"]
    assert len(data["nodes"]) == data["limits"]["nodes"] == 128
    assert len(data["geometryChanges"]) == data["limits"]["geometryChanges"] == 256
    assert data["truncated"] == ["nodes", "geometryChanges"]
    assert data["layoutShiftStatus"] == "unsupported"
    assert data["geometryChanges"][0]["previousSampleMs"] == 100
    assert data["geometryChanges"][0]["observedMs"] == 200


def test_recon_summary_exposes_loading_order_and_missing_probe_coverage(tmp_path: Any) -> None:
    from ui_clone.fast.recon import summarize_load_lifecycle

    raw = {"schemaVersion": 1, "observedUntilMs": 1800, "scanLimited": False,
           "hasTransientOverlay": False, "overlays": [], "lifecycleTimeline": timeline()}
    current = summarize_load_lifecycle(raw, tmp_path / "load-lifecycle.json")
    assert current["lifecycleTimeline"]["geometryChangesCount"] == 1
    assert not current["lifecycleTimeline"]["acceptanceEligible"]
    del raw["lifecycleTimeline"]
    legacy = summarize_load_lifecycle(raw, tmp_path / "legacy.json")
    assert legacy["lifecycleTimeline"]["status"] == "not-recorded"


def test_native_layout_shift_accepts_text_node_source() -> None:
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which("node") is None:
        pytest.skip("node not available")
    probe = Path(__file__).resolve().parents[1] / "skills/ui-reverse-engineering/scripts/probes/load-lifecycle.js"
    script = r"""
const fs=require('fs');let shift;
global.performance={now:()=>100};
global.setInterval=()=>1;global.clearInterval=()=>{};global.setTimeout=()=>1;
global.MutationObserver=class{observe(){}disconnect(){}};
global.PerformanceObserver=class{static supportedEntryTypes=['layout-shift'];constructor(fn){shift=fn}observe(){}disconnect(){}};
global.CSS={escape:s=>s};global.innerWidth=1440;global.innerHeight=900;
global.document={documentElement:{},body:null};
eval(fs.readFileSync(process.argv[1],'utf8'));
shift({getEntries:()=>[{startTime:120,value:.02,hadRecentInput:false,sources:[{
 node:{nodeType:3,parentElement:{nodeType:1,tagName:'ARTICLE',id:'cards',classList:[]}},
 previousRect:{toJSON:()=>({x:0,y:200,width:100,height:50})},
 currentRect:{toJSON:()=>({x:0,y:400,width:100,height:50})}}]}]});
console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));
"""
    result = subprocess.run(["node", "-e", script, str(probe)], capture_output=True,
                            text=True, check=True, timeout=10)
    data = json.loads(result.stdout)["lifecycleTimeline"]
    source = data["layoutShifts"][0]["sources"][0]
    assert source["selector"] == "#cards" and source["nodeType"] == 3
    assert source["previousRect"]["y"] == 200 and source["currentRect"]["y"] == 400
    assert data["layoutShiftStatus"] == "captured"


def test_geometry_keeps_fractional_and_tied_observations_distinct() -> None:
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which("node") is None:
        pytest.skip("node not available")
    probe = Path(__file__).resolve().parents[1] / "skills/ui-reverse-engineering/scripts/probes/load-lifecycle.js"
    script = r"""
const fs = require('node:fs');
(() => {
  let now = 0, y = 0, tick, mutate, frame;
  global.performance = {now: () => now};
  global.setInterval = fn => { tick = fn; return 1 };
  global.setTimeout = () => 1;
  global.requestAnimationFrame = fn => { frame = fn; return 1 };
  global.MutationObserver = class {constructor(fn) { mutate = fn } observe(){} disconnect(){}};
  global.CSS = {escape: s => s};
  global.document = {documentElement:{}, body:null};
  const node = id => ({nodeType:1, tagName:'ARTICLE', id, classList:[], isConnected:true,
    getBoundingClientRect: () => ({left:0, top:y, width:100, height:90})});
  eval(fs.readFileSync(process.argv[1],'utf8'));
  mutate([{addedNodes:[node('cards')]}]);
  now=503.125; frame();
  y=180; now=503.375; tick();
  mutate([{addedNodes:[node('atlas')]}]);
  y=0; frame();
  console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop().lifecycleTimeline));
})();
"""
    proc = subprocess.run(["node", "-e", script, str(probe)], capture_output=True,
                          text=True, check=True, timeout=10)
    raw = json.loads(proc.stdout)
    first, tied = summarize_timeline(raw)["geometryChanges"]
    assert first["previousSampleMs"] == 503.125
    assert first["observedMs"] == tied["previousSampleMs"] == tied["observedMs"] == 503.375
    assert first["timingResolved"] is True and tied["timingResolved"] is False
    assert first["previousSampleSequence"] < first["sequence"]
    assert first["sequence"] == tied["previousSampleSequence"] < tied["sequence"]
    assert tied["before"]["y"] == 180 and tied["after"]["y"] == 0
    assert raw["acceptanceEligible"] is False
