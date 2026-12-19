"""Keep navigation, paint and observed readiness clocks separate without fitted shifts."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_hero_clocks_preserve_reference_variation_and_reject_ambiguity() -> None:
    program = r"""
import {compareHeroClocks} from './scripts/extract/hero-clocks.mjs';
(() => {
 const make = shift => ({done:true,issues:[],dclMs:100,fcpMs:100+shift,
  readiness:{stoppedAt:900,fontEvents:[{type:'ready',status:'loaded',at:80+shift}],issues:[],truncated:false,
   media:[{id:42,tag:'img',readyAt:120+shift,firstObservedReady:true,errorAt:null,sourceChanges:0}]},
  gpu:{schemaVersion:2,valueSemantics:'unverified-uniform1f-submissions',done:true,status:'observed',issues:[],truncated:false,contexts:[{canvasId:'hero',canvasIdentity:{schemaVersion:1,complete:true,issue:null,domId:{value:'hero',issue:null},selectors:[]},drawCalls:4,firstDrawAt:160+shift,
   uniforms:[{name:'u_time',program:1}],frames:[0,0,1,2].map((value,i)=>({at:160+shift+16*i,uniforms:[{name:'u_time',program:1,value}]}))}]}});
 const subjects = [{selector:'.title',visits:Object.fromEntries([['r1',0],['c1',200],['r2',16]].map(([arm,shift])=>[arm,
  {timingIssue:null,firstChangeWindow:[60+shift,80+shift],firstChangeFields:['y']}]))}];
 const data = {runs:{r1:make(0),c1:make(200),r2:make(16)},subjects};
 const before = JSON.stringify(data), baseline = compareHeroClocks(data);
 if(JSON.stringify(data)!==before)throw Error('Mutated input');
 function variant(update) {const d=structuredClone(data);update(d);return compareHeroClocks(d);}
 console.log(JSON.stringify({baseline,
  gap:variant(d=>d.runs.c1.gpu.contexts[0].frames[3].at+=200),
  duplicate:variant(d=>d.runs.c1.gpu.contexts.push(structuredClone(d.runs.c1.gpu.contexts[0]))),
  programs:variant(d=>d.runs.c1.gpu.contexts[0].uniforms.push({name:'u_time',program:2})),
  frozen:variant(d=>d.runs.c1.gpu.contexts[0].frames.forEach(f=>f.uniforms[0].value=0)),
  invalidated:variant(d=>d.runs.c1.gpu.contexts[0].uniforms[0].issue='unsupported-setter:uniform1fv'),
  legacy:variant(d=>d.runs.c1.gpu.schemaVersion=1),
  truncated:variant(d=>d.runs.c1.gpu.truncated=true),
  missing:compareHeroClocks({}),
  other:variant(d=>d.subjects[0].visits.c1.firstChangeFields=['opacity']),
  fonts:variant(d=>d.runs.c1.readiness.fontEvents.push({type:'loading',at:300})),
  media:variant(d=>d.runs.c1.readiness.media.push(structuredClone(d.runs.c1.readiness.media[0]))),
  tag:variant(d=>d.runs.c1.readiness.media[0].tag='video'),
  incomplete:variant(d=>d.runs.r2.done=false),
  anonymous:variant(d=>d.runs.c1.gpu.contexts[0].canvasId=''),
  selector:variant(d=>Object.entries(d.runs).forEach(([arm,r])=>{const c=r.gpu.contexts[0];c.canvasId=arm==='c1'?'candidate-id':'';c.canvasIdentity.domId={value:c.canvasId||null,issue:arm==='c1'?null:'canvas-id-absent'};c.canvasIdentity.selectors=[{selector:'canvas.hero-3d',issue:null}];})),
  oldIdentity:variant(d=>delete d.runs.c1.gpu.contexts[0].canvasIdentity),
  unstable:variant(d=>d.runs.c1.gpu.contexts[0].canvasIdentity.issue='canvas-detached-during-observation'),
  duplicateId:variant(d=>d.runs.c1.gpu.contexts[0].canvasIdentity.issue='duplicate-canvas-id'),
  duplicateSelector:variant(d=>Object.values(d.runs).forEach(r=>r.gpu.contexts[0].canvasIdentity.selectors=[{selector:'canvas.hero-3d',issue:'duplicate-selector-input'}])),
  selectorChanged:variant(d=>Object.entries(d.runs).forEach(([arm,r])=>r.gpu.contexts[0].canvasIdentity.selectors=[{selector:'canvas.hero-3d',issue:arm==='c1'?'missing-canvas-selector':null}])),
  noIdentity:variant(d=>Object.values(d.runs).forEach(r=>{r.gpu.contexts[0].canvasId='';delete r.gpu.contexts[0].canvasIdentity;})),
  fcp:variant(d=>d.runs.c1.fcpMs=null),
 }));
})();
"""
    proc = subprocess.run(
        ['node', '--input-type=module', '-e', program], cwd=ROOT,
        capture_output=True, text=True, check=True, timeout=15,
    )
    data = json.loads(proc.stdout)
    base = data['baseline']
    assert base['diagnosticOnly'] and base['acceptanceEligible'] is False and base['retimed'] is False
    dom, draw, uniform = base['rows']
    assert draw['clocks']['dcl']['candidateDeltaMs'] == [184, 200]
    assert draw['clocks']['dcl']['referenceVariationMs'] == [16, 16]
    assert draw['clocks']['dcl']['referenceEnvelopeMs'] == [60, 76]
    assert draw['clocks']['fcp']['candidateDeltaMs'] == [0, 0]
    assert draw['clocks']['fontReady']['candidateDeltaMs'] == [0, 0]
    assert draw['clocks']['mediaReady']['candidateDeltaMs'] is None
    assert draw['clocks']['mediaReady']['visits']['c1'] == [40, 40]
    assert draw['clocks']['mediaReady']['reasons']['all'] == 'media-identity-unestablished'
    assert dom['clocks']['fcp']['candidateDeltaMs'] == [-20, 20]
    assert uniform['kind'] == 'gpu-first-scalar-submission-change'
    assert uniform['visits']['r1']['windowAt'] == [176, 208]
    assert uniform['clocks']['dcl']['candidateDeltaMs'] == [152, 232]
    for name, kind in [('gap','uniform-sampling-gap'),('programs','ambiguous-uniform-name'),('frozen','uniform-change-unobserved'),('invalidated','uniform-submission-invalidated')]:
        row = data[name]['rows'][2]
        assert row['visits']['c1']['issue'] == kind
        assert row['clocks']['dcl']['candidateDeltaMs'] is None
    assert data['duplicate']['rows'][1]['visits']['c1']['issue'] == 'ambiguous-canvas'
    assert data['legacy']['rows'][1]['visits']['c1']['issue'] == 'gpu-submission-semantics-unverified'
    assert data['truncated']['rows'][1]['visits']['c1']['issue'] == 'gpu-probe-unresolved'
    assert data['missing']['rows'] == []
    assert data['other']['rows'][0]['visits']['c1']['issue'] == 'different-dom-properties'
    assert data['fonts']['rows'][1]['clocks']['fontReady']['reasons']['c1'] == 'font-loading-resumed'
    assert data['media']['rows'][1]['clocks']['mediaReady']['reasons']['c1'] == 'ambiguous-media'
    assert data['tag']['rows'][1]['clocks']['mediaReady']['reasons']['all'] == 'different-media-tags'
    assert data['incomplete']['rows'][1]['clocks']['dcl']['candidateDeltaMs'] is None
    assert data['anonymous']['unmatched']['c1']['anonymousGpuContexts'] == 1
    assert data['anonymous']['rows'][1]['visits']['c1']['issue'] == 'missing-canvas'
    assert data['fcp']['rows'][1]['clocks']['fcp']['candidateDeltaMs'] is None
    assert data['fcp']['rows'][1]['clocks']['dcl']['candidateDeltaMs'] == [184, 200]

    selected = data['selector']['rows'][1]
    assert selected['identityKind'] == 'css-selector' and selected['id'] == 'canvas.hero-3d'
    assert selected['canvasIds'] == {'r1': '', 'c1': 'candidate-id', 'r2': ''}
    assert selected['clocks']['dcl']['candidateDeltaMs'] == [184, 200]
    assert len(data['selector']['rows']) == 3
    for name, issue in [('oldIdentity', 'canvas-identity-unobserved'),
                        ('unstable', 'canvas-detached-during-observation'),
                        ('duplicateId', 'duplicate-canvas-id'),
                        ('duplicateSelector', 'duplicate-selector-input'),
                        ('selectorChanged', 'missing-canvas-selector')]:
        row = data[name]['rows'][1]
        assert row['visits']['c1']['issue'] == issue
        assert row['clocks']['dcl']['candidateDeltaMs'] is None
    assert len(data['noIdentity']['rows']) == 1
    assert data['noIdentity']['unmatched']['c1']['unresolvedGpuContexts'] == 1
