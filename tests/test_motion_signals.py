"""Read-only motion signal contracts using serializable browser fixtures."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

PROBE = Path(__file__).resolve().parents[1] / "scripts/extract/motion-signals.mjs"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
HARNESS = r"""
import {collectMotionSignals} from 'MODULE';
globalThis.window = {innerWidth:800, innerHeight:600, scrollX:0, scrollY:0};
const forbidden = () => { throw Error('mutation attempted'); };
function element(tag='DIV', extra={}) {
  return Object.assign({tagName:tag, parentElement:null, previousElementSibling:null,
    getBoundingClientRect:()=>({x:0,y:0,top:0,left:0,right:100,bottom:100,width:100,height:100}),
    hasAttribute:()=>false, scrollHeight:100,clientHeight:100,scrollWidth:100,clientWidth:100,
    scrollTop:0, scrollLeft:0, textContent:'SECRET',id:'SECRET',src:'https://secret.test/',
    getContext:forbidden, play:forbidden, pause:forbidden, scrollTo:forbidden,
    addEventListener:forbidden, setAttribute:forbidden}, extra);
}
let nodes=[];
globalThis.document = {documentElement:element('HTML'), getAnimations:()=>[],
 createTreeWalker(){let i=0;return {currentNode:nodes[0]||null,nextNode:()=>nodes[++i]||null};}};
globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1',overflowX:'visible',overflowY:'visible'});
globalThis.fetch=forbidden;
globalThis.requestAnimationFrame=forbidden;
globalThis.setTimeout=forbidden;
class DocumentTimeline {constructor(){this.currentTime=500;}}
function animation(start=0) { return {timeline:new DocumentTimeline(), currentTime:250,
 startTime:start, playState:'running',pending:false,playbackRate:1,cancel:forbidden,
 effect:{target:element(),getTiming:()=>({duration:1000,delay:50,easing:'ease-in',iterations:1}),
 getComputedTiming:()=>({progress:.25,currentIteration:0,activeDuration:1000}),
 getKeyframes:()=>[{offset:0,computedOffset:0,easing:'linear',opacity:'0',backgroundImage:'url(SECRET)'},
 {offset:1,computedOffset:1,easing:'linear',opacity:'1'}]}};}
"""


def sample(tmp_path: Path, setup: str) -> dict[str, Any]:
    script = tmp_path / "fixture.mjs"
    script.write_text(HARNESS.replace("MODULE", PROBE.as_uri()) + setup + r"""
// Re-evaluate the function source without its module closure, as Playwright does.
const isolated=(0,eval)('('+collectMotionSignals.toString()+')');
process.stdout.write(JSON.stringify(isolated()));
""", encoding="utf-8")
    result = subprocess.run(["node", str(script)], check=False, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    return cast(dict[str, Any], json.loads(result.stdout))


def test_native_timings_and_inferred_stagger_are_distinct(tmp_path: Path) -> None:
    report = sample(tmp_path, "document.getAnimations=()=>[animation(100),animation(180)];")
    first = report["waapi"]["items"][0]
    assert first["currentTime"] == 250
    assert first["timing"]["duration"] == 1000
    assert first["timing"]["delay"] == 50
    assert first["computedTiming"]["progress"] == .25
    assert first["keyframes"][0]["values"] == {"opacity": "0"}
    group = report["waapi"]["staggerGroups"][0]
    assert group["inferred"] is True and group["offsetsMs"] == [0, 80]
    assert first["target"]["selector"] == "div:nth-of-type(1)"
    assert "SECRET" not in json.dumps(report)


def test_scroll_timeline_units_and_failed_getters_preserve_later_samples(tmp_path: Path) -> None:
    report = sample(tmp_path, """
const broken=animation();
Object.defineProperty(broken,'currentTime',{get(){throw Error('SECRET');}});
broken.effect.getTiming=()=>{throw Error('SECRET');};
const scroll=animation(); scroll.timeline={constructor:{name:'ScrollTimeline'},currentTime:{value:30,unit:'percent'}};
scroll.currentTime={value:30,unit:'percent'};
document.getAnimations=()=>[broken,scroll,animation()];
""")
    rows = report["waapi"]["items"]
    assert len(rows) == 3 and rows[0]["currentTime"] is None
    assert rows[1]["currentTime"] == {"value": 30, "unit": "percent"}
    assert rows[2]["timing"]["duration"] == 1000
    assert report["issues"] and "SECRET" not in json.dumps(report)
    assert report["waapi"]["staggerGroups"] == []


def test_generated_lenis_handle_is_observed_once(tmp_path: Path) -> None:
    report = sample(tmp_path, """
