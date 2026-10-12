"""Uniform (single-colour) slice frames: an invalid measurement, not a diff.

A reference slice captured while a loader or blank overlay still covers the
page is one flat colour. Diffing it against a clone slice that shows content
yields a tiny pixel fraction and a near-zero SSIM that mean nothing about the
clone, so the row is ``UNMEASURABLE`` (``reference-frame-uniform``), never a
FAIL or a PASS. The symmetric case, a flat clone slice over a reference with
content, stays a clone-side FAIL candidate (``implementation-frame-uniform``).

Rules (``classify``):

- Only the reference flat, other side with content: reference-frame-uniform.
- Only the clone flat, reference with content: implementation-frame-uniform
  (graded as before; the receipt marks it so noise-bound can never hide it).
- Both flat: a uniform-by-design page (pure colour sections) is compared
  normally, unless intro settle was incomplete, which makes the reference
  flat frame suspect again.
- One bounded recapture of the reference after the intro/lifecycle settles
  (``recapture_wait_ms``) runs before giving up; if it shows content the row
  is a real comparison and the receipt keeps both attempts.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

REASON_REFERENCE_UNIFORM = "reference-frame-uniform"
REASON_IMPLEMENTATION_UNIFORM = "implementation-frame-uniform"
# Grayscale standard deviation (0-255) at or below which a frame is one colour.
# Screenshots of a flat fill measure exactly 0; anything with a glyph or edge
# is far above this.
UNIFORM_MAX_STDDEV = 0.5
# Upper bound for the post-settle recapture wait, matching the intro-settle cap.
RECAPTURE_WAIT_CAP_MS = 15000


def frame_stats(image: Image.Image | Path | str, path: str | None = None) -> dict[str, Any]:
    """Receipt for one frame: grayscale stddev, dominant grayscale value, its pixel share."""
    if isinstance(image, Image.Image):
        gray = np.asarray(image.convert("L"), dtype=np.float64)
        source = path
    else:
        with Image.open(image) as opened:
            gray = np.asarray(opened.convert("L"), dtype=np.float64)
        source = str(image)
    values, counts = np.unique(gray, return_counts=True)
    top = int(counts.argmax())
    stddev = float(gray.std())
    return {
        "stddev": round(stddev, 3),
        "dominantValue": int(values[top]),
        "dominantFraction": round(float(counts[top]) / float(gray.size), 4),
        "uniform": stddev <= UNIFORM_MAX_STDDEV,
        "path": source,
    }


def classify(ref: dict[str, Any], impl: dict[str, Any], *, intro_settled: bool = True) -> str | None:
    """Reason a uniform frame invalidates (reference) or condemns (clone) the row; None when neither."""
    if ref["uniform"] and (not impl["uniform"] or not intro_settled):
        return REASON_REFERENCE_UNIFORM
    if impl["uniform"] and not ref["uniform"]:
        return REASON_IMPLEMENTATION_UNIFORM
    return None


def recapture_wait_ms(ref_root: Path, intro_settle_ms: int | None) -> int | None:
    """Wait before the single reference recapture, from the existing intro-settle signals.

    The larger of recon's ``introSettleMs`` and the last overlay exit in
    ``load-lifecycle-summary.json`` (a loader can outlast the settle recon
    measured), capped at RECAPTURE_WAIT_CAP_MS. None when neither signal
    exists, so the caller falls back to polling for a stable frame.
    """
    candidates = [float(intro_settle_ms)] if intro_settle_ms else []
    try:
        summary = json.loads((ref_root / "load-lifecycle-summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        summary = None
    if isinstance(summary, dict) and summary.get("status") == "captured":
        for overlay in summary.get("overlays") or []:
            exit_ms = overlay.get("exitMs") if isinstance(overlay, dict) else None
            if isinstance(exit_ms, int | float) and not isinstance(exit_ms, bool) and exit_ms > 0:
                candidates.append(float(exit_ms))
    return int(min(max(candidates), RECAPTURE_WAIT_CAP_MS)) if candidates else None


def receipt(
    *, layer: str, width: int | None, offset: int | None, ref: dict[str, Any], impl: dict[str, Any],
    reason: str | None, intro_settled: bool, attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Row-level ``frameUniformity`` block; ``attempts`` lists the initial and post-settle reference frames."""
    if reason is not None:
        outcome = "unmeasurable" if reason == REASON_REFERENCE_UNIFORM else "fail-candidate"
    elif ref["uniform"] and impl["uniform"]:
        outcome = "uniform-by-design"
    else:
        outcome = "non-uniform-after-settle"
    return {
        "layer": layer, "width": width, "offset": offset, "reason": reason, "outcome": outcome,
        "introSettled": intro_settled, "ref": ref, "impl": impl, "attempts": attempts or [],
    }
