"""Literal source search with bounded output; captured files remain untouched."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

EXTENSIONS = {".js", ".mjs", ".cjs", ".html", ".css", ".json"}
MAX_MATCH_TEXT = 240


def bounded_integer(maximum: int) -> Callable[[str], int]:
    def parse(value: str) -> int:
        try:
            result = int(value)
        except ValueError as error:
            raise argparse.ArgumentTypeError("must be an integer") from error
        if not 0 <= result <= maximum:
            raise argparse.ArgumentTypeError(f"must be between 0 and {maximum}")
        return result

    return parse


def excerpt(line: str, start: int, length: int, context: int) -> str:
    """Keep a long search term from defeating the output bound."""
    end = start + length
    match = line[start:end]
    if length > MAX_MATCH_TEXT:
        match = match[: MAX_MATCH_TEXT // 2] + "…" + match[-MAX_MATCH_TEXT // 2 :]
    left = max(0, start - context)
    right = min(len(line), end + context)
    snippet = ("…" if left else "") + line[left:start] + match + line[end:right]
    snippet += "…" if right < len(line) else ""
    # Quotes and escapes make control characters and embedded newlines unambiguous.
    return json.dumps(snippet, ensure_ascii=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref_dir", type=Path)
    parser.add_argument("pattern", help="fixed literal text, not a regular expression")
    parser.add_argument("--limit", type=bounded_integer(100), default=20)
    parser.add_argument("--context", type=bounded_integer(500), default=120)
    args = parser.parse_args()
    if not args.ref_dir.is_dir():
        parser.error(f"ref-dir not found: {args.ref_dir}")
    if not args.pattern:
        parser.error("pattern must not be empty")
    if "\n" in args.pattern or "\r" in args.pattern:
        parser.error("pattern must be a single-line literal")
    if args.limit == 0:
        parser.error("--limit must be between 1 and 100")

    matches = shown = files = 0
    try:
        for name in ("bundles", "html", "css"):
            directory = args.ref_dir / name
            if not directory.is_dir() or directory.is_symlink():
                continue
            for path in sorted(directory.rglob("*")):
                if path.is_symlink() or not path.is_file() or path.suffix not in EXTENSIONS:
                    continue
                data = path.read_bytes()
                if b"\0" in data:
                    continue
                files += 1
                for line_number, line in enumerate(data.decode("utf-8", errors="replace").split("\n"), 1):
                    line = line.removesuffix("\r")
                    offset = 0
                    while (start := line.find(args.pattern, offset)) != -1:
                        matches += 1
                        if shown < args.limit:
                            print(f"{path}:{line_number}:{start + 1}:{excerpt(line, start, len(args.pattern), args.context)}")
                            shown += 1
                        offset = start + len(args.pattern)
    except OSError as error:
        print(f"bundle-grep: search failed: {error}", file=sys.stderr)
        return 2
    print(
        f"bundle-grep: matches={matches} shown={shown} omitted={matches - shown} "
        f"truncated={'yes' if matches > shown else 'no'} files={files}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
