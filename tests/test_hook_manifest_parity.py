"""Cross-host contract for the slim default-flow hook surface."""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / "hooks" / "hooks.json"
CODEX = ROOT / "hooks" / "codex-hooks.json"
CODEX_PLUGIN = ROOT / ".codex-plugin" / "plugin.json"

EXPECTED_ROUTES = {
    "PreToolUse": ["pre_bash"],
    "PostToolUse": ["devtools_errors"],
    "Stop": ["default_done"],
}
_SHIM_ROUTE_RE = re.compile(r"/hooks/shim\.sh\"?\s+ui_clone\.hooks\.([\w.]+)")


def _load(path: Path) -> dict:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _routes(manifest: dict) -> dict[str, list[str]]:
    routes: dict[str, list[str]] = {}
    for event, entries in manifest["hooks"].items():
        modules: list[str] = []
        for entry in entries:
            for hook in entry.get("hooks", []):
                match = _SHIM_ROUTE_RE.search(hook.get("command", ""))
                if match:
                    modules.append(match.group(1))
        routes[event] = modules
    return routes


def test_manifests_route_only_the_default_hooks() -> None:
    assert _routes(_load(CLAUDE)) == EXPECTED_ROUTES
    assert _routes(_load(CODEX)) == EXPECTED_ROUTES


def test_routed_modules_import() -> None:
    for module in {name for names in EXPECTED_ROUTES.values() for name in names}:
        importlib.import_module(f"ui_clone.hooks.{module}")


def test_removed_strict_hooks_are_not_routed() -> None:
    text = CLAUDE.read_text() + CODEX.read_text()
    for removed in (
        "section_gate",
        "post_verify",
        "claude_continuation",
        "session_resume",
        "pre_generate",
    ):
        assert f"ui_clone.hooks.{removed}" not in text


def test_matchers_cover_host_bash_vocabulary() -> None:
    claude = _load(CLAUDE)["hooks"]
    codex = _load(CODEX)["hooks"]
    assert claude["PreToolUse"][0]["matcher"] == "Bash"
    assert claude["PostToolUse"][0]["matcher"] == "Bash"
    assert codex["PreToolUse"][0]["matcher"] == "Bash|exec_command"
    assert codex["PostToolUse"][0]["matcher"] == "Bash|exec_command"


def test_codex_plugin_remains_skills_only() -> None:
    plugin = _load(CODEX_PLUGIN)
    assert _load((ROOT / plugin["hooks"]).resolve()) == {"hooks": {}}
