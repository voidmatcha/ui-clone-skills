"""Machine-load snapshot recorded in the Fast QA report.

Diagnosis only: a heavily loaded machine turned scroll coverage and
looping-video phase checks UNMEASURABLE in real runs, and the report should
say how loaded it was. Nothing here feeds a grading or tier decision.
"""
from __future__ import annotations

import os
import re
import subprocess  # noqa: S404 - fixed-arg ps invocation, no shell
from datetime import UTC, datetime
from typing import Any

_BROWSER_RE = re.compile(
    r"/(?:Google Chrome[^/]*|Chromium[^/]*|chrome|chromium|chrome-headless-shell|headless_shell)(?=[ .]|$)"
)
_HELPER_RE = re.compile(r"--type=\S+")


def browser_process_counts() -> dict[str, int] | None:
    """Main (``browsers``) and helper (``browserHelpers``) Chromium processes visible now; None without ps."""
    try:
        out = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True, check=False, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    main = helpers = 0
    for line in out.splitlines():
        if not _BROWSER_RE.search(line.split(" --", 1)[0]):
            continue
        if _HELPER_RE.search(line):
            helpers += 1
        else:
            main += 1
    return {"browsers": main, "browserHelpers": helpers}


def snapshot() -> dict[str, Any]:
    """Load average, CPU count and concurrent browser processes at this moment."""
    try:
        load: list[float] | None = [round(v, 2) for v in os.getloadavg()]
    except OSError:
        load = None
    counts = browser_process_counts()
    return {
        "sampledAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "loadAvg": load,
        "cpuCount": os.cpu_count(),
        "browsers": counts["browsers"] if counts else None,
        "browserHelpers": counts["browserHelpers"] if counts else None,
    }


def summary(start: dict[str, Any], end: dict[str, Any]) -> dict[str, Any]:
    """Start and end snapshots plus the worst values, so a loaded sweep is visible at a glance."""
    def peak(values: list[Any]) -> Any:
        numbers = [v for v in values if isinstance(v, int | float)]
        return max(numbers) if numbers else None

    return {
        "start": start,
        "end": end,
        "peakLoadAvg1": peak([(snap.get("loadAvg") or [None])[0] for snap in (start, end)]),
        "peakBrowsers": peak([snap.get("browsers") for snap in (start, end)]),
    }


def markdown_line(machine: Any) -> str | None:
    if not isinstance(machine, dict) or not isinstance(machine.get("start"), dict):
        return None
    start, end = machine["start"], machine.get("end") or {}
    return (
        f"machine load (diagnosis only): load average start {start.get('loadAvg')} end {end.get('loadAvg')} "
        f"on {start.get('cpuCount')} CPUs; browser processes start {start.get('browsers')} end {end.get('browsers')}"
    )
