"""A recorded cover never authorizes a click in a new browser by itself."""

import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import entry_step, repair_plan, scroll_entry

URLS = {"ref": "https://ref.test/", "impl": "http://127.0.0.1:3190/"}
SELECTOR = 'button[data-name="enter"]'


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_live_entry_probe_rejects_unsafe_or_invisible_controls() -> None:
    cases = [
        ("<button>Open</button>", "button"),
        ("<button hidden>Open</button>", "absent"),
        ("<button style='opacity:0'>Open</button>", "blocked"),
        ("<div style='opacity:0'><button>Open</button></div>", "blocked"),
        ("<button hidden>Old</button><button>Open</button>", "blocked"),
        ("<fieldset disabled><button>Open</button></fieldset>", "blocked"),
        ("<div inert><button>Open</button></div>", "blocked"),
        ("<button aria-disabled='true'>Open</button>", "blocked"),
        ("<form><button>Submit</button></form>", "blocked"),
        ("<button>Open</button><div style='position:fixed;inset:0'></div>", "blocked"),
        ("<div class=button style='cursor:pointer'>Yes</div>", "button"),
        ("<div class=button>Yes</div>", "blocked"),
        ("<a href='/x'><b class=button style='cursor:pointer'>Buy</b></a>", "blocked"),
        ("<form><div class=button style='cursor:pointer'>Send</div></form>", "blocked"),
        ("<div class=button style='cursor:pointer;opacity:0'>Yes</div>", "blocked"),
        ("<canvas style='position:fixed;inset:0;pointer-events:none'></canvas><div class=button style='position:relative;width:60px;cursor:pointer;opacity:0'>Yes</div>", "button"),
    ]
    program = """
const {chromium} = require('playwright-core');
(async () => {
  const browser = await chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
  try {
    const page = await browser.newPage();
    const states = [];
    for (const html of JSON.parse(process.argv[1])) {
      await page.setContent(html);
      states.push((await page.evaluate(process.argv[2])).state);
    }
    console.log(JSON.stringify(states));
  } finally {
    await browser.close();
  }
})();
"""
    probe = entry_step._PROBE.replace("SELECTOR", json.dumps("button, .button"))
    output = subprocess.check_output(
        ["node", "-e", program, json.dumps([html for html, _ in cases]), probe],
        cwd=Path(__file__).resolve().parents[1],
        timeout=45,
    )
    assert json.loads(output) == [expected for _, expected in cases]


def _report(tmp_path: Path, active: bool = True) -> Path:
    path = tmp_path / "fast-qa.json"
    state = "button" if active else "absent"
    entry = {
        "name": "entry-button",
        "selector": SELECTOR,
        "before": {k: {"state": state, "url": v} for k, v in URLS.items()},
        "activated": active,
        "pass": True,
        "status": "pass",
    }
    path.write_text(
        json.dumps(
            {
                "refUrl": URLS["ref"],
                "implUrl": URLS["impl"],
                "scope": {"entrySelector": SELECTOR, "artifactRoot": "qa-attempts/one"},
                "widths": {"1440": {"width": 1440, "checks": [entry]}},
            }
        )
    )
    return path


def _plan(path: Path) -> dict[str, Any]:
    return scroll_entry.plan(path, SELECTOR, URLS["ref"], URLS["impl"], "1440")


@pytest.mark.parametrize("side", ["ref", "impl", "refcal"])
@pytest.mark.parametrize("active", [True, False])
def test_replay_new_visit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: str, active: bool
) -> None:
    path = _report(tmp_path, active)
    url = URLS["impl" if side == "impl" else "ref"]
    clicked: list[tuple[Any, ...]] = []

    def activate(*args: Any) -> bool:
        clicked.append(args)
        return True

    monkeypatch.setattr(
        entry_step, "_state", lambda *_: {"url": url, "state": "button" if active else "absent"}
    )
    monkeypatch.setattr(entry_step, "_activate", activate)
    dest = tmp_path / side
    scroll_entry.replay("session", side, dest, SELECTOR, _plan(path))
    assert clicked == ([("session", SELECTOR, url, dest)] if active else [])
    assert json.loads((dest / "entry.json").read_text())["activated"] is active


