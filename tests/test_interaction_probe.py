"""Browser fixture checks trusted input, internal scroll, return replay and navigation guard."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ui_clone.fast import hover_routes
from ui_clone.fast.clone_cycle import interaction_responses, response_differences

ROOT = Path(__file__).resolve().parents[1]
DRIVER = r"""
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import http from 'node:http';
const require=createRequire(process.env.ROOT+'/package.json');
const {chromium}=require('playwright-core');
const {probeInteractions}=await import(pathToFileURL(process.env.ROOT+'/scripts/extract/interaction-probe.mjs'));
const html=`<!doctype html><style>
body{margin:0}#owner{width:360px;height:240px;overflow:auto}#content{height:1800px;padding:24px}
#target{width:200px;height:100px;background:rgb(0,0,0);transition:background-color .04s}
#target:hover{background:rgb(255,0,0)}
</style><div id="owner"><div id="content"><button id="target">Probe target</button></div></div>
<script>
window.clicks=0;window.forms=0;
document.addEventListener('click',()=>window.clicks++);
document.addEventListener('submit',()=>window.forms++);
if(location.search==='?hidden')target.style.display='none';
if(location.search==='?covered'){
 const panel=document.body.appendChild(document.createElement('div'));
 panel.style.cssText='position:fixed;inset:0;z-index:2';
}
if(location.search.startsWith('?return-') && performance.getEntriesByType('navigation')[0].type==='reload'){
 target.style.opacity='0';
 if(location.search==='?return-delayed')setTimeout(()=>target.style.opacity='1',250);
}
if(location.search==='?redirect')target.addEventListener('pointerenter',()=>location.href='http://127.0.0.1:64999/blocked');
</script>`;
let reloadVisits=0,localRedirect=0,followed=0;
const server=http.createServer((req,res)=>{
 if(req.url==='/?reloadredirect' && ++reloadVisits>1){res.writeHead(302,{location:'http://127.0.0.1:64999/blocked'});res.end();return}
 if(req.url==='/?local' && ++localRedirect>1){res.writeHead(302,{location:'/sink'});res.end();return}
 if(req.url==='/sink')followed++;
 if(req.url==='/bad.css'){res.writeHead(404);res.end();return}
 if(req.url==='/bad.js'){res.writeHead(503);res.end();return}
 res.setHeader('content-type','text/html');
 res.end(req.url==='/?assets'?html+'<link rel="stylesheet" href="bad.css"><script src="bad.js"></script>':html);
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const url='http://127.0.0.1:'+server.address().port;
const browser=await chromium.launch({executablePath:process.env.BROWSER});
const result={};
try{
 for(const name of ['reference','clone','blocked','reload-blocked','missing','hidden','optional','return-delayed','return-stuck','covered','local','assets']){
  const page=await browser.newPage({viewport:{width:640,height:480}});
  try{
   let callerRouteHits=0;
   await page.route('**/*',async route=>{callerRouteHits++;await route.fallback()});
   const suffix=name==='blocked'?'/?redirect':name==='reload-blocked'?'/?reloadredirect':name==='hidden'?'/?hidden':'/';
   await page.goto(url+(name.startsWith('return-')||['covered','local','assets'].includes(name)?'/?'+name:suffix),{waitUntil:'domcontentloaded'});
   const documents=[];
   page.on('response',r=>{if(r.request().isNavigationRequest())documents.push(r.serverAddr())});
   result[name]=await probeInteractions(page,{selector:name==='missing'?'#absent':name==='optional'?undefined:'#target',reload:!['blocked','missing','hidden','optional'].includes(name),returnReadyMs:name==='return-stuck'?100:1500});
   if(['reference','clone'].includes(name))await page.evaluate(()=>(()=>fetch('/probe-sentinel'))());
   result[name].nativeDocuments=(await Promise.all(documents)).filter(a=>a?.ipAddress==='127.0.0.1').length;
   result[name].followed=followed;
   result[name].callerRouteHits=callerRouteHits;
   result[name].sideEffects=await page.evaluate(()=>(()=>({clicks:window.clicks,forms:window.forms,probeKeys:Object.keys(window).filter(k=>k.startsWith('__interaction_probe_'))}))());
  }finally{await page.close()}
 }
}finally{await browser.close();await new Promise(resolve=>server.close(resolve))}
process.stdout.write(JSON.stringify(result));
"""


@pytest.fixture(scope="module")
def recordings() -> dict[str, Any]:
    executable = os.environ.get("UI_CLONE_CHROMIUM_PATH") or os.environ.get(
        "AGENT_BROWSER_EXECUTABLE_PATH"
    )
    if not executable or not Path(executable).is_file() or not shutil.which("node"):
        pytest.skip("A local Chromium executable and Node are required")
    process = subprocess.run(
        ["node", "--input-type=module", "-e", DRIVER], cwd=ROOT,
        capture_output=True, text=True, timeout=45,
        env={**os.environ, "ROOT": str(ROOT), "BROWSER": executable},
    )
    assert process.returncode == 0, process.stderr[-2500:]
    data = json.loads(process.stdout)
    assert isinstance(data, dict)
    return data


def test_replays_identical_actions_after_same_tab_return(recordings: dict[str, Any]) -> None:
    expected = ["hover-in", "hover-leave", "wheel-short", "wheel-fast", "pause", "wheel-reverse"]
    arms = [recordings[name] for name in ("reference", "clone")]
    for arm in arms:
        assert arm["status"] == "observed", arm["issues"]
        assert arm["diagnosticOnly"] and not arm["acceptanceEligible"]
        assert [cycle["name"] for cycle in arm["cycles"]] == ["initial", "return"]
        for cycle in arm["cycles"]:
            assert [step["name"] for step in cycle["steps"]] == expected
        assert arm["interactionDurationMs"] < 5000
        assert arm["callerRouteHits"] >= 2
        assert arm["sideEffects"] == {"clicks": 0, "forms": 0, "probeKeys": []}
    def actions(arm: dict[str, Any]) -> list[list[dict[str, Any]]]:
        return [[step["action"] for step in cycle["steps"]] for cycle in arm["cycles"]]
    assert actions(arms[0]) == actions(arms[1])


def test_real_hover_delivery_scroll_owner_and_reversal(recordings: dict[str, Any]) -> None:
    for cycle in recordings["reference"]["cycles"]:
        steps = {step["name"]: step for step in cycle["steps"]}
        enter, leave = steps["hover-in"], steps["hover-leave"]
        assert enter["after"]["target"]["hover"]
        assert not leave["after"]["target"]["hover"]
        assert enter["after"]["target"]["backgroundColor"] == "rgb(255, 0, 0)"
        assert leave["after"]["target"]["backgroundColor"] == "rgb(0, 0, 0)"
        assert any(
            e["trusted"] and e["onTarget"] and e["type"] == "pointerover"
            for e in enter["eventDelivery"]
        )
        wheel = steps["wheel-short"]
        assert any(e["trusted"] and e["deltaY"] > 0 for e in wheel["eventDelivery"])
        assert any("#owner" in owner for owner in wheel["scrollOwnersChanged"])
        reverse = steps["wheel-reverse"]
        before = next(o["y"] for o in reverse["before"]["scrollOwners"] if "#owner" in o["owner"])
        after = next(o["y"] for o in reverse["after"]["scrollOwners"] if "#owner" in o["owner"])
        assert after < before
        assert len(reverse["samples"]) == 2
        assert "videos" in reverse["after"] and "gpuHints" in reverse["after"]


def test_redirect_aborts_without_leaking_observers(recordings: dict[str, Any]) -> None:
    blocked = recordings["blocked"]
    assert blocked["status"] == "incomplete"
    assert blocked["navigation"]["blocked"] == ["http://127.0.0.1:64999/blocked"]
    assert blocked["sideEffects"]["probeKeys"] == []


def test_covered_target_does_not_pass_or_discard_later_inputs(recordings: dict[str, Any]) -> None:
    covered = recordings["covered"]
    assert covered["status"] == "incomplete"
    assert len(covered["cycles"]) == 2
    for cycle in covered["cycles"]:
        assert cycle["readiness"]["first"] == "visible"
        enter = cycle["steps"][0]
        assert enter["issues"] == ["No confirmed pointer entry on the intended target"]
        assert not enter["after"]["target"]["hover"]
        assert cycle["steps"][-1]["name"] == "wheel-reverse"


def test_missing_selector_is_incomplete_and_optional_selector_works(recordings: dict[str, Any]) -> None:
    assert recordings["missing"]["status"] == "incomplete"
    assert "Selector not found" in recordings["missing"]["issues"][0]
    assert recordings["missing"]["sideEffects"]["probeKeys"] == []
    assert recordings["optional"]["status"] == "observed"


def test_hidden_target_and_reload_redirect_are_not_reported_as_observed(
    recordings: dict[str, Any],
) -> None:
    hidden = recordings["hidden"]
    assert hidden["status"] == "incomplete"
    assert "not visible" in hidden["issues"][0]
    blocked = recordings["reload-blocked"]
    assert blocked["status"] == "incomplete"
    assert blocked["navigation"]["blocked"] == ["http://127.0.0.1:64999/blocked"]
    assert [cycle["name"] for cycle in blocked["cycles"]] == ["initial"]


def test_return_preserves_late_target_and_never_substitutes_a_hidden_one(
    recordings: dict[str, Any],
) -> None:
    delayed = recordings["return-delayed"]
    assert delayed["status"] == "observed"
    second = delayed["cycles"][1]
    assert second["navigation"]["type"] == "reload"
    assert second["navigation"]["timeOrigin"] != delayed["cycles"][0]["navigation"]["timeOrigin"]
    assert second["navigation"]["dcl"] <= second["readiness"]["firstAt"]
    assert second["readiness"]["firstAt"] < second["readiness"]["lastAt"]
    assert second["readiness"]["lastAt"] <= second["steps"][0]["before"]["at"]
    assert second["readiness"]["first"] == "hidden"
    assert second["readiness"]["last"] == "visible"
    assert 0 < second["readiness"]["elapsedMs"] <= 1500
    assert second["readiness"]["samples"] > 1
    assert len(second["steps"]) == 6
    stuck = recordings["return-stuck"]
    assert stuck["status"] == "incomplete"
    assert stuck["cycles"][1]["readiness"]["last"] == "hidden"
    assert stuck["cycles"][1]["steps"] == []
    assert not stuck["sideEffects"]["probeKeys"]


def test_reload_keeps_native_document_and_checks_local_resources(recordings: dict[str, Any]) -> None:
    # A synthesized HTML response loses its connection address and can cause
    # Chromium to reject requests for styles and scripts on a private preview.
    for role in ("reference", "clone"):
        assert recordings[role]["nativeDocuments"] == 1
        assert recordings[role]["navigation"]["failedResources"] == []
    missing = recordings["assets"]
    assert missing["status"] == "incomplete"
    failures = missing["navigation"]["failedResources"]
    assert {"type": "stylesheet", "reason": "HTTP 404"} in failures
    assert {"type": "script", "reason": "HTTP 503"} in failures
    assert len(missing["cycles"]) == 2
    observations = interaction_responses(missing)
    assert len(observations) == 12
    issues = response_differences(observations, observations, observations)
    assert set(issues) == {
        f"unresolved-reload:{name}" for name in observations if name.startswith("return-")
    }


def test_native_reload_does_not_follow_same_origin_redirect(recordings: dict[str, Any]) -> None:
    local = recordings["local"]
    assert local["status"] == "incomplete"
    assert local["followed"] == 0
    assert any("redirect not followed" in reason for reason in local["issues"])


def test_hover_preparation_checks_native_form_ownership() -> None:
    executable = os.environ.get("UI_CLONE_CHROMIUM_PATH") or os.environ.get(
        "AGENT_BROWSER_EXECUTABLE_PATH"
    )
    if not executable or not Path(executable).is_file() or not shutil.which("node"):
        pytest.skip("A local Chromium executable and Node are required")

    def observe(_session: str, script: str) -> str:
        driver = r"""
        import {chromium} from 'playwright-core';
        const browser=await chromium.launch({executablePath:process.env.BROWSER});
        try {
          const page=await browser.newPage();
          const points={};
          const cases={
            plain:'<button>Close</button>', explicit:'<button type="button">Close</button>',
            owned:'<form><button>Close</button></form>',
            remote:'<form id="f"></form><button form="f">Close</button>',
            dangling:'<button form="missing">Close</button>',
            action:'<button formaction="/save">Close</button>',
            method:'<button formmethod="post">Close</button>',
            submit:'<button type="submit">Close</button>', hidden:'<button hidden>Close</button>',
            disabled:'<button disabled>Close</button>', wrong:'<button>Save</button>'
          };
          for(const [name,markup] of Object.entries(cases)){
            await page.setContent('<aside>Preferences</aside>'+markup);
            points[name]=!!JSON.parse(await page.evaluate(process.env.OBSERVE)).point;
          }
          process.stdout.write(JSON.stringify(points));
        } finally { await browser.close() }
        """
        return subprocess.run(
            ["node", "--input-type=module", "-e", driver], cwd=ROOT, check=True,
            env={**os.environ, "OBSERVE": script, "BROWSER": str(executable)},
            text=True, capture_output=True, timeout=20,
        ).stdout

    cases = hover_routes._observe(
        SimpleNamespace(_eval_text=observe, _unwrap_eval_json=json.loads), "test", "about:blank",
        dict(action="close", selector="button", panel="aside", name="Close"),
    )
    assert {name for name, eligible in cases.items() if eligible} == {"plain", "explicit"}


def test_recon_keeps_observer_trigger_distinct_from_revealed_artwork() -> None:
    executable = os.environ.get("UI_CLONE_CHROMIUM_PATH") or os.environ.get(
        "AGENT_BROWSER_EXECUTABLE_PATH"
    )
    if not executable or not Path(executable).is_file() or not shutil.which("node"):
        pytest.skip("A local Chromium executable and Node are required")

    driver = r"""
    import {chromium} from 'playwright-core';
    import {readFileSync} from 'node:fs';
    import assert from 'node:assert/strict';
    const browser=await chromium.launch({executablePath:process.env.BROWSER});
    try {
      const page=await browser.newPage({viewport:{width:500,height:360}});
      const probe=readFileSync('skills/ui-reverse-engineering/scripts/probes/motion-probe.js','utf8');
      await page.addInitScript({content:probe+'\n;(() => { instrumentMotion(); })();'});
      const fixture=`<!doctype html>
        <style>#root{overflow:auto;height:200px;width:250px}
          .label{height:35px}#art{opacity:0;transition:opacity 120ms}#art.in{opacity:1}</style>
        <div id="root"><div class="label">First</div><div style="height:247px"></div>
          <div class="label">Second</div></div><div id="art">Other element</div>
        <script>
          const root=document.getElementById('root'), art=document.getElementById('art');
          const labels=document.querySelectorAll('.label');
          const io=new IntersectionObserver(function(entries,self) {
            if(this!==io||self!==io) throw Error('Observer receiver changed');
            if(entries.some(e=>e.target===labels[1]&&e.isIntersecting)){
              art.classList.add('in');
              queueMicrotask(()=>art.setAttribute('aria-selected','true'));
            }
          }, {root,rootMargin:'0px 0px -8px',threshold:[0,.25]});
          for(const label of labels)io.observe(label);
        </script>`;
      await page.goto('data:text/html,'+encodeURIComponent(fixture));
      // Keep Playwright's own polling observers out of the page's observer count.
      await page.evaluate(()=>(async()=>{
        const trace=window.__uiCloneMotionTrace;
        const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
        while(!trace.intersectionTrace.deliveryCount) await frame();
        document.getElementById('root').scrollTop=999;
        while(!document.getElementById('art').hasAttribute('aria-selected')
          || !trace.starts.events.length) await frame();
      })());
      const report=await page.evaluate('(() => {\n'+probe+'\nreturn motionProbe(); })()');
      const [io]=report.intersectionObservers;
      assert.deepEqual(io.options.threshold,[0,.25]);
      assert.equal(io.options.rootMargin,'0px 0px -8px 0px');
      assert.equal(io.targets[0],io.targets[1]);
      const [a,b]=io.targetRecords;
      assert.notEqual(a.id,b.id);
      const batch=io.deliveries.find(d=>d.entries.some(e=>e.id===b.id&&e.isIntersecting));
      const entry=batch.entries.find(e=>e.id===b.id);
      assert.ok(entry.ratio>0 && entry.rootBounds.height===192 && entry.box.height===35);
      assert.ok(entry.timeMs<=batch.deliveredMs && batch.deliveredMs<=batch.endedMs);
      assert.deepEqual(batch.synchronousMutations.map(m=>m.attribute),['class']);
      const [mutation]=batch.synchronousMutations;
      assert.notEqual(mutation.id,b.id);
      assert.equal(mutation.id,report.starts.events.find(e=>e.name==='opacity').id);
      assert.equal(report.mutationObservers,0);
      assert.ok(Object.values(report.intersectionTrace.dropped).every(n=>n===0));
    } finally { await browser.close(); }
    """
    subprocess.run(
        ["node", "--input-type=module", "-e", driver],
        cwd=ROOT,
        env={**os.environ, "BROWSER": executable},
        check=True,
        timeout=45,
    )
