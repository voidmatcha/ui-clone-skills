"""Observe native WebGL draws without inferring rendering or matching pixels."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_gpu_probe_tracks_scalar_phase_without_changing_webgl(tmp_path: Path) -> None:
    executable = os.environ.get('UI_CLONE_CHROMIUM_PATH')
    if not executable:
        pytest.skip('Set UI_CLONE_CHROMIUM_PATH for the browser-backed GPU probe test')
    result_path = tmp_path / 'gpu.json'
    result_path.touch()
    program = r"""
import fs from 'node:fs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {installHeroGpu} from './scripts/extract/hero-gpu.mjs';
const {chromium}=loadMotionRuntime();
const browser=await chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
const output={};
try {
 for(const kind of ['moving','stationary','absent','mixed','mixed-plain','relink','deleted','lost','anonymous-selector','candidate-selector','duplicate-selector','duplicate-id','ambiguous-selector','changed-selector','detached-selector','transient-selector','wrong-selector']) {
  const page=await browser.newPage();
  const selectors=kind.includes('selector')?[kind==='wrong-selector'?'.wrapper':'canvas.hero-3d']:[];
  if(kind==='duplicate-selector')selectors.push('canvas.hero-3d');
  if(kind==='duplicate-id')selectors.push('canvas.hero-3d');
  if(kind!=='mixed-plain')await page.addInitScript(installHeroGpu,{token:'__gpuTest',selectors});
  const content=`<!doctype html><div class="wrapper"><canvas ${kind==='anonymous-selector'?'':`id="${kind==='candidate-selector'?'candidate':'scene'}"`} class="hero-3d" width="16" height="16"></canvas></div>${kind==='duplicate-id'?'<div id="scene"></div>':''}${kind==='ambiguous-selector'?'<canvas class="hero-3d"></canvas>':''}<script>
   window.__gpuTest={done:false};
   let n=0;window.__actual=[];
   const canvas=document.querySelector('canvas');
   const gl=${kind === 'absent' ? 'null' : "canvas.getContext('webgl2')"};
   if(gl) {
    const program=gl.createProgram();
    for(const [type,source] of [[gl.VERTEX_SHADER,'#version 300 es\\nvoid main(){gl_Position=vec4(0.,0.,0.,1.);gl_PointSize=1.;}'],
      [gl.FRAGMENT_SHADER,'#version 300 es\\nprecision highp float;uniform float u_time;uniform float u_phase;out vec4 c;void main(){c=vec4(u_time,u_phase,0.,1.);}']]) {
      const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);
      if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program,shader);
    }
    gl.linkProgram(program);gl.useProgram(program);
    const time=gl.getUniformLocation(program,'u_time');
    const phase=gl.getUniformLocation(program,'u_phase');
    function draw() {
     const mode=${JSON.stringify(kind)};
     if(mode.startsWith('mixed')) {
      if(n===0)gl.uniform1f(time,.1);
      if(n===1)gl.uniform1fv(time,new Float32Array([.2]));
      if(n===2)gl.uniform1i(time,100);
      if(n===3)gl.uniform1i(time,200);
     } else {
      if(n===2&&mode==='relink')gl.linkProgram(program);
      if(n===2&&mode==='deleted')gl.deleteProgram(program);
      if(n<2||!['relink','deleted'].includes(mode))gl.uniform1f(time,${kind === 'moving' ? 'n/30' : '0.5'});
     }
     canvas.style.opacity=String(.5+n/100);
     if(mode==='changed-selector'&&n===3)canvas.className='changed';
     if(mode==='transient-selector'&&n===3){const duplicate=document.createElement('canvas');duplicate.className='hero-3d';document.body.appendChild(duplicate);duplicate.remove();}
     if(mode==='detached-selector'&&n===3){const parent=canvas.parentNode;canvas.remove();parent.appendChild(canvas);}
     if(mode==='lost'&&n===2)gl.getExtension('WEBGL_lose_context').loseContext();
     if(mode!=='relink')gl.uniform1f(phase,0.25);
     gl.drawArrays(gl.POINTS,0,1);
     if(mode.startsWith('mixed'))window.__actual.push([gl.getUniform(program,time),gl.getError()]);
     n++;
     if(n<(mode.startsWith('mixed')?5:12))requestAnimationFrame(draw);
     else {window.__nativeError=gl.getError();window.__gpuTest.done=true;}
    }
    requestAnimationFrame(draw);
   } else {requestAnimationFrame(()=>{window.__gpuTest.done=true;});}
  <\/script>`;
  await page.goto('data:text/html,'+encodeURIComponent(content));
  await page.waitForFunction(()=>window.__gpuTest.done&&(!window.__gpuTestgpu||window.__gpuTestgpu.done),null,{timeout:6000});
  output[kind]=await page.evaluate(()=>({log:window.__gpuTestgpu,error:window.__nativeError,actual:window.__actual}));
  await page.close();
 }
} finally {await browser.close();}
fs.writeFileSync(process.argv[1],JSON.stringify(output));
"""
    proc = subprocess.run(
        ['node', '--input-type=module', '-e', program, str(result_path)],
        cwd=ROOT, capture_output=True, text=True, timeout=40,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    results = json.loads(result_path.read_bytes())
    for key in ('moving', 'stationary'):
        observed = results[key]
        assert observed['error'] == 0
        log = observed['log']
        assert log['diagnosticOnly'] and log['acceptanceEligible'] is False
        assert log['status'] == 'observed' and log['stopReason'] == 'entry-finished'
        assert not log['issues'] and not log['truncated']
        context, = log['contexts']
        assert context['kind'] == 'webgl2' and context['canvasId'] == 'scene'
        assert context['drawCalls'] == 12
        assert len(context['frames']) == 12
        assert context['firstDrawAt'] <= context['lastDrawAt']
        assert context['maxDrawGapMs'] > 0
        names = {u['name'] for u in context['uniforms']}
        assert names == {'u_time', 'u_phase'}
        values = [next(u['value'] for u in f['uniforms'] if u['name'] == 'u_time') for f in context['frames']]
        assert len(set(values)) == (12 if key == 'moving' else 1)
        assert all(next(u['value'] for u in f['uniforms'] if u['name'] == 'u_phase') == 0.25 for f in context['frames'])
    absent = results['absent']['log']
    assert absent['status'] == 'unsupported' and absent['contexts'] == []
    assert absent['issues'] and absent['raf']['count'] > 0

    mixed = results['mixed']
    assert mixed['actual'] == results['mixed-plain']['actual']
    assert [row[0] for row in mixed['actual']] == pytest.approx([.1, .2, .2, .2, .2])
    assert [row[1] for row in mixed['actual']] == [0, 0, 1282, 1282, 0]
    assert mixed['log']['status'] == 'unresolved'
    assert 'unsupported-setter:uniform1fv' in mixed['log']['issues']
    assert 'unsupported-setter:uniform1i' in mixed['log']['issues']
    assert mixed['log']['valueSemantics'] == 'unverified-uniform1f-submissions'
    for mode, reason in [('relink', 'program-invalidated:linkProgram'),
                         ('deleted', 'program-invalidated:deleteProgram'),
                         ('lost', 'webglcontextlost')]:
        assert results[mode]['log']['status'] == 'unresolved'
        assert reason in results[mode]['log']['issues']
    assert not any(u['value'] in (100, 200) for frame in mixed['log']['contexts'][0]['frames'] for u in frame['uniforms'])

    for mode, canvas_id in [('anonymous-selector', ''), ('candidate-selector', 'candidate')]:
        context, = results[mode]['log']['contexts']
        assert context['canvasId'] == canvas_id
        identity = context['canvasIdentity']
        assert identity['complete'] and identity['issue'] is None
        assert identity['selectors'] == [{'selector': 'canvas.hero-3d', 'issue': None}]
        assert results[mode]['error'] == 0
        overhead = results[mode]['log']['identityObservation']
        assert overhead['snapshots'] == 2
        assert overhead['mutationRecords'] == 0
        assert overhead['cpuMs'] >= 0
    for mode, issue in [('duplicate-selector', 'duplicate-selector-input'),
                        ('ambiguous-selector', 'ambiguous-canvas-selector'),
                        ('changed-selector', 'missing-canvas-selector')]:
        context, = results[mode]['log']['contexts']
        assert context['canvasIdentity']['selectors'][0]['issue'] == issue
    assert results['duplicate-id']['log']['contexts'][0]['canvasIdentity']['issue'] == 'duplicate-canvas-id'
    assert results['detached-selector']['log']['contexts'][0]['canvasIdentity']['issue'] == 'canvas-detached-during-observation'
    assert results['wrong-selector']['log']['contexts'][0]['canvasIdentity']['selectors'] == []
    assert results['moving']['log']['contexts'][0]['canvasIdentity']['domId'] == {'value': 'scene', 'issue': None}

    assert results['transient-selector']['log']['contexts'][0]['canvasIdentity']['selectors'][0]['issue'] == 'canvas-selector-became-unstable'
