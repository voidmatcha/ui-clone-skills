"""Timing alignment keeps load offsets and sampling uncertainty visible."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.event_timing import compare_event_timing


def anchor(name: str, lo: float, hi: float | None = None) -> dict[str, Any]:
    row: dict[str, Any] = dict(id=name, kind=name, target="#hero", property="opacity", source="event", intervalMs=[lo, lo if hi is None else hi])
    if name == "animation-start":
        row["eventType"] = "animationstart"
    if name == "wheel":
        row.update(trusted=True, deltaX=0, deltaY=640, deltaMode=0)
    return row


def capture(*events: dict[str, Any]) -> dict[str, Any]:
    return dict(schemaVersion=1, clock="navigation-performance-ms", complete=True, anchors=list(events))


def test_load_delay_remains_visible_after_equal_animation_alignment() -> None:
    ref = capture(anchor("navigation", 0), anchor("ready", 4000, 4020), anchor("animation-start", 4200, 4220), anchor("end", 5200, 5220))
    impl = capture(anchor("navigation", 0), anchor("ready", 1000, 1020), anchor("animation-start", 1200, 1220), anchor("end", 2200, 2220))
    result = compare_event_timing(ref, impl)
    end = next(e for e in result["anchors"] if e["id"] == "end")
    assert end["rawDeltaMs"] == [-3020, -2980]
    assert end["relative"]["animation-start"]["deltaMs"] == [-40, 40]
    assert end["relative"]["navigation"]["deltaMs"] == [-3020, -2980]
    assert not result["acceptanceEligible"] and not result["wholeCloneCertified"]
    assert end["relative"]["wheel"]["status"] == "unresolved"


def test_instant_endpoint_does_not_pass_for_smooth_motion() -> None:
    ref = capture(anchor("wheel", 1000), anchor("scroll", 1010, 1025), anchor("end", 2000, 2020))
    instant = capture(anchor("wheel", 1000), anchor("scroll", 1000, 1010), anchor("end", 1000, 1010))
    result = compare_event_timing(ref, instant)
    end = next(e for e in result["anchors"] if e["id"] == "end")
    assert end["relative"]["wheel"]["deltaMs"] == [-1020, -990]
    assert result["status"] == "observed"


@pytest.mark.parametrize("mutation", ["missing", "repeat", "identity", "nan", "reverse", "source", "clock"])
def test_unresolved_anchors_cannot_align(mutation: str) -> None:
    ref = capture(anchor("ready", 20), anchor("end", 200))
    impl = copy.deepcopy(ref)
    if mutation == "missing":
        impl["anchors"].pop(0)
    elif mutation == "repeat":
        impl["anchors"].append(anchor("ready", 25))
    elif mutation == "identity":
        impl["anchors"][0]["target"] = "#other"
    elif mutation == "nan":
        impl["anchors"][0]["intervalMs"][0] = float("nan")
    elif mutation == "reverse":
        impl["anchors"][0]["intervalMs"] = [30, 10]
    elif mutation == "source":
        del impl["anchors"][0]["source"]
    else:
        impl["clock"] = "epoch-ms"
    result = compare_event_timing(ref, impl)
    assert result["status"] == "incomplete"
    assert next(x for x in result["anchors"] if x["id"] == "ready")["rawDeltaMs"] is None
    end = next(x for x in result["anchors"] if x["id"] == "end")
    if end["status"] == "observed":
        assert end["relative"]["ready"]["status"] == "unresolved"


def test_same_event_is_zero_and_producer_issues_are_retained() -> None:
    report = capture(anchor("ready", 0, 100))
    result = compare_event_timing(report, report)
    assert result["anchors"][0]["relative"]["ready"]["deltaMs"] == [0, 0]
    report["truncated"] = True
    report["issues"] = ["ambiguous animation target"]
    result = compare_event_timing(report, report)
    assert result["status"] == "incomplete"
    assert any("ambiguous" in x for x in result["issues"])


def test_cli_writes_unresolved_and_returns_two(tmp_path: Path) -> None:
    ref = tmp_path / "r.json"
    ref.write_text(json.dumps(capture(anchor("ready", 10))))
    impl = tmp_path / "i.json"
    impl.write_text(json.dumps(capture()))
    output = tmp_path / "out.json"
    proc = subprocess.run([sys.executable, "-m", "ui_clone.fast.event_timing", str(ref), str(impl), "--out", str(output)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 2
    assert json.loads(output.read_text())["coverage"] == {"observed": 0, "unresolved": 1}


def test_browser_probe_keeps_native_repeats_and_trusted_input() -> None:
    node = shutil.which("node")
    browser = os.environ.get("UI_CLONE_CHROMIUM_PATH")
    if not node or not browser or not Path(browser).is_file():
        pytest.skip("Explicit Chromium and Node required")
    code = """
