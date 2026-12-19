"""Detect a blocked or error reference page during recon.

A host that rate-limits (or a Chrome network error) serves a page that is not
the reference: an "HTTP 429 / Slow down" block page, `chrome-error://`, an
empty document at viewport height. Recon used to record such a load as a valid
capture. `LoadGuard` probes the page after every load recon issues, records
what it saw in `blockedCaptures`, and stops further loads so a rate-limited
host is not hit again. `GuardedBrowser` wraps the browser so the existing
open/reload call sites need no changes.

This only observes and paces. It never retries, rotates identity or works
around a block; the run is reported `blocked` and the caller re-runs it at a
slower pace with `--load-pause-ms` / `UI_CLONE_LOAD_PAUSE_MS`.
"""

from __future__ import annotations

import os
import re
from typing import Any

LOAD_PAUSE_ENV = "UI_CLONE_LOAD_PAUSE_MS"
MAX_LOAD_PAUSE_MS = 300_000
SHORT_PAGE_TEXT_CHARS = 400

PAGE_STATE_SCRIPT = """(() => {
  const nav = performance.getEntriesByType('navigation')[0];
  const status = nav && typeof nav.responseStatus === 'number' && nav.responseStatus > 0 ? nav.responseStatus : null;
  const root = document.documentElement;
  return {
    url: location.href,
    title: document.title || '',
    status,
    viewportHeight: innerHeight,
    docHeight: root ? root.scrollHeight : 0,
    text: (document.body ? document.body.innerText : '').slice(0, 300),
    surfaces: document.querySelectorAll('canvas,video,iframe').length,
    visibleControl: Array.from(document.querySelectorAll('button,input,select,textarea')).slice(0, 100).some(el => {
      const box = el.getBoundingClientRect();
      return !el.disabled && box.width > 0 && box.height > 0 && box.left < innerWidth && box.top < innerHeight &&
        box.right > 0 && box.bottom > 0 && el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
    }),
  };
})()"""

_REASON = (
    r"too many requests|not found|forbidden|service unavailable|bad gateway|"
    r"gateway time-?out|internal server error|unauthorized|request time-?out|"
    r"bad request|slow down"
)
# "HTTP 429", "429", "503 Service Unavailable" - but not "500 Fifth Avenue".
_HTTP_TITLE_RE = re.compile(
    rf"^\s*(?:http\s*(?:error\s*)?[45]\d\d\b|[45]\d\d\s*(?:$|[-:|]\s*(?:{_REASON})|(?:{_REASON})\b))",
    re.IGNORECASE,
)
_BLOCK_TITLE_RE = re.compile(
    r"^\s*(?:slow down|access denied|just a moment|too many requests|attention required|"
    r"rate limit(?:ed)?|you have been blocked|request blocked)\b",
    re.IGNORECASE,
)
_BLOCK_TEXT_RE = re.compile(
    r"\b(?:slow down|access denied|too many requests|rate limit(?:ed)?|you have been blocked)\b",
    re.IGNORECASE,
)
_CHROME_ERROR_TEXT_RE = re.compile(r"\bERR_[A-Z0-9_]{4,}\b")


def resolve_load_pause_ms(value: int | None = None, env: dict[str, str] | None = None) -> int:
    """Pause between page loads in ms: explicit value, else the env var, else 0 (no pause)."""
    if value is None:
        raw = (env if env is not None else os.environ).get(LOAD_PAUSE_ENV, "").strip()
        if not raw:
            return 0
        try:
            value = int(raw)
        except ValueError:
            raise ValueError(f"{LOAD_PAUSE_ENV} must be an integer number of milliseconds, got {raw!r}") from None
    if value < 0:
        raise ValueError("load pause must be >= 0 ms")
    return min(value, MAX_LOAD_PAUSE_MS)


def classify_page_state(state: Any) -> list[str]:
    """Evidence strings for a probed page that is a block/error page; empty when it looks fine or unknown."""
    if not isinstance(state, dict):
        return []
    evidence: list[str] = []
    status = state.get("status")
    if isinstance(status, int) and not isinstance(status, bool) and status >= 400:
        evidence.append(f"http-status-{status}")
    url = state.get("url")
    if isinstance(url, str) and url.lower().startswith("chrome-error://"):
        evidence.append("chrome-error-url")
    title = state.get("title")
    title = title if isinstance(title, str) else ""
    if _HTTP_TITLE_RE.search(title) or _BLOCK_TITLE_RE.search(title):
        evidence.append(f"block-title:{title.strip()[:80]}")
    text = state.get("text")
    text = text.strip() if isinstance(text, str) else ""
    if text and len(text) < SHORT_PAGE_TEXT_CHARS:
        if _CHROME_ERROR_TEXT_RE.search(text) and "chrome-error-url" not in evidence:
            evidence.append("chrome-error-text")
        if _BLOCK_TEXT_RE.search(text):
            evidence.append("block-text")
    return evidence


def implausible_empty_document(sections: int, doc_height: float, viewport_height: float, surfaces: int) -> bool:
    """No sections, a document no taller than the viewport and no canvas/video/iframe to render."""
    return sections == 0 and surfaces == 0 and 0 < doc_height <= viewport_height + 1


