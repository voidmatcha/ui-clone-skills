"""Dominant-color / palette parity check for ref-dynamic and canvas/WebGL
sections.

Motivating incident: a live clone of a WebGL hero (animated BLUE light
streaks, https://2026.feconf.kr/) was reimplemented as a static 2D-canvas
gradient in unrelated PINK/RED brand colors lifted from the site's footer
CSS. Section-compare still reported 11 PASS / 1 FAIL because the hero was
classified ref-dynamic (ui_clone.section_dynamic) and its AE ceiling is
deliberately derived from the reference's OWN frame-to-frame variance —
palette-blind by design, so ANY palette fits under it as long as the layout
box and dssim-noise budget line up.

This module adds an explicit, palette-aware check on top of (never instead
of) that structural/AE gate. It reduces every available sample (each ref
frame the caller has on disk, plus the impl frame) to a small set of
dominant colors in CIE Lab space (Pillow ``Image.quantize`` — already a repo
dependency, no new heavy dependency), then measures a weighted
nearest-color palette distance between samples.

The reference's own ref-vs-ref distance (ref vs ref-calib — two independent
loads captured seconds apart in the SAME verify run) sets the "this varies
normally" band: a shader's hue can drift slightly between two loads without
being a defect. The impl must land within ``margin * cluster spread + floor``
of its NEAREST ref sample, where "cluster spread" is the spread of the ref
sample's OWN palette cluster (see below) — not the spread across every ref
sample. A wrong-palette substitute (blue -> pink) sits far outside that band
even when the reference itself legitimately drifts hue/brightness across
loads or over time (this same site cycles between a blue and an orange
treatment at different capture moments — both are valid ref samples, and an
impl matching EITHER passes).

Cluster-aware threshold (fixes a real false-pass on 2026.feconf.kr): a global
``max(ref-vs-ref)`` blows up when the reference legitimately alternates
between two very different palettes (blue ~#2f91ff and orange ~#fe891a),
because that pair's own distance (~136 Lab units) becomes the "normal drift"
band — wide enough that an unrelated pink substitute (~#ff536d, ~56-102 Lab
units from either) then also passes. Ref samples are instead grouped into
palette clusters first (single-linkage on the same weighted Lab
``palette_distance`` used everywhere else in this module, joining two
samples into one cluster when their distance is at or below
``PALETTE_CLUSTER_JOIN_DEFAULT``), and the margin/floor threshold is applied
per cluster using that cluster's OWN internal spread. The impl passes if it
lands within its own cluster's threshold of the nearest member of ANY
cluster. A same-theme drift pair (blue vs a shifted blue, ~5-26 Lab units
apart in this module's tests) still joins into one cluster and behaves
exactly as before; a blue/orange pair (~136 apart) now splits into two
single-member clusters, each governed by the absolute floor alone, so pink
(~56+ Lab units from either) correctly fails both.

Detection-preserving, like ui_clone.section_dynamic: this check only ever
adds a way to FAIL a section that the AE/dssim gate would otherwise pass; it
never grants a pass the structural gate would refuse.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from PIL import Image

# ── tunables ─────────────────────────────────────────────────────────────

# Dominant-color count. 4-8 is enough to separate "mostly one hue with a
# highlight/shadow band" from "mostly a different hue"; higher k chases
# antialiasing noise without adding discriminating power.
PALETTE_K_DEFAULT = 6

# Thumbnail size for color extraction. Small on purpose (speed; a coarse
# palette is what we want, not per-pixel fidelity) but large enough that a
# thin streak/gradient band still contributes proportionate weight.
PALETTE_THUMBNAIL_DEFAULT = 128

# How far the impl may sit beyond the reference's OWN observed ref-vs-ref
# palette distance. 3x absorbs a shader continuing to animate between the
# two ref loads (hue/brightness drift) without absorbing a genuinely
# different color scheme — see docstring for the measured FEConf numbers.
PALETTE_MARGIN_MULT_DEFAULT = 3.0

# Absolute floor (CIE76 Lab distance) applied even when only one ref sample
# exists (ref-vs-ref distance is then 0) or the reference is rock-stable.
# Below this, two samples of the SAME color under PNG/thumbnail/quantize
# noise still land within it; a true hue swap (e.g. blue -> pink, ~90 Lab
# units in the FEConf incident) clears it by several multiples.
PALETTE_FLOOR_DEFAULT = 15.0

# Single-linkage join distance (CIE76 Lab, on the same weighted
# palette_distance used for everything else): two ref samples join the SAME
# palette cluster when their distance is at or below this. Chosen to sit
# well above the largest same-theme drift observed across this module's
# fixtures (~26 Lab units — a bounded shader color-temperature drift between
# loads) and well below the smallest genuinely-different-theme distance
# observed (~136 Lab units, the FEConf blue/orange swing), so ordinary
# multi-load drift still joins into one cluster while a real theme swap
# splits into separate clusters instead of inflating one shared threshold.
PALETTE_CLUSTER_JOIN_DEFAULT = 50.0


class PaletteColor(NamedTuple):
    rgb: tuple[int, int, int]
    lab: tuple[float, float, float]
    weight: float


Palette = list[PaletteColor]


def _inv_gamma(channel_255: float) -> float:
    c = channel_255 / 255.0
    return ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92


def srgb_to_lab(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    """CIE76 L*a*b* (D65) from an 8-bit sRGB triple. No numpy needed — this
    runs once per dominant-color bucket (k<=8), not per pixel."""
    r, g, b = (_inv_gamma(c) for c in rgb)
    x = r * 0.4124564 + g * 0.3575761 + b * 0.1804375
    y = r * 0.2126729 + g * 0.7151522 + b * 0.0721750
    z = r * 0.0193339 + g * 0.1191920 + b * 0.9503041
    xn, yn, zn = 0.95047, 1.0, 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > (6 / 29) ** 3 else t / (3 * (6 / 29) ** 2) + 4 / 29

    fx, fy, fz = f(x / xn), f(y / yn), f(z / zn)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def lab_distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """CIE76 Euclidean Lab distance — coarse but monotone with perceived hue
    swap, which is all a k<=8 dominant-color bucket comparison needs."""
    return float(sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5)


def dominant_colors(
    image: Image.Image,
    *,
    k: int = PALETTE_K_DEFAULT,
    thumbnail: int = PALETTE_THUMBNAIL_DEFAULT,
) -> Palette:
    """Weighted dominant-color palette of a PIL Image, in Lab space.

    Local PIL import keeps module import cheap for callers that never touch
    an image (matches ui_clone.compare / ui_clone.section_guards style).
    """
    from PIL import Image

    rgb_img = image.convert("RGB")
    rgb_img.thumbnail((thumbnail, thumbnail))
    quantized = rgb_img.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    counts = quantized.convert("RGB").getcolors(maxcolors=thumbnail * thumbnail)
    if not counts:
        return []
    total = sum(count for count, _ in counts) or 1
    palette: Palette = []
    for count, rgb in counts:
        # getcolors() on an "RGB"-mode image always yields a 3-tuple; the
        # Pillow stubs type it loosely as int | tuple[int, ...] | float
        # because getcolors() is generic over image mode.
        r, g, b = rgb  # type: ignore[misc]
        rgb3: tuple[int, int, int] = (int(r), int(g), int(b))
        palette.append(PaletteColor(rgb=rgb3, lab=srgb_to_lab(rgb3), weight=count / total))
    return sorted(palette, key=lambda p: -p.weight)


def dominant_colors_from_path(
    path: str | Path,
    *,
    k: int = PALETTE_K_DEFAULT,
    thumbnail: int = PALETTE_THUMBNAIL_DEFAULT,
) -> Palette:
    from PIL import Image

    with Image.open(path) as img:
        return dominant_colors(img, k=k, thumbnail=thumbnail)


def _palette_distance_directed(a: Palette, b: Palette) -> float:
    """Weighted mean, over colors in ``a``, of the distance to their nearest
    color in ``b``. A cheap stand-in for earth-mover's distance that is
    correct for the small-k case this module targets."""
    if not a or not b:
        return 0.0
    total = 0.0
    weight_sum = 0.0
    for color in a:
        nearest = min(lab_distance(color.lab, other.lab) for other in b)
        total += nearest * color.weight
        weight_sum += color.weight
    return total / weight_sum if weight_sum else 0.0


def palette_distance(a: Palette, b: Palette) -> float:
    """Symmetric palette distance: the max of the two directed distances, so
    a dominant color present in ONE palette but absent from the other (in
    either direction — impl introducing a new hue, or impl dropping the
    ref's hue entirely) is not averaged away."""
    return max(_palette_distance_directed(a, b), _palette_distance_directed(b, a))


def describe_palette(colors: Palette, *, top: int = 3) -> str:
    """Human-readable '#rrggbb (62%), #rrggbb (23%)' summary for FAIL text."""
    if not colors:
        return "(no colors extracted)"
    parts = [f"#{r:02x}{g:02x}{b:02x} ({w * 100:.0f}%)" for (r, g, b), _lab, w in colors[:top]]
    return ", ".join(parts)


def _cluster_ref_palettes(
    ref_palettes: list[Palette], *, join_distance: float
) -> list[list[int]]:
    """Single-linkage clustering of ref sample indices: two samples join the
    same cluster when their ``palette_distance`` is at or below
    ``join_distance`` (directly, or transitively through a chain of other
    samples). Returns a list of clusters, each a list of indices into
    ``ref_palettes``. Union-find over a small N (a handful of ref/ref-calib
    loads), so a naive pairwise scan is plenty fast."""
    n = len(ref_palettes)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i in range(n):
        for j in range(i + 1, n):
            if palette_distance(ref_palettes[i], ref_palettes[j]) <= join_distance:
                union(i, j)

    clusters: dict[int, list[int]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)
    return list(clusters.values())


def _cluster_spread(ref_palettes: list[Palette], cluster: list[int]) -> float:
    """Max pairwise palette_distance within a cluster (0.0 for a
    single-member cluster)."""
    if len(cluster) < 2:
        return 0.0
    return max(
        palette_distance(ref_palettes[cluster[a]], ref_palettes[cluster[b]])
        for a in range(len(cluster))
        for b in range(a + 1, len(cluster))
    )


def palette_verdict(
    ref_palettes: list[Palette],
    impl_palette: Palette,
    *,
    margin_mult: float = PALETTE_MARGIN_MULT_DEFAULT,
    floor: float = PALETTE_FLOOR_DEFAULT,
    join_distance: float = PALETTE_CLUSTER_JOIN_DEFAULT,
) -> tuple[str, str]:
    """Palette-parity verdict. Returns ``(status, reason)``, status in
    {"pass", "fail"}. ``ref_palettes`` is every available ref sample for the
    section (e.g. ref + ref-calib, or more); ``impl_palette`` is the impl's
    dominant-color palette for the same section.

    Ref samples are first grouped into palette clusters (single-linkage,
    joining samples within ``join_distance`` of each other — see
    ``PALETTE_CLUSTER_JOIN_DEFAULT``). For each cluster, threshold = ``that
    cluster's own max internal pairwise distance * margin_mult + floor`` (0
    internal distance for a single-member cluster, so the floor alone
    governs). The impl PASSES if it lands within ITS OWN cluster's threshold
    of the nearest member of ANY cluster — an impl matching any one of
    several legitimately different ref moments passes; one that matches none
    of them, at the tolerance each of those moments' own drift earns, fails.
    Using a per-cluster spread (instead of the spread across ALL ref
    samples) keeps a reference that legitimately alternates between two very
    different palettes from inflating a single shared threshold wide enough
    to admit an unrelated wrong palette.
    """
    ref_palettes = [p for p in ref_palettes if p]
    if not ref_palettes:
        return "fail", "no ref palette available — cannot grant palette parity"
    if not impl_palette:
        return "fail", "no impl colors extracted (blank/degenerate impl crop)"

    clusters = _cluster_ref_palettes(ref_palettes, join_distance=join_distance)

    best_pass: tuple[float, float, int] | None = None  # (dist, threshold, idx)
    best_overall: tuple[float, float, int] | None = None  # closest miss, for the fail message
    for cluster in clusters:
        spread = _cluster_spread(ref_palettes, cluster)
        threshold = max(spread * margin_mult, floor)
        dist, idx = min(
            ((palette_distance(impl_palette, ref_palettes[i]), i) for i in cluster),
            key=lambda t: t[0],
        )
        if dist <= threshold and (best_pass is None or dist < best_pass[0]):
            best_pass = (dist, threshold, idx)
        margin_to_pass = dist - threshold
        if best_overall is None or margin_to_pass < (best_overall[0] - best_overall[1]):
            best_overall = (dist, threshold, idx)

    impl_desc = describe_palette(impl_palette)
    if best_pass is not None:
        nearest_dist, threshold, nearest_idx = best_pass
        ref_desc = describe_palette(ref_palettes[nearest_idx])
        return (
            "pass",
            f"palette parity: impl [{impl_desc}] within {nearest_dist:.1f} Lab units of ref "
            f"[{ref_desc}] (threshold {threshold:.1f})",
        )

    assert best_overall is not None  # ref_palettes is non-empty, so >=1 cluster exists
    nearest_dist, threshold, nearest_idx = best_overall
    ref_desc = describe_palette(ref_palettes[nearest_idx])
    return (
        "fail",
        f"palette mismatch: impl dominant colors [{impl_desc}] sit {nearest_dist:.1f} "
        f"Lab units from the nearest ref sample [{ref_desc}] (threshold {threshold:.1f} for "
        "that sample's palette cluster) — wrong palette, not reference-legitimate drift",
    )


def palette_verdict_from_paths(
    ref_paths: list[str | Path],
    impl_path: str | Path,
    *,
    k: int = PALETTE_K_DEFAULT,
    thumbnail: int = PALETTE_THUMBNAIL_DEFAULT,
    margin_mult: float = PALETTE_MARGIN_MULT_DEFAULT,
    floor: float = PALETTE_FLOOR_DEFAULT,
    join_distance: float = PALETTE_CLUSTER_JOIN_DEFAULT,
) -> tuple[str, str]:
    """Convenience wrapper: load images from disk, then ``palette_verdict``."""
    ref_palettes = [
        dominant_colors_from_path(p, k=k, thumbnail=thumbnail)
        for p in ref_paths
        if Path(p).is_file()
    ]
    impl_palette = (
        dominant_colors_from_path(impl_path, k=k, thumbnail=thumbnail)
        if Path(impl_path).is_file()
        else []
    )
    return palette_verdict(
        ref_palettes,
        impl_palette,
        margin_mult=margin_mult,
        floor=floor,
        join_distance=join_distance,
    )
