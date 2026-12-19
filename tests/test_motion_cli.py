"""Standalone motion diagnostics keep evidence, identity and timing scoped."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from test_replay_track import _pin_baseline, _valid_scroll_action_track

from ui_clone.fast import motion


def _write(out: Path, name: str, track: dict[str, Any]) -> None:
    (out / f"{name}.json").write_text(json.dumps(track))


def _setup(out: Path) -> dict[str, Any]:
    ref = _valid_scroll_action_track()
    for name in ("reference", "repeat", "candidate"):
        _write(out, name, ref)
    return ref


@pytest.mark.parametrize("url,expected", [(None, "observed"), ("https://test.example", "match")])
def test_healthy_recording(tmp_path: Path, url: str | None, expected: str) -> None:
    _setup(tmp_path)
    report: dict[str, Any] = {"implementationUrl": url}
    motion._grade(report, tmp_path, {})
    assert report["status"] == expected and report["referenceRepeated"]
    if url:
        assert report["comparison"]["matchedPairs"] == report["comparison"]["totalPairs"] == 147


@pytest.mark.parametrize("defect", ["reference", "repeat", "candidate", "identity", "timing"])
def test_invalid_or_drifting_recordings_cannot_pass(tmp_path: Path, defect: str) -> None:
    track = _setup(tmp_path)
    meta: dict[str, Any] = {}
    if defect == "timing":
        meta = {"timings": [{"property": "opacity"}], "repeat": {"timings": []}}
    elif defect == "identity":
        track["node"]["fingerprint"]["text"] = "Unrelated"
        _write(tmp_path, "candidate", track)
    else:
        track["baseline"]["trackSha256"] = "b" * 64
        _write(tmp_path, defect, track)
    with pytest.raises(ValueError):
        motion._grade({"implementationUrl": "https://test.example"}, tmp_path, meta)


def test_duration_change_is_observable_without_pair_score(tmp_path: Path) -> None:
    ref = _setup(tmp_path)
    candidate = copy.deepcopy(ref)
    candidate["trigger"]["denominatorMs"] = 500
    for sample in candidate["samples"]:
        sample["elapsedMs"] /= 2
    _write(tmp_path, "candidate", candidate)
    report: dict[str, Any] = {"implementationUrl": "https://test.example"}
    motion._grade(report, tmp_path, {})
    assert report["status"] == "different" and "500 ms" in report["reason"]
    assert report["comparison"]["totalPairs"] == 0


def test_stationary_requires_real_coverage_and_matching_start(tmp_path: Path) -> None:
    ref = _setup(tmp_path)
    first = ref["samples"][0]
    stationary = {
        "fingerprint": ref["node"]["fingerprint"], "baselineSha": ref["baseline"]["trackSha256"],
        "beforeObservation": {k: first[k] for k in ("properties", "box")},
        "scrollY": 700, "frameTimes": list(range(20, 2001, 20)),
    }
    report: dict[str, Any] = {"implementationUrl": "https://test.example"}
    motion._grade(report, tmp_path, {"candidate": {"stationary": stationary}})
    assert report["status"] == "different" and "comparison" not in report and "candidate" not in report
    issue: dict[str, Any]
    for issue in ({"scrollY": 100}, {"beforeObservation": {}}, {"fingerprint": {}},
                  {"frameTimes": list(range(20, 1981, 20))},
                  {"frameTimes": list(range(1, 40))}, {"frameTimes": [*range(1, 30), 2001]}):
        with pytest.raises(ValueError):
            motion._stationary_difference(ref, {**stationary, **issue})
    ref["samples"][-1]["properties"] = first["properties"]
    _pin_baseline(ref)
    with pytest.raises(ValueError, match="endpoint"):
        motion._stationary_difference(ref, {**stationary, "baselineSha": ref["baseline"]["trackSha256"]})


def test_unsupported_candidate_retains_reference(tmp_path: Path) -> None:
    _setup(tmp_path)
    report: dict[str, Any] = {"implementationUrl": "https://test.example"}
    with pytest.raises(ValueError, match="missing node"):
        motion._grade(report, tmp_path, {"candidate": {"error": "missing node"}})
    assert report["referenceRepeated"] and "candidate" not in report


def test_design_export_only_simple_safe_effects() -> None:
    timing = {"property": "opacity", "easing": "ease-in", "durationMs": 100, "delayMs": 10,
              "keyframeEasings": ["linear", "linear"]}
    assert "duration: 100ms" in motion._design_fragment([timing])
    for defect in ({"property": "evil\n---"}, {"keyframeEasings": ["steps(4)"]}, {"delayMs": -10},
                   {"easing": "evil\n---"}):
        assert not motion._design_fragment([{**timing, **defect}])


@pytest.mark.parametrize("bad", [
    ["--against", "file:///tmp/x"], ["--against", "https://user:pass@example.com"],
    ["--end-px", "0"], ["--selector", " "], ["--driver", "virtual-clock"],
    ["--duration-ms", "320"], ["--transport", "lenis-wheel"], ["--ready-wait-ms", "31000"],
    ["--setup-ms", "1200"],
    ["--wheel-boundary-px", "50"],
    ["--driver", "input-audit", "--against", "https://impl.test", "--duration-ms", "800", "--wheel-boundary-px", "200"],
    ["--driver", "input-audit", "--against", "https://impl.test", "--duration-ms", "800", "--setup-ms", "-1"],
])
def test_reject_before_recording(tmp_path: Path, bad: list[str]) -> None:
    out = tmp_path / "new"
    assert motion.main(["https://test.example", "--selector", "#a", "--out", str(out), *bad]) == 2
    assert not out.exists()


def test_cannot_overwrite_old_report(tmp_path: Path) -> None:
    (tmp_path / "motion.json").write_text("old")
    assert motion.main(["https://test.example", "--selector", "#a", "--out", str(tmp_path)]) == 2
    assert (tmp_path / "motion.json").read_text() == "old"


def test_timeout_interrupts_descendants(tmp_path: Path) -> None:
    import subprocess
    import sys

    marker = tmp_path / "child-cleanup"
    child = (
        "import signal, sys, time\n"
        "from pathlib import Path\n"
        "def cleanup(*args):\n"
        "    Path(sys.argv[1]).write_text('closed')\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGINT, cleanup)\n"
        "time.sleep(12)\n"
    )
    parent = (
        "import subprocess, sys\n"
        "p = subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]])\n"
        "p.wait()\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        motion._record([sys.executable, "-c", parent, child, str(marker)], timeout=1.5)
    assert marker.read_text() == "closed"
