"""Spatial and temporal diagnostics retain mismatches hidden by shared palettes."""
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from ui_clone.fast.gpu_diagnostics import surface_sequence_diagnostics


def sequence(root: Path, name: str, positions: list[int]) -> list[Path]:
    root.mkdir(exist_ok=True)
    paths = []
    for i, x in enumerate(positions):
        image = Image.new('RGB', (64, 64), 'black')
        ImageDraw.Draw(image).rectangle((x, 20, x + 10, 30), fill='white')
        path = root / f'{name}-{i}.png'
        image.save(path)
        paths.append(path)
    return paths


def test_same_palette_and_motion_magnitude_keep_direction_and_content_error(tmp_path: Path) -> None:
    forward = sequence(tmp_path, 'forward', [2, 12, 22, 32, 42, 52])
    reverse = sequence(tmp_path, 'reverse', [52, 42, 32, 22, 12, 2])
    equal = surface_sequence_diagnostics(forward, forward)
    wrong = surface_sequence_diagnostics(forward, reverse)
    assert equal['temporalMeanAbsoluteError'] == 0
    assert equal['worstFrameError'] == 0
    assert equal['signedChangeCosine'] == pytest.approx(1)
    assert wrong['refActivity']['meanAbsoluteChange'] == pytest.approx(wrong['implActivity']['meanAbsoluteChange'])
    assert wrong['temporalMeanAbsoluteError'] > 0
    assert wrong['worstFrameError'] > 0
    assert wrong['signedChangeCosine'] < 1
    assert wrong['refActivity']['changeCenters'] != wrong['implActivity']['changeCenters']
    assert wrong['diagnosticOnly'] and wrong['acceptanceEligible'] is False
    assert wrong['phaseAligned'] is False and 'verdict' not in wrong


def test_static_same_palette_different_position_is_visible(tmp_path: Path) -> None:
    a = sequence(tmp_path, 'a', [2, 2])
    b = sequence(tmp_path, 'b', [42, 42])
    result = surface_sequence_diagnostics(a, b)
    assert result['signedChangeCosine'] is None
    assert result['worstFrameError'] > 0
    assert result['refActivity']['changeCenters'] == [None]


def test_invalid_samples_are_unavailable(tmp_path: Path) -> None:
    a = sequence(tmp_path, 'a', [2, 12])
    for ref, impl in [(a, []), (a[:1], a[:1]), (a * 7, a * 7), ([tmp_path/'missing'] * 2, a)]:
        result = surface_sequence_diagnostics(ref, impl)
        assert result['status'] == 'unavailable'
        assert result['acceptanceEligible'] is False
    Image.new('RGB', (65, 64)).save(a[1])
    result = surface_sequence_diagnostics(a, a)
    assert result['status'] == 'unavailable'
    assert result['reason'] == 'reference frame index 1 changed from 64x64 to 65x64'
    assert 'verdict' not in result


def test_cross_side_geometry_is_not_normalized_away(tmp_path: Path) -> None:
    a = sequence(tmp_path, 'a', [2, 12])
    b = sequence(tmp_path, 'b', [2, 12])
    for path in b:
        Image.new('RGB', (80, 64)).save(path)
    result = surface_sequence_diagnostics(a, b)
    assert result['status'] == 'unavailable'
    assert result['sourceSizes'] == {'ref': [64, 64], 'impl': [80, 64]}
    assert 'worstFrameError' not in result


def test_stationary_frames_report_input_and_cadence_gaps(tmp_path: Path) -> None:
    paths = sequence(tmp_path, 'stationary', [2, 2, 2])
    result = surface_sequence_diagnostics(paths, paths)
    assert result['stationaryAtSampledResolution'] == {'ref': True, 'impl': True}
    assert result['inputCoverage'] == 'not-observed'
    assert all(row['status'] == 'unavailable' for row in result['cadence'].values())
    assert any('actual sample cadence' in text for text in result['followUp'])
    assert result['worstSpatialCell']['meanAbsoluteError'] == 0
    assert result['phaseAligned'] is False


def test_actual_cadence_and_worst_location_survive_without_inventing_phase(tmp_path: Path) -> None:
    import json
    a = sequence(tmp_path/'ref', 'a', [2, 12, 22])
    b = sequence(tmp_path/'impl', 'b', [2, 42, 22])
    for paths in (a, b):
        (paths[0].parent/'frame-times.json').write_text(json.dumps([
            {'startedMonotonicSeconds': t} for t in (10, 10.5, 12)
        ]))
    result = surface_sequence_diagnostics(a, b)
    assert result['cadence']['ref']['intervalsMs'] == [500, 1500]
    assert result['cadence']['impl']['status'] == 'observed'
    assert result['worstFrameIndex'] == 1
    location = result['worstSpatialCell']
    assert location['frameIndex'] == 1 and location['meanAbsoluteError'] > 0
    x0, y0, x1, y1 = location['sourceBounds']
    assert 0 <= x0 < x1 <= 64 and 0 <= y0 < y1 <= 64
    assert len(result['temporalMeanAbsoluteErrorByInterval']) == 2
    assert result['phaseAligned'] is False


@pytest.mark.parametrize('verdict', ['pass', 'fail'])
def test_diagnostic_exceptions_cannot_interrupt_existing_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str,
) -> None:
    from typing import Any

    from ui_clone.fast import qa_gpu

    paths = sequence(tmp_path, 'a', [2, 12])
    for name in ('_open_at_width', '_scroll_to'):
        monkeypatch.setattr(qa_gpu, name, lambda *_a: None)
    monkeypatch.setattr(qa_gpu, 'wait_intro_settle', lambda *_a: True)
    monkeypatch.setattr(qa_gpu.time, 'sleep', lambda *_a: None)
    monkeypatch.setattr(qa_gpu, 'scroll_reachability', lambda *_a: {})
    monkeypatch.setattr(qa_gpu, 'surface_viewport_rect', lambda *_a: {'x': 0, 'y': 0, 'width': 64, 'height': 64})
    monkeypatch.setattr(qa_gpu, 'capture_gpu_sample', lambda *_a: (paths, {'visibility': 'visible-at-boundaries'}))
    monkeypatch.setattr(qa_gpu, 'crop_frames', lambda *_a: paths)
    monkeypatch.setattr(qa_gpu.canvas_motion, 'motion_summary_from_paths', lambda *_a: {'animates': True})
    monkeypatch.setattr(qa_gpu.canvas_motion, 'motion_verdict', lambda *_a: (verdict, 'unchanged official reason'))

    def failed(*_args: Any, **_kwargs: Any) -> Any:
        raise Image.DecompressionBombError('diagnostic image decoder failed')

    monkeypatch.setattr(qa_gpu, 'surface_sequence_diagnostics', failed)
    result = qa_gpu.check_gpu_surface('ref', 'impl', {
        'selector': 'canvas', 'bbox': {'x': 0, 'y': 0, 'width': 64, 'height': 64},
    }, tmp_path, ref_url='https://ref.test', impl_url='https://impl.test')
    assert result['verdict'] == verdict and result['reason'] == 'unchanged official reason'
    diagnostic = result['sequenceDiagnostics']
    assert diagnostic['status'] == 'unavailable'
    assert 'DecompressionBombError' in diagnostic['reason']
    assert diagnostic['acceptanceEligible'] is False
