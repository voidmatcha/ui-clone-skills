"""Photograph a failed slice again with both page clocks held.

QA photographs two live pages. A carousel that turns by itself is then often on
different slides, and a right clone fails. Such a slice is measured again at one
time of a held clock, by the same comparison and limits. The live pictures and
scores stay in the row. A slice that still differs keeps its failure.

A page that draws random sizes on each load differs from itself even then. It is
photographed once more with the same random numbers on both pages. A clone that
uses fixed values instead does not follow those numbers, so it still fails.
"""

from __future__ import annotations

import contextlib
import io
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
KEPT = ("diffFraction", "ssim", "rgbComparison", "refPath", "implPath", "diffPath", "selfCalibration", "imagePhase", "mediaPhase", "rendered")


def _phase_differs(row: dict[str, Any]) -> bool:
    """The live pictures were taken in different states of an image or a film, as the receipts say."""
    layers = [row, row.get("rendered") or {}]
    return any((layer.get("imagePhase") or {}).get("status") == "attribution-unverified"
               or (layer.get("mediaPhase") or {}).get("status") == "visible-video-phase-unverified" for layer in layers)


def candidates(slices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Failed slices with a picture of each page, whose receipts show unequal image or film states."""
    return [row for row in slices if row.get("pass") is False and type(row.get("offset")) is int
            and row.get("diffFraction") is not None and not row.get("reason") and not row.get("scrollTakenOver")
            and not row.get("frameUniformity") and _phase_differs(row)]


def _draws_random(seen: dict[str, Any], side: str) -> bool:
    return all((seen["visits"][f"{side}-{visit}"].get("randomCalls") or 0) > 0 for visit in (1, 2))


def _capture(ref_url: str, impl_url: str, width: int, offsets: list[int], out: Path, same_random: bool) -> dict[int, dict[str, Any]]:
    from ui_clone.fast import held

    with contextlib.redirect_stdout(io.StringIO()):
        held.main([ref_url, impl_url, "--width", str(width), "--offsets", ",".join(map(str, offsets)), "--out", str(out),
                   *(["--same-random"] if same_random else [])])
    report = json.loads((out / "held.json").read_text(encoding="utf-8"))
    return {row["offset"]: row for row in report["slices"] if row.get("offset") is not None}


def recheck(
    slices: list[dict[str, Any]], *, ref_url: str, impl_url: str, width: int, slice_dir: Path,
    slice_threshold: float, ssim_threshold: float, compare_slice: Callable[..., dict[str, Any]],
) -> dict[str, Any] | None:
    """Grade the eligible rows from held pictures, in place. Returns what was done, or None when nothing was."""
    rows = candidates(slices)
    if not rows or os.environ.get(ENV) == "0":
        return None
    offsets = sorted({row["offset"] for row in rows})
    out = slice_dir / "held"
    try:
        found = _capture(ref_url, impl_url, width, offsets, out, False)
        random = [offset for offset, seen in found.items() if seen["cause"] == "not-held" and all(_draws_random(seen, side) for side in ("ref", "impl"))]
        if random:
            seeded = _capture(ref_url, impl_url, width, sorted(random), out.with_name("held-same-random"), True)
            found.update({offset: {**seen, "sameRandom": True} for offset, seen in seeded.items()})
    except (OSError, ValueError, KeyError, TypeError, SystemExit) as exc:
        return {"offsets": offsets, "passed": [], "error": f"the pages could not be captured on a held clock: {exc}"[:300]}
    passed = []
    for row in rows:
        seen = found.get(row["offset"])
        if seen is None:
            continue
        row["heldRecheck"] = {"cause": seen["cause"], "explanation": seen["explanation"], "problems": seen["problems"],
                              "sameRandom": seen.get("sameRandom") is True}
        if seen["cause"] not in EQUAL:
            continue
        files = {name: visit["file"] for name, visit in seen["visits"].items()}
        stem = f"held-{row['offset']:06d}"
        with Image.open(files["ref-1"]) as ref, Image.open(files["ref-2"]) as again, Image.open(files["impl-1"]) as impl:
            graded = compare_slice(
                ref, impl, calibration_image=again, gpu_rects=[], slice_threshold=slice_threshold, ssim_threshold=ssim_threshold,
                ref_out=slice_dir / f"{stem}-ref.png", impl_out=slice_dir / f"{stem}-impl.png", diff_out=slice_dir / f"{stem}-diff.png")
        if not graded["pass"]:
            continue
        if any(frame_uniformity.frame_stats(Path(files[name]))["uniform"] for name in ("ref-1", "impl-1")):
            row["heldRecheck"]["problems"] = [*seen["problems"], "the held pictures show one flat colour, so they prove nothing"]
            continue
        random_too = " with the same random numbers" if seen.get("sameRandom") else ""
        equal = {"status": "held-clock", "reason": f"both pages were photographed at one time of a held clock{random_too}"}
        row["liveVisit"] = {key: row[key] for key in KEPT if key in row}
        row.pop("rendered", None)  # The held pictures show the canvases too.
        row.update(graded, gradedBy="held-clock", imagePhase=equal, mediaPhase=equal)
        if "domPass" in row:
            row["domPass"] = True
        passed.append(row["offset"])
    return {"offsets": offsets, "passed": passed}
