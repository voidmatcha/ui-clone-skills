"""Release absolute computed insets when mirrored CSS owns authored offsets."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "visual-debug" / "scripts" / "scaffold-to-jsx.sh"


def _emit(
    tmp_path: Path,
    *,
    css: str,
    child: dict,
    ancestor_class: str = "navercorp esg",
    hero_class: str = "esg-hero",
    before_child: dict | None = None,
    capture_w: int = 1440,
    css_complete: bool | None = None,
) -> str:
    ref = tmp_path / "ref"
    impl = tmp_path / "impl"
    ref.mkdir()
    (impl / "src").mkdir(parents=True)
    (ref / "css").mkdir()
    (ref / "css" / "main.css").write_text(css, encoding="utf-8")
    if css_complete is not None:
        (ref / "head.json").write_text(json.dumps({"cssCoverage": {"complete": css_complete}}))
    children = []
    if before_child is not None:
        children.append(before_child)
    children.append(child)
    structure = {
        "tag": "body",
        "class": ancestor_class,
        "styles": {"width": f"{capture_w}px"},
        "children": [
            {
                "tag": "section",
                "class": hero_class,
                "styles": {"position": "relative"},
                "children": children,
            }
        ],
    }
    (ref / "structure.json").write_text(json.dumps(structure), encoding="utf-8")
    (ref / "section-map.json").write_text(
        json.dumps({"sections": [{"index": 0, "tag": "section", "cls": hero_class}]}),
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["bash", str(SCRIPT), str(ref), str(impl)],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "UI_CLONE_UNBAKE_CAPTURE_W": str(capture_w)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((impl / "src" / "components").glob("*.tsx"))
    )


def _absolute_child(**overrides: object) -> dict:
    node: dict[str, object] = {
        "tag": "div",
        "class": "parallax-items",
        "styles": {
            "position": "absolute",
            "top": "90px",
            "right": "760px",
            "bottom": "610px",
            "left": "288px",
            "width": "392px",
            "height": "200px",
        },
        "children": [],
    }
    node.update(overrides)
    return node


def _line_for(blob: str, class_name: str) -> str:
    return next(line for line in blob.splitlines() if f'className="{class_name}"' in line)


def test_descendant_nth_absolute_insets_release_owned_sides_and_complements(
    tmp_path: Path,
) -> None:
    blob = _emit(
        tmp_path,
        css=".navercorp.esg .esg-hero .parallax-items:nth-child(1){top:10%;left:20%}",
        child=_absolute_child(),
    )

    line = _line_for(blob, "parallax-items")
    assert 'position: "absolute"' in line, line
    assert "top:" not in line, line
    assert "right:" not in line, line
    assert "bottom:" not in line, line
    assert "left:" not in line, line


def test_bottom_left_absolute_arrow_releases_complements(tmp_path: Path) -> None:
    blob = _emit(
        tmp_path,
        css=".page-hero-arrow{bottom:34px;left:50%}",
        child=_absolute_child(**{"class": "page-hero-arrow"}),
    )

    line = _line_for(blob, "page-hero-arrow")
    assert "top:" not in line, line
    assert "right:" not in line, line
    assert "bottom:" not in line, line
    assert "left:" not in line, line


@pytest.mark.parametrize(("complete", "css_present"), [(True, True), (False, True), (None, True), (True, False)])
@pytest.mark.parametrize("inline", [False, True, "shorthand", "all"])
def test_allan_fixed_dock_restores_authored_responsive_anchor(
    tmp_path: Path, complete: bool | None, css_present: bool, inline: bool | str,
) -> None:
    # Retained Allan capture: the 1440x900 computed box conflicts with the
    # original fixed bottom/percentage anchor at other viewport sizes.
    styles = {
        "display": "block", "position": "fixed", "top": "818.891px",
        "left": "720px", "right": "258.844px", "bottom": "28.1px",
        "width": "461.156px", "height": "53.0156px",
        "transform": "matrix(1, 0, 0, 1, -230.578, 0)",
    }
    blob = _emit(
        tmp_path,
        css=(".page-dock{left:50%;bottom:calc(var(--hud-inset-y) + .35rem + "
             "env(safe-area-inset-bottom,0px));position:fixed;transform:translate(-50%)}") if css_present else "",
        child={"tag": "nav", "class": "page-dock is-live", "styles": styles,
               "inlineProps": ["all"] if inline == "all" else ["inset", "transform"] if inline == "shorthand" else list(styles) if inline else [],
               "children": []},
        css_complete=complete,
    )
    line = _line_for(blob, "page-dock is-live")
    assert 'position: "fixed"' in line
    for prop in ("top", "left", "right", "bottom", "transform"):
        assert (f"{prop}:" in line) == (bool(inline) or complete is not True or not css_present), line


@pytest.mark.parametrize("guard", [None, "partial", "missing-css", "inline", "css-width"])
def test_allan_fixed_dock_does_not_synthesize_width_over_css_auto(
    tmp_path: Path, guard: str | None,
) -> None:
    css = ".page-dock{position:fixed;left:50%;bottom:28px;transform:translate(-50%)}"
    if guard == "css-width":
        css += ".page-dock[data-view=work]{width:461.156px}"
    blob = _emit(
        tmp_path, css="" if guard == "missing-css" else css, css_complete=guard != "partial",
        child={"tag": "nav", "class": "page-dock is-live", "inlineProps": ["width"] if guard == "inline" else [],
               "styles": {"display": "block", "position": "fixed", "width": "461.156px",
                          "left": "720px", "right": "258.844px", "bottom": "28.1px"},
               "children": [{"tag": "button", "text": "Case studies"}]},
    )
    line = _line_for(blob, "page-dock is-live")
    if guard is None:
        assert "width:" not in line and "maxWidth:" not in line, line
    elif guard == "inline":
        assert 'width: "461.156px"' in line and "maxWidth:" not in line, line
    else:
        assert 'maxWidth: "461.156px"' in line, line


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("inline", [False, True])
def test_allan_mobile_dock_label_releases_default_display_to_range_media(
    tmp_path: Path, complete: bool, inline: bool,
) -> None:
    blob = _emit(
        tmp_path, css="@media (width<=720px){.page-dock-label{display:none}}", css_complete=complete,
        child={"tag": "span", "class": "page-dock-label", "text": "Case studies",
               "inlineProps": ["display"] if inline else [],
               "styles": {"display": "block", "width": "76.4844px"}},
    )
    line = _line_for(blob, "page-dock-label")
    assert ('display: "block"' in line) == (inline or not complete), line


@pytest.mark.parametrize("guard", [
    None, "partial", "missing-css", "unproven-display", "inline-width", "inline-size", "inline-all",
    "css-width", "css-inline-size", "unknown-selector", "grid-parent", "column-parent", "responsive-column",
    "basis", "shorthand-basis", "responsive-basis", "inline-basis", "child-inline-width", "minmax",
    "unrelated-ancestor-width", "ancestor-width", "stateful-ancestor-width", "attribute-ancestor-width",
])
def test_allan_dock_flex_content_width_is_not_frozen(tmp_path: Path, guard: str | None) -> None:
    # Actual retained desktop values. Mobile hides the label, so the authored
    # auto width must be recomputed from the icon and responsive padding.
    button: dict[str, Any] = {
        "tag": "button", "class": "page-dock-item", "inlineProps": [],
        "styles": {"display": "flex", "position": "static", "width": "121.875px",
                   "flex": "0 1 auto", "padding": "0px 9.92px"},
        "children": [{"tag": "span", "class": "page-dock-icon", "text": "+"},
                     {"tag": "span", "class": "page-dock-label", "text": "Case studies"}],
    }
    glass: dict[str, Any] = {
        "tag": "div", "class": "page-dock-glass", "inlineProps": [],
        "styles": {"display": "flex", "position": "relative", "width": "461.156px", "flex-direction": "row"},
        "children": [button],
    }
    dock = {"tag": "nav", "class": "page-dock", "styles": {"display": "block", "position": "fixed", "width": "461.156px"},
            "children": [glass]}
    css = (".page-dock{position:fixed;left:50%;bottom:28px;transform:translate(-50%)}"
           ".page-dock-glass{display:flex;padding:.32rem;gap:.2rem}"
           ".page-dock-item{display:inline-flex;padding:0 .62rem}"
           ".page-dock-icon{width:1.2rem}"
           "@media(width<=720px){.page-dock-label{display:none}.page-dock-item{min-width:2.55rem;padding:0 .72rem}}")
    if guard == "unproven-display":
        css = css.replace("display:flex;", "").replace("display:inline-flex;", "")
    elif guard in {"inline-width", "inline-size", "inline-all"}:
        prop = {"inline-width": "width", "inline-size": "inline-size", "inline-all": "all"}[guard]
        button["inlineProps"] = glass["inlineProps"] = [prop]
    elif guard in {"css-width", "css-inline-size", "unknown-selector"}:
        prop = "inline-size" if guard == "css-inline-size" else "width"
        selector = ":is(.page-dock-glass,.page-dock-item)" if guard == "unknown-selector" else ".page-dock-glass[data-size],.page-dock-item[data-size]"
        css += f"{selector}{{{prop}:120px}}"
    elif guard == "grid-parent":
        glass["styles"]["display"] = "grid"
        css = css.replace("display:flex;", "display:grid;")
    elif guard == "column-parent":
        glass["styles"]["flex-direction"] = "column"
        css += ".page-dock-glass{flex-direction:column}"
    elif guard == "responsive-column":
        css += "@media(width<=720px){.page-dock-glass{flex-flow:column nowrap}}"
    elif guard == "basis":
        button["styles"]["flex-basis"] = "120px"
        css += ".page-dock-item{flex-basis:120px}"
    elif guard == "shorthand-basis":
        button["styles"]["flex"] = "0 1 120px"
        css += ".page-dock-item{flex:0 1 120px}"
    elif guard == "responsive-basis":
        css += "@media(width<=720px){.page-dock-item{flex:0 1 120px}}"
    elif guard == "inline-basis":
        button["inlineProps"] = ["flex-basis"]
    elif guard == "child-inline-width":
        button["inlineProps"] = ["width"]
    elif guard == "minmax":
        for node in (button, glass):
            node["styles"].update({"min-width": "40.8px", "max-width": "600px"})
        css += ".page-dock-item,.page-dock-glass{min-width:2.55rem;max-width:600px}"
    elif guard in {"unrelated-ancestor-width", "ancestor-width", "stateful-ancestor-width", "attribute-ancestor-width"}:
        ancestor = {"unrelated-ancestor-width": ".other-controls", "ancestor-width": ".page-dock-glass",
                    "stateful-ancestor-width": ".other-controls:hover", "attribute-ancestor-width": ".other-controls[data-size]"}[guard]
        subject = 'button[type="button"]' if guard == "unrelated-ancestor-width" else "button"
        css += f"@media(width<=720px){{{ancestor} {subject}{{width:120px}}}}"
    emitted_css = "" if guard == "missing-css" else css
    blob = _emit(tmp_path, css=emitted_css, css_complete=guard != "partial", child=dock)
    glass_line, button_line = _line_for(blob, "page-dock-glass"), _line_for(blob, "page-dock-item")
    glass_released = guard in {None, "column-parent", "responsive-column", "basis", "shorthand-basis", "responsive-basis", "inline-basis", "child-inline-width", "minmax", "unrelated-ancestor-width", "ancestor-width", "stateful-ancestor-width", "attribute-ancestor-width"}
    assert ("width:" not in glass_line and "maxWidth:" not in glass_line) == glass_released, glass_line
    assert ("width:" not in button_line) == (guard in {None, "minmax", "unrelated-ancestor-width"}), button_line
    if guard in {"inline-width", "inline-size", "inline-all"}:
        assert 'width: "461.156px"' in glass_line and "maxWidth:" not in glass_line, glass_line
    if guard == "child-inline-width":
        assert 'width: "121.875px"' in button_line, button_line
    if guard == "minmax":
        assert "minWidth:" not in glass_line + button_line
        assert "maxWidth:" not in glass_line + button_line
    assert (tmp_path / "ref/css/main.css").read_text() == emitted_css


@pytest.mark.parametrize(
    "declaration",
    [
        "inset:10%",
        "inset:10% 20%",
        "inset:10% 20% 30%",
        "inset:10% 20% 30% 40%",
        "inset:calc(50% - 10px) 0",
        "inset:calc(50% - 10px) 0 calc(25% + 4px)",
    ],
)
def test_absolute_inset_shorthand_releases_all_physical_sides(
    tmp_path: Path,
    declaration: str,
) -> None:
    blob = _emit(
        tmp_path,
        css=f".page-hero-arrow{{{declaration}}}",
        child=_absolute_child(**{"class": "page-hero-arrow"}),
    )

    line = _line_for(blob, "page-hero-arrow")
    assert "top:" not in line, line
    assert "right:" not in line, line
    assert "bottom:" not in line, line
    assert "left:" not in line, line


@pytest.mark.parametrize(
    ("declaration", "kept"),
    [
        ("inset-inline:50%", ("top", "bottom")),
        ("inset-inline:50% 24px", ("top", "bottom")),
        ("inset-inline:calc(50% - 10px) 0", ("top", "bottom")),
        ("inset-block:12px", ("right", "left")),
        ("inset-block:12px 24px", ("right", "left")),
        ("inset-block:calc(50% - 10px) 0", ("right", "left")),
    ],
)
def test_absolute_logical_inset_shorthands_release_their_physical_axis(
    tmp_path: Path,
    declaration: str,
    kept: tuple[str, str],
) -> None:
    blob = _emit(
        tmp_path,
        css=f".page-hero-arrow{{{declaration}}}",
        child=_absolute_child(**{"class": "page-hero-arrow"}),
    )

    line = _line_for(blob, "page-hero-arrow")
    for side in kept:
        assert f"{side}:" in line, line
    for side in sorted({"top", "right", "bottom", "left"} - set(kept)):
        assert f"{side}:" not in line, line


def test_absolute_insets_preserved_when_ancestor_chain_does_not_match(tmp_path: Path) -> None:
    blob = _emit(
        tmp_path,
        css=".navercorp.esg .other-hero .parallax-items:nth-child(1){top:10%;left:20%}",
        child=_absolute_child(),
    )

    line = _line_for(blob, "parallax-items")
    assert 'top: "90px"' in line, line
    assert 'right: "760px"' in line, line
    assert 'bottom: "610px"' in line, line
    assert 'left: "288px"' in line, line


def test_absolute_insets_preserved_when_nth_child_does_not_match(tmp_path: Path) -> None:
    blob = _emit(
        tmp_path,
        css=".navercorp.esg .esg-hero .parallax-items:nth-child(1){top:10%;left:20%}",
        before_child={"tag": "div", "class": "intro", "styles": {}, "children": []},
        child=_absolute_child(),
    )

    line = _line_for(blob, "parallax-items")
    assert 'top: "90px"' in line, line
    assert 'right: "760px"' in line, line
    assert 'bottom: "610px"' in line, line
    assert 'left: "288px"' in line, line


def test_absolute_inset_inline_props_are_preserved(tmp_path: Path) -> None:
    blob = _emit(
        tmp_path,
        css=".navercorp.esg .esg-hero .parallax-items:nth-child(1){top:10%;left:20%}",
        child=_absolute_child(inlineProps=["top", "right"]),
    )

    line = _line_for(blob, "parallax-items")
    assert 'top: "90px"' in line, line
    assert 'right: "760px"' in line, line
    assert "bottom:" not in line, line
    assert "left:" not in line, line


def test_absolute_insets_preserved_for_non_applying_media(tmp_path: Path) -> None:
    blob = _emit(
        tmp_path,
        css="@media (max-width: 768px){.page-hero-arrow{bottom:34px;left:50%}}",
        child=_absolute_child(**{"class": "page-hero-arrow"}),
        capture_w=1440,
    )

    line = _line_for(blob, "page-hero-arrow")
    assert 'top: "90px"' in line, line
    assert 'right: "760px"' in line, line
    assert 'bottom: "610px"' in line, line
    assert 'left: "288px"' in line, line


def test_absolute_insets_preserved_for_non_absolute_node(tmp_path: Path) -> None:
    blob = _emit(
        tmp_path,
        css=".page-hero-arrow{bottom:34px;left:50%}",
        child=_absolute_child(
            **{
                "class": "page-hero-arrow",
                "styles": {"position": "relative", "bottom": "34px", "left": "50px"},
            }
        ),
    )

    line = _line_for(blob, "page-hero-arrow")
    assert 'bottom: "34px"' in line, line
    assert 'left: "50px"' in line, line


@pytest.mark.parametrize(
    "selector",
    [
        "#hero-arrow",
        ".page-hero-arrow[data-active=true]",
        ".esg-hero > .page-hero-arrow",
        ".intro + .page-hero-arrow",
        ".page-hero-arrow:hover",
    ],
)
def test_absolute_insets_preserved_for_unsupported_selectors(
    tmp_path: Path,
    selector: str,
) -> None:
    blob = _emit(
        tmp_path,
        css=f"{selector}{{bottom:34px;left:50%}}",
        child=_absolute_child(**{"class": "page-hero-arrow", "id": "hero-arrow"}),
    )

    line = _line_for(blob, "page-hero-arrow")
    assert 'top: "90px"' in line, line
    assert 'right: "760px"' in line, line
    assert 'bottom: "610px"' in line, line
    assert 'left: "288px"' in line, line
