"""Supplement an existing six-visit experiment with timestamped compositor evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ui_clone.fast.repeat_evidence import _finite, _trace_action, _validate_input, measure_frames
from ui_clone.fast.repeat_frames import KEYS
from ui_clone.fast.repeat_stream import select_frame

Record = dict[str, Any]


def _read_recording(visit: Record, root: Path) -> tuple[Record, list[Record]]:
    before, after = visit["beforeClock"], visit["afterClock"]
    for clock in (before, after):
        if not all(_finite(clock[k]) for k in ("origin", "wall", "before", "after")):
            raise ValueError("Invalid clock calibration")
        # Epoch timestamps and performance.now must agree at both ends of the visit.
        now = clock["wall"] - clock["origin"]
        if not (
            clock["before"] - 2 <= now <= clock["after"] + 2
            and 0 <= clock["after"] - clock["before"] <= 2
        ):
            raise ValueError("Performance and epoch clocks disagree")
    if before["origin"] != after["origin"] or before["after"] >= after["before"]:
        raise ValueError("Document clock changed during capture")
    raw = (root / "frames.jsonl").read_bytes()
    receipt = (root / "receipt.json").read_bytes()
    data = json.loads(receipt)
    rows = [json.loads(line) for line in raw.splitlines()]
    if (
        data.get("status") != "captured"
        or data.get("stopReason") != "stop-file"
        or not rows
        or any(
            data.get(k) != len(rows)
            for k in ("receivedFrames", "retainedFrames", "acknowledgedFrames")
        )
    ):
        raise ValueError("Incomplete screencast receipt")
    return dict(
        count=len(rows),
        manifestSha256=hashlib.sha256(raw).hexdigest(),
        receiptSha256=hashlib.sha256(receipt).hexdigest(),
        timeOrigin=before["origin"],
    ), rows


def _noise(run: Record, all_runs: Record, key: str) -> list[str]:
    """Compare the input-only range with the same side under recording load."""
    base = [v for k, v in all_runs.items() if k.startswith(key[0])]
    if len(base) != 3 or any(not v.get("motionObserved") for v in [*base, run]):
        return ["Missing input-only or recording motion"]
    issues = []
    if any(v.get("gapsOver100Ms") for v in [*base, run]):
        issues.append("Frame gaps prevent recorder-load calibration")
    if run["stateSequence"] not in [v["stateSequence"] for v in base]:
        issues.append("State sequence outside input-only observations")
    if run["firstChangeBracketMs"][0] > max(v["firstChangeBracketMs"][1] for v in base) or run[
        "firstChangeBracketMs"
    ][1] < min(v["firstChangeBracketMs"][0] for v in base):
        issues.append("Onset outside input-only observations")
    if (
        not min(v["lastObservedChangeMs"] for v in base)
        <= run["lastObservedChangeMs"]
        <= max(v["lastObservedChangeMs"] for v in base)
    ):
        issues.append("Last change outside input-only observations")
    return issues


def _choose(
    visit: Record, rows: list[Record], key: str, action: Record, kind: str, target: Any
) -> Record:
    row = visit["actions"][action["id"]]
    issues = [*visit["issues"], *row["inputIssues"]]
    if issues:
        return dict(eligible=False, issues=issues)
    frame = select_frame(
        rows,
        epoch_ms=visit["beforeClock"]["origin"] + row["events"][0]["at"],
        duration_ms=action["durationMs"],
        samples=row["samples"],
        target_ms=target if kind == "time" else None,
        phase=target if kind == "phase" else None,
    )
    if "index" in frame:
        record = rows[frame["index"] - 1]
        expected = f"frames/f-{frame['index']:06}.png"
        if record.get("file") == expected:
            frame.update(file=f"{key}/stream/{expected}", sha256=record.get("sha256"))
        else:
            frame["issues"].append("Unexpected stream frame path")
    frame["selectionIssues"] = list(frame["issues"])
    frame["issues"].extend(row["loadIssues"])
    frame["eligible"] = not frame["issues"]
    return frame


def attach_stream(capture: Record, result: Record, out: Path) -> None:
    raw = (out / "stream.json").read_bytes()
    extra = json.loads(raw)
    if any(
        extra.get(k) != capture[k]
        for k in ("options", "reference", "candidate", "browserVersion", "playwrightVersion")
    ):
        raise ValueError("Stream experiment differs from the input-only protocol")
    options = capture["options"]
    plan = options["plan"]
    result["streamSha256"] = hashlib.sha256(raw).hexdigest()
    manifests: Record = {}
    rows: Record = {}
    runs: Record = {}
    for key in KEYS:
        visit = (
            extra["runs"].get(key, {}).get("stream", dict(issues=["Missing recording"], actions={}))
        )
        runs[key] = {"trace": visit}
        if visit.get("url") != capture["reference" if key.startswith("r") else "candidate"]:
            visit["issues"].append("Recording URL differs from plan")
        try:
            manifests[key], rows[key] = _read_recording(visit, out / key / "stream")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            visit["issues"].append(f"Unverified stream: {exc}")
            rows[key] = []
        last = visit.get("beforeClock", {}).get("after", 0)
        prior_invalid = False
        for action in plan["actions"]:
            row = visit["actions"].setdefault(action["id"], {})
            errors = _validate_input(row, action, bool(plan.get("stateSelector")))
            if not errors:
                at = row["events"][0]["at"]
                if not last < at < visit.get("afterClock", {}).get("before", 0):
                    errors.append("Event outside calibrated recording interval")
                if action["type"] == "release":
                    row["heldMs"] = at - last
                last = at
            if prior_invalid:
                errors.append("Unverified earlier input")
            row["inputIssues"] = errors
            prior_invalid = bool(errors)
    result["streams"] = manifests
    baseline = list(result["actions"])
    for action, native in zip(plan["actions"], baseline, strict=True):
        recorded = _trace_action(action, runs)
        recorded["id"] = "Stream · " + action["id"]
        for key in KEYS:
            load = _noise(recorded["runs"].get(key, {}), native["runs"], key)
            runs[key]["trace"]["actions"][action["id"]]["loadIssues"] = load
            recorded["issues"].extend(f"{key}: {issue}" for issue in load)
        if recorded["issues"]:
            recorded["status"] = "incomplete"
            result["issues"].append(recorded["id"] + " has unresolved timing or recording load")
        result["actions"].append(recorded)
        for kind, field in (("time", "timesMs"), ("phase", "phases")):
            for target in action[field]:
                frames = {
                    k: _choose(runs[k]["trace"], rows[k], k, action, kind, target) for k in KEYS
                }
                slot = measure_frames(out, options, frames, kind, action, target)
                slot.update(id="Stream · " + slot["id"], stream=True)
                if slot["measurement"]["status"] != "measured":
                    result["issues"].append(slot["id"] + " has unresolved observations")
                result["slots"].append(slot)
    if result["issues"]:
        result["status"] = "incomplete"
