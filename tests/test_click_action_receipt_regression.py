"""Regressions for JSON-safe, receipt-verified click transition actions."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VIDEO_COMPARE = REPO / "scripts" / "verify" / "video-transition-compare.sh"


def _write_harness(tmp_path: Path) -> Path:
    script = VIDEO_COMPARE.read_text(encoding="utf-8")
    body = script.split("perform_action() {", 1)[1].split(
        "\n}\n\nparse_record_timing_eval", 1
    )[0]
    harness = tmp_path / "perform-click.sh"
    harness.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "PRE_ACTION_WAIT=0\n"
        "RECORD_DURATION=0\n"
        "VIEW_W=1440; VIEW_H=900\n"
        "target_center_from_rect() { printf '42\\t23\\n'; }\n"
        "restore_visible_target_rect() { return 0; }\n"
        "capture_action_onset() { printf '0.001\\n' > \"$2\"; }\n"
        f"perform_action() {{{body}\n}}\n"
        "perform_action \"$@\"\n",
        encoding="utf-8",
    )
    harness.chmod(0o755)
    return harness


def _write_agent_browser(tmp_path: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    agent = bindir / "agent-browser"
    agent.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "shift 2\n"
        'if [ "$1" = mouse ]; then echo "$*" >> "$ACTION_LOG"; exit 0; fi\n'
        "[ \"$1\" = eval ] || exit 2\n"
        "javascript=$2\n"
        "node -e '\n"
        "const expected = process.env.EXPECTED_SELECTOR;\n"
        "const fail = process.env.ACTION_TARGET_MISSING === \"1\";\n"
        "const syntaxError = process.env.ACTION_SELECTOR_ERROR === \"1\";\n"
        'const fs = require("node:fs");\n'
        "const el = { isConnected: true };\n"
        "global.window = globalThis;\n"
        "if (fs.existsSync(process.env.SAVED_TARGET)) window.__uiCloneVideoClickTarget = el;\n"
        "global.document = {\n"
        "  elementFromPoint(x, y) { return x === 42 && y === 23 ? el : null; },\n"
        "  querySelectorAll(selector) {\n"
        "  if (selector !== expected) throw new Error(`selector changed: ${selector}`);\n"
        "  if (syntaxError) throw new SyntaxError(\"invalid selector\");\n"
        "  return fail ? [] : [el];\n"
        "} };\n"
        "const result = eval(process.argv[1]);\n"
        'if (window.__uiCloneVideoClickTarget === el) fs.writeFileSync(process.env.SAVED_TARGET, "1");\n'
        "console.log(result);\n"
        "' \"$javascript\"\n",
        encoding="utf-8",
    )
    agent.chmod(0o755)
    return bindir


def _run(
    tmp_path: Path, *, missing: bool = False, syntax_error: bool = False
) -> tuple[subprocess.CompletedProcess[str], Path]:
    harness = _write_harness(tmp_path)
    bindir = _write_agent_browser(tmp_path)
    selector = 'button.md\\:block[data-label="Bob\'s \\\\ panel"]'
    target = tmp_path / "target.json"
    target.write_text(json.dumps({"found": True, "matchIndex": 0}), encoding="utf-8")
    receipt = tmp_path / "receipt.json"
    onset = tmp_path / "onset.txt"
    env = os.environ.copy()
    env["PATH"] = f"{bindir}:{env['PATH']}"
    env["EXPECTED_SELECTOR"] = selector
    env["TARGET_MEASURE_SELECTOR"] = selector
    env["ACTION_LOG"] = str(tmp_path / "actions.log")
    env["SAVED_TARGET"] = str(tmp_path / "saved-target")
    env["ACTION_TARGET_MISSING"] = "1" if missing else "0"
    env["ACTION_SELECTOR_ERROR"] = "1" if syntax_error else "0"
    proc = subprocess.run(
        [str(harness), "session", f"click:{selector}", str(target), str(receipt), str(onset)],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
    )
    return proc, receipt


def test_escaped_tailwind_selector_roundtrips_and_writes_verified_receipt(
    tmp_path: Path,
) -> None:
    proc, receipt = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(receipt.read_text(encoding="utf-8"))
    assert payload["found"] is True
    assert payload["clicked"] is True
    assert payload["dispatch"] == "pointer"
    assert (tmp_path / "actions.log").read_text().splitlines() == [
        "mouse move 42 23", "mouse down left", "mouse up left",
    ]
    assert payload["selector"] == 'button.md\\:block[data-label="Bob\'s \\\\ panel"]'
    assert payload["matchIndex"] == 0


def test_missing_click_target_is_unmeasurable_never_a_success(
    tmp_path: Path,
) -> None:
    proc, receipt = _run(tmp_path, missing=True)
    assert not (tmp_path / "actions.log").exists()
    assert proc.returncode == 2
    assert "UNMEASURABLE: click action did not verify the intended target" in proc.stdout
    payload = json.loads(receipt.read_text(encoding="utf-8"))
    assert payload["found"] is False
    assert payload["clicked"] is False


def test_selector_syntax_error_is_unmeasurable_never_a_success(tmp_path: Path) -> None:
    proc, receipt = _run(tmp_path, syntax_error=True)
    assert not (tmp_path / "actions.log").exists()
    assert proc.returncode == 2
    assert "UNMEASURABLE: click action did not verify the intended target" in proc.stdout
    payload = json.loads(receipt.read_text(encoding="utf-8"))
    assert payload["found"] is False
    assert payload["clicked"] is False
    assert "SyntaxError: invalid selector" in payload["error"]
