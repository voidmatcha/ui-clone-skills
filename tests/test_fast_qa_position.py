from __future__ import annotations

from pathlib import Path

import pytest

from ui_clone.fast import qa


@pytest.mark.parametrize(
    "fault_offset,side,observed,valid,captured",
    [
        (0, "ref", 36.0, False, []),
        (0, "impl", 36.0, False, []),
        (900, "ref", 470.0, False, [0]),
        (900, "impl", 936.0, False, [0]),
        (0, "ref", float("nan"), False, []),
        (0, "impl", 2.0, True, [0, 900, 1800]),
        (900, "ref", 898.0, True, [0, 900, 1800]),
        (900, "impl", 902.01, False, [0]),
        (1800, "ref", 1600.0, True, [0, 900, 1800]),
    ],
)
def test_normal_slices_require_measured_position_equivalence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault_offset: int,
    side: str,
    observed: float,
    valid: bool,
    captured: list[int],
) -> None:
    monkeypatch.delenv(qa.autoplay.ENV, raising=False)
    monkeypatch.setattr(qa, "_open_at_width", lambda *a: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda *a: 390)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a: True)
    monkeypatch.setattr(qa, "_doc_height", lambda *a: 2500.0)
    monkeypatch.setattr(qa, "_scroll_driver", lambda *a: {"kind": "window"})
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a: False)
    monkeypatch.setattr(qa, "run_page_checks", lambda *a, **k: [])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa.time, "sleep", lambda *a: None)
    monkeypatch.setattr(qa, "repeated_slice_issue", lambda *a: (None, None))
    monkeypatch.setattr(qa, "run_independent_calibration", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_rendered_reload_calibration", lambda *a, **k: None)
    requested: dict[str, int] = {}
    visits: list[tuple[str, int]] = []

    def scroll(session: str, offset: int) -> None:
        requested[session] = offset
        visits.append((session, offset))

    monkeypatch.setattr(qa, "_scroll_to", scroll)
    monkeypatch.setattr(
        qa,
        "_scroll_position",
        lambda session: (
            observed
            if session == side and requested[session] == fault_offset
            else min(requested[session], 1600.0)
        ),
    )
    captures: list[int] = []

    def capture(_ref: str, _impl: str, offset: int, **kwargs: object) -> dict:
        captures.append(offset)
        return {"pass": True, "diffFraction": 0.0, "ssim": 1.0}

    monkeypatch.setattr(qa, "capture_and_compare_slice", capture)
    result = qa.run_width(
        "ref",
        "impl",
        390,
        ref_url="https://ref",
        impl_url="http://impl",
        ref_root=tmp_path,
        recon=None,
        intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD,
        ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
    )
    assert result["pass"] is valid
    assert result["scrollStatus"] == ("measured" if valid else "unmeasurable")
    assert captures == captured
    observation = next(
        row
        for row in result["scrollObservations"]
        if (
            row["requestedOffset"] == fault_offset
            and row["side"] == ("reference" if side == "ref" else "implementation")
        )
    )
    assert observation["expectedOffset"] == min(fault_offset, 1600.0)
    assert observation["observedOffset"] == (observed if observed == observed else None)
    assert len(visits) == len(set(visits)), "Position failures must not retry capture requests"
    if not valid:
        assert "scroll offset" in result["scrollIssue"]
