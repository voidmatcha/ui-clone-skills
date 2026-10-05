"""Lossless intermediate PNG encoding must preserve selector timing pixels."""

import subprocess
from pathlib import Path

from PIL import Image, ImageChops

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/video-transition-compare.sh"


def _function(name: str, next_marker: str) -> str:
    source = SCRIPT.read_text(encoding="utf-8")
    return name + "() {" + source.split(name + "() {", 1)[1].split(next_marker, 1)[0]


def _frame(path: Path, stripe: int) -> None:
    image = Image.new("RGB", (40, 32), "#101010")
    for x in range(stripe):
        for y in range(32):
            image.putpixel((x, y), (200, 80, 20))
    image.save(path)


def _run(command: list[str]) -> None:
    subprocess.run(command, check=True, capture_output=True, text=True, timeout=20)


def _pixels(path: Path) -> bytes:
    with Image.open(path) as image:
        return image.convert("RGB").tobytes()


def test_selector_intermediate_compression_preserves_pixels_and_change_indices(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    for index, stripe in enumerate((0, 0, 8, 12), start=1):
        _frame(source / f"f-{index:06d}.png", stripe)

    raw = tmp_path / "raw"
    timing = tmp_path / "timing"
    functions = (
        'guard_materialization() { shift 3; [ "$#" -eq 0 ] || "$@"; }\n'
        + _function("build_target_roi_delta_frames", "\n_extract_frames()")
        + _function("build_target_roi_timing_delta_frames", "\nREF_VIDEO_SOURCE=")
    )
    _run(
        [
            "bash",
            "-c",
            functions
            + '\nbuild_target_roi_delta_frames "$1" "$2" 0 1\n'
            + 'build_target_roi_timing_delta_frames "$2" "$3" 5 0',
            "bash",
            str(source),
            str(raw),
            str(timing),
        ]
    )

    expected_raw = tmp_path / "expected-raw"
    expected_timing = tmp_path / "expected-timing"
    expected_raw.mkdir()
    expected_timing.mkdir()
    baseline = source / "f-000001.png"
    names = sorted(path.name for path in source.glob("f-*.png"))
    assert names == sorted(path.name for path in raw.glob("f-*.png"))
    assert names == sorted(path.name for path in timing.glob("f-*.png"))
    for name in names:
        _run(
            [
                "magick",
                str(baseline),
                str(source / name),
                "-compose",
                "difference",
                "-composite",
                str(expected_raw / name),
            ]
        )
        _run(
            [
                "magick",
                str(expected_raw / name),
                "(",
                "+clone",
                "-alpha",
                "off",
                "-separate",
                "-evaluate-sequence",
                "max",
                "-threshold",
                "5",
                ")",
                "-alpha",
                "off",
                "-compose",
                "Multiply",
                "-composite",
                str(expected_timing / name),
            ]
        )
        assert _pixels(raw / name) == _pixels(expected_raw / name)
        assert _pixels(timing / name) == _pixels(expected_timing / name)

    # The first-change signal is unchanged; output bytes/PNG compression are
    # deliberately not asserted because only decoded material pixels matter.
    def first_change(directory: Path) -> int:
        paths = sorted(directory.glob("f-*.png"))
        with Image.open(paths[0]) as base:
            baseline_image = base.convert("RGB")
        for index, path in enumerate(paths[1:], start=1):
            with Image.open(path) as image:
                if ImageChops.difference(baseline_image, image.convert("RGB")).getbbox():
                    return index
        return -1

    assert first_change(timing) == first_change(expected_timing) == 2
