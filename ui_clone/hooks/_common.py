"""Capture helpers shared with legacy element-evidence shell probes.

Default host hooks use :mod:`ui_clone.hooks._default`; this module deliberately
contains no pipeline, gate, goal, or state integration.
"""

from __future__ import annotations

from typing import Any

TARGET_MIN_SIZE = 8


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_bbox(value: object) -> bool:
    return isinstance(value, dict) and all(
        _is_number(value.get(key)) for key in ("x", "y", "width", "height")
    )


def target_sanity_problems(record: dict[str, Any]) -> list[str]:
    """Return reasons an element-probe record is not a usable target."""
    problems: list[str] = []
    count = record.get("matchCount")
    if not isinstance(count, int) or isinstance(count, bool):
        problems.append("matchCount not recorded")
    elif count != 1:
        problems.append(f"selector matches {count} element(s), expected exactly 1")

    bbox = record.get("bbox")
    if not _is_bbox(bbox):
        problems.append("bbox not recorded")
    else:
        assert isinstance(bbox, dict)
        width, height = float(bbox["width"]), float(bbox["height"])
        if width < TARGET_MIN_SIZE or height < TARGET_MIN_SIZE:
            problems.append(
                f"bbox {width:g}x{height:g} is degenerate "
                f"(minimum {TARGET_MIN_SIZE}x{TARGET_MIN_SIZE} CSS px)"
            )

    visibility = record.get("visibility")
    if record.get("visible") is not True or not isinstance(visibility, dict):
        hidden = visibility.get("hiddenBy") if isinstance(visibility, dict) else None
        detail = f" ({hidden})" if isinstance(hidden, str) and hidden else ""
        problems.append(f"element is not visible in the probed state{detail}")
    return problems
