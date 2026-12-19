"""Caller-authored observer configuration stays separate from captured metadata."""

import json
from pathlib import Path

import pytest

from ui_clone.fast import qa, qa_content, qa_motion


@pytest.mark.parametrize("content", [None, "null", "{broken", '{"schemaVersion": 1}'])
def test_observers_load_from_source_root_without_silent_invalid_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str | None,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    (source / "motion.json").write_text('{"revealStateObservers":{"untrusted":true}}')
    # A stale artifact-local configuration must not override the explicit source.
    (attempt / "reveal-state-observers.json").write_text('{"stale":true}')
    if content is not None:
        (source / "reveal-state-observers.json").write_text(content)
    seen: dict = {}

    def motion(*_args: object, **kwargs: object) -> list:
        seen.update(kwargs)
        return []

    monkeypatch.setattr(qa_motion, "run_motion_checks", motion)
    monkeypatch.setattr(qa_content, "run_content_checks", lambda *_a, **_k: [])
    qa.run_page_checks("ref", "impl", width=1440, ref_root=attempt, source_root=source, recon=None)
    if content is None:
        assert "reveal_state_observers" not in seen
    elif content in ("null", "{broken"):
        assert seen["reveal_state_observers"]["_loadError"]
    else:
        assert seen["reveal_state_observers"] == json.loads(content)
    if content is not None:
        assert seen["reveal_state_observer_root"] == source
    assert seen["out_dir"] == attempt / "checks" / "1440"
