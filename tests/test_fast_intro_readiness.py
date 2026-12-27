"""Readiness is observed, never inferred from stable pixels or a recon delay."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import intro_readiness, qa, qa_browser, qa_calibration, qa_gpu, qa_health


def _clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [0.0]
    monkeypatch.setattr(qa.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(qa.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(qa_browser, "_screenshot", lambda *_a: pytest.fail("pixels do not prove readiness"))
    return now


@pytest.mark.parametrize("ready_at,budget,expected", [(0, 15000, True), (41.3, 15000, False), (41.3, 90000, True)])
def test_recon_4051ms_does_not_certify_static_loader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ready_at: float, budget: int, expected: bool,
) -> None:
    now = _clock(monkeypatch)
    monkeypatch.setenv("UI_CLONE_INTRO_READY_TIMEOUT_MS", str(budget))
    def evaluate(*_a: Any) -> str:
        ready = now[0] >= ready_at
        return json.dumps({"ready": ready, "overlays": [] if ready else [{"selector": "div.experience-loader"}]})
    monkeypatch.setattr(qa_browser, "_eval_text", evaluate)
    assert qa.wait_intro_settle("ref", tmp_path, 4051) is expected
    receipt = json.loads((tmp_path / "intro-readiness.json").read_text())
    assert receipt["status"] == ("ready" if expected else "unmeasurable")
    assert receipt["budgetMs"] == budget
    assert now[0] < 43 if expected else now[0] == pytest.approx(19.051)


@pytest.mark.parametrize("sample", [None, {}, {"ready": "true", "overlays": []}])
def test_probe_unavailable_is_not_ready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sample: Any) -> None:
    _clock(monkeypatch)
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: json.dumps(sample))
    assert qa.wait_intro_settle("ref", tmp_path, None) is False
    assert "error" in json.loads((tmp_path / "intro-readiness.json").read_text())["observations"][-1]


@pytest.mark.parametrize("sample", [
    {"ready": True, "overlays": [{"selector": ".loader"}]},
    {"ready": True, "overlays": [], "scanLimited": True},
    {"ready": True, "overlays": [], "ambiguousMatches": [{"selector": "div"}]},
    {"ready": True, "overlays": [], "unmeasurable": True},
])
def test_contradictory_probe_is_not_ready(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sample: dict[str, Any],
) -> None:
    _clock(monkeypatch)
    monkeypatch.setenv("UI_CLONE_INTRO_READY_TIMEOUT_MS", "300")
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: json.dumps(sample))
    assert qa.wait_intro_settle("ref", tmp_path, None) is False
    assert json.loads((tmp_path / "intro-readiness.json").read_text())["status"] == "unmeasurable"


@pytest.mark.parametrize("value,expected", [("90000", 90000), ("999999999", 120000), ("no", 15000)])
def test_observation_budget_is_bounded(monkeypatch: pytest.MonkeyPatch, value: str, expected: int) -> None:
    monkeypatch.setenv("UI_CLONE_INTRO_READY_TIMEOUT_MS", value)
    assert intro_readiness.timeout_ms() == expected


@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
@pytest.mark.parametrize("kind,ready", [
    ("static-loader", False), ("fading-loader", False), ("hidden-loader", True),
    ("hidden-parent", True), ("animated-canvas", True), ("fullscreen-hero", True),
    ("consent-wrapper", True), ("long-page", True), ("no-loader", True), ("observed-overlay", False),
])
def test_live_probe_distinguishes_loader_from_page_surfaces(tmp_path: Path, kind: str, ready: bool) -> None:
    if kind == "observed-overlay":
        (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({"overlays": [
            {"selector": "#cover", "exitMs": 6000}, {"selector": "#scene", "exitMs": None},
        ]}))
    script = intro_readiness.probe(tmp_path)
    harness = r"""
