"""Standalone PNG recorder preserves payload/timing and fails closed on gaps in evidence."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RECORDER = ROOT / "scripts/verify/lib/record_cdp_png.mjs"

HARNESS = r"""
import {recordPng} from RECORDER;
import {readFile, writeFile} from 'node:fs/promises';
const [base, mode] = process.argv.slice(2);
const png = (await readFile(base+'/input.png')).toString('base64');
const calls = [], controller = new AbortController();
let listener, freeChecks=0;
const frame=(t, n=1, extra={})=>({method:'Page.screencastFrame',sessionId:'attached',
 params:{sessionId:n,data:png,metadata:{timestamp:t,monotonicTimestamp:t-900,
 deviceWidth:3,deviceHeight:2,pageScaleFactor:1,scrollOffsetX:0,scrollOffsetY:0,offsetTop:0},...extra}});
const emit = m => listener?.(m);
const connection = {
 pageEndpointId:mode==='wrong-endpoint'?'another':null,
 onEvent(fn){listener=fn;return()=>{listener=null}},
 async send(method,params,session){
  calls.push({method,params,session});
  if(method==='Target.getTargetInfo')return{targetInfo:{targetId:mode==='wrong-target'?'other':'wanted',type:'page'}};
  if(method==='Target.attachToTarget')return{sessionId:'attached'};
  if(method==='Page.getFrameTree')return{frameTree:{frame:{id:'main'}}};
  if(method==='Runtime.evaluate')return{result:{value:{visibility:'visible',url:'http://test/'}}};
  if(method==='Page.startScreencast'){
   if(mode==='start-timeout')throw Error('CDP command timeout: Page.startScreencast');
   if(mode!=='no-frame')queueMicrotask(()=>emit(frame(1000)));
  }
  if(method==='Page.stopScreencast'&&mode==='drain-stop')emit(frame(1000.4,8));
  if(method==='Page.stopScreencast'&&mode.startsWith('rejected-'))emit(frame(1000.5,5));
  if(method==='Page.screencastFrameAck'&&mode==='exact-budget'&&params.sessionId===1)emit(frame(1000.1,2));
  return{};
 },
 close(){calls.push({method:'close'})}
};
const receipt=await recordPng({endpoint:'ws://127.0.0.1:1234/devtools/browser/test',targetId:'wanted',
 out:base+'/out',durationMs:mode==='stop-file'?300:60,setupTimeoutMs:80,maxFrames:mode==='overflow'?2:600,
 maxBytes:mode==='bytes'?150:['exact-budget','rejected-budget'].includes(mode)?2*Buffer.from(png,'base64').length:268435456,minFreeBytes:1024,
 readyFile:base+'/ready.json',stopFile:base+'/stop',signal:controller.signal,
 allowNavigation:mode.startsWith('allowed-navigation')}, {
 connection,
 freeBytes:async()=>mode==='disk'&&++freeChecks>2?0:1e10,
 onReady(){
  if(mode==='irregular'){
   emit(frame(999,9)); // foreign-session data must not enter the manifest.
  }
  if(mode==='irregular-valid'){
   emit({...frame(500,9),sessionId:'foreign'});
   emit(frame(1000.0163,2));emit(frame(1000.0163,3));emit(frame(1000.2,4));
  }else if(mode.startsWith('rejected-')){
    emit(frame(1000.1,2));
    if(mode==='rejected-clock')emit(frame(999,3));
    else emit(frame(1000.2,3,{data:Buffer.alloc(1024).toString('base64')}));
    emit(frame(1000.3,4));
  }else if(mode==='overflow'){emit(frame(1000.01,2));emit(frame(1000.02,3))}
  else if(mode==='bytes'||mode==='disk')emit(frame(1000.01,2));
  else if(mode==='missing-time')emit(frame(undefined,2));
  else if(mode==='bad-png')emit(frame(1000.01,2,{data:Buffer.from('not png').toString('base64')}));
  else if(mode==='hidden')emit({method:'Page.screencastVisibilityChanged',sessionId:'attached',params:{visible:false}});
  else if(mode==='disconnect')emit({method:'Recorder.connectionFailed',error:'socket closed'});
  else if(mode==='signal')controller.abort();
  else if(mode==='stop-file')void writeFile(base+'/stop','stop');
  else if(mode.includes('navigation')){
   emit({method:'Page.frameStartedLoading',sessionId:'attached',params:{frameId:'main'}});
   if(!mode.includes('history') && !mode.endsWith('aborted'))
    emit({method:'Page.frameNavigated',sessionId:'attached',params:{frame:{id:'main',url:'http://test/next'}}});
   if(mode.includes('history') || mode.endsWith('overlap'))
    emit({method:'Page.navigatedWithinDocument',sessionId:'attached',params:{frameId:'main'}});
   if(mode.includes('history') || mode.endsWith('aborted') || mode.endsWith('overlap'))
    emit({method:'Page.frameStoppedLoading',sessionId:'attached',params:{frameId:mode.endsWith('child')?'child':'main'}});
   if(mode==='allowed-navigation')emit({method:'Page.loadEventFired',sessionId:'attached',params:{timestamp:1000.1}});
  }
 }
});
await writeFile(base+'/calls.json',JSON.stringify(calls));
console.log(JSON.stringify(receipt));
"""


def _record(tmp_path: Path, mode: str) -> tuple[dict, list, list]:
    image = Image.new("RGB", (3, 2))
    image.putdata([(0, 1, 2), (255, 3, 4), (5, 254, 6), (7, 8, 253), (11, 15, 21), (231, 41, 29)])
    image.save(tmp_path / "input.png")
    script = tmp_path / "harness.mjs"
    script.write_text(HARNESS.replace("RECORDER", json.dumps(RECORDER.as_uri())))
    result = subprocess.run(
        ["node", str(script), str(tmp_path), mode], capture_output=True,
        text=True, timeout=15, check=True,
    )
    receipt = json.loads(result.stdout)
    manifest = tmp_path / "out/frames.jsonl"
    rows = [json.loads(line) for line in manifest.read_text().splitlines()] if manifest.exists() else []
    return receipt, json.loads((tmp_path / "calls.json").read_text()), rows


def test_png_bytes_pixels_and_irregular_duplicate_timestamps_preserved(tmp_path: Path) -> None:
    receipt, calls, rows = _record(tmp_path, "irregular-valid")
    assert receipt["status"] == "captured"
    assert receipt["validForCanonicalComparison"] is False
    assert [row["metadata"]["timestamp"] for row in rows] == [1000, 1000.0163, 1000.0163, 1000.2]
    assert rows[2]["intervalSeconds"] == 0
    assert rows[3]["intervalSeconds"] == pytest.approx(0.1837)
    original = (tmp_path / "input.png").read_bytes()
    for row in rows:
        actual = tmp_path / "out" / row["file"]
        assert actual.read_bytes() == original
        assert row["sha256"] == hashlib.sha256(original).hexdigest()
        assert Image.open(actual).convert("RGB").tobytes() == Image.open(tmp_path / "input.png").tobytes()
        assert row["received"]["monotonicMs"] > 0
        assert row["received"]["wallTime"].endswith("Z")
    starts = [call for call in calls if call["method"] == "Page.startScreencast"]
    assert starts[0]["params"] == {"format": "png", "everyNthFrame": 1}
    assert starts[0]["session"] == "attached"
    assert len([c for c in calls if c["method"] == "Page.screencastFrameAck"]) == 4
    assert receipt["receivedFrames"] == receipt["retainedFrames"] == receipt["acknowledgedFrames"] == 4
    assert (tmp_path / "ready.json").exists()


@pytest.mark.parametrize("mode", [
    "irregular", "overflow", "bytes", "disk", "missing-time", "bad-png", "hidden",
    "disconnect", "signal", "navigation", "allowed-navigation-stalled", "no-frame",
    "navigation-history", "allowed-navigation-history-child", "allowed-navigation-aborted", "allowed-navigation-overlap",
    "start-timeout", "wrong-target", "wrong-endpoint",
])
def test_fail_closed_retains_partial_evidence_and_closes_connection(tmp_path: Path, mode: str) -> None:
    receipt, calls, rows = _record(tmp_path, mode)
    assert receipt["status"] == "failed"
    assert receipt["error"]
    assert receipt["validForCanonicalComparison"] is False
    assert calls[-1]["method"] == "close"
    assert len(rows) == receipt["retainedFrames"]
    if any(c["method"] == "Page.startScreencast" for c in calls):
        assert any(c["method"] == "Page.stopScreencast" for c in calls)
    else:
        assert not rows
    if mode == "start-timeout":
        assert any(c["method"] == "Target.detachFromTarget" for c in calls)
    if mode in ("irregular", "missing-time"):
        assert receipt["rejectedFrameTiming"] == {
            "index": 2,
            "previousTimestamp": 1000,
            "timestamp": 999 if mode == "irregular" else None,
            "reason": "regression" if mode == "irregular" else "missing-or-invalid",
        }


@pytest.mark.parametrize("mode", ["allowed-navigation", "allowed-navigation-history", "drain-stop", "stop-file"])
def test_explicit_navigation_stop_and_drain(tmp_path: Path, mode: str) -> None:
    receipt, _, rows = _record(tmp_path, mode)
    assert receipt["status"] == "captured"
    if mode == "allowed-navigation":
        assert len(receipt["navigationEvents"]) == 1
    if mode == "allowed-navigation-history":
        assert receipt["sameDocumentStops"] == 1
        assert receipt["navigationEvents"] == []
    if mode == "drain-stop":
        assert len(rows) == 2
        assert rows[-1]["metadata"]["timestamp"] == 1000.4
    if mode == "stop-file":
        assert receipt["stopReason"] == "stop-file"


@pytest.mark.parametrize("mode", ["rejected-clock", "rejected-budget"])
def test_failed_recorder_drains_only_the_admitted_prefix(tmp_path: Path, mode: str) -> None:
    receipt, calls, rows = _record(tmp_path, mode)
    assert receipt["status"] == "failed"
    assert receipt["stopReason"] == "frame-rejected"
    assert receipt["receivedFrames"] == 5
    assert [row["index"] for row in rows] == [1, 2]
    assert receipt["retainedFrames"] == receipt["acknowledgedFrames"] == 2
    assert receipt["firstRejectedFrame"] == 3
    assert receipt["framesAfterFailure"] == 2
    assert [c["params"]["sessionId"] for c in calls if c["method"] == "Page.screencastFrameAck"] == [1, 2]
    if mode == "rejected-clock":
        assert receipt["rejectedFrameTiming"]["index"] == 3
    else:
        assert "byte" in receipt["error"]


def test_byte_budget_counts_a_frame_once_while_ack_is_pending(tmp_path: Path) -> None:
    receipt, _, rows = _record(tmp_path, "exact-budget")
    assert receipt["status"] == "captured"
    assert len(rows) == receipt["acknowledgedFrames"] == 2
    assert receipt["retainedBytes"] == receipt["options"]["maxBytes"]


def test_cli_rejects_remote_endpoint_without_creating_output(tmp_path: Path) -> None:
    result = subprocess.run(
        ["node", str(RECORDER), "--endpoint", "ws://example.com/devtools/browser/test",
         "--target-id", "wanted", "--out", str(tmp_path / "out")],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2
    assert "loopback" in result.stderr
    assert not (tmp_path / "out").exists()
