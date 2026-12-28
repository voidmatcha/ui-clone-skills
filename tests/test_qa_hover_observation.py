"""Hover QA must prove input, correspondence and a stable before/after state."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_hover, qa_reveal
from ui_clone.fast import qa_motion as qm


def sample(*, hovered: bool = False, color: str = "black", y: int = 900) -> dict[str, Any]:
    return {"color": color, "_probe": {"scrollY": y, "hover": hovered, "hit": True,
                                      "rect": [20, 20, 30, 30]}}


class Browser:
    def __init__(self, samples: list[dict[str, Any]], *, failed_action: str = ""):
        self.samples = iter(copy.deepcopy(samples))
        self.calls: list[str] = []
        self.failed_action = failed_action

    def _run_agent_browser(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(args[3])
        return subprocess.CompletedProcess(args, int(args[3] == self.failed_action), "", "action failed")

    def _eval_text(self, session: str, script: str) -> str:
        if script.startswith("(async") and "const cs =" not in script:
            self.calls.append("prepare")
            return json.dumps({"status": "ready", "index": 1, "identity": {"tag": "SPAN", "name": "Second"},
                               "scrollY": 900, "selector": "[data-ui-clone-hover-probe]"})
        if "const cs =" in script:
            self.calls.append("snapshot")
            return json.dumps(next(self.samples))
        self.calls.append("cleanup")
        return "true"

    _unwrap_eval_json = staticmethod(json.loads)


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda *_args: None)


def test_hover_waits_until_scrolled_and_retains_native_actions() -> None:
    qa = Browser([sample(), sample(), sample(hovered=True, color="red"), sample()])
    result = qa_hover._measure_hover_delta("owned", ".dot", qa)
    assert result is not None and result[0]
    assert qa.calls == ["mouse", "prepare", "snapshot", "snapshot", "hover", "snapshot", "mouse", "snapshot", "cleanup"]
    before = result[1]
    assert before["_hover"]["status"] == "measured"
    assert before["_hover"]["index"] == 1
    assert before["_hover"]["reset"]["color"] == "black"
    assert len(before["_hover"]["actions"]) == 3
    assert before["_hover"]["actions"][0]["command"] == ["mouse", "move", "-1", "-1"]
    json.dumps(result)


@pytest.mark.parametrize("defect", ["baseline-drift", "hover-scroll", "missed-hit", "no-hover", "no-reset", "wrong-offset"])
def test_hover_observation_gaps_are_unmeasurable(defect: str) -> None:
    samples = [sample(), sample(), sample(hovered=True, color="red"), sample()]
    reference = None
    if defect == "baseline-drift":
        samples[0]["color"] = "blue"
    elif defect == "hover-scroll":
        samples[2]["_probe"]["scrollY"] = 901
    elif defect == "missed-hit":
        samples[2]["_probe"]["hit"] = False
    elif defect == "no-hover":
        samples[2]["_probe"]["hover"] = False
    elif defect == "no-reset":
        samples[3]["color"] = "red"
    else:
        reference = {"scrollY": 1900}
    result = qa_hover._measure_hover_delta("owned", ".dot", Browser(samples), reference=reference)
    assert result is not None and not result[0]
    assert result[1]["_hover"]["status"] == "unmeasurable"
    assert result[1]["_hover"]["reason"]


@pytest.mark.parametrize(("owner", "color", "measured"), [
    ({"hover": True, "hit": True}, "red", True),
    ({"hover": False, "hit": False}, "red", False),
    ({"hover": True, "hit": False}, "red", False),
    ({"hover": True, "hit": True}, "black", False),
    (None, "red", False),
])
def test_label_that_clips_itself_out_is_held_by_its_hovered_owner(
    owner: dict[str, bool] | None, color: str, measured: bool,
) -> None:
    after = sample(color=color)
    after["_probe"].update(hit=False, owner=owner)
    result = qa_hover._measure_hover_delta("owned", ".label", Browser([sample(), sample(), after, sample()]))
    assert result is not None and result[0] is measured
    receipt = result[1]["_hover"]
    assert receipt["status"] == ("measured" if measured else "unmeasurable")
    assert receipt.get("heldBy") == ("owner" if measured else None)


def test_failed_hover_command_is_not_a_missing_animation() -> None:
    qa = Browser([sample(), sample()], failed_action="hover")
    result = qa_hover._measure_hover_delta("owned", ".dot", qa)
    assert result is not None
    assert result[1]["_hover"]["reason"] == "native hover action failed"
    assert result[1]["_hover"]["actions"][1]["returncode"] == 1
    assert qa.calls[-2:] == ["mouse", "cleanup"]


def test_target_selection_replays_reference_ordinal_and_identity() -> None:
    script = qa_hover._hover_prepare_js(".dot", {"index": 2, "identity": {"tag": "SPAN", "name": "Next"}, "scrollY": 900})
    assert "nodes[reference.index]" in script
    assert "['tag','owner','name'].some(key=>semantic(el)[key]!==reference.identity[key])" in script
    assert "no visible hittable hover target" in script
    assert "document.elementFromPoint" in script
    assert "await align(reference.scrollY)" in script
    assert "attempt<3" in script


def test_unmeasurable_entry_cannot_make_the_gate_pass() -> None:
    row = qa_hover.transition_fires_result([{"selector": ".a", "outcome": "pass"},
                                     {"selector": ".b", "outcome": "unmeasurable"}])
    assert row["pass"] is False and row["status"] == "unmeasurable"


def test_hover_values_must_match_even_if_both_sides_change(monkeypatch: pytest.MonkeyPatch) -> None:
    def measured(session: str, *_args: Any) -> tuple[bool, dict[str, Any], dict[str, Any]]:
        return True, {"color": "black"}, {"color": "red" if session == "ref" else "blue"}
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measured)
    row = qm._run_transition_fires("ref", "impl", {"transitions": [{"target": ".a"}]}, object())
    assert row["pass"] is False
    assert row["entries"][0]["reason"] == "measured hover values differ from reference"


def test_generated_hover_scripts_parse_as_javascript() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable for generated JavaScript validation")
    for script in (qa_hover._hover_style_js(".dot"), qa_hover._hover_prepare_js(".dot")):
        result = subprocess.run([node, "--check"], input=script, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("wrong_identity", [False, True, "reordered", "hidden"])
def test_hidden_first_match_is_skipped_and_semantics_are_enforced(wrong_identity: bool | str) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable for generated JavaScript validation")
    reference = {"index": 1, "identity": {"tag": "SPAN", "owner": "SPAN", "name": "Other"}, "scrollY": 900}
    if wrong_identity == "reordered":
        reference["identity"] = {"name": "Second", "owner": "SPAN", "tag": "SPAN"}
    script = qa_hover._hover_prepare_js(".dot", reference if wrong_identity else None)
    fixture = r"""
      globalThis.innerWidth=1440; globalThis.innerHeight=900; globalThis.scrollY=900;
      const make=(width,name)=>({tagName:'SPAN',textContent:name,parentElement:null,
        closest:()=>null,getAttribute:()=>null,contains:()=>false,
        setAttribute(key,value){this[key]=value;},removeAttribute(){},
        getBoundingClientRect:()=>({x:20,y:20,width,height:20})});
      const nodes=[make(0,'Hidden'),make(20,'Second')];
      globalThis.document={querySelectorAll:s=>s==='.dot'?nodes:[],elementFromPoint:()=>nodes[1]};
      globalThis.scrollTo=()=>{}; globalThis.setTimeout=callback=>callback();
      globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1'});
    """
    if wrong_identity == "hidden":
        fixture = fixture.replace("display:'block'", "display:'none'")
    result = subprocess.run([node], input="(async()=>{" + fixture + "const result=await " + script
                            + ";console.log(JSON.stringify(result));})()", capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    if wrong_identity == "hidden":
        assert receipt == {"status": "not-applicable", "reason": "all matching targets are display:none at this viewport"}
    elif wrong_identity is True:
        assert receipt == {"status": "unmeasurable", "reason": "no matching hover target identity"}
    else:
        assert receipt["index"] == 1 and receipt["identity"]["name"] == "Second"
        assert receipt["scrollY"] == 900


def passive_sample(*, hovered: bool = False, color: str = "black", **subject_changes: Any) -> dict[str, Any]:
    value = sample(hovered=hovered, color=color)
    value["_subject"] = {"pointerEvents": "none", "hover": False, "sampleCount": 9, "hitCount": 0,
                         **subject_changes}
    return value


class PassiveBrowser(Browser):
    def _eval_text(self, session: str, script: str) -> str:
        if script.startswith("(async") and "const cs =" not in script:
            self.calls.append("prepare")
            return json.dumps({"status": "ready", "passive": True, "index": 0,
                               "identity": {"tag": "IMG", "owner": "IMG", "name": ""},
                               "inputIdentity": {"tag": "BUTTON", "owner": "BUTTON", "name": "Play"},
                               "scrollY": 900, "selector": "[data-ui-clone-hover-probe]",
                               "inputSelector": "[data-ui-clone-hover-input]"})
        return super()._eval_text(session, script)


@pytest.mark.parametrize("defect", [None, "pointerEvents", "hover", "sampleCount", "hitCount"])
def test_passive_media_requires_all_native_hit_samples(defect: str | None) -> None:
    frames = [passive_sample(), passive_sample(), passive_sample(hovered=True), passive_sample()]
    if defect:
        frames[2]["_subject"][defect] = {"pointerEvents": "auto", "hover": True,
                                        "sampleCount": 8, "hitCount": 1}[defect]
    qa = PassiveBrowser(frames)
    result = qa_hover._measure_hover_delta("owned", "img", qa)
    assert result is not None
    if defect:
        assert result[1]["_hover"]["status"] == "unmeasurable"
    else:
        assert result[0] is False and result[1]["_hover"]["passive"] is True
        assert result[1]["_hover"]["status"] == "measured"
        assert result[1]["_hover"]["actions"][1]["command"] == ["hover", "[data-ui-clone-hover-input]"]


@pytest.mark.parametrize("implementation", ["matched", "missing", "unmeasurable", "changed", "active"])
def test_passive_media_does_not_skip_implementation_evidence(
    monkeypatch: pytest.MonkeyPatch, implementation: str,
) -> None:
    calls = []
    def measure(session: str, *_args: Any, **_kwargs: Any) -> Any:
        calls.append(session)
        receipt: dict[str, Any] = {"status": "measured", "passive": True}
        if session == "impl":
            if implementation == "missing":
                return None
            if implementation == "unmeasurable":
                receipt.update(status="unmeasurable", reason="owner is covered")
            if implementation == "active":
                receipt["passive"] = False
        fired = session == "impl" and implementation == "changed"
        return fired, {"color": "black", "_hover": receipt}, {"color": "red" if fired else "black"}
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measure)
    result = qm._run_transition_fires("ref", "impl", {"transitions": [{"target": "img"}]}, object())
    assert calls == ["ref", "impl"]
    assert result["pass"] is (implementation == "matched")
    assert result["entries"][0]["outcome"] == ({"matched": "skip", "unmeasurable": "unmeasurable"}.get(implementation, "fail"))


def test_passive_media_styles_changed_by_owner_hover_remain_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    def measure(session: str, *_args: Any, **_kwargs: Any) -> Any:
        return True, {"color": "black", "_hover": {"status": "measured", "passive": True}}, {
            "color": "red" if session == "ref" else "blue"}
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measure)
    result = qm._run_transition_fires("ref", "impl", {"transitions": [{"target": "img"}]}, object())
    assert result["pass"] is False and result["entries"][0]["outcome"] == "fail"


@pytest.mark.parametrize("defect", [None, "active-media", "wrong-owner", "missing-owner", "media-hit"])
def test_passive_route_requires_matching_native_control(defect: str | None) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable for generated JavaScript validation")
    reference = {"index": 0, "identity": {"tag": "IMG", "owner": "IMG", "name": ""},
                 "inputIdentity": {"tag": "BUTTON", "owner": "BUTTON", "name": "Play"},
                 "passive": True, "scrollY": 900}
    fixture = r"""
      globalThis.innerWidth=1440;globalThis.innerHeight=900;globalThis.scrollY=900;
      const rect={x:100,y:100,width:600,height:400};
      const media={tagName:'IMG',parentElement:null,textContent:'',getAttribute:()=>null,
        closest:()=>null,contains:()=>false,setAttribute(){},getBoundingClientRect:()=>rect};
      const input={tagName:'BUTTON',parentElement:null,textContent:'Play',getAttribute:()=>null,
        closest(){return this},contains:()=>false,setAttribute(){},
        getBoundingClientRect:()=>({x:350,y:280,width:100,height:40})};
      globalThis.document={querySelectorAll:s=>s==='img'?[media]:[],elementFromPoint:()=>input};
      globalThis.scrollTo=()=>{};globalThis.setTimeout=callback=>callback();
      globalThis.getComputedStyle=el=>({display:'block',visibility:'visible',opacity:'1',pointerEvents:el===media?'none':'auto'});
    """
    if defect == "active-media":
        fixture = fixture.replace("el===media?'none':'auto'", "'auto'")
    elif defect == "wrong-owner":
        fixture += "input.textContent='Delete';"
    elif defect == "missing-owner":
        fixture += "input.closest=()=>null;"
    elif defect == "media-hit":
        fixture += "document.elementFromPoint=()=>media;"
    script = qa_hover._hover_prepare_js("img", reference)
    result = subprocess.run([node], input="(async()=>{" + fixture + "console.log(JSON.stringify(await "
                            + script + "));})()", capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["status"] == ("unmeasurable" if defect else "ready")
    if defect is None:
        assert receipt["passive"] is True and receipt["inputIdentity"] == reference["inputIdentity"]


@pytest.mark.parametrize(("visible_text", "status"), [("Next", "ready"), ("Back", "unmeasurable")])
def test_a_style_element_inside_a_control_is_not_part_of_its_name(visible_text: str, status: str) -> None:
    """A clone moves embedded styles into its stylesheet. Only words a visitor can read identify a control."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable for generated JavaScript validation")
    fixture = r"""
      globalThis.innerWidth=1440; globalThis.innerHeight=900; globalThis.scrollY=0;
      const text=value=>({nodeType:3,data:value,nodeValue:value,textContent:value});
      const make=(tag,kids)=>({nodeType:1,tagName:tag,childNodes:kids,parentElement:null,
        get textContent(){return kids.map(k=>k.textContent).join('');},
        closest(){return this;},getAttribute:()=>null,contains:()=>false,querySelector:()=>null,
        setAttribute(key,value){this[key]=value;},removeAttribute(){},
        getBoundingClientRect:()=>({x:20,y:20,width:20,height:20})});
      const nodes=[KIDS];
      globalThis.document={querySelectorAll:s=>s==='.go'?nodes:[],elementFromPoint:()=>nodes[0]};
      globalThis.scrollTo=()=>{}; globalThis.setTimeout=callback=>callback();
      globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1'});
    """

    def prepare(kids: str, reference: dict[str, Any] | None = None) -> dict[str, Any]:
        script = qa_hover._hover_prepare_js(".go", reference)
        result = subprocess.run([node or ""], input="(async()=>{" + fixture.replace("KIDS", kids) + "const result=await "
                                + script + ";console.log(JSON.stringify(result));})()",
                                capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        return dict(json.loads(result.stdout))

    reference = prepare("make('A',[make('STYLE',[text('.go:hover{scale:2}')]),make('SPAN',[text('Next')])])")
    assert reference["identity"]["name"] == "Next"
    assert prepare(f"make('A',[make('SPAN',[text('{visible_text}')])])", reference)["status"] == status




@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_parts_of_a_custom_cursor_are_not_hover_targets(tmp_path: Path) -> None:
    html = """<div style="position:fixed;inset:0;pointer-events:none"><i class="corner" style="position:absolute;width:9px;height:9px"></i></div>
<div style="position:fixed;inset:0;pointer-events:none;opacity:0"><p class="panel">Menu</p><a href="#">Work</a></div>
<p class="flat" style="pointer-events:none">Text</p>
<style>canvas{pointer-events:none;transition:opacity 1s} .card:hover canvas.lit{opacity:.5}</style>
<div class="card"><canvas class="rays"></canvas><canvas class="lit"></canvas></div>
<div style="visibility:hidden"><a class="shown" href="#" style="visibility:visible">Mail</a> <a class="unseen" href="#">Phone</a></div>"""
    runtime = json.dumps((Path(__file__).resolve().parents[1] / "scripts/extract/motion-runtime.mjs").as_uri())
    script = f"import {{loadMotionRuntime}} from {runtime};" + """
import {readFileSync} from 'node:fs';
const {html, scripts} = JSON.parse(readFileSync(0, 'utf8'));
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
const page = await browser.newPage(); await page.setContent(html);
const found = []; for (const js of scripts) found.push((await page.evaluate(js)).status);
process.stdout.write(JSON.stringify(found)); await browser.close();"""
    (tmp_path / "probe.mjs").write_text(script, encoding="utf-8")
    plan = {"html": html, "scripts": [qa_hover._hover_prepare_js(name) for name in (".corner", ".panel", ".flat", ".rays", ".lit", ".shown", ".unseen")]}
    done = subprocess.run(["node", str(tmp_path / "probe.mjs")], input=json.dumps(plan), capture_output=True, text=True, timeout=60, check=True)
    assert json.loads(done.stdout) == ["not-applicable", "unmeasurable", "unmeasurable", "not-applicable", "unmeasurable", "ready", "unmeasurable"]


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("node") is None, reason="needs Chromium")
def test_hover_reaches_clipped_strip_and_replays_only_the_verified_point(tmp_path: Path) -> None:
    runtime = (Path(__file__).resolve().parents[1] / "scripts/extract/motion-runtime.mjs").as_uri()
    program = f"import {{loadMotionRuntime}} from {json.dumps(runtime)};" + """
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const {prepare, replay} = JSON.parse(readFileSync(0, 'utf8'));
const browser = await loadMotionRuntime().chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
try {
  const page = await browser.newPage({viewport:{width:400,height:300}});
  await page.setContent(`<style>
    div{position:fixed;left:50px;top:80px;width:12px;height:40px;overflow:hidden}
    button{display:block;width:100px;height:40px;background:black;border:0}
    button:hover{background:red}
  </style><div><button>open</button></div>`);
  const ref=await page.evaluate(prepare);
  assert.equal(ref.status,'ready');
  const apply = () => page.evaluate(replay.replace('REFERENCE', JSON.stringify(ref)));
  const impl=await apply();
  assert.deepEqual(impl.anchor,ref.anchor);
  const [u,v]=impl.anchor;
  const target=page.locator('button');
  const color=()=>target.evaluate(el=>getComputedStyle(el).backgroundColor);
  const initial=await color();
  await page.mouse.move(Math.floor(50+100*u),Math.floor(80+40*v));
  assert.notEqual(await color(),initial);
  await page.mouse.move(0,0);
  assert.equal(await color(),initial);
  assert.equal(await page.locator('div').evaluate(el=>el.scrollLeft),0);
  // Cover just the reference point. Another reachable point must not substitute for it.
  await page.addStyleTag({content:'div{width:100px} div::after{content:"";position:absolute;inset:0 88px 0 0;background:blue}'});
  assert.equal((await apply()).status,'unmeasurable');
  const ordinary=await page.evaluate(prepare);
  assert.deepEqual(ordinary.anchor,[.5,.5]);
  await page.addStyleTag({content:'div{overflow:visible;left:-88px}'});
  const edge=await page.evaluate(prepare);
  assert.equal(edge.status,'ready');
  assert.ok(edge.anchor[0]>.88);
} finally { await browser.close(); }
"""
    script = tmp_path / "hover.mjs"
    script.write_text(program, encoding="utf-8")
    prepare = qa_hover._hover_prepare_js("button")
    replay = qa_hover._hover_prepare_js("button", {"placeholder": True}).replace('{"placeholder": true}', 'REFERENCE')
    result = subprocess.run(["node", str(script)], input=json.dumps({"prepare": prepare, "replay": replay}),
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