const kind = process.argv[1];
global.innerWidth=1440;global.innerHeight=900;global.CSS={escape:s=>s};
const style={position:'fixed',display:'block',visibility:'visible',opacity:'1',zIndex:'999',transform:'none'};
const node=(id,cls,tag='DIV',extra={})=>({id,className:cls,classList:cls.split(' ').filter(Boolean),tagName:tag,attributes:[],parentElement:null,
 getBoundingClientRect:()=>({left:0,top:0,right:1440,bottom:900,width:1440,height:900}),style:{...style,...extra}});
const loader=node('', 'experience-loader');
let nodes=[];
if(kind==='static-loader'||kind==='fading-loader'||kind==='hidden-loader'||kind==='hidden-parent')nodes=[loader];
if(kind==='fading-loader')loader.style.opacity='.01';
if(kind==='hidden-loader')loader.style.opacity='0';
if(kind==='hidden-parent')loader.parentElement=node('parent','', 'DIV',{opacity:'0'});
if(kind==='animated-canvas')nodes=[node('canvas','','CANVAS')];
if(kind==='fullscreen-hero')nodes=[node('scene','hero'),node('canvas','','CANVAS')];
if(kind==='consent-wrapper')nodes=[node('iubenda-cs-banner','consent')];
if(kind==='long-page')nodes=Array.from({length:2000},(_,i)=>node('item'+i,'content'));
if(kind==='observed-overlay')nodes=[node('cover',''),node('scene','')];
global.getComputedStyle=el=>el.style;
global.document={body:{},readyState:'complete',fonts:{status:'loaded'},querySelectorAll:s=>
 s.startsWith('#')?nodes.filter(n=>'#'+n.id===s):nodes.filter(n=>/load|splash/i.test(n.id+' '+n.className))};
