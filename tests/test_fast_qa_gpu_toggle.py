"""Regression tests for fail-closed GPU style injection."""

from __future__ import annotations

import pytest

from ui_clone.fast import qa, qa_browser


def test_invalid_recon_selector_cannot_poison_canvas_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[str] = []

    def fake_eval_text(session: str, script: str) -> str:
        assert session == "ref"
        captured.append(script)
        return "true"

    monkeypatch.setattr(qa_browser, "_eval_text", fake_eval_text)

    assert qa.install_gpu_toggle("ref", [".bg-white/10"]) is True
    script = captured[0]
    assert '["canvas", ".bg-white/10"]' in script
    assert "for (const selector of selectors)" in script
    assert "s.sheet.insertRule(selector" in script
    assert "catch (_) {}" in script
    assert "canvas, .bg-white/10" not in script
    assert "getComputedStyle(canvas).visibility === 'hidden'" in script


def test_computed_canvas_hide_failure_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_browser, "_eval_text", lambda _session, _script: "false")

    assert qa.install_gpu_toggle("impl", []) is False


@pytest.fixture()
def toggle_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_browser, "_GPU_TOGGLE_SELECTORS", {})
    monkeypatch.setattr(qa_browser, "GPU_TOGGLE_LOSSES", [])
    monkeypatch.setattr(qa_browser, "_navigate", lambda *_args, **_kwargs: None)


def test_reload_reinstalls_hide_style_with_original_selectors(
    monkeypatch: pytest.MonkeyPatch, toggle_state: None
) -> None:
    scripts: list[tuple[str, str]] = []

    def fake_eval_text(session: str, script: str) -> str:
        scripts.append((session, script))
        return "true"

    monkeypatch.setattr(qa_browser, "_eval_text", fake_eval_text)
    assert qa.install_gpu_toggle("ref", ["#coverCanvas"]) is True
    assert qa.install_gpu_toggle("impl", []) is True
    scripts.clear()

    # The reveal-trigger variance probe reloads only the reference.
    qa._reload("ref")

    assert [session for session, _ in scripts] == ["ref"]
    assert '["canvas", "#coverCanvas"]' in scripts[0][1]
    assert qa_browser.GPU_TOGGLE_LOSSES == []


def test_reload_leaves_sessions_without_hide_style_alone(
    monkeypatch: pytest.MonkeyPatch, toggle_state: None
) -> None:
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_args: pytest.fail("no eval expected"))

    qa._reload("ref")


def test_open_forgets_hide_style_of_previous_document(
    monkeypatch: pytest.MonkeyPatch, toggle_state: None
) -> None:
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_args: "true")
    qa.install_gpu_toggle("ref", [])

    qa_browser._open("ref", "https://example.test/")
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_args: pytest.fail("no eval expected"))
    qa._reload("ref")


def test_failed_reinstall_is_recorded_not_silent(
    monkeypatch: pytest.MonkeyPatch, toggle_state: None
) -> None:
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_args: "true")
    qa.install_gpu_toggle("ref", [])
    monkeypatch.setattr(qa_browser, "_eval_text", lambda *_args: "false")

    qa._reload("ref")

    assert qa_browser.GPU_TOGGLE_LOSSES == [{"session": "ref", "command": "reload"}]
    assert "ref" not in qa_browser._GPU_TOGGLE_SELECTORS


def test_reveal_text_variance_reload_keeps_reference_canvases_hidden(
    monkeypatch: pytest.MonkeyPatch, toggle_state: None
) -> None:
    """oumahi.art 1440: the variance probe's reload dropped the reference's hide style."""
    from ui_clone.fast import qa_reveal

    page_style_present = {"ref": False}

    def fake_eval_text(session: str, script: str) -> str:
        if "ui-clone-qa-hide-gpu" in script and "insertRule" in script:
            page_style_present[session] = True
            return "true"
        return "[]"

    def fake_navigate(session: str, command: str, *_args: object) -> None:
        if command == "reload":
            page_style_present[session] = False

    for module in (qa, qa_browser):
        monkeypatch.setattr(module, "_eval_text", fake_eval_text)
    monkeypatch.setattr(qa_browser, "_navigate", fake_navigate)
    monkeypatch.setattr(qa_reveal, "CONFIRM_SETTLE_S", 0)
    assert qa.install_gpu_toggle("ref", ["#coverCanvas"]) is True

    unresolved = [{"text": "file 004", "signature": "body>div", "reason": "no unambiguous semantic/text counterpart"}]
    qa_reveal._annotate_reveal_text_variance(unresolved, "ref", qa)

    assert page_style_present["ref"] is True
