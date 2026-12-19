"""Describe recorder evidence and admit separate diagnostics for current cadence failures."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

_CADENCE_REASONS = {
    "live source cadence does not match requested capture FPS",
    "recorder held browser frames to fill encoded capture cadence",
    "missing/unknown/VFR source cadence",
    "noninteger source/extracted cadence",
}


def _load(path: Path) -> dict[str, Any]:
    if path.stat().st_size > 2_000_000:
        raise ValueError("receipt exceeds byte limit")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("receipt must be an object")
    return value


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_delivery(root: Path, invocation: str) -> dict[str, Any]:
    """Check current invocation and file bindings before recommending extra visits."""
    report: dict[str, Any] = {
        "schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
        "invocationId": invocation, "eligible": False, "sources": [], "issues": [],
    }
    budget_path = root / "capture-budget.json"
    try:
        budget = _load(budget_path)
        if budget.get("invocationId") != invocation or budget.get("status") != "advisory":
            raise ValueError("capture budget belongs to another or blocked invocation")
        started = budget_path.stat().st_mtime_ns
    except (OSError, ValueError, TypeError) as exc:
        report["issues"].append(str(exc))
        return report
    for side in ("ref", "impl", "refcal"):
        directory = root / f"{side}-video"
        metadata_path = directory / "source-metadata.json"
        if not metadata_path.exists():
            continue
        row: dict[str, Any] = {
            "side": side, "valid": False, "cadenceFailure": False,
            "capturedFrames": None, "writtenFrames": None, "encodedFrameDeficit": None,
            "nativeTimestampCadenceKnown": False, "nativeFps": None, "issues": [],
        }
        report["sources"].append(row)
        try:
            metadata = _load(metadata_path)
            video = directory / "raw.webm"
            if any(p.stat().st_mtime_ns < started for p in (metadata_path, video)):
                raise ValueError("recording evidence predates the current invocation")
            if metadata.get("liveCapture") is not True or metadata.get("rawWebmSha256") != _sha(video):
                raise ValueError("metadata is not bound to the current live recording")
            reason = metadata.get("validationReason")
            row["encodedFps"] = metadata.get("sourceFps")
            row["requestedFps"] = metadata.get("requestedCaptureFps")
            row["validationReason"] = reason
            stop_path = directory / "record-stop.json"
            delivery = metadata.get("recorderFrameDelivery")
            if delivery is not None:
                stop = _load(stop_path)
                data = stop.get("data")
                if not isinstance(data, dict):
                    raise ValueError("recorder stop data is unavailable")
                captured, written = data.get("capturedFrames"), data.get("frames")
                if (stop_path.stat().st_mtime_ns < started or stop.get("success") is not True
                    or not isinstance(delivery, dict) or delivery.get("valid") is not True
                    or delivery.get("sha256") != _sha(stop_path)
                    or Path(data.get("path", "")).resolve() != video.resolve()
                    or type(captured) is not int or type(written) is not int
                    or captured <= 0 or written <= 0
                    or captured != delivery.get("capturedFrames")
                    or written != delivery.get("writtenFrames")):
                    raise ValueError("recorder stop counts or bindings are invalid")
                row.update(capturedFrames=captured, writtenFrames=written,
                           encodedFrameDeficit=max(0, written - captured))
            row["valid"] = True
            timing = metadata.get("encodedTiming")
            timestamps = timing.get("timestampCount") if isinstance(timing, dict) else None
            current_failure = (
                metadata.get("validationStatus") == "unmeasurable"
                and reason in _CADENCE_REASONS
                and type(timestamps) is int and timestamps >= 2
                and type(row["requestedFps"]) is int and row["requestedFps"] > 0
            )
            if reason == "recorder held browser frames to fill encoded capture cadence":
                current_failure = current_failure and (row["encodedFrameDeficit"] or 0) > 0
            row["cadenceFailure"] = bool(current_failure)
            report["eligible"] = report["eligible"] or row["cadenceFailure"]
        except (OSError, ValueError, TypeError) as exc:
            row["issues"].append(str(exc))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("invocation")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = inspect_delivery(args.root, args.invocation)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    for row in report["sources"]:
        if row["valid"]:
            counts = (f"captured {row['capturedFrames']}, encoded {row['writtenFrames']}, "
                      f"net extra encoded slots {row['encodedFrameDeficit']}")
            if row["capturedFrames"] is None:
                counts = "recorder frame counts unavailable"
            print(f"   Recorder delivery ({row['side']}): {counts}; native timestamp cadence unknown.")
    return 0 if report["eligible"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
