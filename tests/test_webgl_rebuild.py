"""Bounded source-independent WebGL replay and conservative capture analysis."""

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "scripts/extract/webgl-rebuild.mjs"


def node(source: str) -> dict:
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    parsed = json.loads(result.stdout)
    assert isinstance(parsed, dict)
    return parsed


def fixture_js() -> str:
    return f"""
import {{analyzeCapture,parseArgs,rendererSource}} from {json.dumps(MODULE.as_uri())};
const record={{issues:[],commands:[],uniformNames:{{7:'t'}},samples:[0,1,2,3].map(i=>({{
 atMs:6000+i*100,program:1,method:'drawArrays',args:[5,0,4],canvasWidth:64,canvasHeight:64,
 uniforms:[{{method:'uniform1f',args:[{{ref:7}},2+i*.1],program:1}}]
}}))}};
"""


def test_affine_clock_and_constants_are_explicit() -> None:
    data = node(fixture_js() + "console.log(JSON.stringify(analyzeCapture(record)));")
    assert data["rebuildEligible"] is True
    assert data["acceptanceEligible"] is False
    assert data["wholeCloneCertified"] is False
    assert data["tracks"][0]["mode"] == "affine"
    assert abs(data["tracks"][0]["components"][0]["slope"] - 1) < 1e-9


def test_nonlinear_motion_is_bounded_sampled_not_exact_clock() -> None:
    data = node(
        fixture_js()
        + "record.samples[2].uniforms[0].args[1]+=.02;console.log(JSON.stringify(analyzeCapture(record)));"
    )
    assert data["rebuildEligible"] is True
    assert data["tracks"][0]["mode"] == "sampled"


def test_unsupported_surfaces_fail_closed() -> None:
    data = node(
        fixture_js()
        + """
const checks={};
for(const [name,edit] of Object.entries({
 truncation:r=>r.truncated=true,
 multipass:r=>r.samples[1].program=2,
 geometry:r=>r.samples[1].args=[4,0,6],
 resize:r=>r.samples[1].canvasWidth=128,
 texture:r=>r.issues.push('Unsupported argument HTMLVideoElement'),
 blending:r=>r.commands.push({method:'enable',args:[3042]}),
 repeatedDraw:r=>r.samples[1].atMs=r.samples[0].atMs+.1,
 uniformSet:r=>r.samples[1].uniforms.push({method:'uniform1f',args:[{ref:8},1],program:1})
})) {const r=structuredClone(record);edit(r);checks[name]=analyzeCapture(r).rebuildEligible}
console.log(JSON.stringify(checks));
"""
    )
    assert data and not any(data.values())


def test_cli_refuses_ambiguous_or_invalid_inputs() -> None:
    data = node(
        fixture_js()
        + """
const good=['--url','https://example.org','--selector','canvas','--out','new'];
const invalid=[[],['--url','https://user@test.invalid','--selector','canvas','--out','new'],['--url','file:///tmp/x','--selector','canvas','--out','new'],[...good,'--duration-ms','NaN'],[...good,'--duration-ms','20'],[...good,'--out','again']];
console.log(JSON.stringify({valid:parseArgs(good).durationMs,invalid:invalid.map(a=>{try{parseArgs(a);return false}catch{return true}})}));
"""
    )
    assert data["valid"] == 1500
    assert all(data["invalid"])


