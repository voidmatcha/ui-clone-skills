from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import repair_plan


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value), encoding="utf-8")


@pytest.mark.parametrize("scope", [None, "desktop", "responsive", "custom"])
@pytest.mark.parametrize("failure", ["health", "width", "gpu", "unclassified", "malformed"])
def test_qa_repair_commands_preserve_acceptance_scope(
    tmp_path: Path, scope: str | None, failure: str,
) -> None:
    qa: dict[str, object] = {
        "pass": False, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"390": {"width": 390, "pass": True, "heightPass": True, "slices": []}},
    }
    if scope is not None:
        qa["scope"] = {"acceptanceScope": scope, "requiredRenderedWidths": [390] if scope == "custom" else [1440]}
    if failure == "health":
        qa["health"] = {"pass": False, "checks": [{"name": "console-errors", "pass": False}]}
        qa["widths"] = {}
    elif failure == "width":
        qa["widths"] = {"390": {"width": 390, "pass": False, "heightPass": False, "slices": []}}
    elif failure == "gpu":
        qa["gpu"] = [{"selector": "canvas", "verdict": "fail"}]
    elif failure == "malformed":
        qa["widths"] = {}
    _write(tmp_path / "ref/demo/fast-qa.json", qa)
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref",
    )
    commands = [shlex.split(row["rerunCommand"]) for row in plan["issues"]
                if row.get("rerunCommand", "").startswith("python -m ui_clone.fast qa ")]
    assert commands
    for args in commands:
        assert args[args.index("--scope") + 1] == (scope or "responsive")
        if scope == "custom":
            assert args[args.index("--required-widths") + 1] == "390"
        if failure == "width":
            assert args[args.index("--widths") + 1] == "390"


@pytest.mark.parametrize("widths", [[1440], [390], [1440, 768, 390]])
@pytest.mark.parametrize("script", ["video-motion-compare.sh", "click-state-compare.sh", "hover-state-compare.sh"])
def test_missing_motion_rerun_uses_declared_layouts_without_overwriting_video_receipts(
    tmp_path: Path, widths: list[int], script: str,
) -> None:
    family = "splash" if script.startswith("video") else "click" if script.startswith("click") else "hover"
    issue = repair_plan._motion_not_run_issue(
        family, {"status": "not-run"}, ref_url="https://ref.test", impl_url="http://impl.test",
        session="repair", ref_dir=tmp_path,
    )
    repair_plan._scope_motion_rerun(issue, {"scope": {"requiredRenderedWidths": widths}})
    command = issue["rerunCommand"]
    if family == "splash":
        assert command.startswith(f"VIEW_W={widths[0]} VIEW_H=900 bash ")
        assert "VIEWPORTS=" not in command
        if len(widths) > 1:
            assert issue["motionRerunCoverage"]["remainingWidths"] == widths[1:]
            assert "separate retained evidence" in issue["detail"]
        else:
            assert "motionRerunCoverage" not in issue
    else:
        assert command.startswith("VIEWPORTS=" + ",".join(f"{w}x900" for w in widths) + " bash ")


def test_failed_click_keeps_each_explicit_viewport_in_scoped_plan(tmp_path: Path) -> None:
    ref = tmp_path / "ref/demo"
    qa = {"pass": True, "health": {"pass": True, "checks": []}, "gpu": [],
          "widths": {"1440": {"pass": True, "slices": []}},
          "scope": {"acceptanceScope": "desktop", "requiredRenderedWidths": [1440]}}
    _write(ref / "fast-qa.json", qa)
    _write(ref / "transitions/click-state-result.txt",
           "❌ menu divergence [390x900]\n❌ menu divergence [1440x900]\n")
    plan = repair_plan.build_repair_plan(
        "https://ref.test", "http://impl.test", "demo", "repair", ref_root=tmp_path / "ref",
    )
    commands = [row["rerunCommand"] for row in plan["issues"] if row["kind"] == "click"]
    assert len(commands) == 2
    assert commands[0].startswith("VIEWPORTS=390x900 CLICK_TARGET_IDS=menu ")
    assert commands[1].startswith("VIEWPORTS=1440x900 CLICK_TARGET_IDS=menu ")


