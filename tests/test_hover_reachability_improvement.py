"""Observe transparent children through unique, naturally reachable parent controls."""

import json
import shutil
import subprocess
from typing import Any

import pytest

from ui_clone.fast import qa_hover


def prepare(reference: dict[str, Any] | None = None, *, defect: str = "", hidden_count: int = 0) -> dict[str, Any]:
    if not shutil.which("node"):
        pytest.skip("Node required")
    fixture = r"""
    globalThis.innerWidth=400;globalThis.innerHeight=300;globalThis.scrollY=0;
    let waits=0;
    globalThis.setTimeout=cb=>{if(DEFECT==='rail-drift'&&waits++===0)inner+=1;cb()};
    globalThis.scrollTo=()=>{};
    let inner=DEFECT==='visible'?350:0;
    const clip={scrollTop:7,scrollLeft:0,parentElement:null,
      scrollTo:({top,left})=>{clip.scrollTop=top;clip.scrollLeft=left}};
    const panel={parentElement:clip,scrollLeft:0,get scrollTop(){return inner},set scrollTop(v){inner=v},
      scrollTo({top}){if(DEFECT!=='restore-failure')inner=top}};
    const owners=['First','Second'].map((name,i)=>({tagName:'BUTTON',textContent:DEFECT==='duplicate'?'Same':name,
      getAttribute:()=>null,parentElement:panel,closest(){return this},setAttribute(){},contains:()=>false,
      scrollIntoView(){
        if(DEFECT==='blocked-first'&&i===1&&(inner!==0||clip.scrollTop!==7))throw Error('candidate state leaked');
        inner=DEFECT==='drift'?320:350;clip.scrollTop=77;},
      getBoundingClientRect:()=>({x:20,y:450-inner+i*40,width:100,height:30})}));
    if(DEFECT==='wrong-name')owners[0].textContent='Changed';
    const nodes=owners.map(owner=>({tagName:'SPAN',textContent:'',getAttribute:()=>null,parentElement:owner,
      closest:()=>owner,setAttribute(){},contains:()=>false,scrollIntoView(){if(['blocked-first','restore-failure'].includes(DEFECT)){inner+=50;clip.scrollTop+=2;}},
      getBoundingClientRect:()=>({x:20,y:450,width:100,height:30})}));
    const hidden=Array.from({length:HIDDEN_COUNT},()=>({...nodes[0],hidden:true}));
    nodes.unshift(...hidden);
    if(DEFECT==='unrelated-rail'){
      let offset=0;
      const rail={parentElement:null,get scrollLeft(){return offset++},scrollTop:0};
      nodes.unshift({...nodes[0],hidden:true,parentElement:rail});
    }
    if(['zero-first','zero-direct'].includes(DEFECT)){
      if(DEFECT==='zero-direct')nodes.splice(0,nodes.length,...owners);
      const empty=Array.from({length:4},()=>({...nodes[0],textContent:'Empty',closest:()=>null,
        getBoundingClientRect:()=>({x:0,y:0,width:0,height:0})}));
      nodes.unshift(...empty);
    }
    globalThis.getComputedStyle=e=>({display:e.hidden||DEFECT==='hidden'&&owners.includes(e)?'none':'block',
      visibility:'visible',opacity:'1',pointerEvents:owners.includes(e)?'auto':'none',
      overflowX:'auto',overflowY:e===clip?'hidden':'auto'});
    globalThis.document={documentElement:{scrollHeight:300},querySelectorAll:s=>s==='.label'?nodes:[],
      elementFromPoint:(x,y)=>DEFECT==='overlay'||clip.scrollTop!==7?{}:
        owners.find(o=>{const r=o.getBoundingClientRect();return !(DEFECT==='blocked-first'&&o===owners[0])&&y>=r.y&&y<r.y+r.height})};
    """.replace("DEFECT", json.dumps(defect)).replace("HIDDEN_COUNT", str(hidden_count))
    result = subprocess.run(
        ["node"], input="(async()=>{" + fixture + "console.log(JSON.stringify(await "
        + qa_hover._hover_prepare_js(".label", reference) + "));})()",
        text=True, capture_output=True, check=True, timeout=10,
    )
    receipt = json.loads(result.stdout)
    assert isinstance(receipt, dict)
    return receipt


def test_repeated_parent_triggers_replay_nested_scroll_and_preserve_clip() -> None:
    ref = prepare()
    assert ref["status"] == "ready"
    assert ref["automaticOwner"] is True
    assert ref["index"] == 0
    assert ref["inputIdentity"]["name"] == "First"
    assert ref["ownerCentered"] == [20, 100]
    assert ref["restoredOverflow"] == [{"dx": 0, "dy": 70}]
    assert prepare(ref)["ownerCentered"] == ref["ownerCentered"]


@pytest.mark.parametrize("defect", ["wrong-name", "overlay", "drift", "hidden"])
def test_parent_replay_refuses_changed_or_unreachable_control(defect: str) -> None:
    ref = prepare()
    assert prepare(ref, defect=defect)["status"] in {"unmeasurable", "not-applicable"}


def test_duplicate_parent_identities_remain_unresolved() -> None:
    row = prepare(defect="duplicate")
    assert row["status"] == "unmeasurable"


