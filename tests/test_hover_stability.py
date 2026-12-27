"""Browser-driven hover sampling must not auto-scroll or grade unfinished transitions."""

import json
import subprocess

import pytest

from ui_clone.fast import qa_hover, qa_reveal


class Session:
    def __init__(self, states: list[tuple[str, bool, bool]]) -> None:
        self.states = iter(states)
        self.actions: list[list[str]] = []

    def _run_agent_browser(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        self.actions.append(args[3:])
        return subprocess.CompletedProcess(args, 0, "", "")

    def _eval_text(self, session: str, script: str) -> str:
        if script.startswith("(async") and "const cs =" not in script:
            return json.dumps(
                {"status": "ready", "index": 0, "selector": ".control", "scrollY": 820}
            )
        if "const cs =" not in script:
            return "true"
        color, hovered, active = next(self.states)
        return json.dumps(
            {
                "color": color,
                "_probe": {
                    "hover": hovered,
                    "hit": True,
                    "scrollY": 820,
                    "point": [100, 115],
                    "transitioning": active,
                },
            }
        )

    _unwrap_eval_json = staticmethod(json.loads)


BASE = ("black", False, False)
END = ("blue", True, False)


def test_sample_after_slow_entry_and_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    session = Session([BASE, BASE, ("navy", True, True), END, ("navy", False, True), BASE])
    measured = qa_hover._measure_hover_delta("fixed", ".control", session)
    assert measured and measured[0] and measured[2]["color"] == "blue"
    assert session.actions[1] == ["mouse", "move", "100", "115"]
    assert measured[1]["_hover"]["reset"]["color"] == "black"


def test_continuous_transition_cannot_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    session = Session([BASE, BASE] + [("navy", True, True)] * 50)
    measured = qa_hover._measure_hover_delta("loop", ".control", session)
    assert measured and measured[1]["_hover"]["status"] == "unmeasurable"
    assert "settle" in measured[1]["_hover"]["reason"]


def test_stable_mismatch_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qa_reveal.time, "sleep", lambda _: None)
    session = Session([BASE, BASE, END, ("navy", False, False), BASE])
    measured = qa_hover._measure_hover_delta("stuck", ".control", session)
    assert measured and measured[1]["_hover"]["reason"] == "hover state did not reset"
