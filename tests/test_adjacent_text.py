"""Exercise the actual scroll evaluator and replay on an inert HTML parse."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_scroll_snapshot_recovers_text_boundaries_without_creating_markup() -> None:
    if not os.getenv("UI_CLONE_CHROMIUM_PATH"):
        pytest.skip("Set UI_CLONE_CHROMIUM_PATH for the captured text browser test")
    program = r"""
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {restoreAdjacentText} from './scripts/extract/restore-adjacent-text.mjs';
const capture = fs.readFileSync('./scripts/extract/capture-scroll-eval.js','utf8');
const browser = await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try {
  const page = await browser.newPage();
  await page.setContent('<!doctype html><main><button class="counter"><svg></svg><i style="left: 12.5%"></i></button></main>');
  await page.evaluate(() => (() => {
    const button = document.querySelector('button');
    button.before('one', ' two');
    button.lastChild.before('Book of finds', ' · ', '0', '/', '33');
    button.append('x', '', '<img>');
  })());
  const record = async () => {
    let result = await page.evaluate(capture);
    for (let i=0; i<10 && result.continuationRequired; i++) result = await page.evaluate(capture);
    return result.stops[0];
  };
  const stop = await record();
  assert.equal(stop.adjacentTextRuns.entries.length, 3);
  assert.equal(stop.adjacentTextRuns.truncated, false);
  const run = stop.adjacentTextRuns.entries[1];
  assert.deepEqual(run.parts,['Book of finds',' · ','0','/','33']);
  assert.deepEqual(run.parentPath,[1,0,0]);
  assert.equal(run.gap,1);
  const result = await page.evaluate(`(() => {
    const snapshot = ${JSON.stringify(stop)};
    const restore = ${restoreAdjacentText.toString()};
    const parse = () => new DOMParser().parseFromString(snapshot.outerHTML,'text/html').documentElement;
    const root = parse(), button = root.querySelector('button'), before = button.textContent;
    const evidence = snapshot.adjacentTextRuns;
    const restored = restore(root,evidence);
    const repeated = restore(root,evidence);
    const geometry = snapshot.inlinePercentageGeometry.entries.find(e=>e.tagName==='I');
    const target = geometry.nodePath.reduce((element, index)=>element.childNodes[index], root);
    const rejected = [];
    for (const alter of [
      (r,e)=>r.querySelector('button').setAttribute('class','other'),
      (r,e)=>r.querySelector('button').lastChild.data='stale',
      (r,e)=>e.entries.push(e.entries[1]),
      (r,e)=>e.entries[2].parentPath=[1,99],
      (r,e)=>e.truncated=true,
    ]) {
      const r=parse(), e=structuredClone(evidence);
      alter(r,e);
      try {restore(r,e);rejected.push(false)}
      catch {rejected.push(r.querySelector('main').childNodes.length===2 && r.querySelector('button').childNodes.length===4)}
    }
    return {restored,repeated,rejected,unchanged:button.textContent===before,
      nodes:Array.from(button.childNodes,n=>n.tagName||n.data),
      geometry:target===root.querySelector('i'),source:document.querySelector('button').childNodes.length};
  })()`);
  assert.deepEqual(result, {restored:3,repeated:0,rejected:[true,true,true,true,true],unchanged:true,
    nodes:['svg',...run.parts,'I','x','','<img>'],geometry:true,source:10});
  await page.evaluate(() => (() => {document.querySelector('button').append('x'.repeat(70000),'y')})());
  const limited = await record();
  assert.equal(limited.adjacentTextRuns.truncated,true);
  assert.ok(JSON.stringify(limited.adjacentTextRuns).length<65536);
} finally {
  await browser.close();
}
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", program], cwd=ROOT,
        text=True, capture_output=True, timeout=45,
    )
    assert result.returncode == 0, result.stderr