class LoadGuard:
    """Counts loads, paces them, and records blocked ones."""

    def __init__(self, pause_ms: int = 0) -> None:
        self.pause_ms = pause_ms
        self.load_index = -1
        self.width: int | None = None
        self.phase = "open"
        self.blocked_captures: list[dict[str, Any]] = []
        self.last_state: dict[str, Any] | None = None

    @property
    def blocked(self) -> bool:
        return bool(self.blocked_captures)

    def record(self, phase: str, state: dict[str, Any] | None, evidence: list[str]) -> None:
        state = state or {}
        self.blocked_captures.append({
            "width": self.width,
            "loadIndex": self.load_index,
            "phase": phase,
            "status": state.get("status"),
            "title": state.get("title"),
            "url": state.get("url"),
            "evidence": evidence,
        })

    def check_sections(self, sections: int, doc_height: float, viewport_height: float, *, decode: bool = False) -> bool:
        """Record an implausible empty document after tokens were measured; True when recorded."""
        state = self.last_state or {}
        surfaces = state.get("surfaces")
        if not implausible_empty_document(sections, doc_height, viewport_height,
                                          surfaces if isinstance(surfaces, int) else 0):
            return False
        # Single-screen control panels can be inspected without certifying their layout.
        if (decode and not self.blocked and state.get("visibleControl") is True
                and str(state.get("text") or "").strip() and not classify_page_state(state)):
            return False
        self.record(self.phase, state, [f"no-sections-at-viewport-height:docHeight={doc_height:g}"])
        return True

    def summary(self) -> str:
        parts = []
        for row in self.blocked_captures:
            parts.append(
                f"{row['phase']} load {row['loadIndex']} width {row['width']}: " + ", ".join(row["evidence"])
            )
        return (
            "reference loaded as a blocked/error page (" + "; ".join(parts) + "); "
            "captures after it are not the reference. Re-run later at human pace with "
            f"--load-pause-ms or {LOAD_PAUSE_ENV}; no bypass is attempted"
        )


class GuardedBrowser:
    """Proxy that paces and probes every page load, delegating everything else.

    After a block the proxy turns further `reload`/`open` calls into no-ops so a
    rate-limited host sees no more traffic from this run.
    """

    def __init__(self, browser: Any, guard: LoadGuard) -> None:
        self._browser = browser
        self.guard = guard

    def __getattr__(self, name: str) -> Any:
        return getattr(self._browser, name)

    def set_viewport(self, width: int, height: int) -> None:
        self._browser.set_viewport(width, height)
        self.guard.width = width

    def _before_load(self) -> None:
        if self.guard.load_index >= 0 and self.guard.pause_ms > 0:
            self._browser.wait_ms(self.guard.pause_ms)
        self.guard.load_index += 1

    def _after_load(self) -> None:
        try:
            state = self._browser.eval_json(PAGE_STATE_SCRIPT)
        except Exception:  # noqa: BLE001 - an unprobeable page is unknown, not blocked
            return
        if not isinstance(state, dict):
            return
        self.guard.last_state = state
        evidence = classify_page_state(state)
        if evidence:
            self.guard.record(self.guard.phase, state, evidence)

    def open(self, url: str, **kwargs: Any) -> None:
        if url == "about:blank":
            self._browser.open(url, **kwargs)
            return
        if self.guard.blocked:
            return
        self._before_load()
        self._browser.open(url, **kwargs)
        self._after_load()

    def reload(self) -> None:
        if self.guard.blocked:
            return
        self._before_load()
        self._browser.reload()
        self._after_load()


def blocked_message(manifest: dict[str, Any]) -> str:
    """The `capture-blocked` step's error text from a recon manifest."""
    for step in manifest.get("steps") or []:
        if isinstance(step, dict) and step.get("step") == "capture-blocked":
            return str(step.get("error") or "reference loaded as a blocked/error page")
    return "reference loaded as a blocked/error page"


def blocked_recon_problem(recon: Any) -> str | None:
    """Why a stored recon is unsafe for completion, except a close-only cleanup error."""
    if not isinstance(recon, dict):
        return None
    status = recon.get("captureStatus")
    if status == "incomplete":
        return "recon.json is captureStatus incomplete; re-run recon before QA."
    if status == "error":
        steps = recon.get("steps")
        close_only = (isinstance(steps, list) and bool(steps)
                      and any(isinstance(step, dict) and step.get("step") == "close"
                              and step.get("ok") is False for step in steps)
                      and all(isinstance(step, dict) and (step.get("ok") is True
                              or step.get("step") == "close" and step.get("ok") is False)
                              for step in steps))
        if not close_only:
            return "recon.json is captureStatus error from capture steps; re-run recon before QA."
        return None
    if status != "blocked":
        return None
    return (
        "recon.json is captureStatus blocked (the reference loaded as a block/error page; see blockedCaptures). "
        "Re-run recon at human pace (--load-pause-ms) before QA."
    )
