"""Trusted wheel replay preserves its input history and missing response evidence."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node")
def test_wheel_receipt_times_share_the_first_listener_origin() -> None:
    code = """
    import {onInputClock} from './scripts/extract/input-wheel.mjs';
    const events = [
      {type:'wheel',ms:50,eventMs:30,priorFrameMs:32,checkedAfterMs:2},
      {type:'wheel',ms:88,eventMs:70,priorFrameMs:null},
      {type:'scroll',ms:49,y:62},
    ];
    const translated = events.map(event => onInputClock(event,50));
    console.log(JSON.stringify({events,translated}));
    """
    result = subprocess.run(
        ["node", "--input-type=module", "-e", code], cwd=ROOT, capture_output=True, text=True,
        timeout=10, check=True,
    )
    data = json.loads(result.stdout)
    first, second, scroll = data["translated"]
    assert data["events"][0]["priorFrameMs"] == 32
    assert (first["ms"], first["eventMs"], first["priorFrameMs"]) == (0, -20, -18)
    assert first["checkedAfterMs"] == 2
    assert first["priorFrameFromStartMs"] == 32
    assert second["ms"] == 38 and second["priorFrameMs"] is None
    assert scroll == {"type": "scroll", "ms": -1, "y": 62}


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node")
def test_ambiguous_wheel_receipts_never_pair_dispatches_or_feed_replay() -> None:
    code = """
    import assert from 'node:assert/strict';
    import {matchWheelReceipts} from './scripts/extract/input-wheel.mjs';
    const planned = [25,50,100,150,100].map((deltaY,i)=>({ms:30*i,deltaY}));
    const events = planned.map((e,i)=>({...e,ms:e.ms+60,trusted:true,deltaMode:0,priorFrameMs:40+i*33}));
    function check(received, sent=planned) {
      const deliveries = sent.map(row=>({...row}));
      const original = JSON.stringify(received);
      const match = matchWheelReceipts(planned, deliveries, received);
      assert.equal(JSON.stringify(received),original);
      assert.equal(match.received,received.length);
      assert.equal(match.dispatched,deliveries.length);
      assert.equal(match.requested,planned.length);
      if(match.paired) {
        assert.deepEqual(deliveries.map(d=>d.frameMs), [0,33,66,99,132]);
        assert.deepEqual(match.issues,[]);
      } else {
        assert.ok(match.issues.length);
        assert.ok(deliveries.every(d=>d.frameMs===null));
      }
      return match.paired;
    }
    assert.ok(check(events));
    const merged = [...events.slice(0,2),{...events[2],deltaY:250},events[4]];
    assert.ok(!check(merged));
    assert.ok(!check([]));
    assert.ok(!check(events,planned.slice(1)));
    for(const defect of [{ms:90},{ms:89},{ms:NaN},{trusted:false},{deltaMode:1},{deltaY:250}]){
      assert.ok(!check(events.map((e,i)=>i===2?{...e,...defect}:e)));
    }
    """
    subprocess.run(
        ["node", "--input-type=module", "-e", code], cwd=ROOT, timeout=10, check=True,
    )


@pytest.fixture(scope="module")
def recordings(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    candidates = [
        os.getenv("UI_CLONE_CHROMIUM_PATH"),
        os.getenv("AGENT_BROWSER_EXECUTABLE_PATH"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    executable = next((p for p in candidates if p and Path(p).is_file()), None)
    if not executable or not shutil.which("node"):
        pytest.skip("A local Chromium and Node are required")
    out = tmp_path_factory.mktemp("input-wheel")
    harness = r"""
