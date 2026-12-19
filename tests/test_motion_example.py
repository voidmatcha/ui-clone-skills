"""Keep the README chart bound to the recorded motion demo samples."""

from __future__ import annotations

import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
SVG = "{http://www.w3.org/2000/svg}"


def test_chart_contains_the_demo_samples_at_their_measured_coordinates() -> None:
    document = (ROOT / "docs/motion-demo.html").read_text()
    match = re.search(r'<script type="application/json" id="motion-data">(.*?)</script>', document)
    assert match is not None
    rows = json.loads(match.group(1))["rows"]
    chart = ET.parse(ROOT / "docs/motion-example.svg").getroot()
    metadata = chart.find(SVG + "metadata")
    assert metadata is not None and metadata.text
    data = json.loads(metadata.text)
    assert data["source"] == "motion-demo.html#motion-data"
    assert data["property"] == "properties.transform.translateY"
    plot = data["plot"]
    for arm in ("reference", "candidate"):
        coordinate = "coordinate" if arm == "reference" else "candidateCoordinate"
        samples = [[r[coordinate], r[arm][data["property"]]] for r in rows]
        assert data["samples"][arm] == samples
        assert len(samples) == 21
        assert samples[0] == [0, 0] and samples[-1] == [500, 80]
        track = chart.find(f".//{SVG}polyline[@id='{arm}-track']")
        assert track is not None
        points = [tuple(map(float, point.split(","))) for point in track.attrib["points"].split()]
        assert len(points) == len(samples)
        for point, (time, displacement) in zip(points, samples, strict=True):
            expected = (
                plot["left"] + time / plot["maxMs"] * (plot["right"] - plot["left"]),
                plot["bottom"] - displacement / plot["maxPx"] * (plot["bottom"] - plot["top"]),
            )
            assert point == pytest.approx(expected, abs=0.0001)
        markers = chart.findall(f".//{SVG}circle[@data-arm='{arm}']")
        assert len(markers) == 21
        for index, (marker, point) in enumerate(zip(markers, points, strict=True)):
            assert int(marker.attrib["data-index"]) == index
            assert (float(marker.attrib["cx"]), float(marker.attrib["cy"])) == point
        midpoint = chart.find(f".//{SVG}circle[@id='{arm}-midpoint']")
        assert midpoint is not None
        assert (float(midpoint.attrib["cx"]), float(midpoint.attrib["cy"])) == points[10]
        assert bool(track.get("stroke-dasharray")) == (arm == "candidate")
    assert round(data["samples"]["reference"][10][1], 2) == 25.23
    assert data["samples"]["candidate"][10] == [250, 40]


def test_chart_is_accessible_and_has_no_external_or_executable_content() -> None:
    chart = ET.parse(ROOT / "docs/motion-example.svg").getroot()
    assert chart.get("viewBox") == "0 0 880 300"
    assert chart.get("role") == "img"
    for identity in chart.attrib["aria-labelledby"].split():
        node = chart.find(f"{SVG}*[@id='{identity}']")
        assert node is not None and node.text
    text = " ".join(chart.itertext())
    assert all(value in text for value in ("25.23 px", "40 px", "80 px at 500 ms"))
    assert "Lines connect recorded samples" in text
    assert "does not certify whole-site fidelity" in text
    forbidden = {"script", "foreignObject", "image", "a", "animate", "animateTransform", "set"}
    for node in chart.iter():
        assert node.tag.removeprefix(SVG) not in forbidden
        for attribute, value in node.attrib.items():
            assert not attribute.lower().startswith("on")
            assert "href" not in attribute.lower()
            assert "url(" not in value.lower()
