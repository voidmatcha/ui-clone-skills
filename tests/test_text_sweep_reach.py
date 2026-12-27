"""The text capture has to reach the end of a long page, and stay bounded on an endless one."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from ui_clone.fast import qa_text

HARNESS = """
let now=0, y=0; const HEIGHT=%d, GROW=%d;
const page=()=>HEIGHT+GROW*Math.floor(y/900);
globalThis.performance={now:()=>now};
globalThis.setTimeout=(f,ms)=>{now+=ms;queueMicrotask(f);return 1;};
globalThis.requestAnimationFrame=(f)=>{now+=16;queueMicrotask(f);return 1;};
globalThis.innerHeight=900;
Object.defineProperty(globalThis,'scrollY',{get:()=>y});
globalThis.scrollTo=(a,b)=>{y=Math.max(0,Math.min(page()-900,typeof a==='object'?a.top:b));};
globalThis.window=globalThis;
globalThis.MutationObserver=class{observe(){}disconnect(){}};
const style={getPropertyValue:()=>'',getPropertyPriority:()=>'',setProperty(){},removeProperty(){}};
const el={get scrollHeight(){return page();},innerText:'copy',style};
globalThis.getComputedStyle=()=>({overflowY:'visible'});
globalThis.document={body:el,documentElement:el,scrollingElement:el,getElementsByTagName:()=>[1]};
globalThis.__uiCloneRuntimeTextState={samples:[],sampleTimesMs:[],blocks:[],records:[]};
globalThis.__uiCloneCollectRuntimeText=()=>{globalThis.__uiCloneRuntimeTextState.samples.push({records:[]});return '[]';};
Promise.resolve(eval(%s)).then(v=>console.log(typeof v==='string'?v:JSON.stringify(v)));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node unavailable")
@pytest.mark.parametrize(("height", "grow", "reached", "steps"), [
    (9000, 0, True, 48), (41673, 0, True, 96), (200000, 0, False, 96), (9000, 9000, False, 96),
])
def test_sweep_reaches_the_end_of_long_pages(height: int, grow: int, reached: bool, steps: int) -> None:
    code = HARNESS % (height, grow, json.dumps(qa_text._SWEEP_JS))
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-800:]
    result = json.loads(done.stdout)
    assert result["reachedEnd"] is reached
    assert result["steps"] <= steps
