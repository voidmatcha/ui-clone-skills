"""Browser scripts for the scroll drivers used by fast recon and QA.

The returned scripts are IIFEs because agent-browser evaluates expressions.
Keep driver selection in one place so capture and verification use the same
coordinate system on sites with virtual scrolling.
"""

from __future__ import annotations

import json

_LOCOMOTIVE = (
    "const locomotiveRoot = Array.from(document.querySelectorAll('*')).find(el => "
    "typeof el.scroller?.scrollTo === 'function' && "
    "Number.isFinite(el.scroller?.scroll?.instance?.limit?.y));"
    " const locomotive = locomotiveRoot?.scroller;"
)
_ELEMENT_ROOT = (
    "const root = Array.from(document.querySelectorAll('.lenis, [data-scroll-container]'))"
    ".find(el => el.scrollHeight > el.clientHeight + 2 && "
    "getComputedStyle(el).overflowY !== 'clip');"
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
        " if (locomotive) return locomotive.scroll.instance.limit.y + innerHeight;"
        f" {_ELEMENT_ROOT}"
        " return root ? root.scrollHeight : nativeHeight; })()"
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
        f" {_ELEMENT_ROOT}"
        " if (root) { root.scrollTop = y; return root.scrollTop; }"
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
        f" {_ELEMENT_ROOT}"
        " if (root) return root.scrollTop || 0;"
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
        f" {_ELEMENT_ROOT}"
        " if (root) return JSON.stringify({driver: 'element', offset: root.scrollTop || 0});"
        " return JSON.stringify({driver: 'native', offset: window.scrollY || 0}); })()"
    )
