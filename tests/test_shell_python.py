"""Shell scripts start Python modules that need 3.11, whatever `python3` is first on PATH."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODERN = "ui_clone.fast.scroll_entry", "ui_clone.fast.experience", "ui_clone.fast.motion_receipts"


def _run(tmp_path: Path, script: str, *, uv: bool = True) -> subprocess.CompletedProcess[str]:
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "python3").write_text("#!/bin/sh\necho 'old python ran' >&2\nexit 1\n", encoding="utf-8")
    if uv:  # Stands for `uv run [options] python <arguments>`.
        (tools / "uv").write_text(
            f'#!/bin/bash\nwhile [ "$1" != python ]; do shift; done; shift\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    env = {**os.environ, "PATH": f"{tools}:/usr/bin:/bin"}
    return subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)


def test_scroll_entry_runs_when_python3_is_too_old(tmp_path: Path) -> None:
    done = _run(tmp_path, f'. "{ROOT}/scripts/lib/viewport.sh"; ab_scroll_entry missing.json https://a.test/ https://b.test/ 1440')
    assert "old python ran" not in done.stderr
    assert "ImportError" not in done.stderr and "missing.json" in done.stderr + done.stdout


def test_a_missing_python_is_named(tmp_path: Path) -> None:
    done = _run(tmp_path, f'. "{ROOT}/scripts/lib/python.sh"; ui_clone_python -m ui_clone.fast.scroll_entry', uv=False)
    assert done.returncode == 2
    assert "Python 3.11" in done.stderr


def test_a_modern_python_without_pillow_or_uv_still_runs(tmp_path: Path) -> None:
    script = f'. "{ROOT}/scripts/lib/python.sh"; ui_clone_python -c "print(1)"'
    (tmp_path / "PIL.py").write_text("raise ImportError\n", encoding="utf-8")
    modern = f'python3() {{ PYTHONPATH="{tmp_path}" "{sys.executable}" "$@"; }}; '
    done = _run(tmp_path, modern + script, uv=False)
    assert (done.returncode, done.stdout) == (0, "1\n"), done.stderr


def test_modules_that_need_a_modern_python_use_the_helper() -> None:
    direct = [f"{path.relative_to(ROOT)}:{number}" for base in ("skills", "scripts") for path in (ROOT / base).rglob("*.sh")
              for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
              if any(f"python3 -m {module}" in line for module in MODERN)]
    assert direct == []


def test_the_environment_is_found_without_home(tmp_path: Path) -> None:
    script = f'unset HOME XDG_CACHE_HOME UI_CLONE_HOOK_VENV; set -u; . "{ROOT}/scripts/lib/python.sh"; '
    done = _run(tmp_path, script + "ui_clone_python -c \"import os; print(os.environ['UV_PROJECT_ENVIRONMENT'])\"")
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("/") and done.stdout.endswith("/.cache/ui-clone-skills/hook-venv\n")