def test_renderer_replays_resources_independent_clock_and_bounded_approximation() -> None:
    data = node(
        fixture_js()
        + """
const glCalls=[];let latest;
const gl={NO_ERROR:0,COMPILE_STATUS:1,LINK_STATUS:1,getError:()=>0,useProgram:()=>{},
 createProgram:()=>({}),getUniformLocation:()=>({}),uniform1f:(loc,v)=>{latest=v},drawArrays:()=>glCalls.push(latest),getExtension:()=>null};
record.kind='webgl';record.attributes={};record.canvas={width:64,height:64};record.assets=[];
record.commands=[{method:'createProgram',args:[],result:1},{method:'getUniformLocation',args:[{ref:1},'t'],result:7}];
const capture={record,analysis:analyzeCapture(record)};
globalThis.fetch=async()=>({ok:true,json:async()=>structuredClone(capture)});
globalThis.requestAnimationFrame=()=>1;globalThis.cancelAnimationFrame=()=>{};
const source=rendererSource();
const {mountWebgl}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const canvas={getContext:()=>gl};
const r=await mountWebgl(canvas,{captureUrl:new URL('http://local/capture.json'),autoplay:false});
r.renderAt(1000);const exact=[...glCalls];r.dispose();let disposed=false;try{r.renderAt(0)}catch{disposed=true}
record.samples[2].uniforms[0].args[1]+=.006;capture.analysis=analyzeCapture(record);
const bounded=await mountWebgl(canvas,{captureUrl:new URL('http://local/capture.json'),autoplay:false});bounded.renderAt(125);const held=glCalls.at(-1);const ended=bounded.renderAt(1000);
const approx=await mountWebgl(canvas,{captureUrl:new URL('http://local/capture.json'),autoplay:false,allowAffineApproximation:{t:8}});const extended=approx.renderAt(1000);
let rejected=false;try{await mountWebgl(canvas,{captureUrl:new URL('http://local/capture.json'),autoplay:false,allowAffineApproximation:{t:.01}})}catch{rejected=true}
console.log(JSON.stringify({exact,held,disposed,ended,extended,rejected,approx:approx.status.approximations,hasOriginalRuntime:/eval\\(|new Function/.test(source)}));
"""
    )
    assert data["exact"] == pytest.approx([2, 3])
    assert data["disposed"] is True
    assert data["held"] == pytest.approx(2.1)
    assert data["ended"] is False
    assert data["extended"] is True
    assert data["rejected"] is True
    assert data["approx"][0]["residualMs"] <= 8
    assert data["hasOriginalRuntime"] is False


def test_probe_preserves_native_calls_and_rejects_changed_state() -> None:
    data = node(
        fixture_js()
        + f"""
import {{installWebglCapture}} from {json.dumps(MODULE.as_uri())};
let now=0;Object.defineProperty(globalThis,'performance',{{value:{{now:()=>now}}}});
globalThis.window=globalThis;globalThis.scrollY=0;globalThis.HTMLImageElement=class {{}};
class FakeGL{{
 constructor(canvas){{this.canvas=canvas;this.calls=[]}}
 getContextAttributes(){{return {{alpha:false}}}}
 createProgram(){{const p={{native:true}};this.calls.push('createProgram');return p}}
 useProgram(p){{this.calls.push('useProgram');return p}}
 getUniformLocation(){{return {{nativeLocation:true}}}}
 uniform1f(loc,v){{this.last=v;return 77}}
 viewport(...a){{this.viewportArgs=a;return 99}}
 drawArrays(){{this.calls.push('drawArrays');return 88}}
}}
class Canvas{{
 constructor(){{this.width=64;this.height=64;this.gl=new FakeGL(this)}}
 getContext(){{return this.gl}}
 addEventListener(){{}}
 getBoundingClientRect(){{return {{toJSON:()=>({{width:64,height:64}})}}}}
}}
globalThis.HTMLCanvasElement=Canvas;
const c=new Canvas();globalThis.document={{querySelectorAll:()=>[c]}};
installWebglCapture({{startMs:100,endMs:600,maxCommands:100,maxBytes:10000,maxSamples:20}});
const gl=c.getContext('webgl');const p=gl.createProgram();gl.useProgram(p);const loc=gl.getUniformLocation(p,'t');
const nativeReturn=gl.viewport(0,0,64,64);let drawReturn;
for(let i=0;i<4;i++){{now=100+i*100;gl.uniform1f(loc,i*.1);drawReturn=gl.drawArrays(5,0,4)}}
gl.viewport(0,0,32,32);
const r=window.__webglRebuild.finish('canvas');const analysis=analyzeCapture(r);
console.log(JSON.stringify({{programIdentity:p.native,nativeReturn,drawReturn,nativeDraws:gl.calls.filter(x=>x==='drawArrays').length,samples:r.samples.length,issues:analysis.issues,eligible:analysis.rebuildEligible}}));
"""
    )
    assert data["programIdentity"] is True
    assert data["nativeReturn"] == 99
    assert data["drawReturn"] == 88
    assert data["nativeDraws"] == data["samples"] == 4
    assert data["eligible"] is False
    assert "State mutation during sampled motion viewport" in data["issues"]


