"""Observed scroll driver channels and conservative response parameter estimates.

Fits describe sampled responses, never original library settings or QA acceptance.
"""
from __future__ import annotations

import math
from typing import Any, TypeGuard

import numpy as np

Row = dict[str, Any]


def _number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _channels(frame: Row) -> dict[str, float]:
    channels = {key: float(frame[key]) for key in ('top', 'left', 'scroll') if _number(frame.get(key))}
    transform = frame.get('transform')
    if transform == 'none':
        channels.update(transformX=0.0, transformY=0.0)
    elif isinstance(transform, str) and transform.startswith(('matrix(', 'matrix3d(')) and transform.endswith(')'):
        numbers = [float(v) for v in transform.partition('(')[2][:-1].split(',')]
        if len(numbers) == (16 if transform.startswith('matrix3d(') else 6):
            x, y = (numbers[4:6] if len(numbers) == 6 else numbers[12:14])
            channels.update(transformX=x, transformY=y)
    drivers = frame.get('drivers', [])
    if not isinstance(drivers, list) or len(drivers) > 32:
        raise ValueError('invalid or oversized driver list')
    seen: set[str] = set()
    for driver in drivers:
        if not isinstance(driver, dict) or not isinstance(driver.get('key'), str) or not driver['key'] or driver['key'] in seen:
            raise ValueError('invalid or duplicate driver identity')
        seen.add(driver['key'])
        for field in ('scrollTop', 'scrollLeft', 'translateX', 'translateY'):
            if driver.get('isDocument') and field.startswith('scroll'):
                continue
            value = driver.get(field)
            if value is not None and not _number(value):
                raise ValueError('invalid driver measurement')
            if _number(value):
                channels[f"driver:{driver['key']}:{field}"] = float(value)
    return channels


def _parameters(times: np.ndarray, values: np.ndarray, duration: float) -> Row:
    endpoint = float(np.interp(duration, times, values))
    delta = endpoint - float(values[0])
    result: Row = {'status': 'unidentified', 'delta': delta, 'from': float(values[0]), 'to': endpoint,
                   'endpointInterpolated': not bool(np.any(times == duration))}
    if abs(delta) < 0.5:
        result['reason'] = 'stationary or subpixel endpoint; no response model identified'
        return result
    grid = np.append(np.arange(0, duration, 20), duration)
    curve = np.interp(grid, times, values)
    progress = (curve - curve[0]) / delta
    speed = np.diff(curve) / np.diff(grid) * 1000
    # A short reversal between grid ticks is still evidence against monotonicity.
    actual_path = np.append(values[times < duration], endpoint)
    result.update(status='observed', peakSpeedPxPerSecond=float(np.max(np.abs(speed))),
                  averageSpeedPxPerSecond=delta / duration * 1000,
                  progressAtQuarters=np.interp(np.array([.25, .5, .75]) * duration, grid, progress).tolist(),
                  firstCrossingMs={str(level): int(grid[np.flatnonzero(progress >= level / 100)[0]]) for level in (10, 50, 90)},
                  oppositeTravelPx=float(np.sum(np.maximum(-np.diff(actual_path) * np.sign(delta), 0))))
    # A first-order fit needs a stationary tail and monotonic response. Never infer an endpoint through a gap.
    tolerance = max(.5, abs(delta) * .01)
    actual = times <= duration
    fit_times, fit_values = times[actual], values[actual]
    tail = fit_values[fit_times >= duration - 200]
    settled = len(tail) >= 3 and float(np.ptp(tail)) <= tolerance
    monotonic = result['oppositeTravelPx'] <= tolerance and float(np.max((actual_path - values[0]) / delta)) <= 1.02
    result['endpointSettled'] = bool(settled)
    result['monotonic'] = bool(monotonic)
    result['model'] = {'status': 'unidentified', 'reason': 'requires settled monotonic response and sufficient interior samples'}
    if not settled or not monotonic:
        return result
    # Fit actual observations, not the interpolated 20 ms grid. Sparse early samples cannot identify damping.
    remaining = 1 - (fit_values - values[0]) / delta
    selected = (remaining > .05) & (remaining < .9)
    early = fit_times[fit_times <= min(duration, 600)]
    if np.count_nonzero(selected) < 6 or len(early) < 7 or np.max(np.diff(early)) > 50:
        return result
    x, y = fit_times[selected], np.log(remaining[selected])
    slope, intercept = np.polyfit(x, y, 1)
    if slope >= 0:
        return result
    prediction = slope * x + intercept
    variance = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1 - float(np.sum((y - prediction) ** 2)) / variance if variance > 0 else 0
    rmse = float(np.sqrt(np.mean((remaining[selected] - np.exp(prediction)) ** 2)))
    if r2 >= .98 and rmse <= .03:
        result['model'] = {'status': 'estimated', 'family': 'first-order exponential response',
                           'timeConstantMs': float(-1 / slope), 'logResidualR2': r2,
                           'normalizedResidualRmse': rmse, 'distinctFitSamples': int(np.count_nonzero(selected)),
                           'sourceParameterIdentified': False}
    return result