@pytest.mark.parametrize("bad", ["blocked", "absent", "redirect", "stuck"])
def test_wrong_live_page_cannot_yield_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    state = {"url": URLS["ref"], "state": "button"}
    if bad == "redirect":
        state["url"] += "elsewhere"
    elif bad != "stuck":
        state["state"] = bad
    monkeypatch.setattr(entry_step, "_state", lambda *_: state)
    clicks: list[tuple[Any, ...]] = []

    def activate(*args: Any) -> bool:
        clicks.append(args)
        return False

    monkeypatch.setattr(entry_step, "_activate", activate)
    with pytest.raises(ValueError):
        scroll_entry.replay("r", "ref", tmp_path, SELECTOR, _plan(_report(tmp_path)))
    assert len(clicks) == int(bad == "stuck")
    assert not (tmp_path / "entry.json").exists()


def test_explicit_button_and_both_urls_required(tmp_path: Path) -> None:
    path = _report(tmp_path)
    for selector in ("", ".other", "--help", "  -x"):
        with pytest.raises(ValueError):
            scroll_entry.plan(path, selector, URLS["ref"], URLS["impl"], "1440")
    with pytest.raises(ValueError):
        scroll_entry.plan(path, SELECTOR, URLS["ref"], "http://unexpected.test/", "1440")
    assert scroll_entry.plan(None, "", URLS["ref"], URLS["impl"], "1440") == {}
    assert scroll_entry.plan(None, SELECTOR, URLS["ref"], URLS["impl"], "1440")["state"] == "button"


@pytest.mark.parametrize(
    "change", ["asymmetric", "ambiguous", "unknown", "unmeasurable", "selector", "width", "attempt"]
)
def test_reject_unsupported_entry_rows(tmp_path: Path, change: str) -> None:
    path = _report(tmp_path)
    data = json.loads(path.read_text())
    checks = data["widths"]["1440"]["checks"]
    row = checks[0]
    if change == "asymmetric":
        row["before"]["impl"]["state"] = "absent"
    elif change == "ambiguous":
        checks.append(row)
    elif change == "selector":
        row["selector"] = ".another"
    elif change == "width":
        data["widths"]["1440"]["width"] = 390
    elif change == "attempt":
        data["scope"]["artifactRoot"] = ""
    else:
        row["status"] = change
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        _plan(path)


def test_trajectory_cannot_open_a_gated_page_without_explicit_selector(tmp_path: Path) -> None:
    _report(tmp_path)
    root = Path(__file__).resolve().parents[1]
    script = root / "skills/visual-debug/scripts/transition-trajectory-compare.sh"
    for command in ("agent-browser", "magick"):
        stub = tmp_path / command
        stub.write_text('#!/bin/sh\necho "$@" >> "$CALLS"\nexit 1\n')
        stub.chmod(0o755)
    calls = tmp_path / "calls"
    env = dict(
        os.environ,
        CALLS=str(calls),
        VIEW_W="1440",
        UI_CLONE_ENTRY_SELECTOR="",
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
    )
    proc = subprocess.run(
        ["bash", str(script), *URLS.values(), "test", str(tmp_path)],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert proc.returncode == 2
    assert "UNMEASURABLE" in proc.stderr and "UI_CLONE_ENTRY_SELECTOR" in proc.stderr
    assert not calls.exists() or all(
        line.endswith(" close") for line in calls.read_text().splitlines()
    )


def test_changed_qa_attempt_cannot_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _report(tmp_path)
    args = [str(path), *URLS.values(), "1440"]
    monkeypatch.setenv("UI_CLONE_ENTRY_SELECTOR", SELECTOR)
    assert scroll_entry.main(args) == 0
    key = capsys.readouterr().out.strip()
    assert len(key) == 64
    path.write_text(path.read_text().replace("attempts/one", "attempts/two"))
    monkeypatch.setattr(entry_step, "_state", lambda *_: pytest.fail("must not use browser"))
    assert scroll_entry.main([*args, key, "r", "ref", str(tmp_path)]) == 2
    assert "UNMEASURABLE" in capsys.readouterr().err


def test_repair_quotes_gate_and_preserves_explicit_view() -> None:
    args = {"scope": {"entrySelector": SELECTOR}}
    cmd = "VIEW_W=1280 bash video-motion-compare.sh"
    issue = {"rerunCommand": cmd}
    repair_plan._scope_motion_rerun(issue, args)
    repair_plan._scope_motion_rerun(issue, args)
    assert shlex.split(issue["rerunCommand"]) == [
        "UI_CLONE_ENTRY_SELECTOR=" + SELECTOR,
        *cmd.split(),
    ]
    issue = {"rerunCommand": "bash hover-state-compare.sh"}
    repair_plan._scope_motion_rerun(issue, args)
    assert "ENTRY_SELECTOR" not in issue["rerunCommand"]
