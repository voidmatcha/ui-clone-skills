"""Bounded, read-only observations from an already running browser session."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any

COMMAND_TIMEOUT = 4.0
MAX_OUTPUT_BYTES = 32_768
MAX_MESSAGES = 50
MAX_MESSAGE_CHARS = 500


def _daemon_available(session: str) -> bool:
    root = Path(os.environ.get("AGENT_BROWSER_SOCKET_DIR") or Path.home() / ".agent-browser")
    try:
        with (root / f"{session}.pid").open("rb") as handle:
            raw = handle.read(65)
        if len(raw) > 64:
            return False
        pid = int(raw.strip())
        if pid <= 0:
            return False
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    await process.wait()


async def _cleanup(process: asyncio.subprocess.Process) -> None:
    cleanup = asyncio.create_task(_stop(process))
    while not cleanup.done():
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            continue
    await cleanup


async def _read_command(session: str, source: str) -> tuple[dict[str, Any], str]:
    check: dict[str, Any] = {"source": source, "status": "unavailable", "truncated": False}
    # agent-browser starts a daemon implicitly when absent: never call it without
    # checking the existing daemon immediately before each read.
    if not _daemon_available(session):
        check["reason"] = "Existing session daemon is unavailable"
        return check, ""
    process: asyncio.subprocess.Process | None = None
    spawn = asyncio.create_task(
        asyncio.create_subprocess_exec(
            "agent-browser",
            "--session",
            session,
            source,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=8192,
        )
    )
    output = bytearray()
    try:
        async with asyncio.timeout(COMMAND_TIMEOUT):
            process = await asyncio.shield(spawn)
            assert process.stdout is not None
            while chunk := await process.stdout.read(4096):
                remaining = MAX_OUTPUT_BYTES - len(output)
                output.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    check["truncated"] = True
            code = await process.wait()
            if code == 0:
                check["status"] = "observed"
            else:
                check["reason"] = f"agent-browser exited with code {code}"
    except TimeoutError:
        check["reason"] = "Read timed out"
    except OSError:
        check["reason"] = "agent-browser could not be executed"
    finally:
        if process is None:
            # Shielding spawn prevents cancellation from losing a newly created
            # child before it can be reaped. Only our CLI child is terminated.
            while not spawn.done():
                try:
                    await asyncio.shield(spawn)
                except asyncio.CancelledError:
                    continue
                except OSError:
                    break
            if not spawn.cancelled() and spawn.exception() is None:
                process = spawn.result()
        if process is not None:
            await _cleanup(process)
    return check, output.decode("utf-8", errors="replace")


async def browser_health(session: str) -> dict[str, Any]:
    """Observe existing buffered logs; never certify page health or fidelity.

    A live PID is checked before each CLI read. This cannot atomically prevent
    the external daemon from exiting between that check and CLI execution.
    """
    if not isinstance(session, str) or re.fullmatch(r"[A-Za-z0-9._-]+", session) is None:
        raise ValueError("session must contain only letters, digits, '.', '_' or '-'")
    result: dict[str, Any] = {
        "session": session,
        "status": "unavailable",
        "scope": "Observed buffered console warnings/errors and page errors only",
        "certification": False,
        "checks": [],
        "messages": [],
        "messagesTruncated": False,
    }
    for source in ("console", "errors"):
        check, output = await _read_command(session, source)
        result["checks"].append(check)
        if check["status"] != "observed":
            continue
        for line in output.splitlines():
            level = "error"
            if source == "console":
                match = re.match(r"^\[(error|warn)\]\s*(.*)$", line)
                if match is None:
                    continue
                level, line = match.groups()
            message = line.strip()
            if not message:
                continue
            if len(result["messages"]) >= MAX_MESSAGES:
                result["messagesTruncated"] = True
                break
            if len(message) > MAX_MESSAGE_CHARS:
                result["messagesTruncated"] = True
            result["messages"].append(
                {"source": source, "level": level, "message": message[:MAX_MESSAGE_CHARS]}
            )
        result["messagesTruncated"] |= check["truncated"]
    observed = sum(check["status"] == "observed" for check in result["checks"])
    if observed:
        result["status"] = "observed" if observed == 2 else "partial"
    return result
