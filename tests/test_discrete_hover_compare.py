"""A tiny raster effect needs a painted reference delta, not matching CSS alone."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "discrete_hover_compare", ROOT / "skills/visual-debug/scripts/discrete-hover-compare.py"
)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def fixture() -> tuple[dict[str, Any], dict[str, Image.Image]]:
    states, images = {}, {}
    for side in ("ref", "impl"):
        for phase in ("idle", "hover", "stable", "leave"):
            active = phase in ("hover", "stable")
            key = f"{side}-{phase}"
            states[key] = {
                "eligible": True,
                "visible": True,
                "style": {
                    "color": "rgb(0, 0, 0)",
                    "textDecorationLine": "underline" if active else "none",
                },
            }
            images[key] = Image.new("RGB", (40, 10), "white")
            if active:
                for x in range(40):
                    images[key].putpixel((x, 8), (0, 0, 0))
    return states, images


def test_real_painted_reversible_discrete_effect_passes() -> None:
    states, images = fixture()
    assert MODULE.evaluate(states, images)[0] == 0


@pytest.mark.parametrize("side", ["ref", "impl"])
def test_no_painted_delta_never_passes(side: str) -> None:
    states, images = fixture()
    images[f"{side}-hover"] = images[f"{side}-idle"].copy()
    images[f"{side}-stable"] = images[f"{side}-idle"].copy()
    assert MODULE.evaluate(states, images)[0] == 2


def test_css_transition_or_animation_is_ineligible() -> None:
    states, images = fixture()
    states["ref-hover"]["eligible"] = False
    assert MODULE.evaluate(states, images)[0] == 2


def test_continuous_pixel_motion_never_passes() -> None:
    states, images = fixture()
    images["ref-stable"].putpixel((0, 0), (0, 0, 0))
    assert MODULE.evaluate(states, images)[0] == 2


def test_wrong_underline_pixels_fail_even_for_one_pixel() -> None:
    states, images = fixture()
    for phase in ("hover", "stable"):
        images[f"impl-{phase}"].putpixel((0, 8), (255, 255, 255))
    assert MODULE.evaluate(states, images)[0] == 1


def test_non_reversible_or_wrong_style_does_not_pass() -> None:
    states, images = fixture()
    states["impl-leave"]["style"] = copy.deepcopy(states["impl-hover"]["style"])
    assert MODULE.evaluate(states, images)[0] == 2


def test_other_changed_properties_require_video() -> None:
    states, images = fixture()
    for phase in ("hover", "stable"):
        states[f"ref-{phase}"]["style"]["color"] = "red"
    assert MODULE.evaluate(states, images)[0] == 2


def test_target_motion_cannot_be_hidden_by_following_crop() -> None:
    states, images = fixture()
    states["ref-hover"]["rect"] = {"x": 20}
    assert MODULE.evaluate(states, images)[0] == 2


def test_different_target_identity_cannot_pass_same_raster() -> None:
    states, images = fixture()
    for phase in ("idle", "hover", "stable", "leave"):
        states[f"ref-{phase}"]["identity"] = {"tag": "A", "text": "Original"}
        states[f"impl-{phase}"]["identity"] = {"tag": "A", "text": "Other"}
    assert MODULE.evaluate(states, images)[0] == 1


def test_capture_locks_broad_selector_and_uses_real_hover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import subprocess

    calls: list[list[str]] = []
    structural = "html:nth-of-type(1) > body:nth-of-type(1) > a:nth-of-type(2)"

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        operation = command[3]
        output = ""
        if operation == "eval":
            js = command[4]
            assert js.startswith("(() =>")
            assert "dispatchEvent" not in js
            if "return parts.join" in js:
                output = json.dumps(structural)
            elif "const nodes=document" in js:
                assert structural in js
                output = json.dumps(
                    {
                        "eligible": True,
                        "visible": True,
                        "style": {},
                        "rect": {"x": 10, "y": 20, "width": 40, "height": 10},
                    }
                )
            else:
                output = "true"
        elif operation == "screenshot":
            Image.new("RGB", (1440, 900), "white").save(command[4])
        return subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(MODULE.subprocess, "run", run)
    states, images = MODULE.capture(
        "https://example.org", "discrete-test", "a.link", tmp_path, "ref", 1440, 900
    )
    assert len(states) == len(images) == 4
    assert [row[4] for row in calls if row[3] == "hover"] == [structural]
    assert calls[-1][3] == "close"
    assert all(picture.size == (40, 10) for picture in images.values())


def test_ineligible_capture_retains_observed_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import sys

    def capture(*args: Any, **kwargs: Any) -> None:
        kwargs["states"]["ref-idle"] = {
            "eligible": False,
            "diagnostics": {"childCount": 1, "safeRules": True},
        }
        raise ValueError("ineligible target")

    monkeypatch.setattr(MODULE, "capture", capture)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "discrete-hover-compare.py",
            "https://ref.example",
            "https://impl.example",
            "test",
            "a.link",
            str(tmp_path),
        ],
    )
    assert MODULE.main() == 2
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    assert receipt["status"] == "unmeasurable"
    assert receipt["states"]["ref-idle"]["diagnostics"]["childCount"] == 1


@pytest.mark.parametrize("extra_property,eligible", [(None, True), ("opacity", False)])
def test_cssom_shorthand_longhands_remain_discrete_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra_property: str | None, eligible: bool
) -> None:
    import json
    import subprocess

    real_run = subprocess.run
    properties = [
        "text-decoration-line",
        "text-decoration-color",
        "text-decoration-style",
        "text-decoration-thickness",
    ]
    if extra_property:
        properties.append(extra_property)
    rows: dict[str, Any] = {}

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        output = ""
        if command[3] == "eval":
            js = command[4]
            if "const nodes=document" in js:
                # Execute the actual probe against CSSOM-shaped shorthand
                # expansion, rather than matching source or mirroring its rule.
                setup = """
const style = Object.assign(PROPERTIES,{cssText:'text-decoration: underline;'});
const computed={transitionDuration:'0s',transitionDelay:'0s',animationName:'none'};
const el={children:[],textContent:'Link',tagName:'A',matches:()=>true,
getBoundingClientRect:()=>({x:10,y:20,width:40,height:10,left:10,right:50,top:20,bottom:30}),getAnimations:()=>[]};
global.document={querySelectorAll:()=>[el],styleSheets:[{cssRules:[{selectorText:'a.link:hover',style}]}]};
global.getComputedStyle=()=>computed;global.innerHeight=900;global.innerWidth=1440;global.devicePixelRatio=1;
""".replace("PROPERTIES", json.dumps(properties))
                result = real_run(
                    ["node", "-e", setup + "process.stdout.write(JSON.stringify(" + js + "));"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                output = result.stdout
            elif "return parts.join" in js:
                output = json.dumps("a:nth-of-type(1)")
            else:
                output = "true"
        elif command[3] == "screenshot":
            Image.new("RGB", (1440, 900), "white").save(command[4])
        return subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(MODULE.subprocess, "run", run)
    if eligible:
        MODULE.capture(
            "https://example.org", "cssom-test", "a.link", tmp_path, "ref", 1440, 900, states=rows
        )
    else:
        with pytest.raises(ValueError, match="ineligible"):
            MODULE.capture(
                "https://example.org",
                "cssom-test",
                "a.link",
                tmp_path,
                "ref",
                1440,
                900,
                states=rows,
            )
    assert rows["ref-idle"]["eligible"] is eligible
    assert rows["ref-idle"]["diagnostics"]["safeRules"] is eligible
