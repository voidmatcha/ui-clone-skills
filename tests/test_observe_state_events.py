"""Observe real drag input without moving the observation time origin."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_node(source: str, timeout: int = 45) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['node', '--input-type=module', '-e', source], text=True,
        capture_output=True, cwd=ROOT, timeout=timeout,
    )


def test_invalid_options_and_action_exceptions_keep_their_identity() -> None:
    result = run_node(r"""
import assert from 'node:assert/strict';
import { observeStateEvents } from './skills/visual-debug/scripts/observe-state-events.mjs';
let calls=0;
const bad={evaluate(){calls++;throw Error('should not evaluate')}};
for(const options of [null,[],{}, {selector:'#a',layerSelector:'#a',settleMs:-1},
 {selector:'#a',layerSelector:'#a',maxSamples:1},{selector:'#a',layerSelector:'#a',extra:true}]){
 await assert.rejects(observeStateEvents(bad,options,async()=>{}),TypeError);
}
assert.equal(calls,0);
const original=new Error('caller failure');
const page={async evaluate(){if(++calls===1)return;throw Error('cleanup failed')}};
await assert.rejects(observeStateEvents(page,{selector:'#a',layerSelector:'#a'},async()=>{throw original}),e=>e===original);
assert.equal(calls,2);
""")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(not os.environ.get('UI_CLONE_CHROMIUM_PATH'), reason='Requires local Chromium')
def test_drag_baseline_release_settle_and_uncertain_controls() -> None:
    result = run_node(r"""