@pytest.mark.parametrize("width_pass,slices", [
    (True, []),
    (False, [{"pass": False, "offset": 0, "diffFraction": 0.4}]),
    (False, [{"pass": False, "offset": 0, "selfCalibration": {"pass": False}}]),
])
@pytest.mark.parametrize("reason", [
    "selector not found in implementation",
    "ambiguous section correspondence",
])
def test_unmatched_sections_remain_routable_without_content_attribution(
    tmp_path: Path, width_pass: bool, slices: list[dict[str, object]], reason: str,
) -> None:
    qa_path = tmp_path / "ref" / "demo" / "fast-qa.json"
    original = {
        "pass": width_pass, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"1440": {
            "pass": width_pass, "heightPass": True, "slices": slices,
            "sections": [{"status": "missing", "selector": "div.section_safety.is-lenis-sticky",
                          "slug": "safety", "reason": reason}],
        }},
    }
    _write(qa_path, original)
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref",
    )
    gaps = [row for row in plan["issues"] if row["kind"] == "section-unmeasurable"]
    assert len(gaps) == 1
    gap = gaps[0]
    assert gap["measurementStatus"] == "unmeasurable"
    assert gap["selector"] == "div.section_safety.is-lenis-sticky"
    assert gap["detail"].startswith(reason)
    assert "establish section correspondence" in gap["detail"]
    assert "VIEW_W=1440" in gap["diagnosisCommand"]
    assert "tree-diff.sh repair-diag-section-1440 https://ref.test/ http://impl.test/" in gap["diagnosisCommand"]
    assert "--widths 1440" in gap["rerunCommand"]
    assert plan["queueEmpty"] is False
    assert plan["needsFullVerification"] is True
    assert json.loads(qa_path.read_text()) == original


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


def test_plan_reports_flat_reference_slice_as_unmeasurable_not_a_video_or_pixel_defect(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    receipt = {"reason": "reference-frame-uniform", "outcome": "unmeasurable", "width": 1280, "offset": 0,
               "ref": {"stddev": 0.0, "dominantValue": 18, "path": "dom-000000-ref.png"}, "attempts": []}
    _write(ref / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1280": {
            "pass": False, "heightPass": True, "docHeightRef": 900, "docHeightImpl": 900,
            "checks": [], "slices": [
                {"pass": False, "offset": 0, "diffFraction": None, "ssim": None, "status": "unmeasurable",
                 "reason": "reference-frame-uniform", "videoPhaseSync": {"status": "no-paired-looping-video"},
                 "frameUniformity": receipt},
            ],
        }}, "gpu": [],
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    assert [row["kind"] for row in plan["issues"]] == ["reference-frame-uniform"]
    issue = plan["issues"][0]
    assert issue["measurementStatus"] == "unmeasurable" and issue["frameUniformity"] == [receipt]
    assert "diagnosisCommand" not in issue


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


def test_raw_slice_pair_routes_readonly_diagnosis_before_browser(tmp_path: Path) -> None:
    _write(tmp_path / "ref" / "demo" / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1440": {"pass": False, "slices": [{
            "pass": False, "offset": 900, "diffFraction": 0.4,
            "refPath": "ref image.png", "implPath": "impl image.png", "diffPath": "diff.png",
        }]}},
        "gpu": [],
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    issue = plan["issues"][0]
    assert issue["diagnosisCommand"] == "python -m ui_clone.fast.slice_diagnosis 'ref image.png' 'impl image.png'"
    assert "auto-diagnose.sh" in issue["followupDiagnosisCommand"]
    assert plan["needsFullVerification"] is True


