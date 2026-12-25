"""First-fetch probe for a diverging click target: timing and bytes on both sides.

A click that opens a lightbox or panel can request an asset lazily. The
reference fetches it over the network, a local clone from disk, so the first
frames after the click differ for a reason the clone cannot change. This probe
records what each side fetched after the click (``PerformanceResourceTiming``:
duration, encoded and decoded bytes) and the settled open state of every
fetched image (rect, transform, opacity, backdrop), in a fresh session per
side. ``checker_limits.network_latency_receipt`` decides from that record
whether the divergence is explained; the probe itself judges nothing.

Usage: python -m ui_clone.fast.click_probe <ref-url> <impl-url> <selector> <session> <out.json>
"""
from __future__ import annotations

import json
import os
import subprocess  # noqa: S404 - fixed-arg agent-browser invocation, no shell
import sys
import time
from pathlib import Path
from typing import Any

from ui_clone.fast import navigation_recovery

SETTLE_POLL_S = 0.5
QUIET_S = 1.5  # no new resource entry for this long ends the fetch window
MAX_WAIT_S = 10.0
POST_FETCH_SETTLE_S = 1.5  # open animations finish before the settled state is read
MAX_FETCHES = 40
AGENT_BROWSER_TIMEOUT_S = 120

_LOCATE_JS = r"""(() => {
  const selector = %(selector)s;
  const matches = Array.from(document.querySelectorAll(selector));
  const hit = matches.find((el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; });
  if (!hit) return JSON.stringify({ found: false, matchCount: matches.length });
  let r = hit.getBoundingClientRect();
  if (r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > innerWidth) hit.scrollIntoView({ block: 'center', inline: 'center' });
  r = hit.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const top = document.elementFromPoint(x, y);
  window.__uiCloneClickProbe = { t0: 0, before: performance.getEntriesByType('resource').map((e) => e.name) };
  window.__uiCloneClickEl = hit;
  return JSON.stringify({ found: true, matchCount: matches.length, x, y, pointerHit: !!top && (top === hit || hit.contains(top)) });
})()"""

_MARK_JS = "(() => { window.__uiCloneClickProbe.t0 = performance.now(); return 'ok'; })()"

_RECHECK_JS = r"""(() => {
  const el = window.__uiCloneClickEl;
  const x = %(x)s, y = %(y)s;
  const hit = document.elementFromPoint(x, y);
  return JSON.stringify({ pointerHit: !!el && el.isConnected && !!hit && (hit === el || el.contains(hit)) });
})()"""

_COUNT_JS = "(() => String(performance.getEntriesByType('resource').length))()"

