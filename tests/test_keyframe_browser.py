"""Check real CSSOM animation declarations through the shipped keyframe checker."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from ui_clone.fast import qa_motion as qm

ROOT = Path(__file__).resolve().parents[1]
CSS = """
.card { width:160px; height:100px; }
@media (min-width:700px) {
  @keyframes slide { from { transform:translateX(0px); } to { transform:translateX(100px); } }
  @keyframes pulse { from { opacity:.2; } to { opacity:1; } }
  .card { animation-name:slide,pulse; animation-duration:.8s;
    animation-delay:120ms,240ms;
    animation-timing-function:cubic-bezier(.16,1,.3,1),linear;
    animation-fill-mode:both; }
}
@keyframes unused { from { color:red; } to { color:blue; } }
"""
VARIANTS = {
    "hidden-before": CSS,
    "hidden-after": CSS,
    "scroll-start": CSS + ".card { animation-timeline:scroll();animation-range:10% 90%; }",
    "scroll-longhand": CSS
    + ".card { animation-timeline:scroll();animation-range-start:10%;animation-range-end:90%; }",
    "scroll-narrow": CSS + ".card { animation-timeline:scroll();animation-range:60% 80%; }",
    "different-target": CSS.replace(".card { animation-name", ".other { animation-name"),
    "generated": CSS.replace("slide", "slide_5740"),
    "generated-changed": CSS.replace("slide", "slide_5740").replace(
        "translateX(100px)", "translateX(200px)"
    ),
    "media-fallback": CSS
    + "@media(max-width:300px){@keyframes slide{to{transform:translateX(10px)}}}",
    "supports": CSS + "@supports(display:grid){@keyframes slide{to{transform:translateX(10px)}}}",
    "pseudo": CSS + '.card::before { content:"!"; animation:pulse 1s; }',
    "quoted": CSS.replace("slide", '"slide,hero"'),
    "placeholder": CSS.replace("slide,pulse", "slide,none,pulse")
    .replace("120ms,240ms", "120ms,800ms,240ms")
    .replace(",linear;", ",ease,linear;"),
    "linear-bezier": CSS.replace(",linear;", ",cubic-bezier(0,0,1,1);"),
    "reference": CSS,
    "equivalent": CSS.replace("animation-duration:.8s", "animation-duration:800ms,0.8s")
    .replace("animation-delay:120ms,240ms", "animation-delay:.12s,.24s")
    .replace("color:blue", "color:green"),
    "delay": CSS.replace("animation-delay:120ms,240ms", "animation-delay:120ms,480ms"),
    "disconnected": CSS.replace("animation-name:slide,pulse", "animation-name:none"),
    "axis": CSS.replace("translateX", "translateY"),
    "easing": CSS.replace("cubic-bezier(.16,1,.3,1)", "cubic-bezier(.4,0,.2,1)"),
    "duration": CSS.replace("animation-duration:.8s", "animation-duration:.8s,1.4s"),
}


def _browser_path() -> str | None:
    candidates = (
        os.environ.get("UI_CLONE_CHROMIUM_PATH"),
        os.environ.get("AGENT_BROWSER_EXECUTABLE_PATH"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )
    return next((path for path in candidates if path and Path(path).is_file()), None)


@pytest.fixture(scope="module")
def cssom_payloads() -> dict[str, Any]:
    executable = _browser_path()
    if (
        shutil.which("node") is None
        or executable is None
        or not (ROOT / "node_modules/playwright-core").exists()
    ):
        pytest.skip("installed Chromium, node and playwright-core are required")
    runner = r"""
