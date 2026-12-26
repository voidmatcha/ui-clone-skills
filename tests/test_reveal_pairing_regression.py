"""Exercise reveal inventory parity for semantic and custom containers."""

from __future__ import annotations

import json
import subprocess

import pytest

from ui_clone.fast import qa_reveal, qa_reveal_match


@pytest.mark.parametrize("tag", ["NAV", "HEADER", "SECTION", "FOOTER", "FIGURE", "SITE-MENU"])
def test_container_reveal_pairs_with_container_instead_of_visible_child(tag: str) -> None:
    # A child's computed transform does not include its ancestor's transform.
    # Omitting the container invents a static-at-load implementation failure.
    harness = r"""
const root = {tagName:'HTML', nodeType:1, parentElement:null, previousElementSibling:null,
 matches:()=>false};
const make = (tag, parent) => ({
 tagName:tag, innerText:'Home\nResources', nodeType:1, parentElement:parent,
 previousElementSibling:null, classList:[], id:'', children:[],
 getAttribute:()=>null, hasAttribute:()=>false, matches:()=>false,
 setAttribute:()=>{}, closest:()=>null, querySelector:()=>null,
 getBoundingClientRect:()=>({width:400,height:48,left:0,top:-144})
});
const container = make(TAG,root);
const child = make('DIV',container);
const script = make('SCRIPT',root);
const nodes = [root,container,child,script];
globalThis.document = {querySelectorAll: selector => nodes.filter(el =>
 selector === '*' || selector.split(',').includes(el.tagName.toLowerCase()))};
globalThis.getComputedStyle = el => ({display:'block',visibility:'visible',opacity:'1',
 transform:el === child ? 'none' : 'matrix(1, 0, 0, 1, 0, -200)'});
globalThis.scrollX = 0; globalThis.scrollY = 0;
process.stdout.write(JSON.stringify([JSON.parse(REF_JS),JSON.parse(IMPL_JS)]));
""".replace("TAG", json.dumps(tag)).replace(
        "REF_JS", qa_reveal._reveal_candidates_js([]),
    ).replace("IMPL_JS", qa_reveal._TEXT_CANDIDATES_JS)
    result = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, check=True, timeout=10,
    )
    ref, impl = json.loads(result.stdout)
    assert [candidate["tag"] for candidate in ref] == [tag.lower()]
    assert [candidate["tag"] for candidate in impl] == [tag.lower(), "div"]
    assert qa_reveal_match.match_reveal_by_text(ref, impl) == {0: 0}

    revealed = {"opacity": 1, "transform": "none"}
    hidden = {"opacity": impl[0]["opacity"], "transform": impl[0]["transform"]}
    assert qa_reveal_match.reveal_verdict([hidden, revealed], [hidden, revealed])[0] == "pass"
    # A real static implementation remains a failure despite matching the tag.
    assert qa_reveal_match.reveal_verdict([hidden, revealed], [revealed, revealed])[0] == "fail"
