"""A pending webfont must not defer a diagnostic screenshot until its load event."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from base64 import b64decode
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ENCODER_DRIVER = r"""
import {timedViewport} from './scripts/extract/timed-viewport.mjs'
import assert from 'node:assert/strict'
const bytes = Buffer.from('89504e470d0a1a0a0000000d494844520000001000000010', 'hex')
const encoders = []
let detached = 0
const page = {context:()=>({newCDPSession:async()=>({
  async send(command, options) {
    assert.equal(command, 'Page.captureScreenshot')
    assert.equal(options.format, 'png')
    assert.equal(options.fromSurface, true)
    assert.equal(options.captureBeyondViewport, false)
    encoders.push(options.optimizeForSpeed)
    return {data: bytes.toString('base64')}
  },
  async detach(){ detached++ }
})})}
for (const options of [undefined, {optimizeForSpeed:false}]) {
  const recorder = await timedViewport(page, options)
  try {
    assert.deepEqual(await recorder.capture(), bytes)
    assert.deepEqual(await recorder.capture(), bytes)
  } finally { await recorder.close() }
}
assert.deepEqual(encoders,[true,true,false,false])
assert.equal(detached,2)
"""


def test_png_encoder_is_fixed_for_the_recorder() -> None:
    if not shutil.which("node"):
        pytest.skip("Node is required")
    subprocess.run(
        ["node", "--input-type=module", "-e", ENCODER_DRIVER],
        cwd=ROOT, timeout=10, check=True,
    )


DRIVER = r"""
import {chromium} from 'playwright-core'
import {timedViewport} from './scripts/extract/timed-viewport.mjs'
const browser = await chromium.launch({executablePath: process.env.BROWSER})
try {
  const page = await browser.newPage({viewport:{width:420,height:260},deviceScaleFactor:1})
  let start, finish
  const pending = new Promise(resolve=>{start=resolve})
  const release = new Promise(resolve=>{finish=resolve})
  await page.route('https://fixture.test/**',async route=>{
    if(route.request().resourceType()==='font'){
      start(); await release; return route.abort()
    }
    return route.fulfill({contentType:'text/html',body:`<style>
      @font-face{font-family:probe;src:url(/waiting.woff2)}
      body{background:#174063;width:900px;height:1700px;font:28px probe}
      i{position:absolute;left:100px;top:600px;width:420px;height:260px;background:navy}
    </style>Headline<i></i>`})
  })
  const recorder = await timedViewport(page)
  try{
    await page.goto('https://fixture.test/',{waitUntil:'domcontentloaded'})
    await pending
    // A font request can arrive before the first compositor surface exists.
    // Wait for the fixture to paint while keeping the network barrier closed.
    await page.waitForFunction(()=>(()=>performance.getEntriesByName('first-paint','paint').length>0)(),null,{timeout:5000})
    await page.evaluate(()=>(()=>window.scrollTo(100,600))())
    const before = await page.evaluate(()=>(()=>document.fonts.status)())
    const bytes = await recorder.capture()
    const loading = await page.evaluate(()=>(()=>document.fonts.status)())
    finish()
    await page.evaluate(()=>(()=>document.fonts.ready.then(()=>true))())
    const ready = await page.evaluate(()=>(()=>document.fonts.status)())
    console.log(JSON.stringify({before,loading,ready,png:bytes.toString('base64')}))
  }finally{
    finish()
    await recorder.close()
  }
}finally{await browser.close()}
"""


def test_capture_retains_font_pending_state_and_viewport() -> None:
    browser = os.environ.get("UI_CLONE_CHROMIUM_PATH") or os.environ.get(
        "AGENT_BROWSER_EXECUTABLE_PATH"
    )
    if not browser or not Path(browser).is_file() or not shutil.which("node"):
        pytest.skip("A local Chromium and Node are required")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", DRIVER],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "BROWSER": browser},
    )
    assert proc.returncode == 0, proc.stderr[-500:]
    result = json.loads(proc.stdout)
    with Image.open(BytesIO(b64decode(result.pop("png")))) as frame:
        assert frame.size == (420, 260)
        assert frame.convert("RGB").getcolors() == [(420 * 260, (0, 0, 128))]
    assert result == dict(before="loading", loading="loading", ready="loaded")


def _node(body: str) -> None:
    if not shutil.which("node"):
        pytest.skip("Node is required")
    script = """
import assert from 'node:assert/strict';
import {readAt,timedViewport} from './scripts/extract/timed-viewport.mjs';
const png=Buffer.alloc(24);
png.writeUInt32BE(0x89504e47); png.writeUInt32BE(0x0d0a1a0a,4);
const valid={data:png.toString('base64')};
const never=()=>new Promise(()=>{});
const page=session=>({context:()=>({newCDPSession:async()=>session})});
""" + body
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT, text=True, capture_output=True, timeout=3,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_read_at_preserves_late_clock_and_has_a_host_deadline() -> None:
    _node("""
let reads=0, queries=0;
const clock={now:()=>650,read:label=>{reads++;return {label,ms:651}}};
const probe={evaluate:(fn,ms)=>{queries++;return fn(clock,ms)}};
const result=await readAt(probe,500);
assert.deepEqual(result.before,{label:'before',ms:651});
assert.ok(result.beforeRead>=0);
assert.equal(queries,1);
assert.equal(reads,1);
await assert.rejects(readAt({evaluate:never},1,20),/timed out/);
await assert.rejects(readAt(probe,-1),/budget/);
clock.now=()=>NaN;
await assert.rejects(readAt(probe,50),/origin/);
assert.equal(reads,1);
""")


def test_capture_and_close_success_leave_no_deadline_timers() -> None:
    _node("""
