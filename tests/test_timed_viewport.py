"""A pending webfont must not defer a diagnostic screenshot until its load event."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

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
    return route.fulfill({contentType:'text/html',body:'<style>@font-face{font-family:probe;src:url(/waiting.woff2)}body{background:#174063;height:1700px;font:28px probe}</style>Headline'})
  })
  const recorder = await timedViewport(page)
  try{
    await page.goto('https://fixture.test/',{waitUntil:'domcontentloaded'})
    await pending
    // A font request can arrive before the first compositor surface exists.
    // Wait for the fixture to paint while keeping the network barrier closed.
    await page.waitForFunction(()=>(()=>performance.getEntriesByName('first-paint','paint').length>0)(),null,{timeout:5000})
    const before = await page.evaluate(()=>(()=>document.fonts.status)())
    const bytes = await recorder.capture()
    const loading = await page.evaluate(()=>(()=>document.fonts.status)())
    finish()
    await page.evaluate(()=>(()=>document.fonts.ready.then(()=>true))())
    const ready = await page.evaluate(()=>(()=>document.fonts.status)())
    console.log(JSON.stringify({before,loading,ready,width:bytes.readUInt32BE(16),height:bytes.readUInt32BE(20)}))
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
    assert json.loads(proc.stdout) == dict(
        before="loading", loading="loading", ready="loaded", width=420, height=260,
    )
