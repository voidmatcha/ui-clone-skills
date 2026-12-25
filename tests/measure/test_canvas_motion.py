"""ui_clone.canvas_motion — reference-vs-impl motion-character parity for
large WebGL/2D canvas regions (webgl-reference batch).

Closes the gap left by section_palette: that module only compares single
still-frame crops, so it can never tell "the reference is animating and the
impl is a frozen substitute" apart from "both are static but recolored"
(the FEConf incident it was built for). This module derives a compact
motion-character summary (per-frame dominant palette, mean frame-to-frame
grayscale delta, an animates boolean) from a short synthetic frame sequence
and verifies:

  - animated blue ref vs static pink impl -> FAIL (wrong palette AND wrong
    motion character — either alone would fail it)
  - animated blue impl vs animated blue ref -> PASS
  - static ref + static impl (same palette) -> PASS
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from ui_clone.canvas_motion import (
    frame_delta,
    motion_summary_from_paths,
    motion_verdict,
    palette_from_json,
    palette_to_json,
    region_fraction,
    region_matches,
)
from ui_clone.section_palette import PaletteColor, srgb_to_lab

FRAME_SIZE = (64, 64)


def _write_frame(path: Path, rgb: tuple[int, int, int]) -> None:
    Image.new("RGB", FRAME_SIZE, rgb).save(path)


def _animated_blue_frames(tmp_path: Path, name: str, n: int = 5) -> list[str]:
    """A blue hue that cycles brightness frame to frame — stands in for
    "animated blue light streaks" without needing real WebGL capture."""
    paths = []
    for i in range(n):
        # Alternate a noticeably different blue shade each frame.
        blue = (20, 60 + (i % 2) * 120, 220 - (i % 2) * 60)
        p = tmp_path / f"{name}-{i}.png"
        _write_frame(p, blue)
        paths.append(str(p))
    return paths


def _static_pink_frames(tmp_path: Path, name: str, n: int = 5) -> list[str]:
    paths = []
    for i in range(n):
        p = tmp_path / f"{name}-{i}.png"
        _write_frame(p, (230, 80, 150))
        paths.append(str(p))
    return paths


def _static_blue_frames(tmp_path: Path, name: str, n: int = 5) -> list[str]:
    paths = []
    for i in range(n):
        p = tmp_path / f"{name}-{i}.png"
        _write_frame(p, (30, 80, 220))
        paths.append(str(p))
    return paths


# ── frame_delta / motion_summary_from_paths ─────────────────────────────


def test_frame_delta_identical_frames_is_zero(tmp_path: Path) -> None:
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    _write_frame(a, (30, 80, 220))
    _write_frame(b, (30, 80, 220))
    assert frame_delta(a, b) == 0.0


def test_frame_delta_different_frames_is_large(tmp_path: Path) -> None:
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    _write_frame(a, (0, 0, 0))
    _write_frame(b, (255, 255, 255))
    assert frame_delta(a, b) > 100


def test_motion_summary_static_sequence_does_not_animate(tmp_path: Path) -> None:
    frames = _static_blue_frames(tmp_path, "static")
    summary = motion_summary_from_paths(frames)
    assert summary["frameCount"] == 5
    assert summary["animates"] is False
    assert summary["meanFrameDelta"] < 1.5


def test_motion_summary_animated_sequence_animates(tmp_path: Path) -> None:
    frames = _animated_blue_frames(tmp_path, "animated")
    summary = motion_summary_from_paths(frames)
    assert summary["animates"] is True
    assert summary["meanFrameDelta"] > 1.5


def test_palette_json_roundtrip_preserves_distance(tmp_path: Path) -> None:
    from ui_clone.section_palette import dominant_colors_from_path

    p = tmp_path / "f.png"
    _write_frame(p, (30, 80, 220))
    palette = dominant_colors_from_path(p)
    restored = palette_from_json(palette_to_json(palette))
    assert len(restored) == len(palette)
    for orig, back in zip(palette, restored):
        assert orig.rgb == back.rgb
        assert abs(orig.weight - back.weight) < 1e-9


# ── region_matches ───────────────────────────────────────────────────────


def test_region_matches_within_tolerance() -> None:
    ref = {"xFrac": 0.0, "yFrac": 0.0, "wFrac": 1.0, "hFrac": 0.5}
    impl = {"xFrac": 0.02, "yFrac": 0.0, "wFrac": 0.97, "hFrac": 0.48}
    ok, _ = region_matches(ref, impl)
    assert ok is True


def test_region_matches_fails_when_impl_missing() -> None:
    ref = {"xFrac": 0.0, "yFrac": 0.0, "wFrac": 1.0, "hFrac": 0.5}
    ok, reason = region_matches(ref, None)
    assert ok is False
    assert "missing" in reason


def test_region_matches_fails_on_placement_drift() -> None:
    ref = {"xFrac": 0.0, "yFrac": 0.0, "wFrac": 1.0, "hFrac": 0.5}
    impl = {"xFrac": 0.0, "yFrac": 0.4, "wFrac": 1.0, "hFrac": 0.5}
    ok, reason = region_matches(ref, impl)
    assert ok is False
    assert "mismatch" in reason


def test_region_fraction_converts_pixel_rect_to_viewport_fraction() -> None:
    rect = {"x": 0.0, "y": 90.0, "width": 1440.0, "height": 450.0}
    frac = region_fraction(rect, viewport_w=1440, viewport_h=900)
    assert frac["xFrac"] == 0.0
    assert abs(frac["yFrac"] - 0.1) < 1e-9
    assert frac["wFrac"] == 1.0
    assert abs(frac["hFrac"] - 0.5) < 1e-9


# ── motion_verdict — the three scenarios from the task ──────────────────


def test_animated_blue_ref_vs_static_pink_impl_fails(tmp_path: Path) -> None:
    ref_summary = motion_summary_from_paths(_animated_blue_frames(tmp_path, "ref"))
    impl_summary = motion_summary_from_paths(_static_pink_frames(tmp_path, "impl"))
    status, reason = motion_verdict(ref_summary, impl_summary)
    assert status == "fail"
    # Either the animates-parity check or the palette check must catch it —
    # this substitute is wrong on both axes.
    assert "mismatch" in reason


def test_animated_blue_impl_matches_animated_blue_ref_passes(tmp_path: Path) -> None:
    ref_summary = motion_summary_from_paths(_animated_blue_frames(tmp_path, "ref"))
    impl_summary = motion_summary_from_paths(_animated_blue_frames(tmp_path, "impl"))
    status, _reason = motion_verdict(ref_summary, impl_summary)
    assert status == "pass"


def test_static_ref_and_static_impl_same_palette_passes(tmp_path: Path) -> None:
    ref_summary = motion_summary_from_paths(_static_blue_frames(tmp_path, "ref"))
    impl_summary = motion_summary_from_paths(_static_blue_frames(tmp_path, "impl"))
    status, _reason = motion_verdict(ref_summary, impl_summary)
    assert status == "pass"


def test_static_ref_but_impl_animates_fails(tmp_path: Path) -> None:
    """The 'or vice versa' half of the task's static/animate mismatch case."""
    ref_summary = motion_summary_from_paths(_static_blue_frames(tmp_path, "ref"))
    impl_summary = motion_summary_from_paths(_animated_blue_frames(tmp_path, "impl"))
    status, reason = motion_verdict(ref_summary, impl_summary)
    assert status == "fail"
    assert "motion-character mismatch" in reason


