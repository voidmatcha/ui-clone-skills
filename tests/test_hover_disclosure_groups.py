"""Disclosure preparation retains group identity and actual native click evidence."""

import json
import shutil
import subprocess
from types import SimpleNamespace
from typing import Any

import pytest

from ui_clone.fast import hover_routes, qa_hover


def _evaluate(script: str, fixture: str) -> Any:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for isolated DOM observations")
    program = "(async()=>{" + fixture + ";console.log(JSON.stringify(await " + script + "));})()"
    result = subprocess.run([node], input=program, text=True, capture_output=True, timeout=10, check=True)
    return json.loads(result.stdout)


def _discovery_script() -> str:
    scripts: list[str] = []
    qa = SimpleNamespace(_eval_text=lambda session, code: scripts.append(code), _unwrap_eval_json=lambda _: None)
    assert qa_hover._hover_disclosure(qa, "ref", ".item") is None
    return scripts[0]


@pytest.mark.parametrize(
    "defect,expected",
    [(None, True), ("panel-subject", True), ("offscreen", True), ("different-panel", False),
     ("mixed-visible", False), ("no-target", False), ("duplicate-control", False),
     ("submit", False), ("form", False), ("expanded", False), ("covered", False),
     ("unnamed", False), ("duplicate-panel", False)],
)
def test_disclosure_groups_require_one_closed_panel(defect: str | None, expected: bool) -> None:
    fixture = r"""
    const defect=DEFECT;
    globalThis.innerWidth=600;globalThis.innerHeight=400;globalThis.location={href:'https://reference.example/'};
    const rect=(height=20,y=20)=>({x:20,y,width:100,height});
    const panel={id:'p',parentElement:null,getBoundingClientRect:()=>rect(0),hidden:false};
    const other={...panel,id:'other'};
    const inner={parentElement:panel,getBoundingClientRect:()=>rect(),hidden:true};
    const first={parentElement:inner,getBoundingClientRect:()=>rect(),hidden:false};
    const second={...first,parentElement:defect==='different-panel'?other:inner};
    if(defect==='mixed-visible'){first.parentElement=panel;first.hidden=false;}
    const control={tagName:'BUTTON',type:defect==='submit'?'submit':'button',disabled:false,
      form:defect==='form'?{}:null,parentElement:null,textContent:defect==='unnamed'?'':'Expand',
      hasAttribute:()=>false,getAttribute:k=>k==='aria-controls'?'p':k==='aria-expanded'?(defect==='expanded'?'true':'false'):null,
      getBoundingClientRect:()=>rect(20,defect==='offscreen'?900:20)};
    globalThis.document={querySelectorAll:s=>s==='.item'?
      (defect==='no-target'?[]:defect==='panel-subject'?[panel]:[first,second]):
      s==='[aria-controls]'?(defect==='duplicate-control'?[control,{...control}]:[control]):
      s==='[id="p"]'?(defect==='duplicate-panel'?[panel,{...panel}]:[panel]):[],
      elementFromPoint:()=>({closest:()=>defect==='covered'?{}:control})};
    // Visibility is inherited, as in a browser.
    const unseen=e=>!!e&&(e.hidden||unseen(e.parentElement));
    globalThis.getComputedStyle=e=>({display:'block',visibility:unseen(e)?'hidden':'visible',opacity:'1'});
    """.replace("DEFECT", json.dumps(defect))
    value = _evaluate(_discovery_script(), fixture)
    assert (value is not None) is expected
    if expected:
        assert value == {"url": "https://reference.example/", "selector": 'button[aria-controls="p"]',
                         "panel": '[id="p"]', "name": "Expand"}


def _scroll_script(move: bool, action: str = "close") -> str:
    scripts: list[str] = []
    qa = SimpleNamespace(_eval_text=lambda session, code: scripts.append(code), _unwrap_eval_json=lambda _: None)
    with pytest.raises(ValueError):
        hover_routes._disclosure_scroll_probe(qa, "ref", "https://reference.example/",
            {"selector": "button", "panel": "#panel", "name": "Expand", "action": action}, move=move)
    return scripts[0]


