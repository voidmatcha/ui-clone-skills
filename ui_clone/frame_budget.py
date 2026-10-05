"""Up-front disk estimate for transition frame extraction.

Calibration: PNG frames from 60fps transition recordings averaged about 121 KB
per frame at the default 1440x900 viewport; size is scaled linearly by pixel
count. One transition keeps three source sets (ref, impl, refcal) plus four
derived sets (ref/impl x delta, delta-timing) that are recomputable.
"""

from __future__ import annotations

import os

PNG_BYTES_PER_FRAME_DEFAULT = 121_000
CALIBRATION_PIXELS = 1440 * 900
SOURCE_SETS = 3
DELTA_SETS = 4


def estimate_extraction_bytes(
    fps: float, duration: float, width: int, height: int, frame_bytes: int | None = None
) -> dict[str, int]:
    """Return projected PNG bytes for source and derived delta frame sets."""
    if frame_bytes is None:
        frame_bytes = int(
            os.environ.get("UI_CLONE_VMC_ESTIMATE_FRAME_BYTES", PNG_BYTES_PER_FRAME_DEFAULT)
        )
    frames = max(1, int(fps * duration))
    per_frame = max(1, frame_bytes * width * height // CALIBRATION_PIXELS)
    sources = per_frame * frames * SOURCE_SETS
    deltas = per_frame * frames * DELTA_SETS
    return {
        "frames": frames,
        "perFrameBytes": per_frame,
        "sourceBytes": sources,
        "deltaBytes": deltas,
        "totalBytes": sources + deltas,
    }
