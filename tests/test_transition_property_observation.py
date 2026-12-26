"""Observe declared transition endpoints beyond the fixed color/transform fields."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa_hover
from ui_clone.fast import qa_motion as qm


def observation(prop: str, value: str) -> dict[str, Any]:
    return {"_transitionValues": {prop: value}}


@pytest.mark.parametrize("prop,first,last", [
    ("height", "48px", "32px"),
    ("font-size", "16px", "20px"),
    ("fill", "rgb(0, 0, 0)", "rgb(255, 0, 0)"),
    ("--progress", "0", "1"),
])
@pytest.mark.parametrize("implementation", ["matching", "wrong-endpoint", "missing", "unchanged"])
def test_declared_endpoints_cannot_skip_or_ignore_a_different_response(
    monkeypatch: pytest.MonkeyPatch, prop: str, first: str, last: str, implementation: str,
) -> None:
    def measure(session: str, *_args: Any, **_kwargs: Any) -> Any:
        before = observation(prop, first)
        after = observation(prop, last)
        if session == "impl":
            if implementation == "wrong-endpoint":
                after = observation(prop, "different")
            elif implementation == "missing":
                before, after = {}, {"color": "red"}
            elif implementation == "unchanged":
                after = dict(before)
        return qa_hover.hover_style_changed(before, after), before, after

    monkeypatch.setattr(qa_hover, "_measure_hover_delta", measure)
    result = qm._run_transition_fires("ref", "impl", {"transitions": [{"target": ".subject"}]}, object())
    assert result["pass"] is (implementation == "matching")
    assert result["entries"][0]["outcome"] == ("pass" if implementation == "matching" else "fail")
    assert result["coverage"]["endpointComparisons"] == 1


def test_declared_opacity_and_transform_preserve_existing_tolerances() -> None:
    assert not qa_hover.hover_style_changed(observation("opacity", "0.5"), observation("opacity", "0.51"))
    assert not qa_hover.hover_style_changed(
        observation("transform", "none"), observation("transform", "matrix(1,0,0,1,0,0)"),
    )
    assert qa_hover.hover_style_changed(observation("opacity", "0.5"), observation("opacity", "0.8"))


def test_declared_properties_do_not_expand_an_explicit_comparison() -> None:
    assert not qa_hover.hover_style_changed(observation("height", "10px"), observation("height", "20px"), ())


def test_a_declaration_alone_cannot_prove_a_transition(monkeypatch: pytest.MonkeyPatch) -> None:
    before = observation("--progress", "0")
    after: dict[str, Any] = {}
    assert not qa_hover.hover_style_changed(before, after)
    monkeypatch.setattr(qa_hover, "_measure_hover_delta", lambda *_a, **_kw: (False, before, after))
    entry: dict[str, Any] = {"selector": ".card"}
    qa_hover._observe_transition(entry, "ref", "impl", object())
    assert entry["outcome"] == "unmeasurable"


def test_settled_hover_and_reset_observe_declared_layout_and_svg_properties() -> None:
    root = Path(__file__).resolve().parents[1]
    executable = next((p for p in [os.environ.get("UI_CLONE_CHROMIUM_PATH"),
                                  os.environ.get("AGENT_BROWSER_EXECUTABLE_PATH"),
                                  shutil.which("chromium"), shutil.which("google-chrome"),
                                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
                       if p and Path(p).is_file()), None)
    node = shutil.which("node")
    if not node or not executable or not (root / "node_modules/playwright-core").is_dir():
        pytest.skip("installed Chromium, Node and playwright-core are required")
    program = r"""
const fs=require('node:fs'),{chromium}=require(process.argv[1]);
const input=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{const browser=await chromium.launch({executablePath:process.argv[2]});try{
 const page=await browser.newPage({viewport:{width:600,height:400}}),out={};
 await page.setContent(`<style>
 body{margin:0}.subject{display:block;width:160px;height:80px;font-size:16px;line-height:20px;
 transition:height 20ms linear,font-size 20ms linear,line-height 20ms linear}
 .subject:hover{height:120px;font-size:24px;line-height:30px}
 rect{fill:rgb(0,0,0);transition:fill 20ms linear}rect:hover{fill:rgb(255,0,0)}
 .any{width:160px;height:48px;transition:all 20ms linear}.any:hover{height:64px}
 </style><div class="subject">Card</div><svg width="160" height="80"><rect width="160" height="80"/></svg>
 <div class="any">Any</div>`);
 // The product reads again while a transition or an undrawn frame is pending.
 const read=async script=>{for(let i=0;i<13;i++){const v=JSON.parse(await page.evaluate(script));
  if(!v._probe.transitioning)return v;await page.waitForTimeout(120);}throw Error('did not settle');};
 for(const [name,scripts] of Object.entries(input)){
  const subject=page.locator(name),box=await subject.boundingBox();
  await page.mouse.move(580,380);await page.waitForTimeout(80);
  const before=await read(scripts[0]);
  await page.mouse.move(box.x+30,box.y+30);await page.waitForTimeout(80);
  const after=await read(scripts[1]);
  await page.mouse.move(580,380);await page.waitForTimeout(80);
  const reset=await read(scripts[2]);
  out[name]={before,after,reset};
 }
 console.log(JSON.stringify(out));
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
"""
    scripts = {selector: [qa_hover._hover_style_js(selector, timing_phase=phase)
                          for phase in ("enter", "exit", "done")]
               for selector in (".subject", "rect", ".any")}
    run = subprocess.run([node, "-e", program, str(root / "node_modules/playwright-core"), executable],
                         input=json.dumps(scripts), capture_output=True, text=True, timeout=20, check=True)
    results = json.loads(run.stdout)
    for selector, row in results.items():
        assert qa_hover.hover_style_changed(row["before"], row["after"]), selector
        assert not qa_hover.hover_style_changed(row["before"], row["reset"]), selector
        assert row["after"]["_timing"]["enter"], selector
        assert row["reset"]["_timing"]["exit"], selector
    assert results[".subject"]["after"]["_transitionValues"] == {
        "height": "120px", "font-size": "24px", "line-height": "30px",
    }
    assert results["rect"]["after"]["_transitionValues"]["fill"] == "rgb(255, 0, 0)"