_COLLECT_JS = r"""(() => {
  const probe = window.__uiCloneClickProbe;
  const before = new Set(probe.before);
  const all = performance.getEntriesByType('resource');
  const fetches = all.filter((e) => e.startTime >= probe.t0 - 1 && !before.has(e.name)).slice(0, %(max)d)
    .map((e) => ({ name: e.name, initiator: e.initiatorType, startMs: Math.round((e.startTime - probe.t0) * 10) / 10,
      durationMs: Math.round(e.duration * 10) / 10, encodedBytes: e.encodedBodySize, decodedBytes: e.decodedBodySize,
      transferBytes: e.transferSize }));
  const key = (n) => String(n || '').split('#')[0].split('?')[0].replace(/\/+$/, '').split('/').pop().toLowerCase();
  const urls = (v) => { const out = []; const re = /url\((['"]?)(.*?)\1\)/g; let m; while ((m = re.exec(v))) out.push(m[2]); return out; };
  const wanted = new Set(fetches.map((f) => key(f.name)));
  const holderOf = (el) => {
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      const bf = getComputedStyle(n).backdropFilter; if (bf && bf !== 'none') return n;
    }
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      if (getComputedStyle(n).position === 'fixed') return n;
    }
    return el;
  };
  const round = (v) => Math.round(v * 10) / 10;
  const plain = (c) => c.position === 'static' && c.backgroundColor === 'rgba(0, 0, 0, 0)'
    && (!c.backdropFilter || c.backdropFilter === 'none') && c.transform === 'none' && c.opacity === '1';
  const describe = (c) => [c.position, c.opacity, c.transform, c.backdropFilter || 'none', c.backgroundColor].join('|');
  const chainOf = (el) => { const out = [];
    for (let n = el.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      const c = getComputedStyle(n); if (!plain(c)) out.push(describe(c)); }
    return out; };
  const scrims = [];
  for (const el of document.querySelectorAll('body *')) {
    const c = getComputedStyle(el);
    if (c.position !== 'fixed' && c.position !== 'absolute') continue;
    if (c.display === 'none' || c.visibility === 'hidden' || parseFloat(c.opacity) <= 0) continue;
    const r = el.getBoundingClientRect();
    if (r.width < innerWidth * 0.9 || r.height < innerHeight * 0.9) continue;
    if (c.backgroundColor === 'rgba(0, 0, 0, 0)' && (!c.backdropFilter || c.backdropFilter === 'none')) continue;
    scrims.push(describe(c));
  }
  scrims.sort();
  const settled = []; const seen = new Set();
  for (const el of document.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    const cs = getComputedStyle(el);
    const candidates = [el.currentSrc, el.getAttribute('src'), ...urls(cs.backgroundImage || '')].filter(Boolean);
    const asset = candidates.map(key).find((k) => wanted.has(k));
    if (!asset || seen.has(asset)) continue;
    seen.add(asset);
    const hc = getComputedStyle(holderOf(el));
    settled.push({ asset, rect: { x: round(r.x), y: round(r.y), w: round(r.width), h: round(r.height) },
      transform: cs.transform, opacity: parseFloat(cs.opacity), backdropFilter: hc.backdropFilter || 'none', backdropColor: hc.backgroundColor,
      chain: chainOf(el), scrims });
  }
  return JSON.stringify({ fetches, fetchesTruncated: all.length - probe.before.length > %(max)d, settled });
})()"""


def _ab(session: str, *args: str) -> subprocess.CompletedProcess[str]:
    """One bounded agent-browser call; the probe stays free of numpy/PIL so any python3 on PATH can run it."""
    try:
        return subprocess.run(["agent-browser", "--session", session, *args], capture_output=True, text=True,
                              check=False, timeout=AGENT_BROWSER_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "agent-browser timed out")


def _navigate(session: str, command: str, url: str | None, out: dict[str, Any]) -> None:
    """open/reload that survives agent-browser's fixed ~25s navigation wait; the outcome lands in ``out``."""
    args = [command, url] if url else [command]

    def run() -> navigation_recovery.NavResult:
        proc = _ab(session, *args)
        if proc.returncode == 0:
            return navigation_recovery.NavResult(True)
        text = (proc.stderr or proc.stdout or "").strip()
        return navigation_recovery.NavResult(
            False, proc.returncode == 124 or navigation_recovery.is_timeout_text(text), f"rc={proc.returncode}: {text[:300]}")

    def probe() -> dict[str, Any] | None:
        return navigation_recovery.parse_document_state(_eval_json(session, navigation_recovery.DOCUMENT_STATE_SCRIPT))

    try:
        event = navigation_recovery.navigate_with_recovery(run, probe, command=command, url=url)
    except navigation_recovery.NavigationTimeout as exc:
        event = exc.event
        out["error"] = str(exc)
    except RuntimeError:
        return
    if event:
        out.setdefault("navigationTimeouts", []).append(event)


def _eval_json(session: str, js: str) -> Any:
    """Eval ``js`` and unwrap agent-browser's (possibly double-encoded) JSON output."""
    value: Any = (_ab(session, "eval", js).stdout or "").strip()
    for _ in range(4):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return value
        elif isinstance(value, dict) and value.get("data") is not None or isinstance(value, dict) and value.get("result") is not None:
            value = value["data"] if value.get("data") is not None else value["result"]
        else:
            break
    return value


