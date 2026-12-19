"""Quantified controls for diagnostic inverse spring inference."""
from __future__ import annotations

import math
import random
from typing import Any

import pytest

from ui_clone.fast.spring_fit import infer_spring


def spring(*, nonuniform: bool = False, quantum: float = 0, direction: int = 1) -> list[dict[str, Any]]:
    times = [0.0]
    while times[-1] < 4000:
        times.append(times[-1] + (13 + len(times) % 9 if nonuniform else 1000 / 60))
    alpha, beta = 1.68, math.sqrt(14 ** 2 - 1.68 ** 2)
    rows = []
    for ms in times:
        t = ms / 1000
        px = 17 + direction * 120 * (1 - math.exp(-alpha * t) * (
            math.cos(beta * t) + alpha / beta * math.sin(beta * t)))
        if quantum:
            px = round(px / quantum) * quantum
        rows.append(dict(ms=ms, px=px, reason=None))
    return rows


@pytest.mark.parametrize(('nonuniform', 'quantum', 'direction'), [
    (False, 0, 1), (True, 0, -1), (False, 0.25, 1), (True, 0.25, -1),
])
def test_recovers_parameters_on_actual_timestamps(nonuniform: bool, quantum: float, direction: int) -> None:
    result = infer_spring(spring(nonuniform=nonuniform, quantum=quantum, direction=direction))
    assert result is not None
    assert result['omegaNPerSecond'] == pytest.approx(14, rel=0.003)
    assert result['dampingRatio'] == pytest.approx(0.12, rel=0.006)
    assert result['stiffnessPerUnitMass'] == pytest.approx(196, rel=0.006)
    assert result['dampingPerUnitMass'] == pytest.approx(3.36, rel=0.006)
    assert result['displacementPx'] == pytest.approx(direction * 120, abs=0.15)
    assert result['initialPx'] == pytest.approx(17, abs=0.1)
    assert result['rmsePx'] < (0.08 if quantum else 0.0001)
    assert result['maxResidualPx'] < (0.16 if quantum else 0.001)
    assert result['acceptanceEligible'] is False
    assert result['diagnosticOnly'] is True
    assert 'mass' not in result


@pytest.mark.parametrize('defect', [
    'monotone', 'single-overshoot', 'weak', 'noise', 'incomplete', 'gap',
    'nonfinite', 'reason', 'shift', 'duplicate', 'boolean', 'velocity', 'mixed', 'delay',
])
def test_rejects_unjustified_inference(defect: str) -> None:
    rows = spring()
    rng = random.Random(123)
    if defect == 'monotone':
        for row in rows:
            row['px'] = 120 * (1 - math.exp(-row['ms'] / 500))
    elif defect == 'single-overshoot':
        for row in rows:
            t = row['ms'] / 1000
            row['px'] = 120 * (1 - math.exp(-6 * t) * (math.cos(8 * t) + 0.75 * math.sin(8 * t)))
    elif defect == 'weak':
        for row in rows:
            row['px'] /= 100
    elif defect == 'noise':
        for row in rows:
            row['px'] += rng.uniform(-1.5, 1.5)
    elif defect == 'incomplete':
        rows = rows[:90]
    elif defect == 'gap':
        del rows[15:25]
    elif defect == 'nonfinite':
        rows[20]['px'] = math.nan
    elif defect == 'reason':
        rows[10]['reason'] = 'unmeasured'
    elif defect == 'shift':
        for row in rows:
            row['ms'] += 5
    elif defect == 'duplicate':
        rows[10]['ms'] = rows[9]['ms']
    elif defect == 'boolean':
        rows[10]['px'] = True
    elif defect == 'velocity':
        for row in rows:
            t = row['ms'] / 1000
            row['px'] += 40 * math.exp(-1.68 * t) * math.sin(13.9 * t)
    elif defect == 'delay':
        rows = [dict(ms=i * 1000 / 60, px=17, reason=None) for i in range(12)] + [
            dict(row, ms=row['ms'] + 200) for row in rows]
    elif defect == 'mixed':
        for row in rows:
            t = row['ms'] / 1000
            row['px'] += 15 * math.exp(-1.6 * t) * math.sin(20 * t)
    assert infer_spring(rows) is None


def test_rejects_sparse_aliased_and_malformed_input() -> None:
    assert infer_spring([]) is None
    assert infer_spring(spring()[::4]) is None
    assert infer_spring([dict(ms=i, px=0, reason=None) for i in range(5000)]) is None
    assert infer_spring([dict(ms=i, reason=None) for i in range(50)]) is None


def test_extreme_values_and_unobserved_displacements_are_rejected() -> None:
    rows = spring()
    rows[5]['px'] = 10 ** 1000
    assert infer_spring(rows) is None
    rows = spring()
    rows[5]['ms'] = math.inf
    assert infer_spring(rows) is None
    rows = spring()
    rows[5]['px'] = '120'
    assert infer_spring(rows) is None


@pytest.mark.parametrize('step', [1, 0.5])
def test_encoded_integer_tracking_needs_a_supported_quantization_step(step: float) -> None:
    rows = spring(quantum=step)
    fit = infer_spring(rows, pixel_step=step)
    assert fit is not None
    assert fit["pixelStepPx"] == step
    assert fit["omegaNPerSecond"] == pytest.approx(14, rel=0.004)
    assert fit["dampingRatio"] == pytest.approx(0.12, abs=0.003)
    assert fit["rmsePx"] < 0.32 * step
    assert fit["acceptanceEligible"] is False
    rows[30]["px"] += 2 * step
    assert infer_spring(rows, pixel_step=step) is None


def test_no_quantization_override_or_tracking_gap() -> None:
    assert infer_spring(spring(), pixel_step=1) is None
    for value in (True, -1, float("nan"), 100):
        assert infer_spring(spring(quantum=1), pixel_step=value) is None
    rows = spring(quantum=1)
    rows[20]["gapBefore"] = True
    assert infer_spring(rows, pixel_step=1) is None
