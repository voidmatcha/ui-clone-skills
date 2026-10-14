"""Recover from agent-browser navigation timeouts on slow-loading pages.

`agent-browser open` / `reload` wait a fixed ~25s for the navigation to finish.
Measured against agent-browser 0.37.1 with a local page whose subresource
stalls: `AGENT_BROWSER_DEFAULT_TIMEOUT` and a per-command `--timeout` do not
change that wait, so a page that fires `load` after ~25s fails the command even
though the document is already committed and readable. The command fails with
"Operation timed out" and the page is left in `readyState: loading` with its DOM
present.

`navigate_with_recovery` handles that case without hiding it: on a timeout it
probes the document, continues when one exists, otherwise retries once after a
bounded backoff, and returns an event that callers store (recon.json step
detail, the Fast QA report). It never retries a non-timeout failure and never
bypasses a block; the load still goes through the caller's blocked-page probe.

The shell wrappers (video-transition-compare, hover/click state compare, the
viewport helper) reach the same logic through the CLI at the bottom of this
module: ``python -m ui_clone.fast.navigation_recovery open <session> <url>``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RETRY_BACKOFF_S = 3.0
SETTLE_S = 20.0  # bounded wait for a committed `loading` document to reach interactive
SETTLE_POLL_S = 1.0
ERROR_CHARS = 300

DOCUMENT_STATE_SCRIPT = """(() => JSON.stringify({
  url: location.href,
  readyState: document.readyState,
  hasDocument: !!document.documentElement && !!document.body,
  timeOrigin: performance.timeOrigin,
}))()"""

_TIMEOUT_RE = re.compile(r"timed out|timeout", re.IGNORECASE)
_NO_DOCUMENT_URLS = ("", "about:blank")


@dataclass
class NavResult:
    """One navigation attempt: `timed_out` covers both the CLI's own timeout and ours."""

    ok: bool
    timed_out: bool = False
    error: str = ""


class NavigationTimeout(RuntimeError):
    """The navigation timed out twice and no document exists."""

    def __init__(self, message: str, event: dict[str, Any]) -> None:
        super().__init__(message)
        self.event = event


def is_timeout_text(text: str) -> bool:
    return bool(_TIMEOUT_RE.search(text or ""))


def parse_document_state(raw: Any) -> dict[str, Any] | None:
    """Normalize the probe result (str JSON, double-encoded str, or dict); None when unusable."""
    for _ in range(3):
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                return None
        else:
            break
    return raw if isinstance(raw, dict) else None


def has_document(state: dict[str, Any] | None) -> bool:
    """True when a real document is loaded: not blank, not a Chrome error page, DOM present."""
    if not state:
        return False
    url = state.get("url")
    if not isinstance(url, str) or url.strip() in _NO_DOCUMENT_URLS or url.startswith("chrome-error:"):
        return False
    return state.get("readyState") in ("loading", "interactive", "complete") and state.get("hasDocument") is True


def _committed_document(state: dict[str, Any] | None, command: str, url: str | None,
                        previous: dict[str, Any] | None) -> bool:
    if not has_document(state):
        return False
    if command == "open" and url is not None and state is not None:
        return str(state["url"]).rstrip("/") == url.rstrip("/")
    if command == "reload" and previous and has_document(previous):
        before, after = previous.get("timeOrigin"), state.get("timeOrigin") if state else None
        if isinstance(before, int | float) and isinstance(after, int | float):
            return before != after
    return True


def navigate_with_recovery(
    run: Callable[[], NavResult],
    probe: Callable[[], dict[str, Any] | None],
    *,
    command: str,
    url: str | None,
    sleep: Callable[[float], None] | None = None,
    backoff_s: float = RETRY_BACKOFF_S,
    settle_s: float = SETTLE_S,
) -> dict[str, Any] | None:
    """Run a navigation; return None when it succeeded first try, else the recovery event.

    Raises NavigationTimeout when both attempts time out with no document, and
    RuntimeError for a non-timeout failure (never retried).
    """
    sleep = sleep or time.sleep
    previous = probe() if command == "reload" else None
    first = run()
    if first.ok:
        return None
    if not first.timed_out:
        raise RuntimeError(first.error)
    event: dict[str, Any] = {
        "command": command, "url": url, "timeouts": 1, "attempts": 1,
        "firstError": first.error[:ERROR_CHARS],
    }

    state = probe()
    if _committed_document(state, command, url, previous):
        return _continued(event, "continued-without-retry", state, probe, sleep, settle_s)

    sleep(backoff_s)
    event["attempts"] = 2
    event["backoffS"] = backoff_s
    second = run()
    if second.ok:
        event["recovery"] = "retry-succeeded"
        return event
    if not second.timed_out:
        event["recovery"] = "failed"
        event["error"] = second.error[:ERROR_CHARS]
        raise RuntimeError(second.error)
    event["timeouts"] = 2
    state = probe()
    if _committed_document(state, command, url, previous):
        return _continued(event, "continued-after-retry", state, probe, sleep, settle_s)
    event["recovery"] = "failed"
    event["documentState"] = state
    raise NavigationTimeout(
        f"agent-browser {command} timed out twice ({backoff_s:g}s backoff between attempts) and no "
        f"document exists for the target (url={state.get('url') if state else 'unknown'}); the page never committed",
        event,
    )


