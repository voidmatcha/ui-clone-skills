"""Distribution-level timing check for transitions whose timing varies per run.

For a RANDOM or time-varying transition, one reference recording and one clone
recording cannot be compared frame by frame: a pass or a defect is not
decidable from a single pair. This module compares the SPREAD of timing
receipts instead. Each recording contributes ``first_change`` and
``last_change`` (frame indexes, the ``.first-change`` / ``.last-change``
markers written by scripts/verify/video-transition-compare.sh) and its ``fps``.

    onset_frames    = first_change - baseline_frame   (baseline defaults to 0,
                                                       the recording start)
    duration_frames = last_change - first_change
    onset_s / duration_s = frames / fps

Verdicts (never a pass):
  envelope-consistent  clone min..max lies within the reference
                       [min - tol, max + tol] for BOTH onset and duration.
  envelope-exceeded    the clone leaves that range on some metric; the
                       violation names the metric, the side and the excess.
  unmeasurable         fewer than MIN_RECORDINGS usable recordings on a side,
                       missing or invalid markers, mixed fps, or a reference
                       spread (all identical, or too wide) that supports no
                       conclusion. The reasons are listed.

Provisional margins, chosen WITHOUT real data (no repeated-recording corpus
exists yet); revisit once real receipts are collected:
  tol_frames = max(ABS_TOL_FRAMES, REL_TOL * reference spread in frames)
  ABS_TOL_FRAMES = 2   one frame of sampling quantization on each side
  REL_TOL        = 0.15
  too wide       onset spread > MAX_ONSET_SPREAD_S, or duration spread
                 > MAX_DURATION_SPREAD_RATIO x median duration
  too narrow     both reference spreads are exactly 0 frames: the transition
                 is not time-varying, so use the default per-frame verdict.
Comparison runs in integer frames, so exact boundary ties are consistent.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MIN_RECORDINGS = 3
ABS_TOL_FRAMES = 2.0
REL_TOL = 0.15
MAX_ONSET_SPREAD_S = 1.0
MAX_DURATION_SPREAD_RATIO = 1.0
FPS_REL_EPS = 1e-6
EPS = 1e-9
LABEL = "range-consistent, not frame-equal, not a pass"
METRICS = ("onset", "duration")


@dataclass(frozen=True)
class Receipt:
    """Timing of one independent recording; frames are indexes in its frame set."""

    first_change: int
    last_change: int
    fps: float
    baseline_frame: int = 0
    source: str = ""


def read_receipt(directory: Path, fps: float) -> tuple[Receipt | None, str | None]:
    """Read ``.first-change``/``.last-change`` (and optional ``.baseline-frame``)."""

    def read_int(name: str, required: bool) -> tuple[int | None, str | None]:
        path = directory / name
        if not path.is_file():
            return (None, f"{directory}: missing {name}") if required else (0, None)
        try:
            return int(path.read_text().strip()), None
        except ValueError:
            return None, f"{directory}: {name} is not an integer"

    first, err = read_int(".first-change", True)
    if err or first is None:
        return None, err
    last, err = read_int(".last-change", True)
    if err or last is None:
        return None, err
    base, err = read_int(".baseline-frame", False)
    if err or base is None:
        return None, err
    return Receipt(first, last, fps, base, str(directory)), None


def _usable(receipt: Receipt) -> str | None:
    if receipt.fps <= 0:
        return "fps must be positive"
    if receipt.first_change < 0 or receipt.last_change < receipt.first_change:
        return f"invalid markers first={receipt.first_change} last={receipt.last_change}"
    if receipt.first_change < receipt.baseline_frame:
        return "first_change precedes baseline_frame"
    return None


def _frames(receipts: list[Receipt]) -> dict[str, list[int]]:
    return {
        "onset": [r.first_change - r.baseline_frame for r in receipts],
        "duration": [r.last_change - r.first_change for r in receipts],
    }


def _stats(values: list[int], fps: float) -> dict[str, float]:
    lo, hi, med = min(values), max(values), float(statistics.median(values))
    return {
        "minFrames": lo, "maxFrames": hi, "medianFrames": med, "spreadFrames": hi - lo,
        "minS": round(lo / fps, 6), "maxS": round(hi / fps, 6),
        "medianS": round(med / fps, 6), "spreadS": round((hi - lo) / fps, 6),
    }


def evaluate(
    ref: list[Receipt], clone: list[Receipt], *, abs_tol_frames: float = ABS_TOL_FRAMES,
    rel_tol: float = REL_TOL, min_recordings: int = MIN_RECORDINGS,
) -> dict[str, Any]:
    """Return the JSON-serializable envelope receipt for two lists of receipts."""
    reasons: list[str] = []
    sides: dict[str, list[Receipt]] = {}
    for name, items in (("reference", ref), ("clone", clone)):
        good = []
        for item in items:
            problem = _usable(item)
            if problem:
                reasons.append(f"{name} recording {item.source or '?'} unusable: {problem}")
            else:
                good.append(item)
        sides[name] = good
        if len(good) < min_recordings:
            reasons.append(f"{name} has {len(good)} usable recordings, need {min_recordings}")
    out: dict[str, Any] = {
        "schemaVersion": 1, "status": "unmeasurable", "label": LABEL, "reasons": reasons,
        "violations": [], "counts": {k: len(v) for k, v in sides.items()},
        "margins": {"absTolFrames": abs_tol_frames, "relTol": rel_tol, "provisional": True,
                    "note": "chosen without real data; revisit with collected receipts"},
    }
    fps_values = sorted({r.fps for r in sides["reference"] + sides["clone"] if r.fps > 0})
    if fps_values and fps_values[-1] - fps_values[0] > FPS_REL_EPS * fps_values[-1]:
        reasons.append(f"fps mismatch across recordings: {fps_values}")
    if reasons:
        return out
    fps = fps_values[0]
    rf, cf = _frames(sides["reference"]), _frames(sides["clone"])
    ref_stats = {m: _stats(rf[m], fps) for m in METRICS}
    clone_stats = {m: _stats(cf[m], fps) for m in METRICS}
    out["fps"] = fps
    out["reference"], out["clone"] = ref_stats, clone_stats
    if all(ref_stats[m]["spreadFrames"] == 0 for m in METRICS):
        reasons.append("reference spread is 0 frames on onset and duration: not a "
                       "time-varying transition; use the default per-frame verdict")
    if ref_stats["onset"]["spreadS"] > MAX_ONSET_SPREAD_S:
        reasons.append(f"reference onset spread {ref_stats['onset']['spreadS']}s exceeds "
                       f"{MAX_ONSET_SPREAD_S}s: any clone would fit")
    dur = ref_stats["duration"]
    if dur["spreadFrames"] > MAX_DURATION_SPREAD_RATIO * max(dur["medianFrames"], 1.0):
        reasons.append(f"reference duration spread {dur['spreadFrames']} frames exceeds "
                       f"{MAX_DURATION_SPREAD_RATIO} x median {dur['medianFrames']}: any clone would fit")
    if reasons:
        return out
    tols: dict[str, float] = {}
    for m in METRICS:
        tol = max(abs_tol_frames, rel_tol * ref_stats[m]["spreadFrames"])
        tols[m] = tol
        lo, hi = ref_stats[m]["minFrames"] - tol, ref_stats[m]["maxFrames"] + tol
        out.setdefault("allowedFrames", {})[m] = {"min": lo, "max": hi, "tolFrames": tol}
        below = lo - clone_stats[m]["minFrames"]
        above = clone_stats[m]["maxFrames"] - hi
        for side, excess in (("below", below), ("above", above)):
            if excess > EPS:
                out["violations"].append({
                    "metric": m, "side": side, "excessFrames": round(excess, 3),
                    "excessS": round(excess / fps, 6)})
    out["violations"].sort(key=lambda v: -v["excessFrames"])
    out["status"] = "envelope-exceeded" if out["violations"] else "envelope-consistent"
    return out


def summary_line(result: dict[str, Any]) -> str:
    """One text line in the style of the *-result.txt headers; never says pass."""
    parts = [f"transition-envelope: {result['status']} ({LABEL})"]
    counts = result["counts"]
    parts.append(f"N ref={counts['reference']} clone={counts['clone']}")
    if "reference" in result:
        for m in METRICS:
            r, c = result["reference"][m], result["clone"][m]
            parts.append(f"{m} ref {r['minS']:.3f}..{r['maxS']:.3f}s clone {c['minS']:.3f}..{c['maxS']:.3f}s")
    for v in result["violations"]:
        parts.append(f"{v['metric']} {v['side']} envelope by {v['excessS']:.3f}s ({v['excessFrames']:g} frames)")
    if result["status"] == "unmeasurable":
        parts.append("reasons: " + "; ".join(result["reasons"]))
    return " | ".join(parts)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--ref", action="append", default=[], metavar="FRAMES_DIR",
                   help="reference frame dir holding .first-change/.last-change (repeat per recording)")
    p.add_argument("--clone", action="append", default=[], metavar="FRAMES_DIR")
    p.add_argument("--fps", type=float, required=True)
    p.add_argument("--json-out", type=Path)
    p.add_argument("--summary-out", type=Path)
    args = p.parse_args(argv)
    problems: list[str] = []
    lists: dict[str, list[Receipt]] = {}
    for name, dirs in (("reference", args.ref), ("clone", args.clone)):
        lists[name] = []
        for d in dirs:
            receipt, err = read_receipt(Path(d), args.fps)
            if receipt:
                lists[name].append(receipt)
            elif err:
                problems.append(err)
    result = evaluate(lists["reference"], lists["clone"])
    result["reasons"] = problems + result["reasons"]
    if problems:
        result["status"] = "unmeasurable"
    line = summary_line(result)
    if args.json_out:
        args.json_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.summary_out:
        args.summary_out.write_text(line + "\n", encoding="utf-8")
    print(line)
    return {"envelope-consistent": 0, "envelope-exceeded": 1}.get(result["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
