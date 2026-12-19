"""Timing measures the actual target even when padded crops hit viewport edges."""

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/verify/video-transition-compare.sh"


def _helper() -> str:
    source = SCRIPT.read_text()
    return (
        'guard_materialization() { shift 3; [ "$#" -eq 0 ] || "$@"; }\n'
        + "build_target_roi_timing_delta_frames() {"
        + source.split("build_target_roi_timing_delta_frames() {", 1)[1].split(
            "\nREF_VIDEO_SOURCE=", 1
        )[0]
    )


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ({"x": 1312, "y": 876, "width": 124, "height": 20}, (20, 20, 144, 40)),
        ({"x": 1292, "y": 856, "width": 124, "height": 20}, (0, 0, 124, 20)),
        ({"x": 1288, "y": 852, "width": 20, "height": 20}, (0, 0, 16, 16)),
        ({"x": 1430, "y": 892, "width": 20, "height": 20}, (138, 36, 148, 44)),
        ({"x": 1312.4, "y": 876.2, "width": 123.2, "height": 19.1},
         (20, 20, 144, 40)),
    ],
)
@pytest.mark.parametrize("side", ["ref", "impl", "refcal"])
def test_timing_crop_preserves_target_pixels(
    tmp_path: Path, target: dict[str, float], expected: tuple[int, int, int, int], side: str
) -> None:
    source, output = tmp_path / "source", tmp_path / "timing"
    source.mkdir()
    image = Image.new("RGB", (148, 44))
    for y in range(44):
        for x in range(148):
            image.putpixel((x, y), (x + 20, y + 20, 200))
    image.save(source / "f-000001.png")
    crop = {"x": 1292, "y": 856, "width": 148, "height": 44}
    other = {"x": 1293, "y": 857, "width": 2, "height": 2}
    region = "ref" if side == "refcal" else side
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({
        "ref": {"crop": crop, "target": target if side == "ref" else other},
        "impl": {"crop": crop, "target": target if side == "impl" else other},
    }))
    raw = tmp_path / "refcal.json"
    raw.write_text(json.dumps({"data": {"result": json.dumps({
        "found": True, "rect": target,
    })}}))
    subprocess.run(
        ["bash", "-eu", "-c", _helper()
         + '\nROI_HELPER="$6"\n'
         + 'build_target_roi_timing_delta_frames "$1" "$2" 0 12 "$3" "$4" "$5"',
         "bash", str(source), str(output), str(plan), region,
         str(raw) if side == "refcal" else "",
         str(ROOT / "scripts/verify/lib/video_compare_roi.py")],
        check=True, capture_output=True, text=True, timeout=20,
    )
    with Image.open(output / "f-000001.png") as actual:
        wanted = image.crop(expected)
        assert actual.size == wanted.size
        assert actual.convert("RGB").tobytes() == wanted.tobytes()


def test_missing_target_intersection_fails_closed(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (20, 20), "white").save(source / "f-000001.png")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"ref": {
        "crop": {"x": 0, "y": 0, "width": 20, "height": 20},
        "target": {"x": 30, "y": 0, "width": 20, "height": 20},
    }}))
    result = subprocess.run(
        ["bash", "-eu", "-c", _helper()
         + '\nbuild_target_roi_timing_delta_frames "$1" "$2" 0 12 "$3" ref',
         "bash", str(source), str(tmp_path / "out"), str(plan)],
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode != 0
    assert "target does not intersect" in result.stderr
