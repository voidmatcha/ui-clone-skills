"""Regression tests for translating repeated reference input into scaffold drivers."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
DRIVERS = ROOT / "skills/visual-debug/scripts/lib/emit_scroll_helpers.py"


def _generate(tmp_path: Path, plan: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    file = tmp_path / "generation-plan.json"
    file.write_text(json.dumps(plan), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(DRIVERS), str(file), str(tmp_path)],
        capture_output=True, text=True, timeout=15,
    )


def _smooth(**kwargs: Any) -> dict[str, Any]:
    return {"smoothScroll": {
        "required": True, "config": {"duration": 23, "lerp": 0.4},
        "controllerRule": {"wheelMultiplier": 0.8, "roundTarget": False, **kwargs},
    }}


def test_live_curve_overrides_stale_literals(tmp_path: Path) -> None:
    proc = _generate(tmp_path, _smooth(durationMs=550, samples=[(i/1024)**2 for i in range(1025)]))
    assert proc.returncode == 0, proc.stderr
    code = (tmp_path / "src/lib/SmoothScroll.tsx").read_text()
    assert "duration: 0.55" in code and "easing: measuredEasing" in code
    assert "wheelMultiplier: 0.8" in code and "lerp: 0.4" not in code
    assert code.index("prefers-reduced-motion") < code.index("new Lenis(")
    proc = _generate(tmp_path, _smooth(lerp=.15))
    assert proc.returncode == 0, proc.stderr
    code = (tmp_path / "src/lib/SmoothScroll.tsx").read_text()
    assert "lerp: 0.15" in code and "duration:" not in code and "measuredEasing" not in code


@pytest.mark.parametrize("invalid", [
    {"lerp": True}, {"lerp": .1, "roundTarget": True}, {"lerp": 0}, {"lerp": .3, "infinite": True},
    {"lerp": .1, "wheelMultiplier": float("inf")}, {"durationMs": 500, "samples": [0, 1]},
    {"durationMs": 500, "samples": [0] * 1024 + ["() => alert()"]},
    {"durationMs": 500, "samples": [0] * 1024 + [float("nan")]},
])
def test_bad_rule_never_emits_default_scroll(tmp_path: Path, invalid: dict[str, Any]) -> None:
    assert _generate(tmp_path, _smooth(**invalid)).returncode != 0
    assert not (tmp_path / "src/lib/SmoothScroll.tsx").exists()


@pytest.mark.parametrize("key,value", [
    ("label", "Accept all"), ("hash", "https://example.org"),
    ("resultPhase", "story"), ("durationMs", False), ("points", [[1, 0]]),
    ("rootTheme", "auto"),
    ("media", {"video": "video", "cover": ".shade", "points": [1] * 41}),
    ("media", {"video": "video", "cover": ".shade", "points": [1] * 40 + [0], "regions": ["header"]}),
    ("media", {"video": "video", "cover": ".shade", "points": [1] * 40 + [0],
               "settle": {"phase": "ready", "delayMs": 700}}),
    ("sampledIntro", {"selector": ".bar", "property": "all", "samples": []}),
    ("sampledIntro", {"selector": ".bar", "property": "translate",
                      "samples": [[0, "10px"], [100, "5px"], [90, "0px"]]}),
    ("sampledIntro", {"selector": ".bar", "property": "translate",
                      "samples": [[0, "10px"], [100, "10px"], [200, "0px"]]}),
])
def test_refuse_unsupported_entrances(tmp_path: Path, key: str, value: Any) -> None:
    entry = {"panel": ".notice", "selector": "#deny", "label": "Deny", "durationMs": 400,
             "hash": "", "points": [[1, 0]] * 21, key: value}
    assert _generate(tmp_path, {"entryDismissal": entry}).returncode != 0
    assert not (tmp_path / "src/lib/EntryDismissal.tsx").exists()


def test_sampled_intro_requires_a_single_matching_transition(tmp_path: Path) -> None:
    entry = {"panel": ".notice", "selector": "#deny", "label": "Deny", "durationMs": 400,
             "hash": "", "points": [[1, 0]] * 21, "sampledIntro": {
                 "selector": ".notice-inner", "property": "translate",
                 "samples": [[0, "110px"], [70, "35px"], [190, "0px"]],
             }}
    proc = _generate(tmp_path, {"entryDismissal": entry})
    assert proc.returncode == 0, proc.stderr
    code = (tmp_path / "src/lib/EntryDismissal.tsx").read_text()
    assert '"until": 190' in code and "110px" not in code
    assert "getComputedStyle(node).transitionProperty !== track.property" in code
    assert "!panel.contains(node) || !node.contains(button)" in code
    assert "window.setTimeout(restore, remaining)" in code and code.count("restoreIntro?.()") == 2


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_playback_checkpoints_preserve_missing_first_frames_and_invalid_clocks() -> None:
    script = """