def test_video_phase_failure_keeps_pixel_failure_but_warns_against_layout_attribution(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "ref" / "demo" / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"1440": {"pass": False, "heightPass": True, "slices": [
            {"pass": False, "offset": 14400, "diffFraction": 0.5109,
             "selfCalibration": {"pass": True},
             "mediaPhase": {"status": "visible-video-phase-unverified",
                            "refBefore": {"videos": [{"currentTime": 1.21}]},
                            "implBefore": {"videos": [{"currentTime": 4.57}]}},
             "refPath": "ref.png", "implPath": "impl.png"},
            {"pass": False, "offset": 23400, "diffFraction": 0.0506,
             "selfCalibration": {"pass": True},
             "mediaPhase": {"status": "visible-video-phase-unverified"}},
        ]}},
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref",
    )
    assert plan["queueEmpty"] is False
    issue = plan["issues"][0]
    assert issue["kind"] == "static-width"
    assert issue["attributionStatus"] == "video-phase-unverified"
    assert issue["videoPhaseOffsets"] == [14400, 23400]
    assert "compare matching video frames" in issue["detail"]


@pytest.mark.parametrize(("scheme", "noted"), [("dark", True), ("light", False), (None, False)])
def test_static_width_names_a_dark_measuring_browser(tmp_path: Path, scheme: str | None, noted: bool) -> None:
    _write(tmp_path / "ref" / "demo" / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"1440": {"pass": False, "heightPass": True, "colorScheme": scheme,
                            "slices": [{"pass": False, "offset": 0, "diffFraction": 0.99, "ssim": 0.05}]}},
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    issue = next(row for row in plan["issues"] if row["kind"] == "static-width")
    assert ("colorScheme" in issue) is noted


def test_static_width_lists_every_failing_slice(tmp_path: Path) -> None:
    rows = [
        {"pass": False, "offset": 900, "diffFraction": 0.2, "ssim": 0.8, "diffPath": "a.png"},
        {"pass": True, "offset": 1800, "diffFraction": 0.0, "ssim": 1.0, "diffPath": "b.png"},
        {"pass": False, "offset": 2700, "diffFraction": 0.6, "ssim": 0.36, "diffPath": "c.png"},
        {"pass": False, "offset": 3600, "diffFraction": 0.0, "ssim": 1.0, "diffPath": "d.png", "domPass": True,
         "rendered": {"pass": False, "ssim": 0.03, "paletteDistance": 32.8, "refPath": "r.png", "implPath": "i.png"}},
    ]
    _write(tmp_path / "ref" / "demo" / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"1440": {"pass": False, "heightPass": True, "slices": rows}},
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    issue = next(row for row in plan["issues"] if row["kind"] == "static-width")
    assert [row["offset"] for row in issue["failingSlices"]] == [900, 2700, 3600]
    assert issue["failingSlices"][2]["rendered"] == {
        "ssim": 0.03, "paletteDistance": 32.8, "refPath": "r.png", "implPath": "i.png"}
    assert issue["failingSlices"][0] == {"offset": 900, "diffFraction": 0.2, "ssim": 0.8, "diffPath": "a.png"}
    assert issue["diffPath"] == "c.png"


