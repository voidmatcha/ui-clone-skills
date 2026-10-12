"""Retain interaction failures and a small sample after all calibration finishes."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

_FRAME = re.compile(r"f-(\d+)\.png$")
_FAILURE = re.compile(r"^\| f-(\d+) \|", re.MULTILINE)


def _ranges(numbers: list[int]) -> list[list[int]]:
    result: list[list[int]] = []
    for number in sorted(numbers):
        if result and number == result[-1][1] + 1:
            result[-1][1] = number
        else:
            result.append([number, number])
    return result


def retain_interaction_frames(root: Path, sample_limit: int = 5, jitter: int = 1) -> dict[str, Any]:
    """Delete passing PNGs only with a complete result; preserve videos and receipts.

    Failure frames are uncapped. The cap applies to additional passing samples,
    so a fully divergent capture keeps the evidence needed to diagnose it.
    """
    if sample_limit < 0 or jitter < 0:
        raise ValueError("sample_limit and jitter must be nonnegative")
    receipt: dict[str, Any] = {
        "schemaVersion": 1, "mode": "failures-and-bounded-sample",
        "sampleLimitPerDirectory": sample_limit, "jitterFrames": jitter,
        "directories": [], "droppedFrames": 0, "droppedBytes": 0,
    }
    result_path = root / "result.txt"
    result = result_path.read_text(encoding="utf-8") if result_path.is_file() else ""
    failures = {int(row) for row in _FAILURE.findall(result)}
    # Never prune incomplete/aborted captures, which have no final measurement.
    complete = all(re.search(rf"^{field}: .+$", result, re.MULTILINE)
                   for field in ("Pass", "Fail", "Verdict", "Total frames"))
    receipt["failureRows"] = sorted(failures)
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
            failure_indices = {row + offset + delta for row in failures
                               for delta in range(-jitter, jitter + 1)}
            if side == "diff":
                failure_indices = failures
            passing = [path for path in frames if int(_FRAME.fullmatch(path.name)[1]) not in failure_indices]  # type: ignore[index]
            if sample_limit and passing:
                sample = {passing[(index * (len(passing) - 1)) // max(1, sample_limit - 1)]
                          for index in range(min(sample_limit, len(passing)))}
            else:
                sample = set()
            dropped: list[int] = []
            dropped_bytes = 0
            for path in passing:
                if path in sample:
                    continue
                dropped_bytes += path.stat().st_size
                dropped.append(int(_FRAME.fullmatch(path.name)[1]))  # type: ignore[index]
                path.unlink()
            receipt["directories"].append({
                "directory": directory.name, "status": "applied", "sourceOffset": offset,
                "beforeFrames": len(frames), "retainedFrames": len(frames) - len(dropped),
                "sampledPassingFrames": len(sample), "droppedFrames": len(dropped),
                "droppedBytes": dropped_bytes, "droppedFrameRanges": _ranges(dropped),
            })
            receipt["droppedFrames"] += len(dropped)
            receipt["droppedBytes"] += dropped_bytes
    root.mkdir(parents=True, exist_ok=True)
    (root / "frame-retention.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--sample-limit", type=int, default=5)
    parser.add_argument("--jitter", type=int, default=1)
    args = parser.parse_args()
    retain_interaction_frames(args.root, args.sample_limit, args.jitter)


if __name__ == "__main__":
    main()
