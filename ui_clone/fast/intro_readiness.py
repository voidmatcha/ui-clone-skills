"""Read-only current-page readiness, independent of canvas frame stability.

Overlay receipts reuse load-lifecycle's selector/bbox/initialStyle fields.
This is a measurement prerequisite, not proof of intro timing parity.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .load_lifecycle import summarize_post_exit

DEFAULT_TIMEOUT_MS = 15_000
MAX_TIMEOUT_MS = 120_000


def timeout_ms() -> int:
    """Allow an explicit bounded observation budget for slow asset-ready gates."""
    try:
        value = int(os.environ.get("UI_CLONE_INTRO_READY_TIMEOUT_MS", str(DEFAULT_TIMEOUT_MS)))
    except ValueError:
        return DEFAULT_TIMEOUT_MS
    return max(1, min(value, MAX_TIMEOUT_MS))


def _history(data: dict[str, Any], row: dict[str, Any]) -> str:
    """Describe historical evidence only. Live readiness must still be observed."""
    if "postExit" not in row:
        return "not-recorded"
    if (data.get("status") != "captured" or data.get("scanLimited") is not False
            or data.get("overlaysTruncated") is not False or data.get("selfStopped")
            or row.get("truncatedFields")):
        return "partial"
    history = summarize_post_exit(row["postExit"], row["exitMs"])
    if history["status"] != "captured":
        return "partial"
    if not history["returnCount"]:
        return "no-return-observed"
    return "returned-visible" if history["visibleAtStop"] else "returned-then-hidden"


def probe(tmp_dir: Path) -> str:
    """Reuse nearby captured transient selectors, never persistent canvas/consent rows."""
    selectors: list[dict[str, object]] = []
    for directory in (tmp_dir, *list(tmp_dir.parents)[:7]):
        path = directory / "load-lifecycle-summary.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = data.get("overlays", []) if isinstance(data, dict) else []
            selectors = [{"selector": row["selector"], "identity": row.get("identity"),
                          "reconHistory": _history(data, row)}
                         for row in rows[:24] if isinstance(row, dict)
                         and isinstance(row.get("selector"), str)
                         and type(row.get("exitMs")) in (int, float)]
        except (OSError, ValueError, TypeError):
            pass
        break
    return PROBE.replace("__OBSERVED_SELECTORS__", json.dumps(selectors))


PROBE = r"""(() => {
  const overlays = [];
  const ambiguousMatches = [];
  let scanLimited = false;
  const observed = new Set();
  const history = new Map();
  const ambiguous = new Map();
  const shared = new Map();
  function identityMatches(el, identity) {
    if (!identity || identity.schemaVersion !== 1 || identity.truncated ||
        !Array.isArray(identity.classes) || !Array.isArray(identity.childTags) ||
        !identity.attributes || typeof identity.attributes !== 'object') return null;
    const attributes = Object.entries(identity.attributes);
    const informative = identity.id || identity.classes.length || attributes.length || identity.childTags.length;
    if (!informative) return null;
    if (el.tagName.toLowerCase() !== identity.tag || (el.id || '') !== identity.id) return false;
    if (!identity.classes.every(name => Array.from(el.classList).includes(name))) return false;
    if (!attributes.every(([name, value]) => el.getAttribute(name) === value)) return false;
    // Root attributes/classes identify loaders whose progress children change.
    if (identity.id || identity.classes.length || attributes.length) return true;
    const tags = Array.from(el.children || []).map(child => child.tagName.toLowerCase());
    return JSON.stringify(tags) === JSON.stringify(identity.childTags);
  }
  for (const row of __OBSERVED_SELECTORS__) {
    const selector = row.selector;
    try {
      const matches = document.querySelectorAll(selector);
      for (const el of matches) {
        // Lifecycle only records positioned overlays. A removed loader's path
        // can be occupied by ordinary content after reload or hydration.
        if (!['fixed', 'absolute'].includes(getComputedStyle(el).position)) continue;
        const matchesIdentity = identityMatches(el, row.identity);
        if (matchesIdentity === true) {
          // A selector that now names several elements cannot say which one was the
          // overlay that left: slides and cards share one class. Such a row is listed
          // and decides nothing. A loader named as one is still found below.
          if (matches.length > 1) { shared.set(selector, matches.length); continue; }
          observed.add(el);
          history.set(el, history.has(el) ? 'selector-ambiguous' : row.reconHistory);
        }
        else ambiguous.set(el, {selector, reason: matchesIdentity === false ?
          'captured-identity-mismatch' : 'captured-identity-unavailable'});
      }
    }
    catch (_) { scanLimited = true; }
  }
  const candidates = new Set([...observed, ...ambiguous.keys(), ...document.querySelectorAll(
    '[id*="load" i],[class*="load" i],[id*="splash" i],[class*="splash" i],' +
    '[data-loader],[data-loading],[data-preloader],[data-splash]')]);
  for (const el of candidates) {
    const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse' ||
        !Number.isFinite(Number(cs.opacity)) || Number(cs.opacity) <= 0 ||
        r.width <= 0 || r.height <= 0) continue;
    const area = Math.max(0, Math.min(innerWidth, r.right) - Math.max(0, r.left)) *
      Math.max(0, Math.min(innerHeight, r.bottom) - Math.max(0, r.top));
    if (area <= 0) continue;
    const label = [el.id, typeof el.className === 'string' ? el.className : '',
      ...Array.from(el.attributes || []).filter(a => a.name.startsWith('data-')).map(a => a.name)].join(' ');
    const namedLoader = /(?:^|[\s_-])(?:preloader|loader|loading|splash)(?:$|[\s_-])/i.test(label);
    // Geometry alone cannot distinguish a loader from a hero or consent wrapper.
    const isLoader = observed.has(el) || (namedLoader && ['fixed', 'absolute'].includes(cs.position));
    if (!isLoader && !ambiguous.has(el)) continue;
    let visible = true;
    for (let parent = el.parentElement; parent; parent = parent.parentElement) {
      const style = getComputedStyle(parent);
      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) <= 0) {
        visible = false; break;
      }
    }
    if (!visible) continue;
    if (!isLoader) {
      ambiguousMatches.push(ambiguous.get(el));
      continue;
    }
    overlays.push({selector: el.id ? '#' + CSS.escape(el.id) : el.tagName.toLowerCase() +
      Array.from(el.classList).map(c => '.' + CSS.escape(c)).join(''),
      bbox: {x:r.left,y:r.top,width:r.width,height:r.height},
      initialStyle: {opacity:cs.opacity,transform:cs.transform,zIndex:cs.zIndex,pointerEvents:cs.pointerEvents},
      namedLoader, observedTransient: observed.has(el),
      reconHistory: history.get(el) || 'not-recorded'});
    if (overlays.length >= 24) { scanLimited = true; break; }
  }
  const readyState = document.readyState;
  const fontsReady = !document.fonts || document.fonts.status === 'loaded';
  return {schemaVersion:1, readyState, fontsReady, scanLimited, overlays, ambiguousMatches,
    sharedSelectorMatches: [...shared].map(([selector, matches]) => ({selector, matches})),
    unmeasurable: scanLimited || !!ambiguousMatches.length,
    ready: !!document.body && readyState === 'complete' && fontsReady && !scanLimited &&
      !overlays.length && !ambiguousMatches.length};
})()"""
