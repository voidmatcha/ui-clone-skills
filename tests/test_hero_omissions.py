"""Controls for omissions that page-wide settled screenshot scores can hide."""
from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]


def detect(report: dict[str, Any]) -> dict[str, Any]:
    source = """
import {detectHeroOmissions} from './scripts/extract/hero-omissions.mjs';
import fs from 'node:fs';
(() => { console.log(JSON.stringify(detectHeroOmissions(JSON.parse(fs.readFileSync(0,'utf8'))))); })();
"""
    result = subprocess.run(
        ['node', '--input-type=module', '-e', source], input=json.dumps(report),
        cwd=ROOT, text=True, capture_output=True, timeout=15, check=True,
    )
    return cast(dict[str, Any], json.loads(result.stdout))


def trace(distance: float = 80, *, other_motion: bool = False) -> dict[str, Any]:
    rows = []
    for ms in range(0, 941, 20):
        progress = min(1, max(0, (ms - 100) / 400))
        rows.append(dict(ms=ms, elapsedMs=1, hidden=False, targets=[dict(
            count=1, identity=1, visible=True, x=distance * progress,
            y=30 * progress if other_motion else 0, w=120, h=50, opacity=1,
            vectorEpoch=0, clip='none', transform='none',
        )]))
    return dict(done=True, issues=[], maxGapMs=20, preDclSamples=[], samples=rows,
                cssEvents=[], cssEventsTruncated=False, preDclTruncated=False)


def report(candidate: dict[str, Any] | None = None) -> dict[str, Any]:
    return dict(schemaVersion=2, durationMs=900, selectors=['.hero'],
                runs=dict(r1=trace(), c1=candidate or trace(), r2=trace()))


def test_detects_missing_property_despite_other_movement_and_equal_final_pose() -> None:
    candidate = trace(0, other_motion=True)
    for row in candidate['samples']:
        row['targets'][0]['x'] = 80
    data = report(candidate)
    for key in ('r1', 'r2'):
        data['runs'][key]['cssEvents'] = [
            dict(indices=[0], type='transitionstart', name='transform', ms=100),
            dict(indices=[0], type='transitionend', name='transform', ms=500),
        ]
    result = detect(data)
    assert result['status'] == 'suspected-omission'
    assert result['acceptanceEligible'] is False
    assert result['diagnosticOnly'] is True
    assert len(result['findings']) == 1
    finding = result['findings'][0]
    assert finding['kind'] == 'stationary-property'
    assert finding['property'] == 'x'
    assert finding['candidate']['last'] == finding['reference'][0]['last'] == 80


@pytest.mark.parametrize(('distance', 'kind'), [(-80, 'opposite-direction'), (20, 'different-amplitude'), (200, 'different-amplitude')])
def test_detects_direction_and_scale_errors(distance: float, kind: str) -> None:
    result = detect(report(trace(distance)))
    assert result['findings'][0]['kind'] == kind
    assert result['findings'][0]['property'] == 'x'


@pytest.mark.parametrize('defect', ['gap', 'late', 'missing', 'duplicate', 'replacement', 'hidden', 'truncated', 'interrupted', 'ongoing', 'cancelled'])
def test_uncertain_observations_remain_unresolved(defect: str) -> None:
    data = report(trace(0))
    candidate = data['runs']['c1']
    if defect == 'gap':
        candidate['maxGapMs'] = 120
    elif defect == 'late':
        candidate['samples'] = candidate['samples'][8:]
    elif defect in ('missing', 'duplicate'):
        candidate['samples'][5]['targets'][0]['count'] = 0 if defect == 'missing' else 2
    elif defect == 'replacement':
        candidate['samples'][5]['targets'][0]['identity'] = 2
    elif defect == 'hidden':
        candidate['samples'][5]['hidden'] = True
    elif defect == 'truncated':
        candidate['preDclTruncated'] = True
    elif defect == 'interrupted':
        candidate['issues'] = ['navigation']
    elif defect == 'ongoing':
        for row in candidate['samples']:
            row['targets'][0]['x'] = row['ms'] / 10
    elif defect == 'cancelled':
        candidate['cssEvents'] = [dict(indices=[0], type='transitioncancel')]
    result = detect(data)
    assert result['status'] == 'unresolved'
    assert not result['findings']
    assert result['unresolved']


