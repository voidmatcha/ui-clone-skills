"""Uncalibrated spatial activity diagnostics for already time-qualified frame pairs."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

ARMS = ("r1", "c1", "r2")


def _overlap(left: np.ndarray, right: np.ndarray) -> float | None:
    denominator = float(np.maximum(left, right).sum())
    return float(np.minimum(left, right).sum()) / denominator if denominator else None


def compare_activity(frames: dict[str, tuple[np.ndarray, np.ndarray]]) -> dict[str, Any]:
    """Describe consecutive temporal activity without certifying motion fidelity.

    Callers must establish timestamp validity and adjacency before calling. Spatial
    pooling tolerates independent stochastic particles within coarse blocks; it
    cannot establish particle trajectories, appearance, timing, or causality.
    All thresholds below are explicit diagnostic heuristics, not acceptance gates.
    """
    if not isinstance(frames, dict) or set(frames) != set(ARMS):
        raise ValueError("Expected exactly r1, c1 and r2 consecutive frame pairs")
    shape = None
    for pair in frames.values():
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise ValueError("Each visit must contain a tuple of two consecutive frames")
        for image in pair:
            if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
                raise ValueError("Frames must be RGB uint8 arrays")
            if not image.shape[0] or not image.shape[1] or image.shape[0] * image.shape[1] > 4_000_000:
                raise ValueError("Frame exceeds the nonempty four-megapixel bound")
            if shape is None:
                shape = image.shape
            if image.shape != shape:
                raise ValueError("Every temporal frame must have the same dimensions")
    assert shape is not None
    height, width, _ = shape
    rows, columns = min(8, height), min(8, width)
    y_edges = np.linspace(0, height, rows + 1, dtype=int)
    x_edges = np.linspace(0, width, columns + 1, dtype=int)
    summaries: dict[str, Any] = {}
    occupancy, energy, activity = {}, {}, {}
    raw_salient: dict[str, np.ndarray] = {}
    for arm in ARMS:
        before, after = frames[arm]
        # int16 subtraction preserves uint8 wraparound differences.
        delta = np.max(np.abs(after.astype(np.int16) - before.astype(np.int16)), axis=2)
        changed, salient = delta > 0, delta >= 8
        block_rows = []
        arm_occupancy, arm_energy, arm_activity, counts = [], [], [], []
        for y in range(rows):
            for x in range(columns):
                top, bottom = int(y_edges[y]), int(y_edges[y + 1])
                left, right = int(x_edges[x]), int(x_edges[x + 1])
                size = (bottom - top) * (right - left)
                count = int(salient[top:bottom, left:right].sum())
                fraction = count / size
                block_energy = float(delta[top:bottom, left:right].mean()) / 255
                active = count >= max(2, math.ceil(size * 0.0005))
                block_rows.append({"bounds": [left, top, right, bottom], "salientPixels": count,
                                   "occupancy": fraction, "energy": block_energy, "active": active})
                arm_occupancy.append(fraction)
                arm_energy.append(block_energy)
                arm_activity.append(active)
                counts.append(count)
        occupancy[arm], energy[arm], activity[arm] = np.array(arm_occupancy), np.array(arm_energy), np.array(arm_activity)
        raw_salient[arm] = np.array(counts)
        summaries[arm] = {"ae": int(changed.sum()), "changedFraction": float(changed.mean()),
                          "salientPixels": int(salient.sum()), "meanChannelMaxDelta": float(delta.mean()),
                          "activeBlocks": int(activity[arm].sum()), "blocks": block_rows}
    comparisons: dict[str, Any] = {}
    for first, second in (("r1", "r2"), ("r1", "c1"), ("r2", "c1")):
        union = int((activity[first] | activity[second]).sum())
        intersection = int((activity[first] & activity[second]).sum())
        comparisons[first + "_" + second] = {
            "activeBlockJaccard": intersection / union if union else None,
            "occupancyOverlap": _overlap(occupancy[first], occupancy[second]),
            "energyOverlap": _overlap(energy[first], energy[second]),
        }
    clearly_active = {arm: summaries[arm]["salientPixels"] >= max(8, math.ceil(width * height * 0.0001))
                      and summaries[arm]["activeBlocks"] > 0 for arm in ARMS}
    repeat = comparisons["r1_r2"]
    consistent = all(clearly_active[arm] for arm in ("r1", "r2")) and all(
        repeat[key] is not None and repeat[key] >= threshold
        for key, threshold in (("activeBlockJaccard", 0.5), ("occupancyOverlap", 0.2), ("energyOverlap", 0.2))
    )
    consensus = activity["r1"] & activity["r2"]
    region_counts = {arm: int(raw_salient[arm][consensus].sum()) for arm in ARMS}
    region_energy = {arm: float(energy[arm][consensus].sum()) for arm in ARMS}
    ref_count = min(region_counts["r1"], region_counts["r2"])
    ref_energy = min(region_energy["r1"], region_energy["r2"])
    if not clearly_active["r1"] and not clearly_active["r2"]:
        verdict = "no_reference_activity"
    elif not consistent:
        verdict = "uncertain_reference_activity"
    elif region_counts["c1"] <= max(1, ref_count * 0.02) and region_energy["c1"] <= ref_energy * 0.05:
        verdict = "candidate_activity_in_different_region" if clearly_active["c1"] else "candidate_stationary_in_reference_region"
    else:
        verdict = "activity_observed"
    return {"schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
            "calibration": "uncalibrated", "verdict": verdict,
            "limitations": "Spatial activity only; no trajectory, timing, appearance or fidelity acceptance. Caller must qualify consecutive timestamps. SSIM is unchanged.",
            "options": {"gridRows": rows, "gridColumns": columns, "salientChannelDelta": 8,
                        "blockMinPixels": 2, "blockMinFraction": 0.0005, "clearMinPixels": 8,
                        "clearMinFraction": 0.0001, "referenceJaccardMin": 0.5,
                        "referenceOccupancyOverlapMin": 0.2, "referenceEnergyOverlapMin": 0.2,
                        "stationaryCountRatioMax": 0.02, "stationaryEnergyRatioMax": 0.05},
            "viewport": {"width": width, "height": height}, "visits": summaries, "comparisons": comparisons,
            "referenceActivityConsistent": consistent,
            "referenceConsensus": {"blocks": [int(v) for v in np.flatnonzero(consensus)],
                                   "salientPixels": region_counts, "summedBlockEnergy": region_energy}}