def probe_side(session: str, url: str, selector: str, *, width: int, height: int, intro_settle_ms: int) -> dict[str, Any]:
    """Open ``url`` fresh, click the first visible ``selector`` match, and record what loads and where it settles."""
    out: dict[str, Any] = {"url": url, "clicked": False, "fetches": [], "settled": [], "error": None}
    try:
        _navigate(session, "open", url, out)
        if out["error"]:
            return out
        _ab(session, "set", "viewport", str(width), str(height))
        _navigate(session, "reload", None, out)
        time.sleep(max(3.0, intro_settle_ms / 1000.0 + 0.5))
        locate = _LOCATE_JS % {"selector": json.dumps(selector)}
        _eval_json(session, locate)  # scrolls the target into view; the second pass reads the final position
        time.sleep(0.5)
        located = _eval_json(session, locate)
        if not isinstance(located, dict) or located.get("found") is not True:
            out["error"] = "selector matched no visible element"
            return out
        out["target"] = located
        if located.get("pointerHit") is not True:
            out["error"] = "UNMEASURABLE: click target is occluded"
            return out
        x, y = round(located["x"]), round(located["y"])
        if _ab(session, "mouse", "move", str(x), str(y)).returncode != 0:
            out["error"] = "pointer click dispatch failed"
            return out
        rechecked = _eval_json(session, _RECHECK_JS % {"x": x, "y": y})
        out["pointerRecheck"] = rechecked
        if not isinstance(rechecked, dict) or rechecked.get("pointerHit") is not True:
            out["error"] = "UNMEASURABLE: click target is occluded after pointer move"
            return out
        _eval_json(session, _MARK_JS)
        down = _ab(session, "mouse", "down", "left")
        up = _ab(session, "mouse", "up", "left")
        if down.returncode != 0 or up.returncode != 0:
            out["error"] = "pointer click dispatch failed"
            return out
        out["clicked"], out["dispatch"] = True, "pointer"
        started, last_change, last_count = time.monotonic(), time.monotonic(), -1
        while time.monotonic() - started < MAX_WAIT_S:
            time.sleep(SETTLE_POLL_S)
            count = _eval_json(session, _COUNT_JS)
            if count != last_count:
                last_count, last_change = count, time.monotonic()
            elif time.monotonic() - last_change >= QUIET_S:
                break
        time.sleep(POST_FETCH_SETTLE_S)
        collected = _eval_json(session, _COLLECT_JS % {"max": MAX_FETCHES})
        if not isinstance(collected, dict):
            out["error"] = "resource timing was unreadable"
            return out
        out.update({k: collected.get(k) for k in ("fetches", "fetchesTruncated", "settled")})
    finally:
        _ab(session, "close")
    return out


def run_probe(ref_url: str, impl_url: str, selector: str, session: str) -> dict[str, Any]:
    width = int(os.environ.get("VIEW_W", "1440"))
    height = int(os.environ.get("VIEW_H", "900"))
    intro = int(os.environ.get("UI_CLONE_INTRO_SETTLE_MS", "0") or 0)
    sides = {
        side: probe_side(f"{session}-{side}", url, selector, width=width, height=height, intro_settle_ms=intro)
        for side, url in (("ref", ref_url), ("impl", impl_url))
    }
    return {"selector": selector, "viewport": {"width": width, "height": height}, **sides}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    ref_url, impl_url, selector, session, out_path = args
    try:
        probe = run_probe(ref_url, impl_url, selector, session)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"click_probe: {exc}", file=sys.stderr)
        return 2
    Path(out_path).write_text(json.dumps(probe, indent=2) + "\n", encoding="utf-8")
    summary = ", ".join(
        f"{side}: {len(probe[side]['fetches'])} fetch(es)" + (f" ({probe[side]['error']})" if probe[side]["error"] else "")
        for side in ("ref", "impl")
    )
    print(f"click-fetch probe {selector}: {summary} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
