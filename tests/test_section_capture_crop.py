"""Failed or malformed crops must not become usable section evidence."""
import subprocess
from pathlib import Path

import pytest

from ui_clone import section_capture as capture


@pytest.mark.parametrize("failure", ["exit", "dimensions"])
def test_crop_rejects_command_failure_and_wrong_dimensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if args[1] == "identify":
            return subprocess.CompletedProcess(args, 0, "1440 900", "")
        return subprocess.CompletedProcess(args, 1 if failure == "exit" else 0, "", "crop failed")

    monkeypatch.setattr(capture.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="crop failed|dimensions mismatch"):
        capture._run_crop(tmp_path / "image.png", {"width": 500, "height": 300, "left": 0}, 50)


def test_crop_accepts_visible_partial_overlap_dimensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    probes = iter(["1440 900", "500 200"])

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if args[1] == "identify":
            return subprocess.CompletedProcess(args, 0, next(probes), "")
        assert args[3] == "500x200+0+0"
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(capture.subprocess, "run", run)
    capture._run_crop(tmp_path / "image.png", {"width": 500, "height": 300, "left": 0}, -100)
