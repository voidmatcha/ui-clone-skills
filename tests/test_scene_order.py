"""Reject incomplete, duplicated or ambiguous WebGL callback evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from ui_clone.fast.scene_order import FIELDS, HASHES, examine, main, summarize

Row = dict[str, Any]


def _visit() -> Row:
    visit: Row = dict(
        kind="wheel-callback-order",
        schemaVersion=1,
        historyFields=FIELDS,
        visitId=str(uuid4()),
        acceptanceEligible=False,
        wholeCloneCertified=False,
        url="https://example.com/",
        browserVersion="1",
        playwrightVersion="1",
        plan=dict(
            clock="native",
            viewport=dict(width=1440, height=900, deviceScaleFactor=1),
            selector="canvas",
            group="drawArrays:0:1",
            startPx=0,
            delta=10,
            durationMs=1000,
            initialWaitMs=0,
        ),
        issues=[],
        history=[],
        legs=[],
        **dict.fromkeys(HASHES, "a" * 64),
    )
    for i, (label, start, end) in enumerate((("forward", 0, 10), ("return", 10, 0))):
        ms = i * 1200
        leg: Row = dict(
            label=label,
            startY=start,
            endY=end,
            startMs=ms,
            endMs=ms + 1100,
            events=[
                dict(
                    afterCallbacks=0,
                    atMs=ms + 5,
                    observedMs=ms + 6,
                    deltaY=end - start,
                    deltaMode=0,
                    deltaX=0,
                    y=start,
                    trusted=True,
                )
            ],
            issues=[],
            unboundDraws=0,
            drawCount=1,
            callbacks=[],
        )
        for index in range(2):
            history = [ms + 16, i * 2 + index + 1, index + 1, None, ms]
            visit["history"].append(history)
            leg["callbacks"].append(
                dict(
                    **dict(zip(FIELDS, history, strict=True)),
                    enterY=start,
                    exitY=start if index == 0 else end,
                    draws=[dict(count=1, y=start)] if index == 0 else [],
                )
            )
        visit["legs"].append(leg)
    return visit


def test_only_issues_duplicate_visit_and_never_overwrites(tmp_path: Path) -> None:
    path = tmp_path / "order.json"
    path.write_text(json.dumps(_visit()))
    result = summarize([path, path])
    assert len(result["visits"]) == 1 and "Duplicate" in result["issues"][0]
    assert result["acceptanceEligible"] is False and result["wholeCloneCertified"] is False
    assert [leg["orders"] for leg in result["visits"][0]["legs"]] == [{"draw-first": 1}] * 2
    output = tmp_path / "summary.json"
    args = [str(path), "--out", str(output)]
    assert main(args) == 0
    saved = output.read_bytes()
    with pytest.raises(SystemExit):
        main(args)
    assert output.read_bytes() == saved


@pytest.mark.parametrize(
    "defect", ["history", "wheel", "between", "unbound", "position", "draws", "repeat", "claim"]
)
def test_invalid_receipt(defect: str) -> None:
    visit = _visit()
    forward = visit["legs"][0]
    if defect == "history":
        visit["history"][0][2] += 1
    elif defect == "wheel":
        forward["events"][0]["trusted"] = False
    elif defect == "between":
        forward["callbacks"][1]["enterY"] += 1
    elif defect == "unbound":
        forward["unboundDraws"] = 1
    elif defect == "position":
        forward["callbacks"][0]["draws"][0]["y"] = 5
    elif defect == "draws":
        forward["drawCount"] = 2
    elif defect == "repeat":
        visit["history"][1][1] = visit["history"][0][1]
    else:
        visit["acceptanceEligible"] = True
    with pytest.raises(ValueError):
        examine(visit)


def test_ambiguous_drawing_is_retained_without_a_winning_tick(tmp_path: Path) -> None:
    visit = _visit()
    forward = visit["legs"][0]
    forward["callbacks"][1]["draws"] = [dict(y=10, count=1)]
    forward["drawCount"] = 2
    path = tmp_path / "order.json"
    path.write_text(json.dumps(visit))
    output = tmp_path / "report.json"
    assert main([str(path), "--out", str(output)]) == 2
    result = json.loads(output.read_text())
    assert result["issues"]
    assert result["visits"][0]["legs"][0]["orders"] == {"unresolved": 1}
    assert result["visits"][0]["legs"][1]["orders"] == {"draw-first": 1}


def _save(tmp_path: Path, visit: Row) -> Path:
    path = tmp_path / f"{visit['visitId']}.json"
    path.write_text(json.dumps(visit))
    return path


def test_wait_must_cover_plan_after_observed_wheel(tmp_path: Path) -> None:
    visit = _visit()
    visit["legs"][0]["endMs"] = 1005
    result = summarize([_save(tmp_path, visit)])
    measured = result["visits"][0]
    assert measured["unresolved"] and not measured["windowCovered"]
    forward, reverse = measured["legs"]
    assert forward["observedAfterWheelMs"] == 999
    assert forward["windowShortfallMs"] == 1
    assert reverse["windowShortfallMs"] == 0
    assert forward["orders"] == {"draw-first": 1}
    assert result["issues"] and result["groups"][0]["clocks"]["native"]["unresolvedVisits"] == 1


def test_exact_window_and_sparse_tail_stay_distinct(tmp_path: Path) -> None:
    visit = _visit()
    visit["legs"][0]["endMs"] = 1006
    result = summarize([_save(tmp_path, visit)])
    forward = result["visits"][0]["legs"][0]
    assert forward["windowShortfallMs"] == 0
    assert forward["lastCallbackToEndMs"] == 990
    assert forward["movingTicks"] == 1
    assert forward["order"] == "draw-first"
    assert result["groups"][0]["clocks"]["native"]["status"] == "single-visit"
    assert result["groups"][0]["comparison"] == "insufficient"


def _scroll_first(visit: Row) -> None:
    for leg in visit["legs"]:
        before, after = leg["callbacks"]
        before["draws"] = []
        before["exitY"] = after["enterY"] = leg["endY"]
        after["draws"] = [dict(count=1, y=leg["endY"])]


def test_clocks_compare_same_target_and_plan_within_independent_visits(tmp_path: Path) -> None:
    visits = [_visit() for _ in range(7)]
    for visit in visits:
        visit["plan"]["durationMs"] = 800
    for visit in visits[2:4]:
        visit["plan"]["clock"] = "controlled"
        _scroll_first(visit)
    visits[4]["url"] += "other"
    visits[5]["plan"]["delta"] = 11
    for leg in visits[5]["legs"]:
        leg["events"][0]["deltaY"] *= 1.1
    visits[6]["observerSha256"] = "b" * 64
    result = summarize([_save(tmp_path, visit) for visit in visits])
    assert result["issues"] == []
    assert len(result["groups"]) == 4
    group = next(g for g in result["groups"] if "controlled" in g["clocks"])
    assert group["comparison"] == "different"
    for clock, order in (("native", "draw-first"), ("controlled", "scroll-first")):
        measured = group["clocks"][clock]
        assert measured["visits"] == 2 and measured["status"] == "consistent"
        assert measured["directions"]["forward"] == measured["directions"]["return"] == {order: 2}
    assert result["acceptanceEligible"] is False


def test_mixed_visits_have_no_majority_winner(tmp_path: Path) -> None:
    visits = [_visit() for _ in range(3)]
    _scroll_first(visits[0])
    group = summarize([_save(tmp_path, v) for v in visits])["groups"][0]
    assert group["clocks"]["native"]["status"] == "mixed"
    assert group["clocks"]["native"]["directions"]["forward"] == {
        "scroll-first": 1,
        "draw-first": 2,
    }
    assert group["comparison"] == "insufficient"
