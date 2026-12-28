"""Exercise the recorder against a browser that fails after delivering evidence."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ui_clone.fast.native_trace import CAPTURE


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
@pytest.mark.parametrize("failure", ["reject", "stall", "none"])
def test_capture_keeps_rows_and_capture_errors_after_close(tmp_path: Path, failure: str) -> None:
    source = CAPTURE.read_text()
    start = source.index("import { loadMotionRuntime }")
    end = source.index("function install(")
    # Use a short real timer. Keep a handle open when closing stalls.
    stub = """
const plan = JSON.parse(fs.readFileSync(0, 'utf8'));
const playwrightVersion = 'test';
const readWebglRenderer = async () => null;
const close = async () => {
  if (plan.failure === 'reject') throw Error('close rejected');
  if (plan.failure === 'stall') {
    setInterval(() => {}, 500);
    await new Promise(() => {});
  }
};
const browser = {
  version: () => 'test', close,
  newContext: async () => ({close, newPage: async () => {throw Error('capture failed');}}),
};
"""
    script = tmp_path / "capture.mjs"
    script.write_text((source[:start] + stub + source[end:]).replace("10000", "20"))
    result = subprocess.run(
        ["node", str(script)], input=json.dumps({"out": str(tmp_path), "failure": failure}),
        text=True, capture_output=True, timeout=4, check=True,
    )
    for side in "abc":
        problems = json.loads((tmp_path / f"{side}.json").read_text())["problems"]
        assert problems[0] == "capture failed"
        if failure == "none":
            assert len(problems) == 1
        else:
            assert problems[1].startswith(f"{side}: close")
    assert bool(result.stderr) == (failure != "none")
    # A failure to persist the evidence itself must still fail the process.
    repeat = subprocess.run(
        ["node", str(script)], input=json.dumps({"out": str(tmp_path), "failure": failure}),
        text=True, capture_output=True, timeout=4,
    )
    assert repeat.returncode != 0 and "EEXIST" in repeat.stderr
