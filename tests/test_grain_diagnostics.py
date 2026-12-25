"""Synthetic controls for descriptive grain statistics and explicit tolerances."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PREAMBLE = r"""
import assert from 'node:assert/strict';
import {compareGrain} from './skills/visual-debug/scripts/grain-diagnostics.mjs';
const ref={width:20,height:20,colored:0,translucent:0,levels:256,
  mean:127.5,variance:5461.25,horizontalDelta:85,verticalDelta:85};
const limits={mean:2,variance:100,horizontalDelta:3,verticalDelta:3,levels:4};
const run=(impl=ref,repeat=ref,thresholds=limits)=>compareGrain({ref,repeat,impl},thresholds);
"""


def run_node(script: str) -> None:
    if not shutil.which("node"):
        pytest.skip("Node is required")
    subprocess.run(["node", "--input-type=module", "-e", PREAMBLE + script],
                   cwd=ROOT, check=True, timeout=15)


def test_normal_controls_keep_all_pairs_and_never_grant_acceptance() -> None:
    run_node(r"""
const impl={...ref,mean:129.5};
const original=JSON.stringify({ref,impl,limits});
const out=run(impl);
assert.equal(out.status,'within-limits');
assert.equal(out.diagnosticOnly,true);assert.equal(out.acceptanceEligible,false);
assert.deepEqual(Object.keys(out.pairs),['ref-repeat','ref-impl','repeat-impl']);
assert.equal(out.pairs['ref-impl'].deltas.mean,2);
assert.deepEqual(out.pairs['ref-impl'].exceeded,[]);
assert.equal(out.limitations.length,1);
assert.equal(JSON.stringify({ref,impl,limits}),original);
out.limits.mean=100;out.observations.impl.mean=1;
assert.equal(limits.mean,2);assert.equal(impl.mean,129.5);
assert.equal(run({...impl,mean:129.5001}).status,'different');
""")


def test_reference_drift_cannot_be_hidden_by_the_matching_reference() -> None:
    run_node(r"""
const repeat={...ref,mean:132};
const out=run(repeat,repeat);
assert.equal(out.status,'reference-variable');
assert.equal(out.pairs['repeat-impl'].status,'within-limits');
assert.deepEqual(out.pairs['ref-repeat'].exceeded,['mean']);
assert.deepEqual(out.pairs['ref-impl'].exceeded,['mean']);
for(const [field,value] of [['variance',6000],['horizontalDelta',0],['verticalDelta',255],['levels',220]]) {
 const bad=run({...ref,[field]:value});
 assert.equal(bad.status,'different');
 assert.ok(bad.pairs['ref-impl'].exceeded.includes(field));
 assert.ok(bad.pairs['repeat-impl'].exceeded.includes(field));
}
""")


def test_independent_pixel_controls_distinguish_stripes_and_preserve_identity_limit() -> None:
    run_node(r"""
// Independent pixel arithmetic supplies actual small texture measurements.
function measure(pixels) {
 const n=pixels.length, width=64, height=n/width;
 let sum=0,square=0,h=0,v=0;
 for(let i=0;i<n;i++){
  sum+=pixels[i];square+=pixels[i]*pixels[i];
  if(i%width)h+=Math.abs(pixels[i]-pixels[i-1]);
  if(i>=width)v+=Math.abs(pixels[i]-pixels[i-width]);
 }
 return {width,height,colored:0,translucent:0,levels:new Set(pixels).size,
  mean:sum/n,variance:square/n-(sum/n)**2,horizontalDelta:h/(n-height),verticalDelta:v/(n-width)};
}
let state=42;
const pixels=Array.from({length:4096},()=>{state=(Math.imul(state,1664525)+1013904223)>>>0;return state>>>24});
const source=measure(pixels), rotated=measure([...pixels].reverse());
const stripes=measure(pixels.map((_,i)=>i%64<32?0:255));
assert.notDeepEqual(pixels,[...pixels].reverse());
const same=compareGrain({ref:source,repeat:source,impl:rotated},limits);
assert.equal(same.status,'within-limits');
assert.equal(same.acceptanceEligible,false);
assert.ok(same.limitations[0].includes('texture identity'));
const different=compareGrain({ref:source,repeat:source,impl:stripes},limits);
assert.equal(different.status,'different');
assert.ok(different.pairs['ref-impl'].exceeded.includes('horizontalDelta'));
assert.ok(different.pairs['ref-impl'].exceeded.includes('verticalDelta'));
""")


def test_flat_transparent_colored_and_dimensions_keep_evidence() -> None:
    run_node(r"""
const flat={...ref,levels:1,variance:0,horizontalDelta:0,verticalDelta:0};
for(const [reason,impl] of [['flat-layer',flat],['colored-layer',{...ref,colored:3}],
                          ['translucent-layer',{...ref,translucent:400}]]) {
 const out=run(impl);
 assert.equal(out.status,'different');
 assert.ok(out.issues.some(i=>i.side==='impl'&&i.reason===reason));
 assert.deepEqual(out.observations.impl,impl);
}
for(const repeat of [flat,{...ref,translucent:400},{...ref,colored:1}])
 assert.equal(run(ref,repeat).status,'unresolved');
const size=run({...ref,width:21});
assert.equal(size.status,'unresolved');
assert.equal(size.pairs['ref-impl'].dimensionsMatch,false);
assert.ok(size.issues.some(i=>i.reason==='different-dimensions'));
assert.equal(size.pairs['ref-impl'].deltas.mean,0);
""")


def test_missing_malformed_and_undeclared_limits_fail_closed() -> None:
    run_node(r"""
for(const thresholds of [undefined,null,{}, {...limits,mean:-1},{...limits,variance:Infinity},
                         {...limits,levels:NaN},{...limits,mean:true},{...limits,levels:null}])
 assert.throws(()=>compareGrain({ref,repeat:ref,impl:ref},thresholds),TypeError);
for(const impl of [null,[],{supported:false,reason:'unreadable'}, {...ref,error:'read failed'},
 {...ref,horizontalDelta:null}, {...ref,width:1}, {...ref,width:8193}, {...ref,height:1.5},
 {...ref,levels:257}, {...ref,colored:401}, {...ref,mean:NaN}, {...ref,variance:-1},
 {...ref,levels:1}, {...ref,variance:0}, {...ref,mean:255}, {...ref,verticalDelta:Infinity}]) {
 const out=run(impl);
 assert.equal(out.status,'unresolved');
 assert.equal(out.acceptanceEligible,false);
 assert.ok(out.issues.some(i=>i.side==='impl'));
}
const missing=compareGrain({},limits);
assert.equal(missing.status,'unresolved');
assert.equal(missing.pairs['ref-impl'].deltas.mean,null);
assert.equal(compareGrain(null,limits).status,'unresolved');
""")