@pytest.mark.parametrize("action", ["open", "close"])
@pytest.mark.parametrize("move", [False, True])
@pytest.mark.parametrize("defect", [None, "covered", "changed-name", "changed-after-scroll", "clip-fails", "wrong-url"])
def test_control_scroll_revalidates_identity_and_clipped_ancestors(
    move: bool, defect: str | None, action: str,
) -> None:
    fixture = r"""
    const defect=DEFECT,action=ACTION;
    globalThis.innerWidth=600;globalThis.innerHeight=400;globalThis.scrollY=0;globalThis.scrollX=0;
    globalThis.location={href:defect==='wrong-url'?'https://other.example/':'https://reference.example/'};
    globalThis.setTimeout=cb=>cb();let moved=false;
    const rect=y=>({x:20,y,width:100,height:20});
    const root={};
    const clip={parentElement:root,scrollLeft:3,scrollTop:4,getBoundingClientRect:()=>rect(20),
      scrollTo(o){if(defect!=='clip-fails'){this.scrollLeft=o.left;this.scrollTop=o.top;}}};
    const panel={id:'panel',parentElement:null,getBoundingClientRect:()=>({...rect(20),height:action==='close'?20:0})};
    const control={tagName:'BUTTON',type:'button',disabled:false,form:null,parentElement:clip,
      get textContent(){return defect==='changed-name'||(moved&&defect==='changed-after-scroll')?'Other':'Expand';},
      hasAttribute:()=>false,getAttribute:k=>k==='aria-controls'?'panel':k==='aria-expanded'?String(action==='close'):null,
      getBoundingClientRect:()=>rect(moved?20:900),
      scrollIntoView(){moved=true;globalThis.scrollY=880;clip.scrollTop=100;}};
    globalThis.document={scrollingElement:root,querySelectorAll:s=>s==='button'?[control]:s==='#panel'?[panel]:[],
      elementFromPoint:()=>({closest:()=>defect==='covered'?{}:control})};
    globalThis.getComputedStyle=e=>({display:'block',visibility:'visible',opacity:'1',overflowX:e===clip?'hidden':'visible',overflowY:e===clip?'hidden':'visible'});
    """.replace("DEFECT", json.dumps(defect)).replace("ACTION", json.dumps(action))
    value = _evaluate(_scroll_script(move, action), fixture)
    if isinstance(value, str):
        value = json.loads(value)
    refused = defect in ("changed-name", "wrong-url") or move and defect in ("covered", "changed-after-scroll", "clip-fails")
    assert (value is None) is refused
    if not refused:
        assert value["needsScroll"] is (not move)
        if move:
            assert value["before"] == [0, 0] and value["after"] == [0, 880]
            assert value["clippedAncestors"] == 1


def test_both_sides_are_checked_before_either_scrolls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UI_CLONE_DISCOVER_DISCLOSURES", "1")
    calls: list[tuple[str, bool]] = []
    def probe(qa: Any, session: str, url: str, step: Any, *, move: bool) -> dict[str, Any]:
        calls.append((session, move))
        if session == "impl":
            raise ValueError("identity differs")
        return {"valid": True, "needsScroll": True}
    monkeypatch.setattr(hover_routes, "_disclosure_scroll_probe", probe)
    with pytest.raises(ValueError, match="identity"):
        hover_routes._align_disclosure_pair(None, [("ref", "a"), ("impl", "b")], {}, [])
    assert calls == [("ref", False), ("impl", False)]


def test_group_preparation_is_opt_in_and_used_on_restoration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UI_CLONE_DISCOVER_DISCLOSURES", raising=False)
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No preparation or clicks without opt-in")
    monkeypatch.setattr(hover_routes, "_disclosure_scroll_probe", forbidden)
    monkeypatch.setattr(hover_routes, "_observe", forbidden)
    step: dict[str, Any] = {"action": "close", "_discovered": True}
    with pytest.raises(ValueError, match="opt-in"):
        hover_routes.apply(None, ("ref", "impl"), ["a", "b"], step, [])
    monkeypatch.setenv("UI_CLONE_DISCOVER_DISCLOSURES", "1")
    actions: list[tuple[str, bool]] = []
    def probe(qa: Any, session: str, url: str, step: Any, *, move: bool) -> dict[str, Any]:
        actions.append((session, move))
        return {"valid": True, "needsScroll": not move}
    monkeypatch.setattr(hover_routes, "_disclosure_scroll_probe", probe)
    monkeypatch.setattr(hover_routes, "_observe", lambda *args: {"visible": True, "point": None})
    # Once aligned, the existing hit test must still reject the click.
    with pytest.raises(ValueError, match="precondition"):
        hover_routes.apply(None, ("ref", "impl"), ["a", "b"], step, [])
    assert actions == [("ref", False), ("impl", False), ("ref", True), ("impl", True)]


@pytest.mark.parametrize("label", ["Show less", "different"])
def test_paired_expanded_label_is_bound_before_restoration(
    monkeypatch: pytest.MonkeyPatch, label: str,
) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("UI_CLONE_DISCOVER_DISCLOSURES", "1")
    monkeypatch.setattr(hover_routes, "_align_disclosure_pair", lambda *_: None)
    monkeypatch.setattr(hover_routes.time, "sleep", lambda _: None)
    state = {"ref": False, "impl": False}

    def observe(qa: Any, session: str, url: str, step: dict[str, Any]) -> dict[str, Any]:
        opened = state[session]
        current = ("Show less" if session == "ref" else label) if opened else "Show all"
        return {"visible": opened, "expanded": str(opened).lower(), "name": current,
                "point": [1, 1] if current == step["name"] else None}

    def perform(args: list[str]) -> Any:
        if "up" in args:
            state[args[2]] = not state[args[2]]
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(hover_routes, "_observe", observe)
    monkeypatch.setattr(qa_hover, "_hover_disclosure", lambda *args: {
        "selector": "button", "panel": "#panel", "name": "Show all", "url": "https://example.org",
    })
    monkeypatch.setattr(qa_hover, "_observe_transition", lambda row, *args: row.update(outcome="pass"))
    row: dict[str, Any] = {"selector": "#panel"}
    assert qa_hover._observe_disclosed_transition(
        row, "ref", "impl", SimpleNamespace(_run_agent_browser=perform)
    )
    if label == "different":
        assert row["outcome"] == "unmeasurable"
        assert all(state.values())
    else:
        assert row["outcome"] == "pass"
        assert not any(state.values())
