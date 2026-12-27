"""Held scroll and pointer proofs preserve conservative diagnostic refusals."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_held import MOVED, SAME, shots

from ui_clone.fast import held


@pytest.mark.parametrize(('pixels', 'cause'), [(SAME, 'conditions'), (MOVED, 'clone')])
def test_observed_partial_last_viewport(pixels: dict[str, int], cause: str, tmp_path: Path) -> None:
    visits = shots(tmp_path, pixels)
    for v in visits.values():
        v.update(requested=4500, reached=4100, scrollLimit={
            'kind': 'document', 'valid': True, 'axis': 'y', 'maximum': 4100, 'viewport': 900, 'actual': 4100})
    row = held.explain(visits)
    assert row['cause'] == cause
    assert row['scrollClamped'] is True


@pytest.mark.parametrize('failure', ['zero', 'unequal', 'snap', 'virtual', 'missing', 'blocked'])
def test_scroll_clamp_requires_native_positive_equal_limit(failure: str, tmp_path: Path) -> None:
    visits = shots(tmp_path, SAME)
    for v in visits.values():
        v.update(requested=4500, reached=4100, scrollLimit={
            'kind': 'document', 'valid': True, 'axis': 'y', 'maximum': 4100, 'actual': 4100})
    v = visits['impl-1']
    if failure == 'zero':
        v['scrollLimit']['maximum'] = 0
    elif failure == 'unequal':
        v['scrollLimit']['maximum'] = 4200
    elif failure == 'snap':
        for v in visits.values():
            v['requested'] = 3900
    elif failure == 'virtual':
        v['scrollLimit']['kind'] = 'virtual'
    elif failure == 'missing':
        del v['scrollLimit']
    else:
        v['scrollLimit'].update(kind='element', valid=False, reason='covered')
    assert held.explain(visits)['cause'] == 'not-held'


def test_same_side_repeatable_video_lag_does_not_clear_unequal_presentations(tmp_path: Path) -> None:
    visits = shots(tmp_path, SAME)
    for name, v in visits.items():
        v['films'][0]['presented'] = {'mediaTime': 2 if name.startswith('ref') else 2 + 1 / 60}
    row = held.explain(visits)
    assert row['cause'] == 'not-held'
    assert row['videoPresentation'] == 'different-media-times'
    assert row['videoLag']['status'] == 'stable-within-side'
    assert row['videoLag']['crossSideLagSeconds'] == [pytest.approx(1 / 60)]


@pytest.mark.parametrize('problem', ['anchor', 'owner', 'untrusted'])
def test_hover_receipts_require_matched_owner_and_fractional_anchor(problem: str, tmp_path: Path) -> None:
    visits = shots(tmp_path, SAME)
    for v in visits.values():
        v['hoverFound'] = True
        v['hoverReceipt'] = {'status': 'ready', 'trusted': True, 'anchor': {'x': .5, 'y': .5},
                             'owner': {'tag': 'BUTTON', 'role': '', 'text': 'Shop'}}
    changed: dict[str, Any] = visits['impl-1']['hoverReceipt']
    if problem == 'anchor':
        changed['anchor']['x'] = .25
    elif problem == 'owner':
        changed['owner']['tag'] = 'A'
    else:
        changed['trusted'] = False
    result = held.explain(visits)
    assert result['cause'] == 'not-held'
    if problem == 'owner':
        assert 'different tag: ref-1 BUTTON, ref-2 BUTTON, impl-1 A, impl-2 BUTTON' in json.dumps(result)


def test_unequal_container_schedules_keep_unpaired_evidence(tmp_path: Path) -> None:
    visits = shots(tmp_path, SAME)
    for i, v in enumerate(visits.values()):
        v.update(scrollStep=2, scrollLimit={'kind': 'element', 'valid': True, 'viewport': 300 if i < 2 else 400})
    assert held.explain(visits)['cause'] == 'not-held'
    del visits['ref-2']
    explanation = held.explain(visits)
    report = {'sameRandom': False, 'slices': [{'moment': 'step 2', **explanation}]}
    assert 'no matching observation on ref-2' in held.markdown(report)
    assert explanation['cause'] == 'not-held'


def test_in_range_sample_does_not_require_identical_page_heights(tmp_path: Path) -> None:
    visits = shots(tmp_path, MOVED)
    for i, v in enumerate(visits.values()):
        v.update(requested=900, reached=900, scrollLimit={
            'kind': 'document', 'valid': True, 'axis': 'y', 'maximum': 4100 if i < 2 else 3900, 'actual': 900})
    assert held.explain(visits)['cause'] == 'clone'


def test_different_rail_widths_preserve_shared_settled_offset(tmp_path: Path) -> None:
    visits = shots(tmp_path, MOVED)
    for i, v in enumerate(visits.values()):
        v.update(requested=900, reached=900, scrollLimit={
            'kind': 'element', 'valid': True, 'axis': 'x', 'maximum': 2400, 'viewport': 300 if i < 2 else 400, 'actual': 900})
    assert held.explain(visits)['cause'] == 'clone'


def test_hover_label_discrepancy_survives_comparison(tmp_path: Path) -> None:
    visits = shots(tmp_path, MOVED)
    for name, v in visits.items():
        v['hoverReceipt'] = {'status': 'ready', 'trusted': True, 'anchor': {'x': .5, 'y': .5},
                             'owner': {'tag': 'BUTTON', 'role': '', 'text': 'Shop' if name.startswith('ref') else 'Shops'}}
    row = held.explain(visits)
    assert row["hoverOwnerTextDiffers"] and row["cause"] == "clone"
    visits["ref-1"]["hoverReceipt"]["owner"]["text"] = "different"
    assert held.explain(visits)["cause"] == "not-held"
