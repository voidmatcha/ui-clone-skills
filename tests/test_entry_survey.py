"""Protect first-visit routing without authorizing activation or consent."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import entry_survey, quick, recon


def observation(at: int, kind: str = "", **kwargs: Any) -> dict[str, Any]:
    return {"width": 1440, "atMs": at, "schemaVersion": 1, "blank": False, "locked": False,
            "scanLimited": False, "findings": [{"kind": kind}] if kind else [], **kwargs}


def test_late_entry_and_first_visit_are_preserved() -> None:
    class Browser:
        at = 3800

        def eval_json(self, _: str) -> dict[str, Any]:
            return observation(self.at, "entry" if self.at == 15000 else "loader")

        def wait_ms(self, ms: int) -> None:
            self.at += ms

    visits = entry_survey.first_visit(Browser(), 1440)
    assert [v["atMs"] for v in visits] == [3800, 9000, 15000]
    visits.append(observation(4200, phase="sweep"))
    result = entry_survey.plan(visits)
    assert result["action"] == "review-controls" and result["reviewRequired"]
    assert result["diagnosticOnly"] and not result["acceptanceEligible"]
    assert result["kinds"] == ["entry", "loader"]


@pytest.mark.parametrize(("last", "expected"), [
    (observation(15000), "no-signal"),
    (observation(15000, "consent"), "review-controls"),
    (observation(15000, "dialog"), "review-controls"),
    (observation(15000, "capability"), "check-renderer"),
    (observation(15000, locked=True), "check-readiness"),
    (observation(15000, blank=True), "check-readiness"),
    (observation(15000, "loader"), "check-readiness"),
    (observation(15000, scanLimited=True), "inspect-manually"),
    (observation(8700), "inspect-manually"),
    ({"error": "RuntimeError"}, "inspect-manually"),
])
def test_transient_loader_is_not_an_entry_button(last: dict[str, Any], expected: str) -> None:
    result = entry_survey.plan([observation(1200, "loader", phase="initial"), dict(last, phase="late")])
    assert result["action"] == expected
    assert result["reviewRequired"] == (expected != "no-signal")


@pytest.mark.parametrize("bad", [None, {}, observation(15000, "invalid"), observation(15000, width=390)])
def test_bad_probe_or_wrong_width_stays_unknown(bad: Any) -> None:
    class Browser:
        def eval_json(self, _: str) -> Any:
            return bad

    result = entry_survey.plan(entry_survey.first_visit(Browser(), 1440))
    assert result["limited"] and result["failed"] and result["reviewRequired"]


def test_a_page_too_large_to_scan_needs_review_but_did_not_fail() -> None:
    large = observation(15000, phase="late", scanLimited=True)
    result = entry_survey.plan([large])
    assert result["limited"] and result["reviewRequired"] and not result["failed"]
    assert result["action"] == "inspect-manually"
    assert entry_survey.plan([large, {"phase": "sweep", "width": 390, "error": "RuntimeError"}])["failed"]


@pytest.mark.parametrize("code", [0, 1])
def test_clone_routes_first_visit_review_before_building(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int,
) -> None:
    def inspect(args: list[str]) -> int:
        root = Path(args[args.index("--ref-root") + 1]) / "page"
        root.mkdir(parents=True)
        (root / "recon.json").write_text(json.dumps({
            "sections": [{"index": 0, "selector": "main", "specPath": "main.json"}],
            "captureStatus": "partial" if code else "ok",
            "entrySurvey": {"reviewRequired": True, "action": "inspect-manually" if code else "review-controls"},
            "artifacts": {"entrySurvey": str(root / "entry-survey.json")},
        }))
        return code

    monkeypatch.setattr(quick.recon, "main", inspect)
    out = tmp_path / "review"
    assert quick.main(["clone", "https://example.com", "--out", str(out)]) == code
    result = json.loads((out / "result.json").read_text())
    assert result["stage"] == "entry-review" and result["artifacts"]["entrySurvey"]
    assert bool(result.get("sections")) == (code == 0)
    assert not result["implementationBuilt"] and not result["wholeCloneCertified"]


def test_entry_only_protects_previous_evidence(tmp_path: Path) -> None:
    path = tmp_path / "existing"
    path.mkdir()
    (path / "recon.json").write_text("existing")
    assert recon.main(["https://example.com", "existing", "fresh", "--entry-only",
                       "--ref-root", str(tmp_path)]) == 2
    assert list(path.iterdir()) == [path / "recon.json"]
    assert (path / "recon.json").read_text() == "existing"


def test_real_entry_probe_no_input_or_dom_changes(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    browser = os.environ.get("UI_CLONE_CHROMIUM_PATH") or shutil.which("chromium")
    if not browser or not shutil.which("node") or not (root / "node_modules/playwright-core").exists():
        pytest.skip("installed Chromium and playwright-core required")
    runner = r"""
