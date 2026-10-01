from __future__ import annotations

import json
from pathlib import Path

from ui_clone.fast import repair_plan


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


def test_plan_routes_static_click_and_trajectory_failures(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(
        ref / "fast-qa.json",
        {
            "pass": False,
            "health": {"checks": [], "pass": True},
            "widths": {
                "390": {
                    "pass": False,
                    "docHeightRef": 2000,
                    "docHeightImpl": 2100,
                    "slices": [
                        {
                            "pass": False,
                            "diffFraction": 0.2,
                            "offset": 900,
                            "diffPath": "tmp/ref/demo/slices/390/diff-000900.png",
                        }
                    ],
                },
                "1440": {"pass": True, "slices": []},
            },
            "gpu": [{"verdict": "pass"}],
        },
    )
    _write(
        ref / "transitions" / "click-state-result.txt",
        "❌ abc123 divergence [single] — inspect diffs\n",
    )
    _write(
        ref / "transitions" / "trajectory-result.txt",
        "| 50% | 22550 | 17400 | ❌ |\n",
    )

    plan = repair_plan.build_repair_plan(
        "https://ref.test/",
        "http://127.0.0.1:4173",
        "demo",
        "repair",
        ref_root=tmp_path / "ref",
        impl_root=tmp_path / "impl",
    )

    assert plan["queueEmpty"] is False
    assert plan["issueCount"] == 3
    assert [issue["kind"] for issue in plan["issues"]] == [
        "static-width",
        "click",
        "scroll-trajectory",
    ]
    static = plan["issues"][0]
    assert "--widths 390" in static["rerunCommand"]
    assert "--band-widths" not in static["rerunCommand"]
    assert "VIEW_W=390 VIEW_H=900 SCROLL_Y=900" in static["diagnosisCommand"]
    click = plan["issues"][1]
    assert "CLICK_TARGET_IDS=abc123" in click["rerunCommand"]
    trajectory = plan["issues"][2]
    assert trajectory["target"] == "50%"
    assert "auto-diagnose.sh" in plan["nextCommand"]


def test_plan_is_complete_when_recorded_checks_have_no_failures(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(
        ref / "fast-qa.json",
        {
            "pass": True,
            "health": {"checks": [{"name": "reachable", "pass": True}], "pass": True},
            "widths": {"1440": {"pass": True, "slices": []}},
            "gpu": [{"verdict": "pass"}],
        },
    )
    _write(ref / "transitions" / "click-state-result.txt", "✅ target clean\n")
    _write(ref / "transitions" / "trajectory-result.txt", "| 50% | 0 | 0 | ✅ |\n")

    plan = repair_plan.build_repair_plan(
        "https://ref.test/",
        "http://impl.test/",
        "demo",
        "repair",
        ref_root=tmp_path / "ref",
    )

    assert plan == {
        "schemaVersion": 2,
        "component": "demo",
        "queueEmpty": True,
        "needsFullVerification": True,
        "issueCount": 0,
        "issues": [],
        "nextCommand": None,
    }


def test_plan_routes_multiword_and_unmeasurable_click_targets(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(
        ref / "fast-qa.json",
        {
            "pass": True,
            "health": {"checks": [], "pass": True},
            "widths": {"1440": {"pass": True, "slices": []}},
            "gpu": [],
        },
    )
    _write(
        ref / "transitions" / "click-state-result.txt",
        "❌ Lightning Talk divergence [single] — inspect diffs\n"
        "⚠️ Schedule Tab UNMEASURABLE [single] — rerun\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert [issue["kind"] for issue in plan["issues"]] == ["click", "click-unmeasurable"]
    assert "CLICK_TARGET_IDS='Lightning Talk'" in plan["issues"][0]["rerunCommand"]
    assert plan["issues"][0]["diffPath"].endswith("click-state/Lightning_Talk/diff-frames")
    assert plan["queueEmpty"] is False


def test_plan_ignores_gpu_skip_and_reruns_gpu_failure_through_qa(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(
        ref / "fast-qa.json",
        {
            "pass": False,
            "health": {"checks": [], "pass": True},
            "widths": {"1440": {"pass": True, "slices": []}},
            "gpu": [
                {"verdict": "skip", "reason": "no selector"},
                {"verdict": "fail", "selector": "canvas.hero", "reason": "visual mismatch"},
            ],
        },
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["issueCount"] == 1
    assert plan["issues"][0]["target"] == "canvas.hero"
    assert "ui_clone.fast qa" in plan["issues"][0]["rerunCommand"]


def test_plan_fails_closed_when_fast_qa_is_missing(tmp_path: Path) -> None:
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["queueEmpty"] is False
    assert plan["issues"][0]["kind"] == "missing-evidence"
    assert plan["issues"][0]["target"] == "fast-qa.json"


def test_plan_rejects_empty_or_malformed_fast_qa(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    for value in ({}, {"pass": True, "health": {}, "widths": {}, "gpu": []}):
        _write(ref / "fast-qa.json", value)
        plan = repair_plan.build_repair_plan(
            "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
        )
        assert plan["queueEmpty"] is False
        assert plan["issues"][0]["kind"] == "missing-evidence"


def test_plan_commands_use_checkout_absolute_script_paths(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(
        ref / "fast-qa.json",
        {
            "pass": True,
            "health": {"checks": [], "pass": True},
            "widths": {"1440": {"pass": True, "slices": []}},
            "gpu": [],
        },
    )
    _write(ref / "transitions" / "click-state-result.txt", "❌ hero divergence [single]\n")
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    command = plan["issues"][0]["rerunCommand"]
    assert str(repair_plan.VISUAL_DEBUG_SCRIPTS) in command
    assert "bash skills/" not in command