window.lenis={version:'decoy'};
window.__lenis=window.Lenis={scrollTo:forbidden,options:{wheelMultiplier:0.5}};
""")
    instances = report["lenis"]["instances"]
    assert len(instances) == 1
    assert instances[0]["source"] == "window.__lenis"
    assert instances[0]["options"]["wheelMultiplier"] == .5


def test_public_runtimes_are_read_without_driving_them(tmp_path: Path) -> None:
    report = sample(tmp_path, """
const tween={targets:()=>[element()],duration:()=>2,delay:()=>.2,startTime:()=>1,
 progress:()=>.3,timeScale:()=>1,paused:()=>false,isActive:()=>true,vars:{ease:'power2.out',stagger:.1},play:forbidden};
window.gsap={globalTimeline:{getChildren:()=>[tween]}};
window.ScrollTrigger={getAll:()=>[{trigger:element(),start:10,end:500,progress:.4,isActive:true,vars:{scrub:1}}]};
window.lenis={scrollTo:forbidden,animatedScroll:12,targetScroll:100,velocity:8,direction:1,
 isScrolling:'smooth',isStopped:false,options:{lerp:.1,duration:1.2,smoothWheel:true}};
window.Lenis=class Lenis {};
""")
    assert report["gsap"]["items"][0]["seconds"]["duration"] == 2
    assert report["gsap"]["items"][0]["ease"] == "power2.out"
    assert report["gsap"]["scrollTriggers"][0]["start"] == 10
    assert report["gsap"]["scrollTriggers"][0]["scrub"] == 1
    assert len(report["lenis"]["instances"]) == 1
    assert report["lenis"]["instances"][0]["animatedScroll"] == 12
    assert report["lenis"]["instances"][0]["options"]["lerp"] == .1


def test_media_canvas_and_scroller_hints_do_not_acquire_context_or_frames(tmp_path: Path) -> None:
    report = sample(tmp_path, """
nodes=[element('VIDEO',{currentTime:2.5,duration:10,paused:false,readyState:4,
 getVideoPlaybackQuality:()=>({totalVideoFrames:75,droppedVideoFrames:2}),requestVideoFrameCallback:forbidden}),
 element('CANVAS',{width:1600,height:1200}),
 element('SECTION',{scrollHeight:1000,clientHeight:100,hasAttribute:name=>name==='data-framer-name'})];
globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1',overflowY:'auto',overflowX:'hidden'});
""")
    assert report["media"][0]["currentTime"] == 2.5
    assert report["media"][0]["frameCounters"]["totalVideoFrames"] == 75
    assert report["canvases"][0]["contextKind"] == "unknown"
    assert report["scrollers"][0]["scrollHeight"] == 1000
    assert report["framerMotion"]["status"] == "inferred"
    assert report["framerMotion"]["uncertainty"]
    assert "SECRET" not in json.dumps(report)


def test_bounds_and_unavailable_runtime_are_explicit(tmp_path: Path) -> None:
    report = sample(tmp_path, """
document.getAnimations=()=>Array.from({length:200},()=>animation());
nodes=Array.from({length:1600},()=>element());
Object.defineProperty(window,'gsap',{get(){throw Error('SECRET');}});
""")
    assert len(report["waapi"]["items"]) == 128
    assert report["waapi"]["truncated"] is True
    assert report["dom"] == {"scanned": 1500, "truncated": True, "truncatedCollections": []}
    assert report["gsap"]["status"] == "unavailable"
    assert report["issues"] and report["diagnosticOnly"] is True


def test_collection_limits_and_long_target_paths_are_visible(tmp_path: Path) -> None:
    report = sample(tmp_path, """
nodes=Array.from({length:40},()=>element('VIDEO'));
const a=animation(); let parent=a.effect.target;
for(let i=0;i<10;i++){parent.parentElement=element();parent=parent.parentElement;}
document.getAnimations=()=>[a];
""")
    assert len(report["media"]) == 32
    assert report["dom"]["truncatedCollections"] == ["media"]
    assert report["waapi"]["items"][0]["target"]["selectorScope"] == "suffix-not-unique"