console.log(JSON.stringify(eval(process.argv[2])));
"""
    result = subprocess.run(["node", "-e", harness, kind, script], capture_output=True, text=True, check=True, timeout=10)
    sample = json.loads(result.stdout)
    assert sample["ready"] is ready
    assert sample["scanLimited"] is False


@pytest.mark.parametrize("blocked", ["ref", "impl"])
def test_width_stops_before_measurements_if_either_intro_unready(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, blocked: str,
) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda *_a: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda session, *_a: session != blocked)
    monkeypatch.setattr(qa, "_doc_height", lambda *_a: pytest.fail("unready height must not be measured"))
    row = qa.run_width("ref", "impl", 1440, ref_url="https://ref", impl_url="http://impl", ref_root=tmp_path,
                       recon=None, intro_settle_ms=4051, slice_threshold=.03, ssim_threshold=.9)
    assert row["pass"] is False
    assert row["slices"][0]["status"] == "unmeasurable"
    assert row["scrollIssueCode"] == "intro-not-ready"


def test_unready_reload_is_excluded_from_calibration(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa_calibration, "_reload", lambda *_a: None)
    monkeypatch.setattr(qa_calibration, "wait_intro_settle", lambda *_a: False)
    monkeypatch.setattr(qa_calibration, "install_gpu_toggle", lambda *_a: pytest.fail("unready sample must not be captured"))
    stats: dict[str, Any] = {"reloads": 0}
    assert qa.capture_reload_frames("ref", [{"offset": 0}], requested=2, width=1440,
        slice_dir=tmp_path, ref_root=tmp_path, gpu_selectors=[], hidden=False, intro_settle_ms=4051, stats=stats) == [[]]
    assert len(stats["unreadyReloads"]) == 2


def test_health_stops_before_blank_check_when_intro_unready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa_health, "_fetch_impl_page", lambda *_a: (200, "<html>ok</html>", None))
    monkeypatch.setattr(qa_health, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa_health, "wait_intro_settle", lambda *_a: False)
    monkeypatch.setattr(qa_health, "_screenshot", lambda *_a: pytest.fail("unready screenshot must not be graded"))
    result = qa.run_health("ref", "impl", "https://ref", "http://impl", tmp_path,
                           impl_root=None, intro_settle_ms=4051)
    assert result["pass"] is False
    assert result["checks"][-1]["unmeasurable"] is True


def test_gpu_stops_before_frame_capture_when_intro_unready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(qa_gpu, "_open_at_width", lambda *_a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: False)
    monkeypatch.setattr(qa_gpu, "capture_motion_frames", lambda *_a, **_k: pytest.fail("unready GPU frames"))
    result = qa.check_gpu_surface("ref", "impl", {
        "selector": "canvas", "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900},
    }, tmp_path, ref_url="https://ref", impl_url="http://impl")
    assert result["verdict"] == "incomplete"
    assert "UNMEASURABLE" in result["reason"]


def test_variant_reload_cannot_align_loader_pixels(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    shots: list[str] = []
    def screenshot(session: str, path: Path) -> bool:
        shots.append(session)
        Image.new("RGB", (10, 10), "red" if session == "impl" else "blue").save(path)
        return True
    monkeypatch.setattr(qa_browser, "_screenshot", screenshot)
    monkeypatch.setattr(qa_browser, "_reload", lambda *_a: None)
    monkeypatch.setattr(qa_browser, "wait_intro_settle", lambda *_a: False)
    result = qa.align_reference_variant("ref", "impl", tmp_path, 4051)
    assert result["unmeasurable"] is True
    assert result["aligned"] is False
    assert shots == ["impl", "ref"]


def test_gpu_liveness_cannot_certify_context_behind_loader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    commands: list[list[str]] = []
    monkeypatch.setattr(qa_gpu, "_run_agent_browser", lambda args: commands.append(args))
    monkeypatch.setattr(qa_gpu, "_set_viewport", lambda *_a: None)
    monkeypatch.setattr(qa_gpu, "_reload", lambda *_a: None)
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", lambda *_a: False)
    monkeypatch.setattr(qa_gpu, "_eval_text", lambda *_a: pytest.fail("context probe before readiness"))
    folders: list[Path] = []

    def unready(_session: str, folder: Path, _ms: int) -> bool:
        folders.append(folder)
        return False
    monkeypatch.setattr(qa_gpu, "wait_intro_settle", unready)
    assert qa.impl_gpu_surfaces("impl", "http://impl", tmp_path / "init.js", 4051) is None
    assert folders[0].parent == tmp_path  # readiness looks for the recon loader history in the parents
    assert commands[-1][-1] == "close"


@pytest.mark.parametrize("settle_ms", [15000, 16000])
def test_minimum_delay_preserves_two_clear_observation_budget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, settle_ms: int,
) -> None:
    now = _clock(monkeypatch)
    monkeypatch.setenv("UI_CLONE_INTRO_READY_TIMEOUT_MS", "15000")
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_a: json.dumps({"ready": True, "overlays": []}))
    assert qa.wait_intro_settle("ref", tmp_path, settle_ms) is True
    receipt = json.loads((tmp_path / "intro-readiness.json").read_text())
    assert len(receipt["observations"]) == 2
    assert receipt["minimumWaitMs"] == 15000
    assert receipt["observedMs"] == qa_browser.INTRO_SETTLE_POLL_MS
    assert now[0] == pytest.approx(15 + qa_browser.INTRO_SETTLE_POLL_MS / 1000)


@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
@pytest.mark.parametrize("selector,positions,ready", [
    ("div", ["static"], True),
    ("div", ["fixed-full"], False),
    ("div.shared", ["static", "static"], True),
    ("div.shared", ["fixed", "static"], False),
    ("div.shared", ["fixed-full", "static"], False),
    ("div:nth-of-type(1)", ["static"], True),
    ("div:nth-of-type(1)", ["fixed"], False),
])
def test_transient_selector_cannot_reclassify_ordinary_content(
    tmp_path: Path, selector: str, positions: list[str], ready: bool,
) -> None:
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({"overlays": [
        {"selector": selector, "exitMs": 1500},
    ]}))
    harness = r"""
