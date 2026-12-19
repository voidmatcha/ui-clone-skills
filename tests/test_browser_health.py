"""Read-only browser observations must fail closed and bound retained evidence."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

import ui_clone.browser_health as health


@pytest.mark.parametrize("session", ["", "../other", "name space", "x\n", "-- x"])
def test_invalid_session_never_spawns(session: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No subprocess should be created")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)
    with pytest.raises(ValueError):
        asyncio.run(health.browser_health(session))


@pytest.mark.parametrize("pid_text", [None, "invalid", "0", "-1", "1" * 65, "123"])
def test_missing_invalid_or_dead_daemon_never_spawns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pid_text: str | None
) -> None:
    monkeypatch.setenv("AGENT_BROWSER_SOCKET_DIR", str(tmp_path))
    if pid_text is not None:
        (tmp_path / "demo.pid").write_text(pid_text)

    def dead(pid: int, signal: int) -> None:
        raise ProcessLookupError

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Missing/dead sessions must not start agent-browser")

    monkeypatch.setattr(health.os, "kill", dead)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)
    result = asyncio.run(health.browser_health("demo"))
    assert result["status"] == "unavailable"
    assert result["certification"] is False
    assert result["messages"] == []


def test_daemon_fallback_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_BROWSER_SOCKET_DIR", raising=False)
    monkeypatch.setattr(health.Path, "home", lambda: tmp_path)
    (tmp_path / ".agent-browser").mkdir()
    (tmp_path / ".agent-browser" / "demo.pid").write_text("123\n")
    calls = []
    monkeypatch.setattr(health.os, "kill", lambda pid, sig: calls.append((pid, sig)))
    assert health._daemon_available("demo")
    assert calls == [(123, 0)]


def test_observed_logs_are_bounded_and_not_certified(monkeypatch: pytest.MonkeyPatch) -> None:
    async def read(session: str, source: str) -> tuple[dict[str, Any], str]:
        output = (
            "[log] ignored\n[warn] warning\n[error] " + "x" * 900
            if source == "console"
            else "\n".join(f"page error {i}" for i in range(100))
        )
        return {"source": source, "status": "observed", "truncated": False}, output

    monkeypatch.setattr(health, "_read_command", read)
    result = asyncio.run(health.browser_health("demo"))
    assert result["status"] == "observed"
    assert result["certification"] is False
    assert len(result["messages"]) == health.MAX_MESSAGES
    assert result["messages"][0] == {
        "source": "console",
        "level": "warn",
        "message": "warning",
    }
    assert all(len(item["message"]) <= health.MAX_MESSAGE_CHARS for item in result["messages"])
    assert result["messagesTruncated"]


class FakeProcess:
    def __init__(self, data: bytes = b"", hang: bool = False, code: int = 0) -> None:
        self.stdout = self
        self.returncode: int | None = None
        self.data = data
        self.hang = hang
        self.code = code
        self.killed = False
        self.reaped = False

    async def read(self, size: int) -> bytes:
        if self.hang:
            await asyncio.Future[None]()
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    async def wait(self) -> int:
        if self.returncode is None:
            self.returncode = self.code
        self.reaped = True
        return self.returncode


def test_commands_are_read_only_and_output_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = []

    async def spawn(*args: Any, **kwargs: Any) -> FakeProcess:
        commands.append(args)
        return FakeProcess(b"[error] " + b"x" * (health.MAX_OUTPUT_BYTES * 3))

    monkeypatch.setattr(health, "_daemon_available", lambda session: True)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    check, output = asyncio.run(health._read_command("demo", "console"))
    assert commands == [("agent-browser", "--session", "demo", "console")]
    assert check["truncated"]
    assert len(output.encode()) == health.MAX_OUTPUT_BYTES


def test_timeout_and_cancellation_reap_only_owned_child(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(cancel: bool) -> None:
        process = FakeProcess(hang=True)
        spawned = asyncio.Event()

        async def spawn(*args: Any, **kwargs: Any) -> FakeProcess:
            spawned.set()
            return process

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        task = asyncio.create_task(health._read_command("demo", "errors"))
        await spawned.wait()
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            check, _ = await task
            assert check["status"] == "unavailable"
            assert check["reason"] == "Read timed out"
        assert process.killed and process.reaped

    monkeypatch.setattr(health, "_daemon_available", lambda session: True)
    monkeypatch.setattr(health, "COMMAND_TIMEOUT", 0.01)
    asyncio.run(run(False))
    asyncio.run(run(True))


def test_failed_command_output_does_not_become_observed_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def read(session: str, source: str) -> tuple[dict[str, Any], str]:
        return {"source": source, "status": "unavailable", "truncated": False}, "failure text"

    monkeypatch.setattr(health, "_read_command", read)
    result = asyncio.run(health.browser_health("demo"))
    assert result["status"] == "unavailable"
    assert not result["messages"]
