"""Selector/argv safety regressions for shell helpers (no browser or network)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EXTRACT_DOM = REPO / "skills/visual-debug/scripts/extract-dom.sh"
BATCH_SCROLL = REPO / "skills/visual-debug/scripts/batch-scroll.sh"

SELECTORS = ["md\\:flex", "w-1\\/2", '[href*="?a=1&b=2"]', "[lang|=en]", "it's"]


def _injector_block() -> str:
    text = EXTRACT_DOM.read_text()
    m = re.search(r"python3 -c '\n(.*?)\n' \"\$EXTRACT_JS_SOURCE\" \"\$TARGET\"", text, re.S)
    assert m, "selector injection block not found"
    return m.group(1)


def test_extract_dom_injects_selector_as_json_literal(tmp_path: Path) -> None:
    code = _injector_block()
    src = tmp_path / "x.js"
    src.write_text("(() => document.querySelector(SELECTOR_PLACEHOLDER))()")
    for sel in SELECTORS:
        out = subprocess.run(
            ["python3", "-c", code, str(src), sel], capture_output=True, text=True, check=True
        ).stdout
        import json

        literal = out[len("(() => document.querySelector(") : -len("))()")]
        assert json.loads(literal) == sel


def _validate_fn() -> str:
    text = BATCH_SCROLL.read_text()
    m = re.search(r"^_validate_scroller\(\) \{\n.*?^\}\n", text, re.S | re.M)
    assert m
    return m.group(0)


def test_batch_scroll_validate_scroller_allowlist() -> None:
    fn = _validate_fn()
    cases = {
        "__document__": "__document__",
        "div.js-main": "div.js-main",
        "main#app.lenis": "main#app.lenis",
        "div.a'];alert(1);//": "__document__",
        "div#a:b": "__document__",
    }
    for sel, want in cases.items():
        res = subprocess.run(
            ["bash", "-c", f'{fn}\n_validate_scroller "$1" 2>/dev/null', "_", sel],
            capture_output=True,
            text=True,
        )
        assert res.stdout.strip() == want, (sel, res.stdout)
