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
    for value in candidates:
        if isinstance(value, str) and value:
            return value
        if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            return shlex.join(value)
    return ""


def _shell_tokens(cmd: str) -> list[str]:
    try:
        # Keep ), ;, | and & apart from the word before them, as the shell does.
        lexer = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return cmd.split()


def _module_args(tokens: list[str], module: str) -> list[str] | None:
    for index, token in enumerate(tokens[:-1]):
        if token == "-m" and tokens[index + 1] == module:
            return tokens[index + 2 :]
    return None


_CLI_NAMES = frozenset({"ui-clone", "ui-clone-cli"})
_FAST_SUBCOMMANDS = frozenset({"recon", "qa", "gpu", "repair-plan"})


def fast_invocation_args(tokens: list[str]) -> list[str] | None:
    """Return args after ``ui_clone.fast`` for any supported entry point.

    Recognizes ``python -m ui_clone.fast``, ``node bin/ui-clone [fast]``,
    ``npx ui-clone-cli [fast]`` and a bare ``ui-clone [fast]``.
    """
    args = _module_args(tokens, "ui_clone.fast")
    if args is not None:
        return args
    for index, token in enumerate(tokens):
        name = token.rsplit("/", 1)[-1]
        if ("/" + token).endswith("/ui-reverse-engineering/scripts/ui-clone.mjs"):
            name = "ui-clone"
        if name.startswith("ui-clone-cli@"):
            name = "ui-clone-cli"
        if name not in _CLI_NAMES:
            continue
        rest = tokens[index + 1 :]
        if rest and rest[0] == "fast":
            rest = rest[1:]
        if rest and rest[0] in _FAST_SUBCOMMANDS:
            return rest
    return None


def _flag_value(tokens: list[str], flag: str) -> str | None:
    prefix = f"{flag}="
    for index, token in enumerate(tokens):
        if token == flag and index + 1 < len(tokens):
            return tokens[index + 1]
        if token.startswith(prefix):
            return token[len(prefix) :]
    return None


def _positionals(tokens: list[str]) -> list[str]:
    """Drop ``--flag value`` / ``--flag=value`` pairs; every fast option takes a value."""
    out: list[str] = []
    skip = False
    for token in tokens:
        if skip:
            skip = False
            continue
        if token.startswith("--"):
            skip = "=" not in token
            continue
        out.append(token)
    return out


_FAST_COMPONENT_INDEX = {"recon": 1, "qa": 2, "gpu": 1, "repair-plan": 2}
_COMPONENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _valid_component(component: str) -> bool:
    return (
        bool(_COMPONENT_RE.match(component))
        and ".." not in component
        and "/" not in component
        and "\\" not in component
    )


def target_ref_dir_for_ui_re_command(
    cmd: str, project_root: Path, cwd: Path | None = None
) -> Path | None:
    """Resolve the ref targeted by a fast ``recon|qa|gpu|repair-plan`` command."""
    args = fast_invocation_args(_shell_tokens(cmd))
    if not args:
        return None
    index = _FAST_COMPONENT_INDEX.get(args[0])
    rest = args[1:]
    positionals = _positionals(rest)
    if index is None or len(positionals) <= index:
        return None
    component = positionals[index]
    ref_root = _flag_value(rest, "--ref-root") or "tmp/ref"
    if not _valid_component(component) or any(
        char in value for value in (component, ref_root) for char in "$`"
    ):
        return None
    root = Path(ref_root).expanduser()
    if not root.is_absolute():
        base = project_root
        if cwd is not None:
            try:
                cwd.resolve().relative_to(project_root.resolve())
            except (OSError, RuntimeError, ValueError):
                pass
            else:
                base = cwd
        root = base / root
        try:
            root.resolve().relative_to(project_root.resolve())
        except (OSError, RuntimeError, ValueError):
            return None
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
_HEREDOC_BODY_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2(?=\s|$)", re.DOTALL)
_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")


def sanitize_command_for_deny(cmd: str) -> str:
    previous = ""
    while previous != cmd:
        previous = cmd
        cmd = _HEREDOC_BODY_RE.sub(" ", cmd, count=1)
    return _QUOTED_RE.sub("''", cmd)
