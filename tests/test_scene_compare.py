"""Bounded scene comparisons preserve order, missing evidence and reference drift."""

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.scene_compare import compare_scenes

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, -8, 1]
TURN = [0, 2, 0, 0, -3, 0, 0, 0, 0, 0, 4, 0, 2, 0, -8, 1]


def trace(*models: list[int]) -> dict[str, Any]:
    viewport = [0, 0, 640, 400]
    phase = dict(
        context=dict(kind="webgl2", viewport=viewport, attributes={"alpha": True}),
        canvas=dict(width=640, height=400, rect=dict(x=0, y=0, width=640, height=400)),
        issues=[],
        observerIssues=[],
        label="forward-0",
        requestedScroll=100,
        scrollStart=100,
        scrollEnd=100,
        sampledFrames=[1],
        drawCount=len(models),
        drawSamples=[
            dict(
                frame=1,
                viewport=viewport,
                matrices=[0, i + 1],
                geometry=dict(method="drawElements", args=[4, 36, 5123, 0]),
            )
            for i in range(len(models))
        ],
        matrices=[
            dict(
                name="projectionMatrix",
                dimension=4,
                transpose=False,
                values=[1, 0, 0, 0, 0, 2, 0, 0, 0, 0, -1.002, -1, 0, 0, -0.2, 0],
            ),
            *(dict(name="modelViewMatrix", dimension=4, transpose=False, values=m) for m in models),
        ],
    )
    return dict(
        schemaVersion=1,
        status="OBSERVATION_ONLY",
        acceptanceEligible=False,
        phases=[phase],
        observerSha256="c" * 64,
        playwrightVersion="test",
        viewport=dict(width=640, height=400, deviceScaleFactor=1),
        timing=dict(initialWaitMs=6000, settleMs=1500, sampleMs=450),
        selector="canvas",
        errors=[],
    )


def save(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(json.dumps(data))
    return path


def test_same_projection_can_hide_different_orientation(tmp_path: Path) -> None:
    result = compare_scenes(
        save(tmp_path / "original", trace(IDENTITY, IDENTITY)),
        save(tmp_path / "candidate", trace(TURN, IDENTITY, TURN)),
        save(tmp_path / "repeat", trace(IDENTITY, IDENTITY)),
    )
    assert result["measured"] == result["requested"] == 1
    assert not result["wholeCloneCertified"] and not result["acceptanceEligible"]
    pairs = result["phases"][0]["comparisons"]
    assert pairs["reference:repeat"]["frames"][0]["exactModelViewDraws"] == 2
    pair = pairs["reference:implementation"]
    assert pair["fovDeltaDegrees"] == pair["maxProjectionDelta"] == 0
    frame = pair["frames"][0]
    assert frame["exactModelViewDraws"] == 1
    angle = frame["orientationDeltas"]["drawElements:4:36"]
    assert angle["degrees"] == pytest.approx(90)
    assert angle["rightSupport"] == 2 and angle["rightTotal"] == 3


@pytest.mark.parametrize(
    "models",
    [
        [IDENTITY, TURN],
        [[-1, *IDENTITY[1:]]],
        [[1, 1, *IDENTITY[2:]]],
        [[0, *IDENTITY[1:]], IDENTITY],
    ],
)
def test_no_guess_on_ties_shear_or_reflection(tmp_path: Path, models: list[list[int]]) -> None:
    result = compare_scenes(
        save(tmp_path / "a", trace(IDENTITY)), save(tmp_path / "b", trace(*models))
    )
    pair = result["phases"][0]["comparisons"]["reference:implementation"]
    assert pair["frames"][0]["orientationDeltas"]["drawElements:4:36"]["degrees"] is None


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "selector",
        "timing",
        "settle",
        "invalid-timing",
        "observerSha256",
        "dpr",
        "drift",
        "viewport",
        "limit",
        "matrix",
        "backing",
        "frame",
        "errors",
        "order",
    ],
)
def test_invalid_pairs_remain_missing(tmp_path: Path, change: str) -> None:
    ref, impl = trace(IDENTITY), trace(IDENTITY)
    p = impl["phases"][0]
    if change == "missing":
        ref["phases"].append(ref["phases"][0])
    elif change in ("selector", "observerSha256", "timing"):
        del impl[change]
    elif change == "settle":
        impl["timing"]["settleMs"] = 500
    elif change == "invalid-timing":
        impl["timing"]["sampleMs"] = ref["timing"]["sampleMs"] = 0
    elif change == "dpr":
        impl["viewport"]["deviceScaleFactor"] = 2
    elif change == "drift":
        p["scrollStart"] = 60
    elif change == "viewport":
        p["context"]["viewport"] = None
    elif change == "limit":
        p["observerIssues"] = ["Buffer inventory limit"]
    elif change == "matrix":
        p["matrices"][1]["values"] = []
    elif change == "backing":
        p["canvas"]["width"] = 1000
    elif change == "frame":
        p["sampledFrames"].append(2)
    elif change == "errors":
        impl["errors"].append("Browser error")
    else:
        p["label"] = "return-0"
    result = compare_scenes(save(tmp_path / "a", ref), save(tmp_path / "b", impl))
    assert result["measured"] == result["requested"] - 1
    pair = result["phases"][-1]["comparisons"]["reference:implementation"]
    assert pair["issues"] and not pair["frames"]


def test_invalid_matrix_index_is_not_negative_indexing(tmp_path: Path) -> None:
    impl = trace(IDENTITY)
    impl["phases"][0]["drawSamples"][0]["matrices"] = [0, -1]
    with pytest.raises(ValueError, match="matrix reference"):
        compare_scenes(save(tmp_path / "a", trace(IDENTITY)), save(tmp_path / "b", impl))