global.innerWidth=1440;global.innerHeight=900;global.CSS={escape:s=>s};
const nodes=JSON.parse(process.argv[2]).map((position,i)=>({id:'content'+i,className:'shared',
 classList:['shared'],tagName:'DIV',attributes:[],parentElement:null,position:position.replace('-full',''),
 getBoundingClientRect:()=>({left:0,top:0,right:position.endsWith('-full')?1440:500,
 bottom:position.endsWith('-full')?900:500,width:500,height:500})}));
global.getComputedStyle=el=>({display:'block',visibility:'visible',opacity:'1',position:el.position});
global.document={body:{},readyState:'complete',fonts:{status:'loaded'},
 querySelectorAll:s=>s===process.argv[1]?nodes:[]};
console.log(JSON.stringify(eval(process.argv[3])));
"""
    result = subprocess.run(["node", "-e", harness, selector, json.dumps(positions),
                             intro_readiness.probe(tmp_path)],
                            capture_output=True, text=True, check=True, timeout=10)
    sample = json.loads(result.stdout)
    assert sample["ready"] is ready
    assert sample["scanLimited"] is False
    assert sample["overlays"] == []
    assert bool(sample["ambiguousMatches"]) is not ready


@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
def test_anonymous_lifecycle_overlay_gets_structural_selector() -> None:
    probe = Path(__file__).resolve().parents[1] / "skills/ui-reverse-engineering/scripts/probes/load-lifecycle.js"
    harness = r"""
const fs=require('fs');let tick;
global.performance={now:()=>100};global.setInterval=fn=>(tick=fn,1);
global.clearInterval=()=>{};global.setTimeout=()=>1;
global.MutationObserver=class{observe(){}disconnect(){}};
global.innerWidth=1440;global.innerHeight=900;global.CSS={escape:s=>s};
const body={nodeType:1,tagName:'BODY',parentElement:null};
const sibling={tagName:'DIV',previousElementSibling:null};
const overlay={nodeType:1,tagName:'DIV',id:'',classList:[],attributes:[],childNodes:[],
 isConnected:true,parentElement:body,previousElementSibling:sibling,
 getBoundingClientRect:()=>({left:0,top:0,right:1440,bottom:900})};
global.getComputedStyle=()=>({position:'fixed',display:'block',visibility:'visible',opacity:'1'});
global.document={body,documentElement:{},createTreeWalker:()=>{
 let read=false;return{nextNode:()=>read?null:(read=true,overlay)};}};
eval(fs.readFileSync(process.argv[1],'utf8'));tick();
console.log(JSON.stringify(global.__uiCloneLoadLifecycle.stop()));
"""
    result = subprocess.run(["node", "-e", harness, str(probe)], capture_output=True,
                            text=True, check=True, timeout=10)
    row = json.loads(result.stdout)["overlays"][0]
    assert row["selector"] == "body:nth-of-type(1) > div:nth-of-type(2)"
    assert row["identity"] == {"schemaVersion": 1, "tag": "div", "id": "", "classes": [],
                               "attributes": {}, "childTags": [], "truncated": False}


@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
@pytest.mark.parametrize("kind", [
    "anonymous-loader", "reused-hero", "progress-update", "legacy-hero",
    "returned", "duplicate", "partial",
])
def test_positioned_selector_requires_captured_identity(tmp_path: Path, kind: str) -> None:
    selector = "html:nth-of-type(1) > body:nth-of-type(1) > div:nth-of-type(1)"
    identity: dict[str, Any] | None = {
        "schemaVersion": 1, "tag": "div", "id": "", "classes": [],
        "attributes": {}, "childTags": ["span"], "truncated": False,
    }
    if kind == "progress-update":
        assert identity is not None
        identity["classes"] = ["intro-cover"]
    if kind == "legacy-hero":
        selector, identity = "div", None
    row: dict[str, Any] = {"selector": selector, "identity": identity, "exitMs": 1500}
    if kind in ("returned", "duplicate", "partial"):
        row["postExit"] = {
            "schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
            "events": [{"ms": 1500, "visible": False, "reason": "display"},
                       {"ms": 1600, "visible": True, "reason": "visible"}],
            "truncated": False, "visibleAtStop": True, "returnCount": 1, "visibleSamples": 8,
            "firstReturnMs": 1600, "lastReturnMs": 1600, "lastSampleMs": 2300, "maxGapMs": 100,
        }
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({
        "status": "captured", "scanLimited": kind == "partial",
        "overlaysTruncated": False, "selfStopped": False, "overlays": [row],
    }))
    harness = r"""