def test_reference_visible_impl_offscreen_refuses_asymmetric_centering() -> None:
    ref = prepare(defect="visible")
    assert ref["status"] == "ready" and ref["ownerCentered"] is None
    assert prepare(ref)["status"] == "unmeasurable"


def test_matching_owner_position_does_not_hide_nested_scroll_mismatch() -> None:
    ref = prepare()
    ref["ownerScroll"]["nested"][0]["top"] += 1
    assert prepare(ref)["status"] == "unmeasurable"


@pytest.mark.parametrize("count", [4, 12, 50])
def test_hidden_mobile_matches_do_not_consume_candidate_budget(count: int) -> None:
    ref = prepare(hidden_count=count)
    assert ref["status"] == "ready"
    assert ref["index"] == count
    assert ref["inputIdentity"]["name"] == "First"
    assert prepare(ref, hidden_count=count)["status"] == "ready"


def test_failed_candidates_restore_nested_offsets_and_receipts() -> None:
    row = prepare(defect="blocked-first")
    assert row["status"] == "ready"
    assert row["index"] == 1
    assert row["inputIdentity"]["name"] == "Second"
    assert row["restoredOverflow"] == [{"dx": 0, "dy": 70}]


def test_owner_replay_checks_horizontal_window_offset() -> None:
    ref = prepare()
    ref["ownerScroll"]["x"] = 12
    assert prepare(ref)["status"] == "unmeasurable"


def test_candidate_scroll_restore_failure_refuses_measurement() -> None:
    row = prepare(defect="restore-failure")
    assert row["status"] == "unmeasurable"
    assert row["reason"] == "hover candidate scroll restoration failed"


def test_owner_replay_ignores_zero_offset_wrappers_and_ancestor_tags() -> None:
    ref = prepare()
    for item in ref['ownerScroll']['nested']:
        item.update(tag='OTHER', id='different-root')
    ref['ownerScroll']['nested'].insert(0, {'tag': 'DIV', 'id': '__next', 'left': 0, 'top': 0})
    assert prepare(ref)['status'] == 'ready'


def test_owner_replay_uses_existing_window_alignment_tolerance() -> None:
    ref = prepare()
    ref['scrollY'] = .5
    ref['ownerScroll']['y'] = .5
    assert prepare(ref)['status'] == 'ready'
    ref['scrollY'] = 2
    ref['ownerScroll']['y'] = 2
    assert prepare(ref)['status'] == 'unmeasurable'


def test_owner_replay_uses_unique_semantics_across_hidden_layout_counts() -> None:
    ref = prepare(hidden_count=12)
    row = prepare(ref)
    assert row['status'] == 'ready'
    assert row['index'] == 0
    assert row['inputIdentity'] == ref['inputIdentity']


def test_owner_replay_still_rejects_duplicate_semantic_identity() -> None:
    ref = prepare()
    ref['identity']['name'] = ref['inputIdentity']['name'] = 'Same'
    assert prepare(ref, defect='duplicate')['status'] == 'unmeasurable'


@pytest.mark.parametrize("defect", ["zero-first", "zero-direct"])
def test_zero_area_matches_do_not_exhaust_candidate_budget(defect: str) -> None:
    row = prepare(defect=defect)
    assert row["status"] == "ready"
    assert row["index"] == 4


def test_first_candidate_does_not_wait_for_unnecessary_scroll_restoration() -> None:
    row = prepare(defect="rail-drift")
    assert row["status"] == "ready"
    assert row["inputIdentity"]["name"] == "First"


def test_unrelated_auto_scrolling_match_does_not_block_owner_search() -> None:
    row = prepare(defect="unrelated-rail")
    assert row["status"] == "ready"
    assert row["index"] == 1
    assert row["inputIdentity"]["name"] == "First"


def test_repeated_document_matches_do_not_revisit_the_same_carousel() -> None:
    """Centering each covered sibling can advance a visible-only slide timer."""
    if not shutil.which("node"):
        pytest.skip("Node required")
    fixture = r"""
    globalThis.innerWidth=400;globalThis.innerHeight=300;globalThis.scrollY=0;
    const visits=[];
    globalThis.setTimeout=cb=>cb();
    globalThis.scrollTo=({top})=>{globalThis.scrollY=top;};
    const nodes=[1100,1100,2100,2100].map((y,i)=>({
      tagName:'BUTTON',textContent:String(i),parentElement:null,
      getAttribute:()=>null,closest(){return this},contains:()=>false,
      getBoundingClientRect:()=>({x:20+i*30,y:y-scrollY,width:18,height:18}),
      scrollIntoView(){visits.push(y);globalThis.scrollY=y-150}
    }));
    globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1',pointerEvents:'auto'});
    globalThis.document={documentElement:{scrollHeight:3500},querySelectorAll:s=>s==='.button'?nodes:[],
      elementFromPoint:()=>({})};
    """
    result = subprocess.run(
        ["node"], input="(async()=>{" + fixture + "const receipt=await "
        + qa_hover._hover_prepare_js(".button", None) + ";console.log(JSON.stringify([receipt.status,visits,scrollY]))})()",
        text=True, capture_output=True, check=True, timeout=10,
    )
    assert json.loads(result.stdout) == ["unmeasurable", [1100], 0]
