"""Per-frame materialization guards avoid a Python start-up per frame."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from PIL import Image

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/video-transition-compare.sh"


def _guard_source() -> str:
    source = SCRIPT.read_text()
    return "guard_materialization() {" + source.split("guard_materialization() {", 1)[1].split(
        "\nstop_on_resource_receipt()", 1)[0]


def _run(tmp_path: Path, call: str, *, env: dict[str, str] | None = None,
         df_free_kib: list[int] | None = None) -> subprocess.CompletedProcess[str]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    # A Python start-up per frame is the cost under test: make it observable.
    marker = tmp_path / "python-calls"
    python = fake_bin / "python3"
    python.write_text(f'#!/usr/bin/env bash\necho "$@" >> {shlex.quote(str(marker))}\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    if df_free_kib:
        counter = tmp_path / "df-count"
        df = fake_bin / "df"
        df.write_text(
            "#!/usr/bin/env bash\n"
            f"n=$(cat {shlex.quote(str(counter))} 2>/dev/null || echo 0)\n"
            f"echo $((n + 1)) > {shlex.quote(str(counter))}\n"
            f"values=({' '.join(str(v) for v in df_free_kib)})\n"
            "i=$n; [ \"$i\" -lt \"${#values[@]}\" ] || i=$((${#values[@]} - 1))\n"
            'echo "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
            'echo "fake 1 1 ${values[$i]} 1% /"\n'
        )
        df.chmod(0o755)
    harness = (
        "set -euo pipefail\n"
        f"OUT_DIR={shlex.quote(str(tmp_path))}\nFPS=60\n"
        + _guard_source() + "\n" + call + "\n"
    )
    return subprocess.run(["bash", "-c", harness], capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, PATH=f"{fake_bin}{os.pathsep}{os.environ['PATH']}", **(env or {})))


def test_single_and_reserve_guards_run_without_python(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    frame.write_bytes(b"x" * 100)
    out = tmp_path / "out.txt"
    result = _run(tmp_path, f"guard_materialization ph single {shlex.quote(str(frame))} cp {shlex.quote(str(frame))} {shlex.quote(str(out))}\n"
                  "guard_materialization ph reserve /nonexistent\necho done",
                  env={"UI_CLONE_VMC_MIN_FREE_BYTES": "1024"})
    assert result.returncode == 0, result.stderr
    assert out.read_bytes() == b"x" * 100
    assert not (tmp_path / "python-calls").exists()


def test_producer_status_is_returned_unchanged(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    frame.write_bytes(b"x")
    result = _run(tmp_path, f"rc=0; guard_materialization ph single {shlex.quote(str(frame))} bash -c 'exit 7' || rc=$?\necho rc=$rc",
                  env={"UI_CLONE_VMC_MIN_FREE_BYTES": "1024"})
    assert "rc=7" in result.stdout


def test_insufficient_headroom_uses_the_python_guard_and_blocks(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    Image.new("RGB", (4, 4)).save(frame)
    ran = tmp_path / "ran"
    result = _run(tmp_path, f"guard_materialization low-space single {shlex.quote(str(frame))} touch {shlex.quote(str(ran))}",
                  env={"UI_CLONE_VMC_MIN_FREE_BYTES": "9999999999999999"})
    assert result.returncode == 2
    assert not ran.exists()
    assert json.loads((tmp_path / "resource-status.json").read_text())["phase"] == "low-space"


def test_reserve_crossed_by_the_producer_hands_off_to_the_python_guard(tmp_path: Path) -> None:
    frame = tmp_path / "f-000001.png"
    Image.new("RGB", (4, 4)).save(frame)
    # Ample free space before the producer (1 GiB), below the 512 MiB reserve
    # right after it (1 MiB): the authoritative Python guard must re-check (and
    # own the receipt). It sees the real disk here, so the producer status wins.
    result = _run(tmp_path, f"rc=0; guard_materialization crossing single {shlex.quote(str(frame))} bash -c 'exit 3' || rc=$?\necho rc=$rc",
                  env={"UI_CLONE_VMC_MIN_FREE_BYTES": str(512 * 1024 * 1024)},
                  df_free_kib=[1024 * 1024, 1024])
    assert "rc=3" in result.stdout, result.stdout + result.stderr
    assert (tmp_path / "python-calls").exists()


def test_reserve_call_with_a_producer_stays_supervised_and_runs_it(tmp_path: Path) -> None:
    ran = tmp_path / "ran"
    result = _run(tmp_path, f"guard_materialization ref-extraction reserve /nonexistent touch {shlex.quote(str(ran))}",
                  env={"UI_CLONE_VMC_MIN_FREE_BYTES": "1024"})
    assert result.returncode == 0, result.stderr
    assert ran.exists()
    assert (tmp_path / "python-calls").exists()