def test_motion_verdict_region_mismatch_wins_over_palette(tmp_path: Path) -> None:
    ref_summary = motion_summary_from_paths(_static_blue_frames(tmp_path, "ref"))
    impl_summary = motion_summary_from_paths(_static_blue_frames(tmp_path, "impl"))
    ref_region = {"xFrac": 0.0, "yFrac": 0.0, "wFrac": 1.0, "hFrac": 0.5}
    status, reason = motion_verdict(
        ref_summary, impl_summary, ref_region=ref_region, impl_region=None
    )
    assert status == "fail"
    assert "region" in reason


def _static_summary(rgb: tuple[int, int, int]) -> dict[str, object]:
    return {
        "animates": False,
        "meanFrameDelta": 0.0,
        "palettes": [palette_to_json([PaletteColor(rgb=rgb, lab=srgb_to_lab(rgb), weight=1.0)])],
    }


def test_motion_verdict_uses_same_cluster_aware_palette_rule_as_section_palette() -> None:
    # canvas_motion.motion_verdict must reuse section_palette.palette_verdict
    # unmodified, so a reference that legitimately alternates between two
    # very different static palettes (blue/orange, mirroring the FEConf
    # canvas case) still rejects an unrelated wrong-palette impl (pink)
    # instead of a global ref-vs-ref spread waving it through. Ref/impl
    # summaries are built directly (not via motion_summary_from_paths) so
    # this test isolates the palette rule from the animates-parity check.
    blue = (0x2F, 0x91, 0xFF)
    orange = (0xFE, 0x89, 0x1A)
    pink = (0xFF, 0x53, 0x6D)

    ref_summary: dict[str, object] = {
        "animates": False,
        "meanFrameDelta": 0.0,
        "palettes": [
            palette_to_json([PaletteColor(rgb=blue, lab=srgb_to_lab(blue), weight=1.0)]),
            palette_to_json([PaletteColor(rgb=orange, lab=srgb_to_lab(orange), weight=1.0)]),
        ],
    }

    status, reason = motion_verdict(ref_summary, _static_summary(blue))
    assert status == "pass", reason

    status, reason = motion_verdict(ref_summary, _static_summary(orange))
    assert status == "pass", reason

    status, reason = motion_verdict(ref_summary, _static_summary(pink))
    assert status == "fail", reason
    assert "palette mismatch" in reason


