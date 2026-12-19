"""Discover only paired local disclosure controls, retaining unresolved states."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ui_clone.fast import qa_motion


def discovery_script() -> str:
    class Reader:
        def _eval_text(self, session: str, script: str) -> str:
            self.script = script
            return ""

        def _unwrap_eval_json(self, value: str) -> None:
            return None

    reader = Reader()
    assert qa_motion._hover_disclosure(reader, "ref", "#target") is None
    return reader.script


@pytest.mark.parametrize("defect", [None, "dead", "submit", "form", "duplicate", "unnamed", "expanded", "covered"])
def test_browser_disclosure_requires_a_unique_safe_hittable_control(defect: str | None) -> None:
    browser = os.environ.get("UI_CLONE_CHROMIUM_PATH") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not shutil.which("node") or not Path(browser).is_file():
        pytest.skip("Chromium and Node required")
    program = r"""
    const {chromium}=require('playwright-core');
    (async()=>{
      const browser=await chromium.launch({executablePath:BROWSER,headless:true});
      try {
        const page=await browser.newPage({viewport:{width:600,height:400}});
        const defect=DEFECT;
        const control='<button type="'+(defect==='submit'?'submit':'button')+'" aria-controls="menu" aria-expanded="'+(defect==='expanded'?'true':'false')+'">'+(defect==='unnamed'?'':'Menu')+'</button>';
        await page.setContent('<style>#menu{display:none}#menu.open{display:block}#target{color:rgb(0,0,0);display:block;padding:20px}#target:hover{color:rgb(220,0,0)}</style>'+
          (defect==='form'?'<form>'+control+'</form>':control)+(defect==='duplicate'?control:'')+
          '<nav id="menu"><a href="#" id="target">About</a></nav>'+
          (defect==='covered'?'<div style="position:fixed;inset:0;background:white"></div>':''));
        const receipt=await page.evaluate(SCRIPT);
        if(defect && defect!=='dead'){if(receipt!==null)throw Error('Unsafe disclosure accepted: '+defect);return;}
        if(!receipt||receipt.name!=='Menu')throw Error('Missing disclosure');
        await page.evaluate(()=>document.querySelector('button').addEventListener('click',()=>{
          const b=document.querySelector('button'),panel=document.querySelector('#menu');
          panel.classList.toggle('open');b.setAttribute('aria-expanded',String(panel.classList.contains('open')));
        }));
        await page.locator('button').click();
        const target=await page.evaluate(PREPARE);
        if(target.status!=='ready')throw Error('Cannot reach opened target');
        const el=page.locator('#target');
        const before=await el.evaluate(e=>getComputedStyle(e).color);
        await el.hover();
        const after=await el.evaluate(e=>getComputedStyle(e).color);
        if(defect==='dead'){
          await page.mouse.move(599,399);
          await page.addStyleTag({content:'#target:hover{color:rgb(0,0,0)}'});
          const baseline=await el.evaluate(e=>getComputedStyle(e).color);
          await el.hover();
          const failed=await el.evaluate(e=>getComputedStyle(e).color);
          if(failed!==baseline||failed===after)throw Error('Missing behavior mutant was not detected');
          return;
        }
        if(before===after)throw Error('Native hover did not fire');
        await page.mouse.move(599,399);
        if(await el.evaluate(e=>getComputedStyle(e).color)!==before)throw Error('Hover did not reset');
        await page.locator('button').click();
        if(await el.isVisible())throw Error('Menu did not restore');
      }finally{await browser.close()}
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    program = program.replace("BROWSER", json.dumps(browser)).replace("DEFECT", json.dumps(defect))
    program = program.replace("SCRIPT", json.dumps(discovery_script())).replace(
        "PREPARE", json.dumps(qa_motion._hover_prepare_js("#target"))
    )
    result = subprocess.run(["node"], input=program, text=True, capture_output=True, timeout=35)
    if "Cannot find module 'playwright-core'" in result.stderr:
        pytest.skip("Playwright required")
    assert result.returncode == 0, result.stderr


def test_disclosure_preserves_original_unknown_when_reference_has_no_route(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_motion, "_hover_disclosure", lambda *args: None)
    row: dict[str, Any] = {"selector": ".loader"}
    assert qa_motion._observe_disclosed_transition(row, "ref", "impl", None) is False
    assert row == {"selector": ".loader"}


def test_missing_implementation_disclosure_stays_unmeasurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UI_CLONE_DISCOVER_DISCLOSURES", "1")
    reference = {"url": "https://ref.example", "selector": "button", "panel": "nav", "name": "Menu"}
    monkeypatch.setattr(qa_motion, "_hover_disclosure", lambda qa, session, selector: reference if session == "ref" else None)
    row: dict[str, Any] = {"selector": "#target"}
    assert qa_motion._observe_disclosed_transition(row, "ref", "impl", None)
    assert row["outcome"] == "unmeasurable"
    assert row["discovery"]["implementation"] is None


@pytest.mark.parametrize("dead", [False, True])
def test_discovered_route_reuses_comparison_and_restores_panel(monkeypatch: pytest.MonkeyPatch, dead: bool) -> None:
    from ui_clone.fast import hover_routes

    def discovery(qa: Any, session: str, selector: str) -> dict[str, str]:
        return {"url": "https://"+session+".example", "selector": "button", "panel": "nav", "name": "Menu"}

    monkeypatch.setenv("UI_CLONE_DISCOVER_DISCLOSURES", "1")
    actions: list[str] = []
    monkeypatch.setattr(qa_motion, "_hover_disclosure", discovery)
    monkeypatch.setattr(hover_routes, "apply", lambda qa, sessions, urls, step, receipts: actions.append(step["action"]))

    def observe(row: dict[str, Any], *args: Any) -> None:
        assert row["route"]["discovered"] is True
        row.update(outcome="fail" if dead else "pass", reason="dead transition" if dead else "matched")

    monkeypatch.setattr(qa_motion, "_observe_transition", observe)
    row: dict[str, Any] = {"selector": "#target"}
    assert qa_motion._observe_disclosed_transition(row, "ref", "impl", SimpleNamespace())
    assert actions == ["open", "close"]
    assert row["outcome"] == ("fail" if dead else "pass")


@pytest.mark.parametrize("defect", [None, "wrong-name", "overlay", "unrelated", "ambiguous"])
@pytest.mark.parametrize("replay", [False, True])
def test_parent_hover_owner_is_proven_and_replayed(defect: str | None, replay: bool) -> None:
    if not shutil.which("node"):
        pytest.skip("Node required")
    fixture = r"""
    globalThis.innerWidth=400;globalThis.innerHeight=200;globalThis.scrollY=0;
    globalThis.setTimeout=cb=>cb();globalThis.scrollTo=()=>{};
    const owner={tagName:'BUTTON',textContent:DEFECT==='wrong-name'?'Other':'Menu',getAttribute:()=>null,
      closest:()=>owner,parentElement:null,contains:n=>n===subject,
      getBoundingClientRect:()=>({x:0,y:0,width:100,height:100}),setAttribute(){},scrollIntoView(){}};
    const subject={...owner,tagName:'SPAN',textContent:'',parentElement:owner,
      closest:()=>DEFECT==='unrelated'?null:owner,contains:()=>false};
    globalThis.getComputedStyle=e=>({display:'block',visibility:'visible',opacity:'1',pointerEvents:e===owner?'auto':'none'});
    globalThis.document={documentElement:{scrollHeight:200},querySelectorAll:s=>s==='.label'?(DEFECT==='ambiguous'?[subject,{...subject}]:[subject]):[],
      elementFromPoint:()=>DEFECT==='overlay'?{}:owner};
    """.replace("DEFECT", json.dumps(defect))
    reference = {"automaticOwner": True, "index": 0, "identity": {"tag": "SPAN", "owner": "BUTTON", "name": "Menu"},
                 "inputIdentity": {"tag": "BUTTON", "owner": "BUTTON", "name": "Menu"}, "scrollY": 0, "anchor": [.5, .5]}
    if not replay and defect == "wrong-name":
        pytest.skip("A name becomes comparable after reference discovery")
    program = "(async()=>{"+fixture+"console.log(JSON.stringify(await "+qa_motion._hover_prepare_js(".label", reference if replay else None)+"));})()"
    result = subprocess.run(["node"], input=program, text=True, capture_output=True, timeout=10, check=True)
    row = json.loads(result.stdout)
    assert row["status"] == ("unmeasurable" if defect else "ready")
    if not defect:
        assert row["automaticOwner"] is True and row["inputSelector"]


def test_default_discovery_only_observes_and_never_clicks(monkeypatch: pytest.MonkeyPatch) -> None:
    from ui_clone.fast import hover_routes

    monkeypatch.delenv("UI_CLONE_DISCOVER_DISCLOSURES", raising=False)
    value = {"url": "https://example.org/", "selector": "button", "panel": "nav", "name": "Checkout"}
    monkeypatch.setattr(qa_motion, "_hover_disclosure", lambda *args: value)
    def click(*args: Any) -> None:
        raise AssertionError("No discovery clicks permitted by default")
    monkeypatch.setattr(hover_routes, "apply", click)
    entry: dict[str, Any] = {"selector": "#target"}
    assert qa_motion._observe_disclosed_transition(entry, "ref", "impl", None)
    assert entry["discovery"]["actionsEnabled"] is False
    assert entry["outcome"] == "unmeasurable" and "route" not in entry


@pytest.mark.parametrize("failed_action", ["open", "close"])
def test_failed_disclosure_retains_restoration_limit(monkeypatch: pytest.MonkeyPatch, failed_action: str) -> None:
    from ui_clone.fast import hover_routes

    monkeypatch.setenv("UI_CLONE_DISCOVER_DISCLOSURES", "1")
    value = {"url": "https://example.org/", "selector": "button", "panel": "nav", "name": "Menu"}
    monkeypatch.setattr(qa_motion, "_hover_disclosure", lambda *args: value)
    def apply(qa: Any, sessions: Any, urls: Any, step: Any, receipts: Any) -> None:
        receipts.append({"action": step["action"]})
        if step["action"] == failed_action:
            raise ValueError("control moved or changed identity")
    monkeypatch.setattr(hover_routes, "apply", apply)
    monkeypatch.setattr(qa_motion, "_observe_transition", lambda entry, *args: entry.update(outcome="pass"))
    entry: dict[str, Any] = {"selector": "#target"}
    assert qa_motion._observe_disclosed_transition(entry, "ref", "impl", None)
    assert entry["outcome"] == "unmeasurable"
    assert entry["restoration"]["status"] == "unmeasurable"
