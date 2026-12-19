#!/usr/bin/env python3
"""Repeat a fixed set of local motion controls on one serial Chromium lane."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FILES = (
    "tests/integration/test_motion_controls.py",
    "tests/integration/test_hero_entry.py",
    "tests/integration/test_repeat_capture.py",
    "tests/test_keyframe_browser.py",
    "tests/test_input_wheel.py",
    "tests/test_timed_viewport.py",
    "tests/test_interaction_probe.py",
    "tests/test_scroll_settle_browser.py",
    "tests/test_scene_order_capture.py",
    "tests/test_scene_clock_capture.py",
)
Row = dict[str, Any]


def fingerprint() -> str:
    """Include the controls, their local fixtures, the observers and the checkers."""
    h = hashlib.sha256()
    sources = set(
        map(
            Path,
            (
                *FILES,
                "tests/conftest.py",
                "tests/integration/conftest.py",
                "pyproject.toml",
                "uv.lock",
                "package-lock.json",
                "scripts/verify/motion-soak.py",
            ),
        )
    )
    for pattern in (
        "ui_clone/**/*.py",
        "scripts/extract/**/*.mjs",
        "skills/ui-reverse-engineering/scripts/probes/*.js",
        "scripts/verify/lib/**/*",
        "tests/integration/fixtures/**/*",
        "tests/fixtures/motion_benchmark/**/*",
    ):
        sources.update(p.relative_to(ROOT) for p in ROOT.glob(pattern) if p.is_file())
    for name in sorted(sources):
        source = ROOT / name
        h.update(name.as_posix().encode() + b"\0")
        h.update(hashlib.sha256(source.read_bytes()).digest() if source.is_file() else b"missing")
    return h.hexdigest()


def test_ids(text: str) -> list[str]:
    ids = []
    for line in text.splitlines():
        file, sep, name = line.partition(".py::")
        if sep and file + ".py" in FILES:
            ids.append(file.replace("/", ".") + "::" + name)
    return sorted(ids)


def read_cases(path: Path) -> dict[str, str]:
    outcomes = {}
    try:
        for row in ET.parse(path).findall(".//testcase"):
            key = row.attrib["classname"] + "::" + row.attrib["name"]
            if key in outcomes:
                return {}
            outcomes[key] = next(
                (
                    status
                    for tag, status in (
                        ("error", "error"),
                        ("failure", "fail"),
                        ("skipped", "skip"),
                    )
                    if row.find(tag) is not None
                ),
                "pass",
            )
    except (OSError, ET.ParseError, KeyError):
        return {}
    return outcomes


def summarize(rounds: list[Row], requested: int) -> Row:
    excluded = []
    gaps = []
    cohorts: dict[tuple[str, tuple[str, ...]], list[Row]] = {}
    for row in rounds:
        observed = row["observed"]
        planned = tuple(sorted(row["planned"]))
        outcomes = set(observed.values())
        if (
            not planned
            or tuple(sorted(observed)) != planned
            or outcomes - {"pass", "fail"}
            or row["before"] != row["after"]
            or row["exitCode"] != int("fail" in outcomes)
        ):
            excluded.append(row["round"])
            gaps.append(
                dict(
                    round=row["round"],
                    missing=sorted(set(planned) - observed.keys()),
                    extra=sorted(observed.keys() - set(planned)),
                    skipped=sorted(k for k, v in observed.items() if v == "skip"),
                    errors=sorted(k for k, v in observed.items() if v == "error"),
                    failures=sorted(k for k, v in observed.items() if v == "fail"),
                    changedInputs=row["before"] != row["after"],
                    exitCode=row["exitCode"],
                )
            )
            continue
        cohorts.setdefault((row["before"], planned), []).append(row)
    groups = []
    failed = False
    for (digest, planned), members in cohorts.items():
        failures = {
            name: [r["round"] for r in members if r["observed"][name] == "fail"] for name in planned
        }
        failures = {name: visits for name, visits in failures.items() if visits}
        failed |= bool(failures)
        groups.append(
            dict(
                digest=digest,
                rounds=[r["round"] for r in members],
                tests=len(planned),
                failedRounds=failures,
                flaky=[k for k, v in failures.items() if len(v) < len(members)],
                repeatedFailures=[k for k, v in failures.items() if len(v) == len(members) > 1],
                unconfirmedFailures=[k for k in failures if len(members) == 1],
            )
        )
    complete = (
        not excluded
        and len(groups) == 1
        and [r["round"] for r in rounds] == list(range(1, requested + 1))
    )
    return dict(
        status="failed" if failed else "passed" if complete else "incomplete",
        requested=requested,
        recorded=len(rounds),
        excludedRounds=excluded,
        coverageGaps=gaps,
        groups=groups,
        acceptanceEligible=False,
        wholeCloneCertified=False,
    )


def _pytest(args: list[str], log: Path, timeout: int) -> int:
    env = {**os.environ, "UI_CLONE_INTEGRATION": "1", "PYTEST_ADDOPTS": "", "PY_COLORS": "0"}
    cmd = [sys.executable, "-m", "pytest", "-q", "-n", "0", "-p", "no:cacheprovider", *args, *FILES]
    with log.open("wb") as output:
        proc = subprocess.Popen(
            cmd, cwd=ROOT, env=env, start_new_session=True, stdout=output, stderr=subprocess.STDOUT
        )
        try:
            return proc.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            # Stop only this round's private process group, including any browser children.
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=10)
            # The leader can exit before its descendants have stopped.
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            if isinstance(exc, KeyboardInterrupt):
                raise
            return 124


def visit(directory: Path, number: int) -> Row:
    directory.mkdir()
    started = time.monotonic()
    row = dict(round=number, before=fingerprint(), started=datetime.now(UTC).isoformat())
    collect = directory / "collect.log"
    code = _pytest(["--collect-only"], collect, 90)
    planned = test_ids(collect.read_text(errors="replace"))
    xml = directory / "checks.xml"
    modules = {name.partition("::")[0] for name in planned}
    if code == 0 and modules == {p.removesuffix(".py").replace("/", ".") for p in FILES}:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            code = _pytest(
                ["-rs", "--basetemp", str(Path(tmp) / "data"), "--junitxml", str(xml)],
                directory / "pytest.log",
                900,
            )
    return dict(
        **row,
        after=fingerprint(),
        planned=planned,
        observed=read_cases(xml),
        exitCode=code,
        seconds=round(time.monotonic() - started, 2),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New output directory")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument(
        "--interval-seconds", type=int, default=0, help="Scheduled start-to-start interval"
    )
    args = parser.parse_args()
    if args.rounds < 1 or args.interval_seconds < 0:
        parser.error("Expected a positive round count and nonnegative interval")
    out = args.out.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))
    started = time.monotonic()
    rows: list[Row] = []
    result = summarize(rows, args.rounds)
    (out / "summary.json").write_text(json.dumps(result, indent=2))
    for i in range(args.rounds):
        time.sleep(max(0, started + i * args.interval_seconds - time.monotonic()))
        if shutil.disk_usage(out).free < 2 * 1024**3:
            print("Stopped below 2 GiB of free space", file=sys.stderr)
            break
        directory = out / f"{i + 1:02d}"
        row = visit(directory, i + 1)
        (directory / "round.json").write_text(json.dumps(row, indent=2))
        rows.append(row)
        print(
            f"Round {i + 1}/{args.rounds} · exit {row['exitCode']} · {row['seconds']} s", flush=True
        )
        result = summarize(rows, args.rounds)
        (out / "summary.json").write_text(json.dumps(result, indent=2))
    print(result["status"])
    return {"passed": 0, "failed": 1, "incomplete": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
