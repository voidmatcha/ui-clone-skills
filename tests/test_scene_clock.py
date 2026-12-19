"""Clock comparisons preserve the submitted position and the post-tick position."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from ui_clone.fast import scene_clock as clock
from ui_clone.fast.scene_wheel import compare_wheel

Row = dict[str, Any]
MATRIX = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _visit(url: str, previous: bool) -> Row:
    plan: Row = dict(
        selector="canvas",
        group="drawArrays:0:1",
        viewport=dict(width=1440, height=900, deviceScaleFactor=1),
        initialWaitMs=100,
        delta=80,
        startPx=100,
        durationMs=800,
        epochMs=clock.EPOCH,
        anchorMs=60000,
        stepMs=16,
        realGapMs=100,
        targetsMs=[*range(0, 600, 16), 800],
    )
    legs = []
    for idx, label in enumerate(clock.LABELS):
        start, end = (100, 180) if idx == 0 else (180, 100)
        sign = 1 if idx == 0 else -1
        at = 60512 + idx * 1056

        def position(t: int) -> int:
            return start + sign * min(max(t, 0) * 2, 80)

        def state(t: int, events: int = 1) -> Row:
            return dict(
                now=at + 16 * t,
                wall=clock.EPOCH + at + 16 * t,
                y=position(t),
                visible=True,
                cssAnimations=0,
                fonts="loaded",
                rect=[0, 0, 320, 200],
                size=[320, 200],
                groups=4 + t,
                events=events,
                draws=1,
            )

        frames = [
            dict(
                frame=n + 10,
                atMs=at + 16 * n,
                lastMs=at + 16 * n,
                draws=1,
                mixed=False,
                y=position(n - int(previous)),
                viewport=[0, 0, 320, 200],
                modelView=MATRIX,
                projection=MATRIX,
            )
            for n in range(-3, 51)
        ]
        samples = []
        for ms in plan["targetsMs"]:
            snap = state(ms // 16)
            samples.append(
                dict(
                    targetMs=ms,
                    before=snap.copy(),
                    middle=snap.copy(),
                    after=snap.copy(),
                    first=dict(file="a", sha256=str(position(ms // 16))),
                    second=dict(file="b", sha256=str(position(ms // 16))),
                    elapsedRealMs=100,
                )
            )
        legs.append(
            dict(
                label=label,
                startMs=at - 64,
                endMs=at + 800,
                startY=start,
                endY=end,
                origin=clock.EPOCH,
                events=[
                    dict(
                        atMs=at,
                        observedMs=at,
                        trusted=True,
                        deltaMode=0,
                        deltaX=0,
                        deltaY=sign * 80,
                        y=start,
                    )
                ],
                hidden=False,
                issues=[],
                canvas=dict(width=320, height=200),
                context=dict(kind="webgl"),
                drawCount=len(frames),
                frames=frames,
                samples=samples,
                preInput=state(0, 0),
                input=state(0),
            )
        )
    return dict(
        kind="controlled-wheel-scene",
        schemaVersion=1,
        visitId=str(uuid4()),
        acceptanceEligible=False,
        wholeCloneCertified=False,
        realTime=False,
        plan=plan,
        url=url,
        beforePauseMs=102,
        driverSha256="a" * 64,
        wheelSha256="b" * 64,
        observerSha256="c" * 64,
        browserVersion="test",
        playwrightVersion="test",
        issues=[],
        legs=legs,
    )


def _score(a: Path, b: Path, h: tuple[str, str]) -> Row:
    return dict(status="measured", exact=h[0] == h[1], ssim=1 if h[0] == h[1] else 0.5)


@pytest.fixture
def cohort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Real raster, tamper and path checks run in test_scene_clock_capture.py.
    monkeypatch.setattr(clock, "_png", lambda folder, record, name: record["sha256"])
    monkeypatch.setattr(clock, "_metric", _score)
    for a, b in clock.REPEATS.items():
        for arm in (a, b):
            folder = tmp_path / arm
            folder.mkdir()
            (folder / "clock.json").write_text(
                json.dumps(_visit("https://example.org/" + a, a != "baseline"))
            )
    return tmp_path


def test_draw_position_is_not_the_final_page_position(cohort: Path) -> None:
    result = clock.compare_clock(cohort)
    assert not result["acceptanceEligible"] and not result["realTime"]
    assert result["summary"]["shared"] == result["summary"]["planned"] == 78
    for leg in result["first600ms"].values():
        assert leg["drawPosition"]["reference"] == dict(
            movingTicks=37, previous=37, current=0, other=0
        )
        assert leg["drawPosition"]["baseline"]["current"] == 37
        pair = leg["sharedMeans"]["reference:baseline"]
        assert pair["meanScrollErrorPx"] == 0 and pair["meanDrawScrollErrorPx"] > 1
        assert leg["sharedMeans"]["reference:implementation"]["meanDrawScrollErrorPx"] == 0
    with pytest.raises(ValueError):
        compare_wheel(
            *(cohort / a / "clock.json" for a in ("reference", "implementation", "repeat"))
        )


@pytest.mark.parametrize(
    "change",
    [
        "grid",
        "event",
        "origin",
        "gap",
        "time",
        "id",
        "url",
        "identity",
        "plan",
        "pre",
        "paused",
        "claim",
        "native",
        "double",
        "static",
        "zero",
        "draw",
    ],
)
def test_malformed_visit_and_local_instability(cohort: Path, change: str) -> None:
    path = cohort / "implementation-repeat" / "clock.json"
    v = json.loads(path.read_text())
    leg = v["legs"][0]
    if change == "grid":
        v["plan"]["targetsMs"].pop()
    if change == "event":
        leg["events"][0]["trusted"] = False
    if change == "origin":
        leg["origin"] += 1000
    if change == "gap":
        leg["samples"][4]["elapsedRealMs"] = 99
    if change == "time":
        leg["frames"][4]["atMs"] += 1
    if change == "id":
        v["visitId"] = json.loads((cohort / "reference/clock.json").read_text())["visitId"]
    if change == "url":
        v["url"] += "-different"
    if change == "identity":
        v["observerSha256"] = "f" * 64
    if change == "plan":
        v["plan"]["initialWaitMs"] += 10
    if change == "pre":
        leg["preInput"]["events"] = 1
    if change == "paused":
        leg["samples"][4]["middle"]["now"] += 16
    if change == "claim":
        v["acceptanceEligible"] = True
    if change == "native":
        v["kind"] = "wheel-scene"
    if change == "double":
        leg["events"] *= 2
    if change == "zero":
        leg["samples"][0]["targetMs"] = False
    if change == "draw":
        leg["frames"].pop()
    if change == "static":
        for s in leg["samples"]:
            s["first"]["sha256"] = s["second"]["sha256"] = "same"
    path.write_text(json.dumps(v))
    report = clock.compare_clock(cohort)
    if change in ("gap", "paused"):
        assert report["summary"]["shared"] == 77
        assert not report["slots"][4]["shared"]
        assert (
            report["first600ms"]["forward"]["drawPosition"]["implementation-repeat"]["movingTicks"]
            == 35
        )
    else:
        assert report["sources"]["implementation-repeat"]["issues"]
        assert report["summary"]["shared"] == 0
        assert report["summary"]["sharedMeans"]["reference:implementation"]["meanSSIM"] is None
        assert report["summary"]["pairCoverage"]["reference:implementation"]["count"] == 78
    assert not report["acceptanceEligible"]


def test_partial_report_and_overwrite_guard(cohort: Path) -> None:
    (cohort / "repeat/clock.json").unlink()
    out = cohort / "comparison.json"
    assert clock.main([str(cohort), "--out", str(out)]) == 2
    assert json.loads(out.read_text())["summary"]["shared"] == 0
    with pytest.raises(SystemExit):
        clock.main([str(cohort), "--out", str(out)])


def test_repeat_order_uses_only_shared_moving_ticks(cohort: Path) -> None:
    path = cohort / "repeat/clock.json"
    v = _visit("https://example.org/reference", False)
    v["legs"][0]["frames"][4]["y"] = 101
    v["legs"][0]["samples"][4]["elapsedRealMs"] = 99
    path.write_text(json.dumps(v))
    result = clock.compare_clock(cohort)
    forward = result["first600ms"]["forward"]
    assert forward["repeatOrder"]["reference"] == dict(
        sharedMovingTicks=35, comparableTicks=34, differentTicks=34, unmatchedTicks=2
    )
    assert forward["repeatOrder"]["baseline"]["differentTicks"] == 0
    assert result["summary"]["repeatOrder"]["reference"]["differentTicks"] == 71
    assert not result["acceptanceEligible"]


@pytest.mark.parametrize("missing", [None, "modelView", "projection", "mixed"])
def test_ambiguous_draws_keep_separate_pixel_coverage(cohort: Path, missing: str | None) -> None:
    path = cohort / "implementation" / "clock.json"
    v = json.loads(path.read_text())
    frame = v["legs"][0]["frames"][4]
    if missing:
        del frame[missing]
    else:
        frame["mixed"] = True
    path.write_text(json.dumps(v))
    s = clock.compare_clock(cohort)["first600ms"]["forward"]
    assert s["shared"] == 38 and s["matrixShared"] == 37
    assert s["sharedMeans"]["reference:implementation"]["matrixCount"] == 37
    assert s["sharedMeans"]["reference:baseline"]["matrixCount"] == 38
