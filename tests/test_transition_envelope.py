"""Envelope timing verdicts on synthetic markers, plus a stubbed driver (no browser)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from ui_clone import transition_envelope as te

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "skills/visual-debug/scripts/transition-envelope.sh"


def _r(first: int, last: int, fps: float = 60.0) -> te.Receipt:
    return te.Receipt(first, last, fps)


# Reference onsets 60/66/72 (spread 6 -> tol 2), durations 30/36/42 (spread 12 -> tol 2).
REF = [_r(60, 90), _r(66, 102), _r(72, 114)]


def test_consistent_inside_range() -> None:
    res = te.evaluate(REF, [_r(62, 96), _r(66, 102), _r(70, 108)])
    assert res["status"] == "envelope-consistent"
    assert res["label"] == "range-consistent, not frame-equal, not a pass"
    assert res["reference"]["onset"]["medianFrames"] == 66


def test_tie_on_boundary_is_consistent() -> None:
    # Onset allowed 58..74 and duration 28..44: clone sits exactly on both edges.
    res = te.evaluate(REF, [_r(58, 86), _r(66, 102), _r(74, 118)])
    assert res["status"] == "envelope-consistent"


def test_one_frame_past_boundary_exceeds() -> None:
    res = te.evaluate(REF, [_r(57, 87), _r(66, 102), _r(70, 108)])
    assert res["status"] == "envelope-exceeded"
    assert [v["metric"] for v in res["violations"]] == ["onset"]
    assert res["violations"][0]["side"] == "below"
    assert res["violations"][0]["excessFrames"] == 1


def test_exceeded_on_duration_only() -> None:
    res = te.evaluate(REF, [_r(62, 98), _r(66, 106), _r(70, 130)])
    assert res["status"] == "envelope-exceeded"
    (v,) = res["violations"]
    assert (v["metric"], v["side"], v["excessFrames"]) == ("duration", "above", 16)
    assert v["excessS"] == pytest.approx(16 / 60, abs=1e-6)


def test_relative_tolerance_widens_for_large_spread() -> None:
    ref = [_r(0, 100), _r(0, 200), _r(0, 300)]  # duration spread 200 -> tol 30
    assert te.evaluate(ref, [_r(0, 100), _r(0, 200), _r(0, 329)])["status"] == "envelope-consistent"
    assert te.evaluate(ref, [_r(0, 100), _r(0, 200), _r(0, 331)])["status"] == "envelope-exceeded"


def test_fewer_than_three_is_unmeasurable() -> None:
    res = te.evaluate(REF[:2], REF)
    assert res["status"] == "unmeasurable"
    assert any("reference has 2 usable" in r for r in res["reasons"])


def test_bad_markers_are_not_counted() -> None:
    res = te.evaluate(REF, [_r(60, 90), _r(66, 102), _r(80, 70)])
    assert res["status"] == "unmeasurable"
    assert any("invalid markers" in r for r in res["reasons"])


def test_fps_mismatch_is_unmeasurable() -> None:
    res = te.evaluate(REF, [_r(60, 90, 30.0), _r(66, 102, 30.0), _r(72, 114, 30.0)])
    assert res["status"] == "unmeasurable"
    assert any("fps mismatch" in r for r in res["reasons"])


def test_identical_reference_is_unmeasurable() -> None:
    res = te.evaluate([_r(60, 90)] * 3, [_r(60, 90)] * 3)
    assert res["status"] == "unmeasurable"
    assert any("not a time-varying" in r for r in res["reasons"])


def test_too_wide_reference_is_unmeasurable() -> None:
    wide = [_r(10, 40), _r(10, 100), _r(10, 130)]  # duration spread 90 > median 90? equal -> ok
    assert te.evaluate(wide, wide)["status"] != "unmeasurable"
    wider = [_r(10, 20), _r(10, 40), _r(10, 130)]  # spread 110 > median 30
    res = te.evaluate(wider, wider)
    assert res["status"] == "unmeasurable"
    assert any("duration spread" in r for r in res["reasons"])
    onset = [_r(0, 30), _r(60, 90), _r(120, 150)]  # onset spread 2.0 s
    assert any("onset spread" in r for r in te.evaluate(onset, onset)["reasons"])


def test_baseline_shifts_onset() -> None:
    ref = [te.Receipt(f, f + 30 + 3 * k, 60.0, baseline_frame=f - 10)
           for k, f in enumerate((60, 66, 72))]
    res = te.evaluate(ref, ref)
    assert res["reference"]["onset"]["minFrames"] == 10
    assert res["reference"]["onset"]["spreadFrames"] == 0
    assert res["reference"]["duration"]["spreadFrames"] == 6


def test_summary_line_never_says_pass() -> None:
    line = te.summary_line(te.evaluate(REF, [_r(62, 98), _r(66, 106), _r(70, 130)]))
    assert "envelope-exceeded" in line and "duration above envelope by 0.267s" in line
    assert "range-consistent, not frame-equal, not a pass" in line
    assert "\n" not in line


def _frames(directory: Path, first: int, last: int) -> None:
    directory.mkdir(parents=True)
    (directory / ".first-change").write_text(f"{first}\n")
    (directory / ".last-change").write_text(f"{last}\n")


def test_cli_reads_marker_dirs(tmp_path: Path) -> None:
    args = ["--fps", "60", "--json-out", str(tmp_path / "e.json")]
    for i, (f, last) in enumerate([(60, 90), (66, 102), (72, 114)]):
        _frames(tmp_path / f"r{i}", f, last)
        _frames(tmp_path / f"c{i}", f + 1, last + 1)
        args += ["--ref", str(tmp_path / f"r{i}"), "--clone", str(tmp_path / f"c{i}")]
    assert te.main(args) == 0
    assert json.loads((tmp_path / "e.json").read_text())["status"] == "envelope-consistent"
    (tmp_path / "c0/.last-change").write_text("x\n")
    assert te.main(args) == 2


def _stub(tmp_path: Path, ref: list[tuple[int, int]], impl: list[tuple[int, int]]) -> Path:
    table = tmp_path / "table.json"
    table.write_text(json.dumps({"ref": ref, "impl": impl}))
    stub = tmp_path / "compare.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$1" >> "$STUB_SESSIONS"\n'
        'n=$(wc -l < "$STUB_SESSIONS")\n'
        'mkdir -p "$4/ref-frames" "$4/impl-frames"\n'
        "python3 - \"$4\" \"$n\" <<'PY'\n"
        "import json, os, sys\n"
        "t = json.load(open(os.environ['STUB_TABLE']))\n"
        "d, n = sys.argv[1], int(sys.argv[2]) - 1\n"
        "for side in ('ref', 'impl'):\n"
        "    f, l = t[side][n]\n"
        "    open(f'{d}/{side}-frames/.first-change', 'w').write(f'{f}\\n')\n"
        "    open(f'{d}/{side}-frames/.last-change', 'w').write(f'{l}\\n')\n"
        "PY\n"
        "exit 1\n"  # measured per-pair FAIL must be tolerated
    )
    return stub


def _drive(tmp_path: Path, stub: Path, *extra: str, free_env: dict[str, str] | None = None
           ) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    closes = tmp_path / "closes.txt"
    ab = bin_dir / "agent-browser"
    ab.write_text(f'#!/usr/bin/env bash\necho "$@" >> {closes}\n')
    ab.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{bin_dir}:{os.environ['PATH']}",
        TRANSITION_ENVELOPE_COMPARE=str(stub),
        STUB_SESSIONS=str(tmp_path / "sessions.txt"),
        STUB_TABLE=str(tmp_path / "table.json"),
        **(free_env or {}),
    )
    return subprocess.run(
        ["bash", str(DRIVER), "--session-prefix", "tenvt", *extra,
         "https://ref.test", "http://impl.test", str(tmp_path / "out"), "click:button"],
        capture_output=True, text=True, env=env, timeout=60, check=False,
    )


def test_driver_runs_repeats_and_reports(tmp_path: Path) -> None:
    ref = [(60, 90), (66, 102), (72, 114)]
    stub = _stub(tmp_path, ref, [(62, 96), (66, 102), (70, 108)])
    res = _drive(tmp_path, stub, "--assume-stochastic")
    assert res.returncode == 0, res.stderr
    out = tmp_path / "out"
    assert sorted(p.name for p in out.glob("repeat-*") if p.is_dir()) == [
        "repeat-01", "repeat-02", "repeat-03"]
    sessions = (tmp_path / "sessions.txt").read_text().split()
    assert sessions == ["tenvt-r01", "tenvt-r02", "tenvt-r03"]
    receipt = json.loads((out / "envelope.json").read_text())
    assert receipt["status"] == "envelope-consistent"
    assert receipt["stochasticEvidence"] == "assumed-by-caller"
    assert "not a pass" in (out / "envelope-result.txt").read_text()
    closed = (tmp_path / "closes.txt").read_text()
    assert "--session tenvt-r03-refcal close" in closed
    assert "--session tenvt-r01-orig close" in closed


def test_driver_exceeded_exit_code(tmp_path: Path) -> None:
    stub = _stub(tmp_path, [(60, 90), (66, 102), (72, 114)], [(62, 98), (66, 106), (70, 130)])
    res = _drive(tmp_path, stub, "--assume-stochastic")
    assert res.returncode == 1, res.stderr


def test_driver_refuses_without_stochastic_evidence(tmp_path: Path) -> None:
    res = _drive(tmp_path, _stub(tmp_path, [], []))
    assert res.returncode == 2
    assert "--source-root" in res.stderr
    assert not (tmp_path / "sessions.txt").exists()
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.js").write_text("const x = 1;\n")
    res = _drive(tmp_path, _stub(tmp_path, [], []), "--source-root", str(src))
    assert res.returncode == 2 and "no randomness primitives" in res.stderr
    (src / "a.js").write_text("const x = gsap.utils.random(-10, 10);\n")
    stub = _stub(tmp_path, [(60, 90), (66, 102), (72, 114)], [(60, 90), (66, 102), (72, 114)])
    res = _drive(tmp_path, stub, "--source-root", str(src))
    assert res.returncode == 0, res.stderr
    receipt = json.loads((tmp_path / "out/envelope.json").read_text())
    assert receipt["stochasticEvidence"].startswith("source-primitives:")


def test_driver_blocks_on_frame_budget(tmp_path: Path) -> None:
    stub = _stub(tmp_path, [], [])
    res = _drive(tmp_path, stub, "--assume-stochastic",
                 free_env={"UI_CLONE_VMC_MIN_FREE_BYTES": str(1 << 60)})
    assert res.returncode == 2
    assert "INCOMPLETE_RESOURCE_BLOCKED" in res.stderr
    status = json.loads((tmp_path / "out/resource-status.json").read_text())
    assert status["repeats"] == 3 and status["recordingStarted"] is False
    assert not (tmp_path / "sessions.txt").exists()


def test_driver_requires_three_repeats(tmp_path: Path) -> None:
    res = _drive(tmp_path, _stub(tmp_path, [], []), "--assume-stochastic", "--repeats", "2")
    assert res.returncode == 2 and ">= 3" in res.stderr
