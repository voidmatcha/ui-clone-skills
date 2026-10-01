"""Regressions for unique click-capture selectors, IDs, files, and effects."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "extract" / "capture-click.sh"


def _fake_agent_browser(tmp_path: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    agent = bindir / "agent-browser"
    candidates = {
        "candidates": [
            {
                "id": "shared-button",
                "name": "First",
                "selector": "section:nth-of-type(1) > button.action:nth-of-type(1)",
                "selectorMatchCount": 1,
                "triggerType": "click-action",
            },
            {
                "id": "shared-button",
                "name": "Second",
                "selector": "section:nth-of-type(2) > button.action:nth-of-type(1)",
                "selectorMatchCount": 1,
                "triggerType": "click-action",
            },
        ],
        "candidatesFound": 2,
        "candidatesCappedAt": 25,
    }
    agent.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f"state={str(state)!r}\n"
        "shift 2\n"
        "cmd=$1\n"
        "shift || true\n"
        "case \"$cmd\" in\n"
        "open) printf '%s' \"$1\" > \"$state/url\"; : > \"$state/clicked\" ;;\n"
        "eval)\n"
        "  count=$(cat \"$state/evals\" 2>/dev/null || echo 0)\n"
        "  count=$((count + 1)); printf '%s' \"$count\" > \"$state/evals\"\n"
        f"  if [ \"$count\" = 1 ]; then printf '%s\\n' {json.dumps(candidates)!r};\n"
        "  else\n"
        "    clicked=$(cat \"$state/clicked\")\n"
        "    if [[ \"$clicked\" == section:nth-of-type\\(1\\)* ]]; then hash=201; text=21;\n"
        "    elif [[ \"$clicked\" == section:nth-of-type\\(2\\)* ]]; then hash=202; text=22;\n"
        "    else hash=100; text=10; fi\n"
        "    printf '{\"url\":\"https://example.test/\",\"bodyClass\":\"\",\"htmlClass\":\"\",\"domHash\":%s,\"domLength\":100,\"visibleTextHash\":%s}\\n' \"$hash\" \"$text\"\n"
        "  fi ;;\n"
        "click) printf '%s' \"$1\" > \"$state/clicked\" ;;\n"
        "get) cat \"$state/url\" ;;\n"
        "wait|close|back) : ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    agent.chmod(0o755)
    return bindir


def test_identical_local_buttons_keep_unique_manifest_entries_and_effect_files(
    tmp_path: Path,
) -> None:
    bindir = _fake_agent_browser(tmp_path)
    ref = tmp_path / "ref"
    env = os.environ.copy()
    env["PATH"] = f"{bindir}:{env['PATH']}"
    proc = subprocess.run(
        [str(SCRIPT), "https://example.test/", "unique", str(ref)],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    click_dir = ref / "states" / "click"
    manifest = json.loads((click_dir / "manifest.json").read_text(encoding="utf-8"))
    entries = manifest["entries"]
    assert len(entries) == 2
    assert len({entry["selector"] for entry in entries}) == 2
    assert len({entry["id"] for entry in entries}) == 2
    assert len({entry["file"] for entry in entries}) == 2

    effects = [
        json.loads((click_dir / entry["file"]).read_text(encoding="utf-8"))
        for entry in entries
    ]
    assert {effect["domMutation"]["domHashAfter"] for effect in effects} == {201, 202}
    assert all(effect["domMutation"]["changed"] for effect in effects)