def test_unresolved_reveal_is_routed_as_measurement_gap(tmp_path: Path) -> None:
    _write(tmp_path / "ref" / "demo" / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []}, "gpu": [],
        "widths": {"1440": {"pass": False, "slices": [], "checks": [{
            "name": "reveal-trigger", "pass": False, "status": "unmeasurable", "detail": "ambiguous pair",
        }]}},
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    row = next(issue for issue in plan["issues"] if issue["target"] == "reveal-trigger@1440")
    assert row["kind"] == "check-unmeasurable"
    assert row["measurementStatus"] == "unmeasurable"
    assert "before attributing" in row["detail"]

    payload = json.loads((tmp_path / "ref" / "demo" / "fast-qa.json").read_text())
    payload["widths"]["1440"]["checks"][0]["failures"] = [{"text": "zinc", "reason": "never reveals"}]
    _write(tmp_path / "ref" / "demo" / "fast-qa.json", payload)
    mixed = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    confirmed = next(issue for issue in mixed["issues"] if issue["target"] == "reveal-trigger-confirmed@1440")
    assert confirmed["kind"] == "check"
    assert confirmed["confirmedFailures"][0]["text"] == "zinc"
    assert any(issue["kind"] == "check-unmeasurable" for issue in mixed["issues"])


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
    _write(ref / "transitions" / "click-state-result.txt", "✅ target clean\n✅ all 1 click target-run(s) within SSIM threshold\n")
    _write(ref / "transitions" / "trajectory-result.txt", "| 50% | 0 | 0 | ✅ |\n")

    plan = repair_plan.build_repair_plan(
        "https://ref.test/",
        "http://impl.test/",
        "demo",
        "repair",
        ref_root=tmp_path / "ref",
    )

    assert plan["completion"]["coverage"] == "fast-qa+motion"
    assert plan["completion"]["motionFamilies"]["click"]["status"] == "pass"
    plan["completion"] = {key: plan["completion"][key] for key in ("tier", "basis", "checkerLimits", "notMeasured", "unresolvedCount")}
    assert plan == {
        "schemaVersion": 2,
        "component": "demo",
        "queueEmpty": True,
        "needsFullVerification": True,
        "completion": {
            "tier": "PASS",
            "basis": plan["completion"]["basis"],
            "checkerLimits": [],
            "notMeasured": [],
            "unresolvedCount": 0,
        },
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


def test_pixelismo_motion_failure_requires_diagnosis_before_canonical_rerun(tmp_path: Path) -> None:
    # Retained Pixelismo final desktop row, attempt 20261029T034540936875Z-540f3573.
    # Ready receipts took 39118ms/ref and 4394ms/impl; neither records sample age.
    gpu = {
        "selector": "[id='canvas']", "surfaceIndex": 0,
        "artifactDir": "ref/pixelismo/qa-attempts/20261029T034540936875Z-540f3573/gpu/id--canvas-0",
        "captureScrollY": 0.0, "introReadiness": {"ref": True, "impl": True},
        "scrollReachability": {"requestedOffset": 0.0, "selectedDriver": "native", "observedOffset": 0.0},
        "captureRegion": [0, 0, 1440, 900], "verdict": "fail",
        "reason": "motion-character mismatch: ref animates=True (meanFrameDelta=2.74) vs impl animates=False (meanFrameDelta=0.00)",
        "refAnimates": True, "implAnimates": False, "implLive": True,
    }
    path = tmp_path / "ref/demo/fast-qa.json"
    _write(path, {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1440": {"width": 1440, "pass": True, "heightPass": True, "slices": []}},
        "scope": {"acceptanceScope": "desktop", "requiredRenderedWidths": [1440]}, "gpu": [gpu],
    })
    plan = repair_plan.build_repair_plan(
        "https://www.pixelismo.it/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref",
    )
    issue = next(row for row in plan["issues"] if row["kind"] == "gpu")
    diagnosis = issue["gpuDiagnostic"]
    assert diagnosis["symptom"] == "motion-character-mismatch"
    assert diagnosis["captureMode"] == "idle-after-positioning"
    assert diagnosis["triggeredComparison"] == "not-established"
    assert diagnosis["readinessStatus"] == "ready-at-probe"
    assert diagnosis["visibilityStatus"] == diagnosis["sampleAgeSinceReadiness"] == "not-recorded"
    assert diagnosis["observed"]["implLive"] is True  # Context liveness did not become parity.
    assert diagnosis["artifacts"]["readinessReceipts"][0].endswith("settle-ref/intro-readiness.json")
    assert [step["id"] for step in issue["diagnosisSteps"]] == [
        "inspect-retained-samples", "verify-sample-conditions", "compare-idle-and-triggered", "attribute-before-rerun",
    ]
    assert issue["attributionStatus"] == "unresolved-source-or-measurement"
    assert plan["nextCommand"] == issue["diagnosisCommand"]
    # The proposed first step really reads the retained row, without browser/QA execution.
    output = subprocess.run(shlex.split(plan["nextCommand"]), capture_output=True, text=True, check=True, timeout=10)
    assert json.loads(output.stdout) == gpu
    assert issue["rerunCommand"].endswith("--scope desktop")
    assert "focused diagnostic" in issue["rerunAfter"]
    assert plan["completion"]["tier"] == "INCOMPLETE"
    assert plan["queueEmpty"] is False


@pytest.mark.parametrize("readiness,expected", [
    ({"ref": True, "impl": False}, "blocked"),
    ({"ref": True}, "unknown"),
    ({"ref": "true", "impl": True}, "unknown"),
    (None, "unknown"),
])
def test_gpu_diagnosis_does_not_invent_missing_measurement_context(
    tmp_path: Path, readiness: object, expected: str,
) -> None:
    result = repair_plan._gpu_diagnosis({"introReadiness": readiness, "implLive": True}, tmp_path / "qa.json", 0)
    diagnostic = result["gpuDiagnostic"]
    assert diagnostic["readinessStatus"] == expected
    assert diagnostic["captureMode"] == "not-established"
    assert diagnostic["triggeredComparison"] == "not-established"
    assert diagnostic["artifacts"] == {}
    assert "refAnimates" not in diagnostic["observed"]
    assert "checkerLimits" not in result


@pytest.mark.parametrize("visibility,verdict,expected", [
    ("visible-at-boundaries", "fail", "visible-at-boundaries"),
    ("hidden", "incomplete", "hidden"),
    ("unverified", "incomplete", "unverified"),
])
def test_gpu_sample_context_is_retained_and_incomplete_is_routed(
    tmp_path: Path, visibility: str, verdict: str, expected: str,
) -> None:
    context = {side: {
        "visibility": visibility if side == "impl" else "visible-at-boundaries",
        "before": {"status": "observed", "documentAgeMs": 41000, "loadEventAgeMs": 39000},
        "after": {"status": "observed", "documentAgeMs": 43000, "loadEventAgeMs": 41000},
        "sampleDurationMs": 2000, "requestedFrameCount": 6, "capturedFrameCount": 6,
        "path": f"gpu/canvas/{side}/sampling-context.json",
    } for side in ("ref", "impl")}
    summaries = {"ref": {"frameCount": 6, "meanFrameDelta": 2.74, "animates": True},
                 "impl": {"frameCount": 6, "meanFrameDelta": 0.0, "animates": False}}
    _write(tmp_path / "ref/demo/fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1440": {"width": 1440, "pass": True, "heightPass": True, "slices": []}},
        "gpu": [{"selector": "canvas", "verdict": verdict, "samplingContext": context,
                 "motionSummaries": summaries, "refAnimates": True, "implAnimates": False}],
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test", "http://impl.test", "demo", "repair", ref_root=tmp_path / "ref",
    )
    issue = next(row for row in plan["issues"] if row["kind"] == "gpu")
    diagnostic = issue["gpuDiagnostic"]
    assert diagnostic["visibilityStatus"] == expected
    assert diagnostic["observed"]["samplingContext"] == context
    assert diagnostic["observed"]["motionSummaries"] == summaries
    assert diagnostic["sampleAgeSinceReadiness"] == "not-recorded"
    assert issue["measurementStatus"] == ("unmeasurable" if verdict == "incomplete" else "measured-symptom")
    assert plan["completion"]["tier"] == "INCOMPLETE"
    assert plan["nextCommand"] == issue["diagnosisCommand"]
    assert not any(row["kind"] == "qa-unclassified" for row in plan["issues"])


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
        "✅ Label pass-after-retry [single] — capture-flake-confirmed\n"
        "✅ all 1 measured hover target-run(s) within SSIM threshold\n",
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


