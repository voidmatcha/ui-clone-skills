"""Discovery is separate from a reviewed plan and recorder evidence."""

import json
from pathlib import Path

from ui_clone.fast import motion_draft, motion_inventory, repair_plan


def test_round_robin_preserves_selector_ambiguity_and_limits(tmp_path: Path) -> None:
    reference = "https://ref.test/"
    motion = {
        "starts": {"events": [{"target": ".item", "ms": 10, "id": n, "kind": "animationstart"}
                              for n in (1, 2)], "writes": [], "dropped": 1, "writesLimited": False},
        "sliders": [{"target": ".slides"}],
        "transitions": [{"target": f"#row{i}"} for i in range(120)] + [{"target": "x" * 384}],
    }
    inventory = motion_inventory.collect(reference, motion, {})
    result = motion_draft.draft(inventory, motion, [{"selector": "canvas"}], limit=4)
    assert result["omittedGroups"] == 119 and result["missingOrLongSelectors"] == 1
    assert result["windows"]["load"] == "partial"
    assert result["candidates"][-1]["distinctObservedNodes"] == 2
    assert [r["source"] for r in result["candidates"]] == ["gpu", "sliders", "transitions", "load"]
    assert result["acceptanceEligible"] is False and "targets" not in result
    (tmp_path / "motion-targets.draft.json").write_text(json.dumps(result))
    review = motion_inventory.review(tmp_path, {"refUrl": reference})
    assert review["draftCandidates"] == 4
    assert review["declared"] is None
    assert "coverage unknown" in motion_inventory.disclosure({"motionReview": review})
    assert "draftCandidates" not in motion_inventory.review(tmp_path, {"refUrl": "other"})
    plan = {"reference": reference, "targets": [{"id": "menu", "trigger": "click"}]}
    (tmp_path / "motion-targets.json").write_text(json.dumps(plan))
    review = motion_inventory.review(tmp_path, {"refUrl": reference})
    assert review["declared"] == review["unresolved"] == 1


def test_recording_queue_preserves_scope_and_groups_shared_commands(tmp_path: Path) -> None:
    issues = []
    for family in ("splash", "scroll", "click", "hover"):
        issue = repair_plan._motion_not_run_issue(
            family, {"status": "stale" if family == "hover" else "not-run"},
            ref_url="https://ref.test/", impl_url="http://impl.test/", session="repair", ref_dir=tmp_path,
        )
        repair_plan._scope_motion_rerun(issue, {"scope": {"requiredRenderedWidths": [1440, 390]}})
        issues.append(issue)
    tasks = repair_plan._recording_queue(issues + [{"kind": "check", "target": "hover"}])
    assert len(tasks) == 3
    assert tasks[0]["families"] == ["splash", "scroll"]
    assert tasks[0]["remainingWidths"] == [390]
    assert tasks[0]["command"].startswith("VIEW_W=1440 VIEW_H=900 ")
    assert all(t["reviewInputs"] and "390x900" in t["command"] for t in tasks[1:])


def test_observer_and_listener_hints_do_not_prove_a_trigger() -> None:
    motion = {
        "intersectionObservers": [{"targetRecords": [{"id": 2, "target": ".box"}]},
                                  {"targets": [".box", ".poster"]}],
        "listeners": [{"on": "window", "type": "wheel"}, {"on": "#menu", "type": "pointerover"}],
    }
    result = motion_draft.draft(motion_inventory.collect("ref", motion, {}), motion, [], limit=8)
    box, menu, poster = result["candidates"]
    assert box["signals"] == 2 and box["distinctObservedNodes"] == 1
    assert menu["hints"] == ["pointerover"] and poster["selector"] == ".poster"
    assert all("trigger" not in candidate for candidate in result["candidates"])


def test_an_element_seen_by_several_sources_takes_one_place() -> None:
    tabs = [{"target": f"#tab{n}", "ms": 10, "id": n + 1, "kind": "transitionrun", "name": "color"} for n in range(3)]
    motion = {"starts": {"events": tabs, "writes": [], "dropped": 0, "writesLimited": False},
              "waapi": [{"target": f"#tab{n}"} for n in range(3)],
              "transitions": [{"target": f"#tab{n}", "property": "all"} for n in range(3)] + [{"target": "#menu"}]}
    inventory = motion_inventory.collect("ref", motion, {})
    result = motion_draft.draft(inventory, motion, [], limit=4)
    rows = {row["selector"]: row for row in result["candidates"]}
    assert set(rows) == {"#tab0", "#tab1", "#tab2", "#menu"} and result["omittedGroups"] == 0
    seen = {rows["#tab0"]["source"], *rows["#tab0"]["alsoIn"]}
    assert seen == {"waapi", "transitions", "load"} and "alsoIn" not in rows["#menu"]
    short = motion_draft.draft(inventory, motion, [], limit=2)
    assert len(short["candidates"]) == 2 and short["omittedGroups"] == 2
    assert len({row["selector"] for row in short["candidates"]}) == 2


def test_repair_routes_unmeasured_owners_separately_from_measured_differences() -> None:
    entries = [
        {"selector": ".card", "outcome": "unmeasurable", "implementation": {"before": {"_hover": {
            "preparation": {"candidates": [{"category": "outside-viewport"}, {"category": "invisible"}]}
        }}}},
        {"selector": ".logo", "outcome": "fail"},
        {"selector": ".nav", "outcome": "skip"},
    ]
    first, second = repair_plan._hover_diagnostics(entries)
    assert first["candidateCategories"] == ["invisible", "outside-viewport"]
    assert "UI_CLONE_HOVER_PLAN" in first["nextStep"]
    assert second["outcome"] == "fail" and "endpoints" in second["nextStep"]
