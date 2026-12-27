"""Native scroll identification never turns interpolation or fitting into acceptance."""
from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.native_scroll import analyze_scroll, scroll_sequence


def sample(reverse: bool = False) -> dict[str, Any]:
    sign = -1 if reverse else 1
    def frame(t: int) -> dict[str, Any]:
        displacement = sign * 900 * (1 - math.exp(-max(0, t) / 120))
        return {'t': t + 10, 'top': -displacement, 'left': 0, 'scroll': 0,
                'transform': f'matrix(1,0,0,1,0,{-displacement})',
                'drivers': [{'key': '0:DIV#rail', 'scrollTop': displacement, 'scrollLeft': 0,
                             'translateX': 0, 'translateY': 0, 'cssTiming': {'transitionDuration': '0s'}}]}
    return {'events': [{'t': 10, 'type': 'wheel', 'trusted': True, 'delta': sign * 900}],
            'problems': [], 'before': frame(0), 'frames': [frame(t) for t in range(20, 2021, 20)]}


def test_virtual_and_nested_response_estimates_and_reversal() -> None:
    forward = analyze_scroll(sample(), 2000)
    reverse = analyze_scroll(sample(True), 2000)
    assert forward['status'] == 'observed'
    assert forward['acceptanceEligible'] is False
    assert forward['observedMechanisms'] == ['nested-native-scroll', 'transform']
    assert forward['channels']['scroll']['parameters']['status'] == 'unidentified'
    parameters = forward['channels']['transformY']['parameters']
    assert parameters['peakSpeedPxPerSecond'] > 6000
    assert parameters['oppositeTravelPx'] == 0
    assert parameters['model']['timeConstantMs'] == pytest.approx(120, rel=.005)
    assert parameters['model']['sourceParameterIdentified'] is False
    assert reverse['channels']['transformY']['observedDelta'] > 899
    assert scroll_sequence([forward, reverse])['reversalStepIndices'] == [1]


@pytest.mark.parametrize('fault', ['gap', 'short', 'untrusted', 'extra', 'driver-change', 'nonfinite', 'truncated'])
def test_parameters_refused_without_complete_continuous_input(fault: str) -> None:
    data = sample()
    if fault == 'gap':
        del data['frames'][2:12]
    elif fault == 'short':
        data['frames'] = data['frames'][:20]
    elif fault == 'untrusted':
        data['events'][0]['trusted'] = False
    elif fault == 'extra':
        data['events'].append(copy.deepcopy(data['events'][0]))
    elif fault == 'driver-change':
        data['frames'][2]['drivers'][0]['key'] = 'other'
    elif fault == 'nonfinite':
        data['frames'][2]['top'] = float('nan')
    else:
        data['frames'][2]['driversTruncated'] = True
    result = analyze_scroll(data, 2000)
    assert result['status'] != 'observed'
    if fault not in ('nonfinite',):
        assert all('parameters' not in channel for channel in result['channels'].values())


def test_unsettled_response_does_not_claim_source_easing() -> None:
    data = sample()
    for index, frame in enumerate(data['frames']):
        frame['top'] = -index * 10
    result = analyze_scroll(data, 2000)
    model = result['channels']['top']['parameters']['model']
    assert model['status'] == 'unidentified'
    assert 'timeConstantMs' not in model


def test_legacy_matrix3d_capture_still_identifies_transform_motion() -> None:
    data = sample()
    for frame in [data['before'], *data['frames']]:
        del frame['drivers']
        frame['transform'] = f"matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,{frame['top']},0,1)"
    result = analyze_scroll(data, 2000)
    assert result['observedMechanisms'] == ['transform']
    assert result['channels']['transformY']['parameters']['model']['status'] == 'estimated'


def test_interpolated_points_do_not_invent_early_fit_evidence() -> None:
    data = sample()
    data['frames'] = data['frames'][3::4]
    result = analyze_scroll(data, 1900)
    assert result['status'] == 'observed'
    assert result['channels']['transformY']['parameters']['model']['status'] == 'unidentified'


def test_scroll_diagnostics_integrate_without_changing_existing_status(tmp_path: Path) -> None:
    from test_native_trace import fixture

    from ui_clone.fast.native_trace import summarize

    plan, rows = fixture(tmp_path)
    report = summarize(plan, rows)
    assert report['status'] == 'recorded'
    assert report['acceptanceEligible'] is False
    assert report['steps'][0]['scrollMotion']['a']['status'] == 'observed'
    assert report['scrollSequence']['a']['reverseInputObserved'] is False


def test_explicit_none_transform_is_zero_but_missing_transform_is_unknown() -> None:
    data = sample()
    data['before']['transform'] = 'none'
    result = analyze_scroll(data, 2000)
    assert result['status'] == 'observed'
    assert result['channels']['transformY']['parameters']['from'] == 0
    assert result['channels']['transformY']['observedDelta'] < -899
    del data['before']['transform']
    result = analyze_scroll(data, 2000)
    assert result['status'] == 'incomplete'
    assert 'transformY' not in result['channels']


@pytest.mark.parametrize('delta', [None, True, False, 0, float('nan'), float('inf'), '200'])
def test_invalid_wheel_delta_does_not_claim_forward_direction(delta: Any) -> None:
    data = sample()
    data['events'][0]['delta'] = delta
    result = analyze_scroll(data, 2000)
    assert result['inputDirection'] == 'unknown'
    assert result['status'] == 'unidentified'
    assert not result['channels']


@pytest.mark.parametrize('drivers', [None, {}, [None], [{}], [{'key': 3}],
                                    [{'key': 'x', 'scrollTop': True}], [{'key': 'x', 'scrollTop': '1'}],
                                    [{'key': 'x'}, {'key': 'x'}]])
def test_malformed_drivers_refuse_models_without_raising(drivers: Any) -> None:
    data = sample()
    data['frames'][0]['drivers'] = drivers
    result = analyze_scroll(data, 2000)
    assert result['status'] == 'incomplete'
    assert not result['channels']


def test_interpolated_endpoint_is_not_a_third_actual_tail_sample() -> None:
    data = sample()
    data['frames'] = [f for f in data['frames'] if f['t'] - 10 <= 1780 or f['t'] - 10 in (1880, 1980, 2020)]
    result = analyze_scroll(data, 2000)
    parameters = result['channels']['transformY']['parameters']
    assert parameters['endpointInterpolated'] is True
    assert parameters['endpointSettled'] is False
    assert parameters['model']['status'] == 'unidentified'


def test_gap_spanning_delivery_also_refuses_parameter_fit() -> None:
    data = sample()
    data["before"]["t"] = -80
    result = analyze_scroll(data, 2000)
    assert result["status"] == "incomplete"
    assert not any("parameters" in ch for ch in result["channels"].values())


def test_reverse_only_is_not_a_reversal() -> None:
    sequence = scroll_sequence([analyze_scroll(sample(True), 2000)])
    assert sequence["reverseInputObserved"] and not sequence["reversalStepIndices"]


@pytest.mark.parametrize("problem", [{"before": None}, {"frames": [None]}, {"events": [None]}])
def test_bad_sample_does_not_abort_optional_diagnostic(problem: dict[str, Any]) -> None:
    assert analyze_scroll({**sample(), **problem}, 2000)["status"] != "observed"


def test_grid_cannot_hide_a_reversal_between_sample_times() -> None:
    data = sample()
    bounce = {**data["frames"][5], "t": 140, "top": -500}
    data["frames"].insert(6, bounce)
    result = analyze_scroll(data, 2000)["channels"]["top"]["parameters"]
    assert result["monotonic"] is False
    assert result["model"]["status"] == "unidentified"