import {chromium} from 'playwright-core';
import {pathToFileURL} from 'node:url';
const {recordWheel}=await import(pathToFileURL(process.env.WHEEL_MODULE));
const browser=await chromium.launch({executablePath:process.env.WHEEL_BROWSER});
const results={},options={selector:'#target',width:800,height:600,startPx:0,endPx:500,durationMs:240,readyWaitMs:0};
try{
 for(const variant of ['healthy','replay','blocked','replaced','still','hidden','isolated','nested','gallery','masked','lost']){
  const page=await browser.newPage({viewport:{width:800,height:600}});
  await page.setContent(`<!doctype html><style>body{margin:0;height:2500px}#target{position:absolute;top:700px;width:220px;height:120px;background:blue;opacity:.1;transition:opacity 180ms linear}#target.active{opacity:1}</style><div id="target">Target</div>`);
  await page.evaluate(variant=>(()=>{
    addEventListener('scroll',()=>{if(variant!=='still')document.querySelector('#target')?.classList.toggle('active',scrollY>200)});
    if(variant==='hidden'){const el=document.querySelector('#target');el.style.visibility='hidden';addEventListener('scroll',()=>{if(scrollY>200)el.style.visibility='visible'})}
    if(variant==='nested'){
      const pane=document.createElement('div');pane.id='scroll-owner';pane.style.cssText='position:fixed;inset:0;overflow-y:auto';
      const spacer=document.createElement('div');spacer.style.height='2500px';pane.append(spacer,document.querySelector('#target'));document.body.append(pane);
    }
    if(variant==='blocked')addEventListener('wheel',e=>e.preventDefault(),{passive:false});
    if(variant==='lost'){
      let index=0;
      addEventListener('wheel',e=>{if(++index===3)e.stopImmediatePropagation()},{capture:true,passive:true});
    }
    if(variant==='gallery'||variant==='masked'){
      const wall=document.createElement('div'),target=document.querySelector('#target');
      wall.style.cssText='position:fixed;inset:0';
      if(variant==='masked')wall.style.opacity='0';
      target.style.top='280px';wall.append(target);document.body.append(wall);
      wall.addEventListener('wheel',event=>{
        event.preventDefault();
        wall.style.transform='translate(32px,-128px)';
      },{passive:false});
    }
    if(variant==='replaced')addEventListener('wheel',()=>document.querySelector('#target')?.remove(),{once:true});
  })(),variant);
  if(variant==='replay' && !results.healthy.receiptMatch?.paired){
    results.replay={status:'missing',issues:results.healthy.issues};
    await page.close();
    continue;
  }
  const inputs=variant==='replay'?results.healthy.inputs:['isolated','gallery','masked'].includes(variant)?[{ms:0,deltaY:500}]:null;
  // Require 21 distinct trusted receipts on ordinary playback. At 30 ms
  // spacing a short renderer stall can merge adjacent events. Keep that
  // dense schedule for the independent lost-receipt control.
  const ordinary=['healthy','replay','blocked','still','hidden'].includes(variant);
  const settings=ordinary?{...options,durationMs:720}:options;
  results[variant]=await recordWheel(page,settings,variant==='replay'?'b':'a',process.env.WHEEL_OUT+'/'+variant,inputs);
  results[variant].observers=await page.evaluate(()=>(()=>Object.keys(window).filter(k=>k.startsWith('__uiCloneWheel_')).length)());
  if(variant==='healthy'){
    try{await recordWheel(page,settings,'a',process.env.WHEEL_OUT+'/'+variant,null)}catch(error){results.overwrite=error.message}
  }
  await page.close();
 }
 for(const [name,inputs]of Object.entries({invalid:[{ms:3,deltaY:1}],duplicate:[{ms:0,deltaY:1},{ms:0,deltaY:2}]})){
  try{await recordWheel(null,options,'a',process.env.WHEEL_OUT+'/invalid-'+name,inputs)}catch(error){results[name]=error.message}
 }
}finally{await browser.close()}
process.stdout.write(JSON.stringify(results));
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", harness],
        cwd=ROOT,
        env={
            **os.environ,
            "WHEEL_MODULE": str(ROOT / "scripts/extract/input-wheel.mjs"),
            "WHEEL_BROWSER": executable,
            "WHEEL_OUT": str(out),
        },
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, Any], json.loads(result.stdout))


def _delivery_evidence(row: dict[str, Any]) -> dict[str, Any]:
    """Expose the native clocks on CI failures without dumping the full recording."""
    return {
        "issues": row["issues"],
        "frameGapMs": row.get("maxFrameGapMs"),
        "plannedMs": [e["ms"] for e in row.get("plannedInputs", [])],
        "dispatchMs": [round(e["dispatchMs"], 1) for e in row.get("deliveries", [])],
        "received": [(round(e["ms"], 1), e["deltaY"]) for e in row.get("inputs", [])],
    }


