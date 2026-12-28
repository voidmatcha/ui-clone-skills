"""Exercise page receipt functions without launching a browser."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='needs Node')


def node(source: str) -> None:
    subprocess.run(['node', '--input-type=module', '-e', source], cwd=ROOT, check=True,
                   capture_output=True, text=True, timeout=10)


def test_native_container_and_composed_hover_receipts() -> None:
    node(r'''
import assert from 'node:assert/strict';
import {containerProbe, hoverProbe, nativeScrollLimit} from './scripts/verify/held-state.mjs';
globalThis.innerWidth = 1440; globalThis.innerHeight = 900;
globalThis.getComputedStyle = e => e.css;
let aligned = false, rect = {left: 10, right: 310, top: 1000, bottom: 1200, width: 300, height: 200};
const rail = {clientWidth: 300, scrollWidth: 1200, scrollLeft: 0, css: {overflowX: 'auto'},
 getBoundingClientRect: () => rect,
 scrollIntoView: () => {aligned=true; rect={...rect,top:350,bottom:550};},
 scrollTo: o => {rail.scrollLeft=Math.min(o.left,900);}};
let hit = rail;
globalThis.document = {querySelectorAll: () => [rail], elementFromPoint: () => hit,
 scrollingElement: {scrollHeight:5000,clientHeight:900,scrollTop:4100}, body:{classList:{contains:()=>false}}};
globalThis.window = {};
assert.equal(containerProbe(['#rail','x']).reason, 'offscreen');
const ready=containerProbe(['#rail','x',1000,true]);
assert.equal(aligned,true); assert.equal(ready.viewport,300); assert.equal(ready.maximum,900); assert.equal(ready.actual,900);
assert.equal(nativeScrollLimit().maximum,4100);
window.lenis={}; assert.equal(nativeScrollLimit().valid,false);
let box={left:100,top:100,right:300,bottom:150,width:200,height:50};
const owner={tagName:'BUTTON',css:{pointerEvents:'auto'}, getAttribute:()=>null,textContent:'Shop',
 getBoundingClientRect:()=>box};
const child={css:{pointerEvents:'none'},closest:()=>owner};
const shadow={host:owner,getRootNode:()=>shadow}; const deep={parentNode:shadow};
owner.shadowRoot={elementFromPoint:()=>deep}; hit=owner;
const receipt=hoverProbe(child);
assert.equal(receipt.status,'ready'); assert.deepEqual(receipt.anchor,{x:.5,y:.5}); assert.equal(receipt.x,200);
// A wide target is entered through its visible part; the anchor says where that is.
box={left:1200,top:100,right:2200,bottom:150,width:1000,height:50};
assert.equal(hoverProbe(child).x,1320); assert.deepEqual(hoverProbe(child).anchor,{x:.12,y:.5});
box={left:1500,top:100,right:1700,bottom:150,width:200,height:50}; assert.equal(hoverProbe(child).status,'offscreen');
box={left:100,top:100,right:300,bottom:150,width:200,height:50};
hit={}; assert.equal(hoverProbe(child).status,'covered');
document.querySelectorAll=()=>[]; assert.equal(containerProbe(['#missing','x']).valid,false);
''')


def test_video_callback_must_belong_to_completed_seek_epoch() -> None:
    node(r'''
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync('./scripts/verify/capture-held.mjs','utf8');
const code=source.split('const holdMedia = ')[1].split('\n\n/** Runs in the page: play')[0];
const hold=eval('('+code.replace(/;\s*$/,'')+')');
globalThis.innerWidth=1440; globalThis.innerHeight=900;
globalThis.HTMLMediaElement={NETWORK_NO_SOURCE:3};
let callback, listener, tick=0, cancelled=0;
const film={tagName:'VIDEO',currentSrc:'film.mp4',duration:4,currentTime:0,seeking:false,readyState:3,networkState:1,seekable:{length:1,end:()=>4},
 getBoundingClientRect:()=>({width:100,height:100,right:100,left:0,bottom:100,top:0}),pause:()=>{},
 addEventListener:(type,fn)=>{listener=fn;},removeEventListener:()=>{},
 requestVideoFrameCallback:fn=>{callback=fn;return 1;},cancelVideoFrameCallback:()=>{cancelled++;}};
globalThis.document={images:[],querySelectorAll:()=>[film]};
globalThis.window={__realTimeout:done=>{
 tick++;
 if(tick===1) callback(0,{mediaTime:0,presentedFrames:1}); // Old callback after assignment, before seeked.
 if(tick===2) {const old=callback;listener();old(0,{mediaTime:2,presentedFrames:1});callback(0,{mediaTime:2,presentedFrames:2});}
 done();
}};
const receipt=await hold();
assert.equal(receipt.films[0].held,true);
assert.equal(receipt.films[0].presented.mediaTime,2);
assert.equal(receipt.films[0].seekEpoch.staleCallbacks,2);
assert.equal(receipt.films[0].seekEpoch.seeked,true);
assert.equal(cancelled,2);
// A stale callback without a post-seek presentation cannot establish a hold.
film.currentTime=0; tick=0;
window.__realTimeout=done=>{tick++;if(tick===1)callback(0,{mediaTime:0,presentedFrames:1});done();};
const stale=await hold();assert.equal(stale.films[0].held,false);assert.equal(stale.films[0].presented,null);
assert.ok(tick<=51);
// A near-target callback before seeked can still be the previous frame.
film.currentTime=0;tick=0;
window.__realTimeout=done=>{tick++;if(tick===1)callback(0,{mediaTime:2,presentedFrames:1});if(tick===2)listener();done();};
const early=await hold();assert.equal(early.films[0].held,false);
assert.equal(early.films[0].seekEpoch.seeked,true);
assert.equal(early.films[0].presented,null);
// Presentation timestamps mark a frame, not necessarily the precise seek position.
film.duration=3.16;film.currentTime=0;tick=0;
window.__realTimeout=done=>{tick++;if(tick===1){listener();callback(0,{mediaTime:1.5,presentedFrames:3});}done();};
const low=await hold();assert.equal(low.films[0].held,true);assert.equal(low.films[0].presented.mediaTime,1.5);
''')


def test_canvas_video_sources_are_counted_once_per_sample() -> None:
    node(r'''
import assert from 'node:assert/strict';
import {observeCanvasVideos} from './scripts/verify/held-state.mjs';
globalThis.window = globalThis;
globalThis.HTMLVideoElement = class { readyState = 2; };
globalThis.WebGLRenderingContext = class {
  texImage2D(...args) { if (args[0] === -1) throw Error('bad'); return this.canvas; }
};
globalThis.WebGL2RenderingContext = class {
  texSubImage2D() {}
};
globalThis.CanvasRenderingContext2D = class { drawImage() {} };
observeCanvasVideos();
const gl = new WebGLRenderingContext(), gl2 = new WebGL2RenderingContext(), ctx = new CanvasRenderingContext2D();
const visible = {isConnected:true}, offscreen = {isConnected:true}, detached = {isConnected:false};
const count = (...held) => window.__unheldCanvasVideos(held, canvas => canvas !== offscreen);
gl.canvas = gl2.canvas = ctx.canvas = visible;
const film = new HTMLVideoElement(), other = new HTMLVideoElement();
assert.equal(count(), 0);
assert.throws(() => gl.texImage2D(-1,film), /bad/);
gl.texImage2D(0, new Uint8Array(16));
ctx.drawImage({tagName:'IMG'}, 0, 0);
assert.equal(count(), 0);
assert.equal(gl.texImage2D(0,film), visible);
gl2.texSubImage2D(0,film);
ctx.drawImage(other, 0, 0);
assert.equal(count(), 2);
assert.equal(count(), 0);
gl.texImage2D(0,film);
assert.equal(count(film), 0);
gl.canvas = detached;
gl.texImage2D(0,film);
ctx.canvas = offscreen;
ctx.drawImage(other, 0, 0);
assert.equal(count(), 0);
''')


def test_held_film_wait_skips_errors_and_seeks_late_metadata() -> None:
    node(r'''
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync('./scripts/verify/capture-held.mjs','utf8');
const code=source.split('const holdMedia = ')[1].split('\n\n/** Runs in the page: play')[0];
const hold=eval('('+code.replace(/;\s*$/,'')+')');
globalThis.innerWidth=1440; globalThis.innerHeight=900;
globalThis.HTMLMediaElement={NETWORK_NO_SOURCE:3};
let elapsed=0, callback, seeked;
const base={tagName:'VIDEO',currentSrc:'film.mp4',duration:4,currentTime:0,seeking:false,
 readyState:3,networkState:1,seekable:{length:1,end:()=>4},
 getBoundingClientRect:()=>({width:100,height:100,right:100,left:0,bottom:100,top:0}),
 pause:()=>{},addEventListener:()=>{},removeEventListener:()=>{}};
const late={...base,duration:NaN,readyState:0,
 addEventListener:(_,fn)=>{seeked=fn;}, requestVideoFrameCallback:fn=>{callback=fn;return 1;}};
const broken={...base,duration:NaN,error:{code:4}};
const missing={...base,networkState:3};
let videos=[{...base},broken,missing];
globalThis.document={images:[],querySelectorAll:()=>videos};
globalThis.window={__realTimeout:(done,ms)=>{
 elapsed+=ms;
 if(elapsed>=1000){late.duration=4;late.readyState=3;}
 if(late.currentTime===2 && callback){seeked();callback(0,{mediaTime:2,presentedFrames:1});}
 done();
}};
const check=await hold();
assert.equal(elapsed,300);
assert.equal(check.films[0].held,true);
for (const film of check.films.slice(1)) {
 assert.equal(film.playable,false);
 assert.equal(film.held,false);
}
elapsed=0;videos=[late,broken];
const receipt=(await hold()).films[0];
assert.ok(elapsed>=1000 && elapsed<2000);
assert.equal(receipt.wanted,2);
assert.equal(receipt.held,true);
assert.equal(receipt.presented.mediaTime,2);
assert.equal(receipt.presented.seekEpochVerified,true);
elapsed=0;videos=[{...base,duration:NaN}];
assert.equal((await hold()).films[0].held,false);
assert.equal(elapsed,5300);
''')
