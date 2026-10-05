"""Regression: hover/click recorders must wait for a gated intro after `record start`.

`agent-browser record start` opens a fresh browser context, which reloads the
page. On a site with a first-visit boot cover and scroll lock (observed:
laurens.art, ~10.7s intro), the recorder probed the hover/click target ROI
immediately after the reload, while the nav was still hidden behind the cover,
so every target was reported UNMEASURABLE ("reference hover target ROI capture
failed"). The measured settle was also unreachable: the intro-settle helper only
read the removed pipeline's clonability report, not default-flow recon.json.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTRO_LIB = ROOT / "skills" / "visual-debug" / "scripts" / "lib" / "intro-settle.sh"
VTC = ROOT / "scripts" / "verify" / "video-transition-compare.sh"
WRAPPERS = [
    ROOT / "skills" / "visual-debug" / "scripts" / "hover-state-compare.sh",
    ROOT / "skills" / "visual-debug" / "scripts" / "click-state-compare.sh",
]


def _settle(ref_dir: Path, floor: int = 0, env: dict[str, str] | None = None) -> str:
    run_env = {k: v for k, v in os.environ.items() if k != "UI_CLONE_INTRO_SETTLE_MS"}
    run_env.update(env or {})
    out = subprocess.run(
        ["bash", "-c", f'source "{INTRO_LIB}"; intro_settle_wait_ms "$1" "$2"', "_", str(ref_dir), str(floor)],
        capture_output=True, text=True, timeout=30, env=run_env, check=True,
    )
    return out.stdout.strip()


def test_intro_settle_falls_back_to_recon_json(tmp_path: Path) -> None:
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": 10723}), encoding="utf-8")
    assert _settle(tmp_path) == "10723"
    assert _settle(tmp_path, floor=12000) == "12000"
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": 99999}), encoding="utf-8")
    assert _settle(tmp_path) == "15000"


def test_clonability_report_and_env_keep_precedence(tmp_path: Path) -> None:
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": 10723}), encoding="utf-8")
    (tmp_path / "clonability-report.json").write_text(
        json.dumps({"verification": {"introSettleMs": 4200}}), encoding="utf-8"
    )
    assert _settle(tmp_path) == "4200"
    assert _settle(tmp_path, env={"UI_CLONE_INTRO_SETTLE_MS": "1234"}) == "1234"


def test_missing_measurement_keeps_floor(tmp_path: Path) -> None:
    assert _settle(tmp_path, floor=2500) == "2500"
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": None}), encoding="utf-8")
    assert _settle(tmp_path) == "0"


def _wait_fn() -> str:
    code = VTC.read_text(encoding="utf-8")
    start = code.index("wait_post_record_settle() {")
    end = code.index("\n}\n", start) + len("\n}")
    return code[start:end]


def _run_wait(tmp_path: Path, value: str) -> str:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "calls.log"
    stub = bin_dir / "agent-browser"
    stub.write_text(f'#!/usr/bin/env bash\necho "$*" >> "{log}"\n', encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", UI_CLONE_INTRO_SETTLE_MS=value)
    subprocess.run(
        ["bash", "-c", _wait_fn() + '\nwait_post_record_settle "s1-orig"'],
        env=env, capture_output=True, text=True, timeout=30, check=True,
    )
    return log.read_text(encoding="utf-8") if log.exists() else ""


def test_post_record_wait_uses_measured_settle(tmp_path: Path) -> None:
    assert _run_wait(tmp_path, "10723").strip() == "--session s1-orig wait 10723"


def test_post_record_wait_is_clamped_and_skips_zero(tmp_path: Path) -> None:
    clamp_dir = tmp_path / "clamp"
    clamp_dir.mkdir()
    assert "wait 15000" in _run_wait(clamp_dir, "99999")
    zero_dir = tmp_path / "zero"
    zero_dir.mkdir()
    assert _run_wait(zero_dir, "0") == ""
    junk_dir = tmp_path / "junk"
    junk_dir.mkdir()
    assert _run_wait(junk_dir, "abc") == ""


def test_every_recording_side_waits_before_probing_targets() -> None:
    code = VTC.read_text(encoding="utf-8")
    for side, video in (("orig", "ref-video"), ("impl", "impl-video"), ("refcal", "refcal-video")):
        epoch = code.index(f'start_record_epoch "${{SESSION}}-{side}" "$OUT_DIR/{video}"')
        wait = code.index(f'wait_post_record_settle "${{SESSION}}-{side}"', epoch)
        masks = code.index(f'mask_dynamic_selectors "${{SESSION}}-{side}"', epoch)
        roi = code.index("capture_target_roi", epoch)
        assert epoch < wait < masks < roi, side


def test_wrappers_export_settle_from_ref_dir(tmp_path: Path) -> None:
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": 10723}), encoding="utf-8")
    for wrapper in WRAPPERS:
        code = wrapper.read_text(encoding="utf-8")
        start = code.index("# Recorder contexts reload the page")
        end = code.index("\nfi\n", start) + len("\nfi")
        block = code[start:end].replace(
            '"$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/intro-settle.sh"', f'"{INTRO_LIB}"'
        )
        env = {k: v for k, v in os.environ.items() if k != "UI_CLONE_INTRO_SETTLE_MS"}
        env["REF_DIR"] = str(tmp_path)
        out = subprocess.run(
            ["bash", "-c", block + '\necho "$UI_CLONE_INTRO_SETTLE_MS"'],
            env=env, capture_output=True, text=True, timeout=30, check=True,
        )
        assert out.stdout.strip() == "10723", wrapper.name