const fs=require('fs'), {chromium}=require(process.argv[1]);
(async()=>{
 const browser=await chromium.launch({executablePath:process.argv[2]});
 try {
  const page=await browser.newPage({viewport:{width:390,height:844}});
  const script=fs.readFileSync(process.argv[3],'utf8');
  await page.setContent('<main style="height:3000px">Cookies recipe <a href="/buy">Get started</a></main>' +
    '<div hidden><button>Enter</button></div>');
  const ordinary=await page.evaluate(script);
  await page.setContent('<main style="height:3000px">Page</main>'+
    '<div style="position:fixed;bottom:0;width:100%;background:white" class="consent">Analytics cookies '+
    '<button class="deny" onclick="this.remove()">Deny</button><button hidden class="deny">Deny</button>'+
    '<button disabled>Accept</button></div>');
  const html=await page.content();
  const banner=await page.evaluate(script);
  const unchanged=html===await page.content();
  await page.setContent('<main>Story</main><aside style="position:fixed;inset:0">' +
    '<button>Enter without cookies</button></aside>');
  const blocking=await page.evaluate(script);
  const panels=[];
  for(const content of [
    '<section role="region" class="consent" style="position:fixed;inset:25% 15%">Cookies<button>Deny</button></section>',
    '<main style="position:fixed;inset:0"><section style="position:absolute;inset:0"><button>Enter without cookies</button></section></main>',
    '<main style="position:fixed;inset:0"><button>Enter</button></main>',
    '<div role="dialog" style="position:fixed;bottom:0;width:90%;height:10%">Subscribe</div>'
  ]){
    await page.setContent('<body style="overflow:hidden">'+content+'</body>');
    panels.push((await page.evaluate(script)).findings.some(f=>f.blocksView));
  }
  await page.setContent('<div role="dialog" class="consent">Cookies'+
    '<button class="choice">Decline</button><button class="choice alternative">Accept</button>'+
    '<div class="main"><button class="negative">Deny</button></div>'+
    '<div class="settings" hidden><button class="negative">Deny</button></div>'+
    '<button id="conflict" aria-label="Reject">Accept</button></div>');
  const scopedPage=await page.content();
  await page.setContent('<main style="height:3000px">Pagina</main><div style="position:fixed;bottom:0;width:100%" class="rd-cookie-banner">'+
    'Koekje erbij? <a href="#">Weiger</a><a href="#">Accepteer</a><a href="/privacy">Lees meer</a></div>');
  const dutch=await page.evaluate(script);
  await page.setContent('<main style="height:3000px">Page</main><div class="z-19" style="position:fixed;bottom:0;width:100%">We use cookies '+
    '<button type="button"><span aria-hidden="true">\uF623</span> Decline</button></div>');
  const icon=await page.evaluate(script);
  const button=(action,text)=>'<button class="b" data-consent-action="'+action+'">'+text+'</button>';
  await page.setContent('<main style="height:3000px">Page</main><div class="cookie-consent" style="position:fixed;bottom:0;width:100%">We use cookies '+
    button('custom','Customise')+button('reject','Decline All')+button('accept','Accept All')+'</div>');
  const all=await page.evaluate(script);
  await page.setContent(scopedPage);
  const scoped=await page.evaluate(script);
  const resolved=await page.evaluate(rows=>(()=>rows.filter(f=>f.control).map(f=>{
    const matches=document.querySelectorAll(f.selector);
    return [matches.length, matches[0]?.textContent, f.conflictingLabel];
  }))(),scoped.findings);
  await page.setContent('<div role="dialog" style="position:fixed;inset:0"><button id="go">Enter without cookies</button></div>'+
    '<div style="position:fixed;inset:0">Loading</div>');
  const behind=await page.evaluate(script);
  const gates=[];
  for(const [lock,text] of [['hidden','Are you of legal age?'],['auto','Are you of legal age?'],['hidden','Story '.repeat(100)]]){
    await page.setContent('<body style="overflow:'+lock+'"><div style="position:fixed;inset:0"><p>'+text+'</p>'+
      '<div class="action" style="cursor:pointer">Yes</div><div class="action" style="cursor:pointer">No</div></div></body>');
    gates.push((await page.evaluate(script)).findings.map(f=>[f.kind,f.label,f.selector,f.blocksView]));
  }
  await page.setContent('<main style="position:fixed;inset:0"><p>This site requires WebGPU.</p></main>');
  const capability=await page.evaluate(script);
  await page.setContent('<div style="position:fixed;inset:0"><input type=button value="Enter"></div>' +
    '<iframe title="entry"></iframe><div role=tooltip>Information</div>');
  const additional=await page.evaluate(script);
  const probe=fs.readFileSync(process.argv[4],'utf8').replace('/* target options */ {}',
    JSON.stringify({selector:'#subject',dismiss:'#dismiss'}));
  const hero='<style>@keyframes pulse {to{opacity:.7}} #subject {animation:pulse 1s infinite}</style>'+
    '<button id=subject>Read more</button>';
  const checks=[];
  for (const layer of [
    '', '<div role=tooltip style="position:fixed;inset:0;pointer-events:none">tip</div>',
    '<div role=dialog style="position:fixed;inset:0"><button id=dismiss>Deny</button></div>',
    '<div role=dialog style="position:fixed;inset:0"><button id=dismiss aria-label="Accept">Close</button></div>',
    '<form role=dialog style="position:fixed;inset:0"><button id=dismiss>Close</button></form>',
    '<div role=dialog style="position:fixed;bottom:0"><button id=dismiss>Close</button></div>',
  ]) {
    await page.setContent(hero+layer);
    const access=await page.evaluate(probe);
    checks.push([access.state,access.moving]);
  }
  console.log(JSON.stringify({ordinary,banner,dutch,icon,all,unchanged,blocking,panels,resolved,behind,gates,capability,additional,checks}));
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(["node", "-e", runner, str(root / "node_modules/playwright-core"), browser,
                             str(entry_survey.PROBE), str(entry_survey.PROBE.with_name("target-access.js"))],
                            timeout=45, capture_output=True, text=True, check=True)
    (tmp_path / "survey.json").write_text(result.stdout)
    data = json.loads(result.stdout)
    assert data["ordinary"]["findings"] == [] and data["unchanged"]
    initial = dict(data["blocking"], phase="late", atMs=15000)
    free = dict(data["banner"], phase="late", atMs=15000)
    assert entry_survey.plan([initial])["blockingWidths"] == [390]
    assert data["panels"] == [True, True, False, False]
    assert not any(f["blocksView"] for f in data["banner"]["findings"])
    assert data["gates"] == [[["entry", "Yes", "div.action:nth-child(2)", False], ["entry", "No", "div.action:nth-child(3)", False]], [], []]
    assert entry_survey.plan([initial, free])["blockingWidths"] == []
    assert entry_survey.plan([free, dict(initial, phase="sweep", width=768)])["blockingWidths"] == [768]
    assert [f["label"] for f in data["dutch"]["findings"] if f["control"]] == ["Weiger", "Accepteer"]
    iconic = entry_survey.plan([dict(data["icon"], phase="late", atMs=15000)])
    assert [row["option"] for row in iconic["reviewCandidates"]] == ["decline"]
    every = entry_survey.plan([dict(data["all"], phase="late", atMs=15000)])
    assert [(row["option"], row["needsSelector"]) for row in every["reviewCandidates"]] == [("decline", False)]
    assert 'button[data-consent-action="reject"]' in [f["selector"] for f in data["all"]["findings"]]
    buttons = [f for f in data["banner"]["findings"] if f["control"]]
    assert len(buttons) == 2 and all(f["kind"] == "consent" for f in buttons)
    assert buttons[0]["hit"] and buttons[0]["selector"] is None and not buttons[1]["button"]
    assert data["resolved"] == [[1, "Decline", False], [1, "Accept", False],
                                [1, "Deny", False], [1, "Accept", True]]
    entry = next(f for f in data["behind"]["findings"] if f["kind"] == "entry")
    assert not entry["hit"] and entry["privacy"] and entry["selector"] == "#go"
    assert data["capability"]["findings"][0]["kind"] == "capability"
    assert {r["kind"] for r in data["additional"]["findings"]} == {"embedded", "tooltip", "entry"}
    assert data["checks"] == [[state, True] for state in (
        "reachable", "tooltip", "dismiss", "unreviewed", "covered", "reachable",
    )]


@pytest.mark.parametrize(("label", "found"), [
    ("Rejeitar todos", True), ("Alle ablehnen", True), ("Tout refuser", True), ("Rechazar todo", True), ("Rifiuta tutti", True),
    ("Permitir todos", False), ("Alle akzeptieren", False), ("Rejeitar e sair", False),
])
def test_a_decline_button_is_recognized_in_other_languages(label: str, found: bool) -> None:
    first = observation(15000, phase="late")
    first["findings"] = [{"kind": "consent", "label": label, "hit": True, "button": True, "selector": "#no"}]
    assert bool(entry_survey.plan([first])["reviewCandidates"]) is found


def test_first_visit_options_exclude_opt_in_and_preserve_ambiguity() -> None:
    def choice(kind: str, label: str, **kwargs: Any) -> dict[str, Any]:
        return {"kind": kind, "label": label, "hit": True, "button": True, **kwargs}

    first = observation(15000, phase="late")
    first["findings"] = [
        choice("entry", "Enter with analytics cookies", selector="#allow"),
        choice("entry", "Enter without cookies", selector="#skip"),
        choice("consent", "Decline", hit=False),
        choice("consent", "Deny", button=False),
        choice("consent", "DECLINE"),
        choice("consent", "Allow all"),
        choice("consent", "Reject", conflictingLabel=True),
    ]
    result = entry_survey.plan([first, observation(5000, phase="sweep")])
    assert result["reviewCandidates"] == [
        {"option": "enter-without-cookies", "observation": 0, "finding": 1, "needsSelector": False},
        {"option": "decline", "observation": 0, "finding": 4, "needsSelector": True},
    ]
    first["findings"][3].update(control=True, selector="a.no")
    assert entry_survey.decline_links(entry_survey.plan([first])) == ["Deny (a.no)"]
    first["scanLimited"] = True
    assert not entry_survey.plan([first])["reviewCandidates"]
