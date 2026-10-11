"""agent-browser-preflight.sh pure-logic guards.

Reaping requires explicit ownership and never prunes global registrations.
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
    """Without UI_CLONE_AB_REAP=1 reaping must not touch anything."""
    (tmp_path / "live.engine").write_text("x")
    proc = _bash("ab_reap", env={"AGENT_BROWSER_HOME": str(tmp_path)})
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "live.engine").exists()


def test_reap_requires_run_ownership_manifest() -> None:
    proc = _bash("ab_reap", env={"UI_CLONE_AB_REAP": "1"})
    assert proc.returncode == 2
    assert "missing run ownership manifest" in proc.stderr


def test_no_global_process_cleanup() -> None:
    source = LIB.read_text()
    assert "pkill" not in source
    assert "close --all" not in source
    assert "_ab_prune_engines" not in source