def test_plan_labels_video_phase_unmeasurable_separately(tmp_path: Path) -> None:
    ref = tmp_path / "ref" / "demo"
    _write(ref / "fast-qa.json", {
        "pass": False, "health": {"pass": True, "checks": []},
        "widths": {"1440": {"pass": False, "heightPass": True, "checks": [], "slices": [
            {"pass": False, "offset": 0, "status": "unmeasurable",
             "reason": "looping-video missing on one side",
             "videoPhaseSync": {"status": "unmeasurable", "reason": "looping-video missing on one side"}},
        ]}}, "gpu": [],
    })
    plan = repair_plan.build_repair_plan(
        "https://ref.test/", "http://impl.test/", "demo", "repair", ref_root=tmp_path / "ref"
    )
    kinds = [issue["kind"] for issue in plan["issues"]]
    assert "video-phase-unmeasurable" in kinds
    assert "static-reference-unmeasurable" not in kinds
    issue = next(i for i in plan["issues"] if i["kind"] == "video-phase-unmeasurable")
    assert "missing on one side" in issue["detail"]


def test_text_diagnosis_keeps_the_failing_viewport_and_canonical_artifact(tmp_path: Path) -> None:
    root = tmp_path / "ref dir"
    ref_url = "https://ref.test/?case=foo&bar=1"
    impl_url = "https://impl.test/?case=foo&bar=1"
    command = repair_plan._check_diagnosis(
        "runtime-text-sequence", "390", ref_url=ref_url, impl_url=impl_url,
        session="run", ref_dir=root,
    )
    assert command
    assert shlex.split(command) == [
        "python", "-m", "ui_clone.fast.qa_text", "--width", "390", ref_url, impl_url,
        str(root / "diagnostics" / "390" / "text"),
    ]
    assert repair_plan._check_diagnosis(
        "runtime-text-sequence", "0", ref_url=ref_url, impl_url=impl_url,
        session="run", ref_dir=root,
    ) is None


