from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "extract" / "extract-hover-css-rules.sh"


def _write_fake_agent_browser(bin_dir: Path, body: str) -> None:
    fake = bin_dir / "agent-browser"
    fake.write_text(body, encoding="utf-8")
    fake.chmod(0o755)


def test_extract_hover_css_rules_timeout_falls_back_to_downloaded_css(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    css_dir = ref / "css"
    css_dir.mkdir(parents=True)
    (css_dir / "app.css").write_text(
        """
        @media (min-width: 800px) {
          .card:hover .title, .cta:hover { transform: translateY(-4px); opacity: .9; }
        }
        .field:-webkit-autofill:hover { color: red; }
        """,
        encoding="utf-8",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_agent_browser(
        bin_dir,
        '#!/usr/bin/env bash\nif [ "$3" = "eval" ]; then sleep 2; fi\nexit 0\n',
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["UI_CLONE_HOVER_CSS_TIMEOUT"] = "0.1"
    env["UI_CLONE_HOVER_CSS_OPEN"] = "0"

    proc = subprocess.run(
        ["bash", str(SCRIPT), "sess", str(ref)],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=10,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads((ref / "hover-css-rules.json").read_text())
    assert payload["status"] == "pass"
    assert payload["diagnostics"]["liveCssom"]["eval"]["status"] == "timeout"
    assert payload["count"] == 2
    selectors = {rule["selector"] for rule in payload["rules"]}
    assert selectors == {".card:hover .title", ".cta:hover"}
    assert all(rule["source"] == "downloaded-css-fallback" for rule in payload["rules"])


def test_activation_is_the_element_under_the_pointer(tmp_path: Path) -> None:
    expected = {
        ".card:hover .title": ".card",
        r".hover\:lit:hover": r".hover\:lit",
        "a:active, a:hover": "a",
        ".button:is(:hover, :focus-visible)": ".button",
        ".button:is(.on, .off:hover) span": ".button:is(.off)",
        ".menu:has(.item:hover) .item": ".menu .item",
        '.footer:has([data-x="b"] .button:is(:hover, :focus)) p': '.footer [data-x="b"] .button',
        ".item:not(:hover)": "",
        ".item:not(:hover), .item:hover": ".item",
    }
    css = tmp_path / "ref" / "css"
    css.mkdir(parents=True)
    source = SCRIPT.read_text(encoding="utf-8").split("<<'PY'\n", 1)[1].rsplit("\nPY\n", 1)[0]
    module: dict[str, Any] = {"__name__": "extractor"}
    old, sys.argv = sys.argv, ["x", "s", str(tmp_path / "ref"), "", "1"]
    try:
        exec(compile(source, str(SCRIPT), "exec"), module)  # noqa: S102 - the script keeps its Python inline
    finally:
        sys.argv = old
    assert {selector: module["_hover_activation"](selector) for selector in expected} == expected


def test_extract_hover_css_rules_accepts_live_cssom_envelope(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    live_payload = {
        "data": {
            "result": {
                "rules": [
                    {
                        "selector": ".flatpickr:hover",
                        "css": ".flatpickr:hover { opacity: .8; }",
                        "activationVisible": False,
                        "source": "live-cssom",
                    },
                    {
                        "selector": ".nav:hover",
                        "css": ".nav:hover { opacity: .8; }",
                        "declarations": "opacity: .8",
                        "activationVisible": True,
                        "source": "live-cssom",
                    }
                ]
            }
        }
    }
    _write_fake_agent_browser(
        bin_dir,
        "#!/usr/bin/env bash\n"
        'if [ "$3" = "eval" ]; then\n'
        f"  printf '%s\\n' '{json.dumps(live_payload)}'\n"
        "fi\n",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["UI_CLONE_HOVER_CSS_OPEN"] = "0"

    proc = subprocess.run(
        ["bash", str(SCRIPT), "sess", str(ref)],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=10,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads((ref / "hover-css-rules.json").read_text())
    assert payload["status"] == "pass"
    assert payload["count"] == 2
    assert payload["rules"][0]["selector"] == ".nav:hover"
    assert payload["rules"][1]["selector"] == ".flatpickr:hover"
    assert payload["derivedFrom"] == ["live-cssom"]


def test_live_cssom_keeps_style_rules_with_empty_nested_css_rules() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is required to execute the live CSSOM probe")
    script = SCRIPT.read_text(encoding="utf-8")
    match = re.search(r'LIVE_JS = r"""\n(.*?)\n"""', script, re.DOTALL)
    assert match is not None
    probe = match.group(1)
    harness = """
const style = {0: 'opacity', length: 1, getPropertyValue: () => '.8'};
const document = {querySelectorAll: selector => selector === '.nav' ? [{getBoundingClientRect: () => ({width: 10, height: 10})}] : [], styleSheets: [{cssRules: [
  {selectorText: '.nav:hover', cssText: '.nav:hover {opacity:.8}', style, cssRules: []},
  {conditionText: '(min-width: 800px)', cssRules: [
    {selectorText: '.card:hover', cssText: '.card:hover {opacity:.8}', style, cssRules: []}
  ]}
]}]};
const location = {href: 'https://example.test/'};
const getComputedStyle = () => ({display: 'block', visibility: 'visible'});
"""
    proc = subprocess.run(
        ["node", "-e", harness + "\nprocess.stdout.write(JSON.stringify(" + probe + "));"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert [row["selector"] for row in payload["rules"]] == [
        ".nav:hover",
        ".card:hover",
    ]
    assert payload["rules"][1]["context"] == ["(min-width: 800px)"]
    assert payload["rules"][0]["activationVisible"] is True
    assert payload["rules"][1]["activationVisible"] is False


def test_live_hover_discovery_marks_hidden_developer_controls() -> None:
    """A missing clone dev panel must not become a visible hover obligation."""
    if shutil.which("node") is None:
        pytest.skip("node is required to execute the live CSSOM probe")
    match = re.search(r'LIVE_JS = r"""\n(.*?)\n"""', SCRIPT.read_text(), re.DOTALL)
    assert match is not None
    harness = """
const style = {0: 'opacity', length: 1, getPropertyValue: () => '.8'};
const selectors = ['#tests-drawer', '.tp-dfwv', '.controls button', '.nav', '.missing'];
const elements = selectors.slice(0, 4).map((selector, index) => ({
  getBoundingClientRect: () => ({width: index === 0 ? 0 : 20, height: 20}),
  checkVisibility: () => index !== 1,
  style: {display: 'block', visibility: index === 2 ? 'hidden' : 'visible'}
}));
const document = {
  querySelectorAll: selector => elements[selectors.indexOf(selector)] ? [elements[selectors.indexOf(selector)]] : [],
  styleSheets: [{cssRules: selectors.map(selector => ({selectorText: selector + ':hover', style}))}]
};
const location = {href: 'https://example.test/'};
const getComputedStyle = element => element.style;
"""
    proc = subprocess.run(
        ["node", "-e", harness + "\nprocess.stdout.write(JSON.stringify(" + match.group(1) + "));"],
        capture_output=True, text=True, timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout)["rules"]
    assert [row["activationState"] for row in rows] == ["hidden", "hidden", "hidden", "visible", "absent"]
    assert [row["activationVisible"] for row in rows] == [False, False, False, True, False]