let calls=0,detached=0;
const recorder=await timedViewport(page({send:async(method,options)=>{
  calls++; assert.equal(method,'Page.captureScreenshot');
  assert.equal(options.optimizeForSpeed,true); return valid;
},detach:async()=>{detached++;}}));
assert.deepEqual(await recorder.capture(),png);
await recorder.close(); await recorder.close();
assert.equal(calls,1); assert.equal(detached,1);
""")


def test_sized_viewport_uses_the_current_document_origin_for_each_capture() -> None:
    _node("""
const calls=[];
const origins=[{pageX:14,pageY:600,scale:1},{pageX:0,pageY:640,scale:2}];
const sized=page({send:async(method,options)=>{
  if(method==='Page.getLayoutMetrics') return {visualViewport:origins.shift()};
  assert.equal(method,'Page.captureScreenshot');
  assert.equal(options.captureBeyondViewport,false);
  calls.push(options.clip);
  return valid;
},detach:async()=>{}});
sized.viewportSize=()=>({width:321,height:220});
const recorder=await timedViewport(sized);
await recorder.capture(); await recorder.capture(); await recorder.close();
assert.deepEqual(calls,[
  {x:14,y:600,width:321,height:220,scale:1},
  {x:0,y:640,width:161,height:110,scale:2},
]);
""")


def test_expired_layout_read_cannot_start_a_late_screenshot() -> None:
    _node("""
let release,shots=0;
const sized=page({send:method=>{
  if(method==='Page.getLayoutMetrics') return new Promise(resolve=>{release=resolve;});
  shots++; return valid;
},detach:async()=>{}});
sized.viewportSize=()=>({width:320,height:220});
const recorder=await timedViewport(sized,{timeoutMs:20});
await assert.rejects(recorder.capture(),/capture timed out/);
release({visualViewport:{pageX:0,pageY:0,scale:1}});
await recorder.close();
assert.equal(shots,0);
""")


def test_capture_timeout_poisons_session_and_bounds_hanging_detach() -> None:
    _node("""
let calls=0,detached=0;
const recorder=await timedViewport(page({send:()=>{calls++;return never();},
  detach:()=>{detached++;return never();}}),{timeoutMs:20});
await assert.rejects(recorder.capture(),/capture timed out/);
await assert.rejects(recorder.capture(),/closed/);
await assert.rejects(recorder.close(),/detach timed out/);
assert.equal(calls,1); assert.equal(detached,1);
""")


def test_late_capture_rejection_remains_handled() -> None:
    _node("""
let rejectLate;
const recorder=await timedViewport(page({send:()=>new Promise((_,reject)=>{rejectLate=reject;}),
  detach:async()=>{}}),{timeoutMs:20});
await assert.rejects(recorder.capture(),/capture timed out/);
rejectLate(new Error('late transport failure'));
await recorder.close();
await new Promise(resolve=>setTimeout(resolve,10));
""")


def test_original_capture_error_survives_cleanup_failure() -> None:
    _node("""
const original=new Error('original capture failure');
const cleanup=new Error('detach failure');
const recorder=await timedViewport(page({send:async()=>{throw original;},
  detach:async()=>{throw cleanup;}}),{timeoutMs:20});
await assert.rejects(recorder.capture(),error=>error===original);
await assert.rejects(recorder.close(),error=>error===cleanup);
""")


def test_close_cancels_pending_capture_and_rejects_late_frame() -> None:
    _node("""
let complete;
const recorder=await timedViewport(page({send:()=>new Promise(resolve=>{complete=resolve;}),
  detach:async()=>{}}),{timeoutMs:50});
const capture=recorder.capture();
await Promise.resolve(); await Promise.resolve();
const rejected=assert.rejects(capture,/closed/);
await recorder.close(); await rejected;
complete(valid);
await assert.rejects(recorder.capture(),/closed/);
""")


def test_overlapping_capture_is_rejected_without_second_request() -> None:
    _node("""
let calls=0,complete;
const recorder=await timedViewport(page({send:()=>{calls++;return new Promise(resolve=>{complete=resolve;});},
  detach:async()=>{}}),{timeoutMs:50});
const first=recorder.capture();
await assert.rejects(recorder.capture(),/in progress/);
complete(valid); assert.deepEqual(await first,png);
assert.equal(calls,1); await recorder.close();
""")


def test_session_creation_timeout_detaches_late_session() -> None:
    _node("""
let complete,detached=0;
const opening=timedViewport({context:()=>({newCDPSession:()=>new Promise(resolve=>{complete=resolve;})})},
  {timeoutMs:20});
await assert.rejects(opening,/session timed out/);
complete({detach:()=>{detached++;return never();}});
await new Promise(resolve=>setTimeout(resolve,40));
assert.equal(detached,1);
""")


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "true", "2147483648"])
def test_invalid_timeout_is_rejected_before_opening_session(value: str) -> None:
    _node(f"""
let opened=0;
await assert.rejects(timedViewport({{context:()=>{{opened++;throw Error('unexpected');}}}},
  {{timeoutMs:{value}}}),/timeoutMs/);
assert.equal(opened,0);
""")


def test_capture_options_and_invalid_frame_are_preserved() -> None:
    _node("""
let calls=0;
const recorder=await timedViewport(page({send:async(_,options)=>{
  calls++; assert.equal(options.optimizeForSpeed,false); return {data:'invalid'};
},detach:async()=>{}}),{optimizeForSpeed:false});
await assert.rejects(recorder.capture(),/Missing Chromium PNG frame/);
assert.equal(calls,1); await recorder.close();
""")


def test_original_session_error_is_preserved() -> None:
    _node("""
const original=new Error('original session failure');
await assert.rejects(timedViewport({context:()=>({newCDPSession:async()=>{throw original;}})}),
  error=>error===original);
""")
