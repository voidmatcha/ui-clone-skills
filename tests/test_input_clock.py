"""Input clock retains trigger latency and rejects autonomous render changes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.input_frames import _css_receipt

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def capture(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    executable = os.environ.get("UI_CLONE_CHROMIUM_PATH") or os.environ.get(
        "AGENT_BROWSER_EXECUTABLE_PATH"
    )
    if not executable or not Path(executable).is_file() or not shutil.which("node"):
        pytest.skip("A local Chromium executable and Node are required")
    folder = tmp_path_factory.mktemp("input-clock")
    harness = r"""
import {chromium} from 'playwright-core';
import {pathToFileURL} from 'node:url';
import fs from 'node:fs/promises';
const {recordClock} = await import(pathToFileURL(process.env.MODULE));
const browser = await chromium.launch({executablePath:process.env.BROWSER});
const result = {};
try {
 for (const [variant,side] of [['healthy','a'],['healthy','b'],['delay','c'],['css','a'],['static','a'],['replace','a'],['controlled','a'],['controlled','b'],['mixed','a'],['mixed','b'],['hidden','a'],['never','a'],['paused','a'],['delayedcss','a'],['waapi','a'],['roundtrip','a'],['seek','a'],['lostlog','a']]) {
  const context = await browser.newContext({viewport:{width:160,height:160}});
  const page = await context.newPage();
  await page.route('http://clock.test/', route => route.fulfill({contentType:'text/html',body:`<!doctype html>
<style>body{margin:0;height:1800px}#target{position:absolute;left:10px;top:470px;width:120px;height:70px;
background:repeating-linear-gradient(45deg,blue 0 10px,red 10px 20px);opacity:0;transform:translateY(30px)}
${['css','controlled','mixed','delayedcss'].includes(variant)?'#target{transition:opacity 96ms linear, transform 96ms linear;transition-delay:'+ (variant==='delayedcss'?16:0)+'ms}':''}
${['hidden','never'].includes(variant)?'#target{visibility:hidden}':''}
${['mixed','roundtrip','seek'].includes(variant)?'#other{position:fixed;left:0;top:0;width:8px;height:8px;background:lime;animation:pulse 96ms linear infinite}@keyframes pulse{from{opacity:.2}to{opacity:1}}':''}</style><div id="target">Target</div><div id="other"></div>
<script>
const watcher = new IntersectionObserver(function(entries,observer) {
 if(this!==watcher||observer!==watcher||!(observer instanceof IntersectionObserver))
   throw Error('Observer identity changed');
 if(entries.some(entry=>entry.isIntersecting))requestAnimationFrame(()=>{});
});
watcher.observe(document.querySelector('#target'));
addEventListener('scroll',()=>{
 const el=document.querySelector('#target');if(scrollY<400)return;
 if('${variant}'==='lostlog'){
   window.__uiCloneInputClock.cssRecords.map=()=>{throw Error('Simulated final ledger failure')};
 }
 if('${variant}'==='seek'){document.getAnimations()[0].currentTime=120;return}
 if('${variant}'==='replace'){el.remove();return}
 if(['static','never'].includes('${variant}'))return;
 if('${variant}'==='hidden'){requestAnimationFrame(()=>{el.style.visibility='visible'});}
 if(['paused','waapi'].includes('${variant}')){const a=el.animate({opacity:[0,1]},{duration:96,fill:'forwards'});if('${variant}'==='paused')requestAnimationFrame(()=>a.pause());return;}
 if(['css','controlled','mixed','delayedcss'].includes('${variant}')){el.style.opacity='1';el.style.transform='translateY(0)';return}
 const start=performance.now()+('${variant}'==='delay'?32:0);
 if('${variant}'==='delay')requestAnimationFrame(()=>{el.style.left='12px'});
 function animate(now){const p=Math.max(0,Math.min(1,(now-start)/96));el.style.opacity=String(p);el.style.transform='translateY('+(30*(1-p))+'px)';if(p<1)requestAnimationFrame(animate)}
 requestAnimationFrame(animate);
});
</script>`}));
  const options={url:'http://clock.test/',selector:'#target',width:160,height:160,startPx:0,endPx:400,
   durationMs:96,stepMs:16,readyWaitMs:variant==='roundtrip'?4087:32,controlCss:['lostlog','roundtrip','seek','controlled','mixed','paused','delayedcss','waapi'].includes(variant)};
  if(variant==='delay'){options.durationMs=128;options.setupMs=1032}
  const out=process.env.OUT+'/'+variant;
  const data=await recordClock(page,options,side,out);
  if(variant==='healthy'&&side==='a'){
   result.overwrite=await recordClock(await context.newPage(),options,side,out);
  }
  result[variant+'-'+side]=data;
  await context.close();
 }
}finally{await browser.close()}
await fs.writeFile(process.env.OUT+'/result.json',JSON.stringify(result));
"""
    script = ROOT / "node_modules" / ".input-clock-fixture.mjs"
    script.write_text(harness)
    try:
        process = subprocess.run(
            ["node", str(script)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=90,
            env={
                **os.environ,
                "MODULE": str(ROOT / "scripts/extract/input-clock.mjs"),
                "BROWSER": executable,
                "OUT": str(folder),
            },
        )
        assert process.returncode == 0, process.stderr[-2000:]
        data = json.loads((folder / "result.json").read_text())
        assert isinstance(data, dict)
        data["folder"] = folder
        return data
    finally:
        script.unlink(missing_ok=True)


def test_same_input_clock_retains_latency(capture: dict[str, Any]) -> None:
    a, b, c = (capture[key] for key in ("healthy-a", "healthy-b", "delay-c"))
    assert a["status"] == b["status"] == c["status"] == "observed", (
        a["issues"],
        b["issues"],
        c["issues"],
    )
    assert [f["ms"] for f in a["frames"]] == list(range(0, 129, 16))
    assert a["frames"] == [{**f, "file": f["file"].replace("-b-", "-a-")} for f in b["frames"]]
    assert a["firstChangeMs"] == 16 and c["firstChangeMs"] == 48
    assert a["setup"][0]["advancedMs"] == b["setup"][0]["advancedMs"] == 1200
    assert c["setup"][0]["advancedMs"] == 1032
    assert c["frames"][1]["left"] != c["frames"][0]["left"]
    assert c["frames"][1]["effectiveOpacity"] == 0
    assert a["frames"][3]["opacity"] != c["frames"][3]["opacity"]
    assert a["frames"][-1]["opacity"] == c["frames"][-1]["opacity"] == 1
    assert any(e["type"] == "scroll" and e["ms"] == 0 for e in a["events"])
    assert any(e["type"] == "raf-begin" for e in a["events"])
    for i in range(len(a["frames"])):
        p = capture["folder"] / "healthy"
        assert (
            hashlib.sha256((p / f"clock-a-{i}.png").read_bytes()).digest()
            == hashlib.sha256((p / f"clock-b-{i}.png").read_bytes()).digest()
        )


def test_unsupported_and_replaced_subjects_remain_unmeasurable(capture: dict[str, Any]) -> None:
    assert capture["css-a"]["status"] == "unmeasurable"
    assert "Autonomously" in " ".join(capture["css-a"]["issues"])
    assert capture["replace-a"]["status"] == "unmeasurable"
    assert "replaced" in " ".join(capture["replace-a"]["issues"])
    assert capture["overwrite"]["status"] == "unmeasurable"


def test_static_subject_does_not_claim_motion(capture: dict[str, Any]) -> None:
    data = capture["static-a"]
    assert data["status"] == "observed" and data["motionObserved"] is False
    assert data["firstChangeMs"] is None
    assert all(f["ms"] == f["endMs"] == f["requestedMs"] for f in data["frames"])


def test_opt_in_css_keeps_authored_midpoint_endpoint_and_repeat(capture: dict[str, Any]) -> None:
    for variant in ("controlled", "mixed"):
        a, b = (capture[f"{variant}-{k}"] for k in "ab")
        assert a["status"] == b["status"] == "observed", (a["issues"], b["issues"])
        assert a["frames"][0]["opacity"] == 0
        assert a["frames"][0]["textSha256"] == hashlib.sha256(b"Target").hexdigest()
        assert a["frames"][0]["backgroundColor"] == "rgba(0, 0, 0, 0)"
        assert a["frames"][3]["opacity"] == pytest.approx(0.5, abs=0.001)
        assert a["frames"][6]["opacity"] == 1
        assert a["frames"] == [{**f, "file": f["file"].replace("-b-", "-a-")} for f in b["frames"]]
        assert a["cssControl"]["enabled"]
        assert any(r["startMs"] == 0 and r["held"] is False for r in a["cssControl"]["records"])
        for i in range(len(a["frames"])):
            p = capture["folder"] / variant
            assert (p / f"clock-a-{i}.png").read_bytes() == (p / f"clock-b-{i}.png").read_bytes()


def test_pre_reveal_visibility_requires_visible_motion(capture: dict[str, Any]) -> None:
    data = capture["hidden-a"]
    assert data["status"] == "observed", data["issues"]
    assert data["frames"][0]["visible"] is False
    assert data["frames"][0]["preReveal"] is True
    assert data["frames"][-1]["visible"] is True
    assert capture["never-a"]["status"] == "unmeasurable"
    assert "never became visible" in " ".join(capture["never-a"]["issues"])


def test_css_delay_and_page_pause_remain_observable(capture: dict[str, Any]) -> None:
    data = capture["delayedcss-a"]
    assert data["status"] == "observed", data["issues"]
    assert data["frames"][1]["opacity"] == 0
    assert data["frames"][4]["opacity"] == pytest.approx(0.5, abs=0.001)
    assert any(r["timing"]["delay"] == 16 for r in data["cssControl"]["records"])
    paused = capture["paused-a"]
    assert paused["status"] == "unmeasurable"
    assert "paused by the page" in " ".join(paused["issues"])


def test_waapi_started_by_input_is_controlled_from_zero(capture: dict[str, Any]) -> None:
    data = capture["waapi-a"]
    assert data["status"] == "observed", data["issues"]
    assert data["frames"][0]["opacity"] == 0
    assert data["frames"][3]["opacity"] == pytest.approx(0.5, abs=0.001)
    assert data["frames"][6]["opacity"] == 1
    assert data["cssControl"]["records"][0]["startMs"] == 0


def test_clock_keeps_trigger_callback_order_at_equal_timestamps(capture: dict[str, Any]) -> None:
    events = capture["healthy-a"]["events"]
    types = [event["type"] for event in events]
    assert types[0] == "input"
    begin = types.index("intersection-begin")
    assert events[begin]["entries"][0]["subject"]
    assert events[begin]["entries"][0]["intersecting"]
    assert types[begin + 1 : begin + 3] == ["raf-request", "intersection-end"]
    change = types.index("first-change")
    assert types.index("raf-end") < change
    assert [e["ms"] for e in events] == sorted(e["ms"] for e in events)


def test_owned_css_uses_browser_readback_and_rejects_external_seek(capture: dict[str, Any]) -> None:
    # The native getter can return 4086.9999999999995 after a 4087 ms assignment.
    healthy = capture["roundtrip-a"]
    assert healthy["status"] == "observed", healthy["issues"]
    receipt = healthy["cssControl"]["records"][0]
    assert receipt["lastReadBackTime"] == pytest.approx(receipt["lastRequestedTime"])
    seek = capture["seek-a"]
    assert seek["status"] == "unmeasurable"
    assert "sought" in seek["issues"][0]


def test_regrade_real_css_ownership(capture: dict[str, Any]) -> None:
    for name in ("controlled-a", "mixed-a", "delayedcss-a", "waapi-a", "roundtrip-a"):
        row = capture[name]
        assert row["status"] == "observed", row["issues"]
        assert _css_receipt(row, "a", True) == len(row["cssControl"]["records"]) > 0
    assert _css_receipt(capture["healthy-a"], "a", False) == 0


def test_lost_css_ledger_cannot_report_an_empty_success(capture: dict[str, Any]) -> None:
    row = capture["lostlog-a"]
    assert len(row["frames"]) == 9
    assert row["status"] == "unmeasurable"
    assert "receipt" in row["issues"][-1]
    assert row["cssControl"]["issues"] == [row["issues"][-1]]
