"""Palette-parity check for ref-dynamic / canvas-WebGL sections — the FEConf
regression (ui_clone.section_palette). batch: hero-palette-guard.

Incident: a live clone of a WebGL hero (animated BLUE light streaks,
https://2026.feconf.kr/) was reimplemented as a static 2D-canvas gradient in
unrelated PINK/RED brand colors. The existing ref-dynamic structural/AE gate
(ui_clone.section_dynamic) is deliberately palette-blind, so the wrong-color
substitute passed. These tests prove the palette check: (1) catches that
exact wrong-palette substitution, (2) does not fire on the reference's own
legitimate palette drift (including a reference that alternates between two
genuinely different palettes across loads), and (3) is driven purely by
measured Lab distance, not hand-tuned per-site logic.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from ui_clone.section_palette import (
    PaletteColor,
    dominant_colors_from_path,
    lab_distance,
    palette_distance,
    palette_verdict,
    palette_verdict_from_paths,
    srgb_to_lab,
)

# ── pure Lab math ────────────────────────────────────────────────────────


def test_srgb_to_lab_identity_is_zero_distance() -> None:
    lab = srgb_to_lab((47, 145, 255))
    assert lab_distance(lab, lab) == 0.0


def test_black_white_distance_is_large() -> None:
    d = lab_distance(srgb_to_lab((0, 0, 0)), srgb_to_lab((255, 255, 255)))
    assert d > 90  # L*=0 vs L*=100, roughly


def _solid_palette(rgb: tuple[int, int, int], weight: float = 1.0) -> list[PaletteColor]:
    return [PaletteColor(rgb=rgb, lab=srgb_to_lab(rgb), weight=weight)]


def test_palette_distance_same_color_is_zero() -> None:
    a = _solid_palette((47, 145, 255))
    assert palette_distance(a, a) == 0.0


def test_palette_distance_symmetric() -> None:
    a = _solid_palette((47, 145, 255))
    b = _solid_palette((255, 83, 109))
    assert palette_distance(a, b) == palette_distance(b, a)


# ── palette_verdict on synthetic Lab palettes (no image I/O) ───────────────

BLUE = (0x2F, 0x91, 0xFF)  # feconf hero ref, ~#2F91FF
BLUE_SHIFT = (0x35, 0x98, 0xFF)  # a slightly different load of the same shader
PINK = (0xFF, 0x53, 0x6D)  # the incident's wrong static substitute, ~#ff536d
ORANGE = (0xFE, 0x89, 0x1A)  # a legitimately different moment of the SAME ref


def test_faithful_impl_within_ref_self_noise_passes() -> None:
    ref = [_solid_palette(BLUE), _solid_palette(BLUE_SHIFT)]
    status, reason = palette_verdict(ref, _solid_palette(BLUE_SHIFT))
    assert status == "pass", reason


def test_wrong_palette_substitute_fails() -> None:
    # This is the FEConf incident distilled to its two ref samples (ref +
    # ref-calib) and the impl's actual dominant color.
    ref = [_solid_palette(BLUE), _solid_palette(BLUE_SHIFT)]
    status, reason = palette_verdict(ref, _solid_palette(PINK))
    assert status == "fail"
    assert "palette mismatch" in reason
    assert "2f91ff" in reason.lower() or "3598ff" in reason.lower()
    assert "ff536d" in reason.lower()


def test_ref_legitimately_varies_impl_matching_either_sample_passes() -> None:
    # The reference alternates between two genuinely different treatments
    # (observed on the live site: blue at one load, orange at another). An
    # impl matching EITHER available ref sample must pass. Note: because the
    # threshold scales with the observed ref-vs-ref distance, a swing this
    # extreme (near-complementary hues) also widens what would fail — that
    # tradeoff is intentional (a reference this unstable cannot be palette-
    # policed tightly), and is why the *_matching_neither_fails test below
    # uses a much smaller, same-hue-family drift instead of this pair.
    ref = [_solid_palette(BLUE), _solid_palette(ORANGE)]
    assert palette_verdict(ref, _solid_palette(BLUE))[0] == "pass"
    assert palette_verdict(ref, _solid_palette(ORANGE))[0] == "pass"


def test_ref_legitimately_varies_impl_matching_neither_fails() -> None:
    # A bounded, same-hue-family drift (two blues, ~26 Lab units apart —
    # plausible shader color-temperature drift across loads) still must not
    # widen the threshold enough to admit a completely different hue.
    blue2 = (0x60, 0xB5, 0xFF)
    ref = [_solid_palette(BLUE), _solid_palette(blue2)]
    status, _reason = palette_verdict(ref, _solid_palette(PINK))
    assert status == "fail"


def test_ref_legitimately_varies_impl_pink_fails_both_clusters() -> None:
    # This is the actual bug: a reference that alternates between two
    # genuinely different palettes (blue/orange) must NOT let a global "max
    # ref-vs-ref" band admit an unrelated wrong palette (pink). With
    # per-cluster thresholds, blue and orange each land in their own
    # single-member cluster (their mutual distance is far above
    # PALETTE_CLUSTER_JOIN_DEFAULT), so each is governed by the absolute
    # floor alone, and pink — far from both — fails against every cluster.
    ref = [_solid_palette(BLUE), _solid_palette(ORANGE)]
    status, reason = palette_verdict(ref, _solid_palette(PINK))
    assert status == "fail", reason
    assert "palette mismatch" in reason


def test_three_blue_drift_samples_join_one_cluster_matches_prior_behavior() -> None:
    # Three same-theme drifted blues must still join a single cluster (their
    # pairwise distances stay well under PALETTE_CLUSTER_JOIN_DEFAULT), so
    # this reproduces the pre-clustering behavior: an impl matching any of
    # the three passes, and pink still fails.
    blue_b = (0x50, 0xA5, 0xFF)
    blue_c = (0x2A, 0x80, 0xF0)
    ref = [_solid_palette(BLUE), _solid_palette(blue_b), _solid_palette(blue_c)]
    assert palette_verdict(ref, _solid_palette(BLUE))[0] == "pass"
    assert palette_verdict(ref, _solid_palette(blue_c))[0] == "pass"
    assert palette_verdict(ref, _solid_palette(PINK))[0] == "fail"


def test_single_ref_sample_uses_absolute_floor() -> None:
    # Only one ref sample on disk (no ref-calib) -> ref-vs-ref distance is 0,
    # so the absolute floor alone must still catch a gross palette swap.
    status, reason = palette_verdict([_solid_palette(BLUE)], _solid_palette(PINK))
    assert status == "fail", reason


def test_single_ref_sample_tiny_compression_noise_passes() -> None:
    near_blue = (0x30, 0x92, 0xFE)
    status, reason = palette_verdict([_solid_palette(BLUE)], _solid_palette(near_blue))
    assert status == "pass", reason


def test_no_impl_colors_fails() -> None:
    status, reason = palette_verdict([_solid_palette(BLUE)], [])
    assert status == "fail"
    assert "no impl colors" in reason


def test_no_ref_palette_fails() -> None:
    status, reason = palette_verdict([], _solid_palette(BLUE))
    assert status == "fail"
    assert "no ref palette" in reason


# ── end-to-end through real tiny PNG fixtures (Pillow round-trip) ─────────


def _write_gradient(path: Path, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> None:
    """A small top->bottom gradient — mimics the hero's gradient/streak look
    (a solid-fill image would let quantize collapse to a single bucket and
    under-exercise the multi-color weighting path)."""
    size = 24
    img = Image.new("RGB", (size, size))
    px = img.load()
    assert px is not None
    for y in range(size):
        t = y / (size - 1)
        r, g, b = (round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        for x in range(size):
            px[x, y] = (r, g, b)
    img.save(path)


def test_dominant_colors_from_path_extracts_expected_hue(tmp_path: Path) -> None:
    p = tmp_path / "blue.png"
    _write_gradient(p, (0x1E, 0x5A, 0xFF), (0x60, 0xC0, 0xFF))
    colors = dominant_colors_from_path(p, k=4)
    assert colors
    top_rgb = colors[0].rgb
    r, g, b = top_rgb
    assert b > r and b > g  # still reads as blue-dominant


def test_palette_verdict_from_paths_feconf_incident(tmp_path: Path) -> None:
    ref = tmp_path / "ref.png"
    calib = tmp_path / "ref-calib.png"
    impl = tmp_path / "impl.png"
    _write_gradient(ref, BLUE, (0x1E, 0x5A, 0xFF))
    _write_gradient(calib, BLUE_SHIFT, (0x22, 0x60, 0xFA))
    _write_gradient(impl, PINK, (0xFE, 0x52, 0x65))

    status, reason = palette_verdict_from_paths([ref, calib], impl)
    assert status == "fail", reason
    assert "palette mismatch" in reason


def test_palette_verdict_from_paths_faithful_clone_passes(tmp_path: Path) -> None:
    ref = tmp_path / "ref.png"
    calib = tmp_path / "ref-calib.png"
    impl = tmp_path / "impl.png"
    _write_gradient(ref, BLUE, (0x1E, 0x5A, 0xFF))
    _write_gradient(calib, BLUE_SHIFT, (0x22, 0x60, 0xFA))
    _write_gradient(impl, (0x32, 0x94, 0xFC), (0x20, 0x5C, 0xF8))

    status, reason = palette_verdict_from_paths([ref, calib], impl)
    assert status == "pass", reason


def test_palette_verdict_from_paths_three_loads_impl_matching_either_passes(
    tmp_path: Path,
) -> None:
    """Multi-load ref sampling (ref + ref-calib + ref-calib-3): a reference
    that legitimately drifts across three independent loads (bounded,
    same-hue-family drift — the ~26 Lab-unit-apart scale the module's own
    docstring/tests use for "this varies normally", not the near-
    complementary blue/orange swing, which the module's own comment notes
    widens the fail threshold too far to prove a negative) must pass an impl
    matching ANY of the three observed loads, and still fail an impl that
    matches none of them (the FEConf pink substitute)."""
    ref = tmp_path / "ref.png"
    calib = tmp_path / "ref-calib.png"
    calib3 = tmp_path / "ref-calib-3.png"
    blue_load_b = (0x50, 0xA5, 0xFF)
    blue_load_c = (0x2A, 0x80, 0xF0)
    _write_gradient(ref, BLUE, (0x1E, 0x5A, 0xFF))
    _write_gradient(calib, blue_load_b, (0x40, 0x95, 0xF5))
    _write_gradient(calib3, blue_load_c, (0x1A, 0x60, 0xD8))
    samples: list[str | Path] = [ref, calib, calib3]

    impl_load_a = tmp_path / "impl-load-a.png"
    _write_gradient(impl_load_a, BLUE, (0x1E, 0x5A, 0xFF))
    status, reason = palette_verdict_from_paths(samples, impl_load_a)
    assert status == "pass", reason

    impl_load_c = tmp_path / "impl-load-c.png"
    _write_gradient(impl_load_c, blue_load_c, (0x1A, 0x60, 0xD8))
    status, reason = palette_verdict_from_paths(samples, impl_load_c)
    assert status == "pass", reason

    impl_pink = tmp_path / "impl-pink.png"
    _write_gradient(impl_pink, PINK, (0xFE, 0x52, 0x65))
    status, reason = palette_verdict_from_paths(samples, impl_pink)
    assert status == "fail", reason


def test_palette_verdict_from_paths_missing_ref_calib_falls_back_to_single_sample(
    tmp_path: Path,
) -> None:
    ref = tmp_path / "ref.png"
    impl = tmp_path / "impl.png"
    _write_gradient(ref, BLUE, (0x1E, 0x5A, 0xFF))
    _write_gradient(impl, PINK, (0xFE, 0x52, 0x65))

    # "ref-calib.png" deliberately not written — palette_verdict_from_paths
    # must skip the missing sample rather than erroring.
    status, reason = palette_verdict_from_paths(
        [ref, tmp_path / "ref-calib.png"], impl
    )
    assert status == "fail", reason
