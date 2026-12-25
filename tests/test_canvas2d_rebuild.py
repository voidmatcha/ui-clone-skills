"""Exercise drawing capture and reconstruction in separate browser documents."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_js(source: str) -> None:
    subprocess.run(
        ["node", "--input-type=module", "-e", source],
        cwd=ROOT,
        check=True,
        timeout=45,
    )


def test_decline_unobserved_frames_and_invalid_draws_before_mutation() -> None:
    run_js(r"""
import assert from 'node:assert/strict';
import {drawCanvas2DPose,canvas2DTrack,loadCanvas2DFonts} from './scripts/extract/canvas2d-rebuild.mjs';
const canvas = {getContext(){throw Error('touched');}};
const op = { name:'moveTo',args:[1,2],matrix:[1,0,0,1,0,0] };
const pose = {supported:true,alpha:true,width:10,height:10,layers:[],patterns:[],ops:[op]};
for(const change of [{name:'constructor'}, {name:'toString'}, {name:'getImageData'},
                     {matrix:[1]}, {args:[1,NaN]}, {name:'drawImage'}, {name:'arc',args:[0,0,-1,0,1]}]){
  assert.throws(()=>drawCanvas2DPose(canvas,{...pose,ops:[op,{...op,...change}]}),/Invalid/);
}
assert.throws(()=>drawCanvas2DPose(canvas,{...pose,width:1e8}),/invalid/);
assert.throws(()=>canvas2DTrack(canvas,[{ms:1,pose},{ms:1,pose}]),/Invalid/);
assert.throws(()=>canvas2DTrack(canvas,[{ms:1,pose:{supported:false}}]),/Invalid/);
const render = canvas2DTrack(canvas,[{ms:10,pose},{ms:20,pose}]);
assert.equal(render(9),false);
assert.equal(render(21),false);
const requests=[];
const glyphs={patterns:[{name:'fillText',style:{font:'12px monospace'}}],ops:[[0,'BäB',1,1],[0,'B',3,4]]};
const fonts=await loadCanvas2DFonts({...pose,layers:[glyphs]},{
  load:async(font,text)=>{requests.push([font,text]);return ['face'];}
});
assert.deepEqual(requests,[['12px monospace','Bä']]);
assert.equal(fonts[0].matchedFaces,1);
assert.throws(()=>drawCanvas2DPose(canvas,{...pose,ops:[[1,0,0]]}),/index/);
""")


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_live_vector_text_layer_and_image_rebuild() -> None:
    run_js(r"""
