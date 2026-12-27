"""ui_clone.fast.qa_dom_strategy — Fast QA: tell captured markup from components by reading the clone's source."""

from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path
from typing import Any

CAPTURED_MARKUP_MIN_BYTES = 10_000
CAPTURED_MARKUP_MAX_JSON_BYTES = 16_000_000
_SOURCE_SUFFIXES = (".tsx", ".jsx", ".ts", ".js", ".vue", ".svelte")
_INJECTION_RE = re.compile(r"dangerouslySetInnerHTML|v-html|\{@html|\.innerHTML\s*=")
_HTML_TAG_RE = re.compile(r"<[a-z][^>]*>", re.IGNORECASE)
_LITERAL_INNER_HTML_RE = re.compile(
    r"\.innerHTML\s*=\s*(?P<quote>['\"`])(?P<body>(?:\\.|(?!(?P=quote)).)*)(?P=quote)",
    re.DOTALL,
)


def _unclassified_injection(text: str) -> bool:
    """Ignore an empty string and small, static SVG literals assigned directly to innerHTML."""
    def replace(match: re.Match[str]) -> str:
        body = match.group("body").strip()
        if not body:
            return ""
        if (len(body) < CAPTURED_MARKUP_MIN_BYTES and "${" not in body
                and re.fullmatch(r"<svg\b[^>]*>.*</svg\s*>", body, re.IGNORECASE | re.DOTALL)):
            return ""
        return match.group(0)

    return _INJECTION_RE.search(_LITERAL_INNER_HTML_RE.sub(replace, text)) is not None


def _contains_large_html_string(value: Any, *, html_key: bool = False) -> bool:
    if isinstance(value, str):
        return (
            len(value.encode("utf-8")) >= CAPTURED_MARKUP_MIN_BYTES
            and _HTML_TAG_RE.search(value) is not None
            and "</" in value
            and (html_key or value.count("<") >= 20)
        )
    if isinstance(value, dict):
        return any(
            _contains_large_html_string(child, html_key=str(key).lower() in {"html", "markup", "outerhtml", "body"})
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(_contains_large_html_string(child) for child in value)
    return False


def _substantial_html_body(path: Path) -> bool:
    """Ignore scripts, styles and comments in otherwise empty application shells."""
    if not path.is_file() or path.stat().st_size < CAPTURED_MARKUP_MIN_BYTES:
        return False
    html = path.read_text(encoding="utf-8", errors="replace")
    cleaned = re.sub(
        r"<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>",
        "", html, flags=re.IGNORECASE | re.DOTALL,
    )
    body = re.search(r"<body\b[^>]*>(.*?)</body\s*>", cleaned, re.IGNORECASE | re.DOTALL)
    return bool(body and len(_HTML_TAG_RE.findall(body.group(1))) >= 20)


def _prerendered_from_source(src: Path, page: Path) -> bool:
    """True when authored JSX accounts for the prerendered page.

    Nine of ten words of the built page stand in the source, the source has JSX of
    its own, and no other source file stores markup that a parser could render.
    """
    html = re.sub(r"<!--.*?-->|<(script|style|svg)\b[^>]*>.*?</\1\s*>", " ",
                  page.read_text(encoding="utf-8", errors="replace"), flags=re.IGNORECASE | re.DOTALL)
    body = html[html.lower().find("<body"):]
    words = set(re.findall(r"[^\W\d_]{4,}", unescape(re.sub(r"<[^>]*>", " ", body))))
    source: set[str] = set()
    jsx = 0
    for path in src.rglob("*"):
        if path.suffix not in (*_SOURCE_SUFFIXES, ".json", ".html") or "node_modules" in path.parts or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        tags = len(_HTML_TAG_RE.findall(text))
        if path.suffix in (".tsx", ".jsx"):
            jsx += tags
        elif tags >= 20:
            return False
        source.update(re.findall(r"[^\W\d_]{4,}", unescape(text)))
    return jsx >= 20 and len(words) >= 20 and len(words & source) >= 0.9 * len(words)


_DECLARED_CAPTURE = re.compile(r"\s*(?://|/\*+)\s*captured markup\b", re.IGNORECASE)


def detect_dom_strategy(impl_root: Path | None) -> dict[str, Any]:
    """Label how the clone renders its DOM.

    `captured-markup`: substantial entry markup or HTML injected by source
    code, or a source file whose opening comment declares captured markup.
    `components`: no such evidence found. `unknown`: missing source,
    an ambiguous injection, or substantial markup only in build output.
    """
    if impl_root is None or not impl_root.is_dir():
        return {"strategy": "unknown"}
    src = impl_root / "src" if (impl_root / "src").is_dir() else impl_root
    markup_roots = [src]
    public = impl_root / "public"
    if public.is_dir() and public != src:
        markup_roots.append(public)
    # Vite serves root index.html verbatim. A captured SSR body can live there
    # without any source-level innerHTML call, while CSS/scripts may account for
    # most of the file's bytes. Count actual body tags after removing those
    # blocks so a large but otherwise empty app shell stays "components".
    root_index = impl_root / "index.html"
    root_markup = [root_index] if _substantial_html_body(root_index) else []
    injectors: list[str] = []
    declared: list[str] = []
    for path in src.rglob("*"):
        if path.suffix not in _SOURCE_SUFFIXES or "node_modules" in path.parts or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if _unclassified_injection(text):
            injectors.append(str(path.relative_to(impl_root)))
        if _DECLARED_CAPTURE.match(text):
            declared.append(str(path.relative_to(impl_root)))
    if declared:
        # Markup converted to JSX leaves no stored HTML, so its author's label is the evidence.
        found: dict[str, Any] = {"strategy": "captured-markup", "markup": sorted(declared)}
        if injectors:
            found["injectedBy"] = injectors
        return found
    if not injectors and not root_markup:
        # A bundler can prerender components or attach behavior to a capture.
        # The output alone cannot distinguish those cases, so its words must stand in the source.
        built = impl_root / "dist" / "index.html"
        if _substantial_html_body(built):
            if _prerendered_from_source(src, built):
                return {"strategy": "components", "prerendered": ["dist/index.html"]}
            return {"strategy": "unknown", "builtMarkup": ["dist/index.html"]}
        return {"strategy": "components"}
    large_html = [
        path for root in markup_roots for path in root.rglob("*.html")
        if "node_modules" not in path.parts and path not in root_markup and path.stat().st_size >= CAPTURED_MARKUP_MIN_BYTES
    ]
    large_json: list[Path] = []
    for root in markup_roots:
        for path in root.rglob("*.json"):
            if "node_modules" in path.parts or not path.is_file():
                continue
            size = path.stat().st_size
            if not CAPTURED_MARKUP_MIN_BYTES <= size <= CAPTURED_MARKUP_MAX_JSON_BYTES:
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if _contains_large_html_string(value):
                large_json.append(path)
    if root_markup or large_html or large_json:
        result: dict[str, Any] = {
            "strategy": "captured-markup",
            "markup": [str(path.relative_to(impl_root)) for path in root_markup + large_html + large_json],
        }
        if injectors:
            result["injectedBy"] = injectors
        return result
    return {"strategy": "unknown", "injectedBy": injectors}
