"""Reject stationary and unobservable heroes using real first-entry traces."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest


@pytest.fixture
def hero_server() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/deferred.js":
                time.sleep(0.55)
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript")
                self.end_headers()
                return
            moving = self.path.split("?", 1)[0] == "/reference"
            html = """<!doctype html><html lang="en"><meta charset="utf-8">
<style>
body { margin: 32px; min-height: 900px; }
.subject { width: 120px; height: 50px; background: teal; margin: 12px; }
#moving, #late { transition: transform 600ms linear; }
@keyframes early-entry { from { opacity: 0.15; } to { opacity: 1; } }
#parsed { animation: early-entry 1.5s linear; }
#brief { position: fixed; right: 10px; top: 10px; }
#brief.play { animation: brief-entry 180ms linear; }
@keyframes brief-entry { from { transform: translateX(-80px); } to { transform: translateX(0px); } }
</style>
<script defer src="/deferred.js"></script>
<div id="parsed" class="subject">Parser entry</div>
<div id="moving" class="subject">Hero</div>
<div id="stationary" class="subject">Fixed control</div>
<div class="duplicate subject">First match</div>
<div class="duplicate subject">Second match</div>
<div class="subject" id="late">Entrance</div>
<div class="subject" id="ongoing">Slow reveal</div>
<div id="curtain"></div>
<img id="ready" width="10" height="10">
<img id="broken" width="10" height="10" src="data:,">
<svg id="scene" width="100" height="80"><path d="M0 0L10 10" /></svg>
<svg id="same" width="100" height="80"><path d="M0 0L10 10" /></svg>
"""
            if moving:
                html += '<div id="loader" class="subject">Loading</div>'
            if self.path.endswith("?covered"):
                html += '<style>#curtain {position:fixed; inset:0; background:navy}</style>'
                html += '<div id="parent" style="opacity:0"><div id="child">Hidden</div></div>'
                html += """<script>
addEventListener('DOMContentLoaded', () => {
  document.querySelector('#child').classList.add('go');
  if (document.querySelector('#loader')) {
    document.querySelector('#curtain').hidden = true;
    setTimeout(() => { document.querySelector('#parent').style.opacity = 1; }, 140);
  }
});
</script>"""
            variant = "play" if moving else "still"
            html += f'<div class="subject {variant}" id="brief">Short entrance</div>'
            html += """<script>
addEventListener('DOMContentLoaded', () => {
  setTimeout(() => {
    if (!location.search) document.querySelector('#curtain').remove();
    const reveal = () => document.querySelector('#late').classList.add('entered');
    if (document.querySelector('#loader')) requestAnimationFrame(() => requestAnimationFrame(reveal));
    else reveal();
  }, 100);
  setTimeout(() => document.querySelector('#loader')?.remove(), 800);
  document.querySelector('#ongoing').animate(
    [{ transform: 'translateX(0px)' }, { transform: 'translateX(80px)' }], 4000);
  setTimeout(() => {
    document.querySelector('#ready').src =
      'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==';
  }, 230);
  setTimeout(() => {
    document.querySelector('#same path').setAttribute('d', 'M0 0L10 10');
  }, 350);
  setTimeout(() => {
    document.querySelector('#late').style.transform = 'translateX(60px)';
  }, document.querySelector('#loader') ? 150 : 450);
});
</script>"""
            if moving:
                html += """<script>
addEventListener('DOMContentLoaded', () => {
  setTimeout(() => {
    document.querySelector('#moving').style.transform = 'translateY(80px)';
    document.querySelector('#scene path').setAttribute('d', 'M0 0L90 50');
  }, 250);
});
</script>"""
            angle = 30 if moving else -30
            html += f"""<div id="perspective" style="perspective:600px">
