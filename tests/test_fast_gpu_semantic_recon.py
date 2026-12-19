"""Recon retains semantic hints without treating them as current validation."""
from typing import Any, cast

import pytest

from ui_clone.fast import recon


def test_recon_preserves_aliases_without_certifying_current_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    class Browser:
        def eval_json(self, _script: str) -> list[Any]:
            return []
    monkeypatch.setattr(recon, "scroll_to_offset", lambda *_args: None)
    rows = recon.describe_gpu_surfaces(cast(recon.AgentBrowser, Browser()), [
        {"id": "canvas-0", "surface": "WEBGL1", "selector": "html > body > canvas",
         "semanticAliases": ["canvas[class~='effect']", 17], "rect": {"w": 1440, "h": 900}},
        {"id": "canvas-1", "surface": "WEBGL1", "selector": None,
         "semanticAliases": "invalid", "rect": {"w": 1440, "h": 900}},
        {"id": "legacy", "surface": "WEBGL1", "selector": "canvas.legacy", "rect": {"w": 1440, "h": 900}},
    ])
    assert len(rows) == 3
    assert rows[0]["semanticAliases"] == ["canvas[class~='effect']"]
    assert "validatedReferenceAliases" not in rows[0]
    assert rows[1]["selector"] is None
    assert rows[1]["semanticAliases"] == []
    assert "semanticAliases" not in rows[2]
