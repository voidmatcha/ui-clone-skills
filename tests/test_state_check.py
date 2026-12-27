"""Regression controls for serial, unmasked diagnostic route checks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from ui_clone.fast import state_check as sc

STATE = {"path": "/about", "landmark": "h1", "text": "About"}
PLAN = {"states": [STATE], "widths": [320], "height": 240}
ORIGINS = ["https://site.test", "http://localhost:3011", "http://localhost:3012"]


def group(out: Path) -> list[sc.Row]:
    visits = sc.prepare(PLAN, ORIGINS)[0]
    (out / "visits.json").write_text(json.dumps(visits))
    for v in visits:
        shot = {
            "url": v["url"],
            "width": 320,
            "height": 240,
            "dpr": 1,
            "documentHeight": 400,
            "x": 0,
            "y": 0,
            "ready": "complete",
            "fonts": "loaded",
            "pendingImages": 0,
            "matches": 1,
            "visible": True,
            "textFound": True,
            "unobstructed": True,
            "landmarkBox": [0, 20, 120, 24],
            "userAgent": "Chromium",
            "links": ["/other"],
            "atMs": 1020,
        }
        data = {**v, "status": 200, "scrollMs": 10, "before": shot, "after": shot}
        (out / (v["id"] + ".json")).write_text(json.dumps(data))
        picture(out, v["id"])
    return visits


def picture(out: Path, key: str, color: str = "navy") -> None:
    image = Image.new("RGB", (320, 240), "white")
    ImageDraw.Draw(image).rectangle((20, 30, 200, 180), fill=color)
    image.save(out / (key + ".png"))


def edit(out: Path, key: str, **updates: Any) -> None:
    path = out / (key + ".json")
    data = json.loads(path.read_bytes())
    data["after"].update(updates)
    path.write_text(json.dumps(data))


def test_product_frozen_before_capture_and_width_gaps_reported(tmp_path: Path) -> None:
    cases = sc.prepare({"states": [STATE, {**STATE, "path": "/"}]}, ORIGINS)
    assert len(cases) == 6
    assert len({v["id"] for case in cases for v in case}) == 36
    assert [v["role"] for v in cases[0]] == [
        "source",
        "current",
        "candidate",
        "candidate",
        "current",
        "source",
    ]
    assert [v["role"] for v in sc.prepare(PLAN, ORIGINS[:1])[0]] == ["source", "source"]
    result = sc.summarize([group(tmp_path)], tmp_path)
    assert result["acceptanceEligible"] is False
    assert result["unverifiedStandardWidths"] == [390, 768, 1440]
    assert result["unverifiedLinks"] == ["/other"]
    assert result["rows"][0]["status"] == "identical-samples"


@pytest.mark.parametrize(
    "role,status", [("candidate", "regressed-sample"), ("current", "resolved-sample")]
)
def test_repair_requires_all_four_pairs(tmp_path: Path, role: str, status: str) -> None:
    visits = group(tmp_path)
    for i in (0, 1):
        picture(tmp_path, f"00-{role}-{i}", "red")
    result = sc.inspect_group(visits, tmp_path)
    assert result["status"] == status
    assert len(result["comparisons"][role]["pairs"]) == 4


@pytest.mark.parametrize(
    "change",
    [
        {"url": "https://site.test/"},
        {"matches": 2},
        {"textFound": False},
        {"visible": False},
        {"y": 8},
        {"ready": "loading"},
        {"fonts": "loading"},
        {"width": 800},
        {"pendingImages": 1},
        {"unobstructed": False},
        {"atMs": 1},
        {"dpr": 2},
    ],
)
def test_invalid_source_never_looks_clean(change: sc.Row, tmp_path: Path) -> None:
    visits = group(tmp_path)
    edit(tmp_path, "00-source-1", **change)
    row = sc.inspect_group(visits, tmp_path)
    assert row["status"] == "source-unavailable"
    assert row["buildObservations"]["candidate"] == "unresolved"


def test_drift_and_absent_landmark_are_both_retained(tmp_path: Path) -> None:
    visits = group(tmp_path)
    picture(tmp_path, "00-source-1", "red")
    edit(tmp_path, "00-candidate-1", matches=0)
    row = sc.inspect_group(visits, tmp_path)
    assert row["status"] == "source-variable"
    assert row["issues"]["candidate"] == ["landmark"]
    assert row["comparisons"]["current"]["pairs"][2]["changedPixels"] > 0


def test_partial_failure_retains_good_candidate_observations(tmp_path: Path) -> None:
    visits = group(tmp_path)
    (tmp_path / "00-current-1.json").unlink()
    row = sc.inspect_group(visits, tmp_path)
    assert row["status"] == "implementation-unresolved"
    assert row["buildObservations"] == {"current": "unresolved", "candidate": "identical-samples"}


@pytest.mark.parametrize(
    "update",
    [
        {"states": []},
        {"widths": [320, 320]},
        {"widths": [True]},
        {"height": -1},
        {"settleMs": False},
        {"states": [STATE, STATE]},
        {"states": [{**STATE, "path": "//another.test/path"}]},
        {"states": [{**STATE, "path": "/a/../b"}]},
        {"states": [{**STATE, "text": ""}]},
        {"states": [{**STATE, "click": "#delete"}]},
    ],
)
def test_bad_plan_does_not_reach_browser(update: sc.Row) -> None:
    with pytest.raises(ValueError):
        sc.prepare({**PLAN, **update}, ORIGINS)


def test_command_preserves_evidence_and_records_missing_visits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(PLAN))
    out = tmp_path / "report"
    args = [*ORIGINS[:2], "--plan", str(plan), "--out", str(out)]
    calls = []

    def fail(*args: Any, **kwargs: Any) -> None:
        calls.append(args)
        raise OSError("not installed")

    monkeypatch.setattr(sc.subprocess, "run", fail)
    assert sc.main(args) == 2
    report = json.loads((out / "states.json").read_bytes())
    assert len(report["rows"][0]["visits"]) == 4 and report["captureExit"] == -1
    assert sc.main(args) == 2 and len(calls) == 1


def test_same_pixels_do_not_hide_different_transition_declarations(tmp_path: Path) -> None:
    visits = group(tmp_path)
    for visit in visits:
        path = tmp_path / (visit["id"] + ".json")
        data = json.loads(path.read_bytes())
        duration = "0.4s" if visit["role"] == "source" else "0s"
        for slot in ("before", "after"):
            data[slot]["controls"] = [
                {
                    "tag": "button",
                    "label": "Shop",
                    "transitionProperty": "opacity",
                    "delay": "0s",
                    "easing": "ease",
                    "duration": duration,
                }
            ]
        path.write_text(json.dumps(data))
    result = sc.summarize([visits], tmp_path)
    row = result["rows"][0]
    assert row["status"] == "identical-samples"
    assert len(row["timingReview"]) == 2
    assert result["reviewQueue"] == [{"case": 0, "action": "replay-control-and-verify-timing"}]
    edit(tmp_path, "00-source-1", controlsTruncated=True)
    assert not sc.summarize([visits], tmp_path)["rows"][0]["timingReview"]


def test_footer_height_does_not_imply_a_viewport_regression(tmp_path: Path) -> None:
    visits = group(tmp_path)
    for i in (0, 1):
        edit(tmp_path, f"00-candidate-{i}", documentHeight=870)
    row = sc.inspect_group(visits, tmp_path)
    assert row["status"] == "identical-samples"
    assert row["documentHeights"]["candidate"] == [400, 870, 400, 870]


def test_incomplete_layout_does_not_drop_other_build(tmp_path: Path) -> None:
    visits = group(tmp_path)
    edit(tmp_path, "00-current-0", landmarkBox=None)
    row = sc.inspect_group(visits, tmp_path)
    assert row["issues"]["current"] == ["layout"]
    assert row["buildObservations"]["candidate"] == "identical-samples"
