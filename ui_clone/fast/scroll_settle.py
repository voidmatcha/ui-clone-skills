"""Compare fixed scroll samples with independently observed element endpoints."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import (
    entry_step,
    scroll_activity,
    scroll_clock,
    scroll_entry,
    scroll_history,
    scroll_media,
    scroll_presence,
    scroll_residual,
    scroll_settle_report,
)

Record = dict[str, Any]
_SIDES = ("ref", "impl", "repeat")
_CAPTURE = Path(__file__).resolve().parents[2] / "scripts" / "extract" / "scroll-settle.mjs"
_RECORDER = _CAPTURE.with_name("timed-viewport.mjs")
_TIMING = _CAPTURE.parents[2] / "skills/ui-capture/scripts/capture-ready/index.js"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, data: Record) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def _plan(args: argparse.Namespace) -> Record:
    for value in (args.ref, args.impl):
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            raise ValueError("use HTTP(S) addresses without embedded credentials")
    ys = [int(y) for y in args.positions.split(",")]
    if args.return_trip:
        if not 2 <= len(ys) <= 12 or not (
            all(x < y for x, y in zip(ys, ys[1:])) or all(x > y for x, y in zip(ys, ys[1:]))
        ):
            raise ValueError("--return needs 2 to 12 strictly increasing or decreasing offsets")
        ys += ys[-2::-1]
    if not 1 <= len(ys) <= 24 or any(
        not 0 <= y <= 10_000_000 for y in ys + ([args.from_y] if args.from_y is not None else [])
    ):
        raise ValueError("expected 1 to 24 document offsets in CSS pixels")
    targets = args.selector + args.inspect
    root = getattr(args, "scroll_root", None)
    if root is not None and (not root.strip() or len(root) > 512):
        raise ValueError("expected a nonempty scroll root selector up to 512 characters")
    if (
        not args.selector
        or len(targets) > 8
        or len(set(targets)) != len(targets)
        or any(not s.strip() or len(s) > 512 for s in targets)
    ):
        raise ValueError("expected 1 to 8 distinct target selectors")
    if not (1 <= args.width <= 4096 and 1 <= args.height <= 3000):
        raise ValueError("unsupported viewport")
    if not (
        0 <= args.ready_ms <= 15000
        and 50 <= args.quiet_ms <= 2000
        and 0 <= args.wait_ms
        and args.wait_ms + args.quiet_ms < args.timeout_ms <= 15000
    ):
        raise ValueError("invalid observation window")
    cadence = getattr(args, "cadence_ms", None)
    mode = "relative" if cadence is None else "scheduled"
    if cadence == "auto":
        # Freeze once, before visiting either page. A long endpoint can
        # still miss a slot and must never shift the remaining deadlines.
        cadence = args.timeout_ms + 1000
        mode = "auto"
    if cadence is not None and not args.wait_ms + args.quiet_ms < cadence <= 30_000:
        raise ValueError("--cadence-ms must exceed wait plus quiet time and be at most 30000")
    qa_digest = _sha(args.qa) if args.qa else None
    contract = scroll_entry.plan(args.qa, args.entry_selector, args.ref, args.impl, str(args.width))
    if args.qa and not contract:
        qa = json.loads(args.qa.read_bytes())
        if (qa.get("refUrl"), qa.get("implUrl")) != (args.ref, args.impl) or str(
            qa["widths"][str(args.width)]["width"]
        ) != str(args.width):
            raise ValueError("QA destinations or viewport do not match")
    if args.qa and _sha(args.qa) != qa_digest:
        raise ValueError("QA report changed during setup")
    return dict(
        viewport=dict(width=args.width, height=args.height),
        positions=ys,
        returnTrip=args.return_trip,
        fromY=args.from_y,
        scrollRoot=root,
        selectors=args.selector,
        inspect=args.inspect,
        readyMs=args.ready_ms,
        cadenceMs=cadence,
        cadenceMode=mode,
        waitMs=args.wait_ms,
        quietMs=args.quiet_ms,
        timeoutMs=args.timeout_ms,
        qaSha256=qa_digest,
        entryState=contract.get("state"),
        entrySelector=args.entry_selector,
        ref=args.ref,
        impl=args.impl,
    )


def _check_root(state: Record, plan: Record) -> None:
    selector = plan.get("scrollRoot")
    root = state.get("scrollRoot")
    if selector is None and root is None:
        return
    if not selector or not isinstance(root, dict) or root.get("selector") != selector:
        raise ValueError("scroll root does not match plan")
    fields = ("scrollTop", "scrollHeight", "clientHeight", "clientWidth", "windowX", "windowY")
    if (
        type(state.get("scrollY")) not in (int, float)
        or any(type(root.get(k)) not in (int, float) or not math.isfinite(root[k]) for k in fields)
        or not 0 < root["clientHeight"] < root["scrollHeight"]
        or root["clientWidth"] <= 0
        or root["scrollTop"] != state["scrollY"]
        or not 0 <= root["scrollTop"] <= root["scrollHeight"] - root["clientHeight"] + 1
    ):
        raise ValueError("invalid scroll root coordinates")


def _bracket(shot: Record, plan: Record, y: int, endpoint: bool) -> None:
    before, after = shot["before"], shot["after"]
    passive = set(plan.get("inspect", []))
    if not (max(0, plan["waitMs"] - 5) <= before["ms"] <= after["ms"] <= plan["timeoutMs"]):
        raise ValueError("invalid capture interval")
    for state in (before, after):
        issue = state["issue"]
        if issue is not None:
            if issue in (
                "target disappeared",
                "target replaced",
                "page changed",
                "scroll root missing, ambiguous or replaced",
                "scroll root unavailable or window moved",
            ):
                raise ValueError(issue)
            raise ValueError("target sampling failed")
        _check_root(state, plan)
        if state["viewport"] != [plan["viewport"]["width"], plan["viewport"]["height"]]:
            raise ValueError("viewport changed")
        if not abs(state["scrollY"] - y) <= 1:
            raise ValueError("target scroll position not reached")
        if endpoint and (
            state["stable"] is not True
            or state["missing"]
            or state["frames"] < 3
            or {el["selector"] for el in state["elements"]} != set(plan["selectors"]) | passive
            or any(
                el["pending"]
                or el["quietMs"] < plan["quietMs"]
                or el["opacity"] <= 0
                or el["stable"] is not True
                or el.get("passive", False) is not (el["selector"] in passive)
                or (el["selector"] not in passive and el["hit"] is not True)
                or el["quietFrames"] < 3
                for el in state["elements"]
            )
        ):
            raise ValueError("incomplete endpoint evidence")
    if plan.get("scrollRoot") and any(
        before["scrollRoot"][k] != after["scrollRoot"][k] for k in ("windowX", "windowY")
    ):
        raise ValueError("window moved during inner scroll capture")
    if endpoint and before["revision"] != after["revision"]:
        raise ValueError("endpoint changed during screenshot")


def _checked_frame(frame: Path, shot: Record) -> Path:
    if frame.is_symlink() or frame.stat().st_size > 64_000_000 or _sha(frame) != shot["sha256"]:
        raise ValueError("image digest mismatch")
    return frame


def _capture_timing(sample: Record, wait_ms: int) -> Record:
    """Recompute the diagnosis from the validated page interval, never host latency."""
    start, end = sample["before"]["ms"], sample["after"]["ms"]
    reasons = []
    if start < wait_ms - 5:
        reasons.append("early-start")
    if start > wait_ms + 100:
        reasons.append("late-start")
    elif end > wait_ms + 100:
        reasons.append("late-finish")
    result: Record = dict(
        schemaVersion=1, diagnosticOnly=True, acceptanceEligible=False,
        status="outside-window" if reasons else "within-window", reasons=reasons,
        startOffsetMs=start - wait_ms, finishOffsetMs=end - wait_ms, durationMs=end - start,
    )
    if "timing" in sample and sample["timing"] != result:
        result["reportedTimingMismatch"] = True
    phases = sample.get("hostMs")
    if isinstance(phases, dict) and set(phases) == {"beforeRead", "screenshot", "afterRead"} and all(
        type(ms) in (float, int) and 0 <= ms < math.inf for ms in phases.values()
    ):
        result["hostMs"] = phases
    return result


def _point(folder: Path, plan: Record, index: int) -> Record:
    y = plan["positions"][index]
    row: Record = dict(
        position=y, issues=[], visits={}, diagnosticOnly=True, acceptanceEligible=False
    )
    data: dict[str, Record] = {}
    for side in _SIDES:
        path = folder / side / str(index) / "observation.json"
        try:
            raw = path.read_bytes()
            observed = json.loads(raw)
            if observed["position"] != y or observed["step"] != index or observed["side"] != side:
                raise ValueError("wrong position, step or visit")
            view = observed["state"]
            keys = set()
            for element in view["elements"]:
                selector, ordinal = element["selector"], element["index"]
                if (
                    not isinstance(selector, str)
                    or type(ordinal) is not int
                    or not 0 <= ordinal < 1024
                    or (selector, ordinal) in keys
                ):
                    raise ValueError("invalid target identity")
                keys.add((selector, ordinal))
            row["visits"][side] = dict(
                observationSha256=hashlib.sha256(raw).hexdigest(),
                frames=view["frames"],
                scrollY=view["scrollY"],
                scrollRoot=view.get("scrollRoot"),
                maxGapMs=view["maxGapMs"],
                animations=view["animations"],
                earlyFrames=view.get("earlyFrames"),
                missing=view["missing"],
                targets=[
                    {
                        k: e[k]
                        for k in (
                            "selector",
                            "index",
                            "nodeId",
                            "tag",
                            "box",
                            "attributes",
                            "textHash",
                            "animationIds",
                            "passive",
                            "opacity",
                            "quietFrames",
                            "quietMs",
                            "pending",
                            "firstObservedMs",
                            "changes",
                            "hit",
                            "stable",
                        )
                    }
                    for e in view["elements"]
                ],
                issue=observed["issue"],
            )
            data[side] = observed
        except (OSError, ValueError, TypeError, KeyError):
            row["issues"].append(f"{side} has no usable observation")
    samples: dict[str, Record] = {}
    for phase in ("fixed", "endpoint"):
        paths = {}
        targets = {}
        for side, obs in data.items():
            try:
                shot = obs[phase]
                is_endpoint = phase == "endpoint"
                if is_endpoint and (obs["issue"] or not shot):
                    raise ValueError(obs["issue"] or "missing endpoint")
                _bracket(shot, plan, y, is_endpoint)
                if is_endpoint and shot["before"]["ms"] < obs["fixed"]["after"]["ms"]:
                    raise ValueError("endpoint precedes the fixed sample")
                if is_endpoint and obs["state"] != shot["after"]:
                    raise ValueError("final state does not belong to endpoint")
                frame = folder / side / str(index) / (phase + ".png")
                paths[side] = _checked_frame(frame, shot)
                # An in-flight fixed screenshot has no single trustworthy element box.
                targets[side] = shot["before"]["elements"] if is_endpoint else []
                row["visits"][side][phase + "Ms"] = [shot[k]["ms"] for k in ("before", "after")]
                row["visits"][side][phase + "Stable"] = (
                    all(shot[k]["stable"] for k in ("before", "after"))
                    and shot["before"]["revision"] == shot["after"]["revision"]
                )
            except (OSError, ValueError, TypeError, KeyError) as exc:
                row["issues"].append(f"{phase} {side} unavailable ({exc})")
        viewport = (plan["viewport"]["width"], plan["viewport"]["height"])
        row[phase] = scroll_residual.analyze(paths, targets, viewport=viewport)
        if phase == "fixed":
            for side, obs in data.items():
                # Exits can invalidate a strict bracket. Independently decode its
                # screenshot and verify the original write before using the sample.
                folder_step = folder / side / str(index)
                saved = folder_step / "fixed.json"
                try:
                    if (
                        type(obs["step"]) is not int
                        or type(obs["position"]) is not int
                        or obs["issue"] in ("page changed", "target sampling failed")
                        or saved.is_symlink()
                        or json.loads(saved.read_bytes()) != obs["fixed"]
                    ):
                        continue
                    image_sha = row[phase].get("screenshotSha256", {}).get(side)
                    if side not in paths:
                        image_sha = scroll_residual.image_digest(
                            folder_step / "fixed.png", viewport
                        )
                    if image_sha and image_sha == obs["fixed"]["sha256"]:
                        samples[side] = obs["fixed"]
                except (OSError, ValueError, TypeError, KeyError):
                    continue
        for element in row[phase]["elements"]:
            element["passive"] = element["selector"] in plan.get("inspect", [])
        for side, digest in row[phase].get("screenshotSha256", {}).items():
            if digest != data[side][phase]["sha256"]:
                row["issues"].append(f"{phase} {side} image changed during analysis")
                samples.pop(side, None)
    timing = row["fixedTiming"] = scroll_presence.fixed_timing(samples, plan)
    clock = row["fixedClock"] = scroll_clock.compare(samples, plan, index)
    scheduled_miss = plan.get("cadenceMs") is not None and clock["status"] != "within-window"
    if scheduled_miss:
        row["issues"].append("Requested document timing unresolved. Retain raw observations.")
    for side, sample in samples.items():
        if side not in timing["missing"]:
            row["visits"][side]["fixedAssets"] = [
                sample[k].get("assets") for k in ("before", "after")
            ]
            diagnostic = _capture_timing(sample, plan["waitMs"])
            row["visits"][side]["captureTiming"] = diagnostic
            if diagnostic.get("reportedTimingMismatch"):
                row["issues"].append(f"{side} capture diagnostic disagrees with page times")
    if timing["outside"]:
        row["issues"].append(
            "fixed capture outside the time window: " + ", ".join(timing["outside"])
        )
    if timing["status"] == "disjoint":
        row["issues"].append("Fixed screenshots have no shared scroll-relative time.")
    if timing["missing"] and row["fixed"]["status"] == "measured":
        row["issues"].append("unverified fixed capture: " + ", ".join(timing["missing"]))
    row["status"] = (
        "observed"
        if not row["issues"] and all(row[k]["status"] == "measured" for k in ("fixed", "endpoint"))
        else "incomplete"
    )
    row["endpointBlockers"] = scroll_activity.blockers(row["visits"])
    row["boxArrivalDifferences"] = scroll_activity.box_arrivals(row)
    row["animationDifferences"] = scroll_activity.compare(row)
    row["earlyPresence"] = scroll_activity.early_presence(
        row, [*plan["selectors"], *plan.get("inspect", [])]
    )
    row["selectorStates"] = scroll_presence.compare(samples, plan, y)
    row["videoStates"] = scroll_media.compare(samples, plan, y)
    if scheduled_miss:
        for state in [*row["selectorStates"], *row["videoStates"]]:
            if state["status"] != "unresolved":
                state["scrollRelativeStatus"] = state["status"]
                state.update(status="unresolved", reason="Requested document timing unresolved.")
    row["timeGrid"] = scroll_presence.time_grid(samples, row["selectorStates"], y, plan["waitMs"])
    row["signals"] = _signals(row)
    return row


def _signals(row: Record) -> list[str]:
    signals = []
    end = row["endpoint"]
    if row["status"] != "observed":
        return ["incomplete observation"]
    if not row["fixed"]["referenceStable"]:
        signals.append("fixed reference varied")
    if not end["referenceStable"]:
        signals.append("endpoint reference varied")
    fixed = row["fixed"]["pairs"]["ref:impl"]
    final = end["pairs"]["ref:impl"]
    if any(not visit["fixedStable"] for visit in row["visits"].values()):
        signals.append("fixed sample before confirmed stability")
    if not fixed["exact"] and final["exact"] and end["referenceStable"]:
        signals.append("fixed difference absent at the endpoint")
    if not final["exact"]:
        signals.append("residual at endpoint")
    for el in end["elements"]:
        if el["pixelChanges"]["ref:impl"]["changedPixels"]:
            if el["styleDifferences"]["ref:impl"]:
                signals.append("computed style differs inside changed region")
            for finding in el["findings"]:
                if finding.startswith("ref:impl:"):
                    signals.append(finding)
    return list(dict.fromkeys(signals))


def run(args: argparse.Namespace) -> Record:
    plan = _plan(args)
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    _write(folder / "plan.json", plan)
    config = dict(
        plan,
        out=str(folder),
        selector=args.entry_selector,
        entry={"state": plan["entryState"]} if plan["entryState"] else None,
        probe=entry_step._PROBE.replace("SELECTOR", json.dumps(args.entry_selector)),
    )
    report: Record = dict(
        schemaVersion=1,
        diagnosticOnly=True,
        acceptanceEligible=False,
        plan=plan,
        captureSha256=_sha(_CAPTURE),
        recorderSha256=_sha(_RECORDER),
        timingSha256=_sha(_TIMING),
        issues=[],
        points=[],
        status="incomplete",
    )
    step_ms = max(args.timeout_ms, plan["cadenceMs"] or 0)
    limit = 3 * (60 + 2 * args.ready_ms / 1000 + len(plan["positions"]) * (step_ms / 1000 + 12))
    try:
        with (folder / "browser.log").open("xb") as log:
            proc = subprocess.run(
                ["node", str(_CAPTURE)],
                input=json.dumps(config).encode(),
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=limit,
                check=False,
            )
        if proc.returncode:
            report["issues"].append("capture failed, see browser.log")
    except (OSError, subprocess.TimeoutExpired):
        report["issues"].append("browser failed to start or timed out")
    for side in _SIDES:
        if (folder / (side + "-error.json")).exists():
            report["issues"].append(f"{side} visit failed, see {side}-error.json")
    if args.qa and (not args.qa.is_file() or _sha(args.qa) != plan["qaSha256"]):
        report["issues"].append("QA report changed during the visits")
    for i in range(len(plan["positions"])):
        report["points"].append(_point(folder, plan, i))
    if _sha(_CAPTURE) != report["captureSha256"]:
        report["issues"].append("capture script changed during the visits")
    if _sha(_RECORDER) != report["recorderSha256"]:
        report["issues"].append("fixed screenshot recorder changed during the visits")
    if _sha(_TIMING) != report["timingSha256"]:
        report["issues"].append("capture timing helper changed during the visits")
    if not report["issues"] and all(p["status"] == "observed" for p in report["points"]):
        report["status"] = "observed"
    missed = [
        i for i, point in enumerate(report["points"])
        if point["fixedClock"]["status"] != "within-window"
    ]
    total = len(plan["positions"])
    report["documentTiming"] = dict(withinWindow=total - len(missed), total=total, unresolved=missed)
    report["stateTransitions"] = scroll_presence.transitions(report["points"], report["issues"])
    if len(report["points"]) > 1:
        report["history"] = scroll_history.compare(report["points"], report["issues"])
    _write(folder / "report.json", report)
    with (folder / "report.html").open("x", encoding="utf-8") as stream:
        stream.write(scroll_settle_report.render(report))
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ref")
    p.add_argument("impl")
    p.add_argument("--selector", action="append", required=True)
    p.add_argument(
        "--scroll-root",
        help="One visible vertical scroll container on every visit. Defaults to the window.",
    )
    p.add_argument(
        "--inspect",
        action="append",
        default=[],
        help="Additional passive layer selector, visibility unverified",
    )
    p.add_argument(
        "--positions", required=True, help="Comma-separated scroll offsets in CSS pixels"
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--return",
        dest="return_trip",
        action="store_true",
        help="Retrace an ordered sweep without reloading or duplicating its turn",
    )
    p.add_argument("--from-y", type=int)
    p.add_argument(
        "--cadence-ms",
        type=lambda value: value if value == "auto" else int(value),
        metavar="MS|auto",
        help="Schedule scrolls from DOMContentLoaded + ready-ms. Auto uses timeout-ms + 1000.",
    )
    p.add_argument("--entry-selector", default="")
    p.add_argument("--qa", type=Path)
    for name, default in [
        ("width", 1440),
        ("height", 900),
        ("ready-ms", 2500),
        ("wait-ms", 450),
        ("quiet-ms", 140),
        ("timeout-ms", 3200),
    ]:
        p.add_argument("--" + name, type=int, default=default)
    args = p.parse_args(argv)
    try:
        result = run(args)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"scroll-settle: {exc}", file=sys.stderr)
        return 2
    print(f"scroll-settle: {result['status']} (diagnostic only), {args.out / 'report.html'}")
    timing = result["documentTiming"]
    print(f"Document timing within window for {timing['withinWindow']}/{timing['total']} scroll steps.")
    if timing["unresolved"] and result["plan"]["cadenceMs"] is None:
        print("For document-timed motion, keep this run and record a separate --cadence-ms auto sweep.")
    return 0 if result["status"] == "observed" else 2


if __name__ == "__main__":
    sys.exit(main())
