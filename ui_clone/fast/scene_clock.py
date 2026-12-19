"""Compare independently repeated WebGL wheel visits at fixed virtual ticks."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

from PIL import Image

from .native_frames import _metric
from .scene_compare import _number
from .scene_wheel import _issues, _measure

Row = dict[str, Any]
EPOCH = 1_700_000_000_000
ANCHOR = 60_000
STEP = 16
LABELS = ("forward", "return")
REPEATS = {
    "reference": "repeat",
    "baseline": "baseline-repeat",
    "implementation": "implementation-repeat",
}
ARMS = (*REPEATS.keys(), *REPEATS.values())
PAIRS = (
    *REPEATS.items(),
    ("reference", "baseline"),
    ("reference", "implementation"),
    ("repeat", "baseline-repeat"),
    ("repeat", "implementation-repeat"),
)
IDENTITY = ("driverSha256", "wheelSha256", "observerSha256", "browserVersion", "playwrightVersion")
HASH = re.compile("[a-f0-9]{64}")


def _targets(plan: Row) -> list[int]:
    duration = plan["durationMs"]
    if (
        type(duration) is not int
        or not 800 <= duration <= 4800
        or duration % 400
        or type(plan["delta"]) is not int
        or not 1 <= plan["delta"] <= 50000
        or type(plan["startPx"]) is not int
        or not 0 <= plan["startPx"] <= 100000
        or type(plan["initialWaitMs"]) is not int
        or not 0 <= plan["initialWaitMs"] <= 20000
        or not isinstance(plan["selector"], str)
        or not plan["selector"].strip()
        or not re.fullmatch(
            r"draw(?:Arrays|Elements)(?:Instanced)?:[0-6]:[1-9][0-9]{0,8}", plan["group"]
        )
        or plan["viewport"] != dict(width=1440, height=900, deviceScaleFactor=1)
        or (plan["epochMs"], plan["anchorMs"], plan["stepMs"], plan["realGapMs"])
        != (EPOCH, ANCHOR, STEP, 100)
        or "dispatch" in plan
        or "stream" in plan
    ):
        raise ValueError("Invalid controlled wheel plan")
    targets = [*range(0, 601, STEP), *range(800, duration + 1, 400)]
    if plan["targetsMs"] != targets or any(type(x) is not int for x in plan["targetsMs"]):
        raise ValueError("Virtual frame grid differs from plan")
    return targets


def _png(folder: Path, record: Row, name: str) -> str:
    path = folder / name
    if record["file"] != name or path.is_symlink() or not path.is_file():
        raise ValueError("Missing or redirected PNG")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != record["sha256"]:
        raise ValueError("PNG hash mismatch")
    with Image.open(BytesIO(raw)) as image:
        if image.format != "PNG" or image.size != (1440, 900):
            raise ValueError("PNG differs from planned dimensions or format")
        return hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()


def _check_state(state: Row, at: int, index: int, leg: Row, events: int) -> None:
    frame = leg["frames"][index]
    rect = state["rect"]
    if (
        state["now"] != at
        or state["wall"] != EPOCH + at
        or state["visible"] is not True
        or state["fonts"] != "loaded"
        or state["cssAnimations"] != 0
        or state["size"] != [leg["canvas"]["width"], leg["canvas"]["height"]]
        or len(rect) != 4
        or not all(map(_number, rect))
        or min(rect[2:]) <= 0
        or rect[0] >= 1440
        or rect[1] >= 900
        or rect[0] + rect[2] <= 0
        or rect[1] + rect[3] <= 0
        or state["events"] != events
        or state["groups"] != index + 1
        or state["draws"] != frame["draws"]
        or not _number(state["y"])
        or (index == 3 and state["y"] != leg["startY"])
    ):
        raise ValueError("Invalid paused clock, canvas, readiness or selected draw")


def _leg(visit: Row, index: int, folder: Path, targets: list[int]) -> list[Row]:
    leg = visit["legs"][index]
    problems = _issues(visit, index)
    if problems:
        raise ValueError(", ".join(problems))
    duration = visit["plan"]["durationMs"]
    at = ANCHOR + 512 + index * (duration + 256)
    event = leg["events"][0]
    frames = leg["frames"]
    if (
        leg["origin"] != EPOCH
        or leg["startMs"] != at - 64
        or leg["endMs"] != at + duration
        or event["atMs"] != at
        or event["observedMs"] != at
        or event["y"] != leg["startY"]
        or len(frames) != 4 + duration // STEP
        or leg["samples"][-1]["after"]["y"] != leg["endY"]
        or [s["targetMs"] for s in leg["samples"]] != targets
        or any(type(s["targetMs"]) is not int for s in leg["samples"])
    ):
        raise ValueError("Input, draw or sample history differs from declared virtual ticks")
    for n, frame in enumerate(frames):
        expected = at + (n - 3) * STEP
        if (
            frame["frame"] != frames[0]["frame"] + n
            or frame["atMs"] != expected
            or frame["lastMs"] != expected
            or (n <= 3 and frame["y"] != leg["startY"])
        ):
            raise ValueError("Missing, displaced or unstable virtual draw")
    _check_state(leg["preInput"], at, 3, leg, 0)
    _check_state(leg["input"], at, 3, leg, 1)
    output = []
    for tick, sample in zip(targets, leg["samples"]):
        n = tick // STEP + 3
        draw = frames[n]
        # A renderer may submit before the scroll motor writes the page in
        # the same tick. Comparing those two positions exposes frame order.
        row: Row = {"targetMs": tick, "y": sample["before"]["y"], "drawY": draw["y"], "issues": []}
        # Keep the original pair for inspection. Never try a neighboring tick.
        rgb = [
            _png(folder, sample[key], f"{LABELS[index]}-{tick}-{i}.png")
            for i, key in enumerate(("first", "second"), 1)
        ]
        row.update(file=sample["first"]["file"], sha256=sample["first"]["sha256"], rgbSha256=rgb[0])
        if rgb[0] != rgb[1]:
            row["issues"].append("Pixels changed while paused")
        if not _number(sample["elapsedRealMs"]) or sample["elapsedRealMs"] < 100:
            row["issues"].append("Insufficient real observation gap")
        if not sample["before"] == sample["middle"] == sample["after"]:
            row["issues"].append("State changed while paused")
        try:
            _check_state(sample["before"], at + tick, n, leg, 1)
        except ValueError as exc:
            row["issues"].append(str(exc))
        row["draw"] = dict(draw, ms=tick, endMs=tick)
        output.append(row)
    if len({r["rgbSha256"] for r in output if not r["issues"]}) < 2:
        raise ValueError("No stable changing screen observed for this direction")
    return output


def audit(folder: Path) -> tuple[Row, list[list[Row]]]:
    """Rebuild eligibility from the original visit and its two PNGs per point."""
    info: Row = {"issues": []}
    try:
        path = folder / "clock.json"
        if folder.is_symlink() or path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Invalid clock evidence path or size")
        raw = path.read_bytes()
        v = json.loads(raw)
        info["receiptSha256"] = hashlib.sha256(raw).hexdigest()
        if (
            v["kind"] != "controlled-wheel-scene"
            or v["schemaVersion"] != 1
            or v["acceptanceEligible"] is not False
            or v["wholeCloneCertified"] is not False
            or v["realTime"] is not False
            or v["issues"] != []
            or len(v["legs"]) != 2
            or not _number(v["beforePauseMs"])
            or not 0 <= v["beforePauseMs"] < ANCHOR
            or str(UUID(v["visitId"])) != v["visitId"]
            or not isinstance(v["url"], str)
            or not v["url"].startswith(("http://", "https://"))
            or any(
                not isinstance(v[k], str)
                or not v[k]
                or (k.endswith("Sha256") and not HASH.fullmatch(v[k]))
                for k in IDENTITY
            )
        ):
            raise ValueError("Incomplete or unsupported controlled wheel visit")
        targets = _targets(v["plan"])
        info.update(
            visitId=v["visitId"], url=v["url"], plan=v["plan"], identity={k: v[k] for k in IDENTITY}
        )
        legs = [_leg(v, i, folder, targets) for i in range(2)]
        info["unstablePoints"] = sum(bool(r["issues"]) for rows in legs for r in rows)
        return info, legs
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
    ) as exc:
        info["issues"].append(str(exc))
        return info, []


def _stats(rows: list[Row]) -> Row:
    result = {}
    for a, b in PAIRS:
        key = a + ":" + b
        values = [r["pairs"][key] for r in rows if key in r["pairs"]]
        rotations = [v["draw"]["rotationDegrees"] for v in values if "issue" not in v["draw"]]
        result[key] = dict(
            count=len(values),
            matrixCount=len(rotations),
            meanRotationDegrees=statistics.fmean(rotations) if rotations else None,
            exact=sum(v["exact"] for v in values),
            meanSSIM=statistics.fmean(v["ssim"] for v in values) if values else None,
            meanScrollErrorPx=statistics.fmean(v["scrollPx"] for v in values) if values else None,
            maxScrollErrorPx=max((v["scrollPx"] for v in values), default=None),
            meanDrawScrollErrorPx=statistics.fmean(v["draw"]["scrollPx"] for v in values)
            if values
            else None,
        )
    return result


def _positions(rows: list[Row], arm: str) -> dict[tuple[str, int], str]:
    """Only consecutive, moving ticks can distinguish the two possible positions."""
    positions = {}
    for a, b in zip(rows, rows[1:]):
        if a["leg"] != b["leg"] or b["targetMs"] - a["targetMs"] != STEP:
            continue
        prev, now = a["samples"][arm], b["samples"][arm]
        if prev["issues"] or now["issues"] or prev["y"] == now["y"]:
            continue
        key = (b["leg"], b["targetMs"])
        if now["drawY"] == prev["y"]:
            positions[key] = "previous"
        elif now["drawY"] == now["y"]:
            positions[key] = "current"
        else:
            positions[key] = "other"
    return positions


def _order_summary(rows: list[Row]) -> Row:
    positions = {arm: _positions(rows, arm) for arm in ARMS}
    counts = {}
    for arm, values in positions.items():
        ticks = list(values.values())
        counts[arm] = dict(
            movingTicks=len(ticks),
            previous=ticks.count("previous"),
            current=ticks.count("current"),
            other=ticks.count("other"),
        )
    repeats = {}
    for first, second in REPEATS.items():
        a, b = positions[first], positions[second]
        shared = a.keys() & b.keys()
        known = [k for k in shared if "other" not in (a[k], b[k])]
        changed = sum(a[k] != b[k] for k in known)
        repeats[first] = dict(
            sharedMovingTicks=len(shared),
            comparableTicks=len(known),
            differentTicks=changed,
            unmatchedTicks=len(a.keys() ^ b.keys()),
        )
    return dict(drawPosition=counts, repeatOrder=repeats)


def compare_clock(root: Path) -> Row:
    """Use the same fixed ticks for every visit. No time shifts or fallback frames."""
    if root.is_symlink():
        raise ValueError("Expected a fresh, local cohort")
    sources: dict[str, Row] = {}
    visits = {}
    seen = set()
    for arm in ARMS:
        source, legs = audit(root / arm)
        sources[arm] = source
        visits[arm] = legs
        if source["issues"]:
            continue
        if source["visitId"] in seen:
            source["issues"].append("Visit reused across arms")
        seen.add(source["visitId"])
        if any(source.get(k) != sources["reference"].get(k) for k in ("identity", "plan")):
            source["issues"].append("Driver, browser or plan differs from reference")
    for first, second in REPEATS.items():
        if sources[second].get("url") != sources[first].get("url"):
            sources[second]["issues"].append("Repeat URL differs")
    plan = sources["reference"].get("plan")
    if not plan:
        raise ValueError("Missing controlled reference plan")
    slots = []
    for i, label in enumerate(LABELS):
        for index, tick in enumerate(plan["targetsMs"]):
            selected = {}
            observations = {}
            for arm in ARMS:
                if sources[arm]["issues"]:
                    observations[arm] = {"issues": sources[arm]["issues"]}
                    continue
                sample = visits[arm][i][index]
                observations[arm] = {k: v for k, v in sample.items() if k != "draw"}
                if not sample["issues"]:
                    selected[arm] = sample
            pairs = {}
            for a, b in PAIRS:
                if a not in selected or b not in selected:
                    continue
                left, right = selected[a], selected[b]
                visual = _metric(
                    root / a / left["file"],
                    root / b / right["file"],
                    (left["sha256"], right["sha256"]),
                )
                if visual["status"] != "measured":
                    continue
                draw = _measure(left["draw"], right["draw"], False)
                pairs[a + ":" + b] = dict(**visual, scrollPx=abs(left["y"] - right["y"]), draw=draw)
            slots.append(
                dict(
                    leg=label,
                    targetMs=tick,
                    samples=observations,
                    pairs=pairs,
                    shared=len(pairs) == len(PAIRS),
                )
            )

    def summarize(rows: list[Row]) -> Row:
        shared = [r for r in rows if r["shared"]]
        return dict(
            planned=len(rows),
            shared=len(shared),
            matrixShared=sum(
                all("issue" not in v["draw"] for v in row["pairs"].values()) for row in shared
            ),
            sharedMeans=_stats(shared),
            pairCoverage=_stats(rows),
            **_order_summary(rows),
        )

    return dict(
        schemaVersion=1,
        kind="controlled-wheel-comparison",
        acceptanceEligible=False,
        realTime=False,
        wholeCloneCertified=False,
        sources=sources,
        slots=slots,
        summary=summarize(slots),
        first600ms={
            label: summarize([r for r in slots if r["leg"] == label and r["targetMs"] <= 600])
            for label in LABELS
        },
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error("Refusing to overwrite an earlier comparison")
    try:
        result = compare_clock(args.cohort)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, indent=2, allow_nan=False)
            f.write("\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    summary = result["summary"]
    print(
        f"Controlled samples: {summary['shared']}/{summary['planned']} shared. Native delivery untested."
    )
    return 0 if summary["shared"] == summary["planned"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
