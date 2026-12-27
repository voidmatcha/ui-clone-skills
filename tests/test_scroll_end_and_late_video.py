"""Two capture faults seen on one long page: a body taller than its scroll range, and films that start late."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from ui_clone.fast import qa_text

REPO = Path(__file__).resolve().parent.parent
RECORDER = REPO / "scripts" / "verify" / "video-transition-compare.sh"
CHROME = os.environ.get("UI_CLONE_CHROMIUM_PATH", "")
pytestmark = pytest.mark.skipif(
    not CHROME or not shutil.which("node") or not (REPO / "node_modules/playwright-core").exists(),
    reason="Requires a Chromium path and playwright-core",
)

COLLECT = "window.__uiCloneRuntimeTextState={samples:[],sampleTimesMs:[],blocks:[],records:[]};" \
    "window.__uiCloneCollectRuntimeText=()=>{window.__uiCloneRuntimeTextState.samples.push({records:[]});return '[]'};"


def _page(html: str, script: str) -> object:
    """Load ``html`` in a real browser and return what ``script`` evaluates to."""
    code = """
const { chromium } = require('playwright-core');
(async () => {
  const { html, script, chrome } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const browser = await chromium.launch({ executablePath: chrome });
  try {
    const page = await browser.newPage({ viewport: { width: 400, height: 500 } });
    await page.setContent(html);
    console.log(JSON.stringify(await page.evaluate(script)));
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
"""
    done = subprocess.run(["node", "-e", code], input=json.dumps({"html": html, "script": script, "chrome": CHROME}),
                          capture_output=True, text=True, timeout=90, check=False, cwd=REPO)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


@pytest.mark.parametrize(("html", "reached"), [
    # The body reports 200 px more than the window can scroll.
    ("<!doctype html><style>html{height:1500px;overflow:hidden visible;contain:paint}body{margin:0;height:1500px}"
     "i{display:block;height:1700px}</style><body><i></i></body>", True),
    ("<!doctype html><body style='margin:0'><i style='display:block;height:1700px'></i></body>", True),
    # The body scrolls itself, so moving the window reads none of it.
    ("<!doctype html><style>html{height:100%;overflow:hidden}body{margin:0;height:100%;overflow-y:auto}"
     "i{display:block;height:3000px}</style><body><i></i></body>", False),
], ids=["body-overhangs-the-range", "plain-page", "body-is-its-own-scroller"])
def test_sweep_stops_at_the_end_the_window_can_reach(html: str, reached: bool) -> None:
    result = _page(html, f"(()=>{{{COLLECT}}})(),{qa_text._SWEEP_JS}")
    result = json.loads(result) if isinstance(result, str) else result
    assert isinstance(result, dict)
    assert result["reachedEnd"] is reached


FILM = """<!doctype html><video id=early muted loop playsinline></video><video id=late muted loop autoplay playsinline></video>
<script>
window.film = (async () => {
  const c = document.createElement('canvas'); c.width = c.height = 32;
  const g = c.getContext('2d'), rec = new MediaRecorder(c.captureStream(20)), parts = [];
  rec.ondataavailable = (e) => parts.push(e.data);
  const done = new Promise((r) => { rec.onstop = r; }); rec.start();
  for (let i = 0; i < 30; i++) { g.fillStyle = i % 2 ? 'red' : 'blue'; g.fillRect(0, 0, 32, 32); await new Promise((r) => setTimeout(r, 50)); }
  rec.stop(); await done; return URL.createObjectURL(new Blob(parts, { type: rec.mimeType }));
})();
</script>"""


def test_a_film_that_gets_its_source_after_the_freeze_is_pinned_too() -> None:
    freeze = re.search(r'^FREEZE_STEADY_JS="(.*)"$', RECORDER.read_text(encoding="utf-8"), re.M)
    assert freeze
    result = _page(FILM, """(async () => {
      const src = await window.film, early = document.getElementById('early'), late = document.getElementById('late');
      early.src = src; await early.play();
      await (FREEZE);
      let started = false; late.addEventListener('playing', () => { started = true; });
      await new Promise((r) => setTimeout(r, 1400));  // past the recorder's own repeats
      late.src = src; await new Promise((r) => setTimeout(r, 900));
      const at = (v) => [v.paused, v.currentTime];
      return { started, early: at(early), late: at(late), loop: late.loop, autoplay: late.autoplay };
    })()""".replace("FREEZE", freeze.group(1)))
    assert result == {"started": True, "early": [True, 0], "late": [True, 0], "loop": True, "autoplay": True}
