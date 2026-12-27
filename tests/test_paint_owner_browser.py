"""Controls for naming the clone element that hides reference content."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "skills/visual-debug/scripts/lib/paint-owner.mjs"
STYLE = "<style>body{margin:0;height:3000px}section{position:absolute;left:0;width:400px;height:300px}</style>"
CONTENT = '<section id="story" style="top:0;background:#eee"><h2>Rest after a long day</h2></section>'
HERO = '<div class="stage"><section class="hero" style="top:0;z-index:3;background:#222"></section></div>'
PAGES = {
    "reference": HERO.replace("top:0", "top:900px") + CONTENT,
    "same": HERO.replace("top:0", "top:900px") + CONTENT,
    "covered": HERO + CONTENT,
    "clear": HERO.replace("top:0", "top:0;opacity:0") + CONTENT,
    "passthrough": HERO.replace("top:0", "top:0;pointer-events:none") + CONTENT,
    "moved": CONTENT.replace("top:0", "top:120px"),
    "hidden": CONTENT.replace("top:0", "top:0;visibility:hidden"),
    "nested": CONTENT.replace("<h2>", '<b style="position:absolute;inset:0;background:#ddd"></b><h2>'),
}
RUN = """
const { chromium } = require('playwright-core');
const { execFileSync } = require('node:child_process');
const { writeFileSync } = require('node:fs');
const [tool, dir, pagesFile] = process.argv.slice(1);
const pages = JSON.parse(require('node:fs').readFileSync(pagesFile, 'utf8'));
const node = (...args) => execFileSync(process.execPath, [tool, ...args], { encoding: 'utf8' });
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  const out = {};
  writeFileSync(`${dir}/points.json`, JSON.stringify([{ x: 380, y: 60 }, { x: 380, y: 280 }]));
  for (const [name, html] of Object.entries(pages)) {
    const page = await browser.newPage({ viewport: { width: 400, height: 600 } });
    await page.setContent(html);
    const probe = node('probe', `${dir}/points.json`, ...(name === 'reference' ? [] : [`${dir}/reference.json`]));
    writeFileSync(`${dir}/${name}.json`, JSON.stringify(await page.evaluate(probe)));
    out[name] = JSON.parse(node('compare', `${dir}/reference.json`, `${dir}/${name}.json`, '--json'));
    out[name].text = node('compare', `${dir}/reference.json`, `${dir}/${name}.json`);
    out[name].left = await page.evaluate(() => document.querySelectorAll('html > style').length);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_only_a_painted_cover_is_named(tmp_path: Path) -> None:
    (tmp_path / "pages.json").write_text(json.dumps({k: STYLE + v for k, v in PAGES.items()}))
    done = subprocess.run(
        ["node", "-e", RUN, str(TOOL), str(tmp_path), str(tmp_path / "pages.json")],
        cwd=ROOT, capture_output=True, text=True, timeout=60, check=True,
    )
    found = json.loads(done.stdout)
    status = {name: [row["status"] for row in report["rows"]] for name, report in found.items()}
    assert status["same"] == status["clear"] == ["same", "same"]
    assert found["same"]["covers"] == found["clear"]["covers"] == []
    for name in ("covered", "passthrough"):
        assert status[name] == ["covered", "covered"], name
        cover, = found[name]["covers"]
        # The wrapper is what separates the two branches, so that is what must release.
        assert cover["element"] == "div.stage"
        assert cover["hides"] == ["section#story"]
        assert "COVERED at 2/2 points" in found[name]["text"]
    assert status["moved"][0] == "moved" and found["moved"]["rows"][0]["shift"] == [0, 120]
    assert status["hidden"] == ["hidden", "hidden"]
    # A child drawn inside the wanted element belongs to it and is no cover.
    assert found["nested"]["covers"] == []
    assert all(report["diagnosticOnly"] and report["left"] == 0 for report in found.values())
