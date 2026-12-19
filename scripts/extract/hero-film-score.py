#!/usr/bin/env python3
"""Score timestamp-selected hero films without deriving acceptance."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ui_clone.fast.hero_activity import compare_activity  # noqa: E402
from ui_clone.fast.motion_pixels import _read, compare_triplet  # noqa: E402

ARMS = ("r1", "c1", "r2")
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 3 * 96 * 1024 * 1024


def number(value: Any) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def run_issues(run: dict[str, Any], duration: int, byte_limit: int) -> list[str]:
    """Derive visit health from raw facts, independently of producer issue labels."""
    issues = [str(v) for v in run.get("issues", [])]
    status = run.get("status")
    if type(status) is not int or not 200 <= status < 300:
        issues.append("Navigation status failed or is unknown")
    frames, receipt = run.get("frames", []), run.get("receipt", {})
    if receipt.get("status") != "captured" or receipt.get("stopReason") != "stop-file" or receipt.get("error"):
        issues.append("Recorder did not finish with a clean stop-file")
    if receipt.get("framesAfterFailure", 0) != 0 or "firstRejectedFrame" in receipt:
        issues.append("Recorder rejected frames or received deliveries after failure")
    counts = [receipt.get(k) for k in ("receivedFrames", "retainedFrames", "acknowledgedFrames")]
    if any(type(v) is not int or v != len(frames) for v in counts):
        issues.append("Recorder delivery or manifest counts disagree")
    retained = sum(f.get("bytes", 0) for f in frames)
    if receipt.get("retainedBytes") != retained or retained > byte_limit:
        issues.append("Recorder byte receipt or visit budget disagrees")
    start, end = run.get("start", {}), run.get("end", {})
    for label, state in (("start", start), ("end", end)):
        if any(not number(state.get(k)) for k in ("origin", "now", "wall", "dcl", "fcp")):
            issues.append(f"Missing {label} navigation/paint clock")
            continue
        if state["origin"] <= 0 or state["dcl"] <= 0 or state["fcp"] <= 0 or state["now"] < state["dcl"]:
            issues.append(f"Invalid {label} navigation/paint clock")
        if state.get("visible") != "visible" or abs(state["wall"] - state["origin"] - state["now"]) > 10:
            issues.append(f"Invalid {label} visibility or wall clock")
    if any(start.get(k) != end.get(k) for k in ("origin", "dcl", "fcp")):
        issues.append("Navigation or paint clock changed during visit")
    if not run.get("finalUrl") or any(state.get("url") != run.get("finalUrl") for state in (start, end)):
        issues.append("Navigation URL changed or is unknown")
    if all(number(end.get(k)) for k in ("now", "dcl", "fcp")):
        if end["now"] < end["dcl"] + duration or end["now"] < end["fcp"]:
            issues.append("Visit ended before declared capture duration or paint")
    if number(start.get("now")) and number(end.get("now")) and end["now"] < start["now"]:
        issues.append("Navigation clock moved backwards")
    return issues


def frame_path(base: Path, arm: str, name: Any) -> Path:
    if not isinstance(name, str) or not re.fullmatch(arm + r"/frames/f-\d{6}\.png", name):
        raise ValueError("Unsafe frame path")
    path = base
    for part in Path(name).parts:
        path /= part
        if path.is_symlink():
            raise ValueError("Symlink frame paths are not allowed")
    if not path.resolve().is_relative_to(base):
        raise ValueError("Frame path escapes audit directory")
    return path


def verify_file(path: Path, frame: dict[str, Any], width: int, height: int) -> str | None:
    try:
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_FILE:
            return "Missing or oversized PNG"
        if path.stat().st_size != frame.get("bytes"):
            return "PNG byte length differs from manifest"
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            header = handle.read(24)
            digest.update(header)
            while block := handle.read(128 * 1024):
                digest.update(block)
        if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            return "Invalid PNG header"
        if struct.unpack(">II", header[16:24]) != (width, height):
            return "PNG dimensions differ from viewport"
        if (frame.get("width"), frame.get("height")) != (width, height):
            return "Manifest dimensions differ from viewport"
        if digest.hexdigest() != frame.get("sha256"):
            return "PNG SHA256 differs from manifest"
    except OSError as exc:
        return f"PNG unavailable: {exc.__class__.__name__}"
    return None


def activity_intervals(
    output_slots: list[dict[str, Any]], selections: list[dict[str, Any]],
    runs: dict[str, Any], files: dict[tuple[str, int], tuple[Path, str | None]],
    base: Path, width: int, height: int, max_gap: float,
) -> list[dict[str, Any]]:
    """Use adjacent targets only, preserving every withheld interval and reason."""
    intervals = []
    for index in range(1, len(output_slots)):
        before, after = output_slots[index - 1:index + 1]
        issues = []
        for label, endpoint in (("from", before), ("to", after)):
            if not endpoint["valid"]:
                issues.append(f"Invalid {label} target: " + "; ".join(endpoint["issues"]))
        if not issues:
            for arm in ARMS:
                first = selections[index - 1][arm]["index"]
                last = selections[index][arm]["index"]
                if last <= first:
                    issues.append(f"{arm}: Selected frame indices do not increase")
                    continue
                between = runs[arm]["frames"][first - 1:last]
                if any(files[arm, frame["index"]][1] is not None for frame in between):
                    issues.append(f"{arm}: Intervening frame files are incomplete or invalid")
                times = [frame["metadata"]["timestamp"] for frame in between]
                if any((right - left) * 1000 > max_gap for left, right in zip(times, times[1:])):
                    issues.append(f"{arm}: Intervening compositor delivery exceeds time gap")
        evidence = None
        if not issues:
            try:
                pairs = {}
                # Six endpoint RGB arrays at most; no movie-sized pixel cache.
                for arm in ARMS:
                    images = []
                    for selected in (selections[index - 1][arm], selections[index][arm]):
                        path = frame_path(base, arm, selected["file"])
                        problem = verify_file(path, selected, width, height)
                        if problem:
                            raise ValueError(f"{arm}: {problem} during activity read")
                        pixels, digest = _read(path, width, height)
                        if digest != selected["sha256"]:
                            raise ValueError(f"{arm}: PNG changed during activity read")
                        images.append(pixels)
                    pairs[arm] = (images[0], images[1])
                evidence = compare_activity(pairs)
            except (OSError, ValueError) as exc:
                issues.append(f"Activity evidence unavailable: {exc}")
        intervals.append({"fromMs": before["targetMs"], "toMs": after["targetMs"],
                          "issues": issues, "evidence": evidence})
    return intervals


def consistent_environment(audit: dict[str, Any]) -> bool:
    """Old manifests omit all profile evidence. Never infer a partial profile."""
    states = [audit["runs"].get(arm, {}).get(phase, {}) for arm in ARMS for phase in ("start", "end")]
    if "environment" not in audit and all("environment" not in state for state in states):
        return True
    requested = audit.get("environment")
    if not isinstance(requested, dict) or set(requested) - {"timezoneId", "locale"}:
        return False
    first = states[0].get("environment")
    if not isinstance(first, dict) or any(first.get(k) != v for k, v in requested.items()):
        return False
    for state in states:
        actual = state.get("environment")
        if actual != first or type(actual.get("dark")) is not bool:
            return False
        if any(not isinstance(actual.get(k), str) or not actual[k].strip() for k in ("timezoneId", "locale")):
            return False
    return True


def score_audit(audit_path: Path) -> dict[str, Any]:
    audit_path = audit_path.resolve(strict=True)
    if not audit_path.is_file() or audit_path.stat().st_size > MAX_FILE:
        raise ValueError("Audit must be a regular JSON file no larger than 16 MiB")
    raw = audit_path.read_bytes()
    audit = json.loads(raw)
    if audit.get("schemaVersion") != 1 or audit.get("diagnosticOnly") is not True:
        raise ValueError("Expected a diagnostic hero-film schemaVersion 1 audit")
    width, height = (audit.get("viewport", {}).get(key) for key in ("width", "height"))
    if any(type(v) is not int or not 7 <= v <= 4096 for v in (width, height)):
        raise ValueError("Invalid screenshot dimensions")
    if width * height > 1440 * 900:
        raise ValueError("Viewport exceeds diagnostic memory bound")
    duration = audit.get("durationMs")
    if type(duration) is not int or not 500 <= duration <= 15000:
        raise ValueError("Declared duration must be an integer in 500..15000 ms")
    options = audit.get("options", {})
    targets = options.get("targets")
    if not isinstance(targets, list) or not 1 <= len(targets) <= 32 or any(
        not number(v) or not 0 <= v <= duration or (i > 0 and v <= targets[i - 1])
        for i, v in enumerate(targets)
    ):
        raise ValueError("Invalid declared target schedule")
    limits = [options.get(k) for k in ("withinMs", "spreadMs", "maxGapMs")]
    if any(not number(v) or not 0 < v <= bound for v, bound in zip(limits, (40, 34, 100))):
        raise ValueError("Declared tolerances exceed producer bounds")
    within, spread, gap = limits
    byte_limit = options.get("maxBytesPerVisit", 96 * 1024 * 1024)
    if type(byte_limit) is not int or not 0 < byte_limit <= 96 * 1024 * 1024:
        raise ValueError("Invalid declared per-visit byte budget")
    runs = audit.get("runs", {})
    files: dict[tuple[str, int], tuple[Path, str | None]] = {}
    total = 0
    for arm in ARMS:
        run = runs.get(arm, {})
        frames = run.get("frames", [])
        if not isinstance(frames, list) or len(frames) > 1000:
            raise ValueError("Frame manifest exceeds diagnostic bound")
        for index, frame in enumerate(frames, 1):
            if not isinstance(frame, dict) or frame.get("index") != index:
                raise ValueError("Frame indices must be consecutive")
            size = frame.get("bytes")
            if type(size) is not int or not 0 < size <= MAX_FILE:
                raise ValueError("Invalid declared PNG size")
            total += size
            if total > MAX_TOTAL:
                raise ValueError("Frame manifests exceed 288 MiB diagnostic bound")
            path = frame_path(audit_path.parent, arm, frame.get("file"))
            files[arm, index] = (path, verify_file(path, frame, width, height))
    visit_issues = {arm: run_issues(runs.get(arm, {}), duration, byte_limit) for arm in ARMS}
    environment_ok = consistent_environment(audit)
    clocks: dict[str, Any] = {}
    for clock in ("dcl", "fcp"):
        selected = audit.get("selection", {}).get(clock, {})
        slots = selected.get("slots", [])
        if not isinstance(slots, list) or len(slots) > 32:
            raise ValueError("Too many derived timestamp slots")
        derived_issues = []
        if not environment_ok:
            derived_issues.append("Capture environment missing, inconsistent or outside the declared profile")
        if [selected.get(k) for k in ("withinMs", "spreadMs", "maxGapMs")] != limits:
            derived_issues.append("Derived tolerances differ from declared options")
        if [slot.get("targetMs") for slot in slots] != targets:
            derived_issues.append("Derived target schedule differs from declared options")
        output_slots = []
        selections = []
        for target in targets:
            matches = [slot for slot in slots if slot.get("targetMs") == target]
            slot = matches[0] if len(matches) == 1 else {}
            issues = derived_issues + [str(v) for v in slot.get("issues", [])]
            if not slot:
                issues.append("Missing or duplicated declared target slot")
            if slot.get("valid") is not True:
                issues.append("Producer marked timestamp slot invalid")
            paths = {}
            times = []
            for arm in ARMS:
                run = runs.get(arm, {})
                issues.extend(f"{arm}: {v}" for v in visit_issues[arm])
                start = run.get("start", {})
                origin, anchor, fcp = (start.get(k) for k in ("origin", clock, "fcp"))
                frames = run.get("frames", [])
                chosen = slot.get("frames", {}).get(arm, {})
                if not frames or not all(number(v) for v in (origin, anchor, fcp)) or anchor <= 0:
                    issues.append(f"{arm}: Missing frames or navigation/paint anchor")
                    continue
                timestamps = [f.get("metadata", {}).get("timestamp") for f in frames]
                if not all(number(v) for v in timestamps) or any(a >= b for a, b in zip(timestamps, timestamps[1:])):
                    issues.append(f"{arm}: Invalid frame timestamp sequence")
                    continue
                elapsed = [v * 1000 - origin - anchor for v in timestamps]
                nearest = min(range(len(frames)), key=lambda n: abs(elapsed[n] - target))
                frame = frames[nearest]
                if any(chosen.get(k) != frame.get(k) for k in ("index", "file", "sha256", "bytes", "width", "height")):
                    issues.append(f"{arm}: Selection differs from timestamp-nearest manifest frame")
                ms = elapsed[nearest]
                times.append(ms)
                if not number(chosen.get("ms")) or abs(chosen["ms"] - ms) > 0.001:
                    issues.append(f"{arm}: Selected elapsed time differs from raw timestamp")
                if abs(ms - target) > within:
                    issues.append(f"{arm}: Target outside time tolerance")
                if nearest == 0 or nearest == len(frames) - 1 or elapsed[nearest - 1] > target or elapsed[nearest + 1] < target or elapsed[nearest + 1] - elapsed[nearest - 1] > gap:
                    issues.append(f"{arm}: Missing dense temporal support")
                if ms + anchor < fcp:
                    issues.append(f"{arm}: Frame predates first contentful paint")
                path, error = files[arm, frame["index"]]
                if error:
                    issues.append(f"{arm}: {error}")
                paths[arm] = path
            if len(times) != 3 or max(times) - min(times) > spread:
                issues.append("Visits exceed timestamp spread or have missing timestamps")
            comparisons = None
            if not issues:
                try:
                    measured = compare_triplet({"a": paths["r1"], "b": paths["r2"], "c": paths["c1"]}, width, height)
                    for key, arm in (("a", "r1"), ("b", "r2"), ("c", "c1")):
                        if measured["sha256"][key] != slot["frames"][arm]["sha256"]:
                            raise ValueError("PNG changed while scoring")
                    comparisons = {"r1_r2": measured["pairs"]["ab"], "r1_c1": measured["pairs"]["ac"], "r2_c1": measured["pairs"]["bc"]}
                except (OSError, ValueError) as exc:
                    issues.append(f"Pixel measurement unavailable: {exc}")
            output_slots.append({"targetMs": target, "valid": not issues, "issues": list(dict.fromkeys(issues)), "comparisons": comparisons})
            selections.append(slot.get("frames", {}))
        intervals = activity_intervals(output_slots, selections, runs, files, audit_path.parent, width, height, gap)
        clocks[clock] = {"expected": len(targets), "measured": sum(s["valid"] for s in output_slots),
                         "slots": output_slots, "activity": intervals}
    invalid_files = [{"file": path.relative_to(audit_path.parent).as_posix(), "reason": error}
                     for path, error in files.values() if error is not None]
    return {"schemaVersion": 1, "diagnosticOnly": True, "acceptanceEligible": False,
            "status": "observed" if not invalid_files and all(
                c["expected"] == c["measured"] and all(not interval["issues"] for interval in c["activity"])
                for c in clocks.values()) else "incomplete",
            "auditSha256": hashlib.sha256(raw).hexdigest(), "viewport": {"width": width, "height": height},
            "fileVerification": {"scope": "all manifest PNG headers and SHA256; selected PNGs fully decoded", "frames": len(files),
                                 "invalid": len(invalid_files), "issues": invalid_files},
            "clocks": clocks}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        result = score_audit(args.audit)
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, allow_nan=False)
            handle.write("\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"hero-film-score: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
