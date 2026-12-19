"""Real before-click image comparisons, with deterministic browser actions."""
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import entry_step, qa
from ui_clone.fast.checker_limits import passing_check_agrees
from ui_clone.fast.repair_plan import _qa_scope_args


@pytest.fixture
def pages(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state = {"r": {"state": "button", "url": "https://ref/"}, "i": {"state": "button", "url": "http://impl/"}}
    data: dict[str, Any] = {"state": state, "clicks": [], "colors": {"r": "red", "i": "red"}}

    def click(args: list[str]) -> CompletedProcess[str]:
        session = args[2]
        assert args == ["agent-browser", "--session", session, "click", ".enter"]
        data["clicks"].append(session)
        state[session]["state"] = "absent"
        if data.get("navigate"):
            state[session]["url"] += "another"
        return CompletedProcess(args, 0)

    def shot(session: str, path: Path) -> bool:
        Image.new("RGB", (160, 160), data["colors"][session]).save(path)
        return True

    monkeypatch.setattr(entry_step, "_state", lambda s, _sel: dict(state[s]))
    monkeypatch.setattr(qa, "_screenshot", shot)
    monkeypatch.setattr(qa, "_run_agent_browser", click)
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_: True)
    return data


def measure(folder: Path) -> dict[str, Any]:
    return entry_step.measure("r", "i", ".enter", folder, .03, .9)


def test_reachable_cover_and_repair(tmp_path: Path, pages: dict[str, Any]) -> None:
    row = measure(tmp_path)
    assert passing_check_agrees(row) and row["activated"]
    assert pages["clicks"] == ["r", "i"]
    row["cover"]["ssim"] = .5
    assert not passing_check_agrees(row)
    assert "--entry-selector '.enter button'" in _qa_scope_args(
        {"scope": {"acceptanceScope": "responsive", "entrySelector": ".enter button"}}
    )


def test_different_cover_still_attempts_body(tmp_path: Path, pages: dict[str, Any]) -> None:
    pages["colors"]["i"] = "blue"
    row = measure(tmp_path)
    assert not row["pass"] and row["activated"]
    assert row["status"] == "fail"


def test_ambiguous_or_asymmetric_entry(tmp_path: Path, pages: dict[str, Any]) -> None:
    for kind in ("absent", "blocked"):
        pages["state"]["i"]["state"] = kind
        assert not measure(tmp_path)["pass"]
    pages["state"]["r"]["state"] = pages["state"]["i"]["state"] = "absent"
    row = measure(tmp_path)
    assert row["pass"] and not row["activated"] and not pages["clicks"]


def test_redirect_cannot_discharge_entry(tmp_path: Path, pages: dict[str, Any]) -> None:
    pages["navigate"] = True
    assert not measure(tmp_path)["pass"]
    assert pages["clicks"] == ["r"]


def test_reload_replays_only_the_original_visible_button(tmp_path: Path, pages: dict[str, Any]) -> None:
    row = measure(tmp_path)
    assert entry_step.resume_after_reload("r", row, "ref", tmp_path)
    assert pages["clicks"] == ["r", "i"]
    pages["state"]["r"]["state"] = "button"
    assert entry_step.resume_after_reload("r", row, "ref", tmp_path)
    assert pages["clicks"] == ["r", "i", "r"]
    pages["state"]["r"]["state"] = "button"
    for k, v in [("url", "https://another/"), ("state", "blocked")]:
        pages["state"]["r"] = {**row["before"]["ref"], k: v}
        assert not entry_step.resume_after_reload("r", row, "ref", tmp_path)
    assert pages["clicks"] == ["r", "i", "r"]


def test_unproven_gate_excludes_reload_samples(
    tmp_path: Path, pages: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = measure(tmp_path)
    pages["state"]["r"]["state"] = "blocked"
    monkeypatch.setattr(qa, "_reload", lambda _: None)
    stats: dict[str, Any] = {"reloads": 0}
    assert qa.capture_reload_frames(
        "r", [{"offset": 0}], requested=1, width=1440, slice_dir=tmp_path, ref_root=tmp_path,
        gpu_selectors=[], hidden=False, intro_settle_ms=None, stats=stats, entry=row,
    ) == [[]]
    assert stats["unreadyEntries"] == ["ref-reload1"]
