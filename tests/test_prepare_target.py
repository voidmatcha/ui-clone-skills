"""A prepared target needs positive access evidence, not just a successful click."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from ui_clone.fast import prepare_target as prep


class Page:
    def __init__(self, states: list[str]) -> None:
        self.states = iter(states)
        self.calls: list[list[str]] = []

    def screenshot(self, _: Path) -> None:
        pass

    def eval_json(self, script: str) -> dict[str, Any]:
        assert "document.elementFromPoint" in script and ".click()" not in script
        state = next(self.states)
        return {"origin": 1, "url": "https://example.com" + ("#next" if state == "navigated" else ""),
                "state": state, "moving": True, "count": 1, "label": "Close"}

    def _run(self, args: list[str]) -> Any:
        self.calls.append(args)
        return type("Result", (), {"returncode": 0})()


@pytest.mark.parametrize(("states", "status", "expected"), [
    (["reachable", "reachable"], "reachable", []),
    (["loader", "transition", "reachable", "reachable"], "reachable", []),
    (["tooltip", "dismiss", "dismiss", "reachable", "reachable"], "reachable", ["mouse", "click"]),
    (["dismiss", "dismiss", "dismiss", "disabled"], "unresolved", ["click"]),
    (["dismiss", "unreviewed"], "unresolved", []),
    (["unreviewed"], "unresolved", []),
    (["dismiss", "dismiss", "navigated"], "unresolved", ["click"]),
    (["reachable", "modal"], "unresolved", []),
])
def test_wait_and_recheck_before_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, states: list[str], status: str, expected: list[str],
) -> None:
    monkeypatch.setattr(prep.time, "sleep", lambda _: None)
    page = Page(states)
    report = prep.prepare(cast(Any, page), "#hero", tmp_path / "case", dismiss=".close")
    assert report["status"] == status and not report["acceptanceEligible"]
    assert [call[0] for call in page.calls] == expected
    assert all(call[0] != "click" or call[1] == ".close" for call in page.calls)
    if status == "reachable":
        assert report["moving"] is True
    assert (tmp_path / "case/result.json").is_file()
