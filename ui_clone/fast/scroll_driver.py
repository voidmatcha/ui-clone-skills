"""Browser scripts for the scroll drivers used by fast recon and QA.

The returned scripts are IIFEs because agent-browser evaluates expressions.
Keep driver selection in one place so capture and verification use the same
coordinate system on sites with virtual scrolling.
"""

from __future__ import annotations

import json
from typing import Any

_LOCOMOTIVE = (
    "const locomotiveElements = Array.from(document.querySelectorAll('*'));"
    " const isLocomotive = value => value && typeof value === 'object' && "
    "typeof value.scrollTo === 'function' && "
    "Number.isFinite(value.scroll?.instance?.limit?.y) && value.scroll.instance.limit.y >= 0 && "
    "Number.isFinite(value.scroll?.instance?.scroll?.y);"
    " const locomotiveRoot = locomotiveElements.find(el => isLocomotive(el.scroller));"
    # Classic scripts often store the instance in top-level `let scroll`, which
    # is visible to eval but is not window.scroll (the native browser function).
    # Require the known instance shape and a live root binding before using it.
    " const lexicalLocomotive = (() => { try {"
    " return typeof scroll === 'undefined' ? null : scroll; } catch (_) { return null; } })();"
    " const locomotive = locomotiveRoot?.scroller || (isLocomotive(lexicalLocomotive) && "
    "locomotiveElements.some(el => el === lexicalLocomotive.el || "
    "el === lexicalLocomotive.options?.el || el === lexicalLocomotive.scroll?.el) "
    "? lexicalLocomotive : null);"
)
_ELEMENT_ROOT = (
    "const root = Array.from(document.querySelectorAll('.lenis, [data-scroll-container]'))"
    ".find(el => el.scrollHeight > el.clientHeight + 2 && "
    "getComputedStyle(el).overflowY !== 'clip');"
)
# Dominant-scroller fallback. Reached only after lenis/Locomotive returned, so
# it never competes with them. It applies only when the document itself cannot
# scroll and no `.lenis`/`[data-scroll-container]` root matched. The size
# thresholds keep carousels, menus, and modals from outranking the main
# scroller; the widest scrollable extent wins and DOM order breaks ties.
_DOMINANT = (
    "const docScrollable = Math.max(document.documentElement.scrollHeight, "
    "document.body.scrollHeight) > innerHeight + 2;"
    " const dominant = (() => { if (root || docScrollable) return null;"
    " let best = null; let bestExtent = 0;"
    " for (const el of Array.from(document.querySelectorAll('*'))) {"
    " const cs = getComputedStyle(el);"
    " if (cs.overflowY !== 'auto' && cs.overflowY !== 'scroll') continue;"
    " if (cs.display === 'none') continue;"
    " if (!(el.scrollHeight > el.clientHeight + 2)) continue;"
    " if (!(el.clientHeight >= 0.6 * innerHeight && el.clientWidth >= 0.6 * innerWidth)) continue;"
    " const extent = el.scrollHeight - el.clientHeight;"
    " if (extent > bestExtent) { best = el; bestExtent = extent; } }"
    " return best; })();"
    " const scroller = root || dominant;"
)
_DESCRIBE = (
    "const describe = el => ({tag: String(el.tagName || '').toLowerCase(),"
    " dataSlot: (el.getAttribute && el.getAttribute('data-slot')) || '',"
    " id: el.id || '',"
    " classes: String(el.className || '').split(/\\s+/).filter(Boolean).slice(0, 3).join(' '),"
    " scrollHeight: el.scrollHeight, clientHeight: el.clientHeight});"
)


def height_script() -> str:
    """Return the reachable height of the driver that will actually scroll."""
    return (
        "(() => { const nativeHeight = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);"
        " const l = window.lenis;"
        " const custom = !!(l && l.options && l.options.wrapper && l.options.wrapper !== window);"
        " if (l && typeof l.scrollTo === 'function') return custom && Number.isFinite(l.limit)"
        " ? l.limit + innerHeight : nativeHeight;"
        f" {_LOCOMOTIVE}"
        # Locomotive 4 Core/Native stores the initial document height in limit.y.
        # Only Smooth owns setScrollLimit(), replacing it with height - viewport.
        # Inspect the active engine, not smooth options that mobile can override.
        " if (locomotive) {"
        " const nativeEngine = locomotive.scroll.namespace === 'locomotive' && "
        "typeof locomotive.scroll.setScrollLimit !== 'function';"
        " return nativeEngine ? nativeHeight : locomotive.scroll.instance.limit.y + innerHeight; }"
        f" {_ELEMENT_ROOT} {_DOMINANT}"
        " return scroller ? scroller.scrollHeight : nativeHeight; })()"
    )