def test_reference_variation_does_not_prove_an_omission() -> None:
    data = report(trace(0))
    data['runs']['r2'] = trace(0)
    result = detect(data)
    assert result['status'] == 'unresolved'
    assert not result['findings']


@pytest.mark.parametrize('variation', ['opposite', 'round-trip'])
@pytest.mark.parametrize('candidate_distance', [0, 120])
def test_equal_reference_amplitudes_with_different_travel_remain_unresolved(
    variation: str, candidate_distance: float,
) -> None:
    data = report(trace(candidate_distance))
    data['runs']['r1'] = trace(120)
    data['runs']['r2'] = trace(-120 if variation == 'opposite' else 120)
    if variation == 'round-trip':
        for row in data['runs']['r2']['samples']:
            ms = row['ms']
            row['targets'][0]['x'] = 120 * max(0, 1 - abs(ms - 300) / 200)
    result = detect(data)
    assert result['status'] == 'unresolved'
    assert result['findings'] == []
    assert dict(selector='.hero', property='x', reason='reference-varies') in result['unresolved']


def test_css_only_entrance_and_matching_trace_do_not_claim_success() -> None:
    quiet = report(trace(0))
    quiet['runs']['r1'] = trace(0)
    quiet['runs']['r2'] = trace(0)
    result = detect(quiet)
    assert result['status'] == 'no-omission-observed'
    with_css = copy.deepcopy(quiet)
    for arm in ('r1', 'r2'):
        with_css['runs'][arm]['cssEvents'] = [dict(indices=[0], type='animationstart')]
    result = detect(with_css)
    assert result['status'] == 'unresolved'
    assert result['unresolved'][0]['reason'] == 'css-or-transform-requires-pixel-verification'
    assert detect(report())['status'] == 'no-omission-observed'


def test_invalid_report_remains_unresolved() -> None:
    assert detect({})['status'] == 'unresolved'


def test_bad_visit_shape_and_selector_identity_fail_closed() -> None:
    data = report()
    data['runs']['r1']['samples'] = None
    assert detect(data)['status'] == 'unresolved'
    data = report()
    data['selectors'] = ['.hero', '.hero']
    assert detect(data)['unresolved'] == [dict(reason='invalid-report')]


def test_half_progress_reports_easing_difference_without_changing_status() -> None:
    data = report()
    for row in data['runs']['c1']['samples']:
        progress = min(1, max(0, (row['ms'] - 100) / 400))
        row['targets'][0]['x'] = 80 * progress ** 3
    result = detect(data)
    assert result['status'] == 'no-omission-observed'
    assert result['findings'] == result['unresolved'] == []
    half, = result['halfProgress']
    assert half['issue'] is None
    assert half['visits']['r1']['intervalMs'] == [280, 301]
    assert half['visits']['c1']['intervalMs'] == [400, 421]
    assert half['candidateDeltaMs'] == dict(r1=[99, 141], r2=[99, 141])
    assert half['reference']['intervalSpreadMs'] == 21
    assert half['reference']['separationMs'] == 0


@pytest.mark.parametrize('direction', [-1, 1])
def test_half_progress_uses_each_visits_own_endpoints(direction: int) -> None:
    data = report(trace(40 * direction))
    data['runs']['r1'] = trace(80 * direction)
    data['runs']['r2'] = trace(120 * direction)
    result = detect(data)
    half, = result['halfProgress']
    assert half['issue'] is None
    assert half['candidateDeltaMs'] == dict(r1=[-21, 21], r2=[-21, 21])


@pytest.mark.parametrize('defect', ['round-trip', 'reverse', 'noise', 'censored', 'gap'])
def test_half_progress_withholds_comparisons_for_uncertain_traces(defect: str) -> None:
    data = report()
    candidate = data['runs']['c1']
    if defect == 'reverse':
        data['runs']['r2'] = trace(-80)
    elif defect == 'round-trip':
        for row in candidate['samples']:
            row['targets'][0]['x'] = 80 * max(0, 1 - abs(row['ms'] - 300) / 200)
    elif defect == 'noise':
        candidate['samples'][12]['targets'][0]['x'] -= 10
    elif defect == 'censored':
        for row in candidate['samples']:
            row['targets'][0]['x'] = 80 * min(1, row['ms'] / 500)
    else:
        candidate['maxGapMs'] = 120
    result = detect(data)
    if defect == 'gap':
        assert result['halfProgress'] == []
        return
    half, = result['halfProgress']
    assert half['issue']
    assert half['candidateDeltaMs'] is None