const fs=require('node:fs'),{chromium}=require(process.argv[1]);
const data=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{const browser=await chromium.launch({executablePath:process.argv[2]});try{
 const page=await browser.newPage({viewport:{width:1440,height:900}}),payloads={};
 for(const [name,css] of Object.entries(data.variants)){
  const target='<div id="hero" class="card">Scene label</div><p class="other">Aside</p>';
  await page.setContent('<!doctype html><style>'+css+'</style>'+
    (name==='equivalent'?'<section>'+target+'</section>':target));
  if(name.startsWith('hidden-')){
   await page.evaluate(before=>(() => {
    const override=document.createElement('style');
    override.textContent='@keyframes pulse{from{opacity:1}to{opacity:0}}';
    if(before)document.head.prepend(override);else document.head.append(override);
    Object.defineProperty(override.sheet,'cssRules',{get(){throw new DOMException('Inaccessible','SecurityError')}});
   })(),name==='hidden-before');
  }
  payloads[name]=await page.evaluate(data.extract);
 }
 console.log(JSON.stringify(payloads));
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(
        ["node", "-e", runner, str(ROOT / "node_modules/playwright-core"), executable],
        input=json.dumps({"variants": VARIANTS, "extract": qm._KEYFRAMES_EXTRACT_JS}),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return dict(json.loads(result.stdout))


@pytest.mark.parametrize(
    "candidate,expected",
    [
        ("different-target", False),
        ("generated", True),
        ("generated-changed", False),
        ("media-fallback", True),
        ("supports", False),
        ("pseudo", False),
        ("quoted", True),
        ("placeholder", True),
        ("linear-bezier", True),
        ("reference", True),
        ("equivalent", True),
        ("delay", False),
        ("disconnected", False),
        ("axis", False),
        ("easing", False),
        ("duration", False),
    ],
)
def test_live_cssom_keyframes_and_runtime_binding(
    cssom_payloads: dict[str, Any],
    candidate: str,
    expected: bool,
) -> None:
    qa = MagicMock()
    qa._eval_text.side_effect = [cssom_payloads["reference"], cssom_payloads[candidate]]
    qa._unwrap_eval_json.side_effect = (
        lambda value: json.loads(value) if isinstance(value, str) else value
    )
    result = qm._run_keyframes_diff("reference", "implementation", qa)
    assert result["pass"] is expected


def test_scroll_range_is_compared_independently_of_rule_content(
    cssom_payloads: dict[str, Any],
) -> None:
    from ui_clone.fast.keyframes import compare_captures

    original = json.loads(cssom_payloads["scroll-start"])
    assert compare_captures(original, json.loads(cssom_payloads["scroll-longhand"]))["pass"]
    changed = compare_captures(original, json.loads(cssom_payloads["scroll-narrow"]))
    assert not changed["pass"]
    assert {row["prop"] for row in changed["bindingDiffs"]} == {"rangeStart", "rangeEnd"}


def test_unreadable_sheet_after_definition_cannot_be_assumed_harmless(
    cssom_payloads: dict[str, Any],
) -> None:
    from ui_clone.fast.keyframes import compare_captures

    ref = json.loads(cssom_payloads["reference"])
    before, after = (json.loads(cssom_payloads[key]) for key in ("hidden-before", "hidden-after"))
    assert compare_captures(ref, before)["pass"]
    for left, right in ((ref, after), (after, ref)):
        check = compare_captures(left, right)
        assert not check["pass"] and check["status"] == "unmeasurable"
        assert "pulse" in check["possibleOverrides"]


def test_rendered_seekable_step_boundaries() -> None:
    executable = _browser_path()
    if not (executable and shutil.which("node") and (ROOT / "node_modules/playwright-core").exists()):
        pytest.skip("installed Chromium, node and playwright-core are required")
    result = subprocess.run(
        ["node", "--test", "tests/curve-seek.browser.mjs"],
        cwd=ROOT,
        env={**os.environ, "UI_CLONE_CHROMIUM_PATH": executable},
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(("allowed", "css", "found"), [
    (True, "@keyframes pulse{from{opacity:0}to{opacity:1}}", True),
    (True, "@import 'more.css';@keyframes pulse{from{opacity:0}to{opacity:1}}", False),
    (False, "@keyframes pulse{from{opacity:0}to{opacity:1}}", False),
], ids=["allowed", "imports", "refused"])
def test_a_stylesheet_from_another_origin_is_read_when_its_server_allows_it(allowed: bool, css: str, found: bool) -> None:
    executable = _browser_path()
    if not (executable and shutil.which("node") and (ROOT / "node_modules/playwright-core").exists()):
        pytest.skip("installed Chromium, node and playwright-core are required")
    runner = r"""
const fs=require('node:fs'),{chromium}=require(process.argv[1]);
const {allowed,css,extract}=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{const browser=await chromium.launch({executablePath:process.argv[2]});try{
 const page=await browser.newPage();
 await page.route('**/*',route=>route.request().url().startsWith('https://cdn.test/')
  ? route.fulfill({contentType:'text/css',body:css,headers:{'access-control-allow-origin':allowed?'*':'https://other.test'}})
  : route.fulfill({contentType:'text/html',body:'<link rel=stylesheet href="https://cdn.test/a.css"><p style="animation:pulse 1s">x</p>'}));
 await page.goto('https://site.test/');
 console.log(await page.evaluate(extract));
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
"""
    done = subprocess.run(["node", "-e", runner, str(ROOT / "node_modules/playwright-core"), executable],
                          input=json.dumps({"allowed": allowed, "css": css, "extract": qm._KEYFRAMES_EXTRACT_JS}),
                          capture_output=True, text=True, check=True, timeout=30)
    data = json.loads(done.stdout)
    assert (list(data["keyframes"]), data["unreadableSheets"]) == ((["pulse"], 0) if found else ([], 1))
