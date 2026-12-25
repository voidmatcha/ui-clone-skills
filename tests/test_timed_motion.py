"""Offline controls for independent clock, path and exit diagnostics."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "skills/visual-debug/scripts/timed-motion.mjs"
PREAMBLE = """
import assert from 'node:assert/strict';
import {compareTimedMotion,inspectExit,planTimingReads} from './timed-motion.mjs';
const plan={clock:'input',targetsMs:[0,50,100],maxGapMs:30,
  limits:{position:0.001,speed:0.001,path:0.001}};
const track=(id,inputMs,fn=t=>t/5,step=25)=>({
  id, inputMs, unit:'px', subjectKey:'card', width:800, height:600,
  frames:Array.from({length:1+Math.ceil(100/step)},(_,i)=>({
    ms:inputMs+i*step,wallMs:1700000000000+i*step,value:fn(i*step)
  })),
});
const ref=track('first',30), repeat=track('second',700,undefined,21), impl=track('third',990);
const run=(candidate=impl,control=repeat,options=plan)=>compareTimedMotion({ref,repeat:control,impl:candidate},options);
"""


def run_node(tmp_path: Path, body: str) -> None:
    if not shutil.which("node"):
        pytest.skip("Node is required")
    shutil.copyfile(MODULE, tmp_path / MODULE.name)
    core = tmp_path / "motion-fit"
    core.mkdir()
    for name in ("package.json", "timing.js", "frame-gap.js"):
        shutil.copyfile(MODULE.parent / "motion-fit" / name, core / name)
    subprocess.run(
        ["node", "--input-type=module", "-e", PREAMBLE + body],
        cwd=tmp_path, check=True, timeout=15,
    )


def test_independent_origins_no_phase_search_or_averaging(tmp_path: Path) -> None:
    run_node(tmp_path, """
const clean=run();
assert.equal(clean.status,'within-limits');
assert.equal(clean.diagnosticOnly,true);
assert.equal(clean.acceptanceEligible,false);
assert.deepEqual(clean.samples.repeat.points[1].bracketMs,[42,63]);
assert.equal(clean.pairs['repeat-impl'].speed.observed,2);
assert.equal(run(track('late',0,t=>(t-25)/5)).status,'different');
assert.equal(run(track('slow',0,t=>t/10)).status,'different');
const stopped=run(track('flat',0,()=>10));
assert.deepEqual(stopped.stationary,['impl']);
assert.equal(stopped.status,'different');
assert.equal(run(impl,track('repeat',0,()=>10)).status,'reference-variable');
const reverse=run(track('bounce',0,t=>t===25?-5:t/5));
assert.equal(reverse.status,'different');
assert.equal(reverse.pairs['ref-impl'].position.maximum,0);
assert.equal(reverse.pairs['ref-impl'].speed.maximum,0);
assert.deepEqual(reverse.pairs['ref-impl'].path.errors,[10,0]);
// Match the first visit within tolerance but disagree with the repeat.
const wide={...plan,limits:{...plan.limits,position:1}};
assert.equal(run(track('a',0,t=>t/5+.75),track('b',0,t=>t/5-.75),wide).status,'different');
""")


def test_clocks_gaps_and_invalid_pairs_remain_visible(tmp_path: Path) -> None:
    run_node(tmp_path, """
const wall={...plan,clock:'wall',wallDriftMs:1,targetsMs:plan.targetsMs.map(t=>t+1700000000000)};
assert.equal(run(impl,repeat,wall).status,'within-limits');
const jump=structuredClone(impl);jump.frames[2].wallMs+=5;
assert.equal(run(jump,repeat,wall).samples.impl.issue,'wall-clock-jump');
const native=structuredClone(impl);native.frames.forEach(f=>{f.wallMs+=18000});
const later=run(native,repeat,wall);
assert.equal(later.status,'unresolved');
assert.equal(later.pairs['ref-impl'].position.observed,0);
assert.equal(later.pairs['ref-impl'].position.planned,3);
assert.equal(later.pairs['ref-repeat'].position.observed,3);
const gap=structuredClone(impl);gap.frames.splice(1,1);
const check=run(gap);
assert.equal(check.status,'unresolved');
assert.equal(check.pairs['ref-impl'].position.observed,3);
assert.deepEqual(check.pairs['ref-impl'].path.errors,[null,0]);
for (const v of [{width:1},{height:1},{unit:'s'},{subjectKey:'other'},{id:'first'},
    {incomplete:true},{inputMs:null},{frames:[]},{frames:[...impl.frames].reverse()}]) {
  const held=run({...impl,...v});
  assert.equal(held.status,'unresolved');
  assert.equal(held.pairs['ref-repeat'].position.observed,3);
  assert.equal(held.pairs['ref-impl'].position.observed,0);
}
for (const val of [NaN,Infinity,'0',null]) {
  const invalid=structuredClone(impl);invalid.frames[2].value=val;
  const result=run(invalid);
  assert.equal(result.status,'unresolved');
  assert.deepEqual(result.pairs['ref-impl'].position.errors,[0,null,0]);
  assert.equal(result.pairs['ref-impl'].speed.observed,0);
}
for(const invalid of [{targetsMs:[1,1]},{maxGapMs:Infinity},{limits:{}},{period:0},{clock:'wall'}])
  assert.throws(()=>run(impl,repeat,{...plan,...invalid}));