def test_half_progress_keeps_reference_time_variation_visible() -> None:
    data = report()
    for row in data['runs']['r2']['samples']:
        progress = min(1, max(0, (row['ms'] - 200) / 400))
        row['targets'][0]['x'] = 80 * progress
    half, = detect(data)['halfProgress']
    assert half['reference']['envelopeMs'] == [280, 401]
    assert half['reference']['intervalSpreadMs'] == 121
    assert half['reference']['separationMs'] == 79
    assert half['candidateDeltaMs'] == dict(r1=[-21, 21], r2=[-121, -79])


def test_half_progress_excludes_vector_epoch() -> None:
    data = report()
    for run in data['runs'].values():
        for row in run['samples']:
            row['targets'][0]['vectorEpoch'] = int(row['targets'][0]['x'])
            row['targets'][0]['x'] = 0
    assert detect(data)['halfProgress'] == []


def _step(run: dict[str, Any], at: int, with_fonts: bool) -> None:
    for row in run['samples']:
        row['targets'][0]['x'] = 80 if row['ms'] >= at else 0
        row['fonts'] = 'loading' if with_fonts and row['ms'] < at else 'loaded'


def test_same_endpoints_with_a_jump_do_not_hide_missing_ramp() -> None:
    data = report()
    _step(data['runs']['c1'], 300, True)
    out = detect(data)
    assert out['status'] == 'suspected-omission' and not out['acceptanceEligible']
    issue, = out['findings']
    assert issue['kind'] == 'missing-intermediate-motion'
    assert issue['trajectories']['r1']['shape'] == 'gradual'
    assert issue['trajectories']['c1']['intervalMs'] == [280, 301]
    assert issue['trajectories']['c1']['shape'] == 'single-step'


def test_font_coincidence_is_per_visit_and_never_waives_a_finding() -> None:
    data = report(trace(0))
    _step(data['runs']['r1'], 500, True)
    _step(data['runs']['r2'], 240, False)
    issue, = detect(data)['findings']
    assert issue['kind'] == 'stationary-property'
    trajectories = issue['trajectories']
    assert trajectories['r1']['fontsLoadedAcrossStep']
    assert not trajectories['r2']['fontsLoadedAcrossStep']
    assert trajectories['c1']['shape'] == 'stationary'


def test_sparse_or_inconsistent_samples_are_not_evidence_of_a_jump() -> None:
    data = report()
    _step(data['runs']['c1'], 300, False)
    del data['runs']['c1']['samples'][14]
    assert not detect(data)['findings']
    data = report()
    _step(data['runs']['c1'], 300, False)
    _step(data['runs']['r2'], 200, False)
    result = detect(data)
    assert not result['findings'] and result['status'] == 'unresolved'
    assert result['unresolved'][0]['reason'] == 'reference-path-varies'


@pytest.mark.parametrize(('distance', 'kind'), [(-30, 'opposite-direction'), (0, 'stationary-property')])
def test_signed_tilt_reuses_direction_and_stationary_diagnostics(distance: int, kind: str) -> None:
    data = report()
    for key, run in data['runs'].items():
        angle = distance if key == 'c1' else 30
        for row in run['samples']:
            target = row['targets'][0]
            target['tiltX'] = target['x'] / 80 * angle
            target['tiltY'] = 0
            target['tiltIssue'] = None
            target['x'] = 0
    result = detect(data)
    assert any(f['property'] == 'tiltX' and f['kind'] == kind for f in result['findings'])
    assert result['acceptanceEligible'] is False


def test_ambiguous_tilt_stays_unresolved_and_legacy_trace_is_unchanged() -> None:
    data = report()
    assert not any(f['property'].startswith('tilt') for f in detect(data)['findings'])
    for run in data['runs'].values():
        for row in run['samples']:
            row['targets'][0].update(tiltX=None, tiltY=None, tiltIssue='composed-or-scaled-transform')
    assert any(item['reason'] == 'unresolved-tilt' for item in detect(data)['unresolved'])