def test_native_wheel_records_trusted_history_and_three_legs(recordings: dict[str, Any]) -> None:
    row = recordings["healthy"]
    assert row["status"] == "observed", _delivery_evidence(row)
    assert row["diagnosticOnly"] and row["driver"] == "native-wheel"
    assert len(row["inputs"]) == len(row["plannedInputs"]) == 21
    assert [p["ms"] for p in row["plannedInputs"][:7]] == list(range(0, 361, 60))
    assert 0 < row["frameIntervalMs"] <= 100
    assert len(row["deliveries"]) == 21
    sent = [d["dispatchMs"] for d in row["deliveries"]]
    assert sent == sorted(set(sent))
    events = [e for e in row["events"] if e["type"] == "wheel"]
    received = [e["ms"] for e in events]
    assert received == sorted(set(received)) == [i["ms"] for i in row["inputs"]]
    # Distinct trusted receipts can share the same preceding renderer frame.
    frames = [d["frameMs"] for d in row["deliveries"]]
    assert events[0]["priorFrameMs"] <= 0
    assert frames == [e["priorFrameFromStartMs"] - events[0]["priorFrameFromStartMs"] for e in events]
    assert all(e["priorFrameMs"] == e["priorFrameFromStartMs"] - row["inputOriginMs"] for e in events)
    assert frames[0] == 0 < frames[-1] and frames == sorted(frames)
    assert all(d["ackDurationMs"] >= 0 for d in row["deliveries"])
    assert all(isinstance(e["eventMs"], int | float) for e in row["events"] if e["type"] == "wheel")
    assert row["inputs"][0]["ms"] == 0
    assert all(row["coverage"].values())
    assert row["scrollObserved"] and row["motionObserved"]
    assert row["samples"][0]["ms"] == 0
    assert row["maxFrameGapMs"] <= 100
    assert all(abs(f["top"] + f["y"] - f["documentTop"]) < 1e-6 for f in row["samples"])
    assert any(e["type"] == "first-change" for e in row["events"])
    assert all(e["trusted"] and e["deltaMode"] == 0 for e in row["events"] if e["type"] == "wheel")


def test_actual_reference_inputs_can_be_replayed(recordings: dict[str, Any]) -> None:
    row = recordings["replay"]
    assert row["status"] == "observed", _delivery_evidence(row)
    assert row["side"] == "b" and row["receiptMatch"]["paired"]
    assert row["observers"] == 0
    assert row["plannedInputs"] == recordings["healthy"]["inputs"]
    assert [f["deltaY"] for f in row["inputs"]] == [f["deltaY"] for f in row["plannedInputs"]]
    assert row["maxDeliveryErrorMs"] <= 100


def test_lost_input_keeps_raw_frames_without_shifted_pairs(recordings: dict[str, Any]) -> None:
    row = recordings["lost"]
    assert [p["ms"] for p in row["plannedInputs"][:7]] == list(range(0, 181, 30))
    assert row["status"] == "unmeasurable" and not row["receiptMatch"]["paired"]
    assert row["receiptMatch"]["requested"] == row["receiptMatch"]["dispatched"] == 21
    assert 0 < row["receiptMatch"]["received"] == len(row["inputs"]) < 21
    assert all(d["frameMs"] is None for d in row["deliveries"])
    assert row["maxDeliveryErrorMs"] is None and row["observers"] == 0
    assert any(e.get("priorFrameFromStartMs") is not None for e in row["events"])


def test_blocked_wheel_and_replaced_target_stay_unmeasurable(recordings: dict[str, Any]) -> None:
    blocked = recordings["blocked"]
    assert blocked["status"] == "unmeasurable"
    assert not blocked["scrollObserved"]
    assert len(blocked["inputs"]) == 21
    assert all(e["defaultPrevented"] for e in blocked["events"] if e["type"] == "wheel")
    replaced = recordings["replaced"]
    assert replaced["status"] == "unmeasurable"
    assert any("replaced" in item for item in replaced["issues"])
    assert all(
        recordings[k]["observers"] == 0
        for k in ("healthy", "blocked", "replaced", "still")
    )


