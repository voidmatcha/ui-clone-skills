from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/verify/motion-benchmark.py'
spec = importlib.util.spec_from_file_location('motion_benchmark', SCRIPT)
assert spec and spec.loader
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_inconclusive_faults_stay_in_denominator() -> None:
    summary = benchmark.summarize([
        {'variant': 'reference', 'status': 'match'},
        {'variant': 'reference', 'status': 'unmeasurable'},
        {'variant': 'easing', 'status': 'different'},
        {'variant': 'duration', 'status': 'error'},
        {'variant': 'frozen', 'status': 'unmeasurable'},
        {'variant': 'distance', 'status': 'match'},
    ])
    assert summary['faultDetectionRate'] == 0.25
    assert summary['healthyFalseAlarmRate'] is None
    assert summary['faultInconclusive'] == 2
    assert summary['healthyInconclusive'] == 1
    assert summary['missedFaults'] == 1
    assert summary['allMeasured'] is False


def test_healthy_false_alarm_is_measured() -> None:
    summary = benchmark.summarize([
        {'variant': 'reference', 'status': 'match'},
        {'variant': 'reference', 'status': 'different'},
    ])
    assert summary['healthyFalseAlarmRate'] == 0.5
    assert summary['faultDetectionRate'] is None


@pytest.mark.parametrize('status,code', [('match', 0), ('different', 1), ('unmeasurable', 1)])
def test_engine_envelope_is_preserved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                      status: str, code: int) -> None:
    def run(command: list[str], *args: Any) -> Any:
        out = Path(command[command.index('--out') + 1])
        out.mkdir()
        (out / 'motion.json').write_text(json.dumps({'schemaVersion': 1, 'status': status,
                         'diagnosticOnly': True, 'wholeCloneCertified': False}))
        return type('Result', (), {'returncode': code})()
    monkeypatch.setattr(benchmark, 'execute_command', run)
    case = benchmark.run_case('http://127.0.0.1:1234/', 'easing', tmp_path / 'out', 20)
    assert case['status'] == status
    assert case['exitCode'] == code
    assert '--against' in case['command']


def test_missing_report_is_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(benchmark, 'execute_command', lambda *a, **k: type('Result', (), {'returncode': 0})())
    case = benchmark.run_case('http://127.0.0.1:1234/', 'duration', tmp_path / 'out', 20)
    assert case['status'] == 'error'
    assert 'motion.json' in case['error']


def test_report_escapes_engine_error() -> None:
    report = {'cases': [{'variant': '<script>', 'status': 'error', 'error': '<img src=x>'}],
              'summary': {}}
    document = benchmark.render_report(report)
    assert '<script>' not in document
    assert '&lt;img src=x&gt;' in document
    assert 'not measured' in document


def test_fixtures_keep_same_easing_inventory_and_endpoints() -> None:
    ref = (benchmark.FIXTURES / 'reference.html').read_text()
    variant = (benchmark.FIXTURES / 'easing.html').read_text()
    assert 'opacity 500ms linear, transform 500ms ease-in' in ref
    assert 'opacity 500ms ease-in, transform 500ms linear' in variant
    assert 'translateY(80px)' in ref and 'translateY(80px)' in variant


def test_timeout_retains_error_and_stops_owned_process(tmp_path: Path) -> None:
    import subprocess
    import sys
    with (tmp_path / 'engine.log').open('w') as log:
        with pytest.raises(subprocess.TimeoutExpired):
            benchmark.execute_command([sys.executable, '-c', 'import time; time.sleep(60)'], log, .1)