import assert from 'node:assert/strict';
import { observeStateEvents } from './skills/visual-debug/scripts/observe-state-events.mjs';
import { loadMotionRuntime } from './scripts/extract/motion-runtime.mjs';
const {chromium}=loadMotionRuntime();
const browser=await chromium.launch({headless:true,executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
const results=[];
try {
 const page=await browser.newPage({viewport:{width:640,height:480}});
 await page.route('**/*',r=>r.abort());
 async function fixture(extra=''){
  await page.setContent('<style>#state,#layer{width:120px;height:50px}#layer{background:blue}</style><div id="state" data-state="a">a</div><div id="layer"></div>'+extra);
 }
 const options={selector:'#state',layerSelector:'#layer',attribute:'data-state',settleMs:35,maxDurationMs:500,maxSamples:100};
 const drag=async()=>{
  await page.mouse.move(30,80);
  await page.mouse.down();
  await page.mouse.move(90,80,{steps:5});
  await page.evaluate(()=>(()=>{document.querySelector('#state')?.setAttribute('data-state','b')})());
  await page.waitForTimeout(40);
  await page.mouse.up();
 };
 async function probe(label,setup,action=drag,extra={}){
  await fixture();await setup();
  const report=await observeStateEvents(page,{...options,...extra},action);
  assert.equal(report.acceptanceEligible,false);
  assert.equal(report.diagnosticOnly,true);
  assert.equal(await page.evaluate(()=>(()=>Object.keys(globalThis).some(k=>k.startsWith('__uiCloneState_')))()),false);
  results.push([label,report.status,report.reasons]);return report;
 }
 const valid=await probe('valid',async()=>{});
 assert.equal(valid.status,'ready',JSON.stringify(valid));
 assert.equal(valid.samples[0].ms,0);
 assert.equal(valid.samples[0].state,'a');
 assert(valid.samples.some(s=>s.state==='b'));
 assert(valid.samples.at(-1).ms>=valid.releaseMs+35);
 assert(valid.samples.every((s,i)=>i===0||s.ms>valid.samples[i-1].ms));
 assert(valid.samples.every(s=>Object.keys(s).join(',')==='ms,state'));
 assert(valid.observations.every(r=>Number.isFinite(r.rect.x)&&typeof r.transform==='string'));
 assert(valid.observations.every(r=>r.readbackMs>=r.ms));
 assert.equal(valid.timingOrigin,'pointerdown-listener-start');
 assert(Number.isFinite(valid.processingDelayMs)&&valid.processingDelayMs>=0);
 const noFrames = await probe('no-interior-frame',async()=>page.evaluate(()=>(()=>{
   document.addEventListener('pointerdown',()=>{
   const native=window.requestAnimationFrame.bind(window);
   window.requestAnimationFrame=callback=>{
    window.requestAnimationFrame=native;
    document.addEventListener('pointerup',()=>native(callback),{once:true});
    return 0;
   };
   },{once:true,capture:true});
 })()),async()=>{await page.mouse.down();await page.mouse.up()});
 assert(noFrames.reasons.includes('drag-interior-unobserved'));
 assert.equal(noFrames.status,'inconclusive');assert.deepEqual(noFrames.samples,[]);
 const delayed=await probe('prior-handler',async()=>page.evaluate(()=>(()=>{
  document.addEventListener('pointerdown',()=>{
   const until=performance.now()+55;while(performance.now()<until){}
   document.querySelector('#state').setAttribute('data-state','prior');
  },{capture:true,once:true});
 })()));
 assert.equal(delayed.status,'ready');assert(delayed.processingDelayMs>=50);
 assert.equal(delayed.samples[0].ms,0);assert.equal(delayed.samples[0].state,'prior');
 const settled=await probe('settle-state',async()=>{},async()=>{
  await drag();await page.evaluate(()=>(()=>{setTimeout(()=>document.querySelector('#state').setAttribute('data-state','settled'),10)})());
 });
 assert.equal(settled.status,'ready',JSON.stringify(settled));assert.equal(settled.samples.at(-1).state,'settled');
 for(const [name,setup,reason] of [
  ['hidden',async()=>page.evaluate(()=>(()=>{document.querySelector('#layer').style.display='none'})()),'hidden-layer'],
  ['missing',async()=>page.evaluate(()=>(()=>{document.querySelector('#state').remove()})()),'missing-target'],
  ['ambiguous',async()=>page.evaluate(()=>(()=>{document.body.append(document.querySelector('#state').cloneNode(true))})()),'ambiguous-target'],
  ['clipped',async()=>page.evaluate(()=>(()=>{document.querySelector('#layer').style.transform='translateX(-100px)'})()),'clipped-layer'],
  ['no-state',async()=>page.evaluate(()=>(()=>{document.querySelector('#state').removeAttribute('data-state')})()),'missing-state'],
 ]){
  const r=await probe(name,setup);assert.equal(r.status,'inconclusive');assert.deepEqual(r.samples,[]);assert(r.reasons.includes(reason),JSON.stringify(r));
 }
 const replaced=await probe('replaced',async()=>{},async()=>{
  await drag();await page.evaluate(()=>(()=>{const el=document.querySelector('#layer');el.replaceWith(el.cloneNode(true))})());
 });
 assert(replaced.reasons.includes('node-replaced'));assert.deepEqual(replaced.samples,[]);
 const cancel=await probe('cancel',async()=>{},async()=>{
  await drag();await page.evaluate(()=>(()=>document.dispatchEvent(new PointerEvent('pointercancel')))());
 });
 assert(cancel.reasons.includes('pointer-cancelled'));
 const noStart=await probe('no-start',async()=>{},async()=>{});
 assert(noStart.reasons.includes('pointer-start-missing'));assert.deepEqual(noStart.samples,[]);
 const overflow=await probe('overflow',async()=>{},drag,{maxSamples:2});
 assert(overflow.reasons.includes('sample-overflow'));
 const timed=await probe('deadline',async()=>{},drag,{maxDurationMs:45,settleMs:20});
 assert(timed.reasons.includes('duration-overflow'));
 const blocked=await probe('blocked-loop',async()=>{},async()=>{
  await page.mouse.down();await page.evaluate(()=>(()=>{const until=performance.now()+90;while(performance.now()<until){}})());await page.mouse.up();
 },{maxDurationMs:45,settleMs:20});
 assert(blocked.reasons.includes('duration-overflow'));assert.deepEqual(blocked.samples,[]);
 const noRelease=await probe('no-release',async()=>{},async()=>{await page.mouse.move(30,80);await page.mouse.down();await page.waitForTimeout(25)});
 assert(noRelease.reasons.includes('pointer-release-missing'));await page.mouse.up();
 const duplicate=await probe('multiple-starts',async()=>{},async()=>{await drag();await drag()});
 assert(duplicate.reasons.includes('multiple-pointer-starts'));assert.deepEqual(duplicate.samples,[]);
 const untrusted=await probe('untrusted-start',async()=>{},async()=>{
  await page.evaluate(()=>(()=>{
   document.dispatchEvent(new PointerEvent('pointerdown',{pointerId:9}));
   document.dispatchEvent(new PointerEvent('pointerup',{pointerId:9}));
  })());
 });
 assert(untrusted.reasons.includes('untrusted-pointer-start'));assert.deepEqual(untrusted.samples,[]);
 await fixture();
 const original=new Error('action-error');
 await assert.rejects(observeStateEvents(page,options,async()=>{await page.mouse.down();throw original}),e=>e===original);
 assert.equal(await page.evaluate(()=>(()=>Object.keys(globalThis).some(k=>k.startsWith('__uiCloneState_')))()),false);
 await page.mouse.up();
 console.log(JSON.stringify(results));
} finally{await browser.close()}
""")
    assert result.returncode == 0, result.stdout + result.stderr