import {playbackTiming, playbackCheckpoints} from './scripts/extract/input-reconstruction.mjs';
import assert from 'node:assert/strict';
const start={paused:true,seconds:0,ready:4};
const frame=(mediaTime,presentedFrames,display)=>({mediaTime,presentedFrames,
  presentationTime:display-5,expectedDisplayTime:display,now:display+3});
const raw={initial:start,click:{...start,timestamp:200},events:[{name:'play',timestamp:210}],
  frames:[frame(.04,2,300),frame(.08,3,340),frame(.12,4,380)]};
const run=(v=raw,points=[.01,.06,.1,.2],options)=>playbackCheckpoints(v,points,options);
assert.equal(playbackTiming(raw).issue,'missing-advancing-frame');
const measured=run();
assert.equal(measured.initialFrameGap,1);
assert.equal(measured.skippedFrames,0);
assert.deepEqual(measured.points.map(p=>p.status),['missed','observed','observed','uncovered']);
assert.deepEqual(measured.points[1],{seconds:.06,status:'observed',mediaSeconds:[.04,.08],
  displayMs:[100,140],presentedFrames:[2,3],callbackDelayMs:[3,3]});
assert.deepEqual(run(raw,[.08]).points[0].mediaSeconds,[.04,.08]);
for(const points of [[0],[-1],[NaN],['0.5'],[.2,.1],[.1,.1],Array(101).fill(.1)])
  assert.throws(()=>run(raw,points),TypeError);