const kind=process.argv[1];global.innerWidth=1440;global.innerHeight=900;global.CSS={escape:s=>s};
const isHero=kind.endsWith('hero');
const node={id:'',className:isHero?'hero':kind==='progress-update'?'intro-cover active':'',
 classList:isHero?['hero']:kind==='progress-update'?['intro-cover','active']:[],
 tagName:'DIV',attributes:[{name:'aria-valuenow',value:'98'}],parentElement:null,
 textContent:'98%',getAttribute:()=>null,
 children:(isHero?['H1','IMG']:kind==='progress-update'?['SPAN','SPAN']:['SPAN']).map(tagName=>({tagName})),
 getBoundingClientRect:()=>({left:0,top:0,right:1440,bottom:900,width:1440,height:900})};
global.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1',position:'absolute'});
global.document={body:{},readyState:'complete',fonts:{status:'loaded'},
 querySelectorAll:s=>s===process.argv[2]?(kind==='duplicate'?[node,{...node}]:[node]):[]};
console.log(JSON.stringify(eval(process.argv[3])));
"""
    result = subprocess.run(["node", "-e", harness, kind, selector, intro_readiness.probe(tmp_path)],
                            capture_output=True, text=True, check=True, timeout=10)
    sample = json.loads(result.stdout)
    if kind == "duplicate":
        # Two elements answer to the recorded selector, so the row cannot name the overlay that left.
        assert sample["ready"] is True and sample["overlays"] == [] and sample["ambiguousMatches"] == []
        assert sample["sharedSelectorMatches"] == [{"selector": selector, "matches": 2}]
        return
    assert sample["ready"] is False and sample["sharedSelectorMatches"] == []
    if kind in {"anonymous-loader", "progress-update", "returned", "partial"}:
        assert sample["overlays"][0]["observedTransient"] is True
        assert sample["overlays"][0]["reconHistory"] == {
            "returned": "returned-visible", "partial": "partial",
        }.get(kind, "not-recorded")
        assert sample["ambiguousMatches"] == []
    else:
        assert sample["overlays"] == []
        assert sample["unmeasurable"] is True
        assert sample["ambiguousMatches"] == [{"selector": selector, "reason":
            "captured-identity-mismatch" if kind == "reused-hero" else "captured-identity-unavailable"}]


def _layer(classes: list[str], exit_ms: float | None) -> dict[str, Any]:
    return {"selector": "div." + ".".join(classes), "exitMs": exit_ms, "identity": {
        "schemaVersion": 1, "tag": "div", "id": "", "classes": sorted(classes), "attributes": {},
        "childTags": ["picture"], "truncated": False}}


@pytest.mark.parametrize(("rows", "stacked"), [
    # Two slides hidden in one step, and the slide that stayed.
    ([_layer(["slide"], 607.9), _layer(["slide"], 608.0), _layer(["slide", "active"], None)], {0, 1}),
    # A cover that leaves alone may be a loader.
    ([_layer(["slide"], 607.9), _layer(["slide", "active"], None)], set()),
    # Two covers that leave one after the other.
    ([_layer(["slide"], 607.9), _layer(["slide"], 1900.0), _layer(["slide", "active"], None)], set()),
    # Nothing like them stayed.
    ([_layer(["slide"], 607.9), _layer(["slide"], 608.0), _layer(["photo"], None)], set()),
])
def test_a_slide_stack_is_not_waited_for_as_a_loader(tmp_path: Path, rows: list[dict[str, Any]], stacked: set[int]) -> None:
    assert intro_readiness._stacked_layers(rows) == stacked
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({"overlays": rows}))
    assert ("div.slide" in intro_readiness.probe(tmp_path)) is not bool(stacked)

@pytest.mark.skipif(shutil.which("node") is None, reason="node unavailable")
@pytest.mark.parametrize(("shown", "ready"), [(["embed", "video"], True), (["embed"], False), (["embed", "other"], False)])
def test_a_layer_that_recon_saw_stay_is_not_the_loader_that_shares_its_class(tmp_path: Path, shown: list[str], ready: bool) -> None:
    rows = [_layer(["embed"], 4503.8), _layer(["embed", "video"], None)]
    (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({"overlays": rows}))
    harness = r"""
