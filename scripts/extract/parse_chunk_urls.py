"""Normalize a bundle URL list from browser eval or newline input."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urlparse


def parse_urls(raw: str) -> list[str]:
    value = raw.strip()
    if not value:
        return []

    candidates: list[object] | None = None
    for _ in range(3):
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            break
        if isinstance(decoded, list):
            candidates = decoded
            break
        if isinstance(decoded, str):
            value = decoded.strip()
            continue
        raise ValueError("unsupported JSON URL-list shape; expected an array of strings")
    else:
        raise ValueError("URL list is encoded too many times")

    if candidates is None:
        if value.startswith(("[", "{", '"')):
            raise ValueError("malformed JSON URL list")
        candidates = [line.strip() for line in value.splitlines() if line.strip()]

    urls: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, str):
            raise ValueError("URL list contains a non-string item")
        url = candidate.strip()
        if any(ord(char) < 32 or ord(char) == 127 for char in url):
            raise ValueError("URL list contains an embedded control character")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("URL list contains a non-HTTP(S) URL")
        if url not in seen:
            urls.append(url)
            seen.add(url)
    return urls


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: parse_chunk_urls.py <url-list-file|->", file=sys.stderr)
        return 2
    try:
        raw = sys.stdin.read() if sys.argv[1] == "-" else Path(sys.argv[1]).read_text(encoding="utf-8")
        for url in parse_urls(raw):
            print(url)
    except (OSError, ValueError) as exc:
        print(f"invalid URL list: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
