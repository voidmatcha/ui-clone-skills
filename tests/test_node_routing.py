"""Keep browser tooling requirements separate from the supported CLI minimum."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_ci_separates_node20_diagnostics_from_node22_browser_dependencies() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    jobs = dict(re.findall(r"^  (\w+):\n(.*?)(?=^  \w+:\n|\Z)", workflow, re.MULTILINE | re.DOTALL))
    assert 'node-version: "20"' in jobs["test"]
    for job in ("integration", "socket"):
        assert 'node-version: "22"' in jobs[job]
        assert jobs[job].index("actions/setup-node@") < jobs[job].index("npm ci")
    assert '"node": ">=20"' in (ROOT / "package.json").read_text()


def test_package_verifier_separates_browser_processes(tmp_path: Path) -> None:
    log = tmp_path / "calls"
    node = tmp_path / "node"
    node.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$NODE_ROUTING_LOG"\n'
        'case "$*" in *--test-concurrency=1*) exit 47 ;; esac\n'
    )
    node.chmod(0o755)
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/verify/curve-fit-package.sh")],
        capture_output=True, text=True, timeout=5,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "NODE_ROUTING_LOG": str(log)},
    )
    assert result.returncode == 47, result.stderr
    calls = [line.split() for line in log.read_text().splitlines()]
    assert len(calls) == 3
    assert calls[1][:2] == ["--test", "--test-concurrency=2"]
    assert all(not name.endswith(".browser.test.mjs") for name in calls[1][2:])
    assert calls[2][:2] == ["--test", "--test-concurrency=1"]
    assert calls[2][2:] and all(name.endswith(".browser.test.mjs") for name in calls[2][2:])


@pytest.mark.parametrize(
    ("version", "existing", "success", "installed"),
    [("v20.20.0", False, False, False), ("v22.0.0", False, True, True),
     ("v20.20.0", True, True, False), ("unknown", False, False, False)],
)
def test_agent_browser_install_requires_node22_only_for_new_installations(
    version: str, existing: bool, success: bool, installed: bool,
) -> None:
    source = (ROOT / "install.sh").read_text()
    match = re.search(r"^ensure_agent_browser\(\) \{\n(?:.*\n)*?^\}\n", source, re.MULTILINE)
    assert match is not None
    probe = """
have() { [ "$1" = agent-browser ] && [ "$TEST_BROWSER_PRESENT" = 1 ]; }
node() { printf '%s\\n' "$TEST_NODE_VERSION"; }
npm() {
  if [ "$1" = list ]; then return 1; fi
  printf 'npm=%s\\n' "$*"
}
err() { printf '%s\\n' "$*" >&2; }
skip() { :; }
act() { :; }
ok() { :; }
""" + match.group(0) + "\nensure_agent_browser\n"
    result = subprocess.run(
        ["bash", "-c", probe], capture_output=True, text=True, timeout=5,
        env={**os.environ, "TEST_NODE_VERSION": version, "TEST_BROWSER_PRESENT": str(int(existing))},
    )
    assert (result.returncode == 0) is success, result.stderr
    assert ("npm=install -g agent-browser" in result.stdout) is installed
    if not success:
        assert "Installing agent-browser requires Node.js 22+" in result.stderr
