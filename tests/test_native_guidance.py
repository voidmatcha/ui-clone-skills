"""Read-only suggestions do not grant motion credit or replay setup scripts."""

from __future__ import annotations

import hashlib
import json
import shlex
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.native_guidance import native_guidance
from ui_clone.fast.native_trace import parse_plan
from ui_clone.fast.repair_plan import build_repair_plan

REF, IMPL = "https://source.test/", "http://impl.test/"


def inputs(root: Path) -> tuple[dict[str, Any], dict[str, Any], Path, Path]:
    ref = root / "demo"
    impl = root / "impl"
    ref.mkdir()
    impl.mkdir()
    code = b"const control = '#hero';\nwindow.addEventListener('wheel', render);\nrequestAnimationFrame(render);"
    (impl / "app.ts").write_bytes(code)
    qa = {
        "component": "demo",
        "pass": False,
        "refUrl": REF,
        "implUrl": IMPL,
        "gpu": [],
        "health": {"pass": True},
        "implementationInputs": {
            "root": str(impl),
            "files": {"app.ts": hashlib.sha256(code).hexdigest()},
        },
        "widths": {
            "1440": {
                "pass": False,
                "slices": [],
                "checks": [],
                "scrollCoverage": {"uncoveredSelectors": ["#hero"]},
            }
        },
    }
    spec = {
        "experience": {"refUrl": REF, "viewports": ["1440x900"]},
        "transitions": [
            {"trigger": "click", "selector": "button"},
            {"trigger": "hover", "selector": "#hero[data-id='a; b']"},
            {
                "trigger": "scroll-input",
                "observed": True,
                "actionScript": "never.sh",
                "inputs": [
                    {"type": "move", "x": 22, "y": 50},
                    {"type": "wheel", "deltaY": -100},
                    {"type": "wheel", "deltaY": 200},
                ],
            },
        ],
    }
    (ref / "transition-spec.json").write_text(json.dumps(spec))
    (ref / "fast-qa.json").write_text(json.dumps(qa))
    return qa, spec, ref, impl


def test_repair_plan_suggests_scoped_diagnostics_without_changing_queue(tmp_path: Path) -> None:
    qa, spec, ref, impl = inputs(tmp_path)
    plan = build_repair_plan(REF, IMPL, "demo", "sample", ref_root=tmp_path, impl_root=impl)
    hover, wheel = plan.pop("nativeChecks")
    for item in (hover, wheel):
        assert item["reviewInputs"] and item["diagnosticOnly"] and not item["acceptanceEligible"]
        assert not item["outputExists"] and "never.sh" not in item["command"]
        assert (
            item["specSha256"]
            == hashlib.sha256((ref / "transition-spec.json").read_bytes()).hexdigest()
        )
    assert (
        parse_plan(shlex.split(hover["command"])[4:])["hover"] == spec["transitions"][1]["selector"]
    )
    args = parse_plan(shlex.split(wheel["command"])[4:])
    assert (args["pointer"], args["wheel"], args["selector"]) == ([22, 50], [-100, 200], "#hero")
    assert [item["line"] for item in wheel["sourceHints"]] == [1, 2, 3]
    assert not (ref / "native-traces").exists()
    (impl / "app.ts").write_text("changed #hero")
    assert not native_guidance(qa, REF, IMPL, ref, impl)[0]["sourceHints"]
    assert plan["needsFullVerification"]


@pytest.mark.parametrize(
    "bad",
    [
        "url",
        "width",
        "setup",
        "actions",
        "placeholder",
        "unobserved",
        "bad-delta",
        "symlink",
        "passed",
        "credentials",
    ],
)
def test_invalid_or_unsupported_inputs_are_omitted(tmp_path: Path, bad: str) -> None:
    qa, spec, ref, impl = inputs(tmp_path)
    spec["transitions"].pop(1)
    wheel = spec["transitions"][-1]
    url = REF
    if bad == "url":
        spec["experience"]["refUrl"] = "https://other.test"
    elif bad == "width":
        spec["experience"]["viewports"] = ["390x844"]
    elif bad == "setup":
        wheel["setupScript"] = "never.sh"
    elif bad == "actions":
        wheel["inputs"].append({"type": "click"})
    elif bad == "placeholder":
        spec["placeholder"] = True
    elif bad == "unobserved":
        wheel["observed"] = False
    elif bad == "bad-delta":
        wheel["inputs"][1]["deltaY"] = 0
    elif bad == "passed":
        qa["widths"]["1440"]["pass"] = True
    elif bad == "credentials":
        url = qa["refUrl"] = spec["experience"]["refUrl"] = "https://user@source.test/"
    path = ref / "transition-spec.json"
    path.write_text(json.dumps(spec))
    if bad == "symlink":
        path.rename(tmp_path / "other.json")
        path.symlink_to(tmp_path / "other.json")
    assert not native_guidance(qa, url, IMPL, ref, impl)


def test_malformed_neighbor_and_timed_wheel_do_not_erase_hover(tmp_path: Path) -> None:
    qa, spec, ref, impl = inputs(tmp_path)
    spec["transitions"][-1]["inputs"][1]["delayMs"] = 50
    spec["transitions"].append(None)
    (ref / "transition-spec.json").write_text(json.dumps(spec))
    hints = native_guidance(qa, REF, IMPL, ref, impl)
    assert [hint["trigger"] for hint in hints] == ["hover"]
    assert "--align-hover" in hints[0]["nextStep"]