assert.throws(()=>run(raw,[],{maxCallbackDelayMs:Infinity}),TypeError);
assert.deepEqual(run(raw,[]).points,[]);
assert.equal(run(null).points[0].status,'uncovered');
assert.equal(run({...raw,incomplete:true}).points[0].status,'uncovered');
assert.equal(run({...raw,frames:[]}).points[0].status,'uncovered');
assert.equal(run({...raw,frames:[raw.frames[0]]},[.1]).points[0].status,'uncovered');
const skipped=structuredClone(raw);skipped.frames[1].presentedFrames=4;skipped.frames[2].presentedFrames=5;
assert.equal(run(skipped).skippedFrames,1);
assert.equal(run(skipped).points[1].status,'missed');
assert.equal(run(skipped).points[2].status,'observed');
const late=structuredClone(raw);late.frames[1].now+=101;late.frames[2].now+=101;
assert.equal(run(late).points[1].status,'overdue');
assert.equal(run(late, [.06], {maxCallbackDelayMs:104}).points[0].status,'observed');
for(const [index,changes] of [[0,{mediaTime:-1}],[0,{mediaTime:NaN}],
  [1,{mediaTime:.01}],[1,{mediaTime:.04}],[1,{presentationTime:290}],
  [1,{expectedDisplayTime:294}],[1,{now:300}],[1,{presentedFrames:2}],[1,{now:NaN}]]){
  const bad=structuredClone(raw);Object.assign(bad.frames[index],changes);
  assert.ok(run(bad).points.every(p=>p.status==='ambiguous'));
  assert.ok(run(bad).points.every(p=>!p.displayMs));
}
for(const changes of [{initial:{...start,seconds:.1}}, {click:{...start,paused:false,timestamp:200}},
  {events:[{name:'play',timestamp:100}]},{events:[{name:'seeking',timestamp:210}]},
  {events:[]},{events:[{name:'play',timestamp:210},{name:'play',timestamp:250}]},
  {events:[{name:'play',timestamp:210},{name:'ratechange',timestamp:220}]},
  {events:[{name:'pause',timestamp:210}]},{events:[{name:'play',timestamp:NaN}]}]){
  assert.equal(run({...raw,...changes}).points[0].status,'ambiguous');
}
const before=structuredClone(raw);before.frames[0]=frame(0,1,190);
assert.equal(run(before,[.02]).points[0].reason,'before-input');
assert.equal(playbackTiming(raw).issue,'missing-advancing-frame');
// A contiguous tail cannot repair lost zero-time frames or pre-click playback.
const missingZero=structuredClone(raw);missingZero.frames[0].mediaTime=0;
assert.equal(playbackTiming(missingZero).issue,'missing-advancing-frame');
assert.equal(run(missingZero).points[2].status,'observed');
const started=structuredClone(raw);started.frames[0]=frame(.04,1,190);
started.frames[1].presentedFrames=2;started.frames[2].presentedFrames=3;
const clean=structuredClone(started);clean.frames[0]=frame(0,1,190);
assert.equal(playbackTiming(clean).advancingFrameMs,140);
for (const receipt of [started,{...clean,events:[]},{...clean,events:[...clean.events,...clean.events]},
    {...clean,click:{...clean.click,timestamp:-1}}]) {
  assert.equal(playbackTiming(receipt).issue,'unconfirmed-start');
  assert.ok(run(receipt).points.every(p=>p.status==='ambiguous'));
}
const reversed=structuredClone(clean);
reversed.frames[1].expectedDisplayTime=reversed.frames[1].presentationTime-1;
assert.equal(playbackTiming(reversed).issue,'missing-advancing-frame');
const laterGap=structuredClone(clean);laterGap.frames[2].presentedFrames++;
assert.equal(playbackTiming(laterGap).advancingFrameMs,140);
assert.equal(run(laterGap).points[2].status,'missed');
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_repeated_visits_and_no_click_control(tmp_path: Path) -> None:
    script = """
import {reconstructInputs, playbackTiming} from './scripts/extract/input-reconstruction.mjs';
import assert from 'node:assert/strict';
const fixture = (origin, click) => ({
  origin, width:1024, height:768, url:'https://example.org/',
  exit:{click, selector:'#no', panel:'section.notice', label:'Decline', hash:'',
    phase:null, resultPhase:null, dcl:10, frames:Array.from({length:61}, (_,i) => {
      const ms=20*i+10, f=click ? Math.max(0, (ms-click)/200) : 0;
      return {ms, gone:f>=1, opacity:Math.max(0,1-f), dy:4*f};
    })},
});
const first=fixture(1,210), repeat=fixture(2,230), idle=fixture(3,null);
const run=(a=first,b=repeat,c=idle)=>reconstructInputs(a,b,c);
const plan=run();
assert.equal(plan.entryDismissal.durationMs,200);
assert.deepEqual(plan.entryDismissal.points[10],[.5,2]);
assert.throws(()=>run(first,first));
assert.throws(()=>run(first,{...repeat,width:768}));
assert.throws(()=>reconstructInputs(first,repeat));
assert.throws(()=>run(first,repeat,repeat));
const unstable=fixture(3,null);
unstable.exit.frames[30].gone=true;
assert.throws(()=>run(first,repeat,unstable));
assert.throws(()=>run(first,repeat,{...idle,exit:{...idle.exit,frames:idle.exit.frames.slice(0,21)}}));
const premature=fixture(3,230);
premature.exit.frames[2].gone=true;
assert.throws(()=>run(first,premature));
const long=fixture(3,230);
long.exit.frames.forEach(f=>{f.gone=f.ms>700});
assert.throws(()=>run(first,long));
const rule={roundTarget:false,wheelMultiplier:1,lerp:.15};
const a={...first,exit:null,source:'global',rule}, b={...a,origin:2};
assert.deepEqual(reconstructInputs(a,b).smoothScroll.controllerRule,rule);
assert.throws(()=>reconstructInputs(a,{...b,rule:{...rule,lerp:.2}}));
// Loading delay changes the wall clock but preserves the video-time curve.
function mediaVisit(origin, delay) {
  const visit=fixture(origin,delay===null?null:210);
  visit.exit.media={video:'video.hero',cover:'.curtain'};
  visit.exit.frames=Array.from({length:201}, (_,i)=>{
    const ms=10+i*20, paused=delay===null||ms<210;
    const seconds=paused?0:Math.max(0,(ms-210-delay)/1000);
    return {ms,paused,seconds,gone:!paused&&ms>=410,coverOpacity:Math.max(0,1-seconds/2)};
  });
  return visit;
}
const one=mediaVisit(4,100), two=mediaVisit(5,700), still=mediaVisit(6,null);
const enrich=(v,w,c)=>reconstructInputs(first,repeat,idle,[v,w,c]);
const combined=enrich(one,two,still);
assert.equal(combined.entryDismissal.media.points[20],.5);
assert.equal(combined.entryDismissal.durationMs,200);
assert.throws(()=>enrich(one,one,still));
assert.throws(()=>enrich(one,{...two,url:'https://other.example.org/'},still));
const bad=mediaVisit(7,100);
bad.exit.frames[33].seconds+=.8;
assert.throws(()=>enrich(one,bad,still));
for (const [index, changes] of [[10,{seconds:.21}], [10,{seconds:-1}], [12,{coverOpacity:.2}],
    [20,{ms:NaN}], [22,{ms:410}], [25,{paused:undefined}], [30,{coverOpacity:'0.85'}]]) {
  const v=mediaVisit(7,700);
  Object.assign(v.exit.frames[index],changes);
  assert.throws(()=>enrich(one,v,still));
}
const gap=mediaVisit(7,700);
gap.exit.frames.splice(46,5);
assert.throws(()=>enrich(one,gap,still));
still.exit.frames[40].coverOpacity=0;
assert.throws(()=>enrich(one,two,still));
still.exit.frames[40].coverOpacity=1;
for(const {exit} of [first,repeat,idle]) {
  exit.phase='welcome';
  exit.resultPhase=exit.click?'opening':'welcome';
  exit.frames.forEach(f=>{f.theme='dark'});
}
assert.equal(run().entryDismissal.rootTheme,'dark');
idle.exit.frames[10].theme='light';
assert.throws(()=>run());
idle.exit.frames[10].theme='dark';
for(const {exit} of [one,two,still]) {
  exit.phase='welcome';
  exit.resultPhase=exit.click?'interactive':'welcome';
  exit.media.regions=['header.nav','section.content'];
  exit.frames.forEach(f=>{
    f.phase=f.paused?'welcome':f.ms<2210?'opening':'interactive';
    f.inert=[f.paused,f.paused];
  });
}
const scenes=enrich(one,two,still);
assert.deepEqual(scenes.entryDismissal.media.settle,{phase:'interactive',delayMs:2000});
// Missing wall time while the player is loading cannot certify continuous
// phase coverage. Keep the independently observed media-time curve.
for(const removed of [4, 5, 11]) {
  const loading=structuredClone(two);
  loading.exit.frames.splice(25,removed);
  const media=enrich(one,loading,still).entryDismissal.media;
  assert.deepEqual(media.points,scenes.entryDismissal.media.points);
  assert.deepEqual(media.settle,removed===4 ? scenes.entryDismissal.media.settle : undefined);
}
const full=[one,two,still].map(v=>structuredClone(v));
for(const v of full)for(const frame of v.exit.frames)Object.assign(frame,{opacity:frame.gone?0:1,dy:0});
const single=reconstructInputs(...full);
assert.equal(single.entryDismissal.resultPhase,'opening');
assert.deepEqual(single.entryDismissal.media,scenes.entryDismissal.media);
const start={paused:true,seconds:0,ready:0};
const raw={initial:start,click:{...start,timestamp:200},
  events:[{name:'play',timestamp:210},{name:'playing',timestamp:440}],frames:[
    {mediaTime:0,presentationTime:190,expectedDisplayTime:202,presentedFrames:1},
    {mediaTime:.04,presentationTime:480,expectedDisplayTime:498,presentedFrames:2}]};
assert.deepEqual(playbackTiming(raw),{readyAtClick:0,playMs:10,waitingMs:null,
  loadedDataMs:null,playingMs:240,advancingFrameMs:298});
assert.equal(playbackTiming({...raw,click:null}).issue,'missing-click');
assert.equal(playbackTiming({...raw,incomplete:true}).advancingFrameMs,null);
assert.equal(playbackTiming({...raw,frames:raw.frames.slice(1)}).issue,'missing-advancing-frame');
assert.equal(playbackTiming({...raw,initial:{...start,seconds:1}}).issue,'unconfirmed-start');
for(const v of [one,still]) {
  const copy=structuredClone(v);
  copy.exit.frames[20].inert[0]=!copy.exit.frames[20].inert[0];
  assert.throws(()=>v===still?enrich(one,two,copy):enrich(copy,two,still));
}
const rebound=structuredClone(two);
rebound.exit.media.regions.reverse();
assert.throws(()=>enrich(one,rebound,still));
const stall=structuredClone(two);
stall.exit.frames.splice(5,5);
assert.equal(enrich(one,stall,still).entryDismissal.media.settle,undefined);
const mismatch=structuredClone(two);
mismatch.exit.frames.at(-1).phase='welcome';
assert.throws(()=>enrich(one,mismatch,still));
console.log(JSON.stringify(scenes));
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    proc = _generate(tmp_path, json.loads(result.stdout))
    assert proc.returncode == 0, proc.stderr
    code = (tmp_path / "src/lib/EntryDismissal.tsx").read_text()
    assert "event.isTrusted" in code and "button.form" in code
    assert "document.cookie" not in code and "localStorage" not in code and ".click()" not in code
    assert 'composite: "add"' in code and "slide?.cancel()" in code
    assert 'video.currentTime' in code and 'cover.getAttribute("aria-hidden")' in code
    assert "if (video.currentTime > 0)" in code and "isEntryMedia" in code
    assert 'root.hasAttribute("data-theme")' in code and "clearTimeout(timer)" in code
    assert code.index("if (!event.isTrusted") < code.index('removeAttribute("inert")')
    assert "if (t >= 2) revealed = true" in code
    assert "[aria-hidden=true i]" in code and "cancelAnimationFrame(phaseFrame)" in code
    assert code.index("if (video.paused)") < code.index("}, settle.delayMs)")
