"""Photograph a failed slice again with both page clocks held, to name the cause.

QA photographs two live pages. A carousel that turns by itself is then often on
different slides, and a right clone fails. Two pictures at one time of a held
clock tell whether the pages match at that moment.

This is a diagnosis and never a pass. One moment says nothing about the order,
the speed or the start: a static picture of the slide shown then matches too.
The slice keeps its verdict, pictures and scores.

A page that draws random sizes on each load differs from itself even then. It is
photographed once more with the same random numbers on both pages.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image

from ui_clone.fast import frame_uniformity

ENV = "UI_CLONE_QA_HELD"
# Causes that `held` gives when the pages differ no more than two visits to one page may.
EQUAL = ("conditions", "clone-small")


def _phase_differs(row: dict[str, Any]) -> bool:
    """The live pictures may show different states of an image or a film, as whole receipts say."""
    layers = [row, row.get("rendered") or {}]
    images = [layer.get("imagePhase") or {} for layer in layers]
    if any("truncated" in str(phase.get("reason")) for phase in images):
        return False
    return (any(phase.get("status") == "attribution-unverified" for phase in images)
            or any((layer.get("mediaPhase") or {}).get("status") == "visible-video-phase-unverified" for layer in layers))


def candidates(slices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Failed slices with a picture of each page, where a held clock can say more."""
    return [row for row in slices if row.get("pass") is False and type(row.get("offset")) is int
            and row.get("diffFraction") is not None and not row.get("reason") and not row.get("scrollTakenOver")
            and row.get("status") != "unmeasurable" and not (row.get("videoPhaseSync") or {}).get("scriptedReelsNotPaired")
            and not row.get("frameUniformity") and _phase_differs(row)]


def _draws_random(seen: dict[str, Any], side: str) -> bool:
    return all((seen["visits"][f"{side}-{visit}"].get("randomCalls") or 0) > 0 for visit in (1, 2))


def _capture(ref_url: str, impl_url: str, width: int, offsets: list[int], out: Path, same_random: bool) -> dict[int, dict[str, Any]]:
    from ui_clone.fast import held

    held.main([ref_url, impl_url, "--width", str(width), "--offsets", ",".join(map(str, offsets)), "--out", str(out),
               *(["--same-random"] if same_random else [])], quiet=True)
    report = json.loads((out / "held.json").read_text(encoding="utf-8"))
    return {row["offset"]: row for row in report["slices"] if row.get("offset") is not None}


def _matches(seen: dict[str, Any], limits: dict[str, float], compare_slice: Callable[..., dict[str, Any]], stem: Path) -> tuple[bool, list[str]]:
    """Whether the held pictures match within the QA limits, and why they may prove nothing."""
    if seen["cause"] not in EQUAL:
        return False, []
    files = {name: Path(visit["file"]) for name, visit in seen["visits"].items()}
    if any(frame_uniformity.frame_stats(files[name])["uniform"] for name in ("ref-1", "impl-1")):
        return False, ["the held pictures show one flat colour, so they prove nothing"]
    with Image.open(files["ref-1"]) as ref, Image.open(files["ref-2"]) as again, Image.open(files["impl-1"]) as impl:
        graded = compare_slice(ref, impl, calibration_image=again, gpu_rects=[], **limits, ref_out=stem.with_name(f"{stem.name}-ref.png"),
                               impl_out=stem.with_name(f"{stem.name}-impl.png"), diff_out=stem.with_name(f"{stem.name}-diff.png"))
    return graded["pass"] is True, []


def recheck(
    slices: list[dict[str, Any]], *, ref_url: str, impl_url: str, width: int, slice_dir: Path,
    slice_threshold: float, ssim_threshold: float, compare_slice: Callable[..., dict[str, Any]],
) -> dict[str, Any] | None:
    """Add a `heldRecheck` diagnosis to the eligible rows. Returns what was done, or None when nothing was."""
    rows = candidates(slices)
    if not rows or os.environ.get(ENV) == "0":
        return None
    offsets = sorted({row["offset"] for row in rows})
    out = slice_dir / "held"
    failed = (OSError, ValueError, KeyError, TypeError, SystemExit)
    receipt: dict[str, Any] = {"offsets": offsets, "matched": [], "diagnosticOnly": True}
    try:
        found = _capture(ref_url, impl_url, width, offsets, out, False)
    except failed as exc:
        return {**receipt, "error": f"the pages could not be captured on a held clock: {exc}"[:300]}
    try:
        random = [offset for offset, seen in found.items() if seen["cause"] == "not-held" and all(_draws_random(seen, side) for side in ("ref", "impl"))]
        if random:
            seeded = _capture(ref_url, impl_url, width, sorted(random), out.with_name("held-same-random"), True)
            found.update({offset: {**seen, "sameRandom": True} for offset, seen in seeded.items()})
    except failed as exc:
        receipt["error"] = f"the pages could not be captured with the same random numbers: {exc}"[:300]
    limits = {"slice_threshold": slice_threshold, "ssim_threshold": ssim_threshold}
    for row in rows:
        seen = found.get(row["offset"])
        if seen is None:
            continue
        try:
            matches, problems = _matches(seen, limits, compare_slice, slice_dir / f"held-{row['offset']:06d}")
        except failed as exc:
            matches, problems = False, [f"the held pictures could not be compared: {exc}"[:300]]
        row["heldRecheck"] = {"matches": matches, "cause": seen["cause"], "explanation": seen["explanation"], "problems": [*seen["problems"], *problems],
                              "sameRandom": seen.get("sameRandom") is True, "diagnosticOnly": True}
        if matches:
            receipt["matched"].append(row["offset"])
    return receipt