import assert from 'node:assert/strict';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {installCanvas2DProbe,drawCanvas2DPose,canvas2DTrack} from './scripts/extract/canvas2d-rebuild.mjs';
import {readFileSync} from 'node:fs';
const browser = await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try {
  const src = await browser.newPage();
  const dest = await browser.newPage();
  for (const page of [src,dest]) {
    await page.route('https://example.test/icon.svg', r=>r.fulfill({contentType:'image/svg+xml',
      body:'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="6"><rect width="8" height="6" fill="red"/></svg>'}));
    await page.route('https://example.test/', r=>r.fulfill({contentType:'text/html',body:'<!doctype html><canvas width="90" height="60"></canvas>'}));
    await page.goto('https://example.test/');
  }
  await src.evaluate(installCanvas2DProbe,{recordProgress:true});
  const samples=await src.evaluate(async()=> (async()=>{
    const canvas=document.querySelector('canvas'), ctx=canvas.getContext('2d',{willReadFrequently:true});
    const layer=document.createElement('canvas');layer.width=layer.height=6;
    const icon=new Image();icon.src='/icon.svg';await icon.decode();
    const results=[];
    for(const ms of [10,30,60]) {
      ctx.fillStyle='black';ctx.fillRect(0,0,90,60);
      canvas.setAttribute('width','90');
      ctx.beginPath();ctx.moveTo(ms,2);ctx.lineTo(ms+10,18);ctx.closePath();
      ctx.strokeStyle='blue';ctx.lineWidth=2;ctx.setLineDash([2,1]);ctx.stroke();
      ctx.save();ctx.globalAlpha=.5;ctx.translate(12,26);
      ctx.beginPath();ctx.ellipse(ms,2,8,6,0,0,Math.PI*2);ctx.fillStyle='#fe467a';ctx.fill();ctx.restore();
      ctx.font='12px monospace';ctx.fillText('count '+ms,1,53);
      const l=layer.getContext('2d',{willReadFrequently:true});l.clearRect(0,0,6,6);l.fillStyle='purple';l.fillRect(0,0,5,6);
      for(let i=0;i<2100;i++)ctx.drawImage(layer,ms+i%2,38);
      l.clearRect(0,0,6,6);
      l.fillStyle='green';l.fillRect(0,0,6,6);ctx.drawImage(layer,ms,32);
      ctx.drawImage(icon,0,0,8,6,22,4,12,9);
      const pose=window.__ucsCanvas2D(canvas);
      results.push({ms,pose,rgb:Array.from(ctx.getImageData(0,0,90,60).data)});
    }
    return results;
  })());
  for (const v of samples) assert.equal(v.pose.supported,true,v.pose.reason);
  assert.equal(samples[0].pose.layers.length,2);
  assert.ok(samples[0].pose.patterns.length<10);
  assert.notDeepEqual(samples[0].rgb,samples[2].rgb);
  const code=readFileSync('./scripts/extract/canvas2d-rebuild.mjs','utf8');
  const result=await dest.evaluate(async({code,samples})=> (async()=>{
    const mod=await import('data:text/javascript;charset=utf-8,'+encodeURIComponent(code));
    const canvas=document.querySelector('canvas');
    let missing;
    try{mod.drawCanvas2DPose(canvas,samples[0].pose)}catch(e){missing=e.message}
    const icon=new Image();icon.src='/icon.svg';await icon.decode();
    const seek=mod.canvas2DTrack(canvas,samples,new Map([[icon.currentSrc,icon]]));
    return {missing,frames:[10,29,30,60,10].map(ms=>{
      if(!seek(ms))throw Error('missing frame');
      return Array.from(canvas.getContext('2d').getImageData(0,0,90,60).data);
    })};
  })(),{code,samples:samples.map(({ms,pose})=>({ms,pose}))});
  assert.match(result.missing,/asset/);
  for(const [i,j]of [0,0,1,2,0].entries()){
    const mismatch=result.frames[i].filter((v,k)=>v!==samples[j].rgb[k]).length;
    assert.equal(mismatch,0,'channel differences in frame '+i);
  }
  const gaps=await src.evaluate(()=> (()=>{
    const canvas=document.querySelector('canvas'),c=canvas.getContext('2d');
    const results=[];
    for(const paint of [()=>c.clip(),()=>c.fill(new Path2D()),()=>c.putImageData(new ImageData(1,1),0,0),
        ()=>{c.fillStyle=c.createLinearGradient(0,0,6,6);c.fillRect(0,0,6,6)}]){
      c.reset();paint();results.push(window.__ucsCanvas2D(canvas).supported);
    }
    canvas.width=canvas.width;
    results.push(window.__ucsCanvas2D(canvas).supported);
    return results;
  })());
  assert.deepEqual(gaps,[false,false,false,true,false]);
  const progress=await src.evaluate(async()=> (async()=>{
    const canvas=document.querySelector('canvas'),c=canvas.getContext('2d');
    c.fillStyle='red';c.fillRect(0,0,2,2);
    await new Promise(resolve=>setTimeout(resolve,40));
    c.fillStyle='blue';c.fillRect(2,0,2,2);
    return window.__ucsCanvas2D(canvas);
  })());
  const values=await dest.evaluate(async({code,progress})=> (async()=>{
    const mod=await import('data:text/javascript;charset=utf-8,'+encodeURIComponent(code));
    const target=document.createElement('canvas');
    const seek=mod.canvas2DProgress(target,progress);
    const [start,end]=progress.progress.map(s=>s.ms);
    return [start-1,start,end,start,end+1].map(t=>seek(t)?target.getContext('2d').getImageData(2,0,1,1).data[2]:-1);
  })(),{code,progress});
  assert.deepEqual(values,[-1,0,255,0,-1]);
} finally { await browser.close(); }
""")


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_gradient_snapshots_transforms_and_native_validation() -> None:
    run_js(r"""
