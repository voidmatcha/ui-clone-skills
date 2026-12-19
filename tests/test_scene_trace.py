"""Native scene matrix observation remains bounded and does not certify fidelity."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "scripts/extract/scene-trace.mjs"


def node(source: str, timeout: int = 20) -> dict[str, Any]:
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )
    return cast(dict[str, Any], json.loads(result.stdout))


def test_perspective_and_model_view_summary_are_raw_observations() -> None:
    data = node(f"""
import {{summarizePhase}} from {json.dumps(MODULE.as_uri())};
const projection=[1,0,0,0,0,2,0,0,0,0,-1.002002,-1,0,0,-.2002002,0];
const model=[1,0,0,0,0,1,0,0,0,0,1,0,2,-3,-8,1];
const matrices=[{{name:'projectionMatrix',dimension:4,values:projection}},{{name:'modelViewMatrix',dimension:4,values:model}}];
const phase={{label:'fixed',requestedScroll:2300,scrollEnd:2300,startMs:0,endMs:200,drawCount:120,matrices,drawSamples:[{{frame:1,program:2,geometry:{{method:'drawElements',args:[4,36,5123,0]}},matrices:[0,1]}}]}};
console.log(JSON.stringify(summarizePhase(phase)));
""")
    projection = data["matrixSummary"][0]["perspective"]
    assert projection["verticalFovDegrees"] == pytest.approx(53.130102, abs=1e-5)
    assert projection["aspect"] == 2
    assert projection["near"] == pytest.approx(0.1, abs=1e-6)
    assert projection["far"] == pytest.approx(100, rel=1e-5)
    assert data["matrixSummary"][1]["translation"] == [2, -3, -8]
    assert data["nativeDrawCount"] == 120
    assert data["sampledDrawCount"] == 1
    assert "Camera pose requires" in data["limitations"][1]


def test_cli_bounds_and_duplicate_options() -> None:
    data = node(f"""
import {{parseSceneArgs}} from {json.dumps(MODULE.as_uri())};
const base=['--url','https://example.org','--selector','canvas','--out','new'];
const invalid=[[],[...base,'--initial-wait-ms','-1'],[...base,'--scrolls','1,,2'],[...base,'--sample-ms',''],base.map(x=>x==='https://example.org'?'https://user@example.org':x),[...base,'--scrolls','NaN'],[...base,'--scrolls','-2'],[...base,'--sample-ms','90000'],[...base,'--out','duplicate']];
console.log(JSON.stringify({{scrolls:parseSceneArgs(base).scrolls,rejects:invalid.map(a=>{{try{{parseSceneArgs(a);return false}}catch{{return true}}}})}}));
""")
    assert data["scrolls"] == [1400, 2300, 5000]
    assert len(data["rejects"]) == 9 and all(data["rejects"])


def test_native_browser_matrix_pairing_and_draw_noninterference() -> None:
    """Exercise a real WebGL draw with no Three.js or original renderer globals."""
    runtime = os.environ.get("UI_CLONE_CHROMIUM_PATH")
    if not runtime:
        chromium = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if chromium.exists():
            runtime = str(chromium)
    data = node(
        f"""
import {{installSceneTrace}} from {json.dumps(MODULE.as_uri())};
import {{loadMotionRuntime}} from {json.dumps((ROOT / "scripts/extract/motion-runtime.mjs").as_uri())};
const {{chromium}}=loadMotionRuntime();
const browser=await chromium.launch({{executablePath:{json.dumps(runtime)}}});
try{{
const page=await browser.newPage();
await page.addInitScript(installSceneTrace,{{maxContexts:2,maxPrograms:4,maxUniforms:12,maxBuffers:8,maxDrawSamples:3,maxMatrices:4,maxSampleFrames:2}});
await page.goto('data:text/html,<canvas width="32" height="32"></canvas>');
const result=await page.evaluate(()=>{{return (()=>{{
 const canvas=document.querySelector('canvas'),gl=canvas.getContext('webgl',{{preserveDrawingBuffer:true}});
 if(!gl)throw Error('Native WebGL context unavailable');
 const program=gl.createProgram();
 for(const [type,source] of [[gl.VERTEX_SHADER,'attribute vec2 p;uniform mat4 projectionMatrix,modelViewMatrix;void main(){{gl_Position=projectionMatrix*modelViewMatrix*vec4(p,0.,1.);}}'],[gl.FRAGMENT_SHADER,'precision mediump float;void main(){{gl_FragColor=vec4(1.,0.,0.,1.);}}']]){{const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);gl.attachShader(program,shader)}}
 gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));gl.useProgram(program);
 const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,0,1]),gl.STATIC_DRAW);const p=gl.getAttribLocation(program,'p');gl.enableVertexAttribArray(p);gl.vertexAttribPointer(p,2,gl.FLOAT,false,0,0);
 const identity=new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);
 gl.uniformMatrix4fv(gl.getUniformLocation(program,'projectionMatrix'),false,identity);
 gl.uniformMatrix4fv(gl.getUniformLocation(program,'modelViewMatrix'),false,identity);
 window.__sceneTrace.start('canvas','fixture');gl.drawArrays(gl.TRIANGLES,0,0);for(let i=0;i<5;i++)gl.drawArrays(gl.TRIANGLES,0,3);
 const pixels=new Uint8Array(4);gl.readPixels(16,16,1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
 const phase=window.__sceneTrace.stop();return {{phase,pixel:[...pixels],error:gl.getError()}};
}})()}});
console.log(JSON.stringify(result));
}}finally{{await browser.close()}}
""",
        timeout=40,
    )
    assert data["pixel"] == [255, 0, 0, 255]
    assert data["error"] == 0
    phase = data["phase"]
    assert phase["drawCount"] == 5
    assert len(phase["drawSamples"]) == 3
    assert phase["issues"] == ["Draw sample limit"]
    assert len(phase["matrices"]) == 2
    assert {matrix["name"] for matrix in phase["matrices"]} == {
        "projectionMatrix",
        "modelViewMatrix",
    }
    assert phase["buffers"][0]["byteLength"] == 24
    assert phase["drawSamples"][0]["geometry"]["attributes"]["0"]["size"] == 2
