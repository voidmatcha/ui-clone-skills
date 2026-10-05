"""agent-browser-preflight.sh pure-logic guards.

ab_reap's real global steps are destructive and daemon-dependent, so tests use
fake process tools. This locks the pure helpers and the strict reap contract:
  - _ab_prune_engines : stale *.engine pruning, scoped to a temp home
  - _ab_health_verdict: readyState string -> healthy/unhealthy verdict
  - ab_reap: waits until marked browser processes disappear before success
  - UI_CLONE_AB_REAP=0: true no-op (no destructive step or pruning)
"""
from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "skills" / "visual-debug" / "scripts" / "lib" / "agent-browser-preflight.sh"


def _bash(script: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    full = f'set -euo pipefail\nsource "{LIB}"\n{script}\n'
    base = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
    if env:
        base.update(env)
    return subprocess.run(
        ["bash", "-c", full], capture_output=True, text=True, timeout=120,
        check=False, env=base,
    )


def test_prune_engines_removes_only_engine_files(tmp_path: Path) -> None:
    for name in ("a.engine", "b.engine", "c.engine"):
        (tmp_path / name).write_text("x")
    (tmp_path / "keep.json").write_text("{}")
    proc = _bash(f'_ab_prune_engines "{tmp_path}"')
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "3", proc.stdout
    assert not list(tmp_path.glob("*.engine")), "all .engine files pruned"
    assert (tmp_path / "keep.json").exists(), "non-engine files untouched"


def test_prune_engines_empty_dir_returns_zero(tmp_path: Path) -> None:
    proc = _bash(f'_ab_prune_engines "{tmp_path}"')
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "0", proc.stdout


def test_health_verdict_accepts_readystate_values() -> None:
    for good in ('complete', '"complete"', 'interactive', 'loading', '"loading"'):
        proc = _bash(f'_ab_health_verdict {good!r}')
        assert proc.returncode == 0, f"{good!r} should be healthy: {proc.stderr}"


def test_health_verdict_rejects_empty_and_errors() -> None:
    for bad in ('', 'undefined', 'Failed to read: os error 35', 'null'):
        proc = _bash(f'_ab_health_verdict {bad!r}')
        assert proc.returncode == 1, f"{bad!r} should be unhealthy"


def test_reap_disabled_is_noop(tmp_path: Path) -> None:
    """UI_CLONE_AB_REAP=0 must return early — no prune, no destructive step."""
    (tmp_path / "live.engine").write_text("x")
    proc = _bash(
        'ab_reap',
        env={"UI_CLONE_AB_REAP": "0", "AGENT_BROWSER_HOME": str(tmp_path)},
    )
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "live.engine").exists(), "disabled reap must prune nothing"


def test_reap_default_is_noop(tmp_path: Path) -> None:
    """Without UI_CLONE_AB_REAP=1 the global reap must not touch anything."""
    (tmp_path / "live.engine").write_text("x")
    proc = _bash("ab_reap", env={"AGENT_BROWSER_HOME": str(tmp_path)})
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "live.engine").exists()


def test_reap_closes_all_and_waits_for_marked_processes(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "marked-process"
    state.write_text("alive")
    log = tmp_path / "commands.log"
    for name, body in {
        "agent-browser": 'printf "agent-browser %s\\n" "$*" >> "$AB_TEST_LOG"\n',
        "pgrep": '[ -f "$AB_TEST_STATE" ]\n',
        "pkill": 'printf "pkill %s\\n" "$*" >> "$AB_TEST_LOG"\nrm -f "$AB_TEST_STATE"\n',
    }.items():
        script = bin_dir / name
        script.write_text(f"#!/usr/bin/env bash\nset -euo pipefail\n{body}")
        script.chmod(0o755)
    engine_home = tmp_path / "home"
    engine_home.mkdir()
    (engine_home / "stale.engine").write_text("x")
    proc = _bash(
        "ab_reap",
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin",
            "AB_TEST_LOG": str(log),
            "AB_TEST_STATE": str(state),
            "AGENT_BROWSER_HOME": str(engine_home),
            "UI_CLONE_AB_REAP": "1",
        },
    )
    assert proc.returncode == 0, proc.stderr
    commands = log.read_text()
    assert "agent-browser close --all" in commands
    assert "pkill -TERM -f [a]gent-browser-chrome-" in commands
    assert not state.exists()
    assert not (engine_home / "stale.engine").exists()
