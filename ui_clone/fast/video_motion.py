"""Measure one-axis or simultaneous XY patch displacement from a local recording."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from bisect import bisect_left
from pathlib import Path
from typing import Any

import numpy as np
from skimage.feature import match_template

from ui_clone.fast.spring_fit import infer_spring
from ui_clone.fast.video_xy import MAX_XY_TOTAL_PIXELS, project_axis, track_xy
from ui_clone.replay_track import records_visibility, track_sha256, validate_track

Record = dict[str, Any]
FORMATS = {".mp4": "mov", ".mov": "mov", ".webm": "matroska", ".mkv": "matroska", ".gif": "gif"}
MAX_FRAMES = 600
MAX_GAP_MS = 80
MIN_NCC = 0.85
MIN_MARGIN = 0.08
CURVES = {
    "linear": (0.0, 0.0, 1.0, 1.0),
    "ease": (0.25, 0.1, 0.25, 1.0),
    "ease-in": (0.42, 0.0, 1.0, 1.0),
    "ease-out": (0.0, 0.0, 0.58, 1.0),
    "ease-in-out": (0.42, 0.0, 0.58, 1.0),
}


def decode(
    path: Path,
    box: tuple[int, ...],
    axis: str,
    search_box: tuple[int, ...] | None = None,
) -> tuple[np.ndarray, list[float], int]:
    """Decode a fixed strip. Keep timestamps from the same filter pass as the pixels."""
    fmt = FORMATS.get(path.suffix.lower())
    if not fmt or not path.is_file() or path.stat().st_size > 256 * 1024**2:
        raise ValueError("Expected a local MP4, MOV, WebM, MKV or GIF up to 256 MiB")
    source = ["-protocol_whitelist", "file", "-f", fmt, "-i", str(path.resolve())]
    info = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            *source,
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )
    video = json.loads(info.stdout)["streams"][0]
    width, height = video["width"], video["height"]
    x, y, w, h = box
    if (
        max(width, height) > 4096
        or min(x, y) < 0
        or min(w, h) < 4
        or x + w > width
        or y + h > height
    ):
        raise ValueError("Patch must be at least 4x4 within the encoded frame (max 4096 per side)")
    # A single axis uses a strip. XY uses a fixed rectangle in encoded pixels.
    left, top, sw, sh = (
        (0, 0, width, height)
        if axis == "xy"
        else (x, 0, w, height)
        if axis == "y"
        else (0, y, width, h)
    )
    if search_box is not None:
        if axis != "xy" or len(search_box) != 4:
            raise ValueError("A search box requires axis xy and x,y,width,height")
        left, top, sw, sh = search_box
        if (
            min(left, top) < 0
            or min(sw, sh) < 4
            or left + sw > width
            or top + sh > height
            or x < left
            or y < top
            or x + w > left + sw
            or y + h > top + sh
        ):
            raise ValueError("XY search box must be inside the frame and contain the initial patch")
    if sw * sh > 160_000:
        raise ValueError("Select a smaller patch (search strip exceeds 160000 pixels)")
    decoded = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-xerror",
            "-noautorotate",
            *source,
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-vf",
            f"format=gray,crop={sw}:{sh}:{left}:{top},showinfo=checksum=0",
            "-fps_mode",
            "passthrough",
            "-frames:v",
            str(
                min(MAX_FRAMES + 1, MAX_XY_TOTAL_PIXELS // (sw * sh) + 1)
                if axis == "xy"
                else MAX_FRAMES + 1
            ),
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=40,
    )
    frames = np.frombuffer(decoded.stdout, dtype=np.uint8).reshape((-1, sh, sw))
    if axis == "xy" and frames.size > MAX_XY_TOTAL_PIXELS:
        raise ValueError("XY recording exceeds 24000000 decoded pixels")
    pts = [
        float(t)
        for t in re.findall(
            rb"\[Parsed_showinfo_\d+ @ [^\]]+\]\s+n:\s*\d+\s+pts:\s*\S+\s+pts_time:(\S+)",
            decoded.stderr,
        )
    ]
    if len(frames) != len(pts) or not 3 <= len(pts) <= MAX_FRAMES:
        raise ValueError("Expected 3..600 frames with their original presentation timestamps")
    times = [round((t - pts[0]) * 1000, 6) for t in pts]
    if not all(math.isfinite(t) for t in times) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("Invalid or repeated presentation timestamp")
    if axis == "xy":
        return frames, times, 0
    return (frames, times, y) if axis == "y" else (frames.transpose(0, 2, 1), times, x)


def track(
    frames: np.ndarray, times: list[float], start: int, length: int, dpr: float
) -> list[Record]:
    """Match the first patch independently at every PTS, without temporal seeking."""
    template = frames[0, start : start + length].astype(np.float32)
    flat = float(template.std()) < 5
    samples: list[Record] = []
    for frame, ms in zip(frames, times, strict=True):
        row: Record = {"ms": ms, "px": None, "reason": None}
        samples.append(row)
        if flat:
            row["reason"] = "low-contrast-template"
            continue
        scores = match_template(frame.astype(np.float32), template).ravel()
        peak = int(scores.argmax())
        score = float(scores[peak])
        # Ignore only the small neighbourhood of the same peak.
        outside = np.abs(np.arange(len(scores)) - peak) > 2
        runner = float(scores[outside].max()) if outside.any() else -1.0
        row.update(correlation=round(score, 5), runnerUp=round(runner, 5))
        if score < MIN_NCC:
            row["reason"] = "weak-match"
        elif score - runner < MIN_MARGIN:
            row["reason"] = "ambiguous-match"
        elif ms == 0 and peak != start:
            row["reason"] = "initial-target-mismatch"
        else:
            row["px"] = (peak - start) / dpr
    return samples


def approximate_curve(rows: list[Record]) -> Record | None:
    """Rank fixed CSS curves on the entire clip. Never optimize the start or duration."""
    distance = rows[-1]["px"]
    if len(rows) < 10 or abs(distance) < 12:
        return None
    progress = np.array([row["px"] / distance for row in rows])
    if np.any(np.diff(progress) < -1e-6):
        return None
    time = np.array([row["ms"] / rows[-1]["ms"] for row in rows])
    u = np.linspace(0.0, 1.0, 1001)

    def cubic(a: float, b: float) -> np.ndarray:
        return np.asarray(3 * (1 - u) ** 2 * u * a + 3 * (1 - u) * u**2 * b + u**3)

    errors = {}
    for name, (x1, y1, x2, y2) in CURVES.items():
        model = np.interp(time, cubic(x1, x2), cubic(y1, y2))
        errors[name] = float(np.sqrt(np.mean(((progress - model) * distance) ** 2)))
    nearest, second = sorted(errors, key=lambda k: errors[k])[:2]
    if errors[nearest] > abs(distance) * 0.05 or errors[second] - errors[nearest] < 0.5:
        return None
    return {"name": nearest, "rmsePx": errors[nearest], "errorsPx": errors, "inferred": True}


def compare(rows: list[Record], raw: bytes, arm: str, axis: str, issues: list[str]) -> Record:
    """Compare signed box displacement at each video timestamp. Never extrapolate."""
    source = json.loads(raw)
    if (
        source.get("schemaVersion") != 1
        or source.get("status") not in ("observed", "match", "different")
        or source.get("referenceRepeated") is not True
        or source.get("settings", {}).get("mode") != "scroll-action"
    ):
        raise ValueError("Expected a repeated, timed scroll-action motion.json")
    reference = source.get("reference")
    selected = source.get(arm)
    if validate_track(reference) or validate_track(selected):
        raise ValueError("Invalid reference or selected track")
    if records_visibility(reference) != records_visibility(selected):
        raise ValueError("Box visibility coverage differs, re-record both tracks")
    digest = track_sha256(reference)
    if any(t["baseline"]["trackSha256"] != digest for t in (reference, selected)):
        raise ValueError("Track is not bound to the recorded reference")
    if any(t["trigger"]["type"] != "scroll-action" for t in (reference, selected)):
        raise ValueError("Expected a timed scroll-action track")
    samples = selected["samples"]
    times = [s["elapsedMs"] for s in samples]
    positions = [s["box"][axis] for s in samples]
    track_gap = max(b - a for a, b in zip(times, times[1:]))
    if track_gap > MAX_GAP_MS:
        issues.append("track-sampling-gap")
    if rows[-1]["ms"] < times[-1]:
        issues.append("recording-ends-before-track")
    if rows[-1]["ms"] > times[-1]:
        issues.append("track-ends-before-recording")
    measured = []
    for row in rows:
        row["expectedPx"] = row["deltaPx"] = None
        row["expectedGapBefore"] = False
        if row["ms"] > times[-1]:
            continue
        index = bisect_left(times, row["ms"])
        if index > 0 and times[index] - times[index - 1] > MAX_GAP_MS:
            row["expectedGapBefore"] = True
            # Exact source observations remain usable on either side of the gap.
            if row["ms"] != times[index]:
                continue
        row["expectedPx"] = float(np.interp(row["ms"], times, positions) - positions[0])
        if row["px"] is not None:
            row["deltaPx"] = row["px"] - row["expectedPx"]
            measured.append(row)
    worst = max(measured, key=lambda row: abs(row["deltaPx"]), default=None)
    return {
        "arm": arm,
        "selector": selected["node"]["selector"],
        "driver": selected["trigger"]["driver"],
        "timebase": "First video frame at track time zero. Linear interpolation at native PTS.",
        "baselineSha256": digest,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "trackEndMs": times[-1],
        "trackMaxGapMs": track_gap,
        "paired": len(measured),
        "maxAbsPx": abs(worst["deltaPx"]) if worst else None,
        "worstMs": worst["ms"] if worst else None,
    }


def analyze(
    video: Path,
    box: tuple[int, ...],
    axis: str,
    dpr: float,
    motion: Path | None,
    arm: str,
    search_box: tuple[int, ...] | None = None,
) -> Record:
    if len(box) != 4 or not 0.1 <= dpr <= 10 or axis not in ("x", "y", "xy"):
        raise ValueError("Expected box x,y,w,h, axis x, y or xy and DPR in 0.1..10")
    if not video.is_file() or video.stat().st_size > 256 * 1024**2:
        raise ValueError("Expected a regular file up to 256 MiB")
    with video.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if search_box is not None and axis != "xy":
        raise ValueError("A search box requires axis xy")
    frames, times, start = (
        decode(video, box, axis, search_box) if search_box is not None else decode(video, box, axis)
    )
    with video.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Recording changed during measurement")
    local_box = (
        (box[0] - search_box[0], box[1] - search_box[1], box[2], box[3]) if search_box else box
    )
    rows = (
        track_xy(frames, times, local_box, dpr, MIN_NCC, MIN_MARGIN)
        if axis == "xy"
        else track(frames, times, start, box[3 if axis == "y" else 2], dpr)
    )
    issues = sorted({r["reason"] for r in rows if r["reason"]})
    gap = max(b - a for a, b in zip(times, times[1:]))
    if gap > MAX_GAP_MS:
        issues.append("sampling-gap")
        for before, after in zip(rows, rows[1:]):
            if after["ms"] - before["ms"] > MAX_GAP_MS:
                after["gapBefore"] = True
    axes: dict[str, Any] = {}
    if axis == "xy":
        raw_motion = motion.read_bytes() if motion else None
        tracking_issues = issues.copy()
        for coordinate in ("x", "y"):
            projected = project_axis(rows, coordinate)
            axis_issues = tracking_issues.copy()
            axis_comparison = (
                compare(projected, raw_motion, arm, coordinate, axis_issues)
                if raw_motion is not None
                else None
            )
            axes[coordinate] = {
                "axis": coordinate,
                "samples": projected,
                "issues": axis_issues,
                "curve": None if tracking_issues else approximate_curve(projected),
                "spring": None if tracking_issues else infer_spring(projected, pixel_step=1 / dpr),
                "comparison": axis_comparison,
            }
            issues.extend(issue for issue in axis_issues if issue not in issues)
        curve = comparison = spring = None
    else:
        curve = None if issues else approximate_curve(rows)
        spring = None if issues else infer_spring(rows, pixel_step=1 / dpr)
        comparison = compare(rows, motion.read_bytes(), arm, axis, issues) if motion else None
    result: Record = {
        "schemaVersion": 1,
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "wholeCloneCertified": False,
        "status": "unresolved" if issues else "observed",
        "videoSha256": digest,
        "axis": axis,
        "scope": f"{'Simultaneous XY' if axis == 'xy' else 'One-axis'} patch displacement, {dpr:g} encoded pixels per CSS pixel. "
        + (
            f"Compared to the {arm} box from frame zero with no time shift."
            if motion
            else "Video only."
        ),
        "thresholds": {
            "minCorrelation": MIN_NCC,
            "minPeakMargin": MIN_MARGIN,
            "maxGapMs": MAX_GAP_MS,
        },
        "box": box,
        "dpr": dpr,
        "samples": rows,
        "maxGapMs": gap,
        "issues": issues,
        "curve": curve,
        "spring": spring,
        "comparison": comparison,
    }
    if axis == "xy":
        result["axes"] = axes
        result["searchBox"] = search_box
    return result


def main() -> int:
    from ui_clone.fast.video_report import render_video_report

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument(
        "--box", required=True, help="First frame patch x,y,width,height in encoded pixels"
    )
    parser.add_argument("--axis", choices=("x", "y", "xy"), required=True)
    parser.add_argument("--dpr", type=float, default=1)
    parser.add_argument(
        "--search-box", help="XY-only fixed search region x,y,width,height in encoded pixels"
    )
    parser.add_argument(
        "--motion", type=Path, help="Optional timed motion.json for the same subject"
    )
    parser.add_argument("--arm", choices=("reference", "candidate"), default="reference")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise ValueError("Output directory already exists")
        if args.arm == "candidate" and args.motion is None:
            raise ValueError("A candidate arm requires --motion")
        box = tuple(int(part) for part in args.box.split(","))
        search_box = (
            tuple(int(part) for part in args.search_box.split(",")) if args.search_box else None
        )
        report = analyze(args.video, box, args.axis, args.dpr, args.motion, args.arm, search_box)
        html = render_video_report(report)
        args.out.mkdir(parents=True)
        (args.out / "video.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        (args.out / "video.html").write_text(html, encoding="utf-8")
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        subprocess.SubprocessError,
    ) as error:
        print(f"Video analysis unavailable: {error}", file=sys.stderr)
        return 2
    print(report["status"], args.out / "video.html")
    return 1 if report["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
