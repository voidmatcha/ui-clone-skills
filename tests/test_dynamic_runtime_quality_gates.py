from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "visual-debug" / "scripts"


def _make_agent_browser_stub(bin_dir: Path, probe_json: str) -> dict[str, str]:
    """Write a fake `agent-browser` that emits `probe_json` for the eval
    subcommand and no-ops everything else. Returns an env dict with the stub
    on PATH so blank-viewport-check.sh runs end-to-end offline.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    stub = bin_dir / "agent-browser"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'for a in "$@"; do\n'
        '  if [ "$a" = "eval" ]; then\n'
        f"    cat <<'JSON'\n{probe_json}\nJSON\n"
        "    exit 0\n"
        "  fi\n"
        "done\n"
        "exit 0\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return env


def test_blank_viewport_check_fails_body_opacity_zero_with_dom(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    probe = {
        "url": "http://localhost:5173",
        "rootStates": [
            {
                "selector": "html",
                "present": True,
                "display": "block",
                "visibility": "visible",
                "opacity": 1,
            },
            {
                "selector": "body",
                "present": True,
                "display": "block",
                "visibility": "visible",
                "opacity": 0,
            },
            {
                "selector": "#root",
                "present": True,
                "display": "block",
                "visibility": "visible",
                "opacity": 1,
            },
        ],
        "topLevelHidden": [{"selector": "body", "kind": "opacity-zero", "value": 0}],
        "domNodeCount": 120,
        "rawTextNodes": 28,
        "rawTextChars": 640,
        "visibleTextNodes": 0,
        "visibleTextChars": 0,
        "paintableElements": 0,
        "invisibleTextSamples": [
            {"text": "BRAND", "reason": "ancestor-opacity-zero", "chain": ["body"]}
        ],
    }
    env = _make_agent_browser_stub(tmp_path / "bin", json.dumps(probe))

    proc = subprocess.run(
        [
            "bash",
            str(SCRIPTS / "blank-viewport-check.sh"),
            "blank-test",
            "http://localhost:5173",
            str(ref),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert proc.returncode == 1, proc.stdout + proc.stderr
    artifact = json.loads((ref / "blank-viewport.json").read_text(encoding="utf-8"))
    assert artifact["status"] == "fail"
    kinds = {r["kind"] for r in artifact["reasons"]}
    assert "top-level-hidden-with-dom" in kinds
    assert "all-text-invisible" in kinds


def test_blank_viewport_check_passes_visible_first_paint(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    probe = {
        "url": "http://localhost:5173",
        "rootStates": [
            {
                "selector": "body",
                "present": True,
                "display": "block",
                "visibility": "visible",
                "opacity": 1,
            },
            {
                "selector": "#root",
                "present": True,
                "display": "block",
                "visibility": "visible",
                "opacity": 1,
            },
        ],
        "topLevelHidden": [],
        "domNodeCount": 120,
        "rawTextNodes": 28,
        "rawTextChars": 640,
        "visibleTextNodes": 24,
        "visibleTextChars": 520,
        "paintableElements": 35,
        "paintableSamples": [{"tag": "main", "areaRatio": 0.8}],
    }
    env = _make_agent_browser_stub(tmp_path / "bin", json.dumps(probe))

    proc = subprocess.run(
        [
            "bash",
            str(SCRIPTS / "blank-viewport-check.sh"),
            "blank-pass",
            "http://localhost:5173",
            str(ref),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    artifact = json.loads((ref / "blank-viewport.json").read_text(encoding="utf-8"))
    assert artifact["status"] == "pass"
    assert artifact["reasons"] == []
