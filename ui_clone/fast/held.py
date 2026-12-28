"""Tell a clone defect from a condition that was not equal, for slices that failed QA.

QA photographs two live pages. A film, a moving strip or a slow frame can put
them at different moments, and the slice then fails although the clone is right.
This command visits both pages twice with the page clock and the films held. It
explains a failed slice. It never changes the slice's score or verdict.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
from PIL import Image

from ui_clone.fast import scroll_driver
from ui_clone.fast.held_phase import diagnose as diagnose_phase
from ui_clone.fast.held_phase import initial_counts, random_activity, stream_activity
from ui_clone.fast.qa_compare import (
    DEFAULT_SLICE_THRESHOLD,
    DEFAULT_SSIM_THRESHOLD,
    pixel_diff_fraction,
)
from ui_clone.metrics import multiscale_ssim

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify" / "capture-held.mjs"
# Two visits to one page must come out almost the same before the pages are compared.
HELD_DIFF = 0.005
HELD_SSIM = 0.99
# A button is a small part of the window, so a hover is also judged on the target alone.
HOVER_MARGIN = 24
SAME_PLACE_ROWS = 3
VISITS = ("ref-1", "ref-2", "impl-1", "impl-2")
EXPLANATION = {
    "conditions": "the pages match within the QA limits once the clock and films are held",
    "clone-part": "the whole window is within the QA limits, but a part of it is visibly different on the clone",
    "clone-small": "the clone differs by less than the QA limits with the clock and films held",
    "clone": "the pages still differ with the clock and films held",
    "not-held": "the conditions could not be made equal, so the cause is open",
}
IDENTICAL = "identical: no pixel differs once the clock and films are held"


def compare_area(a: Path, b: Path, area: list[int]) -> dict[str, Any]:
    """Compare one part of two pictures. The box is still given in the whole picture."""
    with TemporaryDirectory() as folder:
        parts = []
        for name, file in (("a", a), ("b", b)):
            parts.append(Path(folder) / f"{name}.png")
            with Image.open(file) as image:
                image.convert("RGB").crop((area[0], area[1], area[2], area[3])).save(parts[-1])
        pair = compare(parts[0], parts[1])
    if pair["box"]:
        pair["box"] = [pair["box"][0] + area[0], pair["box"][1] + area[1], pair["box"][2] + area[0], pair["box"][3] + area[1]]
    return pair


def hover_area(shots: dict[str, dict[str, Any]]) -> list[int] | None:
    """The hovered target on both pages with a margin, or None when it was not recorded."""
    boxes = [shots[name].get("hoverBox") for name in VISITS]
    if any(not isinstance(box, list) or len(box) != 4 for box in boxes):
        return None
    with Image.open(shots["ref-1"]["file"]) as image:
        width, height = image.size
    edges = [(min if side < 2 else max)(float(box[side]) for box in boxes if box) for side in range(4)]
    area = [max(0, math.floor(edges[0]) - HOVER_MARGIN), max(0, math.floor(edges[1]) - HOVER_MARGIN),
            min(width, math.ceil(edges[2]) + HOVER_MARGIN), min(height, math.ceil(edges[3]) + HOVER_MARGIN)]
    return area if area[2] > area[0] and area[3] > area[1] else None


def within_limits(pair: dict[str, Any]) -> bool:
    return bool(pair["ssim"] >= DEFAULT_SSIM_THRESHOLD and pair["diffFraction"] <= DEFAULT_SLICE_THRESHOLD)


def compare(a: Path, b: Path) -> dict[str, Any]:
    with Image.open(a) as raw_a, Image.open(b) as raw_b:
        left, right = raw_a.convert("RGB"), raw_b.convert("RGB")
    if left.size != right.size:
        return {"diffFraction": 1.0, "ssim": 0.0, "changedPixels": None, "box": None}
    pixels, others = np.asarray(left), np.asarray(right)
    changed = (pixels != others).any(axis=2)
    if not changed.any():
        return {"diffFraction": 0.0, "ssim": 1.0, "changedPixels": 0, "box": None}
    rows, columns = np.flatnonzero(changed.any(axis=1)), np.flatnonzero(changed.any(axis=0))
    box = [int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1] if rows.size else None
    return {"diffFraction": round(pixel_diff_fraction(pixels / 255.0, others / 255.0), 5), "ssim": float(multiscale_ssim(a, b)),
            "changedPixels": int(changed.sum()), "box": box}


FILM_NOT_MOVED = "a film on the {} could not be moved to a set time"


def explain(shots: dict[str, dict[str, Any]], same_random: bool = False, asked: int | None = None) -> dict[str, Any]:
    """Name the cause for one offset from the four visits."""
    missing = [name for name in VISITS if name not in shots]
    if missing:
        return {"cause": "not-held", "explanation": EXPLANATION["not-held"],
                "problems": [f"no matching observation on {', '.join(missing)}"],
                "heldPair": None, "samePage": None}
    files = {name: Path(shots[name]["file"]) for name in VISITS}
    itself = {"reference": compare(files["ref-1"], files["ref-2"]), "implementation": compare(files["impl-1"], files["impl-2"])}
    pairs = [compare(files[a], files[b]) for a in VISITS[:2] for b in VISITS[2:]]
    worst = min(pairs, key=lambda pair: (pair["ssim"], -pair["diffFraction"]))
    problems = []
    for name in VISITS:
        side = "reference" if name.startswith("ref") else "implementation"
        for film in shots[name].get("films", []):
            if not film["held"]:
                problems.append(FILM_NOT_MOVED.format(side)
                                + (": this browser cannot play it; set UI_CLONE_CHROMIUM_PATH to one that can" if film.get("playable") is False
                                   else "" if film["canSeek"] else ": it has loaded nothing, as with preload=\"none\"" if film.get("loaded") is False
                                   else ": its server may not support byte ranges"))
        if shots[name].get("fontsReady") is not True:
            problems.append(f"the fonts on the {side} did not finish loading")
        kind = shots[name].get("targetKind", "hover")
        if shots[name].get("hoverFound") is False:
            several = (shots[name].get("hoverPoint") or {}).get("status") == "ambiguous"
            problems.append(f"the {kind} selector matches several elements on the {side}: name exactly one" if several
                            else f"the {kind} target was not found on the {side}")
        elif shots[name].get("hoverInView") is False:
            problems.append(f"the {kind} target is outside the window on the {side}, so the pointer never entered it: choose an offset or a target in view")
        if shots[name].get("scrollScheduleTruncated") is True:
            problems.append("the bounded container scroll schedule was truncated")
        if shots[name].get("imagesReady") is not True:
            names = ", ".join(str(n) for n in shots[name].get("imagesPending") or [])
            problems.append(f"an image on the {side} did not finish loading" + (f" ({names})" if names else ""))
    reached = [float(value) for value in (shots[name].get("reached") for name in VISITS) if isinstance(value, int | float)]
    if len(reached) < len(VISITS) or max(reached) - min(reached) > 2:
        problems.append(f"the visits stopped at different scroll offsets {reached}")
    elif asked and max(reached) < 2:
        problems.append(f"no visit left the top of the page for offset {asked}: it is as high as the window or scrolls by its own code, so compare it with --wheel")
    requested = shots["ref-1"].get("requested")
    limits = [shots[name].get("scrollLimit") for name in VISITS]
    clamped = False
    if requested is not None or shots["ref-1"].get("scrollStep"):
        for receipt in limits:
            if isinstance(receipt, dict) and receipt.get("kind") == "element" and receipt.get("valid") is not True:
                problems.append(f"the scroll container was not measurable: {receipt.get('reason', 'unknown')}")
        elements = [r for r in limits if isinstance(r, dict) and r.get("kind") == "element"]
        if shots["ref-1"].get("scrollStep") and elements and (len(elements) != len(VISITS) or len({r.get("viewport") for r in elements}) != 1):
            problems.append("the visits have different scroll container step sizes")
    if requested is not None:
        valid_limits = all(isinstance(r, dict) and r.get("valid") is True
                           and isinstance(r.get("maximum"), int | float) and math.isfinite(r["maximum"])
                           and r["maximum"] > 0 and r.get("kind") in ("document", "element") for r in limits)
        if valid_limits:
            native_limits = [r for r in limits if isinstance(r, dict)]
            maxima = [r["maximum"] for r in native_limits]
            comparable = (max(maxima) - min(maxima) <= 2
                          and len({(r.get("kind"), r.get("axis")) for r in native_limits}) == 1)
            # Different page heights alone do not invalidate a shared in-range offset.
            if not comparable and any(abs(actual - requested) > 2 for actual in reached):
                problems.append("the visits have different native scroll limits")
            clamped = comparable and requested > max(maxima) + 2 and len(reached) == len(VISITS) and all(
                isinstance(native_limits[i].get("actual"), int | float)
                and abs(native_limits[i]["actual"] - shots[name]["reached"]) <= 2
                and abs(shots[name]["reached"] - min(requested, native_limits[i]["maximum"])) <= 2
                for i, name in enumerate(VISITS)
            )
        if not clamped and any(abs(actual - requested) > 2 for actual in reached):
            problems.append(f"requested offset {requested} was not reached on all visits {reached}")
    hover_receipts = [shots[name].get("hoverReceipt") for name in VISITS]
    measured_hover = [r for r in hover_receipts if isinstance(r, dict)]
    hover_text_differs = False
    if any(r is not None for r in hover_receipts):
        if not all(isinstance(r, dict) and r.get("trusted") is True and r.get("status") == "ready"
                   for r in hover_receipts):
            problems.append("the hover owner did not receive the trusted pointer on every visit")
        else:
            owners = [r.get("owner") or {} for r in measured_hover]
            if any(r.get("anchor") != measured_hover[0].get("anchor") for r in measured_hover):
                problems.append("the hover visits used different fractional anchors")
            for field in ("tag", "role"):
                values = [o.get(field) for o in owners]
                if any(value != values[0] for value in values):
                    problems.append(f"the hover owners have a different {field}: "
                                    + ", ".join(f"{name} {value or 'none'}" for name, value in zip(VISITS, values)))
            labels = [o.get("text") for o in owners]
            if labels[0] != labels[1] or labels[2] != labels[3]:
                problems.append("the hover owner text varied between repeat visits")
            hover_text_differs = labels[0] != labels[2]
    # Compare receipts separately from successful seeks. Missing callbacks say nothing about presentation.
    films = [shots[name].get("films", []) for name in VISITS]
    presentation = "no-video"
    video_lag: dict[str, Any] = {"status": "unknown", "diagnosticOnly": True}
    unheld = [name for name in VISITS if shots[name].get("unheldCanvasVideos", 0)]
    if unheld:
        presentation = "unknown"
        for name in unheld:
            side = "reference" if name.startswith("ref") else "implementation"
            problems.append(f"a canvas on the {side} received video input outside the held films")
    elif any(films):
        presentation = "unknown"
        if len({len(group) for group in films}) == 1:
            times = [[(item.get("presented") or {}).get("mediaTime") for item in group] for group in films]
            if all(isinstance(t, int | float) for group in times for t in group):
                presentation = "same-media-times" if all(group == times[0] for group in times) else "different-media-times"
                stable = times[0] == times[1] and times[2] == times[3]
                video_lag = {"status": "stable-within-side" if stable else "variable-within-side", "diagnosticOnly": True,
                             "crossSideLagSeconds": [float(b) - float(a) for a, b in zip(times[0], times[2], strict=True)
                                                     if isinstance(a, int | float) and isinstance(b, int | float)]}
                if presentation == "different-media-times":
                    problems.append("the videos reported different presented media times across visits")
    for side, pair in itself.items():
        if pair["ssim"] < HELD_SSIM or pair["diffFraction"] > HELD_DIFF:
            first = shots["ref-1" if side == "reference" else "impl-1"]
            random = f"; the page drew {first['randomCalls']} random numbers, see --same-random" if first.get("randomCalls") and not same_random else ""
            problems.append(f"two visits to the {side} differ (ssim {pair['ssim']}, diff {pair['diffFraction']}){random}")
    area = hover_area(shots)
    target: dict[str, Any] | None = None
    if area:
        for side, (a, b) in (("reference", VISITS[:2]), ("implementation", VISITS[2:])):
            if not within_limits(compare_area(files[a], files[b], area)):
                problems.append(f"two visits to the {side} differ around the hovered target")
        around = [compare_area(files[a], files[b], area) for a in VISITS[:2] for b in VISITS[2:]]
        poorest = min(around, key=lambda pair: (within_limits(pair), pair["ssim"], -pair["diffFraction"]))
        target = {"area": area, **poorest}
    # Four identical pictures leave nothing that a playing film could have changed. One that did not play may hide a difference.
    if all(pair["changedPixels"] == 0 for pair in [*pairs, *itself.values()]):
        problems = [problem for problem in problems if not re.fullmatch(FILM_NOT_MOVED.format("(reference|implementation)"), problem)]
    if problems:
        cause = "not-held"
    elif all(within_limits(pair) for pair in pairs) and (target is None or within_limits(target)):
        cause = "conditions"
    else:
        cause = "clone"
    left = max(pairs, key=lambda pair: pair["diffFraction"])
    remains = left["diffFraction"] > max(pair["diffFraction"] for pair in itself.values())
    if cause == "conditions" and remains:
        # Both pages repeat themselves, so the moment of capture cannot explain it. Two visits to one page may differ this much.
        repeats = all(pair["ssim"] >= HELD_SSIM and pair["diffFraction"] <= HELD_DIFF for pair in pairs)
        cause = "clone-small" if repeats else "clone-part"
    explanation = IDENTICAL if cause == "conditions" and all(pair["changedPixels"] == 0 for pair in pairs) else EXPLANATION[cause]
    if cause in {"clone-small", "clone-part"}:
        share = "under 0.01%" if left["diffFraction"] < 0.0001 else f"{left['diffFraction']:.2%}"
        explanation += f": {share} of the pixels clearly differ, look inside {left['box']}"
    if cause == "clone" and target and not within_limits(target):
        explanation += f": around the hovered target ssim {target['ssim']}, {target['diffFraction']:.2%} of the pixels clearly differ in {target['box']}"
    return {"cause": cause, "explanation": explanation, "hoverTarget": target, "differenceRemains": remains, "problems": sorted(set(problems)),
            "hoverOwnerTextDiffers": hover_text_differs, "videoPresentation": presentation, "videoLag": video_lag, "scrollClamped": clamped,
            "heldPair": worst, "samePage": itself}


def moments(text: str) -> list[int]:
    times = sorted({int(value) for value in text.split(",")})
    if times[0] < 0:
        raise ValueError("a time must not be negative")
    return times


def distances(text: str) -> list[int]:
    try:
        return moments(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r} is not a list of distances down the page, such as 400,900: negative ones are not supported") from exc


def failed_offsets(report: dict[str, Any], width: int) -> list[int]:
    rows = ((report.get("widths") or {}).get(str(width)) or {}).get("slices") or []
    return sorted({int(row["offset"]) for row in rows if isinstance(row.get("offset"), int | float) and not row.get("pass")})


def _element_scroll(selector: str, axis: str, stop: int | None = None) -> str:
    """Use one explicit, visible native scroller. Never fall through to the page."""
    dimension, position, prop = ("Width", "scrollLeft", "left") if axis == "x" else ("Height", "scrollTop", "top")
    move = f"el.scrollTo({{{prop}: {stop}, behavior: 'instant'}});" if stop is not None else ""
    return f"""(() => {{
        let nodes;
        try {{ nodes = document.querySelectorAll({json.dumps(selector)}); }} catch {{ return null; }}
        if (nodes.length !== 1) return null;
        const el = nodes[0], r = el.getBoundingClientRect(), style = getComputedStyle(el);
        if (!el.client{dimension} || el.scroll{dimension} <= el.client{dimension}
            || !['scroll', 'auto', 'overlay'].includes(style.overflow{axis.upper()})
            || !el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))) return null;
        {move}
        return el.{position};
    }})()"""


def scroll_steps(offsets: list[int], height: int, container: str | None = None, axis: str = "y") -> list[dict[str, Any]]:
    """Pass through the page one screen at a time, as QA does."""
    plan, at = [], 0
    for y in sorted(set(offsets)):
        stops = [*range(at + height, y, height), y] if y else [0]
        steps = [_element_scroll(container, axis, stop) if container else scroll_driver.scroll_script(stop)
                 for stop in stops]
        plan.append({"y": y, "steps": steps})
        at = y
    return plan


def markdown(report: dict[str, Any]) -> str:
    lines = ["# Pages compared with the clock and films held", "",
             "Diagnostic only. The QA scores and verdicts are unchanged. A held clock can change the order in which",
             "a page loads and measures itself, so take positions from ordinary visits.", "",
             *(["Both pages were given the same random numbers. Without that, no two visits are equal.", ""] if report["sameRandom"] else []),
             "| Offset or moment | Cause | Pages compared (ssim, changed pixels) | Same page twice (ssim) |", "| --- | --- | --- | --- |"]
    for row in report["slices"]:
        pair, own = row["heldPair"], row["samePage"]
        if pair is None:
            lines.append(f"| {row['moment']} | not-held | unavailable | unavailable |")
            lines.extend(f"| | {problem} | | |" for problem in row["problems"])
            continue
        place = f" in {pair['box']}" if pair["box"] else ""
        lines.append(f"| {row['moment']} | {row['cause']}: {row['explanation']} | {pair['ssim']}, {pair['changedPixels']}{place} "
                     f"| reference {own['reference']['ssim']}, implementation {own['implementation']['ssim']} |")
        lines.extend(f"| | {problem} | | |" for problem in row["problems"])
    for item in report.get("initialCounts", []):
        lines += ["", f"Before advancing the clock, `{item['selector']}` had {item['status']} "
                  f"({item['counts']}). Counts include hidden elements."]
    streams = report.get("streamActivity")
    if streams:
        lines += ["", f"Active random streams — {streams['status']}. Matching counts cannot prove equal draws."]
    phase = report.get("phaseAlignment")
    if phase:
        lines += ["", f"Sampled intro phase: {phase['status']}. {phase['reason']}."]
        if phase.get("implementationOffsetMs") is not None:
            lines.append(f"Implementation time minus reference time: {phase['implementationOffsetMs']} ms, "
                         f"{phase['matchedSamples']}/{phase['totalSamples']} moments. Diagnostic only.")
    activity = report.get("randomActivity")
    if activity:
        lines += ["", f"Random calls — {activity['status']}. Counts do not identify the values drawn."]
        for side, count in activity.get("firstCounts", {}).items():
            lines.append(f"- {side} started at {count} calls at {activity['timesMs'][0]} ms, "
                         f"then added {activity['deltas'][side]} between samples.")
    boxes = Counter(tuple(row["heldPair"]["box"]) for row in report["slices"] if row["cause"].startswith("clone") and row["heldPair"]["box"])
    box, places = boxes.most_common(1)[0] if boxes else ((), 0)
    if places >= SAME_PLACE_ROWS:
        lines += ["", f"The same part of the window, {list(box)}, differs in {places} rows. That is usually one fixed element, such as a consent bar. "
                      "Compare it once, then dismiss it on both pages with `--click` to see what else differs."]
    return "\n".join(lines) + "\n"


def _budget_s(shots: int, intro_ms: int, settle_ms: int) -> int:
    """Seconds to allow. A heavy page can need ten real seconds for one on the held clock."""
    return 120 + 20 * shots + len(VISITS) * (intro_ms + shots * settle_ms) // 100


def main(argv: list[str] | None = None, *, quiet: bool = False) -> int:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast held", description=__doc__,
                                     epilog="Exit code: 0 the pages match, 1 the capture failed, 2 a row could not be held equal, 3 the clone differs, even if within the QA limits.")
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--from", dest="report", type=Path, help="fast-qa.json: explain every slice that did not pass")
    source.add_argument("--offsets", help="comma-separated scroll offsets")
    parser.add_argument("--scroll-container", help="unique CSS selector for a visible scrollable element on both pages")
    parser.add_argument("--axis", choices=("x", "y"), default="y", help="axis of the selected scroller (nonnegative offsets)")
    parser.add_argument("--out", type=Path, required=True, help="new directory for the images and held.json")
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--intro-ms", type=int, default=9000, help="time on the held clock before the first scroll")
    parser.add_argument("--settle-ms", type=int, default=3000, help="time on the held clock after each scroll")
    parser.add_argument("--intro", type=moments, default=[], help="comma-separated times on the held clock to compare before the first scroll, in ms")
    parser.add_argument("--hover", action="append", default=[], metavar="SELECTOR",
                        help="compare 100, 300 and 1000 ms after the pointer enters, at the last offset; the selector must find the target on both pages")
    parser.add_argument("--press", action="append", default=[], metavar="SELECTOR",
                        help="compare 100, 300 and 1000 ms after a real click, last of all; repeat it to go on from there, such as to close a menu")
    moving = parser.add_mutually_exclusive_group()
    moving.add_argument("--moving-at", type=moments, metavar="MS,...",
                        help="compare at up to eight moments per scroll step (16 through 320 ms)")
    moving.add_argument("--moving", action="store_true",
                        help="also compare 200 ms after every scroll on the way, while reveals still run")
    parser.add_argument("--wheel", type=distances, default=[], metavar="PX",
                        help="comma-separated distances down the page to turn a real mouse wheel, for a page that scrolls by its own code")
    parser.add_argument("--click", help="selector pressed after the intro on both pages, such as a consent button")
    parser.add_argument("--count-selector", action="append", default=[], metavar="CSS",
                        help="count matches before advancing the clock for --intro (up to four selectors)")
    parser.add_argument("--same-random", action="store_true",
                        help="give both pages the same random numbers, to compare scrambled text, random staggers or endless motion; "
                             "code that draws in another order still gets other numbers")
    args = parser.parse_args(argv)
    selectors = [css.strip() for css in args.count_selector]
    if selectors and (not args.intro or len(selectors) > 4 or len(set(selectors)) != len(selectors)
                      or any(not css or len(css) > 4096 for css in selectors)):
        parser.error("--count-selector needs --intro and up to four distinct, nonempty CSS selectors")
    if args.out.exists():
        parser.error(f"{args.out} exists and may hold earlier evidence")
    try:
        offsets = failed_offsets(json.loads(args.report.read_text(encoding="utf-8")), args.width) if args.report else [
            int(value) for value in (args.offsets or "").split(",") if value]
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        parser.error(f"cannot read the offsets: {exc}")
    if args.report and not offsets:
        parser.error("there is no failed slice to explain")
    if not offsets and not args.intro and not args.hover and not args.press and not args.wheel:
        parser.error("give --from, --offsets, --intro, --hover, --press or --wheel")
    if offsets and min(offsets) < 0:
        parser.error("offsets must not be negative")
    moving_ms = args.moving_at or ([200] if args.moving else [])
    if len(moving_ms) > 8 or any(not 16 <= t <= 320 for t in moving_ms):
        parser.error("--moving-at needs up to eight times between 16 and 320 ms")
    if moving_ms and not offsets:
        parser.error("--moving or --moving-at needs --from or --offsets")
    if args.axis == "x" and not args.scroll_container:
        parser.error("--axis x needs --scroll-container")
    if args.scroll_container is not None and (not args.scroll_container.strip() or not args.offsets):
        parser.error("--scroll-container needs a selector and explicit --offsets")
    if min(args.width, args.height) <= 0:
        parser.error("width and height must be positive")
    out = args.out.resolve()
    scrolls = scroll_steps(offsets, args.width if args.axis == "x" else args.height, args.scroll_container, args.axis)
    position = _element_scroll(args.scroll_container, args.axis) if args.scroll_container else scroll_driver.position_script()
    shots = len(offsets) + len(args.intro) + len(args.wheel) + max(args.wheel, default=0) // 2000 + 3 * len(args.hover + args.press) + len(moving_ms) * sum(len(scroll["steps"]) for scroll in scrolls)
    if args.scroll_container and moving_ms:
        # The browser discovers client size. Budget for the bounded schedule even on narrow rails.
        shots += len(moving_ms) * sum(min(512, max(0, y - previous - 1))
                                      for previous, y in zip([0, *offsets], offsets, strict=False))
    plan = {"visits": [{"name": name, "url": args.ref_url if name.startswith("ref") else args.impl_url} for name in VISITS],
            "scrollContainer": args.scroll_container, "axis": args.axis,
            "offsets": scrolls, "movingMs": moving_ms, "position": position, "pagePosition": scroll_driver.position_script(), "out": str(out),
            "width": args.width, "height": args.height, "intro": args.intro, "hovers": args.hover, "presses": args.press, "wheels": args.wheel, "hoverMs": [100, 300, 1000], "introMs": args.intro_ms, "settleMs": args.settle_ms, "frameMs": 16, "click": args.click, "sameRandom": args.same_random, "countSelectors": selectors}
    try:
        done = subprocess.run(["node", str(SCRIPT)], input=json.dumps(plan), capture_output=True, text=True,
                              timeout=_budget_s(shots, args.intro_ms, args.settle_ms), check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        said = getattr(exc, "stderr", None) or b""
        text = said.decode(errors="replace") if isinstance(said, bytes) else said
        print(f"held: the pages could not be captured: {exc}", *text.strip().splitlines()[-4:], sep="\n  ", file=sys.stderr)
        return 1
    if done.returncode:
        if "Execution context was destroyed" in done.stderr and (args.press or args.click):
            print("held: a page left for another address while it was captured. A pressed control may be a link: "
                  "press one that stays on the page, or use --hover.", file=sys.stderr)
            return 1
        print(f"held: the pages could not be captured: {done.stderr.strip()[-1500:]}", file=sys.stderr)
        return 1
    recorded = json.loads(done.stdout)
    visits = {visit["name"]: {shot["id"]: shot for shot in visit["shots"]} for visit in recorded}
    observed = list(dict.fromkeys(at for visit in visits.values() for at in visit))
    if not observed:
        print("held: no samples were captured", file=sys.stderr)
        return 1
    taken = [{name: visits[name][at] for name in VISITS if at in visits.get(name, {})} for at in observed]
    with ThreadPoolExecutor(4) as pool:
        rows = [{"offset": int(at) if at.isdigit() else None, "moment": at, **explained, "visits": shots}
                for at, shots, explained in zip(observed, taken, pool.map(lambda at, row: explain(row, args.same_random, int(at) if at.isdigit() else None), observed, taken), strict=True)]
    report = {"schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False, "refUrl": args.ref_url, "implUrl": args.impl_url,
              "scrollContainer": args.scroll_container, "axis": args.axis,
              "width": args.width, "height": args.height, "sameRandom": args.same_random, "movingMs": moving_ms, "slices": rows}
    if selectors:
        report["initialCounts"] = initial_counts(selectors, {v["name"]: v.get("initialCounts") for v in recorded})
    if args.same_random and args.intro:
        report["phaseAlignment"] = diagnose_phase(rows, args.same_random, compare)
        report["randomActivity"] = random_activity(rows)
        if len(args.intro) >= 2:
            report["streamActivity"] = stream_activity(rows)
    (out / "held.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    text = markdown(report)
    (out / "held.md").write_text(text, encoding="utf-8")
    if not quiet:
        print(text)
    causes = {row["cause"] for row in rows}
    return 3 if causes & {"clone", "clone-part", "clone-small"} else 2 if "not-held" in causes else 0