@pytest.mark.parametrize("typed_payload", [True, False])
def test_dynamic_vector_and_matrix_payloads_reconstruct_without_changing_upload_metadata(
    typed_payload: bool,
) -> None:
    data = node(
        fixture_js()
        + f"const useTyped = {json.dumps(typed_payload)};\n"
        + """
const typed = values => !useTyped ? values : ({typed:'Float32Array',bytes:Array.from(new Uint8Array(new Float32Array(values).buffer))});
record.kind='webgl2';record.attributes={};record.canvas={width:64,height:64};record.assets=[];
record.commands=[{method:'createProgram',args:[],result:1},{method:'getUniformLocation',args:[{ref:1},'t'],result:7}];
const uploaded=[];
const gl={NO_ERROR:0,getError:()=>0,useProgram:()=>{},createProgram:()=>({}),getUniformLocation:()=>({}),
 uniform3fv:(loc,v,offset,length)=>uploaded.push({method:'vector',values:Array.from(v),typed:v instanceof Float32Array,offset,length}),
 uniformMatrix4fv:(loc,transpose,v,offset,length)=>uploaded.push({method:'matrix',values:Array.from(v),transpose,typed:v instanceof Float32Array,offset,length}),
 drawArrays:()=>{},getExtension:()=>null};
globalThis.requestAnimationFrame=()=>1;globalThis.cancelAnimationFrame=()=>{};
const {mountWebgl}=await import('data:text/javascript;base64,'+Buffer.from(rendererSource()).toString('base64'));
const results={};
for (const matrix of [false,true]) {
 record.samples.forEach((s,i)=>{
  const values=matrix?[1,0,0,0,0,1,0,0,0,0,1,0,i*.1,0,0,1]:[99,i*.1,2,3];
  s.uniforms=[{method:matrix?'uniformMatrix4fv':'uniform3fv',args:matrix?[{ref:7},false,typed(values),0,16]:[{ref:7},typed(values),1,3],program:1}];
 });
 const analysis=analyzeCapture(record);results[matrix?'matrixEligible':'vectorEligible']=analysis.rebuildEligible;
 if (analysis.rebuildEligible) {
  globalThis.fetch=async()=>({ok:true,json:async()=>structuredClone({record,analysis})});
  const renderer=await mountWebgl({getContext:()=>gl},{captureUrl:new URL('http://local/capture.json'),autoplay:false});
  renderer.renderAt(1000);results[matrix?'matrix':'vector']=uploaded.at(-1);renderer.dispose();
 }
}
const nonlinearValues=[1,0,0,0,0,1,0,0,0,0,1,0,.25,0,0,1];
record.samples[2].uniforms[0].args[2]=typed(nonlinearValues);
const nonlinearAnalysis=analyzeCapture(record);
globalThis.fetch=async()=>({ok:true,json:async()=>structuredClone({record,analysis:nonlinearAnalysis})});
const bounded=await mountWebgl({getContext:()=>gl},{captureUrl:new URL('http://local/capture.json'),autoplay:false});
bounded.renderAt(125);results.held=uploaded.at(-1).values[12];results.ended=bounded.renderAt(1000);bounded.dispose();
record.samples[1].uniforms[0].args[3]=1;results.metadataChange=analyzeCapture(record).rebuildEligible;
console.log(JSON.stringify(results));
"""
    )
    assert data["vectorEligible"] is True
    assert data["matrixEligible"] is True
    assert data["vector"]["values"] == pytest.approx([99, 1, 2, 3], abs=1e-6)
    assert data["vector"]["typed"] is typed_payload
    assert (data["vector"]["offset"], data["vector"]["length"]) == (1, 3)
    assert data["matrix"]["values"][12] == pytest.approx(1, abs=1e-6)
    assert data["matrix"]["transpose"] is False
    assert data["matrix"]["typed"] is typed_payload
    assert (data["matrix"]["offset"], data["matrix"]["length"]) == (0, 16)
    assert data["metadataChange"] is False
    assert data["held"] == pytest.approx(0.1)
    assert data["ended"] is False


def test_invalid_float_uniform_payloads_and_changing_lengths_fail_closed() -> None:
    data = node(
        fixture_js()
        + """
const checks={};
for (const [name,value] of Object.entries({
 badBytes:{typed:'Float32Array',bytes:[0,0,0]},
 byteRange:{typed:'Float32Array',bytes:[0,0,0,256]},
 nonfinite:[Infinity,0,0],
 wrongType:{typed:'Int32Array',bytes:[0,0,0,0]},
 empty:[]
})) {
 const r=structuredClone(record);
 r.samples.forEach(s=>s.uniforms[0]={method:'uniform3fv',args:[{ref:7},value],program:1});
 checks[name]=analyzeCapture(r).rebuildEligible;
}
record.samples.forEach(s=>s.uniforms[0]={method:'uniform3fv',args:[{ref:7},[1,2,3]],program:1});
record.samples[1].uniforms[0].args[1].push(4);
checks.changingLength=analyzeCapture(record).rebuildEligible;
console.log(JSON.stringify(checks));
"""
    )
    assert data and not any(data.values())
