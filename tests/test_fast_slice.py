"""Diagnostic slices must preserve canonical evidence and fail closed."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import qa, qa_browser, qa_gpu, qa_health
from ui_clone.fast import slice as slice_cli


def test_long_slice_sessions_fit_macos_sockets_and_keep_attempts_unique(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    impl = tmp_path / "impl"
    impl.mkdir()
    (impl / "app.tsx").write_text("source")
    owner = "run-" + "a" * 32
    sessions: list[str] = []
    closed: list[str] = []

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> FrozenDatetime:
            return cls(2026, 10, 29, tzinfo=UTC)

    def health(ref: str, target: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        sessions.extend((ref, target))
        return {"pass": True}

    monkeypatch.setattr(slice_cli, "datetime", FrozenDatetime)
    monkeypatch.setattr(slice_cli.build_stamp, "checker_stamp", lambda: {"treeSha256": "checker"})
    monkeypatch.setattr(qa, "run_health", health)
    monkeypatch.setattr(qa, "run_width", lambda *a, **k: {"pass": True})
    def close(args: list[str]) -> subprocess.CompletedProcess[str]:
        closed.append(args[2])
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(qa, "_run_agent_browser", close)
    for _ in range(2):
        assert slice_cli.run_slice(
            "https://reference.test", "http://implementation.test", "page", owner,
            width=1440, offsets=[0], impl_root=impl, ref_root=tmp_path / "ref",
        ) == 0

    receipts = sorted((tmp_path / "ref/page/slice-attempts").glob("*/slice.json"))
    assert len(receipts) == 2
    assert receipts[0].parent.name != receipts[1].parent.name
    assert len(set(sessions)) == 4
    assert closed == sessions
    for session in sessions:
        assert session.startswith(owner + "-")
        # agent-browser defaults to ~/.agent-browser/<session>.sock. macOS
        # sockaddr_un.sun_path has 104 bytes, including the trailing NUL.
        address = Path.home() / ".agent-browser" / f"{session}.sock"
        assert len(os.fsencode(address)) < 104
    for receipt in receipts:
        report = json.loads(receipt.read_text())
        assert report["scope"]["artifactRoot"] == str(receipt.parent)
        assert receipt.parent.name.startswith("20261029T000000000000Z-")


@pytest.mark.parametrize("outcome", [True, False, "crash", "source-change"])
def test_slice_retains_canonical_and_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: bool | str,
) -> None:
    impl = tmp_path / "impl"
    impl.mkdir()
    source = impl / "app.tsx"
    source.write_text("original source")
    ref_root = tmp_path / "ref"
    component = ref_root / "page"
    component.mkdir(parents=True)
    canonical = component / "fast-qa.json"
    canonical.write_bytes(b"retained canonical evidence")
    iteration = component / "fast-qa-iteration.json"
    iteration.write_bytes(b"retained iteration evidence")
    closed: list[list[str]] = []
    visits: list[dict[str, Any]] = []
    monkeypatch.setattr(qa, "run_health", lambda *a, **k: {"pass": True, "checks": []})
    def close(args: list[str]) -> subprocess.CompletedProcess[str]:
        closed.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(qa, "_run_agent_browser", close)
    monkeypatch.setattr(slice_cli.build_stamp, "checker_stamp", lambda: {"treeSha256": "checker"})

    def measured(*args: Any, **kwargs: Any) -> dict[str, Any]:
        visits.append(kwargs)
        if outcome == "crash":
            raise RuntimeError("capture interrupted")
        if outcome == "source-change":
            source.write_text("changed source")
        return {"pass": outcome is not False, "slices": [{"offset": 4500}]}

    monkeypatch.setattr(qa, "run_width", measured)
    code = slice_cli.run_slice(
        "https://reference.test", "http://implementation.test", "page", "test",
        width=1440, offsets=[4500], impl_root=impl, ref_root=ref_root,
    )
    receipt = json.loads(next(component.glob("slice-attempts/*/slice.json")).read_text())
    assert code == (0 if outcome is True else 1)
    assert receipt["pass"] is (outcome is True)
    assert receipt["scope"]["acceptanceEligible"] is False
    assert receipt["scope"]["wholeCloneCertified"] is False
    assert receipt["scope"]["requestedOffsets"] == [4500]
    assert canonical.read_bytes() == b"retained canonical evidence"
    assert iteration.read_bytes() == b"retained iteration evidence"
    assert visits[0]["offsets_override"] == [4500]
    assert visits[0]["slice_threshold"] == qa.DEFAULT_SLICE_THRESHOLD
    assert len(closed) == 2 and all(args[-1] == "close" for args in closed)
    if outcome == "source-change":
        assert receipt["implementationInputsUnchanged"] is False
    if outcome == "crash":
        assert "capture interrupted" in receipt["error"]


@pytest.mark.parametrize("failure", [1, 124, "exception"])
def test_slice_records_failed_close_and_still_closes_other_owned_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: int | str,
) -> None:
    impl = tmp_path / "impl"
    impl.mkdir()
    (impl / "app.tsx").write_text("source")
    closed: list[str] = []
    monkeypatch.setattr(qa, "run_health", lambda *a, **k: {"pass": True})
    monkeypatch.setattr(qa, "run_width", lambda *a, **k: {"pass": True})
    monkeypatch.setattr(slice_cli.build_stamp, "checker_stamp", lambda: {"treeSha256": "checker"})

    def close(args: list[str]) -> subprocess.CompletedProcess[str]:
        closed.append(args[2])
        if len(closed) == 1:
            if failure == "exception":
                raise OSError("close unavailable")
            assert isinstance(failure, int)
            return subprocess.CompletedProcess(args, failure, stdout="", stderr="close failed")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(qa, "_run_agent_browser", close)
    code = slice_cli.run_slice(
        "https://reference.test", "http://implementation.test", "page", "test",
        width=1440, offsets=[0], impl_root=impl, ref_root=tmp_path / "ref",
    )
    receipt = json.loads(next((tmp_path / "ref/page").glob("slice-attempts/*/slice.json")).read_text())
    assert code == 1
    assert receipt["pass"] is False
    assert receipt["measurement"]["pass"] is True
    assert len(closed) == 2 and closed[0].endswith("-ref") and closed[1].endswith("-impl")
    assert len(receipt["cleanupErrors"]) == 1
    assert closed[0] in receipt["cleanupErrors"][0]
    if isinstance(failure, int):
        assert str(failure) in receipt["cleanupErrors"][0]


@pytest.mark.parametrize("offsets", [[], [-1], [1.5], [True], [900, 900]])
def test_invalid_offsets_fail_before_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, offsets: list[Any],
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("invalid diagnostics opened a browser")

    monkeypatch.setattr(qa, "_open_at_width", forbidden)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    with pytest.raises(ValueError):
        qa.run_width(
            "ref", "impl", 1440, ref_url="https://reference.test", impl_url="http://implementation.test",
            ref_root=tmp_path, recon=None, intro_settle_ms=None,
            slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
            offsets_override=offsets,
        )


def test_blocked_reference_keeps_failure_receipt_without_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    impl = tmp_path / "impl"
    impl.mkdir()
    (impl / "app.tsx").write_text("source")
    monkeypatch.setattr(qa.capture_block, "blocked_recon_problem", lambda recon: "reference challenge")
    monkeypatch.setattr(slice_cli.build_stamp, "checker_stamp", lambda: {"treeSha256": "checker"})

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("blocked reference reached the browser")

    monkeypatch.setattr(qa, "run_health", forbidden)
    for module in (qa, qa_browser, qa_gpu, qa_health):
        monkeypatch.setattr(module, "_run_agent_browser", forbidden)
    code = slice_cli.run_slice(
        "https://reference.test", "http://implementation.test", "page", "test",
        width=1440, offsets=[4500], impl_root=impl, ref_root=tmp_path / "ref",
    )
    receipt = json.loads(next((tmp_path / "ref/page").glob("slice-attempts/*/slice.json")).read_text())
    assert code == 1
    assert receipt["pass"] is False
    assert "reference challenge" in receipt["error"]


def test_sparse_capture_reuses_canonical_capture_in_visit_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    positions = {"ref": 0, "impl": 0}
    captured: list[int] = []
    opened: list[str] = []
    monkeypatch.setattr(qa, "_open_at_width", lambda session, *a: opened.append(session))
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda session: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "_doc_height", lambda session: 12000)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *a, **k: True)
    monkeypatch.setattr(qa, "_scroll_driver", lambda session: {"kind": "native"})
    monkeypatch.setattr(qa.scroll_driver, "driver_mismatch", lambda *a: None)
    monkeypatch.setattr(qa, "install_gpu_toggle", lambda *a: False)
    monkeypatch.setattr(qa, "_scroll_to", lambda session, offset: positions.__setitem__(session, offset))
    monkeypatch.setattr(qa, "_scroll_position", lambda session: positions[session])
    monkeypatch.setattr(qa, "wait_slice_settled", lambda *a, **k: 0.0)
    monkeypatch.setattr(qa.time, "sleep", lambda *a: None)
    monkeypatch.setattr(qa, "run_independent_calibration", lambda *a, **k: None)
    monkeypatch.setattr(qa, "run_rendered_reload_calibration", lambda *a, **k: None)

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("sparse diagnostics ran a whole-page check")

    monkeypatch.setattr(qa, "run_page_checks", forbidden)
    monkeypatch.setattr(qa, "repeated_slice_issue", forbidden)

    def capture(ref: str, impl: str, offset: int, **kwargs: Any) -> dict[str, Any]:
        captured.append(offset)
        return {"pass": True, "diffFraction": 0.0, "ssim": 1.0}

    monkeypatch.setattr(qa, "capture_and_compare_slice", capture)
    result = qa.run_width(
        "ref", "impl", 1440, ref_url="https://reference.test", impl_url="http://implementation.test",
        ref_root=tmp_path, recon=None, intro_settle_ms=None,
        slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
        offsets_override=[4500, 900],
    )
    assert captured == [4500, 900]
    assert opened == ["ref", "impl"]
    assert result["slices"][0]["actualOffsets"] == {"ref": 4500, "impl": 4500}
    assert result["pass"] is True


def test_both_pages_are_prepared_at_once_unless_autoplay_needs_the_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    monkeypatch.delenv(qa.autoplay.ENV, raising=False)
    meet = threading.Barrier(2, timeout=5)
    assert len(qa._both(meet.wait, meet.wait)) == 2  # each waits until the other has started
    order: list[str] = []
    monkeypatch.setenv(qa.autoplay.ENV, "plan.json")
    qa._both(lambda: order.append("ref"), lambda: order.append("impl"))
    assert order == ["ref", "impl"]


def test_a_stopped_run_keeps_its_measured_rows_without_a_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    qa._keep_progress(tmp_path, 1440, [0, 900, 1800], [{"offset": 0, "pass": True, "ssim": 0.99}])
    kept = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
    assert (kept["status"], kept["notMeasured"], len(kept["slices"])) == ("incomplete", [900, 1800], 1)
    assert "pass" not in kept
    assert "screen 1/3 at 0 pass ssim 0.990" in capsys.readouterr().err
    qa._keep_progress(tmp_path, 1440, [0], [
        {"offset": 0, "pass": False, "ssim": 1.0, "domPass": True, "rendered": {"pass": False, "ssim": 0.034}}])
    assert "at 0 fail rendered ssim 0.034" in capsys.readouterr().err
