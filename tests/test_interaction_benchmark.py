from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/verify/interaction-benchmark.py'
spec = importlib.util.spec_from_file_location('interaction_benchmark', SCRIPT)
assert spec and spec.loader
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_specs_retain_native_leave_and_video_progress_intervals() -> None:
    cases = {case['id']: case for case in benchmark.definitions()}
    assert cases['hover-exit']['steps'][-1]['action'] == 'move'
    assert cases['trigger']['steps'][1]['pixels'] == 100
    assert cases['frozen-video']['video'] is True
    assert cases['frozen-video']['steps'][-1]['action'] == 'wait'


def test_incomplete_runs_cannot_inflate_detection() -> None:
    summary = benchmark.summarize([
        {'variant': 'control', 'status': 'UNMEASURABLE'},
        {'variant': 'trigger', 'status': 'MISMATCH'},
        {'variant': 'hover-exit', 'status': 'UNMEASURABLE'},
        {'variant': 'frozen-video', 'status': 'MISSING'},
    ])
    assert summary['healthyInconclusive'] == 1
    assert summary['detectionRate'] == 1 / 3
    assert summary['faultInconclusive'] == 2
