from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ui_clone.fast import qa, qa_browser, scroll_driver

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "ui-reverse-engineering" / "scripts" / "extract-components.sh"


def test_component_extractor_uses_canonical_measured_producers() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for producer in (
        "extract-dom.sh",
        "extract-section-map.sh",
        "extract-styles.sh",
        "dom-scaffold.sh",
        "scaffold-to-jsx.sh",
    ):
        assert f'$VD/{producer}' in text
    assert 'scripts/extract/extract-asset-metadata.sh' in text
    assert '[ -x "$PROJECT_ROOT/.venv/bin/python" ]' in text
    assert 'export PYTHON_BIN' in text
    assert 'from ui_clone.shell import bash_bin' in text
    assert 'PYTHONPATH="$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"' in text
    assert text.index('"$BASH_BIN" "$ASSET_METADATA"') < text.index(
        '"$BASH_BIN" "$VD/extract-dom.sh"'
    )
    assert 'bash "$ASSET_METADATA"' not in text
    assert 'agent-browser --session "$SESSION"' in text
    assert "trap cleanup EXIT INT TERM" in text


def _run_settle(monkeypatch: pytest.MonkeyPatch, ref: Path) -> None:
    text = SCRIPT.read_text()
    source = text.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    monkeypatch.setattr(sys, "argv", ["-", "component-session", str(ref)])
    exec(compile(source, str(SCRIPT), "exec"), {})


@pytest.mark.parametrize("intro_ms,expected_wait", [(3974, 3.974), (4922, 4.922), (30000, 15.0)])
def test_component_capture_waits_for_intro_and_uses_active_scroll_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, intro_ms: int, expected_wait: float,
) -> None:
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": intro_ms}))
    monkeypatch.delenv("UI_CLONE_COMPONENT_SETTLE_SECONDS", raising=False)
    monkeypatch.setattr(qa_browser.intro_readiness, "probe", lambda _: "intro-ready")
    monkeypatch.delenv("UI_CLONE_INTRO_READY_TIMEOUT_MS", raising=False)
    events: list[object] = []
    position = 0

    def browser(args: list[str]) -> SimpleNamespace:
        nonlocal position
        assert args[:4] == ["agent-browser", "--session", "component-session", "eval"]
        script = args[4]
        value: object
        if script == "intro-ready":
            events.append("ready")
            value = {"ready": True, "overlays": []}
        elif script == scroll_driver.height_script():
            events.append("height")
            value = 3900
        elif script == scroll_driver.position_script():
            events.append("position")
            value = position
        else:
            assert script in (scroll_driver.scroll_script(3000.0), scroll_driver.scroll_script(0))
            position = 3000 if script == scroll_driver.scroll_script(3000.0) else 0
            events.append(("scroll", position))
            value = position
        return SimpleNamespace(returncode=0, stdout=json.dumps({"data": {"result": value}}))

    monkeypatch.setattr(qa_browser, "_run_agent_browser", browser)
    monkeypatch.setattr(qa.time, "sleep", lambda delay: events.append(("wait", delay)))
    _run_settle(monkeypatch, tmp_path)
    assert events == [
        ("wait", expected_wait), "ready", ("wait", qa_browser.INTRO_SETTLE_POLL_MS / 1000), "ready", "height", ("scroll", 3000), ("wait", 2), "position",
        ("scroll", 0), ("wait", 2), "position",
    ]


def test_component_capture_stops_when_unknown_intro_never_settles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("UI_CLONE_COMPONENT_SETTLE_SECONDS", raising=False)
    called: list[object] = []

    def unsettled(session: str, path: Path, delay: int | None) -> bool:
        called.append((session, path, delay))
        return False

    monkeypatch.setattr(qa, "wait_intro_settle", unsettled)
    monkeypatch.setattr(qa, "_doc_height", lambda _: pytest.fail("scrolled before intro settled"))
    with pytest.raises(SystemExit, match="intro did not settle"):
        _run_settle(monkeypatch, tmp_path)
    assert called == [("component-session", tmp_path / "_component-settle", None)]


@pytest.mark.parametrize("position", [None, True, 100, float("nan")])
@pytest.mark.parametrize("stage", ["bottom", "top"])
def test_component_capture_rejects_unreached_or_unreadable_scroll_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, position: object, stage: str,
) -> None:
    monkeypatch.setenv("UI_CLONE_COMPONENT_SETTLE_SECONDS", "0")
    monkeypatch.setattr(qa, "wait_intro_settle", lambda *args: True)
    monkeypatch.setattr(qa, "_doc_height", lambda _: 3900)
    monkeypatch.setattr(qa, "_scroll_to", lambda *args: None)
    positions = iter([3000, position] if stage == "top" else [position])
    monkeypatch.setattr(qa, "_eval_text", lambda *args: json.dumps(next(positions)))
    with pytest.raises(SystemExit, match="scroll driver did not reach"):
        _run_settle(monkeypatch, tmp_path)


@pytest.mark.parametrize("delay", ["-1", "16", "nan", "inf"])
def test_component_capture_rejects_unbounded_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delay: str,
) -> None:
    monkeypatch.setenv("UI_CLONE_COMPONENT_SETTLE_SECONDS", delay)
    with pytest.raises(SystemExit, match="between 0 and 15"):
        _run_settle(monkeypatch, tmp_path)
