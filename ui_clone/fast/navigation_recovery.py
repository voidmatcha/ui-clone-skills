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
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

RETRY_BACKOFF_S = 3.0
SETTLE_S = 20.0  # bounded wait for a committed `loading` document to reach interactive
SETTLE_POLL_S = 1.0
ERROR_CHARS = 300

DOCUMENT_STATE_SCRIPT = """(() => JSON.stringify({
  url: location.href,
  readyState: document.readyState,
  hasDocument: !!document.documentElement && !!document.body,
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
    if has_document(state):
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
    if has_document(state):
        return _continued(event, "continued-after-retry", state, probe, sleep, settle_s)
    event["recovery"] = "failed"
    event["documentState"] = state
    raise NavigationTimeout(
        f"agent-browser {command} timed out twice ({backoff_s:g}s backoff between attempts) and no "
        f"document exists (url={state.get('url') if state else 'unknown'}); the page never committed",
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
