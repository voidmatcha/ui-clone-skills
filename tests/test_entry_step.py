"""Real before-click image comparisons, with deterministic browser actions."""
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast import entry_step, qa, qa_calibration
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
        image = Image.new("RGB", (160, 160), data["colors"][session])
        if path.stem not in data.get("flat", ()):
            image.paste("white", (74, 76, 86, 84))
        image.save(path)
        return True

    monkeypatch.setattr(entry_step, "_state", lambda s, _sel: dict(state[s]))
    monkeypatch.setattr(entry_step, "GATE_LEAVE_S", 0.3)
    monkeypatch.setattr(qa, "_screenshot", shot)
    monkeypatch.setattr(qa, "_run_agent_browser", click)
    for module in (qa, qa_calibration):
        monkeypatch.setattr(module, "wait_intro_settle", lambda *_: True)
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


@pytest.mark.parametrize("flat", [{"ref", "impl", "repeat"}, {"repeat"}, {"impl"}])
def test_uniform_entry_keeps_raw_score_without_passing(
    tmp_path: Path, pages: dict[str, Any], flat: set[str],
) -> None:
    pages["flat"] = flat
    row = measure(tmp_path)
    assert row["activated"] and not row["pass"]
    assert row["status"] == ("fail" if flat == {"impl"} else "unmeasurable")
    assert row["cover"]["uniformRGB"] == {k: k in flat for k in ("ref", "repeat", "impl")}
    if len(flat) == 3:
        assert row["cover"]["ssim"] == 1
    row.update({"pass": True, "status": "pass"})
    row["cover"].update({"pass": True, "status": "pass", "unmeasurable": False})
    assert not passing_check_agrees(row)


@pytest.mark.parametrize("fault", ["still-covered", "late-cover", "different-document", "already-visible", "none", "slow-exit"])
def test_cover_identity_does_not_replace_target_access(
    tmp_path: Path, pages: dict[str, Any], monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    def observe(session: str, probe: str) -> dict[str, Any]:
        assert "#story" in probe
        post = session in pages["clicks"]
        state = "reachable" if post else "covered"
        origin = 10
        if session == "i":
            if not post and fault == "already-visible":
                state = "reachable"
            if post:
                pages["post"] = pages.get("post", 0) + 1
                if fault == "different-document":
                    origin += 1
                if fault == "slow-exit" and pages["post"] < 4:
                    state = "modal"
                if fault == "still-covered" or (pages["post"] == 2 and fault == "late-cover"):
                    state = "modal"
        return {"state": state, "origin": origin, "url": pages["state"][session]["url"], "count": 1}

    monkeypatch.setattr(entry_step, "GATE_LEAVE_S", 0.6)
    monkeypatch.setattr(qa, "_eval_text", observe)
    monkeypatch.setattr(qa, "_unwrap_eval_json", lambda value: value)
    row = entry_step.measure("r", "i", ".enter", tmp_path / "entry", .03, .9, target="#story")
    assert row["cover"]["ssim"] == 1
    assert row["pass"] == passing_check_agrees(row) == (fault in ("none", "slow-exit"))
    if fault == "slow-exit":
        assert row["access"]["impl"] == ["covered", "reachable", "reachable"]
    if fault == "already-visible":
        assert not pages["clicks"]
    if fault == "none":
        assert entry_step.resume_after_reload("i", row, "impl", tmp_path)
        fault = "still-covered"
        assert not entry_step.resume_after_reload("i", row, "impl", tmp_path)


def test_confirmed_cover_requires_body_evidence_before_scoring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qa, "_open_at_width", lambda *_: None)
    monkeypatch.setattr(qa, "_align_pointer", lambda *_sessions: True)
    monkeypatch.setattr(qa, "_inner_width", lambda *_: 1440)
    monkeypatch.setattr(qa, "_color_scheme", lambda *_a: "light")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *_: True)
    row = qa.run_width("ref", "impl", 1440, ref_url="https://ref/", impl_url="http://impl/",
                       ref_root=tmp_path, recon={"entrySurvey": {"blockingWidths": [1440]}},
                       intro_settle_ms=0, slice_threshold=.03, ssim_threshold=.9)
    assert not row["pass"] and row["entryRequired"] and row["scrollIssueCode"] == "entry-unverified"
    assert row["slices"][0]["ssim"] is None
    assert "--entry-target '#story'" in _qa_scope_args(
        {"scope": {"acceptanceScope": "desktop", "entrySelector": ".enter", "entryTarget": "#story"}}
    )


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
    monkeypatch.setattr(qa_calibration, "_reload", lambda _: None)
    stats: dict[str, Any] = {"reloads": 0}
    assert qa.capture_reload_frames(
        "r", [{"offset": 0}], requested=1, width=1440, slice_dir=tmp_path, ref_root=tmp_path,
        gpu_selectors=[], hidden=False, intro_settle_ms=None, stats=stats, entry=row,
    ) == [[]]
    assert stats["unreadyEntries"] == ["ref-reload1"]