const {names,probe}=JSON.parse(require('fs').readFileSync(0,'utf8'));global.innerWidth=1440;global.innerHeight=900;global.CSS={escape:s=>s};
const node={id:'',className:names.join(' '),classList:names,tagName:'DIV',attributes:[],parentElement:null,getAttribute:()=>null,
 children:[{tagName:'PICTURE'}],getBoundingClientRect:()=>({left:0,top:0,right:1440,bottom:900,width:1440,height:900})};
global.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1',position:'absolute'});
global.document={body:{},readyState:'complete',fonts:{status:'loaded'},querySelectorAll:s=>s==='div.embed'?[node]:[]};
console.log(JSON.stringify(eval(probe)));
"""
    (tmp_path / "harness.js").write_text(harness, encoding="utf-8")
    result = subprocess.run(["node", str(tmp_path / "harness.js")], capture_output=True,
                            input=json.dumps({"names": shown, "probe": intro_readiness.probe(tmp_path)}), text=True, check=True, timeout=10)
    assert json.loads(result.stdout)["ready"] is ready


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_loader_element_that_the_page_keeps_is_over_when_it_is_clear(tmp_path: Path) -> None:
    keep = {"schemaVersion": 1, "tag": "div", "id": "preloader", "classes": ["wrap"], "attributes": {}, "childTags": [], "truncated": False}
    seen = {"status": "captured", "scanLimited": True, "overlaysTruncated": False, "overlays": [
        {**_layer(["cover"], 300.0), "lastSeenMs": 200.0}, {"selector": "#preloader", "identity": keep, "exitMs": None, "lastSeenMs": 5000.0}]}
    never = {**seen, "overlays": [seen["overlays"][1]]}  # type: ignore[index]
    page = """<style>#preloader{{position:fixed;inset:0;pointer-events:none;{style}}}.preloader-logo{{position:absolute;width:90px;height:26px}}
.preloader-cover{{position:absolute;inset:0;background:navy}}</style><main>Story</main>
<div id="preloader" class="wrap"><div class="preloader-logo">Logo</div>{extra}</div>"""
    cases = [(seen, "", "", 1500, True), (seen, "", "", 0, False), (never, "", "", 1500, False), (seen, "background:white", "", 1500, False),
             (seen, "pointer-events:auto", "", 1500, False), (seen, "", '<div class="preloader-cover"></div>', 1500, False)]
    # A second copy of a logo layer came and went. The first one stays for good.
    def copied(first_seen: float) -> dict[str, Any]:
        return {**seen, "overlays": [*never["overlays"], {**_layer(["logo"], None), "firstSeenMs": first_seen, "lastSeenMs": 5000.0},  # type: ignore[misc]
                                     {**_layer(["logo"], 300.0), "firstSeenMs": 200.0, "lastSeenMs": 280.0}]}
    logo = '</div><style>.logo{{position:fixed;inset:0;pointer-events:none;{}}}</style><div class="logo"><picture></picture>'
    cases += [(copied(100.0), "", logo.format(""), 1500, True), (copied(100.0), "", logo.format(""), 0, False),
              (copied(100.0), "", logo.format("background:white"), 1500, False), (copied(250.0), "", logo.format(""), 1500, False)]
    plan = []
    for index, (data, style, extra, wait, _) in enumerate(cases):
        folder = tmp_path / str(index)
        folder.mkdir()
        (folder / "load-lifecycle-summary.json").write_text(json.dumps(data), encoding="utf-8")
        plan.append({"html": page.format(style=style, extra=extra), "wait": wait, "probe": intro_readiness.probe(folder)})
    runtime = json.dumps((Path(__file__).resolve().parents[1] / "scripts/extract/motion-runtime.mjs").as_uri())
    (tmp_path / "probe.mjs").write_text(f"import {{loadMotionRuntime}} from {runtime};" + """