def test_motion_verdict_no_impl_frames_fails() -> None:
    ref_summary = {"animates": False, "palettes": [palette_to_json([
        PaletteColor(rgb=(30, 80, 220), lab=srgb_to_lab((30, 80, 220)), weight=1.0)
    ])]}
    impl_summary = {"animates": False, "palettes": []}
    status, reason = motion_verdict(ref_summary, impl_summary)
    assert status == "fail"
    assert "no impl canvas frames" in reason


def _thin_line_frames(tmp_path: Path, name: str, positions: list[int]) -> list[str]:
    paths = []
    for i, x in enumerate(positions):
        image = Image.new("RGB", (400, 300), (255, 250, 245))
        ImageDraw.Draw(image).line([(x, 0), (x, 299)], fill=(150, 140, 140), width=1)
        path = tmp_path / f"{name}-{i}.png"
        image.save(path)
        paths.append(str(path))
    return paths


def test_a_frozen_canvas_does_not_pass_for_one_with_small_motion(tmp_path: Path) -> None:
    ref = motion_summary_from_paths(_thin_line_frames(tmp_path, "ref", [50, 90, 130, 170]))
    frozen = motion_summary_from_paths(_thin_line_frames(tmp_path, "frozen", [50] * 4))
    moving = motion_summary_from_paths(_thin_line_frames(tmp_path, "moving", [60, 100, 140, 180]))
    # The motion is real but too small for the mean over a thumbnail.
    assert ref["animates"] is False and ref["changes"] is True
    status, reason = motion_verdict(ref, frozen)
    assert status == "incomplete" and "frozen" in reason
    assert motion_verdict(ref, moving)[0] == "pass"
    assert motion_verdict(frozen, frozen)[0] == "pass"
