"""Regression tests for fail-closed GPU style injection."""

from __future__ import annotations

import pytest

from ui_clone.fast import qa


def test_invalid_recon_selector_cannot_poison_canvas_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[str] = []

    def fake_eval_text(session: str, script: str) -> str:
        assert session == "ref"
        captured.append(script)
        return "true"

    monkeypatch.setattr(qa, "_eval_text", fake_eval_text)

    assert qa.install_gpu_toggle("ref", [".bg-white/10"]) is True
    script = captured[0]
    assert '["canvas", ".bg-white/10"]' in script
    assert "for (const selector of selectors)" in script
    assert "s.sheet.insertRule(selector" in script
    assert "catch (_) {}" in script
    assert "canvas, .bg-white/10" not in script
    assert "getComputedStyle(canvas).visibility === 'hidden'" in script


def test_computed_canvas_hide_failure_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa, "_eval_text", lambda _session, _script: "false")

    assert qa.install_gpu_toggle("impl", []) is False
