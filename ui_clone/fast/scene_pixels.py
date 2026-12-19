"""Fixed wheel-onset PNG diagnostics; never a canonical acceptance verdict."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path
from typing import Any

from PIL import Image

from ui_clone.fast.native_frames import _metric
from ui_clone.fast.scene_wheel import dispatch_valid

ARMS = ("reference", "baseline", "implementation", "repeat")
STRICT_SKEW_MS = 8
CLOCKS = ("event", "conservative", "delivered", "first-scroll")
PAIRS = (
    ("reference", "baseline"),
    ("reference", "implementation"),
    ("reference", "repeat"),
    ("repeat", "baseline"),
    ("repeat", "implementation"),
)


def finite(v: Any) -> bool:
    return type(v) in (int, float) and math.isfinite(v)


def read_json(path: Path) -> tuple[Any, str]:
    if path.is_symlink():
        raise ValueError("Symlink evidence")
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def validate_plan(plan: Any) -> None:
    if (
        not isinstance(plan, dict)
        or any(not isinstance(plan.get(k), str) or not plan[k] for k in ("selector", "group"))
        or plan.get("stream") != "png"
        or plan.get("dispatch", "timer") not in ("timer", "raf")
        or not finite(plan.get("delta"))
        or plan["delta"] == 0
        or not finite(plan.get("startPx"))
        or plan["startPx"] < 0
        or not finite(plan.get("durationMs"))
        or not 0 < plan["durationMs"] <= 60000
    ):
        raise ValueError("Invalid scene plan")
    viewport = plan.get("viewport", {})
    if not isinstance(viewport, dict) or any(
        not finite(viewport.get(k)) or viewport[k] <= 0
        for k in ("width", "height", "deviceScaleFactor")
    ):
        raise ValueError("Invalid viewport plan")
    if viewport["deviceScaleFactor"] != 1:
        raise ValueError("Wheel PNG capture requires DPR 1")


def _first_scroll(leg: dict[str, Any], frames: list[dict[str, Any]]) -> dict[str, Any]:
    """Bracket the first observed directed scroll, independently of image content."""
    t = leg["events"][0]["atMs"]
    sign = 1 if leg["label"] == "forward" else -1
    window = [f for f in frames if leg["startMs"] <= f["atMs"] <= leg["endMs"]]
    info: dict[str, Any] = {"status": "missing", "firstSwapMs": None}
    if not window or any(not finite(f["scrollY"]) for f in window):
        return dict(info, reason="Missing compositor scroll metadata")
    if window[0]["atMs"] >= t:
        return dict(info, reason="Missing pre-input swap")
    for i, f in enumerate(window):
        travel = (f["scrollY"] - leg["startY"]) * sign
        if abs(travel) <= 1:
            continue
        if f["atMs"] < t or travel < 0:
            return dict(info, reason="Pre-input or opposite movement")
        prev = window[i - 1]
        info.update(
            intervalMs=[prev["atMs"] - t, f["atMs"] - t],
            firstSwapMs=f["atMs"] - t,
            index=f["index"],
            scrollY=f["scrollY"],
        )
        if f["atMs"] - prev["atMs"] > 50:
            return dict(info, reason="Scroll onset crosses a recording gap")
        return dict(info, status="observed")
    return dict(info, reason="No directed scroll in swap metadata")


def source(folder: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    info: dict[str, Any] = {"issues": [], "hashes": {}}
    frames: list[dict[str, Any]] = []
    try:
        if any(p.is_symlink() for p in (folder, folder / "stream", folder / "stream/frames")):
            raise ValueError("Symlink evidence directory")
        visit, info["hashes"]["visit"] = read_json(folder / "visit.json")
        if (
            visit.get("kind") != "wheel-scene"
            or visit.get("schemaVersion") != 1
            or visit.get("acceptanceEligible") is not False
            or visit.get("wholeCloneCertified") is not False
        ):
            raise ValueError("Invalid diagnostic visit kind/schema")
        info["identity"] = {
            k: visit.get(k)
            for k in ("browserVersion", "playwrightVersion", "driverSha256", "observerSha256")
        }
        if any(not isinstance(v, str) or not v for v in info["identity"].values()):
            raise ValueError("Missing observer/browser identity")
        info["plan"] = visit["plan"]
        validate_plan(info["plan"])
        receipt, info["hashes"]["receipt"] = read_json(folder / "stream/receipt.json")
        manifest = folder / "stream/frames.jsonl"
        if manifest.is_symlink():
            raise ValueError("Symlink manifest")
        raw = manifest.read_bytes()
        info["hashes"]["frames"] = hashlib.sha256(raw).hexdigest()
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if visit.get("issues"):
            info["issues"].extend(visit["issues"])
        if (
            receipt.get("kind") != "cdp-png-diagnostic"
            or receipt.get("validForCanonicalComparison") is not False
            or receipt.get("initialState", {}).get("visibility") != "visible"
            or receipt.get("finalState", {}).get("visibility") != "visible"
            or receipt.get("status") != "captured"
            or receipt.get("stopReason") != "stop-file"
            or receipt.get("error")
            or receipt.get("navigationEvents")
        ):
            raise ValueError("Incomplete or navigated recording")
        if not rows or any(
            receipt.get(k) != len(rows)
            for k in ("receivedFrames", "retainedFrames", "acknowledgedFrames")
        ):
            raise ValueError("Frame receipt counts differ")
        before, after = visit["beforeClock"], visit["afterClock"]
        for clock in (before, after):
            if (
                not all(finite(clock.get(k)) for k in ("before", "after", "wall", "origin"))
                or not 0 <= clock["after"] - clock["before"] <= 2
                or not clock["before"] - 2 <= clock["wall"] - clock["origin"] <= clock["after"] + 2
            ):
                raise ValueError("Invalid document/epoch clock calibration")
        if before["origin"] != after["origin"] or before["after"] >= after["before"]:
            raise ValueError("Document clock changed")
        # Date.now has millisecond quantization; include observed calibration span/residual.
        uncertainty = 1 + max(
            c["after"] - c["before"] + abs(c["wall"] - c["origin"] - (c["before"] + c["after"]) / 2)
            for c in (before, after)
        )
        info["clockUncertaintyMs"] = uncertainty
        info["legs"] = []
        legs = visit["legs"]
        if len(legs) != 2:
            raise ValueError("Expected exactly two wheel legs")
        last_end = before["after"]
        for leg_index, leg in enumerate(legs):
            if (
                leg.get("issues")
                or leg.get("hidden") is not False
                or leg.get("label") != ("forward" if leg_index == 0 else "return")
                or leg.get("origin") != before["origin"]
            ):
                raise ValueError("Invalid, hidden or reordered leg")
            events = leg["events"]
            if len(events) != 1:
                raise ValueError("Expected exactly one wheel event per leg")
            event = events[0]
            if (
                event.get("trusted") is not True
                or event.get("deltaMode") != 0
                or event.get("deltaY") != info["plan"]["delta"] * (1 if leg_index == 0 else -1)
                or event.get("deltaX") != 0
                or not finite(event.get("atMs"))
                or not finite(event.get("observedMs"))
                or not last_end < event["atMs"] <= event["observedMs"] < after["before"]
            ):
                raise ValueError("Untrusted, unordered or uncalibrated wheel event")
            start, end = leg.get("startMs"), leg.get("endMs")
            if (
                not finite(start)
                or not finite(end)
                or not last_end
                <= start
                <= event["atMs"]
                <= event["observedMs"]
                <= end
                <= after["before"]
                or not dispatch_valid(info["plan"], leg)
                or leg.get("invalid")
                or end - event["atMs"] < info["plan"]["durationMs"]
                or not all(finite(leg.get(k)) for k in ("startY", "endY"))
                or (leg["endY"] - leg["startY"]) * event["deltaY"] <= 0
                or (leg_index == 0 and abs(leg["startY"] - info["plan"]["startPx"]) > 2)
                or (leg_index == 1 and abs(leg["startY"] - legs[0]["endY"]) > 2)
            ):
                raise ValueError("Invalid leg timing, starting position or scroll direction")
            last_end = end
            info["legs"].append(
                {
                    "atMs": event["atMs"],
                    "observedMs": event["observedMs"],
                    "eventDeliveryMs": event["observedMs"] - event["atMs"],
                    "callbackToEventMs": event["atMs"] - leg["dispatchFrame"]["callbackMs"]
                    if leg.get("dispatchFrame")
                    else None,
                    "endMs": end,
                }
            )
        previous = -math.inf
        monotonic = -math.inf
        offsets = []
        viewport = info["plan"]["viewport"]
        for index, row in enumerate(rows, 1):
            filename = f"frames/f-{index:06}.png"
            if row.get("index") != index or row.get("file") != filename:
                raise ValueError("Unexpected frame index/path")
            path = folder / "stream" / filename
            if path.is_symlink():
                raise ValueError("Symlink frame")
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != row.get("sha256") or len(content) != row.get(
                "bytes"
            ):
                raise ValueError("Frame hash/size differs")
            meta = row["metadata"]
            stamp = meta.get("timestamp")
            if not finite(stamp) or stamp < previous:
                raise ValueError("Invalid/regressing compositor timestamp")
            if stamp == previous:
                raise ValueError("Duplicate compositor timestamp")
            if "monotonicTimestamp" in meta:
                value = meta["monotonicTimestamp"]
                if not finite(value) or value <= monotonic:
                    raise ValueError("Invalid or regressing monotonic swap timestamp")
                monotonic = value
                offsets.append((stamp - value) * 1000)
            if (row.get("width"), row.get("height")) != (viewport["width"], viewport["height"]):
                raise ValueError("PNG size differs from planned viewport")
            if (
                any(
                    meta.get("device" + k.title(), viewport[k]) != viewport[k]
                    for k in ("width", "height")
                )
                or meta.get("pageScaleFactor", 1) != 1
            ):
                raise ValueError("Compositor viewport or page scale changed")
            with Image.open(path) as image:
                if image.format != "PNG" or image.size != (row.get("width"), row.get("height")):
                    raise ValueError("PNG dimensions/format differ from metadata")
                image.verify()
            if not (
                before["before"] - 1000 <= stamp * 1000 - before["origin"] <= after["after"] + 1000
            ):
                raise ValueError("Compositor timestamp outside calibrated recording")
            previous = stamp
            frames.append(
                {
                    "index": index,
                    "path": path,
                    "sha256": row["sha256"],
                    "atMs": stamp * 1000 - before["origin"],
                    "scrollY": meta.get("scrollOffsetY"),
                }
            )
        info["frameCount"] = len(frames)
        spread = max(offsets) - min(offsets) if offsets else None
        info["epochMinusMonotonicSpreadMs"] = spread
        if offsets and (len(offsets) != len(frames) or spread is None or spread > 2):
            raise ValueError("Inconsistent dual swap clocks")
        for detail, leg in zip(info["legs"], legs):
            detail["firstScroll"] = _first_scroll(leg, frames)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        info["issues"].append(str(exc))
        frames = []
    return info, frames


def compare(film: Path, out: Path, clock: str = "event") -> dict[str, Any]:
    if clock not in CLOCKS:
        raise ValueError("Unknown diagnostic clock")
    out.mkdir(parents=True, exist_ok=True)
    sources, inventories = {}, {}
    for arm in ARMS:
        sources[arm], inventories[arm] = source(film / arm)
    plan = sources["reference"].get("plan")
    if not plan:
        raise ValueError("Reference plan missing")
    validate_plan(plan)
    for arm in ARMS:
        if sources[arm].get("plan") != plan or sources[arm].get("identity") != sources[
            "reference"
        ].get("identity"):
            sources[arm]["issues"].append("Plan or recording identity differs from reference")
            inventories[arm] = []
    duration = plan["durationMs"]
    targets = list(range(0, int(duration) + 1, 100))
    if targets[-1] != duration:
        targets.append(duration)
    slots: list[dict[str, Any]] = []
    used: dict[str, set[int]] = {arm: set() for arm in ARMS}
    static_intervals: dict[str, list[dict[str, Any]]] = {"baseline": [], "implementation": []}
    for leg_index, leg_name in enumerate(("forward", "return")):
        previous: dict[str, str] = {}
        for target in targets:
            slot: dict[str, Any] = {
                "leg": leg_name,
                "targetMs": target,
                "selections": {},
                "pairs": {},
            }
            selected = {}
            for arm in ARMS:
                info, frames = sources[arm], inventories[arm]
                result: dict[str, Any] = {
                    "status": "missing",
                    "reason": "No eligible frame within 25ms",
                }
                if info["issues"]:
                    result["reason"] = "Invalid source evidence"
                elif (
                    clock == "first-scroll"
                    and info["legs"][leg_index]["firstScroll"]["status"] != "observed"
                ):
                    result["reason"] = info["legs"][leg_index]["firstScroll"]["reason"]
                else:
                    event = info["legs"][leg_index]
                    anchor = event["observedMs"] if clock == "delivered" else event["atMs"]
                    uncertainty = info["clockUncertaintyMs"]
                    if clock == "conservative":
                        uncertainty += event["eventDeliveryMs"]
                    if clock == "first-scroll":
                        anchor += event["firstScroll"]["firstSwapMs"]
                    candidates = [
                        r
                        for r in frames
                        if r["index"] not in used[arm]
                        and r["atMs"] >= anchor - 25
                        and r["atMs"] <= event["endMs"]
                    ]
                    frame = min(
                        candidates,
                        key=lambda r: (abs(r["atMs"] - anchor - target), r["index"]),
                        default=None,
                    )
                    if (
                        frame is not None
                        and abs(frame["atMs"] - anchor - target) + uncertainty <= 25
                    ):
                        used[arm].add(frame["index"])
                        name = f"selected/{arm}-{leg_name}-{target:04}.png"
                        dest = out / name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        if dest.exists():
                            if hashlib.sha256(dest.read_bytes()).hexdigest() != frame["sha256"]:
                                raise ValueError("Refusing to replace selected evidence")
                        else:
                            shutil.copyfile(frame["path"], dest)
                        with Image.open(dest) as image:
                            rgb_hash = hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()
                        selected[arm] = frame
                        result = {
                            "status": "selected",
                            "file": name,
                            "sha256": frame["sha256"],
                            "rgbSha256": rgb_hash,
                            "sameRgbAsPrevious": rgb_hash == previous[arm]
                            if arm in previous
                            else None,
                            "index": frame["index"],
                            "observedOffsetMs": frame["atMs"] - anchor,
                            "errorMs": frame["atMs"] - anchor - target,
                            "timingUncertaintyMs": uncertainty,
                            "eventDeliveryMs": event["eventDeliveryMs"],
                            "eventOffsetMs": frame["atMs"] - event["atMs"],
                            "scrollY": frame["scrollY"],
                            "timestampSemantics": "CDP frame swap metadata; delivery completeness unknown",
                        }
                slot["selections"][arm] = result
            # No comparison across gaps or direction changes. A changing pixel
            # can be unrelated to the subject, so this never alters a score.
            current = slot["selections"]
            if all(
                current[arm].get("sameRgbAsPrevious") is False for arm in ("reference", "repeat")
            ):
                for candidate in static_intervals:
                    if current[candidate].get("sameRgbAsPrevious") is True:
                        static_intervals[candidate].append(
                            dict(leg=leg_name, fromMs=slots[-1]["targetMs"], toMs=target)
                        )
            previous = {
                arm: row["rgbSha256"] for arm, row in current.items() if row["status"] == "selected"
            }
            slot["allFourShared"] = len(selected) == 4
            # A 25 ms tolerance per visit can still pair observations 50 ms apart.
            # Bound every pair, including the previous build versus candidate.
            slot["maxSkewBoundMs"] = (
                max(
                    abs(current[a]["errorMs"] - current[b]["errorMs"])
                    + current[a]["timingUncertaintyMs"]
                    + current[b]["timingUncertaintyMs"]
                    for a in ARMS
                    for b in ARMS
                    if a != b
                )
                if slot["allFourShared"]
                else None
            )
            slot["within8ms"] = slot["allFourShared"] and slot["maxSkewBoundMs"] <= STRICT_SKEW_MS
            for a, b in PAIRS:
                key = a + ":" + b
                slot["pairs"][key] = (
                    _metric(
                        selected[a]["path"],
                        selected[b]["path"],
                        (selected[a]["sha256"], selected[b]["sha256"]),
                    )
                    if a in selected and b in selected
                    else {"status": "missing", "reason": "One or both fixed-time frames missing"}
                )
            slots.append(slot)

    def means(shared: bool, rows: list[dict[str, Any]]) -> dict[str, Any]:
        output = {}
        for a, b in PAIRS:
            key = a + ":" + b
            values = [
                s["pairs"][key]
                for s in rows
                if (not shared or s["allFourShared"]) and s["pairs"][key]["status"] == "measured"
            ]
            scores = [v["ssim"] for v in values if v["ssim"] is not None]
            output[key] = {
                "count": len(values),
                "meanSSIM": sum(scores) / len(scores) if scores else None,
                "meanChangedPixelRatio": sum(v["changedPixels"] / v["totalPixels"] for v in values)
                / len(values)
                if values
                else None,
            }
        return output

    early = {}
    for label in ("forward", "return"):
        window = [s for s in slots if s["leg"] == label and s["targetMs"] <= 600]
        early[label] = dict(
            planned=len(window),
            shared=sum(s["allFourShared"] for s in window),
            within8ms=sum(s["within8ms"] for s in window),
            sharedMeans=means(True, window),
        )
    strict = [s for s in slots if s["within8ms"]]
    result = {
        "schemaVersion": 1,
        "clock": clock,
        "primary": clock == "event",
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "plan": plan,
        "targetsMs": targets,
        "toleranceMs": 25,
        "frameReuse": False,
        "timingLimit": "Calibrated document clock and trusted wheel onset; compositor timestamp accuracy and recorder load remain unproven",
        "sources": sources,
        "slots": slots,
        "summary": {
            "staticWhileReferencesChanged": static_intervals,
            "plannedPoints": len(slots),
            "allFourSharedCount": sum(s["allFourShared"] for s in slots),
            "allFourSharedMean": means(True, slots),
            "pairCoverage": means(False, slots),
            "first600ms": early,
            "within8msCount": len(strict),
            "within8msMeans": means(True, strict),
        },
    }
    report_file = out / "summary.json"
    if report_file.exists():
        raise ValueError("Refusing to replace previous summary")
    report_file.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)
    if options.out.exists():
        parser.error("--out must be a new directory")
    run = options.run_dir
    film = run / "film" if (run / "film").is_dir() else run
    if film.is_symlink():
        parser.error("Run directory must not be a symlink")
    for clock in CLOCKS:
        result = compare(
            film, options.out if clock == "event" else options.out / clock, clock=clock
        )
        print(clock, json.dumps(result["summary"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
