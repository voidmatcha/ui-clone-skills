"""Try a bounded delay change in an explicitly opted-in local JSON file."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

Record = dict[str, Any]


def read_parameters(path: Path) -> bytes:
    if (
        path.is_symlink()
        or path.suffix != ".json"
        or not path.is_file()
        or path.stat().st_size > 4096
    ):
        raise ValueError("Expected a local timing JSON file")
    raw = path.read_bytes()
    params = json.loads(raw)
    if (
        not isinstance(params, dict)
        or set(params) != {"schema", "delayMs"}
        or params["schema"] != "ui-clone/reveal-delay-v1"
        or type(params["delayMs"]) is not int
        or not 0 <= params["delayMs"] <= 4800
    ):
        raise ValueError("Expected ui-clone/reveal-delay-v1 with integer delayMs in 0..4800")
    return raw


def _replace(path: Path, expected: bytes, replacement: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(replacement)
    try:
        if read_parameters(path) != expected:
            raise ValueError("Timing file changed during repair. Preserve the concurrent edit.")
        temp.chmod(path.stat().st_mode & 0o777)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _stable(clock: Record) -> bool:
    return bool(
        clock.get("requested")
        and clock["requested"] == clock.get("measured") == clock.get("referenceExact")
        and clock.get("active", {}).get("measured")
        and not clock.get("issues")
    )


def _verified(report: Record) -> bool:
    c = report.get("clock", {})
    return bool(
        _stable(c)
        and c["requested"] == c.get("exact")
        and c.get("status") == "observed"
        and c.get("timing", {}).get("deltaMs") == 0
        and report.get("wheel", {}).get("status") == "observed"
    )


def trial(
    path: Path, raw: bytes, baseline: Record, out: Path, measure: Callable[[Record, Path], Record]
) -> Record:
    clock = baseline.get("clock", {})
    delta = clock.get("timing", {}).get("deltaMs")
    old = json.loads(raw)["delayMs"]
    if (
        not _stable(clock)
        or not delta
        or abs(delta) > 100
        or not 0 <= old - delta <= 4800
        or baseline.get("wheel", {}).get("status") not in ("observed", "different")
    ):
        return {
            "status": "skipped",
            "reason": "No stable, bounded onset correction with wheel coverage",
        }
    new = old - delta
    result: Record = {"status": "reverted", "oldDelayMs": old, "trialDelayMs": new}
    replacement = (
        json.dumps({"schema": "ui-clone/reveal-delay-v1", "delayMs": new}) + "\n"
    ).encode()
    (out / "original-delay.json").write_bytes(raw)
    spec = {k: baseline[k] for k in ("reference", "candidate", "options", "inputs")}
    options = spec["options"]
    distance = options["endPx"] - options["startPx"]
    pause = options["durationMs"] + 400
    holdout = {
        **spec,
        "options": {**options, "stepMs": 13 if options["stepMs"] != 13 else 17},
        "inputs": [
            {"ms": i * pause, "deltaY": y} for i, y in enumerate([distance, -distance, distance])
        ],
    }
    _replace(path, raw, replacement)
    try:
        for label, request in (("trial", spec), ("holdout", holdout)):
            check = measure(request, out / label)
            result[label] = label + "/motion.json"
            if not _verified(check):
                result["reason"] = (
                    f"{label} did not establish repeatable input-clock frames and wheel response"
                )
                return result
        if read_parameters(path) != replacement:
            raise ValueError("Concurrent timing edit during validation")
        result["status"] = "retained"
        return result
    finally:
        if result["status"] != "retained":
            _replace(path, replacement, raw)
