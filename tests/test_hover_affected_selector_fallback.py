"""The hover affected-selector fallback must only name measurable targets.

pragadheesh run5 left `.expertise-card` and `.nav-icon` unmeasurable on the
reference side: the fallback rewrote `.expertise-list:has(.expertise-card:hover)
.expertise-card:not(:hover)` into a selector that excludes the hovered element
(found:false after pointer movement) and `.nav-icon:hover::after` into a
pseudo-element selector that querySelectorAll can never match.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "hover-state-compare.sh"


def _function() -> str:
    body = SCRIPT.read_text(encoding="utf-8")
    start = body.index("affected_selector_for_hover() {")
    end = body.index("\nPY\n}\n", start) + len("\nPY\n}\n")
    return body[start:end]


def _affected(tmp_path: Path, activation: str, selectors: list[str]) -> str:
    (tmp_path / "transition-spec.json").write_text("{}", encoding="utf-8")
    css = tmp_path / "hover-css-rules.json"
    css.write_text(
        json.dumps({"status": "pass", "rules": [{"selector": s} for s in selectors]}),
        encoding="utf-8",
    )
    script = (
        f'REF_DIR="{tmp_path}"; HOVER_CSS="{css}"\n'
        + _function()
        + '\naffected_selector_for_hover "$1"\n'
    )
    result = subprocess.run(
        ["bash", "-c", script, "bash", activation],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return result.stdout.strip()


def test_not_hover_sibling_dim_rule_is_not_an_affected_target(tmp_path: Path) -> None:
    affected = _affected(
        tmp_path,
        ".expertise-card",
        [
            ".expertise-list:has(.expertise-card:hover) .expertise-card:not(:hover)",
            ".expertise-list:has(.expertise-card:hover) .ecard-title",
            ".expertise-card:hover",
            ".expertise-card:hover .ecard-icon",
        ],
    )
    assert affected == ".expertise-card .ecard-icon"


def test_pseudo_element_target_falls_through_to_activation(tmp_path: Path) -> None:
    affected = _affected(
        tmp_path, ".nav-icon", [".nav-icon:hover::after", ".nav-icon:hover"]
    )
    assert affected == ""


def test_plain_descendant_rule_still_derives_affected(tmp_path: Path) -> None:
    affected = _affected(
        tmp_path,
        ".nav-link",
        [".nav-link:hover .nav-dot, .nav-link.active .nav-dot"],
    )
    assert affected == ".nav-link .nav-dot"


@pytest.mark.parametrize("raw", [".a:has(.b:hover) .c", ".a:not(.b:hover) .c"])
def test_condition_markers_inside_functional_pseudos_are_skipped(
    tmp_path: Path, raw: str
) -> None:
    assert _affected(tmp_path, ".b", [raw]) == ""
