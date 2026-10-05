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


def test_plan_separates_unstable_reference_from_stable_visual_failure(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(ref / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1440": {
            "pass": False, "heightPass": True, "docHeightRef": 2000, "docHeightImpl": 2000,
            "checks": [], "slices": [
                {"pass": False, "offset": 0, "diffFraction": 0.44,
                 "diffPath": "hero.png", "selfCalibration": {"pass": False, "diffFraction": 0.32}},
                {"pass": False, "offset": 900, "diffFraction": 0.30,
                 "diffPath": "choose.png", "selfCalibration": {"pass": True}},
            ],
        }}, "gpu": [],
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert [row["kind"] for row in plan["issues"]] == [
        "static-reference-unmeasurable", "static-width",
    ]
    assert plan["issues"][0]["measurementStatus"] == "unmeasurable"
    assert "diagnosisCommand" not in plan["issues"][0]
    assert plan["issues"][1]["diffPath"] == "choose.png"


def test_plan_unstable_only_width_has_no_visual_diagnosis(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(ref / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1440": {"pass": False, "heightPass": True, "checks": [], "slices": [
            {"pass": False, "offset": 0, "diffFraction": 0.44,
             "selfCalibration": {"pass": False, "diffFraction": 0.32}},
        ]}}, "gpu": [],
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["kind"] == "static-reference-unmeasurable"

    payload = json.loads((ref / "fast-qa.json").read_text(encoding="utf-8"))
    payload["widths"]["1440"]["sections"] = [{"status": "fail", "slug": "shifted"}]
    _write(ref / "fast-qa.json", payload)
    with_section_failure = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert [issue["kind"] for issue in with_section_failure["issues"]] == [
        "static-reference-unmeasurable", "static-width", "section",
    ]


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