""")


def test_wrap_direction_and_undersampling(tmp_path: Path) -> None:
    run_node(tmp_path, """
const spin=(id,offset,step)=>track(id,100,t=>(355+offset+t/5)%360,step);
const check=impl=>compareTimedMotion({ref:spin('a',0,25),repeat:spin('b',0,21),impl},
  {...plan,period:360});
const clean=check(spin('c',0,17));
assert.equal(clean.status,'within-limits');
assert.equal(clean.samples.ref.intervals[0].speed,200);
assert.equal(check(spin('d',180,25)).status,'different');
const ambiguous=spin('e',0,25);ambiguous.frames[1].value=175;
assert.equal(check(ambiguous).status,'unresolved');
""")


def test_random_departure_order_checks_identities_and_full_window(tmp_path: Path) -> None:
    run_node(tmp_path, """
const ids=['a','b','c'];
const spec={ids,fromMs:0,toMs:60,maxGapMs:20};
const inspect=rows=>inspectExit(rows.map((present,i)=>({present,ms:i*20})),spec);
const clean=inspect([ids,['c','a'],['c'],[]]);
assert.equal(clean.status,'one-way');
assert.equal(clean.acceptanceEligible,false);
const shuffled=inspect([ids,['b','c'],['a'],[]]);
assert.deepEqual(shuffled.reentered,[{ms:40,key:'a'}]);
assert.equal(shuffled.status,'different');
assert.equal(inspect([ids,['c','b'],['c'],['c']]).status,'different');
assert.equal(inspect([ids,['b','b'],['b'],[]]).status,'unresolved');
assert.equal(inspect([ids,['b'],null,[]]).status,'unresolved');
assert.equal(inspect([['a'],['a'],['a'],[]]).status,'unresolved');
assert.equal(inspect([ids,[],[]]).status,'unresolved');
assert.equal(inspectExit([{ms:0,present:ids},{ms:60,present:[]}],spec).status,'unresolved');
const straddle=[{ms:-5,present:ids},{ms:10,present:['a']},{ms:30,present:['a']},
  {ms:50,present:['a']},{ms:65,present:[]}];
const unclear=inspectExit(straddle,spec);
assert.equal(unclear.status,'unresolved');
assert.deepEqual(unclear.issues.map(i=>i.reason),['ambiguous-start','ambiguous-end']);
assert.throws(()=>inspectExit([],{...spec,ids:['a','a']}));
""")


def test_equal_endpoints_do_not_hide_a_reversed_excursion(tmp_path: Path) -> None:
    run_node(tmp_path, """
const pulse=(id,sign)=>track(id,300,t=>t===25?5*sign:0);
const data={ref:pulse('a',1),repeat:pulse('b',1),impl:pulse('c',-1)};
const report=compareTimedMotion(data,plan);
const pair=report.pairs['ref-impl'];
assert.equal(report.status,'different');
assert.equal(pair.position.maximum,0);
assert.equal(pair.speed.maximum,0);
assert.equal(pair.path.maximum,0);
assert.equal(pair.interior.maximum,10);
assert.equal(pair.interior.worst.ms,25);
assert.equal(pair.interior.bothObserved,2);
assert.equal(pair.positionEvidence.direct.compared,5);
assert.equal(pair.positionEvidence.direct.maximum,10);
assert.equal(pair.positionEvidence.interpolated.maximum,null);
data.impl.frames[1].gapBefore=true;
const partial=compareTimedMotion(data,plan);
assert.equal(partial.status,'unresolved');
assert.equal(partial.pairs['ref-impl'].interior.skippedIntervals,1);
""")


def test_advice_preserves_the_original_report_and_rejects_validation_data(tmp_path: Path) -> None:
    run_node(tmp_path, """
const sample=(id,times)=>({...track(id,0),inputEvent:'pointerdown',
  frames:times.map(ms=>({ms,value:ms*ms/100}))});
const data={ref:sample('a',[0,40,80]),repeat:sample('b',[0,40,80]),impl:sample('c',[0,20,60,80])};
const p={...plan,inputEvent:'pointerdown',targetsMs:[0,80],maxGapMs:50,limits:{position:2,speed:1,path:1}};
const result=planTimingReads(data,p);
assert.equal(result.report.status,'different');
assert.deepEqual(result.requests.map(r=>r.ms),[20,40,60]);
assert.throws(()=>planTimingReads(data,p,{reservedTimesMs:[60]}),/reserved validation/);
data.impl.inputEvent='transitionstart';
assert.equal(planTimingReads(data,p).status,'blocked');
assert.equal(compareTimedMotion(data,p).samples.impl.issue,'input-event-mismatch');
""")


def test_regular_fractional_cadence_and_real_missing_frame(tmp_path: Path) -> None:
    run_node(tmp_path, """
const step=1000/60;
const frames=Array.from({length:7},(_,i)=>({ms:1000+i*step,present:i<3?['x']:[]}));
const window={ids:['x'],fromMs:1000,toMs:1100,maxGapMs:step};
assert.equal(inspectExit(frames,window).status,'one-way');
frames.splice(3,1);
assert.equal(inspectExit(frames,window).status,'unresolved');
""")