def scroll_script(offset: float) -> str:
    """Request an offset from the active driver without native fallback masking it."""
    return (
        "(() => { const y = "
        + json.dumps(max(0, offset))
        + "; if (window.lenis && typeof window.lenis.scrollTo === 'function') {"
        " window.lenis.scrollTo(y, { immediate: true, force: true }); return y; }"
        f" {_LOCOMOTIVE}"
        " if (locomotive) { locomotive.scrollTo(y, { duration: 0, disableLerp: true }); return y; }"
        f" {_ELEMENT_ROOT} {_DOMINANT}"
        " if (scroller) { scroller.scrollTop = y; return scroller.scrollTop; }"
        " window.scrollTo({top: y, behavior: 'instant'}); return y; })()"
    )


def position_script() -> str:
    """Read the offset from the same driver chosen by ``scroll_script``."""
    return (
        "(() => { const l = window.lenis;"
        " if (l && typeof l.scrollTo === 'function') return Number.isFinite(l.scroll)"
        " ? l.scroll : window.scrollY || 0;"
        f" {_LOCOMOTIVE}"
        " if (locomotive) return Number(locomotive.scroll.instance.scroll.y) || 0;"
        f" {_ELEMENT_ROOT} {_DOMINANT}"
        " if (scroller) return scroller.scrollTop || 0;"
        " return window.scrollY || 0; })()"
    )


def diagnostic_script() -> str:
    """Describe the chosen driver and its observed offset after activation."""
    return (
        "(() => { const l = window.lenis;"
        " if (l && typeof l.scrollTo === 'function') return JSON.stringify({driver: 'lenis',"
        " offset: Number.isFinite(l.scroll) ? l.scroll : window.scrollY || 0});"
        f" {_LOCOMOTIVE}"
        " if (locomotive) return JSON.stringify({driver: 'locomotive',"
        " offset: Number(locomotive.scroll.instance.scroll.y) || 0});"
        f" {_ELEMENT_ROOT} {_DOMINANT}"
        " if (scroller) return JSON.stringify({driver: 'element', offset: scroller.scrollTop || 0});"
        " return JSON.stringify({driver: 'native', offset: window.scrollY || 0}); })()"
    )


def driver_script() -> str:
    """Return a JSON receipt of the chosen driver and a stable element descriptor.

    ``via`` is ``root`` for a ``.lenis``/``[data-scroll-container]`` element,
    ``dominant`` for the fallback inner scroller, and empty otherwise.
    """
    return (
        "(() => { const l = window.lenis;"
        " if (l && typeof l.scrollTo === 'function') return JSON.stringify({driver: 'lenis'});"
        f" {_LOCOMOTIVE}"
        " if (locomotive) return JSON.stringify({driver: 'locomotive'});"
        f" {_ELEMENT_ROOT} {_DOMINANT} {_DESCRIBE}"
        " if (scroller) return JSON.stringify({driver: 'element', via: root ? 'root' : 'dominant',"
        " descriptor: describe(scroller)});"
        " return JSON.stringify({driver: 'native'}); })()"
    )


def parse_driver(raw: object) -> dict[str, Any] | None:
    """Parse a ``driver_script`` result; None when it is not a driver receipt."""
    value: object = raw
    for _ in range(2):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return None
    if isinstance(value, dict) and isinstance(value.get("driver"), str):
        return value
    return None


def driver_mismatch(ref: dict[str, Any] | None, impl: dict[str, Any] | None) -> str | None:
    """Reason the two sides scroll different things, or None when comparable.

    Only fires when a side uses the dominant-scroller fallback, so pages that
    already measured under lenis, Locomotive, a root element, or the document
    keep today's behavior. A side that could not report a receipt is not judged.
    Element names and selection paths are diagnostic only: rebuilt markup can
    differ while preserving coordinates. QA checks heights and reached offsets.
    """
    if not ref or not impl:
        return None
    if ref.get("via") != "dominant" and impl.get("via") != "dominant":
        return None
    if ref.get("driver") != impl.get("driver"):
        return (
            "reference and implementation scroll different drivers "
            f"(reference={_label(ref)}, implementation={_label(impl)}); "
            "scroll comparison would mix coordinate systems"
        )
    return None


def _label(receipt: dict[str, Any]) -> str:
    desc = receipt.get("descriptor")
    if not isinstance(desc, dict):
        return str(receipt.get("driver"))
    slot = f"[data-slot={desc['dataSlot']}]" if desc.get("dataSlot") else ""
    ident = f"#{desc['id']}" if desc.get("id") else ""
    classes = f".{desc['classes'].replace(' ', '.')}" if desc.get("classes") else ""
    via = receipt.get("via") or "element"
    return f"{via}:{desc.get('tag')}{ident}{slot}{classes}"
