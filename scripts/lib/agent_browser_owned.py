#!/usr/bin/env python3
"""Record browser ownership from session daemon ancestry, then reap exact PIDs."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path


def processes() -> dict[int, tuple[int, str]]:
    result = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,command="], capture_output=True,
        text=True, check=True, timeout=5,
    )
    rows = {}
    for line in result.stdout.splitlines():
        fields = line.strip().split(None, 2)
        if len(fields) == 3 and fields[0].isdigit() and fields[1].isdigit():
            rows[int(fields[0])] = (int(fields[1]), fields[2])
    return rows


def record(manifest: Path, home: Path, prefix: str) -> None:
    rows = processes()
    owned = json.loads(manifest.read_text()) if manifest.exists() else {}
    for pid_file in home.glob("*.pid"):
        if pid_file.stem != prefix and not pid_file.stem.startswith(prefix + "-"):
            continue
        try:
            daemon = int(pid_file.read_text().strip())
        except (OSError, ValueError):
            continue
        descendants = {daemon}
        while True:
            expanded = descendants | {pid for pid, (ppid, _) in rows.items() if ppid in descendants}
            if expanded == descendants:
                break
            descendants = expanded
        for pid in descendants:
            command = rows.get(pid, (0, ""))[1]
            match = re.search(r"--user-data-dir(?:=|\s+)(\S*agent-browser-chrome-\S+)", command)
            if match:
                owned[str(pid)] = match.group(1)
    # Helpers may have been reparented after Chrome spawned them; the exact
    # browser token still proves they belong to this recorded browser tree.
    tokens = set(owned.values())
    for pid, (_, command) in rows.items():
        for token in tokens:
            if re.search(r"--user-data-dir(?:=|\s+)" + re.escape(token) + r"(?:\s|$)", command):
                owned[str(pid)] = token
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(owned))


def reap(manifest: Path) -> int:
    if not manifest.exists():
        print("agent-browser reap: no ownership manifest; refusing cleanup", file=sys.stderr)
        return 2
    owned = json.loads(manifest.read_text())
    if not owned:
        print(
            "agent-browser reap: WARNING no owned browser processes were recorded "
            "(no session daemon pid file matched the run prefix); detached Chrome "
            "helpers, if any, were not reaped and this is not proof they are gone",
            file=sys.stderr,
        )
        return 0
    for sig, attempts in ((signal.SIGTERM, 20), (signal.SIGKILL, 10)):
        rows = processes()
        live = {int(pid) for pid, token in owned.items() if
                int(pid) in rows and re.search(
                    r"--user-data-dir(?:=|\s+)" + re.escape(token) + r"(?:\s|$)", rows[int(pid)][1])}
        for pid in live:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        for _ in range(attempts):
            rows = processes()
            live = {pid for pid in live if pid in rows and owned[str(pid)] in rows[pid][1]}
            if not live:
                return 0
            time.sleep(0.1)
    print("agent-browser reap: owned browser processes remain", file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    if len(argv) == 5 and argv[1] == "record":
        record(Path(argv[2]), Path(argv[3]), argv[4])
        return 0
    if len(argv) == 3 and argv[1] == "reap":
        return reap(Path(argv[2]))
    print("usage: agent_browser_owned.py record <manifest> <home> <prefix> | reap <manifest>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
