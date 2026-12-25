"""Discrete transitions retain observation brackets and reference uncertainty."""
from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/visual-debug/scripts/compare-state-events.mjs'


def rows(*points: tuple[int | float, str]) -> list[dict[str, Any]]:
    return [{'ms': ms, 'state': state} for ms, state in points]


def evidence() -> dict[str, Any]:
    track = rows((0, 'a'), (100, 'a'), (200, 'b'), (300, 'b'), (400, 'a'), (500, 'a'))
    return {'reference': track, 'repeat': copy.deepcopy(track), 'candidate': copy.deepcopy(track)}


def invoke(data: object, path: Path | None = None) -> tuple[int, dict[str, Any]]:
    text = json.dumps(data)
    if path:
        path.write_text(text)
    result = subprocess.run(
        ['node', str(SCRIPT), str(path) if path else '-'],
        input=None if path else text, text=True, capture_output=True, timeout=10,
    )
    assert not result.stderr
    report = json.loads(result.stdout)
    assert report['diagnosticOnly'] is True and report['acceptanceEligible'] is False
    return result.returncode, report


def test_identical_records_preserve_brackets_and_do_not_certify(tmp_path: Path) -> None:
    code, report = invoke(evidence(), tmp_path / 'input.json')
    assert code == 0 and report['status'] == 'consistent-observations'
    event = report['events'][0]
    assert event['reference'] == {
        'from': 'a', 'to': 'b', 'lowerMs': 100, 'upperMs': 200,
        'lowerInclusive': False, 'upperInclusive': True,
    }
    assert report['recordings']['reference']['sequence'] == ['a', 'b', 'a']
    assert event['timing'] == 'overlapping-observations'
    assert 'unobserved-switches-between-samples' in report['limitations']


@pytest.mark.parametrize(('points', 'timing'), [
    ([(0, 'a'), (200, 'a'), (250, 'b'), (300, 'b'), (400, 'a'), (500, 'a')], 'later'),
    ([(0, 'a'), (20, 'a'), (100, 'b'), (300, 'b'), (400, 'a'), (500, 'a')], 'earlier'),
])
def test_touching_open_left_boundaries_are_a_measured_difference(
    points: list[tuple[int, str]], timing: str,
) -> None:
    data = evidence()
    data['candidate'] = rows(*points)
    code, report = invoke(data)
    assert code == 2 and report['status'] == 'observed-difference'
    assert report['events'][0]['timing'] == timing
    assert report['events'][0]['offsetBoundsMs']['lowerInclusive'] is False


def test_different_cadence_has_no_timestamp_matching_or_interpolation() -> None:
    data = evidence()
    data['repeat'] = rows((0, 'a'), (110, 'a'), (170, 'b'), (320, 'b'), (390, 'a'), (500, 'a'))
    data['candidate'] = rows((0, 'a'), (140, 'a'), (180, 'b'), (330, 'b'), (380, 'a'), (500, 'a'))
    code, report = invoke(data)
    assert code == 0
    assert report['events'][0]['candidate']['lowerMs'] == 140
    assert report['events'][0]['offsetBoundsMs'] == {
        'lower': -60, 'upper': 80, 'lowerInclusive': False, 'upperInclusive': False,
    }


def test_disjoint_reference_timing_stays_inconclusive() -> None:
    data = evidence()
    data['repeat'] = rows((0, 'a'), (220, 'a'), (250, 'b'), (300, 'b'), (400, 'a'), (500, 'a'))
    data['candidate'] = rows((0, 'a'), (270, 'a'), (280, 'b'), (300, 'b'), (400, 'a'), (500, 'a'))
    code, report = invoke(data)
    assert code == 3 and report['status'] == 'inconclusive'
    assert 'reference-timing-unstable' in report['reasons']
    assert 'observed-transition-timing' in report['differences']


def test_candidate_bracket_overlapping_only_one_reference_is_ambiguous() -> None:
    data = evidence()
    data['repeat'][1]['ms'] = 150
    data['candidate'][1]['ms'] = 90
    data['candidate'][2]['ms'] = 120
    code, report = invoke(data)
    assert code == 3
    assert report['events'][0]['timing'] == 'ambiguous'


@pytest.mark.parametrize('arm', ['reference', 'candidate'])
@pytest.mark.parametrize('extra', [False, True])
def test_missing_and_extra_states_preserve_reference_stability(arm: str, extra: bool) -> None:
    data = evidence()
    data[arm] = rows((0, 'a'), (100, 'b' if extra else 'a'), (200, 'c' if extra else 'a'), (500, 'a'))
    code, report = invoke(data)
    if arm == 'reference':
        assert code == 3 and 'reference-sequence-unstable' in report['reasons']
    else:
        assert code == 2 and 'observed-state-sequence' in report['differences']
        assert all('candidate' not in event for event in report['events'])


@pytest.mark.parametrize('change', ['start', 'end', 'single', 'all-start-late'])
def test_partial_windows_remain_unresolved(change: str) -> None:
    data = evidence()
    if change == 'start':
        data['candidate'] = data['candidate'][1:]
    elif change == 'end':
        data['candidate'] = data['candidate'][:-1]
    elif change == 'all-start-late':
        data = {k: v[1:] for k, v in data.items()}
    else:
        data['candidate'] = rows((0, 'a'))
    code, report = invoke(data)
    assert code == 3 and report['reasons']


@pytest.mark.parametrize(('key', 'value'), [
    ('ms', None), ('ms', True), ('ms', '100'), ('ms', -1), ('ms', 0),
    ('state', None), ('state', 7), ('state', ''), ('state', ' '),
    ('gapBefore', True), ('reason', 'missing'), ('extra', 0),
])
def test_malformed_or_gapped_observations_are_rejected(key: str, value: object) -> None:
    data = evidence()
    data['candidate'][1][key] = value
    code, report = invoke(data)
    assert code == 1 and report['status'] == 'invalid'


@pytest.mark.parametrize('data', [None, [], {}, {'reference': []}, {'reference': [], 'repeat': [], 'candidate': []}])
def test_invalid_document_is_rejected(data: object) -> None:
    assert invoke(data)[0] == 1


def test_nonfinite_timestamps_fail_without_coercion() -> None:
    data = evidence()
    data['reference'][1]['ms'] = float('inf')
    assert invoke(data)[0] == 1


def test_stationary_observations_keep_unmeasured_motion_visible() -> None:
    data = {arm: rows((0, 'still'), (500, 'still')) for arm in ('reference', 'repeat', 'candidate')}
    code, report = invoke(data)
    assert code == 0 and report['events'] == []
    assert 'motion-between-states-unmeasured' in report['limitations']


@pytest.mark.parametrize('args', [[], ['--unknown'], ['-', 'extra']])
def test_invalid_json_and_arguments_return_a_structured_failure(args: list[str]) -> None:
    result = subprocess.run(
        ['node', str(SCRIPT), *args], input='not json', text=True,
        capture_output=True, timeout=10,
    )
    assert result.returncode == 1 and not result.stderr
    report = json.loads(result.stdout)
    assert report['status'] == 'invalid' and report['acceptanceEligible'] is False


def test_unknown_top_level_field_does_not_override_verdict() -> None:
    data = evidence()
    data['accepted'] = True
    assert invoke(data)[0] == 1
