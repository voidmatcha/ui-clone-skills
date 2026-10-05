"""Delta-frame cleanup helper and up-front frame budget (no browser)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from ui_clone.frame_budget import estimate_extraction_bytes

REPO = Path(__file__).resolve().parent.parent
CLEAN = REPO / "skills/visual-debug/scripts/transition-frames-clean.sh"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(CLEAN), *args], capture_output=True, text=True)


def _tree(root: Path) -> Path:
    t = root / "transitions" / "t1"
    for name in ("ref-frames", "ref-delta-frames", "ref-delta-timing-frames", "impl-delta-frames"):
        (t / name).mkdir(parents=True)
        (t / name / "f-0001.png").write_bytes(b"x" * 100)
    (t / "ref-frames" / ".first-change").write_text("3")
    (t / "ref-delta-frames" / ".last-change").write_text("9")
    (t / "ref-delta-frames" / "verdict.json").write_text("{}")
    return t


def test_dry_run_deletes_nothing(tmp_path: Path) -> None:
    t = _tree(tmp_path)
    r = _run("--root", str(tmp_path), str(tmp_path / "transitions"))
    assert r.returncode == 0 and "200 bytes" in r.stdout
    assert (t / "ref-delta-frames" / "f-0001.png").exists()


def test_apply_deletes_only_delta_pngs_with_sources(tmp_path: Path) -> None:
    t = _tree(tmp_path)
    r = _run("--root", str(tmp_path), "--apply", str(tmp_path / "transitions"))
    assert r.returncode == 0
    assert not (t / "ref-delta-frames" / "f-0001.png").exists()
    assert not (t / "ref-delta-timing-frames" / "f-0001.png").exists()
    assert (t / "impl-delta-frames" / "f-0001.png").exists()  # no impl-frames source
    assert (t / "ref-frames" / "f-0001.png").exists()
    assert (t / "ref-frames" / ".first-change").exists()
    assert (t / "ref-delta-frames" / ".last-change").exists()
    assert (t / "ref-delta-frames" / "verdict.json").exists()


def test_refuses_path_outside_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    t = _tree(tmp_path)
    r = _run("--root", str(root), "--apply", str(t))
    assert r.returncode == 2 and "outside root" in r.stderr
    assert (t / "ref-delta-frames" / "f-0001.png").exists()


def test_estimate_scales_with_fps_duration_and_resolution() -> None:
    base = estimate_extraction_bytes(60, 5, 1440, 900, frame_bytes=121_000)
    assert base["frames"] == 300 and base["perFrameBytes"] == 121_000
    assert base["totalBytes"] == 121_000 * 300 * 7
    assert estimate_extraction_bytes(30, 5, 1440, 900, 121_000)["totalBytes"] * 2 == base["totalBytes"]
    assert estimate_extraction_bytes(60, 10, 1440, 900, 121_000)["totalBytes"] == base["totalBytes"] * 2
    assert estimate_extraction_bytes(60, 5, 720, 450, 121_000)["totalBytes"] * 4 == base["totalBytes"]
