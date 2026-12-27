"""Read-only current-page readiness, independent of canvas frame stability.

Overlay receipts reuse load-lifecycle's selector/bbox/initialStyle fields.
This is a measurement prerequisite, not proof of intro timing parity.
"""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .load_lifecycle import summarize_post_exit

DEFAULT_TIMEOUT_MS = 15_000
MAX_TIMEOUT_MS = 120_000
# One sampling interval of the load probe.
STACK_STEP_MS = 100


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


def _names(row: dict[str, Any]) -> tuple[Any, ...] | None:
    identity = row.get("identity")
    if not isinstance(identity, dict) or identity.get("schemaVersion") != 1 or identity.get("truncated"):
        return None
    classes, attributes = identity.get("classes"), identity.get("attributes")
    if not isinstance(classes, list) or not isinstance(attributes, dict) or not (identity.get("id") or classes):
        return None
    return identity.get("tag"), identity.get("id"), tuple(sorted(classes)), tuple(sorted(attributes.items()))


def _covers(names: tuple[Any, ...], other: tuple[Any, ...]) -> bool:
    """The other layer answers to these names and has at least one class more."""
    tag, identifier, classes, attributes = names
    return bool(other[0] == tag and other[1] == identifier and set(classes) < set(other[2]) and set(attributes) <= set(other[3]))


