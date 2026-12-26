"""GPU frame timing distinguishes wall-time proximity and document-age proximity."""
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast.gpu_diagnostics import surface_sequence_diagnostics


def side(root: Path, host: float, age: float) -> tuple[list[Path], dict[str, Any]]:
    root.mkdir(parents=True)
    paths = []
    rows = []
    for i in range(2):
        p = root / f'frame-{i:02d}.png'
        Image.new('RGB', (32, 32), 'red').save(p)
        paths.append(p)
        rows.append({'startedMonotonicSeconds': host+.1+i*.5,
                     'endedMonotonicSeconds': host+.2+i*.5})
    (root/'frame-times.json').write_text(json.dumps(rows))
    context = {
        key: {'status': 'observed', 'hostMonotonicSeconds': host+delta,
              'documentAgeMs': age+delta*1000, 'timeOriginMs': 123456789,
              'probeDurationMs': 10}
        for key, delta in [('before', 0), ('after', 2)]
    }
    return paths, context


def test_sequential_capture_quantifies_document_age_and_wall_delta(tmp_path: Path) -> None:
    ref, rc = side(tmp_path/'ref', 10, 2000)
    impl, ic = side(tmp_path/'impl', 15, 3000)
    d = surface_sequence_diagnostics(ref, impl, sampling_context={'ref': rc, 'impl': ic})
    timing = d['pairedTiming']
    assert timing['status'] == timing['documentAgeStatus'] == 'observed'
    assert timing['pairs'][0]['hostDeltaMsBounds'] == pytest.approx([4900, 5100])
    assert timing['pairs'][0]['refDocumentAgeMsBounds'] == pytest.approx([2090, 2200])
    assert timing['pairs'][0]['documentAgeDeltaMsBounds'] == pytest.approx([890, 1110])
    assert [r['index'] for r in timing['pairs']] == [0, 1]
    assert d['worstFrameError'] == 0
    assert timing['phaseAligned'] is False and timing['offsetSearch'] is False


def test_equal_document_age_does_not_claim_equal_scene_phase(tmp_path: Path) -> None:
    ref, rc = side(tmp_path/'ref', 10, 2000)
    impl, ic = side(tmp_path/'impl', 20, 2000)
    timing = surface_sequence_diagnostics(ref, impl, sampling_context={'ref': rc, 'impl': ic})['pairedTiming']
    assert timing['pairs'][0]['documentAgeDeltaMsBounds'] == pytest.approx([-110, 110])
    assert timing['phaseAligned'] is False and 'scene-ready' in timing['limitation']


@pytest.mark.parametrize('fault', ['navigation', 'clock-drift', 'missing-probe', 'boolean', 'outside-frame'])
def test_invalid_browser_clock_keeps_host_evidence_only(tmp_path: Path, fault: str) -> None:
    ref, rc = side(tmp_path/'ref', 10, 2000)
    impl, ic = side(tmp_path/'impl', 15, 3000)
    if fault == 'navigation':
        ic['after']['timeOriginMs'] += 1
    elif fault == 'clock-drift':
        ic['after']['documentAgeMs'] += 100
    elif fault == 'missing-probe':
        ic.pop('before')
    elif fault == 'boolean':
        ic['before']['probeDurationMs'] = False
    else:
        ic['before']['hostMonotonicSeconds'] += .2
    timing = surface_sequence_diagnostics(ref, impl, sampling_context={'ref': rc, 'impl': ic})['pairedTiming']
    assert timing['status'] == 'observed'
    assert timing['documentAgeStatus'] == 'unavailable'
    assert timing['documentAgeReason']
    assert 'documentAgeDeltaMsBounds' not in timing['pairs'][0]


