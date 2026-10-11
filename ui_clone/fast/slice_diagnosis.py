"""Read-only hints from raw slice pairs; never alter QA scores or acceptance."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


def diagnose_pair(reference: Path, implementation: Path) -> dict[str, Any]:
    """Find dominant colors and a bounded vertical displacement hypothesis.

    Alignment excludes each image's dominant background so blank regions cannot
    supply a match. Cropped overlap and a 16-level tolerance are diagnostic only;
    the original full-frame comparison remains authoritative.
    """
    with Image.open(reference) as image:
        ref = np.asarray(image.convert("RGB"), dtype=np.int16)
    with Image.open(implementation) as image:
        impl = np.asarray(image.convert("RGB"), dtype=np.int16)
    result: dict[str, Any] = {"diagnosticOnly": True, "reference": str(reference),
                              "implementation": str(implementation)}
    if ref.shape != impl.shape:
        return {**result, "status": "incompatible-dimensions",
                "referenceShape": list(ref.shape), "implementationShape": list(impl.shape)}
    # Sample columns while retaining every row: one-pixel offsets remain visible.
    stride = max(1, (ref.shape[1] + 95) // 96)
    ref, impl = ref[:, ::stride], impl[:, ::stride]
    dominant = []
    for pixels in (ref, impl):
        colors, counts = np.unique(pixels.reshape(-1, 3), axis=0, return_counts=True)
        index = int(np.argmax(counts))
        dominant.append((colors[index], float(counts[index] / pixels.shape[0] / pixels.shape[1])))
    result["dominantColors"] = {
        side: {"rgb": color.tolist(), "sampleFraction": round(fraction, 4)}
        for side, (color, fraction) in zip(("reference", "implementation"), dominant, strict=True)
    }
    result["backgroundMismatchHint"] = bool(
        min(dominant[0][1], dominant[1][1]) >= 0.5
        and not np.array_equal(dominant[0][0], dominant[1][0])
    )
    foreground_ref = np.max(np.abs(ref - dominant[0][0]), axis=2) > 16
    foreground_impl = np.max(np.abs(impl - dominant[1][0]), axis=2) > 16
    height = ref.shape[0]
    limit = min(300, height // 3)
    scores: dict[int, tuple[float, int]] = {}
    for shift in range(-limit, limit + 1):
        ref_top, impl_top = max(shift, 0), max(-shift, 0)
        overlap = height - abs(shift)
        a, b = ref[ref_top:ref_top + overlap], impl[impl_top:impl_top + overlap]
        active = (foreground_ref[ref_top:ref_top + overlap]
                  | foreground_impl[impl_top:impl_top + overlap])
        count = int(np.count_nonzero(active))
        if count < max(32, active.size * 0.01):
            continue
        matched = np.max(np.abs(a - b), axis=2) <= 16
        scores[shift] = (float(np.count_nonzero(matched & active) / count), count)
    result["status"] = "diagnosed"
    result["verticalAlignment"] = {"status": "insufficient-foreground"}
    if scores and 0 in scores:
        best = max(scores, key=lambda shift: (scores[shift][0], -abs(shift)))
        score, count = scores[best]
        baseline = scores[0][0]
        result["verticalAlignment"] = {
            "status": "displacement-hint" if best and score >= 0.8 and score - baseline >= 0.3 else "no-strong-hint",
            "referenceCropTop": max(best, 0), "implementationCropTop": max(-best, 0),
            "overlapHeight": height - abs(best), "foregroundSamples": count,
            "foregroundMatchBefore": round(baseline, 4), "foregroundMatchAligned": round(score, 4),
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("implementation", type=Path)
    args = parser.parse_args()
    try:
        result = diagnose_pair(args.reference, args.implementation)
    except (OSError, ValueError) as exc:
        print(json.dumps({"diagnosticOnly": True, "status": "error", "reason": str(exc)}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