def _stayed_twins(row: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Layers that recon saw stay although the names of this gone row describe them too.

    A site builder puts one class on many wrappers: `w-embed` inside the loader
    left, and `video-background w-embed` behind the hero never does.
    """
    names = _names(row)
    if names is None:
        return []
    return [other["identity"] for other in rows
            if other.get("exitMs") is None and (twin := _names(other)) is not None and _covers(names, twin)]


def _copies_that_stayed(row: dict[str, Any], rows: list[dict[str, Any]]) -> int:
    """How many equal layers were there before this one came and stayed for a second after it had left."""
    names, first, left = _names(row), row.get("firstSeenMs"), row.get("exitMs")
    if names is None or not isinstance(first, int | float) or not isinstance(left, int | float):
        return 0
    spans = [(other.get("firstSeenMs"), other.get("lastSeenMs")) for other in rows if other.get("exitMs") is None and _names(other) == names]
    return sum(isinstance(start, int | float) and isinstance(end, int | float) and start < first and end >= left + 1000 for start, end in spans)


REMAINING = r"""(() => { const rows = __ROWS__; return rows.map(({selector, area, classes}) => {
  let nodes = []; try { nodes = [...document.querySelectorAll(selector)]; } catch (_) { return []; }
  const found = new Map();
  for (const el of nodes.slice(0, 200)) {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (!['fixed', 'absolute'].includes(s.position)) continue;
    const names = [...el.classList].sort(), like = names.length === classes.length;
    // The background of a section further down is as large, but it covers nothing here.
    const seen = Math.max(0, Math.min(innerWidth, r.right) - Math.max(0, r.left)) * Math.max(0, Math.min(innerHeight, r.bottom) - Math.max(0, r.top));
    if (like && seen >= area / 2) return [];
    if (!found.has(names.join(' ')) && found.size < 24) found.set(names.join(' '),
      {tag: el.tagName.toLowerCase(), id: el.id || '', classes: names, like});
  }
  return [...found.values()]; }); })()"""


def record_remaining(evaluate: Callable[[str], Any], rows: list[dict[str, Any]]) -> None:
    """After the intro, note on each layer that left which elements still answer to its selector.

    A cover can carry a class as plain as `bg`, which button backgrounds share. A row
    gets nothing when a layer of its own kind and size is still there.
    """
    asked = [row for row in rows if type(row.get("exitMs")) in (int, float) and _names(row) is not None
             and isinstance(row.get("selector"), str) and _share(row) is not None]
    if not asked:
        return
    found = evaluate(REMAINING.replace("__ROWS__", json.dumps([
        {"selector": row["selector"], "area": row["bbox"]["width"] * row["bbox"]["height"], "classes": row["identity"]["classes"]} for row in asked])))
    if not isinstance(found, list) or len(found) != len(asked):
        return
    for row, layers in zip(asked, found):
        if isinstance(layers, list) and layers and all(isinstance(layer, dict) and isinstance(layer.get("classes"), list) for layer in layers):
            row["remaining"] = layers


def _share(row: dict[str, Any]) -> float | None:
    """The part of the recon window that this layer covered."""
    box = row.get("bbox")
    if not isinstance(box, dict) or any(type(box.get(key)) not in (int, float) or box[key] <= 0 for key in ("width", "height")):
        return None
    return float(box["width"] * box["height"]) / (1440 * 900)


def _remaining(row: dict[str, Any]) -> dict[str, Any]:
    """Which live matches of this row are known not to be the layer that left."""
    layers = [layer for layer in row.get("remaining") or [] if isinstance(layer, dict)]
    share = _share(row)
    return {"others": [layer for layer in layers if not layer.get("like")],
            # Same names, so only the size tells them apart. A cover is judged as a part of the window it is in.
            "smallerThan": share / 2 if share is not None and any(layer.get("like") for layer in layers) else 0}


def _stacked_layers(rows: list[dict[str, Any]]) -> set[int]:
    """Rows of a slide stack: equal layers hidden in one step while a like layer stayed.

    A carousel puts its slides on top of each other and then shows one. The slide
    that stays has the same tag and at least the same classes, so waiting for it
    to leave would never end. A cover that leaves alone is not part of a stack.
    """
    found: set[int] = set()
    exits: dict[tuple[Any, ...], list[int]] = {}
    for index, row in enumerate(rows):
        names = _names(row)
        if names is not None and type(row.get("exitMs")) in (int, float):
            exits.setdefault(names, []).append(index)
    stayed = [names for row in rows if row.get("exitMs") is None and (names := _names(row)) is not None]
    for names, members in exits.items():
        times = [float(rows[index]["exitMs"]) for index in members]
        if (len(members) > 1 and max(times) - min(times) <= STACK_STEP_MS
                and any(_covers(names, other) for other in stayed)):
            found.update(members)
    return found


def _kept_layers(data: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Layers that recon saw stay after the last cover of the intro had left, and when that was.

    A page can keep its loader element for good, as a clear layer that holds the logo.
    Without a cover that left there is no proof that the intro had ended.
    """
    exits = [float(row["exitMs"]) for row in rows if type(row.get("exitMs")) in (int, float)]
    # A limited scan of a large page can miss a layer, but not change what it says about one that it followed.
    if not exits or data.get("status") != "captured" or data.get("overlaysTruncated") is not False:
        return {"after": None, "identities": []}
    last = max(exits)
    return {"after": last, "identities": [row["identity"] for row in rows if row.get("exitMs") is None and _names(row) is not None
                                          and type(row.get("lastSeenMs")) in (int, float) and row["lastSeenMs"] > last + 1000]}


def probe(tmp_dir: Path) -> str:
    """Reuse nearby captured transient selectors, never persistent canvas/consent rows."""
    selectors: list[dict[str, object]] = []
    kept: dict[str, Any] = {"after": None, "identities": []}
    for directory in (tmp_dir, *list(tmp_dir.parents)[:7]):
        path = directory / "load-lifecycle-summary.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = data.get("overlays", []) if isinstance(data, dict) else []
            rows = [row for row in rows[:24] if isinstance(row, dict)]
            stacked = _stacked_layers(rows)
            kept = _kept_layers(data, rows)
            selectors = [{"selector": row["selector"], "identity": row.get("identity"), "stayed": _stayed_twins(row, rows), "copies": _copies_that_stayed(row, rows),
                          "remaining": _remaining(row), "noted": bool(row.get("remaining")),
                          "reconHistory": _history(data, row)}
                         for index, row in enumerate(rows) if index not in stacked
                         and isinstance(row.get("selector"), str)
                         and type(row.get("exitMs")) in (int, float)]
        except (OSError, ValueError, TypeError):
            pass
        break
    return PROBE.replace("__OBSERVED_SELECTORS__", json.dumps(selectors)).replace("__KEPT_LAYERS__", json.dumps(kept))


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
  // The reference kept these layers. One is over when it is clear, lets the pointer through
  // and the page is older than the last cover was on the reference.
  const kept = __KEPT_LAYERS__;
  const clear = el => { const s = getComputedStyle(el);
    return s.pointerEvents === 'none' && s.backgroundImage === 'none' && /^(?:transparent|rgba\(.*, 0\))$/.test(s.backgroundColor) &&
      (!s.backdropFilter || s.backdropFilter === 'none'); };
  const introOver = kept.after !== null && performance.now() >= kept.after + 1000;
  for (const row of __OBSERVED_SELECTORS__) {
    const selector = row.selector;
    try {
      const matches = document.querySelectorAll(selector);
      for (const el of matches) {
        // Lifecycle only records positioned overlays. A removed loader's path
        // can be occupied by ordinary content after reload or hydration.
        if (!['fixed', 'absolute'].includes(getComputedStyle(el).position)) continue;
        if (row.stayed.some(identity => identityMatches(el, identity) === true)) continue;
        const names = Array.from(el.classList), box = el.getBoundingClientRect();
        const seen = Math.max(0, Math.min(innerWidth, box.right) - Math.max(0, box.left)) *
          Math.max(0, Math.min(innerHeight, box.bottom) - Math.max(0, box.top));
        if (row.remaining.others.some(other => other.tag === el.tagName.toLowerCase() && other.id === (el.id || '') &&
            other.classes.length === names.length && other.classes.every(name => names.includes(name)))) continue;
        if (row.identity && names.length === (row.identity.classes || []).length &&
            seen < innerWidth * innerHeight * row.remaining.smallerThan) continue;
        // The page showed a second copy of a layer for a while. What is left is the layer that was there before.
        if (introOver && matches.length <= row.copies && clear(el)) continue;
        const matchesIdentity = identityMatches(el, row.identity);
        if (matchesIdentity === true) {
          // A selector that now names several elements cannot say which one was the
          // overlay that left: slides and cards share one class. Such a row is listed
          // and decides nothing, unless recon noted what else answers to it: then only
          // the loader itself is left here. A loader named as one is still found below.
          if (matches.length > 1 && !row.noted) { shared.set(selector, matches.length); continue; }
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
  const keptLayers = !introOver ? [] :
    [...candidates].filter(el => !observed.has(el) && clear(el) && kept.identities.some(identity => identityMatches(el, identity) === true));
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
    // Small parts of a kept layer, such as its logo, stay with it. A part that covers the page does not.
    if (!observed.has(el) && !ambiguous.has(el) && keptLayers.some(layer => layer === el ||
        (layer.contains(el) && (area < innerWidth * innerHeight * 0.1 || clear(el))))) continue;
    let visible = true;
    for (let parent = el.parentElement; parent; parent = parent.parentElement) {
      const style = getComputedStyle(parent);
      if (style.display === 'none' || Number(style.opacity) <= 0) {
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
