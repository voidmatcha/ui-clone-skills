"""
Chrome DevTools error auto-detection hook for ui-reverse-engineering.

Fires on PostToolUse(Bash) when a browser session appears to be active.
Runs `agent-browser --session <name> eval <script>` to collect console errors
and prints actionable fix hints to stdout.

Advisory only — always exits 0.

Usage: python -m ui_clone.hooks.devtools_errors
Reads PostToolUse JSON from stdin.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from ui_clone.hooks._default import extract_tool_command as _extract_tool_command
from ui_clone.hooks._default import find_project_root as _find_project_root
from ui_clone.hooks._default import find_ref_dir as _find_ref_dir

# Single-call snippet: idempotently install error listeners (first call) and
# collect accumulated errors. Folds the previous inject + collect pair into one
# eval so each PostToolUse(Bash) costs at most one subprocess round-trip.
_COLLECT_ERRORS_JS = """
(function() {
  if (!window.__uiSkillsErrors) {
    window.__uiSkillsErrors = [];
    window.addEventListener('error', function(e) {
      window.__uiSkillsErrors.push({
        type: 'uncaught', message: e.message || String(e),
        source: e.filename || '', line: e.lineno || 0
      });
    });
    window.addEventListener('unhandledrejection', function(e) {
      window.__uiSkillsErrors.push({
        type: 'promise', message: String(e.reason || e)
      });
    });
    var _orig = console.error;
    console.error = function() {
      var msg = Array.prototype.slice.call(arguments).join(' ');
      window.__uiSkillsErrors.push({ type: 'console.error', message: msg });
      _orig.apply(console, arguments);
    };
  }
  var errs = window.__uiSkillsErrors.slice(0, 20); // collect 20, display 10 in Python
  return JSON.stringify({ errors: errs, count: errs.length });
})()
""".strip()

# Known noisy patterns to suppress (library internals, HMR noise, etc.)
_IGNORE_PATTERNS = [
    re.compile(r"ResizeObserver loop", re.IGNORECASE),
    re.compile(r"favicon\.ico", re.IGNORECASE),
    re.compile(r"net::ERR_BLOCKED_BY_CLIENT"),  # ad blocker noise
    re.compile(r"\[HMR\]"),  # Next.js HMR
    re.compile(r"webpack-internal://"),
]

# Error → fix mapping (ordered: first match wins)
_FIX_HINTS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"is not defined", re.IGNORECASE),
        "Undefined variable/function — check for missing import or wrong scope",
    ),
    (
        re.compile(r"Cannot read prop", re.IGNORECASE),
        "null/undefined access — add optional chaining (?.) or an early-return guard",
    ),
    (
        re.compile(r"Hydration", re.IGNORECASE),
        "SSR/CSR mismatch — server-rendered HTML differs from client output. Use suppressHydrationWarning or move to useEffect",
    ),
    (
        re.compile(r"Failed to fetch|NetworkError|net::ERR", re.IGNORECASE),
        "Network request failed — check URL, CORS policy, and auth headers",
    ),
    (
        re.compile(r"chunk.*failed|loading.*chunk|ChunkLoadError", re.IGNORECASE),
        "JS chunk load failed — check build output paths and the public/ directory",
    ),
    (
        re.compile(r"Invalid hook call", re.IGNORECASE),
        "React hook rules violation — hooks must be called at the top level of a component",
    ),
    (
        re.compile(r"Warning.*Each child.*unique.*key", re.IGNORECASE),
        "Missing React key prop — add a unique key to each item in map()",
    ),
    (
        re.compile(r"Maximum update depth", re.IGNORECASE),
        "Infinite render loop — check useEffect dependency array or setState condition",
    ),
    (
        re.compile(r"CORS", re.IGNORECASE),
        "CORS policy blocked — add Access-Control-Allow-Origin header on the API server or use Next.js rewrites",
    ),
    (
        re.compile(r"404|not found", re.IGNORECASE),
        "Resource 404 — check the path, public/ files, and API route existence",
    ),
]


def _extract_session_name(bash_cmd: str) -> str | None:
    """Recognize a single browser invocation that can safely receive an eval."""
    try:
        lexer = shlex.shlex(bash_cmd, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return None
    if not tokens or Path(tokens[0]).name != "agent-browser":
        return None
    # Compound commands can close a session after an earlier browser operation.
    if any(token and set(token) <= set(";&|()<>") for token in tokens[1:]):
        return None
    if tokens.count("--session") != 1:
        return None
    index = tokens.index("--session")
    if index + 1 >= len(tokens):
        return None
    session = tokens[index + 1]
    if not re.fullmatch(r"[A-Za-z0-9._-]+", session):
        return None
    args = tokens[1:index] + tokens[index + 2:]
    # Unknown global flags can consume a value that looks like a subcommand.
    # Skip those invocations instead of guessing which operation ran.
    while args and args[0] in {"--json", "--headed", "--debug"}:
        args.pop(0)
    command = args[0] if args and not args[0].startswith("-") else None
    if command is None or command in {"close", "quit", "session"}:
        return None
    return session


def _session_is_live(session: str) -> bool:
    """Check daemon state without invoking a CLI that could start a browser."""
    socket_dir = os.environ.get("AGENT_BROWSER_SOCKET_DIR")
    root = Path(socket_dir) if socket_dir else Path.home() / ".agent-browser"
    try:
        pid = int((root / f"{session}.pid").read_text().strip())
        if pid <= 0:
            return False
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


def _run_agent_browser(session: str, js: str) -> str | None:
    """Run agent-browser eval and return stdout, or None on failure."""
    try:
        result = subprocess.run(
            ["agent-browser", "--session", session, "eval", js],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return None


def _is_suppressed(msg: str) -> bool:
    return any(p.search(msg) for p in _IGNORE_PATTERNS)


def _fix_hint(msg: str) -> str:
    for pattern, hint in _FIX_HINTS:
        if pattern.search(msg):
            return hint
    return "Check the browser DevTools console for details"


def _collect_errors(session: str) -> list[dict[str, str]]:
    """Inject capture (idempotent) and collect errors in one eval round-trip."""
    raw = _run_agent_browser(session, _COLLECT_ERRORS_JS)
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return []
        return [
            e
            for e in data.get("errors", [])
            if isinstance(e, dict) and not _is_suppressed(e.get("message", ""))
        ]
    except (json.JSONDecodeError, ValueError):
        return []


def main() -> None:
    raw_input = sys.stdin.read() if not sys.stdin.isatty() else ""

    # Parse bash command from stdin
    bash_cmd = ""
    if raw_input.strip():
        try:
            data = json.loads(raw_input)
            bash_cmd = _extract_tool_command(data) if isinstance(data, dict) else ""
        except json.JSONDecodeError:
            pass

    # Parsing and liveness precede project discovery, which can itself run git.
    session = _extract_session_name(bash_cmd)
    if not session or not _session_is_live(session):
        sys.exit(0)

    project_root = _find_project_root()
    ref_dir = _find_ref_dir(project_root / "tmp" / "ref")
    if ref_dir is None:
        sys.exit(0)

    errors = _collect_errors(session)
    if not errors:
        sys.exit(0)

    print()
    print(f"⚠️  UI-RE DevTools: {len(errors)} console error(s) detected in session '{session}'")
    print()
    for i, err in enumerate(errors[:10], 1):
        msg = err.get("message", "")
        err_type = err.get("type", "error")
        source = err.get("source", "")
        line = err.get("line", 0)
        location = f" ({source}:{line})" if source and line else ""
        print(f"  [{i}] [{err_type}]{location}")
        print(f"      {msg[:200]}")
        print(f"      → {_fix_hint(msg)}")
        print()

    if len(errors) > 10:
        print(f"  ... and {len(errors) - 10} more errors (showing first 10)")
        print()

    # Always advisory — exit 0
    sys.exit(0)


if __name__ == "__main__":
    main()
