"""Conservative diagnostic fit of a displaced, zero-velocity spring response."""
from __future__ import annotations

import math
from typing import Any

import numpy as np


def infer_spring(rows: list[dict[str, Any]], *, pixel_step: float = 0.0) -> dict[str, Any] | None:
    """Infer per-unit-mass parameters only when several oscillations constrain them.

    Timestamps are elapsed milliseconds from the recorded displacement. No onset
    offset, initial velocity, or mass is fitted. Absence of a fit is inconclusive.
    """
    if (
        isinstance(pixel_step, bool)
        or not isinstance(pixel_step, int | float)
        or not 0 <= pixel_step <= 10
        or 0 < pixel_step < 0.1
    ):
        return None
    if not isinstance(rows, list) or not 40 <= len(rows) <= 4096:
        return None
    for row in rows:
        if not isinstance(row, dict) or row.get("reason") is not None or row.get("gapBefore"):
            return None
        for key in ("ms", "px"):
            value = row.get(key)
            if isinstance(value, bool) or not isinstance(value, int | float) or abs(value) > 1e9 or not math.isfinite(value):
                return None
    t = np.array([r["ms"] / 1000 for r in rows], dtype=float)
    y = np.array([r["px"] for r in rows], dtype=float)
    gaps = np.diff(t)
    if t[0] != 0 or t[-1] < 0.5 or t[-1] > 30 or np.any(gaps <= 0) or np.max(gaps) > 0.08:
        return None
    amplitude = float(np.ptp(y))
    if pixel_step:
        quantized = (y - y[0]) / pixel_step
        if np.max(np.abs(quantized - np.rint(quantized))) > 1e-5:
            return None
    if amplitude < max(8, 50 * pixel_step):
        return None
    tail = y[t >= t[-1] * 0.85]
    if len(tail) < 6 or float(np.ptp(tail)) > max(0.3, amplitude * 0.006, pixel_step + 1e-8):
        return None
    equilibrium = float(np.mean(tail))
    displacement = equilibrium - float(y[0])
    if abs(displacement) < amplitude * 0.55:
        return None
    # Hysteresis prevents pixel rounding in a settled tail from adding cycles.
    threshold = max(0.25, amplitude * 0.004, pixel_step * 1.1)
    signs = np.where(y - equilibrium > threshold, 1, np.where(y - equilibrium < -threshold, -1, 0))
    crossings: list[float] = []
    previous = 0
    for i, sign in enumerate(signs):
        if not sign:
            continue
        if previous and sign != previous:
            crossings.append(float(t[i]))
        previous = int(sign)
    if len(crossings) < 4:
        return None
    intervals = np.diff(crossings)
    half_period = float(np.median(intervals))
    if half_period <= 0 or np.max(np.abs(intervals - half_period)) > half_period * 0.3:
        return None
    beta_seed = math.pi / half_period
    if np.max(gaps) > (2 * math.pi / beta_seed) / 16:
        return None
    centered = y - np.mean(y)

    def fit(alpha: float, beta: float) -> tuple[float, float, float]:
        if not 0.02 <= alpha <= 40 or not 0.2 <= beta <= 100:
            return math.inf, 0, 0
        basis = 1 - np.exp(-alpha * t) * (np.cos(beta * t) + alpha / beta * np.sin(beta * t))
        centered_basis = basis - np.mean(basis)
        denominator = float(centered_basis @ centered_basis)
        if denominator < 1e-10:
            return math.inf, 0, 0
        distance = float(centered_basis @ centered / denominator)
        initial = float(np.mean(y) - distance * np.mean(basis))
        error = y - initial - distance * basis
        return float(error @ error / len(y)), initial, distance

    # Crossing intervals bound the frequency search. Refine several independent
    # seeds and retain competing minima, rather than selecting a lucky grid cell.
    seeds = []
    for alpha in np.geomspace(0.05, min(30, beta_seed), 24):
        for beta in np.linspace(beta_seed * 0.7, beta_seed * 1.3, 33):
            seeds.append((fit(float(alpha), float(beta))[0], float(alpha), float(beta)))
    minima = []
    for _, alpha, beta in sorted(seeds)[:12]:
        step_a, step_b = alpha * 0.3, beta_seed * 0.04
        score = fit(alpha, beta)[0]
        for _ in range(70):
            options = [(fit(alpha + da * step_a, beta + db * step_b)[0],
                        alpha + da * step_a, beta + db * step_b)
                       for da, db in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1),
                                      (-1, -1), (-1, 1), (1, -1), (1, 1))]
            candidate = min(options)
            if candidate[0] < score:
                score, alpha, beta = candidate
            else:
                step_a *= 0.5
                step_b *= 0.5
            if max(step_a, step_b) < 1e-7:
                break
        minima.append((score, alpha, beta))
    score, alpha, beta = min(minima)
    rmse = math.sqrt(score)
    if rmse > max(0.08, amplitude * 0.0015, pixel_step * 0.32):
        return None
    for other_score, other_a, other_b in minima:
        if (abs(other_a / alpha - 1) > 0.05 or abs(other_b / beta - 1) > 0.05) and (
            other_score <= max(score * 1.25, 0.02 ** 2)
        ):
            return None
    # A ten-percent parameter change must be observably worse than the optimum.
    if any(math.sqrt(fit(a, b)[0]) <= rmse + 0.03 for a, b in (
        (alpha * 0.9, beta), (alpha * 1.1, beta), (alpha, beta * 0.9), (alpha, beta * 1.1)
    )):
        return None
    _, initial, distance = fit(alpha, beta)
    prediction = initial + distance * (1 - np.exp(-alpha * t) * (
        np.cos(beta * t) + alpha / beta * np.sin(beta * t)))
    maximum = float(np.max(np.abs(y - prediction)))
    omega = math.hypot(alpha, beta)
    ratio = alpha / omega
    # Integer template positions incur a half-pixel quantization error. Check
    # both interleaved time series and reject phase-locked residual drift.
    if pixel_step:
        residual = (y - prediction) / pixel_step
        if maximum > 0.65 * pixel_step or rmse > 0.32 * pixel_step:
            return None
        for part in (residual[::2], residual[1::2]):
            if float(np.mean(part ** 2)) > 0.36 ** 2:
                return None
        moving = np.abs(prediction - (initial + distance)) > 2 * pixel_step
        pairs = moving[1:] & moving[:-1]
        left, right = residual[:-1][pairs], residual[1:][pairs]
        if len(left) < 24:
            return None
        if min(np.std(left), np.std(right)) > 0.01 and abs(np.corrcoef(left, right)[0, 1]) > 0.5:
            return None
    if maximum > max(0.3, amplitude * 0.006, pixel_step * 0.65) or abs(initial - y[0]) > max(0.2, amplitude * 0.003, pixel_step * 0.55):
        return None
    if math.exp(-alpha * t[-1]) > 0.005 or not 0.025 <= ratio <= 0.65:
        return None
    return {
        "pixelStepPx": pixel_step,
        "model": "underdamped-zero-velocity-step", "diagnosticOnly": True,
        "acceptanceEligible": False, "omegaNPerSecond": omega, "dampingRatio": ratio,
        "stiffnessPerUnitMass": omega ** 2, "dampingPerUnitMass": 2 * alpha,
        "dampedFrequencyPerSecond": beta, "decayPerSecond": alpha,
        "initialPx": initial, "equilibriumPx": initial + distance,
        "displacementPx": distance, "rmsePx": rmse, "maxResidualPx": maximum,
        "sampleCount": len(rows), "durationMs": float(t[-1] * 1000),
        "parameterUnits": {"omegaNPerSecond": "rad/s", "dampedFrequencyPerSecond": "rad/s",
                           "decayPerSecond": "1/s", "stiffnessPerUnitMass": "1/s^2",
                           "dampingPerUnitMass": "1/s"},
        "assumptions": ["Elapsed time starts at the displacement with zero initial velocity.",
                        "One linear underdamped degree of freedom with constant equilibrium.",
                        "Observed pixels are proportional to that degree of freedom."],
        "limitations": ["Mass is unknown. Stiffness and damping are per unit mass.",
                        "Matching samples do not identify the implementation or prove physical dynamics.",
                        "No onset shift, external forcing, coupled motion or initial velocity is fitted.",
                        "Conservative bounded numerical search does not prove global uniqueness.",
                        "Unobserved between-frame motion and frequency aliases cannot be excluded."],
    }
