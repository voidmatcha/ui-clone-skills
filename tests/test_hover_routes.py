"""Native probes must use matching, reachable points in both browsers."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from ui_clone.fast import hover_routes, qa_motion


def probe(reference: dict | None = None, *, blocked: bool = False) -> dict:
    if not shutil.which("node"):
        pytest.skip("Node needed for the browser fixture")
    fixture = """
    globalThis.innerWidth=400; globalThis.innerHeight=200; globalThis.scrollY=0;
    const el={tagName:'DIV',textContent:'',closest:()=>null,getAttribute:()=>null,
        getBoundingClientRect:()=>({x:0,y:0,width:400,height:200}),
        setAttribute(){},contains:()=>false,scrollIntoView(){}};
    globalThis.document={querySelectorAll:s=>s==='.veil'?[el]:[],documentElement:{scrollHeight:200},
        elementFromPoint:(x,y)=>x<130&&!BLOCKED?el:null};
    globalThis.scrollTo=()=>{};globalThis.setTimeout=cb=>cb();
    globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1'});
    """.replace("BLOCKED", json.dumps(blocked))
    script = qa_motion._hover_prepare_js(".veil", reference)
    result = subprocess.run(
        ["node"],
        input="(async()=>{" + fixture + "console.log(JSON.stringify(await " + script + "));})()",
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    receipt = json.loads(result.stdout)
    assert isinstance(receipt, dict)
    return receipt


def test_covered_center_uses_a_real_visible_point() -> None:
    receipt = probe()
    assert receipt["status"] == "ready"
    assert receipt["anchor"][0] * 400 < 130
    assert probe(receipt)["anchor"] == receipt["anchor"]
    assert probe(receipt, blocked=True)["status"] == "unmeasurable"


def test_covered_surface_stays_unmeasurable() -> None:
    assert probe(blocked=True)["status"] == "unmeasurable"


def test_no_implicit_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UI_CLONE_HOVER_PLAN", raising=False)
    assert hover_routes.load(["a"]) is None


def test_wrong_url_refuses_even_a_visible_owner() -> None:
    if not shutil.which("node"):
        pytest.skip("Node needed for the browser fixture")
    script = qa_motion._hover_prepare_js(
        ".photo", route={"url": "https://right.example/", "owner": "a"}
    )
    result = subprocess.run(
        ["node"],
        input="(async()=>{globalThis.location={href:'https://wrong.example/'};console.log(JSON.stringify(await "
        + script
        + "));})()",
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert json.loads(result.stdout)["status"] == "unmeasurable"


def test_explicit_missing_target_is_not_a_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        hover_routes,
        "load",
        lambda _: {"urls": ["https://a", "https://b"], "routes": {".veil": {"owner": "a"}}},
    )
    monkeypatch.setattr(qa_motion, "_measure_hover_delta", lambda *args, **kwargs: None)
    row = qa_motion._run_transition_fires(
        "a", "b", {"transitions": [{"target": ".veil", "property": "opacity"}]}, None
    )
    assert row.get("status") == "unmeasurable" and row["pass"] is False


@pytest.mark.parametrize(
    "defect",
    ["different-region", "wrong-tag", "not-decorative", "opaque-input", "active-hit", None],
)
def test_decorative_foreground_requires_region_and_hit_proof(defect: str | None) -> None:
    if not shutil.which("node"):
        pytest.skip("Node needed for the browser fixture")
    fixture = """
    globalThis.innerWidth=400;globalThis.innerHeight=200;globalThis.scrollY=0;
    globalThis.location={href:'https://right.example/'};
    const region={}, defect=DEFECT;
    const img={tagName:'IMG',textContent:'',getAttribute:k=>k==='alt'?(defect==='not-decorative'?'product':''):null,
      closest:s=>s==='section'?region:s.includes('aria-hidden')?{}:null,
      getBoundingClientRect:()=>({x:0,y:0,width:400,height:200}),
      scrollIntoView(){},setAttribute(){},contains:()=>false};
    const heading={...img,tagName:defect==='wrong-tag'?'BUTTON':'SPAN',textContent:'Title',
      closest:s=>s==='section'&&defect!=='different-region'?region:s.includes('button')&&defect==='wrong-tag'?heading:null};
    globalThis.document={querySelectorAll:s=>s==='img'?[img]:s==='h1 span'?[heading]:[],documentElement:{scrollHeight:200},
      elementFromPoint:()=>defect==='active-hit'?img:heading};
    globalThis.scrollTo=()=>{};globalThis.setTimeout=cb=>cb();
    globalThis.getComputedStyle=el=>({display:'block',visibility:'visible',opacity:'1',pointerEvents:el===img&&defect!=='opaque-input'?'none':'auto'});
    """.replace("DEFECT", json.dumps(defect))
    script = qa_motion._hover_prepare_js(
        "img", route={"url": "https://right.example/", "foreground": "h1 span"}
    )
    result = subprocess.run(
        ["node"],
        input="(async()=>{" + fixture + "console.log(JSON.stringify(await " + script + "));})()",
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    receipt = json.loads(result.stdout)
    assert receipt["status"] == ("unmeasurable" if defect else "ready")
    if not defect:
        assert receipt["passive"] and receipt["inputIdentity"]["name"] == "Title"


@pytest.mark.parametrize(
    "bad",
    [
        {"script": "window.close()"},
        {"before": {"action": "click", "selector": "form button"}},
        {"before": {"action": "tab", "selector": "a", "text": "x"}},
        {"owner": "a", "control": "button"},
        {"foreground": "span"},
        {"control": "a", "phase": {"selector": ".on", "settleMs": 50}},
        {"phase": {"selector": ".on", "settleMs": True}},
        {"phase": {"selector": ".on", "settleMs": 0}},
        {"phase": {"selector": " ", "settleMs": 50}},
        {"owner": "a", "pass": True},
    ],
)
def test_rejects_unsupported_routes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad: dict
) -> None:
    path = tmp_path / "plan.json"
    plan = {"urls": ["https://example.org/", "http://localhost/"], "routes": {".target": bad}}
    path.write_text(json.dumps(plan))
    monkeypatch.setenv("UI_CLONE_HOVER_PLAN", str(path))
    with pytest.raises(ValueError):
        hover_routes.load([".target"])


def test_load_binds_to_selected_target_and_valid_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "plan.json"
    urls = ["https://example.org/", "http://localhost/"]
    plan = {"urls": urls, "routes": {".target": {"owner": "a"}}}
    path.write_text(json.dumps(plan))
    monkeypatch.setenv("UI_CLONE_HOVER_PLAN", str(path))
    assert hover_routes.load([".target"]) == plan
    with pytest.raises(ValueError):
        hover_routes.load([".different"])
    urls[0] = "file:///tmp/page"
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError):
        hover_routes.load([".target"])


@pytest.mark.parametrize("side", ["ref", "impl"])
def test_no_click_when_either_precondition_fails(
    monkeypatch: pytest.MonkeyPatch, side: str
) -> None:
    monkeypatch.setattr(
        hover_routes,
        "_observe",
        lambda qa, s, *_: {"point": None if s == side else [5, 5], "visible": False},
    )
    receipts: list[dict] = []
    with pytest.raises(ValueError, match="precondition"):
        hover_routes.apply(None, ("ref", "impl"), ["a", "b"], {"action": "open"}, receipts)
    assert receipts[0]["commands"] == []


@pytest.mark.parametrize(
    "receipt",
    [
        {"ready": True},
        {"ready": True, "edge": 200, "now": 600},
        {"ready": True, "inactive": 201, "edge": 200, "now": 600},
        {"ready": True, "inactive": 99, "edge": 200, "now": 599},
        {"error": "cycle changed"},
        None,
    ],
)
def test_unproven_or_unsettled_phase_is_rejected(receipt: dict | None) -> None:
    qa = SimpleNamespace(_eval_text=lambda *_: receipt, _unwrap_eval_json=lambda x: x)
    route = {"url": "https://example.org/", "phase": {"selector": ".on", "settleMs": 400}}
    with pytest.raises(ValueError):
        hover_routes.await_phase(qa, "ref", ".photo", route)


def test_phase_observation_carries_inactive_timestamp() -> None:
    samples = iter(
        [{"pending": {"inactive": 99}}, {"ready": True, "inactive": 99, "edge": 200, "now": 600}]
    )
    qa = SimpleNamespace(_eval_text=lambda *_: next(samples), _unwrap_eval_json=lambda x: x)
    route = {"url": "https://example.org/", "phase": {"selector": ".on", "settleMs": 400}}
    assert hover_routes.await_phase(qa, "ref", ".photo", route)["edge"] == 200


@pytest.mark.parametrize("problem", ["missing", "focus", "moved"])
def test_failed_route_retains_failure_and_other_entries(
    monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    monkeypatch.setattr(
        hover_routes,
        "load",
        lambda _: {
            "urls": ["https://a", "https://b"],
            "routes": {".photo": {"before": {"action": "tab", "selector": "a"}}},
        },
    )

    def prepare(*args: object) -> None:
        raise ValueError(problem)

    monkeypatch.setattr(hover_routes, "apply", prepare)
    monkeypatch.setattr(qa_motion, "_measure_hover_delta", lambda *a, **k: None)
    row = qa_motion._run_transition_fires(
        "ref",
        "impl",
        {"transitions": [{"target": x, "property": "opacity"} for x in (".photo", ".other")]},
        None,
    )
    assert (
        row["pass"] is False and row["entries"][0]["reason"] == problem and len(row["entries"]) == 2
    )


@pytest.mark.parametrize("mismatch", [None, "identity", "anchor", "scrollY", "phase"])
def test_phase_requires_equal_input_and_receipts(
    monkeypatch: pytest.MonkeyPatch, mismatch: str | None
) -> None:
    def measure(session: str, *args: object, **kwargs: object) -> tuple:
        receipt = {
            "status": "measured",
            "identity": {"name": "A"},
            "anchor": [0.5, 0.5],
            "scrollY": 10,
            "phase": {"edge": 100},
        }
        if mismatch and session == "impl":
            receipt.pop(mismatch)
        return True, {"opacity": "0", "_hover": receipt}, {"opacity": "1"}

    monkeypatch.setattr(qa_motion, "_measure_hover_delta", measure)
    entry: dict = {
        "selector": "a",
        "route": {
            "urls": ["https://a", "https://b"],
            "configuration": {"phase": {"selector": ".on", "settleMs": 400}},
        },
    }
    qa_motion._observe_transition(entry, "ref", "impl", None)
    assert entry["outcome"] == ("unmeasurable" if mismatch else "pass")


def test_previous_offscreen_scan_cannot_change_phase_start(monkeypatch: pytest.MonkeyPatch) -> None:
    y = {"ref": 420, "impl": 0}
    history = []

    def scroll(session: str, offset: int) -> None:
        y[session] = offset

    def sample(_qa: object, session: str, *_: object) -> dict:
        history.append(y[session])
        return {"ready": True}

    qa = SimpleNamespace(
        _run_agent_browser=lambda args: subprocess.CompletedProcess(args, 0, "", ""),
        _eval_text=lambda *_: None,
        _unwrap_eval_json=lambda x: x,
        _scroll_to=scroll,
    )
    monkeypatch.setattr(hover_routes, "await_phase", sample)
    for s in y:
        qa_motion._measure_hover_delta(
            s, ".slide a", qa, route={"phase": {"selector": ".active", "settleMs": 500}}
        )
    assert history == [0, 0]


@pytest.mark.parametrize("changed", [True, False])
def test_unchanged_paired_hover_never_becomes_positive(
    monkeypatch: pytest.MonkeyPatch, changed: bool
) -> None:
    def measure(session: str, *args: object, **kwargs: object) -> tuple:
        fired = session == "impl" and changed
        return (
            fired,
            {"opacity": "1", "_hover": {"status": "measured"}},
            {"opacity": "0" if fired else "1"},
        )

    monkeypatch.setattr(qa_motion, "_measure_hover_delta", measure)
    entry: dict = {
        "selector": "img",
        "route": {"urls": ["https://a", "https://b"], "configuration": {"owner": "a"}},
    }
    qa_motion._observe_transition(entry, "ref", "impl", None)
    assert entry["outcome"] == ("fail" if changed else "skip")


@pytest.mark.parametrize("continuous", [True, False])
def test_smooth_return_before_hover_selection(continuous: bool) -> None:
    if not shutil.which("node"):
        pytest.skip("Node needed for the browser fixture")
    code = """
    globalThis.innerWidth=400;globalThis.innerHeight=200;globalThis.scrollY=720;
    let tick=0;
    globalThis.setTimeout=cb=>{
      scrollY=CONTINUOUS ? scrollY-1 : [520,331,120,0][tick++] || 0;
      cb();
    };
    const el={tagName:'BUTTON',textContent:'Customize',closest:()=>null,getAttribute:()=>null,
       getBoundingClientRect:()=>({x:0,y:0,width:140,height:30}),setAttribute(){},contains:()=>false};
    globalThis.document={querySelectorAll:s=>s==='.fixed'?[el]:[],elementFromPoint:()=>el};
    globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1'});
    """.replace("CONTINUOUS", json.dumps(continuous))
    script = qa_motion._hover_prepare_js(".fixed")
    result = subprocess.run(
        ["node"],
        input="(async()=>{" + code + "console.log(JSON.stringify(await " + script + "));})()",
        capture_output=True, text=True, check=True, timeout=10,
    )
    receipt = json.loads(result.stdout)
    if continuous:
        assert receipt["status"] == "unmeasurable"
        assert len(receipt["landing"]) == 19
    else:
        assert receipt["status"] == "ready"
        assert receipt["landing"][:3] == [720, 520, 331]
        assert receipt["landing"][-4:] == [0, 0, 0, 0]
        assert receipt["scrollY"] == 0


def test_nested_panel_replays_centering_before_matching_native_hit() -> None:
    if not shutil.which("node"):
        pytest.skip("Node needed for the browser fixture")
    fixture = """
    globalThis.innerWidth=400;globalThis.innerHeight=900;globalThis.scrollY=0;
    globalThis.scrollTo=()=>{};globalThis.setTimeout=cb=>cb();
    let inner=0;
    const clip={scrollTop:12,scrollLeft:0,parentElement:null,
        scrollTo:({top,left})=>{clip.scrollTop=top;clip.scrollLeft=left}};
    const panel={scrollTop:0,scrollLeft:0,parentElement:clip};
    const el={tagName:'BUTTON',textContent:'Preferences',closest:()=>null,
        parentElement:panel,getAttribute:()=>null,
        scrollIntoView(){inner=191;clip.scrollTop+=36;clip.scrollLeft+=20;panel.scrollTop=inner;},
        getBoundingClientRect:()=>({x:20,y:795-inner,width:140,height:30}),
        setAttribute(){},contains:()=>false};
    globalThis.document={querySelectorAll:s=>s==='.item'?[el]:[],
        elementFromPoint:(x,y)=>y<720&&clip.scrollTop===12&&clip.scrollLeft===20&&panel.scrollTop>0?el:null,documentElement:{scrollHeight:900}};
    globalThis.getComputedStyle=el=>({display:'block',visibility:'visible',opacity:'1',
        overflowX:'auto',overflowY:el===clip?'hidden':'auto'});
    """

    def run(reference: dict | None = None, *, drift: bool = False) -> dict:
        script = qa_motion._hover_prepare_js(".item", reference)
        setup = fixture.replace("inner=191", "inner=170") if drift else fixture
        result = subprocess.run(
            ["node"],
            input="(async()=>{" + setup + "console.log(JSON.stringify(await " + script + "));})()",
            capture_output=True, text=True, check=True, timeout=10,
        )
        receipt = json.loads(result.stdout)
        assert isinstance(receipt, dict)
        return receipt

    ref = run()
    assert ref["status"] == "ready" and ref["centered"] == [20, 604]
    assert ref["restoredOverflow"] == [{"dx": 0, "dy": 36}]
    assert run(ref)["centered"] == ref["centered"]
    assert run(ref, drift=True)["reason"] == "centered hover target positions differ"
