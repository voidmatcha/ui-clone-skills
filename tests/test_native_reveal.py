"""Native reveal evidence preserves input time, active frames and failure receipts."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "scripts/extract/native-reveal.mjs"


def _browser() -> str | None:
    candidates = [
        os.getenv("UI_CLONE_CHROMIUM_PATH"),
        os.getenv("AGENT_BROWSER_EXECUTABLE_PATH"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    return next((p for p in candidates if p and Path(p).is_file()), None)


@pytest.fixture(scope="module")
def captures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    executable = _browser()
    if not executable or not shutil.which("node"):
        pytest.skip("Local Chromium and Node are required for the native recorder fixture")
    out = tmp_path_factory.mktemp("native-reveal")
    harness = r"""
import {chromium} from 'playwright-core';
import fs from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const {recordNative} = await import(pathToFileURL(process.env.NATIVE_MODULE));
const browser = await chromium.launch({executablePath:process.env.NATIVE_BROWSER});
const results = {};
const options = {selector:'#target',startPx:0,endPx:500,durationMs:240,settleMs:40,width:800,height:600};
try {
 for (const variant of ['healthy','hidden','capped','replaced','jump']) {
  const page = await browser.newPage({viewport:{width:800,height:600}});
  await page.setContent(`<!doctype html><style>
   body{margin:0;height:2400px}#target{position:absolute;top:850px;width:260px;height:180px;
   background:repeating-linear-gradient(45deg,blue 0 8px,red 8px 16px);opacity:0;transform:translateY(90px);
   transition:opacity 180ms linear,transform 180ms linear}#target.shown{opacity:1;transform:translateY(0)}
   </style><div id="target"></div>`);
  await page.evaluate(variant=>(()=>{
    if(variant==='hidden')document.querySelector('#target').style.display='none';
    addEventListener('scroll',()=>{
      const el=document.querySelector('#target');
      if(variant==='replaced' && scrollY>0){el?.remove();return}
      if(el && scrollY>300)el.classList.add('shown');
      if(el && scrollY===0)el.classList.remove('shown');
    });
  })(),variant);
  const opts={...options,...(variant==='capped'?{endPx:5000}:{}),...(variant==='jump'?{viaPx:1000,settleMs:260}:{})};
  const dest=process.env.NATIVE_OUT+'/'+variant;
  results[variant]=await recordNative(page,opts,'a',dest);
  if(variant==='healthy'){
   try{await recordNative(page,opts,'a',dest)}catch(e){results.overwriteError=e.message}
  }
  results[variant].files=await fs.readdir(dest);
  results[variant].observerCount=await page.evaluate(()=>(()=>Object.keys(window).filter(k=>k.startsWith('__uiCloneNative_')).length)());
  await page.close();
 }
 for(const [name,opts] of Object.entries({duration:{durationMs:NaN},reverse:{endPx:0},via:{viaPx:10}})){
  try { await recordNative(null,{...options,...opts},'a',process.env.NATIVE_OUT+'/invalid-'+name) }
  catch(error){results['invalid-'+name]=error.message}
 }
}finally{await browser.close()}
process.stdout.write(JSON.stringify(results));
"""
    env = {
        **os.environ,
        "NATIVE_MODULE": str(MODULE),
        "NATIVE_BROWSER": executable,
        "NATIVE_OUT": str(out),
    }
    result = subprocess.run(
        ["node", "--input-type=module", "-e", harness],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, Any], json.loads(result.stdout))


def test_native_active_frames_and_screenshot_windows(captures: dict[str, Any]) -> None:
    report = captures["healthy"]
    assert report["status"] == "observed", report["issues"]
    assert report["diagnosticOnly"] and report["driver"] == "native"
    assert [leg["name"] for leg in report["legs"]] == ["entry", "reverse", "reentry"]
    for leg in report["legs"]:
        assert leg["samples"][0]["ms"] == 0
        assert len(leg["samples"]) >= 4
        assert leg["motionObserved"]
        assert not leg["issues"]
        for row in leg["samples"]:
            assert abs(row["documentTop"] - row["top"] - row["y"]) < 1e-6
    assert [frame["requestedMs"] for frame in report["frames"]] == [20, 90, 180, 540]
    assert all(frame["endMs"] >= frame["ms"] >= frame["requestedMs"] for frame in report["frames"])
    assert any(0 < row["opacity"] < 1 for row in report["legs"][0]["samples"])
    assert report["legs"][0]["samples"][0]["y"] == 0
    assert all(frame["y"] == 500 for frame in report["frames"])
    assert sorted(report["files"]) == [f"native-a-{i}.png" for i in range(4)]
    assert report["observerCount"] == 0


def test_hidden_and_capped_targets_remain_unmeasurable(captures: dict[str, Any]) -> None:
    for name in ("hidden", "capped"):
        report = captures[name]
        assert report["status"] == "unmeasurable"
        assert report["issues"] and report["observerCount"] == 0
        assert report["legs"], "Preserve observations even when the target cannot be measured"
    assert any("scroll position" in issue for issue in captures["capped"]["issues"])
    assert any("visible" in issue for issue in captures["hidden"]["issues"])


def test_replaced_target_retains_failure_and_cleans_observer(captures: dict[str, Any]) -> None:
    report = captures["replaced"]
    assert report["status"] == "unmeasurable"
    assert any("replaced" in issue for issue in report["issues"])
    assert report["legs"][0]["samples"][0]["ms"] == 0
    assert report["observerCount"] == 0


def test_skip_and_return_are_explicit_history(captures: dict[str, Any]) -> None:
    report = captures["jump"]
    assert [setup["phase"] for setup in report["setup"]] == ["start", "jump-past"]
    assert report["legs"][0]["from"] == 1000
    assert report["legs"][0]["to"] == 500
    assert report["legs"][0]["samples"][0]["opacity"] > 0
    assert not report["legs"][0]["motionObserved"], "The already revealed target remains observable"


def test_invalid_inputs_and_existing_evidence_are_rejected(captures: dict[str, Any]) -> None:
    assert "overwrite" in captures["overwriteError"]
    assert "durationMs" in captures["invalid-duration"]
    assert "exceed" in captures["invalid-reverse"]
    assert "viaPx" in captures["invalid-via"]
