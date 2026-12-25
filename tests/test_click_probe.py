"""click_probe: first-fetch timing and settled state per side, from a scripted browser."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import checker_limits as cl
from ui_clone.fast import click_probe, motion_receipts


class ScriptedBrowser:
    """Answers agent-browser calls for one session; records every call."""

    def __init__(self, *, found: bool = True, pointer: bool = True, fetches: list[dict[str, Any]] | None = None,
                 settled: list[dict[str, Any]] | None = None, mouse_ok: bool = True, recheck: bool = True) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.recheck = recheck
        self.found, self.pointer, self.mouse_ok = found, pointer, mouse_ok
        self.fetches = fetches if fetches is not None else []
        self.settled = settled if settled is not None else []
        self.counts = iter([0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])

    def __call__(self, session: str, *args: str) -> subprocess.CompletedProcess[str]:
        self.calls.append((session, *args))
        out = ""
        if args[0] == "eval":
            js = args[1]
            if "__uiCloneClickProbe = " in js:
                out = json.dumps(json.dumps({"found": self.found, "x": 10, "y": 20, "pointerHit": self.pointer}))
            elif "const el = window.__uiCloneClickEl;" in js:
                out = json.dumps(json.dumps({"pointerHit": self.recheck}))
            elif "performance.getEntriesByType('resource').length" in js:
                out = json.dumps(str(next(self.counts, 1)))
            elif "fetchesTruncated" in js:
                out = json.dumps(json.dumps({"fetches": self.fetches, "fetchesTruncated": False, "settled": self.settled}))
            else:
                out = json.dumps("ok")
        return subprocess.CompletedProcess(args, 0 if args[0] != "mouse" or self.mouse_ok else 1, out, "")


@pytest.fixture(autouse=True)
def fast_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(click_probe.time, "sleep", lambda _s: None)
    ticks = iter(range(0, 10_000))
    monkeypatch.setattr(click_probe.time, "monotonic", lambda: float(next(ticks)))


def test_probe_clicks_with_the_real_pointer_and_returns_new_fetches(monkeypatch: pytest.MonkeyPatch) -> None:
    fetches = [{"name": "https://x/a.webp", "initiator": "img", "startMs": 3.0, "durationMs": 539.0,
                "encodedBytes": 83590, "decodedBytes": 83590}]
    browser = ScriptedBrowser(fetches=fetches, settled=[{"asset": "a.webp"}])
    monkeypatch.setattr(click_probe, "_ab", browser)
    out = click_probe.probe_side("s-ref", "https://x/", "#btn", width=1440, height=900, intro_settle_ms=2776)
    assert out["clicked"] is True and out["dispatch"] == "pointer" and out["error"] is None
    assert out["fetches"] == fetches and out["settled"] == [{"asset": "a.webp"}]
    verbs = [call[1] for call in browser.calls]
    assert verbs[:4] == ["open", "set", "eval", "reload"] and verbs[-1] == "close"
    assert "timeOrigin" in browser.calls[2][2]
    mouse = [call[2:] for call in browser.calls if call[1] == "mouse"]
    assert mouse == [("move", "10", "20"), ("down", "left"), ("up", "left")]


def test_pointer_coordinates_are_whole_pixels_because_agent_browser_rejects_fractions(monkeypatch: pytest.MonkeyPatch) -> None:
    class Fractional(ScriptedBrowser):
        def __call__(self, session: str, *args: str) -> subprocess.CompletedProcess[str]:
            if args[0] == "eval" and "__uiCloneClickProbe = " in args[1]:
                self.calls.append((session, *args))
                return subprocess.CompletedProcess(args, 0, json.dumps(json.dumps(
                    {"found": True, "x": 410.0, "y": 449.5, "pointerHit": True})), "")
            return super().__call__(session, *args)

    browser = Fractional()
    monkeypatch.setattr(click_probe, "_ab", browser)
    click_probe.probe_side("s", "https://x/", "#btn", width=1440, height=900, intro_settle_ms=0)
    move = next(call for call in browser.calls if call[1] == "mouse")
    assert move[2:] == ("move", "410", "450")  # round-half-even is fine; the point is no "449.5"


def test_probe_rejects_a_blocked_click_without_synthetic_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    browser = ScriptedBrowser(pointer=False)
    monkeypatch.setattr(click_probe, "_ab", browser)
    out = click_probe.probe_side("s", "https://x/", "#btn", width=1440, height=900, intro_settle_ms=0)
    assert out["clicked"] is False and "occluded" in out["error"]
    assert "dispatch" not in out
    assert not any(".click()" in call[-1] for call in browser.calls)
    assert not [call for call in browser.calls if call[1] == "mouse"]


def test_probe_stops_if_pointer_move_reveals_an_intercepting_overlay(monkeypatch: pytest.MonkeyPatch) -> None:
    browser = ScriptedBrowser(recheck=False)
    monkeypatch.setattr(click_probe, "_ab", browser)
    out = click_probe.probe_side("s", "https://x/", "#btn", width=1440, height=900, intro_settle_ms=0)
    assert out["clicked"] is False and "after pointer move" in out["error"]
    assert out["pointerRecheck"] == {"pointerHit": False}
    assert [call[2:] for call in browser.calls if call[1] == "mouse"] == [("move", "10", "20")]
    assert browser.calls[-1][1] == "close"


def test_pointer_recheck_uses_original_connected_element_and_actual_rounded_point() -> None:
    assert "const el = window.__uiCloneClickEl;" in click_probe._RECHECK_JS
    assert "el.isConnected" in click_probe._RECHECK_JS
    assert "document.elementFromPoint(x, y)" in click_probe._RECHECK_JS
    assert "querySelector" not in click_probe._RECHECK_JS


def test_probe_reports_a_missing_target_and_still_closes_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    browser = ScriptedBrowser(found=False)
    monkeypatch.setattr(click_probe, "_ab", browser)
    out = click_probe.probe_side("s", "https://x/", "#gone", width=1440, height=900, intro_settle_ms=0)
    assert out["clicked"] is False and "no visible element" in out["error"]
    assert browser.calls[-1][1] == "close"


def test_probe_reports_a_failed_pointer_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(click_probe, "_ab", ScriptedBrowser(mouse_ok=False))
    out = click_probe.probe_side("s", "https://x/", "#btn", width=1440, height=900, intro_settle_ms=0)
    assert out["clicked"] is False and out["error"] == "pointer click dispatch failed"


def test_cli_writes_a_probe_the_receipt_writer_accepts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def asset(duration: float, name: str) -> list[dict[str, Any]]:
        return [{"name": name, "initiator": "img", "startMs": 4.0, "durationMs": duration,
                 "encodedBytes": 83590, "decodedBytes": 83590}]

    state = {"asset": "cert.webp", "rect": {"x": 1, "y": 2, "w": 3, "h": 4}, "transform": "none", "opacity": 1,
             "backdropFilter": "blur(4px)", "backdropColor": "rgba(0, 0, 0, 0.5)", "chain": [], "scrims": []}
    browsers = {
        "p-ref": ScriptedBrowser(fetches=asset(539.0, "https://cdn.test/cert.webp?x=1"), settled=[state]),
        "p-impl": ScriptedBrowser(fetches=asset(3.0, "http://127.0.0.1:4291/assets/cert.webp"), settled=[state]),
    }
    monkeypatch.setattr(click_probe, "_ab", lambda session, *args: browsers[session](session, *args))
    target = tmp_path / "target"
    target.mkdir()
    out = target / "network-probe.json"
    assert click_probe.main(["https://r.test/", "http://i.test/", "#btn", "p", str(out)]) == 0
    probe = json.loads(out.read_text())
    assert probe["selector"] == "#btn" and probe["viewport"] == {"width": 1440, "height": 900}
    rows = "\n".join(f"| f-{n:06d} | 0.64 | ❌ |" for n in range(30, 40))
    (target / "result.txt").write_text(rows + "\n")
    written = motion_receipts.write_click_receipt(target, probe, "FPS: 60")
    assert written is not None and motion_receipts.read_receipt(target, cl.REASON_NETWORK_LATENCY) is not None

    stored = json.loads(written.read_text())
    stored["receipt"]["failingFrames"]["count"] += 1
    written.write_text(json.dumps(stored))
    assert motion_receipts.read_receipt(target, cl.REASON_NETWORK_LATENCY) is None

    written = motion_receipts.write_click_receipt(target, probe, "FPS: 60")
    assert written is not None
    (target / "result.txt").write_text(rows + "\n| f-000040 | 0.64 | ❌ |\n")
    assert motion_receipts.read_receipt(target, cl.REASON_NETWORK_LATENCY) is None


def test_cli_rejects_wrong_arguments() -> None:
    assert click_probe.main(["only", "two"]) == 2
