"""Use the shipped pre-navigation probe against real delayed DOM insertion."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def browser_path() -> str | None:
    candidates = (
        os.environ.get("UI_CLONE_CHROMIUM_PATH"),
        os.environ.get("AGENT_BROWSER_EXECUTABLE_PATH"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )
    return next((path for path in candidates if path and Path(path).is_file()), None)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_delayed_sibling_insertion_is_observed_before_geometry_change(tmp_path: Path) -> None:
    executable = browser_path()
    if executable is None or not (ROOT / "node_modules/playwright-core").exists():
        pytest.skip("installed Chromium and playwright-core are required")
    source = ROOT / "skills/ui-reverse-engineering/scripts/probes/load-lifecycle.js"
    runner = r"""
const fs=require('fs'),{chromium}=require(process.argv[1]);
(async()=>{const browser=await chromium.launch({executablePath:process.argv[2]});try{
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.addInitScript(fs.readFileSync(process.argv[3],'utf8'));
 const markup=`<!doctype html><style>body{margin:0}main{height:2000px}article{height:90px}svg{display:block;height:180px;width:320px}</style>
 <main><section id="content"></section></main><script>
 setTimeout(()=>{const n=document.createElement('article');n.id='cards';n.textContent='Loaded cards';document.querySelector('#content').append(n)},150);
 setTimeout(()=>{const n=document.createElementNS('http://www.w3.org/2000/svg','svg');n.id='atlas';document.querySelector('#content').prepend(n)},500);
 setTimeout(()=>{document.querySelector('#atlas').remove()},850);
 setTimeout(()=>scrollTo(0,200),1100);
 </script>`;
 await page.goto('data:text/html,'+encodeURIComponent(markup));
 await page.waitForTimeout(1450);
 const first=await page.evaluate(()=>window.__uiCloneLoadLifecycle.stop());
 await page.waitForTimeout(180);
 const second=await page.evaluate(()=>window.__uiCloneLoadLifecycle.stop());
 console.log(JSON.stringify({first,second,errors}));
}finally{await browser.close()}})().catch(error=>{console.error(error);process.exitCode=1});
"""
    result = subprocess.run(["node", "-e", runner, str(ROOT / "node_modules/playwright-core"),
                             executable, str(source)], capture_output=True, text=True,
                            check=True, timeout=20)
    data = json.loads(result.stdout)
    (tmp_path / "capture.json").write_text(json.dumps(data, indent=2))
    assert data["errors"] == []
    assert data["first"] == data["second"]
    evidence = data["first"]["lifecycleTimeline"]
    assert evidence["diagnosticOnly"] and not evidence["acceptanceEligible"]
    nodes = {row["selector"]: row for row in evidence["nodes"]}
    cards, atlas = nodes["#cards"], nodes["#atlas"]
    assert cards["firstObservedSequence"] < atlas["firstObservedSequence"]
    assert cards["firstObservedMs"] < atlas["firstObservedMs"]
    moves = [row for row in evidence["geometryChanges"] if row["nodeIndex"] == cards["nodeIndex"]]
    assert [row["after"]["y"] - row["before"]["y"] for row in moves] == [180, -180]
    for row in moves:
        assert row["previousSampleSequence"] < row["sequence"]
        if row["timingResolved"]:
            assert row["previousSampleMs"] < row["observedMs"]
        else:
            assert row["previousSampleMs"] == row["observedMs"]
    assert moves[0]["sequence"] < moves[1]["sequence"]
    assert moves[0]["observedMs"] < moves[1]["observedMs"]
    assert atlas["removedMs"] >= 800
    assert evidence["coordinateSpace"] == "document"
    assert evidence["truncated"] == []
    assert evidence["layoutShiftStatus"] in {"captured", "unsupported"}
    if evidence["layoutShiftStatus"] == "captured":
        assert any(row["sources"] for row in evidence["layoutShifts"])
