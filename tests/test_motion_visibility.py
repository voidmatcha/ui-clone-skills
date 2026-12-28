"""Rendered evidence must veto a misleading native trajectory."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from ui_clone.fast import motion_loop

Row = dict[str, Any]


def visit(folder: Path, variant: str) -> tuple[Row, dict[str, Row]]:
    folder.mkdir()
    plan = dict(
        out=str(folder),
        width=120,
        height=60,
        durationMs=200,
        activeMs=100,
        axis="left",
        reference="https://ref.test/",
        candidate="https://copy.test/",
    )
    rows = {}
    for side in "abc":
        kind = variant if side == "c" or variant.startswith("reference") else "ok"
        end = {"partial": 30, "reference-wrap": -5200, "wrap": -5200}.get(kind, 60)

        def frame(t: int, x: int) -> Row:
            return dict(
                t=t,
                left=x,
                top=10,
                width=30,
                height=30,
                opacity=int(kind != "transparent"),
                effectiveOpacity=int(kind not in ("ancestor", "transparent")),
                displayed=kind != "hidden",
                visibleBox=x >= 0,
            )

        before = frame(0, 10)
        frames = [frame(t, end) for t in range(20, 221, 20)]
        step = dict(
            before=before,
            frames=frames,
            events=[dict(t=1, framesBefore=0)],
            shots={"active": [101, 110], "end": [201, 210]},
        )
        rows[side] = dict(
            destination=plan["candidate" if side == "c" else "reference"],
            steps=[step],
            probes={
                label: dict(sample, hits=5, hitMask=31, paint=True)
                for label, sample in (
                    ("idle", before),
                    ("0-active", frames[4]),
                    ("0-end", frames[-1]),
                )
            },
        )
        for label in ("idle", "0-active", "0-end"):
            image = Image.new("RGB", (120, 60), "white")
            draw = ImageDraw.Draw(image)
            # Unrelated motion outside the target cannot establish a response.
            draw.point((115, 55), fill="red" if label == "idle" else "green")
            if kind == "distractor":
                draw.point((50, 20), fill="red" if label == "idle" else "green")
            elif kind not in ("ancestor", "hidden", "transparent", "covered", "reference-blank"):
                x = 10 if label == "idle" or (label == "0-active" and kind == "late") else end
                draw.rectangle((x, 10, x + 29, 39), fill="red" if kind == "wrong-paint" else "blue")
            image.save(folder / f"{side}-{label}.png")
    return plan, rows


@pytest.mark.parametrize(
    "variant,expected",
    [
        ("transparent", "candidate-inactive"),
        ("ancestor", "candidate-inactive"),
        ("hidden", "candidate-inactive"),
        ("covered", "candidate-inactive"),
        ("late", "candidate-inactive"),
        ("distractor", "candidate-inactive"),
        ("reference-blank", "reference-inactive"),
        ("reference-wrap", "reference-wrap"),
        ("wrap", "candidate-wrap"),
        ("ok", "measured"),
    ],
)
def test_visibility_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str, expected: str
) -> None:
    control: Row = {}
    if not variant.startswith("reference"):
        base, source = visit(tmp_path / "control", "ok")
        monkeypatch.setattr(
            motion_loop.native_trace,
            "capture",
            lambda _: ({"status": "recorded", "warnings": [], "steps": [{}]}, source),
        )
        assert motion_loop._native_scores(base, control)[0] == "measured"
    plan, rows = visit(tmp_path / "run", variant)
    monkeypatch.setattr(
        motion_loop.native_trace,
        "capture",
        lambda _: ({"status": "recorded", "warnings": [], "steps": [{}]}, rows),
    )
    state, scores = motion_loop._native_scores(plan, control)
    assert state == expected
    if state == "measured":
        assert scores["0/active/ae"] == scores["0/end/ssimLoss"] == 0
    else:
        assert not scores


def test_pixel_losses_cannot_be_hidden_by_better_coordinates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    control: Row = {}
    scores = {}
    for variant in ("ok", "partial", "wrong-paint"):
        plan, rows = visit(tmp_path / variant, variant)

        def capture(_: Row) -> Any:
            return {"status": "recorded", "warnings": [], "steps": [{}]}, rows

        monkeypatch.setattr(motion_loop.native_trace, "capture", capture)
        state, scores[variant] = motion_loop._native_scores(plan, control)
        assert state == "measured"
    assert scores["wrong-paint"]["0/sample/5"] < scores["partial"]["0/sample/5"]
    assert scores["wrong-paint"]["0/idle/ae"] > scores["partial"]["0/idle/ae"]


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node")
def test_wheel_deadlines_do_not_wait_for_browser_acknowledgements() -> None:
    script = """
    import {dispatchWheels} from './scripts/extract/input-wheel.mjs';
    let time=0;
    const sent=[],pending=[];
    const wheel=async dy=>{
      sent.push([dy,time]);
      if(dy===1) await new Promise(resolve=>pending.push(resolve));
      if(dy===3) pending.shift()();
    };
    const plan=[0,40,80].map((ms,i)=>({ms,deltaY:i+1}));
    const result={deliveries:[],issues:[]};
    await dispatchWheels(plan,result,wheel,()=>time,async ms=>{time+=ms+(time===0?9:0)});
    const replays=[];
    for (const side of ["a","b","c"]){
      time=0;
      const trial={side,frameIntervalMs:16,deliveries:[],issues:[]};
      await dispatchWheels(plan,trial,async()=>{},()=>time,async ms=>{time+=ms});
      replays.push(trial.deliveries.map(d=>[d.ms,d.dispatchMs]));
    }
    console.log(JSON.stringify({sent,deliveries:result.deliveries,replays}));
    """
    p = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=10
    )
    assert p.returncode == 0, p.stderr
    record = json.loads(p.stdout)
    assert record["sent"] == [[1, 0], [2, 49], [3, 80]]
    assert [d["dispatchMs"] for d in record["deliveries"]] == [0, 49, 80]
    assert record["deliveries"][0]["ackDurationMs"] == 80
    assert record["replays"][0] == [[0, 0], [40, 40], [80, 80]]
    assert record["replays"][1] == record["replays"][2] == [[0, 0], [40, 32], [80, 72]]


def test_unwrap_only_a_reviewed_period_before_interpolation() -> None:
    from ui_clone.fast.native_region import continuous_step

    plan = dict(width=1440, height=900, axis="left", wrapPx=5220)
    raw: Row = dict(
        before=dict(left=-700, t=0), frames=[dict(left=-710, t=10), dict(left=4495, t=30)]
    )
    step, jumps = continuous_step(plan, raw)
    assert step is not None
    assert jumps == [1] and [f["left"] for f in step["frames"]] == [-710, -725]
    assert raw["frames"][1]["left"] == 4495
    assert continuous_step(dict(plan, wrapPx=2000), raw)[0] is None
    assert continuous_step(dict(plan, wrapPx=None), raw)[0] is None


def test_only_reviewed_wheel_periods_are_used() -> None:
    from ui_clone.fast.motion_targets import route

    target: Row = dict(id="gallery", trigger="wheel", selector="article", deltas=[280])
    for bad in (True, 0, -500, "5200", float("nan")):
        assert route(dict(target, options={"wrapPx": bad}))["driver"] == "blocked"
    assert route(dict(target, options={"wrapPx": 5228.28}))["driver"] == "native-wheel"
    assert (
        route(dict(id="item", trigger="hover", selector=".card", options={"wrapPx": 5228}))[
            "driver"
        ]
        == "blocked"
    )


@pytest.mark.parametrize(
    "block",
    ["covered", "empty", "missing", "off-target", "ignored", "ok", "limit", "canvas", "source"],
)
def test_screen_probes_bind_pixels_to_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, block: str
) -> None:
    control: Row = {}
    for attempt in ("control", block):
        plan, rows = visit(tmp_path / attempt, "ok")
        probes = rows["c"]["probes"]
        if attempt == "covered":
            probes["0-active"].update(hits=0, hitMask=0)
        elif attempt == "ignored":
            probes["0-active"].update(hits=0, hitMask=0, pointerEvents="none")
        elif attempt == "empty":
            probes["idle"]["paint"] = False
        elif attempt == "limit":
            probes["idle"]["paint"] = None
        elif attempt in ("canvas", "source"):
            side = "a" if attempt == "source" else "c"
            rows[side]["probes"]["idle"].update(paint=False, overlappingCanvas=True)
        elif attempt == "missing":
            del probes["0-end"]
        elif attempt == "off-target":
            for probe in probes.values():
                probe.update(top=50, height=5)
        monkeypatch.setattr(
            motion_loop.native_trace,
            "capture",
            lambda _: ({"status": "recorded", "warnings": [], "steps": [{}]}, rows),
        )
        state, scores = motion_loop._native_scores(plan, control)
        expected = "measured" if attempt in ("control", "ok") else "candidate-inactive"
        if attempt in ("missing", "limit"):
            expected = "incomplete"
        elif attempt in ("ignored", "canvas"):
            expected = "candidate-unresolved"
        elif attempt == "source":
            expected = "reference-unresolved"
        if attempt == "limit":
            assert control["lastRegions"][0]["paintLimit"] == {"phase": "idle", "side": "c"}
        assert state == expected
        assert bool(scores) == (state == "measured")


@pytest.mark.parametrize(
    "source,repeat,candidate,expected",
    [
        (31, 31, 1, "candidate-unresolved"),
        (7, 7, 25, "candidate-unresolved"),
        (7, 7, 7, "measured"),
        (7, 7, 31, "measured"),
        (31, 7, 7, "reference-varies"),
        (31, 31, None, "incomplete"),
        (31, 31, 32, "incomplete"),
        (31, 31, True, "incomplete"),
    ],
)
def test_probe_ownership_is_bound_to_control(
    tmp_path: Path,
    source: int,
    repeat: int,
    candidate: int | None,
    expected: str,
) -> None:
    from ui_clone.fast.native_region import inspect_steps

    control: Row = {}
    for name, masks in (("original", [source] * 3), ("trial", [repeat, repeat, candidate])):
        plan, rows = visit(tmp_path / name, "ok")
        for side, mask in zip("abc", masks, strict=True):
            probe = rows[side]["probes"]["0-active"]
            probe.update(hitMask=mask, hits=bin(mask or 1).count("1"))
        state, _, _ = inspect_steps(plan, rows, control)
        assert (state or "measured") == ("measured" if name == "original" else expected)
