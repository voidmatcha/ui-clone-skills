"""Retain a bounded set of worst/sampled failures and passing samples after calibration."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

_FRAME = re.compile(r"f-(\d+)\.png$")
_FAILURE = re.compile(r"^\| f-(\d+) \|(?: *([0-9.]+) *\|)?", re.MULTILINE)
_VIDEO_SUFFIXES = {".mp4", ".webm", ".mkv", ".mov"}


def _ranges(numbers: list[int]) -> list[list[int]]:
    result: list[list[int]] = []
    for number in sorted(numbers):
        if result and number == result[-1][1] + 1:
            result[-1][1] = number
        else:
            result.append([number, number])
    return result


def select_failure_rows(rows: dict[int, float | None], limit: int) -> list[int]:
    """Worst-scoring half plus evenly spaced rows across the failure span, first and last included.

    ``limit`` 0 keeps no failing row. Rows without a parsable score rank after
    scored ones, so a table that lost its scores degrades to even sampling.
    """
    ordered = sorted(rows)
    if limit <= 0:
        return []
    if len(ordered) <= limit:
        return ordered
    worst = sorted(ordered, key=lambda row: (rows[row] is None, rows[row] if rows[row] is not None else 0.0, row))
    keep = set(worst[: max(1, limit // 2)]) | {ordered[0], ordered[-1]}
    leftovers = [row for row in ordered if row not in keep]
    spread = min(limit - len(keep), len(leftovers))
    for index in range(max(0, spread)):
        keep.add(leftovers[(index * (len(leftovers) - 1)) // max(1, spread - 1)])
    # Even picks can collide on short leftovers; top up from the worst-ranked.
    for row in worst:
        if len(keep) >= limit:
            break
        keep.add(row)
    return sorted(keep)


def _footprint(root: Path) -> dict[str, int]:
    sizes = {"pngBytes": 0, "videoBytes": 0, "otherBytes": 0}
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        key = ("pngBytes" if path.suffix == ".png" else "videoBytes" if path.suffix in _VIDEO_SUFFIXES
               else "otherBytes")
        sizes[key] += path.stat().st_size
    return sizes


def _drop_working_clips(root: Path) -> list[dict[str, Any]]:
    """Delete a clip that was cut from a recording kept beside it: the receipt says where to cut it again."""
    dropped = []
    for receipt in sorted(root.glob("*-video/working-video.json")):
        clip, raw = receipt.parent / "working.mkv", receipt.parent / "raw.mp4"
        try:
            facts = json.loads(receipt.read_text(encoding="utf-8"))
            kept = facts["rawMd5"] == hashlib.md5(raw.read_bytes()).hexdigest()  # noqa: S324 - identity, not security
            size = clip.stat().st_size
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if kept and not clip.is_symlink():
            clip.unlink()
            dropped.append({"clip": str(clip.relative_to(root)), "bytes": size, "trimStartSeconds": facts.get("trimStartSeconds")})
    return dropped


def retain_interaction_frames(root: Path, sample_limit: int = 5, jitter: int = 1,
                              failure_limit: int = 24) -> dict[str, Any]:
    """Delete surplus PNGs only with a complete result; preserve videos and receipts.

    Each directory keeps at most ``failure_limit`` failing rows (the worst by
    score plus an even spread across the failure span, first and last included)
    with their jitter neighbours, and ``sample_limit`` extra passing frames. A
    fully divergent capture therefore stays bounded; result.txt still lists
    every failing row and the receipt records what was dropped, separately for
    failing and passing frames. Recordings are never touched, only the clips cut
    from them, and the receipt reports their size because they, not PNGs,
    dominate the footprint.
    """
    if sample_limit < 0 or jitter < 0 or failure_limit < 0:
        raise ValueError("sample_limit, failure_limit and jitter must be nonnegative")
    receipt: dict[str, Any] = {
        "schemaVersion": 2, "mode": "bounded-failures-and-bounded-sample",
        "sampleLimitPerDirectory": sample_limit, "failureLimitPerDirectory": failure_limit,
        "jitterFrames": jitter, "directories": [], "droppedFrames": 0, "droppedBytes": 0,
        "droppedFailureFrames": 0, "droppedPassingFrames": 0,
    }
    result_path = root / "result.txt"
    result = result_path.read_text(encoding="utf-8") if result_path.is_file() else ""
    scores: dict[int, float | None] = {}
    for row, score in _FAILURE.findall(result):
        try:
            scores[int(row)] = float(score) if score else None
        except ValueError:
            scores[int(row)] = None
    all_failures = sorted(scores)
    failures = set(select_failure_rows(scores, failure_limit))
    receipt["failureRowsTotal"] = len(all_failures)
    receipt["failureRowsRetained"] = sorted(failures)
    receipt["failureRowsDropped"] = len(all_failures) - len(failures)
    # Never prune incomplete/aborted captures, which have no final measurement.
    complete = all(re.search(rf"^{field}: .+$", result, re.MULTILINE)
                   for field in ("Pass", "Fail", "Verdict", "Total frames"))
    receipt["status"] = "applied" if complete else "preserved-incomplete-measurement"
    if complete:
        for directory in sorted(root.glob("*-frames")):
            if not directory.is_dir() or directory.is_symlink():
                continue
            frames = sorted(path for path in directory.glob("f-*.png")
                            if _FRAME.fullmatch(path.name) and not path.is_symlink())
            if not frames:
                continue
            side = directory.name.split("-", 1)[0]
            try:
                marker = root / f"{side}-frames" / ".first-change"
                offset = max(0, int(marker.read_text().strip()) - 1) if side != "diff" else 0
            except (OSError, ValueError):
                # Without alignment metadata, failure-to-source mapping is unknown.
                receipt["directories"].append({"directory": directory.name,
                                                "status": "preserved-missing-alignment"})
                continue
            def indices(rows: set[int], side: str = side, offset: int = offset) -> set[int]:
                if side == "diff":
                    return set(rows)
                return {row + offset + delta for row in rows for delta in range(-jitter, jitter + 1)}

            keep_indices = indices(failures)
            failing_indices = indices(set(all_failures))
            passing = [path for path in frames if int(_FRAME.fullmatch(path.name)[1]) not in keep_indices]  # type: ignore[index]
            if sample_limit and passing:
                pool = [path for path in passing
                        if int(_FRAME.fullmatch(path.name)[1]) not in failing_indices]  # type: ignore[index]
                sample = ({pool[(index * (len(pool) - 1)) // max(1, sample_limit - 1)]
                           for index in range(min(sample_limit, len(pool)))} if pool else set())
            else:
                sample = set()
            dropped: list[int] = []
            dropped_failure = 0
            dropped_bytes = 0
            for path in passing:
                if path in sample:
                    continue
                number = int(_FRAME.fullmatch(path.name)[1])  # type: ignore[index]
                dropped_failure += number in failing_indices
                dropped_bytes += path.stat().st_size
                dropped.append(number)
                path.unlink()
            receipt["directories"].append({
                "directory": directory.name, "status": "applied", "sourceOffset": offset,
                "beforeFrames": len(frames), "retainedFrames": len(frames) - len(dropped),
                "sampledPassingFrames": len(sample), "droppedFrames": len(dropped),
                "droppedFailureFrames": dropped_failure,
                "droppedPassingFrames": len(dropped) - dropped_failure,
                "droppedBytes": dropped_bytes, "droppedFrameRanges": _ranges(dropped),
            })
            receipt["droppedFailureFrames"] += dropped_failure
            receipt["droppedPassingFrames"] += len(dropped) - dropped_failure
            receipt["droppedFrames"] += len(dropped)
            receipt["droppedBytes"] += dropped_bytes
        receipt["droppedWorkingClips"] = _drop_working_clips(root)
    root.mkdir(parents=True, exist_ok=True)
    receipt["footprint"] = _footprint(root)
    (root / "frame-retention.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--sample-limit", type=int, default=5)
    parser.add_argument("--jitter", type=int, default=1)
    parser.add_argument("--failure-limit", type=int, default=24)
    args = parser.parse_args()
    retain_interaction_frames(args.root, args.sample_limit, args.jitter, args.failure_limit)


if __name__ == "__main__":
    main()
