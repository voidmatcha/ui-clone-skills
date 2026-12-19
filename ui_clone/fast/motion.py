"""Observe a scroll-driven element or compare its motion against another URL."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from ui_clone import build_stamp
from ui_clone.fast.command_inputs import validate_url
from ui_clone.fast.motion_report import render_report
from ui_clone.replay_track import (
    build_recording_manifest,
    compare_tracks,
    track_sha256,
    validate_track,
)

ROOT = Path(__file__).resolve().parents[2]
RECORDER = "scripts/extract/capture-replay-track.mjs"
STATIONARY_GRACE_MS = 1000
OPTIONS = ("mode", "driver", "transport", "start_px", "end_px", "width", "height", "duration_ms", "ready_wait_ms", "selector")


def validate_options(
    *, mode: str, driver: str, transport: str, start_px: int, end_px: int, width: int, height: int,
    duration_ms: int | None, ready_wait_ms: int, selector: str, via_px: int | None = None,
) -> None:
    if not selector.strip() or len(selector) > 4096 or "\x00" in selector or selector.startswith("--"):
        raise ValueError("selector must be a CSS selector of 1..4096 characters")
    if mode not in ("scroll-action", "scroll-progress"):
        raise ValueError("Unsupported motion mode")
    if driver not in ("animation-pause", "virtual-clock", "timing-audit", "input-audit", "repeat-audit") or transport not in ("native", "lenis-wheel"):
        raise ValueError("Unsupported driver or transport")
    for name, value, low, high in (
        ("start_px", start_px, 0, 1000000), ("end_px", end_px, 0, 1000000),
        ("width", width, 1, 10000), ("height", height, 1, 10000), ("ready_wait_ms", ready_wait_ms, 0, 30000),
    ):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} must be an integer in {low}..{high}")
    if end_px <= start_px:
        raise ValueError("end_px must be greater than start_px")
    if transport == "lenis-wheel" and mode != "scroll-progress":
        raise ValueError("lenis-wheel requires scroll-progress")
    if via_px is not None and (driver not in ("timing-audit", "input-audit") or type(via_px) is not int or not end_px < via_px <= 1000000):
        raise ValueError("--via-px requires timing-audit or input-audit and a position beyond end_px")
    if driver == "repeat-audit":
        if mode != "scroll-action" or duration_ms is not None or (start_px, end_px) != (0, 200):
            raise ValueError("repeat-audit uses scroll-action and per-action inputs and durations in --repeat-plan")
        if min(width, height) < 7 or width * height > 40_000_000:
            raise ValueError("repeat-audit requires dimensions of at least 7 px and at most 40 MP")
    elif driver in ("timing-audit", "input-audit"):
        if mode != "scroll-action" or type(duration_ms) is not int or not 150 <= duration_ms <= 4800:
            raise ValueError(f"{driver} requires scroll-action and --duration-ms in 150..4800")
        if min(width, height) < 7 or width * height > 40_000_000:
            raise ValueError(f"{driver} requires dimensions of at least 7 px and at most 40 MP")
    elif driver == "virtual-clock":
        if mode != "scroll-action":
            raise ValueError("virtual-clock requires scroll-action")
        if type(duration_ms) is not int or not 320 <= duration_ms <= 4800 or duration_ms % 320:
            raise ValueError("duration_ms must be a multiple of 320 in 320..4800 for virtual-clock")
    elif duration_ms is not None:
        raise ValueError("duration_ms requires virtual-clock, timing-audit or input-audit")


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="ui-clone motion", description=__doc__)
    cli.add_argument("url")
    cli.add_argument("--selector", required=True, help="CSS selector for exactly one visible element")
    cli.add_argument("--against", metavar="URL", help="candidate page with the same target")
    cli.add_argument("--out", type=Path, help="new directory for the HTML report and evidence")
    cli.add_argument("--mode", choices=("scroll-action", "scroll-progress"), default="scroll-action")
    cli.add_argument("--driver", choices=("animation-pause", "virtual-clock", "timing-audit", "input-audit", "repeat-audit"), default="animation-pause")
    cli.add_argument("--transport", choices=("native", "lenis-wheel"), default="native")
    cli.add_argument("--start-px", type=int, default=0)
    cli.add_argument("--end-px", type=int, default=200)
    cli.add_argument("--width", type=int, default=1440)
    cli.add_argument("--height", type=int, default=900)
    cli.add_argument("--duration-ms", type=int, help="timing-audit and input-audit: active duration 150..4800, virtual-clock: multiple of 320 up to 4800")
    cli.add_argument("--via-px", type=int, help="timing-audit or input-audit clock only: jump beyond the target before returning to end-px")
    cli.add_argument("--ready-wait-ms", type=int, default=0)
    cli.add_argument("--control-css", action="store_true", help="input-audit: drive supported CSS animations with the input clock")
    cli.add_argument("--step-ms", type=int, help="input-audit fixed sample interval, default 16 ms")
    cli.add_argument("--setup-ms", type=int, help="input-audit clock dwell at each setup position, default 1200 ms")
    cli.add_argument("--wheel-trace", type=Path, help="input-audit trusted wheel inputs JSON")
    cli.add_argument("--wheel-boundary-px", type=int, help="input-audit scroll boundary for opacity timing")
    cli.add_argument("--repeat-stream", action="store_true", help="repeat-audit: add independent lossless timestamped recordings")
    cli.add_argument("--repeat-plan", type=Path, help="repeat-audit native inputs, observed phases and optional controlled poses JSON")
    cli.add_argument("--repair-file", type=Path, help="input-audit opt-in local timing JSON for a guarded repair trial")
    return cli


def _command(args: argparse.Namespace, out: Path) -> list[str]:
    command = [
        "node", str(ROOT / RECORDER), "--url", args.url, "--selector", args.selector,
        "--out", str(out / "reference.json"), "--repeat-out", str(out / "repeat.json"),
        "--viewport-width", str(args.width), "--viewport-height", str(args.height),
        "--mode", args.mode, "--driver", args.driver, "--transport", args.transport,
        "--start-px", str(args.start_px), "--end-px", str(args.end_px), "--ready-wait-ms", str(args.ready_wait_ms),
    ]
    if args.against:
        command.extend(["--against", args.against, "--candidate-out", str(out / "candidate.json")])
    if args.duration_ms is not None:
        command.extend(["--denominator-ms", str(args.duration_ms)])
    if os.getenv("UI_CLONE_CHROMIUM_PATH"):
        command.extend(["--executable-path", os.environ["UI_CLONE_CHROMIUM_PATH"]])
    elif os.getenv("UI_CLONE_BROWSER_CHANNEL"):
        command.extend(["--channel", os.environ["UI_CLONE_BROWSER_CHANNEL"]])
    return command


def _read_track(path: Path) -> dict[str, Any]:
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError(f"{path.name} exceeds 4 MiB")
    track = json.loads(path.read_text(encoding="utf-8"))
    errors = validate_track(track)
    if not isinstance(track, dict) or errors:
        raise ValueError(f"{path.name}: {', '.join(errors[:3])}")
    return track


def _stationary_difference(ref: dict[str, Any], observed: dict[str, Any]) -> str:
    """Compare a bounded real-time observation without manufacturing a replay track."""
    trigger = ref["trigger"]
    first, last = ref["samples"][0], ref["samples"][-1]
    times = observed.get("frameTimes")
    if (
        trigger.get("driver") != "animation-pause"
        or observed.get("fingerprint") != ref["node"]["fingerprint"]
        or observed.get("baselineSha") != track_sha256(ref)
        or observed.get("beforeObservation") != {k: first[k] for k in ("properties", "box")}
        or observed.get("scrollY") != trigger["toScrollY"]
        or not isinstance(times, list) or not 10 <= len(times) <= 1500
        or any(type(t) not in (int, float) or not math.isfinite(t) for t in times)
        or any(not 0 < end - start <= 100 for start, end in zip([0, *times[:-1]], times, strict=True))
        or times[-1] < trigger["denominatorMs"] + STATIONARY_GRACE_MS
    ):
        raise ValueError("Stationary observation lacks matching identity, initial state or frame coverage")
    a, b = first["properties"], last["properties"]
    if abs(a["opacity"] - b["opacity"]) <= 0.05 and all(
        abs(a["transform"][axis] - b["transform"][axis]) <= 2 for axis in ("translateX", "translateY")
    ):
        raise ValueError("No distinct reference endpoint for a stationary comparison")
    return (f"Candidate stayed at the reference start state for {len(times)} observed frames "
            f"over {times[-1]} ms. The reference ended with different opacity or translation. "
            "No candidate replay score is available.")


def _grade(report: dict[str, Any], out: Path, meta: dict[str, Any]) -> None:
    ref = _read_track(out / "reference.json")
    ref_hash = track_sha256(ref)
    if ref["baseline"]["trackSha256"] != ref_hash:
        raise ValueError("Reference does not match its recorded hash")
    report["reference"] = ref
    repeat = _read_track(out / "repeat.json")
    if repeat != ref or meta.get("timings") != meta.get("repeat", {}).get("timings"):
        raise ValueError("Two fresh reference contexts produced different tracks")
    report["referenceRepeated"] = True
    if not report.get("implementationUrl"):
        report["status"] = "observed"
        return
    candidate_meta = meta.get("candidate", {})
    if candidate_meta.get("error"):
        raise ValueError(candidate_meta["error"])
    if "stationary" in candidate_meta:
        report["stationaryCandidate"] = candidate_meta["stationary"]
        report["reason"] = _stationary_difference(ref, report["stationaryCandidate"])
        report["status"] = "different"
        return
    candidate = _read_track(out / "candidate.json")
    if candidate["baseline"]["trackSha256"] != ref_hash:
        raise ValueError("Candidate was recorded against a different reference")
    if ref["node"] != candidate["node"] or ref["trackId"] != candidate["trackId"]:
        raise ValueError("Selected node identity differs between recordings")
    report["candidate"] = candidate
    result = compare_tracks(ref, candidate, minimum_score=1.0)
    report["comparison"] = result
    if result["totalPairs"]:
        report["status"] = "match" if result["status"] == "pass" else "different"
        return
    # An observed change to the action duration is real, but the two time
    # grids are no longer aligned. Never average unmatched sample pairs.
    a, b = dict(ref["trigger"]), dict(candidate["trigger"])
    first, second = a.pop("denominatorMs", None), b.pop("denominatorMs", None)
    if a == b and a.get("driver") == "animation-pause" and first != second:
        report["status"] = "different"
        report["reason"] = f"Observed duration changed from {first} ms to {second} ms. Time grids differ."
        return
    raise ValueError("Incompatible sampling contracts")


def _design_fragment(timings: list[dict[str, Any]]) -> str:
    """Export only simple, directly observed effects with a single timing function."""
    tokens = []
    for index, item in enumerate(timings, 1):
        name, easing = item.get("property"), item.get("easing")
        duration, delay = item.get("durationMs"), item.get("delayMs")
        if (not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name)
                or not isinstance(easing, str) or not re.fullmatch(r"[a-z0-9.,%() +\-]{1,256}", easing)
                or any(not isinstance(t, int | float) or isinstance(t, bool) or not math.isfinite(t) or t < 0 for t in [duration, delay])
                or item.get("keyframeEasings") != ["linear", "linear"]):
            continue
        tokens.append(f"  {name}-{index}:\n    duration: {duration}ms\n    delay: {delay}ms\n"
                      f"    timingFunction: {json.dumps(easing)}")
    if not tokens:
        return ""
    return ("---\nname: Observed element motion\nmotion:\n" + "\n".join(tokens)
            + "\n---\n\n## Motion\n\nThese tokens describe simple effects on one reference element. "
            "See motion.json for the trigger, compound effects and measured samples.\n")


def _record(command: list[str], timeout: float = 240) -> subprocess.CompletedProcess[str]:
    """Forward cancellation to this recording only, allowing Playwright to close Chrome."""
    with subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException:
            # Terminate the owned child process group on interruption.
            for sig, grace in ((signal.SIGINT, 4), (signal.SIGTERM, 1), (signal.SIGKILL, 1)):
                try:
                    os.killpg(process.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    process.communicate(timeout=grace)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    continue
                # A descendant can still be alive after the leader exits.
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    break
            raise
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _run(args: argparse.Namespace, out: Path) -> int:
    started = time.monotonic()
    report: dict[str, Any] = {
        "schemaVersion": 1, "diagnosticOnly": True, "wholeCloneCertified": False,
        "status": "unmeasurable", "referenceUrl": args.url, "implementationUrl": args.against,
        "selector": args.selector, "settings": {key: vars(args)[key] for key in OPTIONS},
        "referenceRepeated": False, "checker": build_stamp.checker_stamp(),
    }
    execution_error = False
    try:
        proc = _record(_command(args, out))
        if proc.returncode:
            detail = proc.stderr.strip()[:1500] or f"Recorder exited with code {proc.returncode}"
            if proc.returncode != 1 or "capture-replay-track:" not in detail or "browserType.launch" in detail:
                execution_error = True
            raise ValueError(detail)
        meta = json.loads(proc.stdout)
        report["timings"] = {
            "reference": meta.get("timings", []), "candidate": meta.get("candidate", {}).get("timings", []),
        }
        report["manifest"] = build_recording_manifest(
            ROOT, [RECORDER, "scripts/extract/motion-runtime.mjs", "package.json",
                   "scripts/extract/motion-runtime-lock.json", "ui_clone/replay_track.py", "ui_clone/fast/motion.py"],
            browser_version=meta["browserVersion"], tool_version="playwright-core/" + meta["playwrightVersion"],
        )
        _grade(report, out, meta)
    except (ValueError, OSError, subprocess.TimeoutExpired, KeyError, TypeError, AttributeError) as exc:
        execution_error |= not isinstance(exc, ValueError)
        report["reason"] = str(exc)[:1500]
    if report["referenceRepeated"]:
        fragment = _design_fragment(report["timings"]["reference"])
        if fragment:
            (out / "DESIGN.md").write_text(fragment, encoding="utf-8")
            report["designFragment"] = "DESIGN.md"
    report["summary"] = {
        "selector": args.selector, "referenceRepeated": report["referenceRepeated"],
        "referenceSamples": len(report.get("reference", {}).get("samples", [])),
        "candidateSamples": len(report.get("candidate", {}).get("samples", [])),
        "wallSeconds": round(time.monotonic() - started, 3),
        **{k: report["comparison"][k] for k in ("matchedPairs", "totalPairs") if "comparison" in report},
        "reason": report.get("reason"),
    }
    (out / "motion.html").write_text(render_report(report), encoding="utf-8")
    (out / "motion.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "diagnosticOnly": True, "directory": str(out), **report["summary"]}))
    if execution_error:
        return 2
    return 0 if report["status"] in ("observed", "match") else 1


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        validate_url(args.url)
        if args.against is not None:
            validate_url(args.against)
        validate_options(**{key: vars(args)[key] for key in OPTIONS}, via_px=args.via_px)
        if args.repeat_stream and args.driver != "repeat-audit":
            raise ValueError("--repeat-stream requires repeat-audit")
        if (args.driver == "repeat-audit") != (args.repeat_plan is not None):
            raise ValueError("repeat-audit and --repeat-plan must be used together")
        if args.driver in ("timing-audit", "input-audit", "repeat-audit") and not args.against:
            raise ValueError(f"{args.driver} requires --against")
        out = (args.out or Path("tmp/ui-clone") / f"motion-{uuid4().hex[:12]}").expanduser().absolute()
        if args.driver == "input-audit":
            from ui_clone.fast.input_audit import run_input_audit

            return run_input_audit(args, out, _record)
        if args.wheel_boundary_px is not None:
            raise ValueError("--wheel-boundary-px requires input-audit")
        if args.control_css or any(v is not None for v in (args.step_ms, args.setup_ms, args.wheel_trace, args.repair_file)):
            raise ValueError("--control-css, --step-ms, --setup-ms, --wheel-trace and --repair-file require input-audit")
        if args.driver == "repeat-audit":
            from ui_clone.fast.repeat_audit import run_repeat_audit

            return run_repeat_audit(args, out, _record)
        out.mkdir(parents=True, exist_ok=False)
        if args.driver == "timing-audit":
            from ui_clone.fast.timing_audit import run_audit

            return run_audit(args, out, _record)
        return _run(args, out)
    except (OSError, ValueError) as exc:
        print(f"motion: {exc}", file=sys.stderr)
        return 2