import {readFileSync} from 'node:fs';
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
const found = [];
for (const {html, wait, probe} of JSON.parse(readFileSync(0, 'utf8'))) {
  const page = await browser.newPage(); await page.setContent(html); await page.waitForTimeout(wait);
  found.push((await page.evaluate(probe)).ready); await page.close();
}
process.stdout.write(JSON.stringify(found)); await browser.close();""", encoding="utf-8")
    done = subprocess.run(["node", str(tmp_path / "probe.mjs")], input=json.dumps(plan), capture_output=True, text=True, timeout=60, check=True)
    assert json.loads(done.stdout) == [ready for *_, ready in cases]


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_elements_that_share_the_class_of_a_gone_loader_do_not_hold_the_page_back(tmp_path: Path) -> None:
    parts = """<style>.bg{position:absolute;inset:0;background:navy}nav{position:absolute;width:64px;height:46px}main{position:relative;height:900px}</style>
<main><span class="bg hero"></span>Story</main><nav><span class="bg"></span></nav><main><span class="bg"></span></main>"""
    loader = '<span class="bg" style="position:fixed"></span>'
    gone = {**_layer(["bg"], 6601.8), "selector": "span.bg", "bbox": {"x": 0, "y": 0, "width": 1440, "height": 900}}
    gone["identity"] = {**gone["identity"], "tag": "span", "childTags": []}
    runtime = json.dumps((Path(__file__).resolve().parents[1] / "scripts/extract/motion-runtime.mjs").as_uri())
    (tmp_path / "probe.mjs").write_text(f"import {{loadMotionRuntime}} from {runtime};" + """
import {readFileSync} from 'node:fs';
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
const found = [];
for (const {html, width, probe} of JSON.parse(readFileSync(0, 'utf8'))) {
  const page = await browser.newPage({viewport: {width, height: 900}}); await page.setContent(html);
  found.push(await page.evaluate(probe)); await page.close();
}
process.stdout.write(JSON.stringify(found)); await browser.close();""", encoding="utf-8")

    def see(plan: list[dict[str, Any]]) -> list[Any]:
        done = subprocess.run(["node", str(tmp_path / "probe.mjs")], input=json.dumps(plan), capture_output=True, text=True, timeout=60, check=True)
        found: list[Any] = json.loads(done.stdout)
        return found

    def probe(row: dict[str, Any]) -> str:
        (tmp_path / "load-lifecycle-summary.json").write_text(json.dumps({"overlays": [row]}), encoding="utf-8")
        return intro_readiness.probe(tmp_path)

    noted, covered = deepcopy(gone), deepcopy(gone)
    intro_readiness.record_remaining(lambda script: see([{"html": parts, "width": 1440, "probe": script}])[0], [noted])
    intro_readiness.record_remaining(lambda script: see([{"html": parts + loader, "width": 1440, "probe": script}])[0], [covered])
    assert [(layer["classes"], layer["like"]) for layer in noted["remaining"]] == [(["bg", "hero"], False), (["bg"], True)]
    assert "remaining" not in covered  # The loader is still there, so nothing is known about its namesakes.
    # An older recon has no note. Its shared selector decides nothing, as with slides that share one class.
    plan = [{"html": html, "width": width, "probe": probe(row)} for html, width, row in (
        (parts, 1440, gone), (parts, 1440, noted), (parts + loader, 1440, noted), (parts + loader, 390, noted), (parts, 390, noted))]
    assert [result["ready"] for result in see(plan)] == [True, True, False, False, True]