def pre_input_frame(step: Row) -> Row:
    """Only use same-tick frames known to have preceded the event.

    The initial read happens before dispatch. Older recordings lack a frame
    counter and may already show native scroll at the delivery timestamp.
    """
    event = step["events"][0]
    onset, count = event["t"], event.get("framesBefore")
    recorded = type(count) is int and 0 <= count <= len(step["frames"])
    prior: Row = step["before"]
    for index, frame in enumerate(step["frames"]):
        if frame["t"] < onset or (frame["t"] == onset and recorded and index < count):
            if frame["t"] >= prior["t"]:
                prior = frame
    return prior


def analyze_scroll(step: Row, duration: int) -> Row:
    """Keep direct observations on invalid samples, but refuse timing/model estimates."""
    result: Row = {'diagnosticOnly': True, 'acceptanceEligible': False, 'status': 'unidentified', 'channels': {},
                   'limits': 'Geometry/transform responses may include autonomous motion. Estimated models are not extracted source settings.'}
    events = step.get('events', [])
    if not isinstance(events, list) or len(events) != 1 or not isinstance(events[0], dict) or events[0].get('trusted') is not True or events[0].get('type') != 'wheel':
        result['reason'] = 'one trusted wheel event required'
        return result
    delta = events[0].get('delta')
    result.update(inputDelta=delta, inputDirection='unknown')
    if not _number(delta) or delta == 0:
        result['reason'] = 'finite nonzero numeric wheel delta required'
        return result
    result['inputDirection'] = 'reverse' if delta < 0 else 'forward'
    onset = events[0].get('t')
    if (not _number(onset) or not _number(duration) or duration <= 0
            or not isinstance(step.get('frames'), list)
            or any(not isinstance(f, dict) or not _number(f.get('t')) for f in [step.get('before'), *step['frames']])):
        result.update(status='incomplete', reason='missing or invalid timing samples')
        return result
    before = pre_input_frame(step)
    if before['t'] > onset:
        result['reason'] = 'no pre-input observation'
        return result
    after = [frame for frame in step['frames'] if frame['t'] > onset]
    frames = [before, *after]
    try:
        mapped = [_channels(frame) for frame in frames]
    except (ValueError, TypeError) as exc:
        result.update(status='incomplete', reason=str(exc))
        return result
    result['observedDriverStyles'] = before.get('drivers', [])
    times = np.asarray([0, *(frame['t'] - onset for frame in after)], dtype=float)
    valid = (len(times) >= 3 and np.isfinite(times).all() and 0 <= onset - before['t'] <= 100
             and after[0]['t'] - before['t'] <= 100 and events[0].get('mode', 0) == 0
             and times[-1] >= duration and np.all(np.diff(times) > 0) and np.max(np.diff(times)) <= 100
             and all(set(frame) == set(mapped[0]) for frame in mapped)
             and all(math.isfinite(value) for frame in mapped for value in frame.values())
             and not step.get('problems') and not any(frame.get('driversTruncated') for frame in frames))
    result['status'] = 'observed' if valid else 'incomplete'
    if not valid:
        result['reason'] = 'input problems, truncated driver chain, incomplete window or frame gap over 100 ms; no model fit'
    keys = set.intersection(*(set(frame) for frame in mapped))
    for key in sorted(keys):
        values = np.asarray([frame[key] for frame in mapped], dtype=float)
        if not np.isfinite(values).all():
            result['status'] = 'incomplete'
            result['reason'] = 'nonfinite channel; no attribution'
            continue
        if float(np.ptp(values)) < .5 and key not in ('top', 'scroll', 'transformY'):
            continue
        info: Row = {'observedDelta': float(values[-1] - values[0]), 'observedRange': float(np.ptp(values)),
                     'samples': len(values), 'lastObservedMs': float(times[-1])}
        if valid:
            info['parameters'] = _parameters(times, values, duration)
            if isinstance(delta, int | float) and delta and math.isfinite(delta):
                info['observedResponsePerWheelPx'] = info['parameters']['delta'] / delta
        result['channels'][key] = info
    moving = [key for key, value in result['channels'].items() if value['observedRange'] >= .5]
    result['observedMechanisms'] = (["window-scroll"] if 'scroll' in moving else []) + (
        ['nested-native-scroll'] if any(key.startswith('driver:') and ':scroll' in key for key in moving) else []) + (
        ['transform'] if any('transform' in key or ':translate' in key for key in moving) else [])
    if not result['observedMechanisms'] and any(key in moving for key in ('top', 'left')):
        result['observedMechanisms'] = ['box-motion-with-unidentified-driver']
    return result


def scroll_sequence(steps: list[Row]) -> Row:
    """Describe actual signed inputs, including reversals; never manufacture missing coverage."""
    inputs = [step.get('inputDelta') for step in steps]
    reversals = [i for i, (left, right) in enumerate(zip(inputs, inputs[1:], strict=False), start=1)
                 if _number(left) and _number(right) and left * right < 0]
    return {'diagnosticOnly': True, 'inputDeltas': inputs, 'reversalStepIndices': reversals,
            'reverseInputObserved': any(_number(v) and v < 0 for v in inputs), 'status': 'observed' if steps and all(step['status'] == 'observed' for step in steps) else 'incomplete'}