def test_gallery_pan_is_separate_from_native_scroll(recordings: dict[str, Any]) -> None:
    row = recordings["gallery"]
    (event,) = [e for e in row["events"] if e["type"] == "wheel"]
    assert event["trusted"] and event["cancelable"] and event["defaultPrevented"]
    assert event["checkedAfterMs"] >= 0 and event["ms"] == 0
    assert not row["scrollObserved"] and row["status"] == "unmeasurable"
    assert row["observers"] == 0 and not row["scrollEvents"]
    detail = row["stationaryWindowSubject"]
    assert detail["diagnosticOnly"] and not detail["acceptanceEligible"]
    assert detail["observed"] > 0 and detail["baselineMs"] <= event["eventMs"]
    assert (detail["maxAbsLeftPx"], detail["maxAbsTopPx"]) == (32, 128)
    assert recordings["masked"]["stationaryWindowSubject"] is None
    ordinary = recordings["isolated"]
    assert ordinary["stationaryWindowSubject"] is None
    assert all(e["defaultPrevented"] is False for e in ordinary["events"] if e["type"] == "wheel")


def test_static_target_does_not_borrow_scroll_motion(recordings: dict[str, Any]) -> None:
    row = recordings["still"]
    assert row["scrollObserved"] and not row["motionObserved"]
    assert row["status"] == "observed", row["issues"]


def test_overwrite_and_invalid_input_are_rejected(recordings: dict[str, Any]) -> None:
    assert "overwrite" in recordings["overwrite"]
    assert "zero" in recordings["invalid"]
    assert "schedule" in recordings["duplicate"]


def test_initial_hidden_subject_must_reveal(recordings: dict[str, Any]) -> None:
    capture = recordings["hidden"]
    assert capture["status"] == "observed"
    assert not capture["samples"][0]["displayed"]
    assert capture["samples"][-1]["displayed"]


def test_single_wheel_records_preroll_independently(recordings: dict[str, Any]) -> None:
    row = recordings["isolated"]
    (wheel,) = [e for e in row["events"] if e["type"] == "wheel"]
    assert wheel["ms"] == 0 and wheel["trusted"]
    assert row["eventClockSamples"][0]["ms"] < wheel["eventMs"]
    assert row["eventClockSamples"][-1]["y"] == 500
    assert row["samples"][0]["ms"] == 0
    assert "eventClockSamples" not in recordings["healthy"]


def test_scroll_event_observations_preserve_native_owner(recordings: dict[str, Any]) -> None:
    ordinary = recordings["isolated"]
    assert ordinary["scrollEvents"] and not ordinary["scrollEventsTruncated"]
    assert all(e["owner"]["kind"] == "document" for e in ordinary["scrollEvents"])
    assert all(isinstance(e["eventMs"], int | float) for e in ordinary["scrollEvents"])
    assert ordinary["scrollEvents"][-1]["y"] == ordinary["scrollEvents"][-1]["windowY"] == 500
    nested = recordings["nested"]
    assert nested["status"] == "unmeasurable" and not nested["scrollObserved"]
    assert any(h.get("id") == "scroll-owner" for h in nested["scrollOwnerHints"])
    events = [e for e in nested["scrollEvents"] if e["owner"].get("id") == "scroll-owner"]
    assert events and max(e["y"] for e in events) > 0
    assert all(e["windowY"] == 0 for e in events)
    assert nested["observers"] == 0


def test_wheel_timestamp_collisions_preserve_changed_samples() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js unavailable")
    # Repeated timestamps before and after the impulse were observed in native traces.
    subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            """
import assert from 'node:assert/strict';
import {compactWheelSamples} from './scripts/extract/input-wheel.mjs';
const a={ms:-227.39999997615814,y:0,opacity:1}, b={ms:326,y:640,opacity:1};
const input=[a,{...a},b,{...b},{...b},{...b,ms:327}];
const out=compactWheelSamples(input);
assert.deepEqual(out.samples,[a,b,{...b,ms:327}]);
assert.deepEqual(out.repeatedIndices,[1,3,4]);
assert.deepEqual(out.issues,[]);
assert.equal(input.length,6);
for(const changed of [{y:1},{opacity:0},{hidden:true},{ms:a.ms-1},{ms:NaN}]){
  const rows=[a,{...a,...changed},b];
  const result=compactWheelSamples(rows);
  assert.deepEqual(result.samples,rows);
  assert.ok(result.issues.length);
}
assert.deepEqual(compactWheelSamples([{ms:1,y:0},{ms:1,y:0}]).samples,[{ms:1,y:0}]);
""",
        ],
        cwd=ROOT,
        check=True,
        timeout=15,
    )
