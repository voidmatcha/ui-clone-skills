"""Preflight a reviewed motion plan, then compare one target on isolated builds.

This is a diagnostic shortlist. It never edits source or supplies acceptance.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

from . import input_audit, motion, native_trace
from .command_inputs import validate_url
from .motion_targets import read_plan, route
from .native_region import Curves, inspect_steps

Row = dict[str, Any]
Scores = dict[str, float]


def native_curves(plan: Row, control: Row) -> tuple[str | None, Curves, Scores]:
    if plan.get("hover") and "hoverPoint" in control:
        plan = dict(plan, hoverPoint=control["hoverPoint"])
    report, rows = native_trace.capture(plan)
    if report["status"] != "recorded" or report["warnings"]:
        problems = [*report.get("problems", []), *report["warnings"]]
        for step in report.get("steps", []):
            problems.extend(step["problems"])
        raise ValueError("Check trace.json: " + " / ".join(problems[:3]))
    for side in "abc":
        expected = plan["candidate" if side == "c" else "reference"]
        if rows[side]["destination"] != expected:
            raise ValueError("Use the reviewed final URL for each visit")
    if plan.get("hover"):
        control.setdefault("hoverPoint", rows["a"]["initial"]["point"])
    return inspect_steps(plan, rows, control)


def _native_scores(plan: Row, control: Row) -> tuple[str, Scores]:
    state, steps, scores = native_curves(plan, control)
    if state:
        return state, {}
    first = "curves" not in control
    if first:
        control["curves"] = steps
    inactive = False
    for i, (step, original) in enumerate(zip(steps, control["curves"], strict=True)):
        # Keep one fixed set of comparison curves. No fitting to candidate timing.
        refs = np.array(original if first else [*original, *step[:2]])
        movement = np.ptp(refs, axis=1)
        if not movement.all():
            return "reference-inactive", {}
        if np.ptp(refs, axis=0).max() >= movement.min():
            return "reference-varies", {}
        if not np.ptp(step[2]):
            inactive = True
        error = np.abs(np.array(original) - step[2])
        for tick, value in enumerate(error.max(axis=0)):
            scores[f"{i}/sample/{tick}"] = float(value)
        scores[f"{i}/peakStepError"] = float(np.abs(np.diff(np.array(original) - step[2])).max())
    return ("candidate-inactive", {}) if inactive else ("measured", scores)


def _input_scores(result: Row, control: Row, original: bool) -> tuple[str, Scores]:
    clock, wheel = result.get("clock", {}), result.get("wheel", {})
    if (
        result.get("executionError")
        or not clock.get("measured")
        or clock["measured"] != clock["requested"]
    ):
        return "incomplete", {}
    if clock["referenceExact"] != clock["requested"]:
        return "reference-varies", {}
    hashes = [r["comparison"]["rgbSha256"]["a"] for r in clock["rows"]]
    if control.setdefault("frames", hashes) != hashes:
        return "reference-varies", {}
    if original and result["status"] != "observed":
        return "reference-unresolved", {}
    if (
        wheel.get("issues")
        or clock.get("issues")
        or not clock["active"]["measured"]
        or not all(clock["timing"]["motionObserved"].values())
        or any(leg["status"] not in {"observed", "different"} for leg in wheel["legs"])
        or any(arm["status"] == "unmeasurable" for arm in (clock, wheel))
    ):
        return "incomplete", {}
    scores: Scores = {}
    for row in clock["rows"]:
        pair = row["comparison"]["pairs"]["ac"]
        scores[f"{row['ms']}/ae"] = pair["ae"]
        scores[f"{row['ms']}/ssimLoss"] = 1 - pair["ssim"]
    for name, data in (("wheel", wheel), ("clock", clock["timing"])):
        for field, peaks in data["peaks"].items():
            scores[f"{name}/{field}"] = max(peaks[p]["max"] for p in ("ac", "bc"))
    for i, leg in enumerate(wheel["legs"]):
        scores[f"{i}/onset"] = abs(leg["deltaMs"])
    return "measured", scores


def _protocol(args: argparse.Namespace, target: Row, routing: Row, ref: str) -> Row:
    driver = routing["driver"]
    if driver in ("blocked", "separate"):
        raise ValueError(routing["nextAction"])
    options = target.get("options", {})
    native = (
        args.axis,
        args.pointer,
        args.hover_at,
        args.active_ms,
        args.ready_ms,
        args.duration_ms,
        args.width,
        args.height,
    )
    if driver == "input-audit":
        if any(v is not None for v in native) or args.align_hover:
            raise ValueError("input-audit requires the exact reviewed options")
        return dict(reference=ref, options=options, inputs=target.get("inputs"))
    if not args.axis or not args.pointer or args.active_ms is None:
        raise ValueError("Review --axis, --pointer and --active-ms for native input")
    argv = [
        ref,
        ref,
        "--selector=" + routing["selector"],
        "--pointer=" + args.pointer,
        "--active-ms",
        str(args.active_ms),
        "--fast-png",
        "--out",
        str(args.out),
    ]
    if driver == "native-hover":
        argv.append("--hover=" + routing["selector"])
        if args.hover_at is not None:
            argv.append("--hover-at=" + args.hover_at)
        if args.align_hover:
            argv.append("--align-hover")
    elif args.hover_at is not None:
        raise ValueError("--hover-at needs a hover target")
    elif args.align_hover:
        raise ValueError("--align-hover needs a hover target")
    else:
        argv.append("--wheel=" + ",".join(map(str, routing["deltas"])))
    for flag, key, override in (
        ("width", "width", args.width),
        ("height", "height", args.height),
        ("duration-ms", "durationMs", args.duration_ms),
        ("ready-ms", "readyWaitMs", args.ready_ms),
    ):
        value = options.get(key, override)
        if value is None or (override is not None and override != value):
            raise ValueError(f"Supply a reviewed --{flag} consistent with the plan")
        argv.extend(["--" + flag, str(value)])
    try:
        plan = native_trace.parse_plan(argv)
    except SystemExit as exc:
        raise ValueError("invalid native settings") from exc
    if "wrapPx" in options:
        if (
            args.axis not in ("left", "top")
            or options["wrapPx"] <= plan["width" if args.axis == "left" else "height"]
        ):
            raise ValueError("wrapPx requires a left or top period larger than the viewport axis")
        plan["wrapPx"] = options["wrapPx"]
    return dict(plan, axis=args.axis, targetProbe=True)


def _loop(args: argparse.Namespace, data: Row, digest: str) -> Row:
    ref = data["reference"]
    targets = {t["id"]: t for t in data["targets"]}
    if args.plan_sha256 != digest or args.target not in targets or not args.out:
        raise ValueError("expected the reviewed --plan-sha256, --target and fresh --out")
    urls = [ref, *(validate_url(url) for url in args.against)]
    if len(urls) > 5 or len(set(urls)) != len(urls):
        raise ValueError("use distinct URLs for the reference, baseline and up to three builds")
    target = targets[args.target]
    routing = route(target)
    spec = _protocol(args, target, routing, ref)
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=False)
    report: Row = dict(
        diagnosticOnly=True,
        acceptanceEligible=False,
        currentBuildVerified=False,
        planSha256=digest,
        targetId=args.target,
        driver=routing["driver"],
        target=target,
        urls=urls,
        attempts=[],
        selected=None,
        status="control-only",
    )
    # Retain the exact scope even when a capture is interrupted.
    protocol = dict(
        planSha256=digest,
        targetId=args.target,
        driver=routing["driver"],
        settings={k: v for k, v in spec.items() if k not in ("out", "candidate")},
        urls=urls,
    )
    (out / "protocol.json").write_text(json.dumps(protocol, allow_nan=False, indent=2) + "\n")
    control: Row = {}
    best: Scores = {}
    misses = 0
    for i, url in enumerate(urls):
        folder = out / str(i)
        trial = dict(spec, candidate=url)
        row: Row = dict(index=i, url=url)
        try:
            if routing["driver"] == "input-audit":
                result = input_audit.measure(trial, folder, motion._record)
                for key in ("wheel", "clock"):
                    arm = result.get(key, {})
                    row[key] = dict(
                        status=arm.get("status", "missing"), issues=arm.get("issues", [])[:8]
                    )
                if explanation := result.get("wheel", {}).get("referenceScroll"):
                    row["wheel"]["referenceScroll"] = explanation
                    row["nextAction"] = explanation["nextAction"]
                if result.get("executionError"):
                    row["error"] = result.get("reason")
                state, scores = _input_scores(result, control, i == 0)
            else:
                state, scores = _native_scores(dict(trial, out=str(folder.resolve())), control)
                if "hoverPoint" in control:
                    report["hoverPoint"] = control["hoverPoint"]
                row["regions"] = control.get("lastRegions", [])
                if state.endswith("-wrap"):
                    row["nextAction"] = (
                        "Retain the raw jump. Review the gallery period (wrapPx) or probe a continuously visible card in a separate plan."
                    )
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            ArithmeticError,
        ) as exc:
            state, scores = "incomplete", {}
            report["error"] = str(exc)[:500]
        row.update(status=state, errors=scores, decision=state)
        report["attempts"].append(row)
        if state.startswith("reference-") or (i <= 1 and state != "measured"):
            report.update(status=state, selected=None)
            break
        if not i:
            row["decision"] = "control"
            continue
        if state == "incomplete" or (best and scores and scores.keys() != best.keys()):
            report.update(status="incomplete", selected=None)
            break
        if scores:
            losses = [k for k in best if scores[k] > best[k]]
            gains = sum(scores[k] < best[k] for k in best)
            row.update(comparedTo=report["selected"], regressed=losses, improved=gains)
            if not best or (not losses and gains):
                row["decision"] = "baseline" if not best else "shortlist"
                best = scores
                report.update(status="review", selected=i)
                misses = 0
                continue
            row["decision"] = "regressed" if losses else "unchanged"
        misses += 1
        if misses == 2:
            report["status"] = "plateau"
            break
    (out / "loop.json").write_text(json.dumps(report, allow_nan=False, indent=2) + "\n")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ui-clone motion-loop", description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--plan-sha256")
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--against", action="append", default=[], help="Baseline URL, then up to three proposals"
    )
    parser.add_argument("--axis", choices=native_trace.FIELDS)
    parser.add_argument("--pointer")
    parser.add_argument("--hover-at", help="Hover entry x,y after any alignment, fixed across builds")
    parser.add_argument("--align-hover", action="store_true")
    for flag in ("width", "height", "active-ms", "ready-ms", "duration-ms"):
        parser.add_argument("--" + flag, type=int)
    args = parser.parse_args(argv)
    try:
        data, digest = read_plan(args.plan)
        if (
            not args.against
            and not args.align_hover
            and all(
                v is None
                for k, v in vars(args).items()
                if k not in ("plan", "against", "align_hover")
            )
        ):
            rows = [dict(id=t["id"], trigger=t["trigger"], **route(t)) for t in data["targets"]]
            print(
                json.dumps(
                    dict(
                        reference=data["reference"],
                        planSha256=digest,
                        rows=rows,
                        diagnosticOnly=True,
                        acceptanceEligible=False,
                    ),
                    indent=2,
                )
            )
            return 0
        report = _loop(args, data, digest)
        print(
            json.dumps(
                {k: report[k] for k in ("targetId", "status", "selected", "acceptanceEligible")}
            )
        )
        return 0 if report["status"] == "control-only" or report["selected"] is not None else 2
    except (OSError, ValueError, RecursionError) as exc:
        print("motion-loop:", exc, file=sys.stderr)
        return 2
