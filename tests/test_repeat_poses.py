"""A controlled pose rejects ambiguity, external seeks and shutter-time drift."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'scripts/extract/repeat-poses.mjs'

FIXTURE = r"""
import {preparePoses, seekPose, readPose} from MODULE;
import assert from 'node:assert/strict';
const kind=KIND;
const config={kind,selector:'.target',name:'reveal'};
const target={isConnected:true,textContent:'reference text',
 getBoundingClientRect:()=>({x:4,y:5,width:40,height:40,left:4,top:5,right:44,bottom:45})};
let targetCount=1,active=true,extra=false,offset=0,duration=1000;
const timing={duration:1000,delay:250,endDelay:0,iterations:1,iterationStart:0,fill:'both',easing:'ease-in'};
const animation={animationName:'reveal',id:'',timeline:null,playbackRate:1,
 playState:'running',pending:false,currentTime:0,
 effect:{target,getTiming:()=>({...timing}),getKeyframes:()=>[{opacity:0},{opacity:1}]},
 pause(){this.playState='paused';active=false;return this},
 paused(){return !active},totalDuration:()=>duration/1000,
 totalTime(value){if(value!==undefined){this.currentTime=value*1000;return this}return this.currentTime/1000},
 repeat:()=>0,timeScale:()=>1,targets:()=>[target],vars:{id:'reveal'}};
const document={hidden:false,timeline:{},querySelectorAll:()=>Array(targetCount).fill(target)};
animation.timeline=document.timeline;
target.getAnimations=()=>extra?[animation,{id:'reveal',playState:'paused'}]:[animation];
const window={gsap:{getById:()=>animation,globalTimeline:{getChildren:()=>extra?[animation,animation]:[animation]}}};
const style=()=>({opacity:String(animation.currentTime/1000+offset),transform:'none',filter:'none',
 clipPath:'none',backgroundColor:'white',color:'black',visibility:'visible',display:'block'});
Object.assign(globalThis,{document,window,getComputedStyle:style,innerWidth:1000,innerHeight:800});
const page={evaluate:(fn,arg)=>Promise.resolve(fn(arg))};
SCENARIO
"""


def execute(kind: str, scenario: str) -> None:
    code = FIXTURE.replace('MODULE', json.dumps(MODULE.as_uri())).replace('KIND', json.dumps(kind))
    code = code.replace('SCENARIO', scenario)
    proc = subprocess.run(
        ['node', '--input-type=module', '-e', code], capture_output=True, text=True, timeout=10, cwd=ROOT
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize('kind', ['waapi', 'gsap'])
def test_delayed_timeline_keeps_authored_clock_and_exact_pose(kind: str) -> None:
    execute(kind, """
const prepared=await preparePoses(page,config);
assert.equal(prepared.activeDurationMs,1000);
assert.equal(prepared.delayMs,kind==='waapi'?250:0);
const pose=await seekPose(page,config,.25);
assert.equal(pose.localTimeMs,kind==='waapi'?500:250);
assert.deepEqual(await readPose(page,config,.25),pose);
await seekPose(page,config,1);
assert.equal((await readPose(page,config,1)).localTimeMs,kind==='waapi'?1250:1000);
assert.equal(timing.easing,'ease-in');
""")


@pytest.mark.parametrize('kind', ['waapi', 'gsap'])
@pytest.mark.parametrize('change', [
    'targetCount=0', 'targetCount=2', 'extra=true',
    'animation.currentTime+=10', "animation.playState='running';active=true",
    'offset=.001', "target.textContent='changed'", 'document.hidden=true',
    "if(kind==='waapi')timing.duration=2000;else duration=2000",
])
def test_mutations_cannot_validate_a_controlled_frame(kind: str, change: str) -> None:
    execute(kind, f"""
await preparePoses(page,config);
await seekPose(page,config,.5);
{change};
await assert.rejects(readPose(page,config,.5));
""")


@pytest.mark.parametrize('kind', ['waapi', 'gsap'])
def test_unknown_pose_and_repeated_preparation_fail(kind: str) -> None:
    execute(kind, """
await assert.rejects(seekPose(page,config,.5));
await preparePoses(page,config);
await assert.rejects(preparePoses(page,config));
await assert.rejects(readPose(page,config,.5));
await seekPose(page,config,.25);
await assert.rejects(readPose(page,config,.5));
for(const value of [-1,1.1,NaN,Infinity])await assert.rejects(seekPose(page,config,value));
""")


@pytest.mark.parametrize('change', [
    'timing.iterations=Infinity', 'timing.duration=0', "timing.duration='auto'",
    'timing.iterationStart=.5', 'animation.timeline={}', 'animation.playbackRate=-1', 'animation.playbackRate=Infinity',
    'timing.endDelay=-100', "animation.effect.pseudoElement='::before'",
])
def test_unsupported_waapi_timelines_fail_before_capture(change: str) -> None:
    execute('waapi', f'{change};await assert.rejects(preparePoses(page,config));')


def test_gsap_id_must_control_the_requested_target() -> None:
    execute('gsap', "animation.targets=()=>[{}];await assert.rejects(preparePoses(page,config));")