def test_tilt_decoder_limits_to_one_unscaled_axis() -> None:
    source = """
import {installHeroTilt} from './scripts/extract/hero-tilt.mjs';
globalThis.window = {};
installHeroTilt({token:'test'});
const decode = (transform, extra={}) => window.testtilt([
  {identity:2, css:{transform, perspective:'none', ...extra}}
], false);
const c=Math.cos(Math.PI/6), s=Math.sin(Math.PI/6);
const y=sign => `matrix3d(${c},0,${-sign*s},0,0,1,0,0,${sign*s},0,${c},0,0,0,0,1)`;
console.log(JSON.stringify({positive:decode(y(1)), negative:decode(y(-1)),
  scaled:decode(`matrix3d(${2*c},0,${-2*s},0,0,1,0,0,${s},0,${c},0,0,0,0,1)`),
  composed:decode(y(1),{rotate:'x 10deg'}),
  depth:window.testtilt([],true), legacy:decode('none')}));
"""
    proc = subprocess.run(['node', '--input-type=module', '-e', source], cwd=ROOT,
                          capture_output=True, text=True, timeout=15, check=True)
    results = json.loads(proc.stdout)
    assert results['positive']['tiltY'] == pytest.approx(30)
    assert results['negative']['tiltY'] == pytest.approx(-30)
    assert results['positive']['tiltX'] == 0
    assert results['legacy']['tiltX'] == results['legacy']['tiltY'] == 0
    for key in ('scaled', 'composed', 'depth'):
        assert results[key]['tiltX'] is None
        assert results[key]['tiltY'] is None
        assert results[key]['tiltIssue']


def test_rotating_ancestor_replacement_does_not_establish_tilt_direction() -> None:
    data = report()
    for run in data['runs'].values():
        for row in run['samples']:
            target = row['targets'][0]
            target.update(tiltX=target['x'], tiltY=0, tiltIssue=None,
                          tiltOwner=2 if row['ms'] < 300 else 3)
    result = detect(data)
    assert any(item['reason'] == 'unresolved-tilt' for item in result['unresolved'])
    assert not any(item['property'].startswith('tilt') for item in result['findings'])


@pytest.mark.parametrize('mode', ['match', 'reverse', 'late', 'brief', 'overshoot', 'wrap'])
def test_held_tilt_return_keeps_whole_trace_separate(mode: str) -> None:
    data = report()
    for key, run in data['runs'].items():
        candidate = key == 'c1'
        angle = 54 if candidate and mode == 'reverse' else -54
        release = 160
        if candidate and mode in ('late', 'brief'):
            release = 360 if mode == 'late' else 60
        for row in run['samples']:
            ms = row['ms']
            tilt = 0 if ms < 20 else angle * max(0, min(1, 1 - (ms - release) / 280))
            if candidate and mode == 'overshoot' and ms == 460:
                tilt = 5
            if candidate and mode == 'wrap' and ms in (80, 100):
                tilt = 179 if ms == 80 else -179
            row['targets'][0].update(x=0, tiltX=tilt, tiltY=0, tiltOwner=2, tiltIssue=None)

    result = detect(data)
    assert result['acceptanceEligible'] is False
    if mode in ('brief', 'overshoot', 'wrap'):
        assert not result['returnHalfProgress']
        assert not result['findings']
        reason = 'unresolved-tilt' if mode == 'wrap' else 'inconsistent-tilt-hold'
        assert any(x['reason'] == reason for x in result['unresolved'])
        return
    assert result['halfProgress'][0]['visits']['r1']['issue'] == 'inactive-or-returning'
    half = result['returnHalfProgress'][0]
    assert half['property'] == 'tiltX'
    assert half['heldMs'][0] == [20, 160]
    if mode == 'reverse':
        assert half['issue'] == 'candidate-direction-differs'
        assert half['candidateVsReferenceEnvelopeMs'] is None
        assert [x['kind'] for x in result['findings']] == ['opposite-direction']
    elif mode == 'late':
        assert half['candidateVsReferenceEnvelopeMs'] == [179, 221]
        assert [x['kind'] for x in result['findings']] == ['return-timing-difference']
    else:
        assert half['candidateVsReferenceEnvelopeMs'] == [-21, 21]
        assert not result['findings']