def _continued(
    event: dict[str, Any],
    recovery: str,
    state: dict[str, Any] | None,
    probe: Callable[[], dict[str, Any] | None],
    sleep: Callable[[float], None],
    settle_s: float,
) -> dict[str, Any]:
    event["recovery"] = recovery
    event["documentState"] = state
    waited = 0.0
    final = state
    while final and final.get("readyState") == "loading" and waited < settle_s:
        sleep(SETTLE_POLL_S)
        waited += SETTLE_POLL_S
        final = probe() or final
    event["finalReadyState"] = final.get("readyState") if final else None
    event["settleWaitedS"] = waited
    return event


# --- CLI for the shell wrappers --------------------------------------------------

OPEN_TIMEOUT_ENV = "UI_CLONE_AB_OPEN_TIMEOUT"  # same ceiling lib/ab-timeout.sh applies to a bare open
DEFAULT_OPEN_TIMEOUT_S = 30.0
PROBE_TIMEOUT_S = 15.0
CLOSE_TIMEOUT_S = 5.0
EVENT_LOG_VERSION = 1


def _ab(session: str, args: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["agent-browser", "--session", session, *args],
                          capture_output=True, text=True, timeout=timeout_s, check=False)


def _open_timeout_s() -> float:
    try:
        value = float(os.environ.get(OPEN_TIMEOUT_ENV, ""))
    except ValueError:
        return DEFAULT_OPEN_TIMEOUT_S
    return value if value > 0 else DEFAULT_OPEN_TIMEOUT_S


def _first_line(text: str) -> str:
    return next((line.strip() for line in (text or "").splitlines() if line.strip()), "")


def append_event(path: Path, entry: dict[str, Any]) -> None:
    """Add one recovery event to the JSON event log a wrapper keeps beside its recordings."""
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
        events = existing.get("events") if isinstance(existing, dict) else None
    except (OSError, ValueError):
        events = None
    events = events if isinstance(events, list) else []
    events.append(entry)
    path.write_text(json.dumps({"schemaVersion": EVENT_LOG_VERSION, "events": events}, indent=2) + "\n", encoding="utf-8")


def open_with_recovery(
    session: str, url: str, *, label: str = "", events_path: Path | None = None, quiet: bool = False,
) -> int:
    """`agent-browser open` that survives the CLI's fixed navigation wait; 0 ok/recovered, 1 other failure, 2 never committed.

    The CLI's own timeout text is always printed and the recovery is recorded in
    ``events_path`` and on stdout (which the wrappers keep in their result files).
    ``quiet`` drops only the success line of a clean first-try open.
    """
    ceiling = _open_timeout_s()

    def run() -> NavResult:
        try:
            proc = _ab(session, ["open", url], ceiling)
        except subprocess.TimeoutExpired:
            message = f"agent-browser open exceeded {ceiling:g}s"
            print(message)
            return NavResult(False, True, message)
        except OSError as exc:
            return NavResult(False, False, f"agent-browser could not be run: {exc}")
        text = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 0:
            first_line = _first_line(proc.stdout)
            if first_line and not quiet:
                print(first_line)
            return NavResult(True)
        print(_first_line(text) or f"rc={proc.returncode}")  # the CLI's own timeout/failure text is never hidden
        return NavResult(False, proc.returncode == 124 or is_timeout_text(text), f"rc={proc.returncode}: {text.strip()[:ERROR_CHARS]}")

    def probe() -> dict[str, Any] | None:
        try:
            proc = _ab(session, ["eval", DOCUMENT_STATE_SCRIPT], PROBE_TIMEOUT_S)
        except (subprocess.TimeoutExpired, OSError):
            return None
        return parse_document_state((proc.stdout or "").strip())

    def record(event: dict[str, Any]) -> None:
        if events_path is not None:
            try:
                append_event(events_path, {"label": label, "session": session, **event})
            except OSError as exc:
                print(f"navigation-recovery: could not write {events_path}: {exc}", file=sys.stderr)

    try:
        event = navigate_with_recovery(run, probe, command="open", url=url)
    except NavigationTimeout as exc:
        record(exc.event)
        print(f"✗ navigation-recovery{f' [{label}]' if label else ''}: {exc}")
        try:
            _ab(session, ["close"], CLOSE_TIMEOUT_S)
        except (subprocess.TimeoutExpired, OSError):
            pass
        return 2
    except RuntimeError as exc:
        print(f"✗ navigation-recovery{f' [{label}]' if label else ''}: open failed without a timeout ({exc})")
        return 1
    if event:
        record(event)
        state = event.get("documentState") or {}
        print(f"↻ navigation-recovery{f' [{label}]' if label else ''}: open timed out {event['timeouts']}x on {url}; "
              f"{event['recovery']} (attempts={event['attempts']}, readyState "
              f"{state.get('readyState', 'n/a')} -> {event.get('finalReadyState', 'n/a')}, "
              f"settled {event.get('settleWaitedS', 0):g}s) — the timeout is recorded, not hidden")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    events: Path | None = None
    label = ""
    quiet = False
    rest: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--quiet":
            quiet = True
            i += 1
        elif args[i] in ("--events", "--label") and i + 1 < len(args):
            if args[i] == "--events":
                events = Path(args[i + 1])
            else:
                label = args[i + 1]
            i += 2
        else:
            rest.append(args[i])
            i += 1
    if len(rest) != 3 or rest[0] != "open":
        print("usage: python -m ui_clone.fast.navigation_recovery open <session> <url> [--events FILE] [--label NAME] [--quiet]",
              file=sys.stderr)
        return 64
    return open_with_recovery(rest[1], rest[2], label=label, events_path=events, quiet=quiet)


if __name__ == "__main__":
    raise SystemExit(main())