import {installEventTimingProbe} from './scripts/extract/event-timing.mjs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
const {chromium}=loadMotionRuntime();
const b=await chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try{
 const p=await b.newPage({viewport:{width:800,height:600}});
 await p.route('https://timing.test/**', r=>r.fulfill({body:'<style>@keyframes a{from{opacity:0}to{opacity:1}}body{height:5000px}#hero{animation:a 300ms}</style><div id="hero">hello</div><script>setTimeout(()=>document.body.classList.add("ready"),100)</script>',contentType:'text/html'}));
 await p.addInitScript(installEventTimingProbe,{readySelector:'body.ready',animationSelector:'#hero',durationMs:800});
 await p.goto('https://timing.test/');await p.mouse.move(400,300);await p.mouse.wheel(0,300);
 await p.waitForFunction(()=>window.__uiCloneEventTiming.complete);
 const r=await p.evaluate(()=>window.__uiCloneEventTiming);
 if(!r.anchors.find(a=>a.id==='wheel'&&a.trusted))throw Error('missing trusted wheel');
 if(!r.anchors.find(a=>a.id==='ready'))throw Error('missing readiness');
 if(!r.anchors.find(a=>a.id==='animation-start'))throw Error('missing animation start');
 if(!r.anchors.find(a=>a.id==='scroll'))throw Error('missing observed scroll');
 if(!r.samples.some((a,i)=>i&&a.scrollY===r.samples[i-1].scrollY))throw Error('native repeats lost');
 console.log(JSON.stringify({anchors:r.anchors.map(x=>x.id),samples:r.samples.length}));
}finally{await b.close()}
"""
    proc = subprocess.run([node, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=25)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["samples"] > 2


def test_different_wheel_cannot_serve_as_shared_basis() -> None:
    ref = capture(anchor("wheel", 1000), anchor("end", 2000))
    impl = copy.deepcopy(ref)
    impl["anchors"][0]["deltaY"] = -640
    result = compare_event_timing(ref, impl)
    end = next(e for e in result["anchors"] if e["id"] == "end")
    assert result["status"] == "incomplete"
    assert end["relative"]["wheel"]["status"] == "unresolved"


def test_viewport_mismatch_remains_unresolved() -> None:
    ref = capture(anchor("ready", 10))
    impl = copy.deepcopy(ref)
    ref["viewport"] = dict(width=1440, height=900)
    impl["viewport"] = dict(width=390, height=844)
    result = compare_event_timing(ref, impl)
    assert result["status"] == "incomplete"
    assert "viewport differs" in result["issues"]


def test_requested_missing_on_both_sides_is_unresolved() -> None:
    r = capture(anchor("navigation", 0))
    r["requestedAnchors"] = ["ready", "animation-start"]
    result = compare_event_timing(r, r)
    assert result["coverage"]["unresolved"] == 2


def test_untrusted_wheel_and_wrong_animation_event_cannot_align() -> None:
    r = capture(anchor("wheel", 100), anchor("animation-start", 200))
    r["anchors"][0]["trusted"] = False
    i = copy.deepcopy(r)
    i["anchors"][1]["eventType"] = "transitionstart"
    result = compare_event_timing(r, i)
    assert result["coverage"]["observed"] == 0


def test_output_does_not_overwrite_capture(tmp_path: Path) -> None:
    ref = tmp_path / "r.json"
    data = json.dumps(capture(anchor("navigation", 0)))
    ref.write_text(data)
    proc = subprocess.run([sys.executable, "-m", "ui_clone.fast.event_timing", str(ref), str(ref), "--out", str(ref)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 2
    assert ref.read_text() == data


def test_browser_producer_distinguishes_instant_easing_and_return() -> None:
    node, browser = shutil.which("node"), os.environ.get("UI_CLONE_CHROMIUM_PATH")
    if not node or not browser or not Path(browser).is_file():
        pytest.skip("Explicit Chromium and Node required")
    code = r"""
