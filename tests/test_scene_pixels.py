"""Offline fixture checks for fixed-time wheel pixel comparisons."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import scene_pixels as MODULE


def fixture(root: Path, *, moving: bool = False) -> None:
    for arm in MODULE.ARMS:
        folder = root / arm
        stream = folder / "stream"
        (stream / "frames").mkdir(parents=True)
        visit = {
            "schemaVersion": 1,
            "kind": "wheel-scene",
            "acceptanceEligible": False,
            "wholeCloneCertified": False,
            "browserVersion": "1",
            "playwrightVersion": "2",
            "driverSha256": "a" * 64,
            "observerSha256": "b" * 64,
            "plan": {
                "selector": "canvas",
                "group": "draw",
                "stream": "png",
                "startPx": 100,
                "delta": 250,
                "durationMs": 2400,
                "viewport": {"width": 8, "height": 8, "deviceScaleFactor": 1},
            },
            "beforeClock": {"before": 0, "after": 0, "wall": 1000000, "origin": 1000000},
            "afterClock": {"before": 10000, "after": 10000, "wall": 1010000, "origin": 1000000},
            "issues": [],
            "legs": [
                {
                    "label": "forward" if anchor == 1000 else "return",
                    "issues": [],
                    "hidden": False,
                    "origin": 1000000,
                    "startMs": anchor - 100,
                    "endMs": anchor + 2500,
                    "startY": 100 if anchor == 1000 else 350,
                    "endY": 350 if anchor == 1000 else 100,
                    "events": [
                        {
                            "trusted": True,
                            "deltaMode": 0,
                            "deltaX": 0,
                            "deltaY": 250 if anchor == 1000 else -250,
                            "atMs": anchor,
                            "observedMs": anchor,
                        }
                    ],
                }
                for anchor in (1000, 5000)
            ],
        }
        (folder / "visit.json").write_text(json.dumps(visit))
        rows: list[dict[str, Any]] = []
        for anchor in (1000, 5000):
            for target in range(0, 2401, 100):
                index = len(rows) + 1
                name = f"frames/f-{index:06}.png"
                color = "green" if moving and target == 100 else "red"
                Image.new("RGB", (8, 8), "blue" if arm == "baseline" else color).save(stream / name)
                raw = (stream / name).read_bytes()
                rows.append(
                    {
                        "index": index,
                        "file": name,
                        "width": 8,
                        "height": 8,
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "metadata": {"timestamp": (1000000 + anchor + target) / 1000},
                    }
                )
        (stream / "frames.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
        (stream / "receipt.json").write_text(
            json.dumps(
                {
                    "kind": "cdp-png-diagnostic",
                    "validForCanonicalComparison": False,
                    "initialState": {"visibility": "visible"},
                    "finalState": {"visibility": "visible"},
                    "status": "captured",
                    "stopReason": "stop-file",
                    "receivedFrames": 50,
                    "retainedFrames": 50,
                    "acknowledgedFrames": 50,
                }
            )
        )


def test_fixed_four_way_and_different_baseline(tmp_path: Path) -> None:
    fixture(tmp_path / "film")
    out = tmp_path / "out"
    out.mkdir()
    result = MODULE.compare(tmp_path / "film", out)
    assert result["summary"]["allFourSharedCount"] == 50
    assert result["summary"]["allFourSharedMean"]["reference:implementation"]["meanSSIM"] == 1
    assert result["summary"]["allFourSharedMean"]["reference:baseline"]["meanSSIM"] < 1
    for arm in MODULE.ARMS:
        assert len({s["selections"][arm]["index"] for s in result["slots"]}) == 50
    assert len(list((out / "selected").glob("*.png"))) == 200


def test_stationary_pixels_do_not_hide_behind_high_similarity(tmp_path: Path) -> None:
    fixture(tmp_path / "film", moving=True)
    result = MODULE.compare(tmp_path / "film", tmp_path / "out")
    static = result["summary"]["staticWhileReferencesChanged"]
    assert static["implementation"] == []
    assert static["baseline"] == [
        dict(leg=leg, fromMs=t, toMs=t + 100) for leg in ("forward", "return") for t in (0, 100)
    ]
    assert all(
        result["slots"][idx]["selections"]["baseline"]["sameRgbAsPrevious"] is None
        for idx in (0, 25)
    )


def test_missing_corruption_and_timing_stay_explicit(tmp_path: Path) -> None:
    film = tmp_path / "film"
    fixture(film)
    (film / "baseline/stream/frames/f-000001.png").write_bytes(b"corrupt")
    visit = json.loads((film / "implementation/visit.json").read_text())
    visit["legs"][0]["events"][0]["observedMs"] += 26
    (film / "implementation/visit.json").write_text(json.dumps(visit))
    out = tmp_path / "out"
    out.mkdir()
    result = MODULE.compare(film, out, clock="conservative")
    assert result["summary"]["allFourSharedCount"] == 0
    assert result["sources"]["baseline"]["issues"]
    assert result["slots"][0]["selections"]["implementation"]["status"] == "missing"
    assert result["summary"]["pairCoverage"]["reference:implementation"]["count"] == 25
    assert not result["acceptanceEligible"]


def test_event_and_delivery_clocks_remain_separate(tmp_path: Path) -> None:
    film = tmp_path / "film"
    fixture(film)
    for arm in MODULE.ARMS:
        path = film / arm / "visit.json"
        visit = json.loads(path.read_text())
        for leg in visit["legs"]:
            leg["events"][0]["observedMs"] += 45
        path.write_text(json.dumps(visit))
    event = MODULE.compare(film, tmp_path / "event", clock="event")
    conservative = MODULE.compare(film, tmp_path / "conservative", clock="conservative")
    delivered = MODULE.compare(film, tmp_path / "delivered", clock="delivered")
    assert event["summary"]["allFourSharedCount"] == 50
    assert conservative["summary"]["allFourSharedCount"] == 0
    assert delivered["summary"]["allFourSharedCount"] == 0
    assert event["slots"][0]["selections"]["reference"]["eventDeliveryMs"] == 45
    assert event["primary"] and not delivered["primary"]


@pytest.mark.parametrize(
    "kind",
    [
        "plan",
        "leg",
        "trust",
        "direction",
        "path",
        "dimensions",
        "timestamp",
        "identity",
        "schema",
        "duplicate",
    ],
)
def test_invalid_metadata_is_excluded(tmp_path: Path, kind: str) -> None:
    film = tmp_path / "film"
    fixture(film)
    visit_path = film / "baseline/visit.json"
    visit = json.loads(visit_path.read_text())
    if kind == "plan":
        visit["plan"]["group"] = "different"
    elif kind == "identity":
        visit["driverSha256"] = "c" * 64
    elif kind == "schema":
        visit["kind"] = "wrong"
    elif kind == "leg":
        visit["legs"][0]["issues"] = ["invalid"]
    elif kind == "trust":
        visit["legs"][0]["events"][0]["trusted"] = False
    elif kind == "direction":
        visit["legs"][0]["events"][0]["deltaY"] = -250
    visit_path.write_text(json.dumps(visit))
    if kind in ("path", "dimensions", "timestamp", "duplicate"):
        path = film / "baseline/stream/frames.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        if kind == "path":
            rows[0]["file"] = "../../escape.png"
        elif kind == "dimensions":
            rows[0]["width"] = 9
        elif kind == "duplicate":
            rows[1]["metadata"]["timestamp"] = rows[0]["metadata"]["timestamp"]
        else:
            rows[0]["metadata"]["timestamp"] = True
        path.write_text("\n".join(json.dumps(row) for row in rows))
    result = MODULE.compare(film, tmp_path / "out")
    assert result["sources"]["baseline"]["issues"]
    assert result["summary"]["allFourSharedCount"] == 0
    assert result["summary"]["pairCoverage"]["reference:baseline"]["count"] == 0


def test_cli_requires_fresh_output(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        MODULE.main([str(tmp_path), "--out", str(tmp_path)])


def _manifest(folder: Path, *, offset: int = 0) -> tuple[Path, list[dict[str, Any]]]:
    path = folder / "stream/frames.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for i, row in enumerate(rows):
        leg, index = divmod(i, 25)
        start = 5000 if leg else 1000
        elapsed = -20 if index == 0 else 20 + (index - 1) * 100
        stamp = (start + elapsed + offset) / 1000
        row["metadata"] = dict(
            timestamp=1000 + stamp,
            monotonicTimestamp=stamp,
            scrollOffsetY=(350 if leg else 100) + index * (-10 if leg else 10),
        )
    return path, rows


def _write_manifest(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(row) for row in rows))


def test_first_swap_is_a_separate_observation(tmp_path: Path) -> None:
    film = tmp_path / "film"
    fixture(film)
    for arm in MODULE.ARMS:
        _write_manifest(*_manifest(film / arm))
    anchored = MODULE.compare(film, tmp_path / "observed", "first-scroll")
    first = anchored["slots"][0]["selections"]["reference"]
    assert first["index"] == 2 and first["eventOffsetMs"] == pytest.approx(20)
    assert first["observedOffsetMs"] == pytest.approx(0)
    assert first["scrollY"] == 110
    assert not anchored["primary"]
    assert anchored["sources"]["reference"]["epochMinusMonotonicSpreadMs"] == pytest.approx(0)
    assert anchored["sources"]["reference"]["legs"][0]["firstScroll"][
        "intervalMs"
    ] == pytest.approx([-20, 20])
    assert anchored["slots"][25]["selections"]["implementation"]["scrollY"] == 340
    assert anchored["summary"]["first600ms"]["return"]["within8ms"] == 7
    assert anchored["summary"]["within8msCount"] == 48


@pytest.mark.parametrize("error", ["gap", "drift", "wrong-way", "missing", "no-motion", "late"])
def test_swap_gaps_do_not_shift_the_primary_clock(tmp_path: Path, error: str) -> None:
    film = tmp_path / "film"
    fixture(film)
    for arm in MODULE.ARMS:
        path, rows = _manifest(film / arm)
        if arm == "implementation":
            if error == "gap":
                rows[0]["metadata"]["timestamp"] -= 0.04
                rows[0]["metadata"]["monotonicTimestamp"] -= 0.04
            elif error == "drift":
                rows[0]["metadata"]["scrollOffsetY"] = 90
            elif error == "wrong-way":
                rows[1]["metadata"]["scrollOffsetY"] = 95
            elif error == "missing":
                del rows[0]["metadata"]["scrollOffsetY"]
            elif error == "no-motion":
                for row in rows[:25]:
                    row["metadata"]["scrollOffsetY"] = 100
            elif error == "late":
                rows[0]["metadata"]["timestamp"] += 0.03
                rows[0]["metadata"]["monotonicTimestamp"] += 0.03
        _write_manifest(path, rows)
    result = MODULE.compare(film, tmp_path / "swap", "first-scroll")
    assert result["summary"]["first600ms"]["forward"]["shared"] == 0
    assert result["summary"]["first600ms"]["return"]["shared"] == 7
    assert result["sources"]["implementation"]["legs"][0]["firstScroll"]["reason"]
    raw = MODULE.compare(film, tmp_path / "raw")
    assert raw["primary"] and raw["summary"]["first600ms"]["forward"]["shared"] > 0


@pytest.mark.parametrize(
    "error", ["jump", "backwards", "partial", "viewport", "device", "dispatch", "overlap"]
)
def test_unreliable_clocks_or_viewport_invalidate_visit(tmp_path: Path, error: str) -> None:
    film = tmp_path / "film"
    fixture(film)
    for arm in MODULE.ARMS:
        path, rows = _manifest(film / arm)
        visit = film / arm / "visit.json"
        info = json.loads(visit.read_text())
        if error == "viewport":
            info["plan"]["viewport"]["height"] = 9
        elif error == "device":
            rows[10]["metadata"]["deviceWidth"] = 9
        elif error == "jump":
            rows[3]["metadata"]["timestamp"] += 0.005
        elif error == "backwards":
            rows[3]["metadata"]["monotonicTimestamp"] -= 0.2
        elif error == "partial":
            del rows[-1]["metadata"]["monotonicTimestamp"]
        elif error == "dispatch":
            info["plan"]["dispatch"] = "raf"
        elif error == "overlap":
            info["legs"][1]["startMs"] = 3000
        visit.write_text(json.dumps(info))
        _write_manifest(path, rows)
    raw = MODULE.compare(film, tmp_path / "raw")
    assert all(raw["sources"][arm]["issues"] for arm in MODULE.ARMS)
    assert raw["summary"]["allFourSharedCount"] == 0


def test_pairwise_skew_is_stricter_than_grid_tolerance(tmp_path: Path) -> None:
    film = tmp_path / "film"
    fixture(film)
    for arm, drift in zip(MODULE.ARMS, (0, 5, -5, 0)):
        path = film / arm / "stream/frames.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row in rows:
            row["metadata"]["timestamp"] += drift / 1000
        _write_manifest(path, rows)
    raw = MODULE.compare(film, tmp_path / "raw")
    assert raw["summary"]["allFourSharedCount"] == 50
    assert raw["summary"]["within8msCount"] == 0
    assert raw["summary"]["within8msMeans"]["reference:implementation"]["meanSSIM"] is None
    assert raw["slots"][0]["maxSkewBoundMs"] == pytest.approx(12)
    assert raw["sources"]["repeat"]["epochMinusMonotonicSpreadMs"] is None
