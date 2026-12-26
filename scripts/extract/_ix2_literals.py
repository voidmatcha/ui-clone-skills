"""Bounded, non-executing parser for the literal subset used by IX2 configs."""

from __future__ import annotations

import json
import math
import re
from typing import Any


class LiteralError(ValueError):
    """Unsupported, ambiguous or oversized source literal."""


def parse_literal(text: str) -> Any:
    """Parse objects, arrays and scalar literals; reject executable expressions."""
    if len(text) > 200_000:
        raise LiteralError("literal exceeds size limit")
    position = 0
    tokens = 0

    def whitespace() -> None:
        nonlocal position
        while position < len(text) and text[position].isspace():
            position += 1

    def string() -> str:
        nonlocal position
        quote = text[position]
        position += 1
        output: list[str] = []
        escapes = {
            "n": "\n",
            "r": "\r",
            "t": "\t",
            "b": "\b",
            "f": "\f",
            "/": "/",
            "\\": "\\",
            '"': '"',
            "'": "'",
        }
        while position < len(text):
            char = text[position]
            position += 1
            if char == quote:
                return "".join(output)
            if ord(char) < 32:
                raise LiteralError("control character")
            if char == "\\":
                if position >= len(text):
                    raise LiteralError("unfinished escape")
                char = text[position]
                position += 1
                if char == "u":
                    digits = text[position : position + 4]
                    if not re.fullmatch("[0-9a-fA-F]{4}", digits):
                        raise LiteralError("invalid unicode escape")
                    output.append(chr(int(digits, 16)))
                    position += 4
                    continue
                if char not in escapes:
                    raise LiteralError("unsupported escape")
                char = escapes[char]
            output.append(char)
        raise LiteralError("unfinished string")

    def value(depth: int = 0) -> Any:
        nonlocal position, tokens
        tokens += 1
        if depth > 32 or tokens > 50_000:
            raise LiteralError("literal complexity limit")
        whitespace()
        if position >= len(text):
            raise LiteralError("missing value")
        char = text[position]
        if char in "\"'":
            return string()
        if char in "{[":
            is_object = char == "{"
            closing = "}" if is_object else "]"
            position += 1
            obj: dict[str, Any] = {}
            array: list[Any] = []
            whitespace()
            while position < len(text) and text[position] != closing:
                if is_object:
                    if text[position] in "\"'":
                        key = string()
                    else:
                        match = re.match(r"[A-Za-z_$][\w$]*", text[position:])
                        if match is None:
                            raise LiteralError("nonliteral object key")
                        key = match.group()
                        position += len(key)
                    whitespace()
                    if position >= len(text) or text[position] != ":" or key in obj:
                        raise LiteralError("missing colon or duplicate key")
                    position += 1
                    obj[key] = value(depth + 1)
                else:
                    array.append(value(depth + 1))
                whitespace()
                if position >= len(text):
                    raise LiteralError("unfinished collection")
                if text[position] == closing:
                    break
                if text[position] != ",":
                    raise LiteralError("unsupported expression")
                position += 1
                whitespace()
            if position >= len(text):
                raise LiteralError("unfinished collection")
            position += 1
            return obj if is_object else array
        # Minifiers write true and false as !0 and !1, and long whole numbers in hex.
        short = re.match(r"!([01])(?![\w$.])|0[xX]([0-9a-fA-F]{1,13})(?![\w$.])", text[position:])
        if short is not None:
            position += len(short.group())
            return short.group(1) == "0" if short.group(1) else int(short.group(2), 16)
        match = re.match(
            r"(?:true|false|null)(?![\w$])|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?",
            text[position:],
        )
        if match is None:
            raise LiteralError("dynamic value")
        position += len(match.group())
        scalar = json.loads(match.group())
        if isinstance(scalar, float) and not math.isfinite(scalar):
            raise LiteralError("nonfinite number")
        return scalar

    result = value()
    whitespace()
    if position != len(text):
        raise LiteralError("trailing expression")
    return result