import {installEventTimingProbe} from './scripts/extract/event-timing.mjs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
const {chromium}=loadMotionRuntime(),b=await chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
const captures={};
try{
 for(const kind of ['instant','linear','ease','return']){
  const p=await b.newPage({viewport:{width:800,height:600}});
  const script=`scrollTo(0,${kind==='return'?600:0});addEventListener('wheel',e=>{
   e.preventDefault();const t=performance.now(),start=scrollY;
   if('${kind}'==='instant'){scrollTo(0,start+e.deltaY);return;}
   const frame=()=>{const x=Math.min(1,(performance.now()-t)/450),v='${kind}'==='ease'?x*x:x;scrollTo(0,start+e.deltaY*v);if(x<1)requestAnimationFrame(frame)};requestAnimationFrame(frame)
  },{passive:false})`;
  await p.route('https://timing.test/**',r=>r.fulfill({body:'<style>body{height:5000px}</style><script>'+script+'</script>',contentType:'text/html'}));
  await p.addInitScript(installEventTimingProbe,{durationMs:1200,requestWheel:true});
  await p.goto('https://timing.test/');if(kind==='return')await p.evaluate(()=>(()=>scrollTo(0,600))());await p.waitForTimeout(150);
  await p.mouse.move(400,300);await p.mouse.wheel(0,kind==='return'?-300:300);
  await p.waitForFunction(()=>(()=>window.__uiCloneEventTiming.complete)());
  captures[kind]=await p.evaluate(()=>(()=>window.__uiCloneEventTiming)());await p.close();
 }
 console.log(JSON.stringify(captures));
}finally{await b.close()}
"""
    proc = subprocess.run([node, "--input-type=module", "-e", code], capture_output=True, text=True, timeout=25)
    assert proc.returncode == 0, proc.stderr
    captures = json.loads(proc.stdout)
    for kind, run in captures.items():
        assert len([a for a in run["anchors"] if a["id"].startswith("wheel-progress-")]) == 3, (kind, run["anchors"], run["samples"][:3], run["samples"][-3:])
    instant = compare_event_timing(captures["linear"], captures["instant"])
    midpoint = next(r for r in instant["anchors"] if r["id"] == "wheel-progress-50")
    assert midpoint["relative"]["wheel"]["deltaMs"][1] < -120
    easing = compare_event_timing(captures["linear"], captures["ease"])
    midpoint = next(r for r in easing["anchors"] if r["id"] == "wheel-progress-50")
    assert midpoint["relative"]["wheel"]["deltaMs"][0] > 30
    backwards = compare_event_timing(captures["return"], captures["return"])
    assert backwards["status"] == "observed"


@pytest.mark.parametrize("extra", [
    ["--animation-name", "a"],
    ["--transition-property", "transform"],
    ["--animation-selector", "#hero", "--animation-name", "a", "--transition-property", "transform"],
    ["--animation-selector", "#hero", "--animation-name", " "],
])
def test_css_event_filter_cli_rejects_ambiguous_configuration(tmp_path: Path, extra: list[str]) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    out = tmp_path / "capture.json"
    proc = subprocess.run([
        node, "scripts/extract/event-timing.mjs", "--url", "http://127.0.0.1:1/",
        "--out", str(out), *extra,
    ], text=True, capture_output=True, timeout=10)
    assert proc.returncode == 1
    assert "Use one CSS event filter with --animation-selector" in proc.stderr
    assert not out.exists()


def test_browser_css_event_filters_preserve_other_starts_and_repeated_ambiguity() -> None:
    node, browser = shutil.which("node"), os.environ.get("UI_CLONE_CHROMIUM_PATH")
    if not node or not browser or not Path(browser).is_file():
        pytest.skip("Explicit Chromium and Node required")
    code = r"""
