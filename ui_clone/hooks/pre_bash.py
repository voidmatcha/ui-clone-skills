"""PreToolUse Bash hook for the default clone flow.

The hook has three deliberately small responsibilities:

* associate clone-intent ``ui_clone.fast recon`` and all ``ui_clone.fast qa``
  commands with the current host session;
* remember the implementation root used by fast QA for freshness checks; and
* deny commit/push/PR declarations while that session's fast QA is not clean.

It does not enforce pipeline ordering or inspect implementation writes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from ui_clone.hooks import default_done
from ui_clone.hooks._default import (
    _flag_value,
    _module_args,
    _shell_tokens,
    extract_tool_command,
    find_project_root,
    mark_ref_session,
    session_id_from_payload,
    target_ref_dir_for_ui_re_command,
)


def _owns_clone_completion(cmd: str) -> bool:
    """Capture/decode recon is terminal evidence, not an unfinished clone."""
    tokens = _shell_tokens(cmd)
    fast_args = _module_args(tokens, "ui_clone.fast") if tokens else None
    if not fast_args:
        return False
    if fast_args[0] == "qa":
        return True
    if fast_args[0] != "recon":
        return False
    return (_flag_value(fast_args[1:], "--intent") or "clone") == "clone"


def _emit_block(reason: str) -> None:
    """Emit a denial understood by both Claude Code and Codex hooks."""
    print(
        json.dumps(
            {
                "decision": "block",
                "reason": reason,
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                },
            },
            ensure_ascii=False,
        )
    )


def _payload() -> dict[str, Any]:
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _payload_cwd(data: dict[str, Any]) -> Path | None:
    raw = data.get("cwd")
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw)
    try:
        return path.resolve() if path.is_dir() else None
    except OSError:
        return None


def main() -> None:
    data = _payload()
    cmd = extract_tool_command(data)
    if not cmd:
        return

    project_root = find_project_root()
    session_id = session_id_from_payload(data)
    payload_cwd = _payload_cwd(data)
    ref_dir = target_ref_dir_for_ui_re_command(cmd, project_root, cwd=payload_cwd)
    if ref_dir is not None and _owns_clone_completion(cmd):
        mark_ref_session(ref_dir, session_id, source="pre_bash")
        default_done.record_fast_impl_root(cmd, project_root, cwd=payload_cwd)

    reason = default_done.declaration_block_reason(cmd, project_root, session_id)
    if reason is not None:
        _emit_block(reason)


if __name__ == "__main__":
    main()