import assert from 'node:assert/strict';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {installCanvas2DProbe} from './scripts/extract/canvas2d-rebuild.mjs';
import {readFileSync} from 'node:fs';
const browser=await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try {
  const src=await browser.newPage(), dest=await browser.newPage();
  for(const page of [src,dest]) await page.setContent('<canvas width="96" height="80"></canvas>');
  await src.evaluate(installCanvas2DProbe);
  const sample=await src.evaluate(()=> (()=>{
    const canvas=document.querySelector('canvas'), c=canvas.getContext('2d',{willReadFrequently:true});
    c.setTransform(1.1,.12,.2,.9,3,4);
    const linear=c.createLinearGradient(0,0,45,10);
    linear.addColorStop(0,'rgba(255,0,0,.7)');linear.addColorStop(1,'blue');
    c.setTransform(1,0,0,1,0,0);c.fillStyle=linear;c.fillRect(0,0,48,36);
    linear.addColorStop(.5,'green');linear.addColorStop(.5,'white');
    // Failed native mutations leave the recorded gradient unchanged.
    try{linear.addColorStop(2,'black')}catch{}
    c.fillRect(48,0,48,36);
    c.setTransform(.8,.1,-.2,1.1,3,36);
    const radial=c.createRadialGradient(15,9,2,23,18,25);
    radial.addColorStop(1,'purple');radial.addColorStop(0,'#fff');
    c.resetTransform();c.strokeStyle=radial;c.lineWidth=12;c.strokeRect(8,42,40,24);
    c.setTransform(1,.1,.1,1,54,38);
    const conic=c.createConicGradient(Math.PI/3,13,14);
    conic.addColorStop(0,'#ff0');conic.addColorStop(1,'#20ef94');
    c.resetTransform();c.fillStyle=conic;c.fillRect(55,40,40,39);
    return {pose:window.__ucsCanvas2D(canvas),rgb:Array.from(c.getImageData(0,0,96,80).data)};
  })());
  assert.equal(sample.pose.supported,true,sample.pose.reason);
  assert.deepEqual(sample.pose.patterns.map(p=>(p.style.fillStyle??p.style.strokeStyle).kind),
    ['linear','linear','radial','conic']);
  assert.equal(sample.pose.patterns[0].style.fillStyle.stops.length,2);
  assert.deepEqual(sample.pose.patterns[1].style.fillStyle.stops.slice(2),[[.5,'green'],[.5,'white']]);
  const code=readFileSync('./scripts/extract/canvas2d-rebuild.mjs','utf8');
  const result=await dest.evaluate(async({code,pose})=> (async()=>{
    const mod=await import('data:text/javascript;charset=utf-8,'+encodeURIComponent(code));
    const target=document.querySelector('canvas');mod.drawCanvas2DPose(target,pose);
    const rgb=()=>Array.from(target.getContext('2d').getImageData(0,0,96,80).data);
    const before=rgb(),issues=[];
    for(const change of [{kind:'constructor'}, {args:[0,0,Infinity,2]}, {matrix:[1,0]},
      {stops:[[2,'red']]},{stops:[[0,'invalid color']]},{kind:'radial',args:[0,0,-1,0,0,2]},
      {kind:['linear']},
      {stops:Array.from({length:257},()=>[0,'red'])},{stops:[[0,{}]]}]){
      const bad=structuredClone(pose);Object.assign(bad.patterns[1].style.fillStyle,change);
      try{mod.drawCanvas2DPose(target,bad);issues.push('accepted')}catch(e){issues.push(e.message)}
      if(JSON.stringify(before)!==JSON.stringify(rgb()))throw Error('mutated destination');
    }
    return {rgb:before,issues};
  })(),{code,pose:sample.pose});
  assert.equal(result.rgb.filter((v,i)=>v!==sample.rgb[i]).length,0,'gradient channel differences');
  assert.ok(result.issues.every(v=>/Invalid canvas gradient/.test(v)),result.issues.join(','));
  const unsupported=await src.evaluate(()=> (()=>{
    const c=document.querySelector('canvas').getContext('2d');
    c.reset();c.fillStyle=c.createPattern(document.createElement('canvas'),'repeat');c.fillRect(0,0,8,8);
    const pattern=window.__ucsCanvas2D(c.canvas);
    c.reset();c.putImageData(new ImageData(1,1),0,0);
    return [pattern,window.__ucsCanvas2D(c.canvas)].map(p=>p.supported);
  })());
  assert.deepEqual(unsupported,[false,false]);
} finally {await browser.close();}
""")


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_fractional_clear_and_grain_controls() -> None:
    run_js(r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {installCanvas2DProbe} from './scripts/extract/canvas2d-rebuild.mjs';
const browser=await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
const code=readFileSync('./scripts/extract/canvas2d-rebuild.mjs','utf8');
try {
  for(const verifyClearEdges of [false,true]){
    const page=await browser.newPage();
    await page.evaluate(installCanvas2DProbe,{verifyClearEdges});
    const results=await page.evaluate(async code=>(async()=>{
      const mod=await import('data:text/javascript;charset=utf-8,'+encodeURIComponent(code));
      const canvas=document.createElement('canvas');canvas.width=93;canvas.height=68;
      const ctx=canvas.getContext('2d',{willReadFrequently:true});
      const matches=()=>{
        const pose=window.__ucsCanvas2D(canvas);
        const target=document.createElement('canvas');
        mod.drawCanvas2DPose(target,pose);
        return {same:canvas.toDataURL()===target.toDataURL(),count:pose.patterns.length};
      };
      for(let i=0;i<50;i++){
        ctx.clearRect(0,0,92.6,68.3);
        const g=ctx.createLinearGradient(0,0,40+i,40);g.addColorStop(0,'red');g.addColorStop(1,'blue');
        ctx.fillStyle=g;ctx.fillRect(4,4,50,30);
      }
      const clean=matches();
      ctx.reset();ctx.fillStyle='red';ctx.fillRect(92,0,1,68);
      ctx.clearRect(0,0,92.1,68.1);ctx.fillStyle='green';ctx.fillRect(1,1,5,5);
      const edge=matches();
      const retained=ctx.getImageData(92,1,1,1).data[3];
      const grain=document.createElement('canvas');
      const flat=mod.measureGrain(grain);
      mod.drawUniformGrain(grain,{width:512,height:256});
      const noise=mod.measureGrain(grain);
      let refused=false;
      try{mod.drawUniformGrain(grain,{width:9600,height:1})}catch{refused=true}
      return {edge,clean,retained,flat,noise,refused,unsupported:window.__ucsCanvas2D(grain).reason};
    })(),code);
    assert.deepEqual(results.clean,{same:true,count:verifyClearEdges?1:50});
    assert.ok(results.retained>0);
    assert.deepEqual(results.edge,{same:true,count:2});
    assert.equal(results.flat.levels,1);
    assert.ok(results.refused);
    assert.equal(results.unsupported,'putImageData');
    assert.equal(results.noise.levels,256);
    assert.equal(results.noise.colored+results.noise.translucent,0);
    assert.ok(Math.abs(results.noise.mean-127.5)<2);
    assert.ok(Math.abs(results.noise.horizontalDelta-85.33)<2);
    assert.ok(Math.abs(results.noise.verticalDelta-85.33)<2);
    await page.close();
  }
}finally{await browser.close()}
""")