import {installEventTimingProbe} from './scripts/extract/event-timing.mjs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
const {chromium}=loadMotionRuntime(),b=await chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
const result={};
try{
 for(const mode of ['unfiltered','animation','transition','repeat','missing']){
  const p=await b.newPage({viewport:{width:800,height:600}});
  const repeat=mode==='repeat';
  const html='<style>@keyframes intro{from{opacity:0}to{opacity:1}}#hero{animation:intro 60ms linear;transition:transform 100ms linear 120ms}</style><div id="hero">Hero</div><script>'+(
   repeat?'setTimeout(()=>{hero.style.animation="none";void hero.offsetWidth;hero.style.animation="intro 60ms linear"},200)':
   'setTimeout(()=>{hero.style.transform="translateX(30px)"},200)')+'</script>';
  await p.route('https://timing.test/**',r=>r.fulfill({body:html,contentType:'text/html'}));
  const options={durationMs:850,animationSelector:'#hero'};
  if(mode==='animation'||repeat)options.animationName='intro';
  if(mode==='transition')options.transitionProperty='transform';
  if(mode==='missing')options.animationName='absent-animation';
  await p.addInitScript(installEventTimingProbe,options);
  await p.goto('https://timing.test/');
  await p.waitForFunction(()=>(()=>window.__uiCloneEventTiming.complete)());
  result[mode]=await p.evaluate(()=>(()=>window.__uiCloneEventTiming)());await p.close();
 }
 console.log(JSON.stringify(result));
}finally{await b.close()}
"""
    proc = subprocess.run([node, "--input-type=module", "-e", code], text=True, capture_output=True, timeout=25)
    assert proc.returncode == 0, proc.stderr
    runs = json.loads(proc.stdout)
    for mode, property_name, event_type in [
        ("animation", "intro", "animationstart"),
        ("transition", "transform", "transitionstart"),
    ]:
        r = runs[mode]
        anchors = [a for a in r["anchors"] if a["id"] == "animation-start"]
        assert len(anchors) == 1
        assert anchors[0]["property"] == property_name
        assert anchors[0]["eventType"] == event_type
        assert len(r["otherStarts"]) == 1
        assert r["otherStarts"][0]["eventType"] != event_type
        assert r["cssTarget"]["selector"] == "#hero"
        compared = compare_event_timing(r, r)
        assert next(a for a in compared["anchors"] if a["id"] == "animation-start")["status"] == "observed"
    transition = next(a for a in runs["transition"]["anchors"] if a["id"] == "animation-start")
    assert transition["intervalMs"][0] >= 300
    for mode in ("repeat", "unfiltered"):
        r = runs[mode]
        assert len([a for a in r["anchors"] if a["id"] == "animation-start"]) == 2
        compared = compare_event_timing(r, r)
        assert next(a for a in compared["anchors"] if a["id"] == "animation-start")["reason"] == "ambiguous repeated anchor"
    missing = runs["missing"]
    assert len(missing["otherStarts"]) == 2
    compared = compare_event_timing(missing, missing)
    assert next(a for a in compared["anchors"] if a["id"] == "animation-start")["reason"] == "missing anchor"


@pytest.mark.parametrize("flag,value,expected_type", [
    ("--animation-name", "intro", "animationstart"),
    ("--transition-property", "transform", "transitionstart"),
])
def test_css_event_filter_cli_records_only_selected_start(
    tmp_path: Path, flag: str, value: str, expected_type: str,
) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    node, browser = shutil.which("node"), os.environ.get("UI_CLONE_CHROMIUM_PATH")
    if not node or not browser or not Path(browser).is_file():
        pytest.skip("Explicit Chromium and Node required")
    body = b'<style>@keyframes intro{from{opacity:0}to{opacity:1}}#hero{animation:intro 60ms linear;transition:transform 100ms linear 120ms}</style><div id="hero">Hero</div><script>setTimeout(()=>hero.style.transform="translateX(30px)",200)</script>'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        output = tmp_path / "capture.json"
        proc = subprocess.run([
            node, "scripts/extract/event-timing.mjs", "--url", f"http://127.0.0.1:{server.server_port}/",
            "--out", str(output), "--animation-selector", "#hero", flag, value, "--duration-ms", "850",
        ], capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, proc.stderr
        capture_data = json.loads(output.read_text())
        anchors = [a for a in capture_data["anchors"] if a["id"] == "animation-start"]
        assert len(anchors) == 1
        assert (anchors[0]["eventType"], anchors[0]["property"]) == (expected_type, value)
        assert len(capture_data["otherStarts"]) == 1
        assert capture_data["cssTarget"]["animationName" if flag == "--animation-name" else "transitionProperty"] == value
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
