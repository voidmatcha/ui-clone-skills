"""Snap diagnostics retain coordinates and cannot expand acceptance coverage."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from ui_clone.fast.scroll_coverage import reachable_samples


def test_snapped_coordinates_are_observed_without_relabeling_request() -> None:
    positions = Mock(return_value=(1125.0, 1125.0))
    move, capture = Mock(), Mock(return_value={"pass": True, "ssim": 1.0})
    result = reachable_samples([900], move=move, positions=positions, capture=capture)
    row = result["rows"][0]
    assert result["acceptanceEligible"] is False
    assert result["diagnosticOnly"] is True
    assert row["requestedOffset"] == 900
    assert row["actualOffsets"] == {"ref": 1125.0, "impl": 1125.0}
    assert row["status"] == "sampled"
    capture.assert_called_once_with(1125)


def test_different_snap_points_do_not_produce_a_comparison() -> None:
    capture = Mock()
    result = reachable_samples([900], move=Mock(), positions=lambda: (1125.0, 900.0), capture=capture)
    assert result["rows"][0]["status"] == "unmeasurable"
    capture.assert_not_called()


def test_moving_page_invalidates_the_diagnostic() -> None:
    positions = Mock(side_effect=[(1125.0, 1125.0), (1800.0, 1125.0)])
    result = reachable_samples([900], move=Mock(), positions=positions, capture=Mock(return_value={"pass": True}))
    assert result["rows"][0]["status"] == "unmeasurable"
    assert result["rows"][0]["reason"] == "scroll position moved during comparison"


def test_long_page_diagnostics_are_bounded_and_include_the_end() -> None:
    state = [0]
    def move(offset: int) -> None:
        state[0] = offset
    result = reachable_samples(list(range(900, 90000, 900)), move=move,
                               positions=lambda: (float(state[0]), float(state[0])),
                               capture=lambda offset: {"ssim": 0.8, "pass": False})
    assert len(result["rows"]) == result["maxSamples"] == 24
    assert len(result["notSampled"]) == 99 - 24
    assert result["rows"][0]["requestedOffset"] == 900
    assert result["rows"][-1]["requestedOffset"] == 89100
    assert all(r["comparison"]["pass"] is False for r in result["rows"])


def test_duplicate_snap_destination_is_only_compared_once() -> None:
    capture = Mock(return_value={"ssim": 1.0})
    result = reachable_samples([900, 1800], move=Mock(), positions=lambda: (2250.0, 2250.0), capture=capture)
    assert [r["status"] for r in result["rows"]] == ["sampled", "duplicate"]
    assert capture.call_count == 1


def test_invalid_position_and_failed_driver_keep_missing_evidence() -> None:
    capture = Mock()
    result = reachable_samples([900], move=Mock(), positions=lambda: (float('nan'), 900.0), capture=capture)
    assert result["rows"][0]["actualOffsets"]["ref"] is None
    capture.assert_not_called()
    result = reachable_samples([900], move=Mock(side_effect=RuntimeError('driver lost')), positions=Mock(), capture=capture)
    assert result["rows"][0]["status"] == "unmeasurable"
    assert 'driver lost' in result["rows"][0]["reason"]


def test_acceptance_position_is_not_recaptured_in_diagnostics() -> None:
    capture = Mock()
    result = reachable_samples([900], move=Mock(), positions=lambda: (0.0, 0.0),
                               capture=capture, already_sampled=[0.0])
    assert result["rows"][0]["status"] == "duplicate"
    capture.assert_not_called()


def test_run_width_keeps_snap_diagnostics_out_of_official_slices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ui_clone.fast import qa

    monkeypatch.setattr(qa, '_open_at_width', lambda *_a: None)
    monkeypatch.setattr(qa, '_align_pointer', lambda *_a: True)
    monkeypatch.setattr(qa, '_inner_width', lambda *_a: 1440)
    monkeypatch.setattr(qa, '_color_scheme', lambda *_a: 'light')
    monkeypatch.setattr(qa, 'wait_intro_settle', lambda *_a: True)
    monkeypatch.setattr(qa, '_doc_height', lambda *_a: 16722.0)
    monkeypatch.setattr(qa, '_scroll_driver', lambda *_a: {'driver': 'element', 'via': 'dominant'})
    monkeypatch.setattr(qa, 'install_gpu_toggle', lambda *_a: False)
    monkeypatch.setattr(qa, 'run_page_checks', lambda *_a, **_k: [])
    monkeypatch.setattr(qa, 'wait_slice_settled', lambda *_a, **_k: 0.0)
    monkeypatch.setattr(qa.time, 'sleep', lambda *_a: None)
    position = [0.0]
    visits: list[tuple[str, int]] = []
    def move(session: str, offset: int) -> None:
        visits.append((session, offset))
        position[0] = 1125.0 * round(offset / 1125)
    monkeypatch.setattr(qa, '_scroll_to', move)
    monkeypatch.setattr(qa, '_scroll_position', lambda *_a: position[0])
    captured: list[tuple[int, Path]] = []
    def capture(ref: str, impl: str, offset: int, **options: Any) -> dict[str, Any]:
        captured.append((offset, options['slice_dir']))
        return {'pass': True, 'ssim': 1.0, 'diffFraction': 0.0}
    monkeypatch.setattr(qa, 'capture_and_compare_slice', capture)
    report = qa.run_width('ref', 'impl', 1440, ref_url='https://ref', impl_url='http://impl',
                          ref_root=tmp_path, recon=None, intro_settle_ms=None,
                          slice_threshold=0.03, ssim_threshold=0.9)
    assert report['pass'] is False
    assert report['scrollStatus'] == 'unmeasurable'
    # Both pages rest at the same next stop, so those screens are scored where they rest.
    # The request for 2700 gets no further than the last stop: that ends the official part.
    assert [row['offset'] for row in report['slices']] == [0, 900, 1800]
    assert [row.get('scrollTakenOver', {}).get('reference') for row in report['slices']] == [None, 1125.0, 2250.0]
    assert 'offset 2700' in report['scrollIssue'] and 'observed 2250.0' in report['scrollIssue']
    extra = report['reachableDiagnostics']
    assert extra['acceptanceEligible'] is False
    assert len(visits) == len(set(visits))
    assert len(extra['rows']) == 16
    assert extra['notSampled'] == []
    assert extra['rows'][0]['requestedOffset'] == 2700
    assert extra['rows'][0]['actualOffsets'] == {'ref': 2250.0, 'impl': 2250.0}
    assert extra['rows'][0]['status'] == 'duplicate'  # Already scored at 2250.
    assert captured[3:] and not {1125, 2250} & {offset for offset, _ in captured[3:]}
    assert all(path.name != 'reachable-diagnostic' for offset, path in captured[:3])
    assert all(path.name == 'reachable-diagnostic' for offset, path in captured[3:])


def test_previous_landing_must_still_match_before_duplicate_detection() -> None:
    capture = Mock()
    result = reachable_samples(
        [900], move=Mock(), positions=lambda: (0.0, 0.0), capture=capture,
        initial_landing=(900, 1125.0, 1125.0), already_sampled=[0.0],
    )
    row = result["rows"][0]
    assert row["status"] == "unmeasurable"
    assert row["originalOffsets"] == {"ref": 1125.0, "impl": 1125.0}
    assert "since the original landing" in row["reason"]
    capture.assert_not_called()


def test_every_remaining_position_is_sampled_and_time_keeps_the_spread() -> None:
    offsets = list(range(9000, 23401, 900))
    at = [0.0]

    def move(offset: int) -> None:
        at[0] = float(offset)

    def run(clock: Any) -> dict[str, Any]:
        return reachable_samples(offsets, move=move, positions=lambda: (at[0], at[0]),
                                 capture=lambda _offset: {"pass": True}, clock=clock)

    full = run(lambda: 0.0)
    assert [row["captureOffset"] for row in full["rows"]] == offsets
    assert full["notSampled"] == []
    ticks = iter(range(0, 100_000, 1000))
    short = run(lambda: float(next(ticks)))
    assert [row["requestedOffset"] for row in short["rows"]] == [9000, 13500, 18000, 23400]
    assert len(short["notSampled"]) == 13
    assert short["acceptanceEligible"] is False
