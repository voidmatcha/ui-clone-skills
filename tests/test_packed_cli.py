"""The npm archive must run on its own: a script missing from the `files` list only fails after publishing."""

from __future__ import annotations

import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def packed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    npm = shutil.which("npm")
    if npm is None:
        pytest.skip("npm is not installed")
    out = tmp_path_factory.mktemp("pack")
    done = subprocess.run(
        [npm, "pack", "--ignore-scripts", "--pack-destination", str(out)],
        cwd=ROOT, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
    (archive,) = out.glob("*.tgz")
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")
    return out / "package"


@pytest.mark.parametrize(
    ("args", "expect"),
    [
        (["--help"], "find-motion"),
        (["root"], "package"),
        (["check-motion", "--help"], "check-motion.mjs --url"),
        (["find-motion", "--help"], "find-motion.mjs --url"),
        (["fit-motion", "--help"], "motion-fit --scroll-layers"),
    ],
)
def test_packed_cli_runs_each_node_command(packed: Path, args: list[str], expect: str) -> None:
    node = shutil.which("node")
    assert node is not None
    # Run from the archive's parent, so that nothing resolves from the checkout.
    done = subprocess.run(
        [node, str(packed / "bin" / "ui-clone"), *args],
        cwd=packed.parent, capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert expect in done.stdout + done.stderr
