"""Bounded real-input scroll contracts; script attestations do not replace pixels.

A caller-authored script attests native input and read-only state observations.
The independent comparator supplies the pixel verdict. Both must validate.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def digest(path: Path, algorithm: str = "sha256") -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"expected object: {path}")
    return value


def number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, float | int) or not math.isfinite(value):
        raise ValueError("non-finite or missing numeric evidence")
    return float(value)


def declarations(spec: Path) -> list[dict[str, Any]]:
    if not spec.exists():
        return []
    rows = read(spec).get("transitions")
    if not isinstance(rows, list):
        raise ValueError("transition-spec transitions must be an array")
    return [row for row in rows if isinstance(row, dict) and row.get("trigger") == "scroll-input"]


def resolve(spec: Path, target: str, width: int, height: int) -> dict[str, Any]:
    rows = [row for row in declarations(spec) if row.get("id") == target]
    if len(rows) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", target):
        raise ValueError("scroll-input requires one uniquely named declaration")
    row = rows[0]
    if row.get("observed") is not True or row.get("affectedArea") != "viewport":
        raise ValueError("scroll-input requires observed input and full viewport coverage")
    duration, timeout = number(row.get("durationSeconds")), number(row.get("timeoutSeconds"))
    if not 0 < timeout <= duration <= 120 or min(width, height) <= 0:
        raise ValueError(
            "scroll-input requires 0 < timeout <= duration <= 120 seconds and a viewport"
        )
    dependencies = row.get("dependencies")
    if not isinstance(dependencies, list):
        raise ValueError("declare script dependencies explicitly (empty for self-contained script)")
    files = []
    for name in [row.get("actionScript"), *dependencies]:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("invalid action/dependency path")
        path = (spec.parent / name).resolve(strict=True)
        files.append({"path": str(path), "sha256": digest(path)})
    inputs = row.get("inputs")
    if not isinstance(inputs, list) or not inputs or len(inputs) > 1000:
        raise ValueError("declare a bounded nonempty input sequence")
    for event in inputs:
        if not isinstance(event, dict):
            raise ValueError("malformed input")
        if event.get("type") == "wheel" and set(event) == {"type", "deltaY"}:
            if number(event["deltaY"]) == 0:
                raise ValueError("wheel input must move")
        elif event.get("type") == "move" and set(event) == {"type", "x", "y"}:
            if not 0 <= number(event["x"]) < width or not 0 <= number(event["y"]) < height:
                raise ValueError("pointer outside viewport")
        else:
            raise ValueError("unsupported input contract")
    if "responseStateKeys" in row:
        keys = row["responseStateKeys"]
        if (
            not isinstance(keys, list)
            or not keys
            or any(not isinstance(key, str) or not key.strip() for key in keys)
            or len(set(keys)) != len(keys)
        ):
            raise ValueError("responseStateKeys must name distinct checkpoint fields")
    checkpoints = row.get("requiredCheckpoints")
    if not isinstance(checkpoints, list) or not checkpoints:
        raise ValueError("required checkpoints missing")
    seen: set[str] = set()
    previous = 0
    directions = set()
    for checkpoint in checkpoints:
        if not isinstance(checkpoint, dict):
            raise ValueError("malformed checkpoint")
        name, direction, index = (checkpoint.get(key) for key in ("id", "direction", "afterInput"))
        if (
            not isinstance(name, str)
            or not name
            or name in seen
            or direction not in ("forward", "reverse")
        ):
            raise ValueError("checkpoint identity/direction invalid")
        if type(index) is not int or not previous < index <= len(inputs):
            raise ValueError("checkpoint input order invalid")
        event = inputs[index - 1]
        if event.get("type") != "wheel" or (event["deltaY"] > 0) != (direction == "forward"):
            raise ValueError("checkpoint direction disagrees with wheel input")
        seen.add(name)
        directions.add(direction)
        previous = index
    if directions != {"forward", "reverse"}:
        raise ValueError("forward and reverse checkpoints are required")
    plan = {
        "schemaVersion": 1,
        "spec": str(spec.resolve()),
        "id": target,
        "contract": row,
        "files": files,
        "viewport": {"width": width, "height": height},
    }
    plan["contractHash"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def verify_plan(plan: dict[str, Any]) -> None:
    current = resolve(Path(plan["spec"]), plan["id"], **plan["viewport"])
    if current != plan:
        raise ValueError("scroll-input contract, action, or dependency changed")


def validate_action(
    plan: dict[str, Any], raw: dict[str, Any], session: str, started: float, ended: float
) -> None:
    if raw.get("session") != session:
        raise ValueError("action session mismatch")
    expected = plan["contract"]["inputs"]
    events = raw.get("inputs")
    if not isinstance(events, list) or len(events) != len(expected):
        raise ValueError("input count mismatch")
    previous = started
    for wanted, event in zip(expected, events, strict=True):
        if not isinstance(event, dict) or any(
            event.get(key) != value for key, value in wanted.items()
        ):
            raise ValueError("input order/value mismatch")
        begin, finish = (
            number(event.get("startedMonotonicSeconds")),
            number(event.get("finishedMonotonicSeconds")),
        )
        if not previous <= begin <= finish <= ended or event.get("exitCode") != 0:
            raise ValueError("input timing/exit evidence invalid")
        previous = finish
    checkpoints = raw.get("checkpoints")
    if not isinstance(checkpoints, list):
        raise ValueError("checkpoint observations missing")
    previous = started
    for wanted in plan["contract"]["requiredCheckpoints"]:
        matches = [c for c in checkpoints if isinstance(c, dict) and c.get("id") == wanted["id"]]
        if len(matches) != 1:
            raise ValueError("required checkpoint missing or duplicated")
        check = matches[0]
        index = wanted["afterInput"]
        stamp = number(check.get("observedMonotonicSeconds"))
        latest = number(events[index]["startedMonotonicSeconds"]) if index < len(events) else ended
        if (
            any(check.get(key) != value for key, value in wanted.items())
            or check.get("matched") is not True
            or check.get("hidden") is not False
            or not isinstance(check.get("viewport"), dict)
            or any(check["viewport"].get(key) != value for key, value in plan["viewport"].items())
            or not isinstance(check.get("state"), dict)
            or not check["state"]
            or not max(previous, number(events[index - 1]["finishedMonotonicSeconds"]))
            <= stamp
            <= latest
        ):
            raise ValueError("checkpoint state/visibility/viewport/timing invalid")
        previous = stamp


def execute_action(
    plan: dict[str, Any], session: str, directory: Path,
    *, receipt: dict[str, Any], max_state_bytes: int | None = None,
) -> dict[str, Any]:
    """Execute the hashed input sequence without claiming recording/pixel evidence.

    Recording callers retain their own epoch/onset binding and window padding.
    Canonical DOM samplers may use this same action while retaining separate evidence.
    """
    directory.mkdir(parents=True, exist_ok=True)
    verify_plan(plan)
    raw_path = directory / "scroll-input-state.json"
    raw_path.unlink(missing_ok=True)
    started = time.monotonic()
    receipt["startedMonotonicSeconds"] = started
    with (directory / "scroll-input.log").open("wb") as log:
        process = subprocess.Popen(
            ["bash", plan["files"][0]["path"], session, str(raw_path)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            if max_state_bytes is None:
                code = process.wait(timeout=plan["contract"]["timeoutSeconds"])
            else:
                deadline = started + plan["contract"]["timeoutSeconds"]
                while True:
                    for output in (raw_path, directory / "scroll-input.log"):
                        if output.exists() and output.stat().st_size > max_state_bytes:
                            raise ValueError("scroll-input action output exceeds declared byte budget")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(process.args, plan["contract"]["timeoutSeconds"])
                    try:
                        code = process.wait(timeout=min(remaining, 0.25))
                        break
                    except subprocess.TimeoutExpired:
                        continue
        except (subprocess.TimeoutExpired, ValueError) as error:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                # The group exited after the budget check.
                pass
            except PermissionError:
                # macOS can report EPERM for an exiting group. Preserve the
                # original failure only if the child has actually exited.
                if process.poll() is None:
                    raise
            process.wait(timeout=5)
            if isinstance(error, subprocess.TimeoutExpired):
                raise ValueError("scroll-input action exceeded deadline") from None
            raise
    ended = time.monotonic()
    receipt.update(exitCode=code, finishedMonotonicSeconds=ended)
    if code != 0:
        raise ValueError("scroll-input action failed")
    verify_plan(plan)
    if max_state_bytes is not None and any(
        path.exists() and path.stat().st_size > max_state_bytes
        for path in (raw_path, directory / "scroll-input.log")
    ):
        raise ValueError("scroll-input action output exceeds declared byte budget")
    raw = read(raw_path)
    validate_action(plan, raw, session, started, ended)
    receipt.update(status="pass", stateSha256=digest(raw_path))
    return raw


def execute(plan_path: Path, session: str, side: str, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    plan = read(plan_path)
    raw_path = directory / "scroll-input-state.json"
    raw_path.unlink(missing_ok=True)
    receipt: dict[str, Any] = {
        "status": "incomplete",
        "side": side,
        "session": session,
        "contractHash": plan.get("contractHash"),
    }
    try:
        verify_plan(plan)
        if side not in ("ref", "impl", "refcal"):
            raise ValueError("invalid recording side")
        epoch, onset = (
            read(directory / name)
            for name in ("record-epoch.receipt.json", "action-onset.receipt.json")
        )
        if any(
            item.get("parseStatus") != "valid" or item.get("cliExitCode") != 0
            for item in (epoch, onset)
        ):
            raise ValueError("recording epoch/action onset unavailable")
        if number(onset.get("value")) <= 0:
            raise ValueError("invalid action onset")
        receipt.update(recordEpoch=epoch, actionOnset=onset)
        execute_action(plan, session, directory, receipt=receipt)
        started = receipt["startedMonotonicSeconds"]
        # Equal action-aligned windows; no tail may silently disappear in min(frameCount).
        remaining = plan["contract"]["durationSeconds"] - (time.monotonic() - started)
        if remaining < 0:
            raise ValueError("action exceeded declared recording window")
        time.sleep(remaining)
        receipt["recordingWindowEndedMonotonicSeconds"] = time.monotonic()
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        receipt.update(status="incomplete", error=str(error))
    (directory / "scroll-input-action.json").write_text(json.dumps(receipt, indent=2) + "\n")
    if receipt["status"] != "pass":
        raise ValueError(receipt["error"])


def response_mismatches(
    contract: dict[str, Any], observations: dict[str, dict[str, Any]]
) -> list[str]:
    """Check declared discrete wheel responses independently of pixels and scrollY."""
    if "responseStateKeys" not in contract:
        return []
    states: dict[str, list[str]] = {}
    ids = [row["id"] for row in contract["requiredCheckpoints"]]
    for side in ("ref", "impl", "refcal"):
        rows = observations[side]["checkpoints"]
        states[side] = []
        for name in ids:
            matches = [r for r in rows if isinstance(r, dict) and r.get("id") == name]
            if len(matches) != 1 or not isinstance(matches[0].get("state"), dict):
                raise ValueError(f"{side} response checkpoint unavailable: {name}")
            state = matches[0]["state"]
            values = []
            for key in contract["responseStateKeys"]:
                value = state.get(key)
                if not isinstance(value, str | int | bool) or (
                    isinstance(value, str) and not value.strip()
                ):
                    raise ValueError(f"{side} missing discrete response: {name}.{key}")
                values.append(value)
            # JSON keeps true and 1 distinct, unlike Python scalar equality.
            states[side].append(json.dumps(values))
    if states["ref"] != states["refcal"]:
        raise ValueError("unstable reference wheel response")
    if len(set(states["ref"])) < 2:
        raise ValueError("reference checkpoints show no discrete wheel response")
    return [
        name
        for name, ref, impl in zip(ids, states["ref"], states["impl"], strict=True)
        if ref != impl
    ]


def validate_measurement(
    plan: dict[str, Any], directory: Path, *, comparator_exit: int | None = None
) -> str:
    verify_plan(plan)
    measured = read(directory / "scroll-input-comparison.json")
    if (
        measured.get("contractHash") != plan["contractHash"]
        or measured.get("area") != "viewport"
        or measured.get("masked") is not False
        or measured.get("selfCalibrationActive") is not True
        or number(measured.get("comparedFrames")) <= 0
        or number(measured.get("fps")) <= 0
    ):
        raise ValueError("independent full-viewport comparison missing or malformed")
    geometry = read(directory / "recording-geometry.json")
    recordings = geometry.get("recordings")
    expected_paths = {
        str((directory / f"{side}-video/raw.mp4").resolve()) for side in ("ref", "impl", "refcal")
    }
    if (
        geometry.get("status") != "compatible"
        or not isinstance(recordings, list)
        or len(recordings) != 3
        or not all(isinstance(row, dict) and isinstance(row.get("path"), str) for row in recordings)
        or {str(Path(row["path"]).resolve()) for row in recordings} != expected_paths
        or any(
            any(row.get(key) != value for key, value in plan["viewport"].items())
            for row in recordings
        )
    ):
        raise ValueError("recorded geometry does not cover the declared full viewport")
    sessions = []
    observations = {}
    for side in ("ref", "impl", "refcal"):
        folder = directory / f"{side}-video"
        action = read(folder / "scroll-input-action.json")
        raw = read(folder / "scroll-input-state.json")
        observations[side] = raw
        if (
            action.get("status") != "pass"
            or action.get("side") != side
            or action.get("contractHash") != plan["contractHash"]
            or action.get("exitCode") != 0
            or action.get("stateSha256") != digest(folder / "scroll-input-state.json")
            or action.get("recordEpoch") != read(folder / "record-epoch.receipt.json")
            or action.get("actionOnset") != read(folder / "action-onset.receipt.json")
        ):
            raise ValueError(f"{side} action/recording binding invalid")
        sessions.append(action["session"])
        validate_action(
            plan,
            raw,
            action["session"],
            number(action["startedMonotonicSeconds"]),
            number(action["finishedMonotonicSeconds"]),
        )
        metadata = read(folder / "source-metadata.json")
        if (
            metadata.get("rawWebmSha256") != digest(folder / "raw.mp4")
            or metadata.get("cfr") is not True
            or metadata.get("nativeCaptureCadenceMatches") is not True
            or metadata.get("extractedFps") != measured["fps"]
        ):
            raise ValueError("recording cadence/content metadata invalid")
        working = read(folder / "working-video.json")
        for name, key in (("raw.mp4", "rawMd5"), ("working.mkv", "workingMd5")):
            if digest(folder / name, "md5") != working.get(key):
                raise ValueError("recording content changed")
        if number(working.get("trimStartSeconds")) != number(action["actionOnset"]["value"]):
            raise ValueError("recording trim/action epoch mismatch")
        if (
            number(working.get("workingDurationSeconds"))
            < plan["contract"]["durationSeconds"] - 0.25
        ):
            raise ValueError("recording window truncated")
        if (
            number(measured["comparedFrames"]) / measured["fps"]
            < plan["contract"]["durationSeconds"] - 0.25
        ):
            raise ValueError("comparison omitted part of the action window")
    if len(set(sessions)) != 3:
        raise ValueError("independent recording sessions are required")
    frames = number(measured["comparedFrames"])
    if type(measured["comparedFrames"]) is not int:
        raise ValueError("comparison frame count invalid")
    self_scores = [
        float(value)
        for value in (directory / "diff-frames/self-calibration-ssim.txt").read_text().splitlines()
    ]
    if len(self_scores) != frames or any(
        not math.isfinite(value) or not -1 <= value <= 1 for value in self_scores
    ):
        raise ValueError("independent reference calibration series incomplete")
    threshold = number(measured.get("threshold"))
    if not 0 < threshold <= 1:
        raise ValueError("comparison threshold invalid")
    if sum(value < threshold for value in self_scores) > len(self_scores) / 2:
        raise ValueError("reference calibration is noise-bound")
    pixel_scores = [
        float(value)
        for value in (directory / "diff-frames/scroll-input-ssim.txt").read_text().splitlines()
    ]
    if len(pixel_scores) != frames or any(
        not math.isfinite(value) or not -1 <= value <= 1 for value in pixel_scores
    ):
        raise ValueError("pixel comparison series incomplete")
    passing = sum(value >= threshold for value in pixel_scores)
    if (
        number(measured.get("passFrames")) != passing
        or number(measured.get("failFrames")) < frames - passing
    ):
        raise ValueError("pixel summary disagrees with measured per-frame series")
    verdict = measured.get("verdict")
    if verdict == "PASS" and (
        number(measured.get("passFrames")) != frames or number(measured.get("failFrames")) != 0
    ):
        raise ValueError("PASS lacks complete passing pixel rows")
    text = (directory / "result.txt").read_text()
    threshold_match = re.search(r"^Threshold: (.+)$", text, re.MULTILINE)
    if threshold_match is None or float(threshold_match.group(1)) != threshold:
        raise ValueError("comparator threshold binding invalid")
    if f"Verdict: {verdict}\n" not in text or verdict not in (
        "PASS",
        "FAIL",
        "UNMEASURABLE",
        "NOISE-BOUND",
    ):
        raise ValueError("pixel verdict binding invalid")
    status = "pass" if verdict == "PASS" else "fail" if verdict == "FAIL" else "incomplete"
    if (
        comparator_exit is not None
        and comparator_exit != {"pass": 0, "fail": 1, "incomplete": 2}[status]
    ):
        raise ValueError("comparator exit/verdict mismatch")
    if status == "pass" and response_mismatches(plan["contract"], observations):
        return "fail"
    return status


def evidence_files(directory: Path) -> list[Path]:
    files = [
        directory / name
        for name in (
            "result.txt",
            "scroll-input-comparison.json",
            "scroll-input-plan.json",
            "diff-frames/self-calibration-ssim.txt",
            "diff-frames/scroll-input-ssim.txt",
            "recording-geometry.json",
        )
    ]
    for side in ("ref", "impl", "refcal"):
        files.extend(
            directory / f"{side}-video" / name
            for name in (
                "scroll-input-action.json",
                "scroll-input-state.json",
                "record-epoch.receipt.json",
                "action-onset.receipt.json",
                "working-video.json",
                "source-metadata.json",
            )
        )
    return files


def finalize(plan_path: Path, directory: Path, code: int) -> dict[str, Any]:
    plan = read(plan_path)
    result: dict[str, Any] = {
        "schemaVersion": 1,
        "id": plan["id"],
        "contractHash": plan["contractHash"],
        "status": "incomplete",
        "comparatorExitCode": code,
    }
    try:
        status = validate_measurement(plan, directory, comparator_exit=code)
        if status == "fail" and code == 0:
            result["error"] = "implementation wheel response differs at a declared checkpoint"
        files = evidence_files(directory)
        result.update(
            status=status, evidence={str(p.relative_to(directory)): digest(p) for p in files}
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        result["error"] = str(error)
    (directory / "scroll-input-result.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def coverage(spec: Path, root: Path) -> tuple[str, list[str]]:
    problems = []
    status = "pass"
    rows = declarations(spec)
    ids = [row.get("id") for row in rows]
    if len(ids) != len(set(str(value) for value in ids)):
        return "incomplete", ["duplicate scroll-input ids"]
    for row in rows:
        target = row.get("id")
        if not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", target):
            return "incomplete", ["invalid scroll-input declaration id"]
        directory = root / "scroll-input" / target
        try:
            plan_path = directory / "scroll-input-plan.json"
            plan = read(plan_path)
            if plan.get("id") != target or Path(plan["spec"]).resolve() != spec.resolve():
                raise ValueError("scroll-input spec binding mismatch")
            receipt = read(directory / "scroll-input-result.json")
            code = receipt.get("comparatorExitCode")
            if type(code) is not int:
                raise ValueError("missing pixel comparator exit code")
            observed = validate_measurement(plan, directory, comparator_exit=code)
            if (
                receipt.get("status") != observed
                or receipt.get("contractHash") != plan["contractHash"]
            ):
                raise ValueError("scroll-input verdict receipt mismatch")
            evidence = receipt.get("evidence")
            expected_files = {str(p.relative_to(directory)) for p in evidence_files(directory)}
            if not isinstance(evidence, dict) or set(evidence) != expected_files:
                raise ValueError("scroll-input evidence binding missing")
            for name, expected in evidence.items():
                if digest(directory / name) != expected:
                    raise ValueError("scroll-input measurement evidence changed")
            if observed != "pass":
                problems.append(f"{target}: {observed}")
                status = (
                    "fail" if observed == "fail" else status if status == "fail" else "incomplete"
                )
        except (OSError, ValueError, KeyError, TypeError) as error:
            problems.append(f"{target}: {error}")
            if status != "fail":
                status = "incomplete"
    return status, problems


def main(args: list[str]) -> int:
    try:
        if args[0] == "list":
            for row in declarations(Path(args[1])):
                print(row.get("id", ""))
        elif args[0] == "resolve":
            plan = resolve(Path(args[1]), args[2], int(args[4]), int(args[5]))
            Path(args[3]).write_text(json.dumps(plan, indent=2) + "\n")
        elif args[0] == "run":
            execute(Path(args[1]), args[2], args[3], Path(args[4]))
        elif args[0] == "finalize":
            result = finalize(Path(args[1]), Path(args[2]), int(args[3]))
            return {"pass": 0, "fail": 1, "incomplete": 2}[result["status"]]
        else:
            raise ValueError("unknown scroll-input command")
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(f"UNMEASURABLE: scroll-input: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
