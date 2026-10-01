"""State-free helpers shared by the default clone-flow hooks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

UTC = UTC


def find_project_root() -> Path:
    """Resolve the closest project root that owns ``tmp/ref``."""
    cwd = Path.cwd().resolve()
    raw_root = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if raw_root:
        try:
            env_root = Path(raw_root).resolve()
            cwd.relative_to(env_root)
        except (OSError, RuntimeError, ValueError):
            env_root = Path(raw_root)
        else:
            current = cwd
            while True:
                if (current / "tmp" / "ref").is_dir():
                    return current
                if current == env_root or current == current.parent:
                    break
                current = current.parent
        if env_root.is_dir():
            return env_root
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return cwd


def load_json_safe(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def extract_tool_command(data: dict[str, Any]) -> str:
    tool_input = data.get("tool_input")
    candidates = [
        tool_input.get("command") if isinstance(tool_input, dict) else None,
        tool_input.get("cmd") if isinstance(tool_input, dict) else None,
        data.get("command"),
        data.get("cmd"),
    ]
    return next((value for value in candidates if isinstance(value, str) and value), "")


def _shell_tokens(cmd: str) -> list[str]:
    try:
        return shlex.split(cmd)
    except ValueError:
        return cmd.split()


def _module_args(tokens: list[str], module: str) -> list[str] | None:
    for index, token in enumerate(tokens[:-1]):
        if token == "-m" and tokens[index + 1] == module:
            return tokens[index + 2 :]
    return None


def _flag_value(tokens: list[str], flag: str) -> str | None:
    prefix = f"{flag}="
    for index, token in enumerate(tokens):
        if token == flag and index + 1 < len(tokens):
            return tokens[index + 1]
        if token.startswith(prefix):
            return token[len(prefix) :]
    return None


_FAST_COMPONENT_INDEX = {"recon": 1, "qa": 2}


def target_ref_dir_for_ui_re_command(
    cmd: str, project_root: Path, cwd: Path | None = None
) -> Path | None:
    """Resolve the ref targeted by ``python -m ui_clone.fast recon|qa``."""
    del cwd  # reserved for parity with callers; --ref-root owns resolution.
    args = _module_args(_shell_tokens(cmd), "ui_clone.fast")
    if not args:
        return None
    index = _FAST_COMPONENT_INDEX.get(args[0])
    rest = args[1:]
    if index is None or len(rest) <= index:
        return None
    component = rest[index]
    ref_root = _flag_value(rest, "--ref-root") or "tmp/ref"
    if (
        not component
        or component.startswith("-")
        or "/" in component
        or any(char in value for value in (component, ref_root) for char in "$`")
    ):
        return None
    root = Path(ref_root).expanduser()
    if not root.is_absolute():
        root = project_root / root
    return root / component


def session_id_from_payload(data: dict[str, Any] | None = None) -> str:
    if isinstance(data, dict):
        for key in ("session_id", "sessionId"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


_SESSION_DIR = ".ui-re-sessions"


def _session_marker(ref_dir: Path, session_id: str) -> Path:
    digest = hashlib.sha256(session_id.encode()).hexdigest()
    return ref_dir / _SESSION_DIR / f"{digest}.json"


def mark_ref_session(ref_dir: Path, session_id: str, *, source: str) -> None:
    if not session_id.strip():
        return
    marker = _session_marker(ref_dir, session_id.strip())
    payload = {
        "session_id": session_id.strip(),
        "source": source,
        "updatedAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass


def ref_touched_by_session(ref_dir: Path, session_id: str) -> bool:
    return bool(session_id.strip()) and _session_marker(ref_dir, session_id.strip()).is_file()


def ref_has_session_markers(ref_dir: Path) -> bool:
    marker_dir = ref_dir / _SESSION_DIR
    try:
        return marker_dir.is_dir() and any(path.is_file() for path in marker_dir.iterdir())
    except OSError:
        return False


def should_enforce_ref_for_session(ref_dir: Path, session_id: str) -> bool:
    if os.environ.get("UI_RE_ENFORCE_UNOWNED_ACTIVE", "").strip() == "1":
        return True
    if session_id.strip():
        return ref_touched_by_session(ref_dir, session_id)
    return not ref_has_session_markers(ref_dir)


def is_default_mode_ref(ref_dir: Path | None) -> bool:
    return ref_dir is not None and (ref_dir / "recon.json").is_file()


def find_ref_dir(search_root: Path) -> Path | None:
    """Return the newest ref produced by the default recon flow."""
    if not search_root.is_dir():
        return None
    found: list[tuple[float, Path]] = []
    for directory in search_root.iterdir():
        recon = directory / "recon.json"
        if directory.is_dir() and recon.is_file():
            try:
                found.append((recon.stat().st_mtime, directory))
            except OSError:
                pass
    if not found:
        return None
    return max(found, key=lambda item: item[0])[1]


CMD_POSITION_PREFIX = r"(?:^|[\n;&|(]\s*|&&\s*|\|\|\s*|\bxargs\s+)(?:(?:\w+=\S*|env)\s+)*"
CMD_WRAPPED_POSITION_PREFIX = (
    r"(?:" + CMD_POSITION_PREFIX + r"|`\s*)"
    r"(?:(?:\{|!|(?:if|then|do|else|elif|while|until)(?=\s))\s*)*"
    r"(?:(?:\w+=\S*|env)\s+)*"
    r"(?:\\?(?:command|builtin|exec|sudo|nice|time|nohup)\s+(?:-\S+\s+(?:\d+\s+)?)*)*\\?"
)
_HEREDOC_BODY_RE = re.compile(
    r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2(?=\s|$)", re.DOTALL
)
_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")


def sanitize_command_for_deny(cmd: str) -> str:
    previous = ""
    while previous != cmd:
        previous = cmd
        cmd = _HEREDOC_BODY_RE.sub(" ", cmd, count=1)
    return _QUOTED_RE.sub("''", cmd)
