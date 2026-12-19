"""Preserve paragraph boundaries across a second HTML parse.

Run on complete, sanitized, post-hydration body markup. This is not an HTML
sanitizer. A DOM API may place a block inside a paragraph, but parsing the
serialized markup would close that paragraph early. Use a temporary div and
restore only these tagged nodes with restoreCapturedParagraphs before mounting.
"""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
from pathlib import Path

_MARK = "data-ucs-paragraph"
_BLOCK = frozenset(
    "address article aside blockquote details dialog div dl fieldset figcaption figure footer "
    "form h1 h2 h3 h4 h5 h6 header hgroup hr li main menu nav ol pre search section table ul".split()
)


class _Boundaries(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__(convert_charrefs=False)
        self.lines = [0]
        self.lines.extend(i + 1 for i, char in enumerate(html) if char == "\n")
        self.paragraph_start: int | None = None
        self.has_block = False
        self.edits: list[tuple[int, str]] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "iframe", "object", "embed"}:
            raise ValueError("Sanitize the captured markup before protecting paragraphs")
        if any(key == _MARK for key, _ in attrs):
            raise ValueError("Reserved paragraph marker already present")
        if tag == "p":
            if self.paragraph_start is not None:
                raise ValueError("Ambiguous nested paragraphs")
            self.paragraph_start = self._offset() + 1
            self.has_block = False
        elif self.paragraph_start is not None and tag in _BLOCK:
            self.has_block = True

    def handle_endtag(self, tag: str) -> None:
        if tag != "p":
            return
        if self.paragraph_start is None:
            raise ValueError("Unmatched closing paragraph")
        if self.has_block:
            self.edits.extend(
                [(self.paragraph_start, f'div {_MARK}=""'), (self._offset() + 2, "div")]
            )
        self.paragraph_start = None


def protect_paragraphs(html: str) -> str:
    """Change just the affected tag names, leaving all text and attributes intact."""
    parser = _Boundaries(html)
    parser.feed(html)
    parser.close()
    if parser.paragraph_start is not None:
        raise ValueError("Incomplete paragraph")
    chunks = []
    last = 0
    for offset, replacement in parser.edits:
        if html[offset].lower() != "p":
            raise ValueError("Expected a serialized paragraph boundary")
        chunks.extend([html[last:offset], replacement])
        last = offset + 1
    return "".join([*chunks, html[last:]])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    result = protect_paragraphs(args.input.read_text(encoding="utf-8"))
    with args.output.open("x", encoding="utf-8") as output:
        output.write(result)