def test_plan_does_not_parse_click_summary_as_target(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(ref / "fast-qa.json", {
        "pass": True, "health": {"checks": [], "pass": True},
        "widths": {"1440": {"pass": True, "slices": []}}, "gpu": [],
    })
    _write(ref / "transitions" / "click-state-result.txt",
           "⚠️ enter UNMEASURABLE [single] — capture failed\n"
           "❌ 0/1 click target-run(s) diverged, 1/1 UNMEASURABLE; discovery incomplete=0\n")
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert [issue["target"] for issue in plan["issues"]] == ["enter"]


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


def _passing_qa(ref: Path) -> None:
    _write(
        ref / "fast-qa.json",
        {
            "pass": True,
            "health": {"checks": [], "pass": True},
            "widths": {"1440": {"pass": True, "slices": []}},
            "gpu": [],
        },
    )


def test_plan_routes_final_video_and_hover_wrapper_verdicts(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    # Final wrapper rows emitted by video-motion-compare.sh and hover-state-compare.sh.
    _write(
        ref / "transitions" / "video-motion-result.txt",
        "❌ Splash / intro divergence — inspect diff-frames/\n"
        "❌ Scroll-driven motion UNMEASURABLE (setup/extraction/window error, exit 2)\n"
        "❌ 2/2 mode(s) diverged — tighten easing / threshold params\n"
        "# video-motion-compare: COMPLETE\n",
    )
    _write(
        ref / "transitions" / "hover-state-result.txt",
        "✅ Menu rolling text clean [single]\n"
        "❌ Label spin and pointer response divergence [single] — inspect diff-frames/\n"
        "⚠️ Image preview unmeasurable-after-retry [390x900] — status 2\n"
        "❌ Tile preview divergence-after-clean-reference-self [1440x900] — both captures diverge\n"
        "❌ 2/4 hover target-run(s) diverged\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["queueEmpty"] is False
    assert plan["needsFullVerification"] is True
    assert [row["kind"] for row in plan["issues"]] == [
        "video-motion",
        "video-motion-unmeasurable",
        "hover",
        "hover-unmeasurable",
        "hover",
    ]
    splash, scroll, hover, unknown, _ = plan["issues"]
    assert splash["target"] == "Splash / intro"
    assert splash["diffPath"].endswith("video-motion/splash/diff-frames")
    assert "video-motion-compare.sh" in splash["rerunCommand"]
    assert scroll["measurementStatus"] == "unmeasurable"
    assert "diffPath" not in scroll
    assert hover["diffPath"].endswith("hover-state/Label_spin_and_pointer_response/diff-frames")
    assert unknown["rerunCommand"].startswith("VIEWPORTS=390x900 bash ")
    assert unknown["evidence"].endswith("hover-state-result.txt")


def test_plan_ignores_provisional_frames_and_superseded_attempts(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    _write(
        ref / "transitions" / "video-motion-result.txt",
        "| f-000001 | 0.5 | ❌ |\n✅ Splash / intro clean\n✅ Scroll-driven motion clean\n"
        "# video-motion-compare: COMPLETE\n",
    )
    _write(
        ref / "transitions" / "hover-state-result.txt",
        "↻ Label retryable-unmeasurable [single] — confirming once\n"
        "✅ Label pass-after-retry [single] — capture-flake-confirmed\n",
    )
    _write(
        ref / "transitions" / "attempts" / "video-first-result.txt",
        "❌ Splash / intro divergence\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["queueEmpty"] is True
    assert plan["needsFullVerification"] is True


def test_plan_routes_motion_discovery_and_setup_failures_without_fidelity_claim(
    tmp_path: Path,
) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    _write(
        ref / "transitions" / "video-motion-result.txt",
        "❌ motion evidence is unknown: run fast recon again before motion QA\n"
        "# video-motion-compare: INCOMPLETE\n",
    )
    _write(
        ref / "transitions" / "hover-state-result.txt",
        "❌ hover expected (signals.hasHover=true) but no hover targets resolvable — hover motion UNVERIFIED\n"
        "⚠️ UNMEASURABLE: fallback session cleanup failed; no pass can be reported\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["issueCount"] == 3
    assert all(row["measurementStatus"] == "unmeasurable" for row in plan["issues"])
    assert all("diffPath" not in row for row in plan["issues"])
    assert "ui_clone.fast recon" in plan["issues"][0]["rerunCommand"]


def test_plan_routes_uncovered_declared_hover_selector(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    _write(
        ref / "transitions" / "hover-state-result.txt",
        "# spec obligations: 2 hover target(s)\n"
        "## Data (spec-hover) [single]\n"
        "INCOMPLETE: declared hover selector has no measured run, known-skip, or fallback verdict: #design\n"
        "# declared coverage: 1/2 protected selector(s) accounted for\n"
        "INCOMPLETE: declared hover coverage is unresolved\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["queueEmpty"] is False
    assert plan["issueCount"] == 1
    issue = plan["issues"][0]
    assert issue["kind"] == "hover-unmeasurable"
    assert issue["target"] == "#design"
    assert "hover-state-compare.sh" in issue["rerunCommand"]


def test_plan_routes_zero_measured_hover_as_unmeasurable(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    _write(
        ref / "transitions" / "hover-state-result.txt",
        "INCOMPLETE: no selected hover target was measured and fallback verified none; "
        "all selected targets were known-skips\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["queueEmpty"] is False
    assert plan["issueCount"] == 1
    assert plan["issues"][0]["kind"] == "hover-unmeasurable"


def test_plan_routes_incomplete_video_modes_as_unmeasurable(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    _write(
        ref / "transitions" / "video-motion-result.txt",
        "❌ Splash / intro produced no measurement rows despite a clean exit — treating as hard failure\n"
        "❌ Scroll-driven motion did not converge after 500 resume invocations — aborting\n"
        "# video-motion-compare: COMPLETE\n",
    )
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert plan["issueCount"] == 2
    assert all(row["kind"] == "video-motion-unmeasurable" for row in plan["issues"])


def test_plan_routes_click_discovery_and_setup_failures(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _passing_qa(ref)
    path = ref / "transitions" / "click-state-result.txt"
    # These are the setup exit-2 rows emitted by click-state-compare.sh.
    for detail in (
        "⚠️ UNMEASURABLE: click discovery failed (exit 2)",
        "⚠️ UNMEASURABLE: click discovery produced no evidence",
        "⚠️ UNMEASURABLE: jq is required to read click evidence",
        "⚠️ UNMEASURABLE: malformed click evidence",
        "⚠️ UNMEASURABLE: cannot extract click regions",
        "⚠️ UNMEASURABLE: cannot extract click manifest targets",
        "⚠️ requested click target ids were not found: missing-button",
    ):
        _write(path, detail + "\n")
        plan = repair_plan.build_repair_plan(
            "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
        )
        assert plan["queueEmpty"] is False
        assert plan["needsFullVerification"] is True
        assert plan["issueCount"] == 1
        issue = plan["issues"][0]
        assert issue["kind"] == "click-unmeasurable"
        assert issue["measurementStatus"] == "unmeasurable"
        assert issue["target"] == "click-state-result.txt"
        assert issue["evidence"] == str(path)
        assert issue["detail"] == detail
        assert "diffPath" not in issue
        assert "CLICK_TARGET_IDS=" not in issue["rerunCommand"]
        assert "click-state-compare.sh" in issue["rerunCommand"]