@pytest.mark.parametrize('fault', ['missing-end', 'reversed', 'overlap', 'nan', 'boolean'])
def test_incomplete_brackets_never_fabricate_pairing(tmp_path: Path, fault: str) -> None:
    ref, _ = side(tmp_path/'ref', 10, 2000)
    impl, _ = side(tmp_path/'impl', 15, 3000)
    p = tmp_path/'impl/frame-times.json'
    rows = json.loads(p.read_text())
    if fault == 'missing-end':
        rows[0].pop('endedMonotonicSeconds')
    elif fault == 'reversed':
        rows[0]['endedMonotonicSeconds'] = 0
    elif fault == 'overlap':
        rows[0]['endedMonotonicSeconds'] = 20
    elif fault == 'nan':
        rows[0]['endedMonotonicSeconds'] = float('nan')
    else:
        rows[0]['endedMonotonicSeconds'] = True
    p.write_text(json.dumps(rows))
    d = surface_sequence_diagnostics(ref, impl)
    assert d['pairedTiming']['status'] == 'unavailable'
    assert d['phaseAligned'] is False
    assert d['worstFrameError'] == 0 and d['diagnosticOnly']


def test_change_rate_uses_actual_interval_without_changing_pixel_error(tmp_path: Path) -> None:
    ref, rc = side(tmp_path/'ref', 10, 2000)
    impl, ic = side(tmp_path/'impl', 15, 3000)
    for paths in (ref, impl):
        Image.new('RGB', (32, 32), 'black').save(paths[0])
        Image.new('RGB', (32, 32), 'white').save(paths[1])
    p = tmp_path/'impl/frame-times.json'
    rows = json.loads(p.read_text())
    rows[1]['startedMonotonicSeconds'] += .5
    rows[1]['endedMonotonicSeconds'] += .5
    p.write_text(json.dumps(rows))
    d = surface_sequence_diagnostics(ref, impl, sampling_context={'ref': rc, 'impl': ic})
    assert d['worstFrameError'] == 0 and d['temporalMeanAbsoluteError'] == 0
    assert d['refActivity']['frameChangeRatePerSecondBounds'][0] == pytest.approx([1/.6, 1/.4])
    assert d['implActivity']['frameChangeRatePerSecondBounds'][0] == pytest.approx([1/1.1, 1/.9])
    assert d['pairedTiming']['documentAgeSeparationObserved'] is True
    assert d['pairedTiming']['offsetSearch'] is False


@pytest.mark.parametrize('fault', ['before-none', 'after-list', 'side-none', 'context-list', 'context-string'])
def test_malformed_context_preserves_pixel_metrics_and_host_pairs(tmp_path: Path, fault: str) -> None:
    ref, rc = side(tmp_path/'ref', 10, 2000)
    impl, ic = side(tmp_path/'impl', 15, 3000)
    contexts: Any = {'ref': rc, 'impl': ic}
    if fault == 'before-none':
        rc['before'] = None
    elif fault == 'after-list':
        rc['after'] = []
    elif fault == 'side-none':
        contexts['ref'] = None
    elif fault == 'context-list':
        contexts = [rc, ic]
    else:
        contexts = 'unavailable'
    d = surface_sequence_diagnostics(ref, impl, sampling_context=contexts)
    assert d['status'] == 'observed' and d['worstFrameError'] == 0
    assert d['pairedTiming']['status'] == 'observed'
    assert d['pairedTiming']['documentAgeStatus'] == 'unavailable'
    assert len(d['pairedTiming']['pairs']) == 2
    assert d['pairedTiming']['pairs'][0]['hostDeltaMsBounds'] == pytest.approx([4900, 5100])


@pytest.mark.parametrize('field', ['startedMonotonicSeconds', 'endedMonotonicSeconds'])
@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf'), True, False])
def test_nonfinite_boolean_frame_values_are_rejected(tmp_path: Path, field: str, value: float | bool) -> None:
    ref, _ = side(tmp_path/'ref', 10, 2000)
    impl, _ = side(tmp_path/'impl', 15, 3000)
    path = impl[0].parent/'frame-times.json'
    rows = json.loads(path.read_text())
    rows[0][field] = value
    path.write_text(json.dumps(rows))
    d = surface_sequence_diagnostics(ref, impl)
    assert d['status'] == 'observed' and d['worstFrameError'] == 0
    assert d['pairedTiming']['status'] == 'unavailable'
    assert d['phaseAligned'] is False