<div id="tilt-wrapper" style="width:120px;height:50px;transition:transform 400ms linear">
<div id="tilt-child" style="width:120px;height:50px">Tilt child</div></div></div>
<div style="transform:rotateX(20deg) scaleY(2)"><div id="ambiguous-tilt">Mixed</div></div>
<script>addEventListener('DOMContentLoaded', () => setTimeout(() => {{
 document.querySelector('#tilt-wrapper').style.transform = 'rotateX({angle}deg)';
}}, 100));</script>"""
            data = (html + "</html>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_hero_entry_rejects_static_candidate_and_preserves_evidence(
    hero_server: str, tmp_path: Path, repo_root: Path,
) -> None:
    output = tmp_path / "hero.json"
    selectors = ["#moving", "#stationary", "#missing", ".duplicate", "#loader", "#late", "#scene", "#same"]
    selectors.extend(["#ongoing", "#ready", "#broken", "#parsed"])
    command = [
        "node", str(repo_root / "scripts/extract/hero-entry.mjs"),
        hero_server + "/reference", hero_server + "/candidate", str(output),
        "1450", "--observe", *selectors, "--handoff", "#curtain", "#late", "entered",
    ]
    proc = subprocess.run(command, cwd=repo_root, capture_output=True, text=True, timeout=90)
    assert proc.returncode in (0, 1), proc.stderr + proc.stdout
    assert output.is_file(), proc.stderr + proc.stdout
    raw = output.read_bytes()
    result = json.loads(raw)
    assert result["acceptanceEligible"] is False
    assert result["clocks"]["acceptanceEligible"] is False
    assert result["clocks"]["rows"]
    assert result["omissions"]["acceptanceEligible"] is False
    assert all(run.get("readiness") and run.get("gpu") for run in result["runs"].values())
    subjects = {row["selector"]: row for row in result["subjects"]}
    assert set(subjects) == set(selectors)
    assert subjects["#moving"]["status"] == "candidate-static"
    assert subjects["#scene"]["status"] == "candidate-static"
    assert subjects["#scene"]["visits"]["r1"]["vectorChanges"] == 1
    assert subjects["#scene"]["visits"]["c1"]["vectorChanges"] == 0
    assert subjects["#same"]["status"] == "static"
    assert subjects["#stationary"]["status"] == "static"
    assert subjects["#missing"]["status"] == "missing"
    assert subjects[".duplicate"]["status"] == "ambiguous"
    assert subjects["#loader"]["status"] == "missing"
    assert subjects["#loader"]["visits"]["r1"]["detached"]
    assert subjects["#loader"]["visits"]["c1"]["samples"] == 0
    assert subjects["#late"]["status"] == "motion-observed"
    timing = subjects["#late"]["visits"]
    # Both pages eventually reach the same pose. The recorded lag remains.
    for reference in ("r1", "r2"):
        assert timing["c1"]["firstChangeMs"] > timing[reference]["firstChangeMs"] + 120
    assert set(result["runs"]) == {"r1", "c1", "r2"}
    for key, run in result["runs"].items():
        assert run["handoff"]["issue"] is None
        visibility = run["handoff"]["visibility"]
        assert visibility["clearFrames"] > 0
        assert visibility["firstClear"]["loader"] == "detached"
        assert visibility["last"]["target"] == "in-view"
        assert [e["type"] for e in run["handoff"]["events"]] == ["attached", "removed", "triggered"]
        if key == "c1":
            assert run["handoff"]["frameDelta"] == run["handoff"]["elapsedMs"] == 0
        else:
            assert run["handoff"]["frameDelta"] == 2
            assert run["handoff"]["elapsedMs"] > 0
        transitions = [row for row in run["cssEvents"] if selectors.index("#late") in row["indices"]]
        assert [row["type"] for row in transitions] == ["transitionstart", "transitionend"]
        assert all(row["name"] == "transform" for row in transitions)
        assert transitions[-1]["elapsedMs"] == 600
        events = [event for event in run["cssEvents"] if event["name"] == "early-entry"]
        assert not run["cssEventsTruncated"]
        assert [event["type"] for event in events] == ["animationstart", "animationend"]
        assert events[0]["indices"] == [selectors.index("#parsed")]
        assert events[0]["ms"] < 0
        assert events[1]["elapsedMs"] == 1500
        assert subjects["#ready"]["visits"][key]["firstImageReadyMs"] >= 200
        assert subjects["#broken"]["visits"][key]["firstImageReadyMs"] is None
        assert subjects["#missing"]["visits"][key]["changedInFinal200Ms"] is None
        if run["maxGapMs"] < 200:
            assert subjects["#ongoing"]["visits"][key]["changedInFinal200Ms"] is True
            assert subjects["#stationary"]["visits"][key]["changedInFinal200Ms"] is False
        else:
            assert subjects["#ongoing"]["visits"][key]["changedInFinal200Ms"] is None
        samples = run["samples"]
        assert len(samples) >= 3
        times = [sample["ms"] for sample in samples]
        assert times == sorted(times)
        assert times[-1] - times[0] >= 900
        observed = [sample["targets"][0] for sample in samples]
        assert all(target["count"] == 1 for target in observed)
        positions = [target["y"] for target in observed]
        displacement = max(positions) - min(positions)
        assert displacement > 70 if key.startswith("r") else displacement < 1

    repeated = subprocess.run(
        command, cwd=repo_root, capture_output=True, text=True, timeout=90,
    )
    assert repeated.returncode != 0, repeated.stderr + repeated.stdout
    assert output.read_bytes() == raw


def test_class_trigger_is_not_evidence_of_reveal(
    hero_server: str, tmp_path: Path, repo_root: Path,
) -> None:
    output = tmp_path / "covered.json"
    subprocess.run([
        "node", str(repo_root / "scripts/extract/hero-entry.mjs"),
        hero_server + "/reference?covered", hero_server + "/candidate?covered", str(output),
        "600", "#child", "--handoff", "#curtain", "#child", "go",
    ], cwd=repo_root, capture_output=True, text=True, timeout=90, check=True)
    report = json.loads(output.read_bytes())
    assert report["acceptanceEligible"] is False
    for key, run in report["runs"].items():
        handoff = run["handoff"]
        assert handoff["issue"] == "missing-event" and handoff["frameDelta"] is None
        observed = handoff["visibility"]
        assert observed["samples"] > 0
        if key == "c1":
            assert observed["clearFrames"] == 0 and observed["firstClear"] is None
            assert observed["last"]["loader"] == "in-view"
            assert observed["last"]["target"] == "hidden"
        else:
            assert observed["firstClear"]["afterTriggerMs"] >= 100
            assert observed["last"]["loader"] == "hidden" and observed["last"]["clear"]


def test_brief_entry_finishes_before_dom_ready(
    hero_server: str, tmp_path: Path, repo_root: Path,
) -> None:
    output = tmp_path / "brief.json"
    subprocess.run([
        "node", str(repo_root / "scripts/extract/hero-entry.mjs"),
        hero_server + "/reference", hero_server + "/candidate", str(output),
        "600", "#brief", "--handoff", "#missing", "#brief", "play",
    ], cwd=repo_root, capture_output=True, text=True, timeout=90, check=True)
    report = json.loads(output.read_bytes())
    subject, = report["subjects"]
    assert subject["status"] == "candidate-static"
    assert subject["timing"]["deltaMs"] is None
    assert subject["timing"]["afterPaintDeltaMs"] is None
    for key, run in report["runs"].items():
        assert run["preDclSamples"] and not run["preDclTruncated"]
        assert all(s["ms"] < 0 for s in run["preDclSamples"])
        assert all(s["ms"] >= 0 for s in run["samples"])
        assert len({s["targets"][0]["x"] for s in run["samples"]}) == 1
        if key == "c1":
            assert run["handoff"]["issue"] == "missing-event"
            assert run["handoff"]["elapsedMs"] is None
            assert not run["cssEvents"]
            assert not subject["visits"][key]["changes"]
            continue
        assert run["handoff"]["issue"] == "already-triggered"
        assert run["handoff"]["frameDelta"] is None
        assert subject["visits"][key]["lastChangeMs"] < 0
        start, end = run["cssEvents"]
        assert start["ms"] < end["ms"] < 0
        assert start["afterPaintMs"] == start["at"] - run["fcpMs"]


def test_parent_tilt_retains_sign_and_perspective(
    hero_server: str, tmp_path: Path, repo_root: Path,
) -> None:
    output = tmp_path / "tilt.json"
    proc = subprocess.run([
        "node", str(repo_root / "scripts/extract/hero-entry.mjs"),
        hero_server + "/reference", hero_server + "/candidate", str(output),
        "1100", "#tilt-child", "#ambiguous-tilt",
    ], cwd=repo_root, capture_output=True, text=True, timeout=60)
    assert proc.returncode in (0, 1), proc.stderr + proc.stdout
    result = json.loads(output.read_text())
    for key, sign in (("r1", 1), ("r2", 1), ("c1", -1)):
        target = result["runs"][key]["samples"][-1]["targets"][0]
        assert target["tiltX"] == pytest.approx(sign * 30, abs=0.001)
        assert target["tiltY"] == 0
        assert target["tiltOwner"] != target["identity"]
        assert target["transform"] == "none"
        assert target["perspective"][0]["distancePx"] == 600
        assert target["perspective"][0]["owner"] != target["tiltOwner"]
        ambiguous = result["runs"][key]["samples"][-1]["targets"][1]
        assert ambiguous["tiltX"] is None
        assert ambiguous["tiltIssue"] == "composed-or-scaled-transform"
    assert any(f["property"] == "tiltX" and f["kind"] == "opposite-direction"
               for f in result["omissions"]["findings"])
    assert result["omissions"]["acceptanceEligible"] is False
