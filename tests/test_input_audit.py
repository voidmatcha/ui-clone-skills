"""Trace validation and local repair preserve failures, held-out checks and user edits."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import input_audit as audit
from ui_clone.fast import input_repair as repair

Record = dict[str, Any]


def spec() -> Record:
    return dict(
        reference="https://reference.test/",
        candidate="https://candidate.test/",
        inputs=None,
        options=dict(
            selector="#card",
            width=800,
            height=600,
            startPx=0,
            endPx=400,
            durationMs=1200,
            stepMs=16,
            readyWaitMs=0,
            controlCss=None,
        ),
    )


def verified() -> Record:
    return dict(
        status="observed",
        clock=dict(
            status="observed",
            requested=5,
            measured=5,
            referenceExact=5,
            exact=5,
            issues=[],
            active=dict(measured=3),
            timing=dict(deltaMs=0),
        ),
        wheel=dict(status="observed"),
    )


def baseline() -> Record:
    result = verified()
    result.update(spec())
    result["clock"].update(status="different", exact=2, timing=dict(deltaMs=16))
    return result


def parameters(tmp_path: Path) -> tuple[Path, bytes]:
    path = tmp_path / "delay.json"
    raw = b'{  "schema" : "ui-clone/reveal-delay-v1", "delayMs" : 32 }\n\n'
    path.write_bytes(raw)
    return path, raw


@pytest.mark.parametrize("wrapped", [False, True])
def test_trace_accepts_ordered_numeric_inputs(tmp_path: Path, wrapped: bool) -> None:
    path = tmp_path / "trace.json"
    inputs = [dict(ms=0, deltaY=100), dict(ms=125.5, deltaY=-80)]
    path.write_text(json.dumps(dict(inputs=inputs) if wrapped else inputs))
    assert audit.read_trace(path) == inputs


@pytest.mark.parametrize(
    "value",
    [
        [],
        {},
        [dict(ms=1, deltaY=10)],
        [dict(ms=0, deltaY=0)],
        [dict(ms=True, deltaY=2)],
        [dict(ms=0, deltaY=10, extra=1)],
        [dict(ms=0, deltaY=1), dict(ms=0, deltaY=1)],
        [dict(ms=0, deltaY=1), dict(ms=60001, deltaY=1)],
        [dict(ms=0, deltaY=float("inf"))],
        [dict(ms=0, deltaY=float("nan"))],
        [dict(ms=0, deltaY=1000001)],
        ["input"],
        [dict(ms=0, deltaY=1)] * 257,
    ],
)
def test_malformed_traces_fail_before_recording(tmp_path: Path, value: Any) -> None:
    path = tmp_path / "trace.json"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        audit.read_trace(path)


@pytest.mark.parametrize("failure", ["exit", "timeout", "missing", "json"])
def test_failed_recorder_always_leaves_a_diagnostic_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(audit, "FILES", ["fixture.txt"])
    (tmp_path / "fixture.txt").write_text("frozen comparator")
    out = tmp_path / "audit"

    def record(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        if failure == "json":
            (out / "capture.json").write_text("{")
        return subprocess.CompletedProcess(
            command, 2 if failure == "exit" else 0, "", "launch failed" if failure == "exit" else ""
        )

    result = audit.measure(spec(), out, record)
    saved = json.loads((out / "motion.json").read_text())
    assert saved == result
    assert result["executionError"] is True and result["status"] == "unmeasurable"
    assert not result["acceptanceEligible"] and not result["wholeCloneCertified"]
    assert (out / "request.json").is_file()
    assert "UNMEASURABLE" in (out / "motion.html").read_text()
    assert result["reason"]


def test_aborted_wheel_setup_keeps_capture_failure(tmp_path: Path) -> None:
    request = spec()
    first = dict(
        url=request["reference"],
        status="unmeasurable",
        issues=["Wheel setup position unreachable\n    at eval"],
    )
    result = audit.summarize({**request, "clock": {}, "wheel": {"a": first}}, request, tmp_path)
    assert result["wheel"]["status"] == "unmeasurable"
    assert result["wheel"]["issues"] == ["a: Wheel setup position unreachable"]


@pytest.mark.parametrize("status", ["blocked", "inconclusive", "clear"])
def test_post_failure_observation_is_advice_only(tmp_path: Path, status: str) -> None:
    request = spec()
    diagnostic = dict(
        schemaVersion=1, status=status, diagnosticOnly=True, acceptanceEligible=False,
        reasons=["active-animation"] if status != "clear" else [],
    )
    first = dict(status="unmeasurable", issues=["original failure"], afterFailure=diagnostic)
    data = {**request, "clock": {"a": first}, "wheel": {}}
    result = audit.summarize(data, request, tmp_path)
    assert result["status"] == "unmeasurable"
    assert result["clock"]["issues"] == ["a: original failure"]
    assert ("active-animation" in audit.render_input_report(result)) is (status != "clear")
    diagnostic["acceptanceEligible"] = True
    assert not audit.summarize(data, request, tmp_path)["advice"]


def test_candidate_redirect_cannot_be_counted_as_observed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = spec()
    arms = {k: dict(url=request["reference"]) for k in "abc"}
    data = {**request, "clock": copy.deepcopy(arms), "wheel": copy.deepcopy(arms)}
    monkeypatch.setattr(
        audit, "compare_frames", lambda *_a, **_k: pytest.fail("redirect reached comparator")
    )
    monkeypatch.setattr(
        audit, "compare_wheel", lambda *_a, **_k: pytest.fail("redirect reached comparator")
    )
    result = audit.summarize(data, request, tmp_path)
    assert result["status"] == "unmeasurable"
    assert all(
        "Unexpected candidate destination" in result[group]["issues"]
        for group in ("clock", "wheel")
    )


def test_successful_repair_checks_fresh_cadence_and_reversal(tmp_path: Path) -> None:
    path, raw = parameters(tmp_path)
    requests: list[Record] = []

    def measure(request: Record, out: Path) -> Record:
        requests.append(copy.deepcopy(request))
        assert json.loads(path.read_text())["delayMs"] == 16
        return verified()

    result = repair.trial(path, raw, baseline(), tmp_path, measure)
    assert result["status"] == "retained"
    assert len(requests) == 2
    assert requests[0] == spec()
    assert requests[1]["options"]["stepMs"] == 13
    assert [i["deltaY"] for i in requests[1]["inputs"]] == [400, -400, 400]
    assert (tmp_path / "original-delay.json").read_bytes() == raw
    assert json.loads(path.read_text())["delayMs"] == 16


@pytest.mark.parametrize("stage", ["trial", "holdout"])
@pytest.mark.parametrize("defect", ["frames", "wheel", "onset", "reference"])
def test_repair_regression_restores_exact_original_bytes(
    tmp_path: Path, stage: str, defect: str
) -> None:
    path, raw = parameters(tmp_path)
    calls = []

    def measure(request: Record, out: Path) -> Record:
        calls.append(out.name)
        result = verified()
        if out.name == stage:
            if defect == "frames":
                result["clock"]["exact"] = 4
            if defect == "wheel":
                result["wheel"]["status"] = "different"
            if defect == "onset":
                result["clock"]["timing"]["deltaMs"] = 13
            if defect == "reference":
                result["clock"]["referenceExact"] = 4
        return result

    result = repair.trial(path, raw, baseline(), tmp_path, measure)
    assert result["status"] == "reverted"
    assert stage in result["reason"]
    assert calls == (["trial"] if stage == "trial" else ["trial", "holdout"])
    assert path.read_bytes() == raw


def test_measurement_exception_rolls_back_original_bytes(tmp_path: Path) -> None:
    path, raw = parameters(tmp_path)

    def measure(request: Record, out: Path) -> Record:
        raise RuntimeError("probe interrupted")

    with pytest.raises(RuntimeError, match="probe interrupted"):
        repair.trial(path, raw, baseline(), tmp_path, measure)
    assert path.read_bytes() == raw


def test_concurrent_user_edit_survives_failed_repair(tmp_path: Path) -> None:
    path, raw = parameters(tmp_path)
    concurrent = b'{"schema":"ui-clone/reveal-delay-v1","delayMs":99}\n'

    def measure(request: Record, out: Path) -> Record:
        path.write_bytes(concurrent)
        result = verified()
        result["clock"]["exact"] = 4
        return result

    with pytest.raises(ValueError, match="Preserve the concurrent edit"):
        repair.trial(path, raw, baseline(), tmp_path, measure)
    assert path.read_bytes() == concurrent


def test_concurrent_user_edit_survives_successful_measurements(tmp_path: Path) -> None:
    path, raw = parameters(tmp_path)
    concurrent = b'{"schema":"ui-clone/reveal-delay-v1","delayMs":99}\n'

    def measure(request: Record, out: Path) -> Record:
        if out.name == "holdout":
            path.write_bytes(concurrent)
        return verified()

    with pytest.raises(ValueError, match="concurrent edit"):
        repair.trial(path, raw, baseline(), tmp_path, measure)
    assert path.read_bytes() == concurrent


def test_exception_with_concurrent_edit_preserves_user_bytes(tmp_path: Path) -> None:
    path, raw = parameters(tmp_path)
    concurrent = b'{"schema":"ui-clone/reveal-delay-v1","delayMs":99}\n'

    def measure(request: Record, out: Path) -> Record:
        path.write_bytes(concurrent)
        raise RuntimeError("interrupted during user edit")

    with pytest.raises(ValueError, match="Preserve the concurrent edit"):
        repair.trial(path, raw, baseline(), tmp_path, measure)
    assert path.read_bytes() == concurrent


def test_stale_repair_input_never_overwrites_concurrent_edit(tmp_path: Path) -> None:
    path, raw = parameters(tmp_path)
    concurrent = b'{"schema":"ui-clone/reveal-delay-v1","delayMs":99}\n'
    path.write_bytes(concurrent)

    def measure(request: Record, out: Path) -> Record:
        pytest.fail("A stale repair must not invoke measurement")

    with pytest.raises(ValueError, match="Preserve the concurrent edit"):
        repair.trial(path, raw, baseline(), tmp_path, measure)
    assert path.read_bytes() == concurrent