def test_text_diagnosis_preserves_the_reviewed_entry_step(tmp_path: Path) -> None:
    rerun = "python -m ui_clone.fast qa ref impl page session --entry-selector '#enter'"
    rows = repair_plan._failed_width_rows(
        {"checks": [
            {"name": "runtime-text-sequence", "pass": False, "detail": "changed heading"},
            {"name": "entry-button", "pass": True, "activated": True},
        ]},
        width="390", qa_path=tmp_path / "fast-qa.json", ref_url="ref", impl_url="impl",
        session="session", ref_root=tmp_path, rerun=rerun,
    )
    assert len(rows) == 1
    assert "diagnosisCommand" not in rows[0]
    assert rows[0]["rerunCommand"] == rerun


def test_keyframe_diagnosis_keeps_the_failing_viewport(tmp_path: Path) -> None:
    ref_dir = tmp_path / "ref dir"
    command = repair_plan._check_diagnosis("keyframes-diff", "390", ref_url="ref", impl_url="impl",
                                         session="run", ref_dir=ref_dir)
    assert command
    tokens = shlex.split(command)
    assert tokens[0] == "VIEW_W=390"
    assert tokens[-1] == str(ref_dir / "diagnostics" / "390" / "transitions")


def test_a_queued_scroll_recording_names_the_classification_it_needs() -> None:
    def issue(family: str) -> dict[str, Any]:
        return {"kind": f"{family}-not-run", "target": family, "rerunCommand": "bash hover.sh" if family == "hover" else "bash video.sh"}

    video, hover = repair_plan._recording_queue([issue("scroll"), issue("splash"), issue("hover")])
    assert video["families"] == ["scroll", "splash"] and "UI_CLONE_OBSERVED_SCROLL=1" in video["note"]
    assert video["reviewInputs"] and hover["reviewInputs"] and "note" not in hover
