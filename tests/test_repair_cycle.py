"""A diagnostic proposal must preserve the predeclared observation matrix."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import __main__
from ui_clone.fast.repair_cycle import evaluate


def put(path: Path, obj: object) -> str:
    path.write_bytes(json.dumps(obj).encode())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def receipt(build: str, score: float) -> dict[str, Any]:
    return dict(
        site="https://example.org",
        profile="desktop",
        build=build * 64,
        actions={"down": True, "return": True},
        distances={"lag": 8},
        errors=[],
        rows=[
            dict(id=name, group="motion", ref="0" * 64, ssim=score, ae=5, issues=[])
            for name in ("reference-1", "reference-2")
        ],
    )


@pytest.fixture
def frozen(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "protocol.json"
    run = receipt("a", 0.5)
    doc = {
        "site": run["site"],
        "profile": run["profile"],
        "actions": list(run["actions"]),
        "distances": list(run["distances"]),
        "frames": {r["id"]: r["group"] for r in run["rows"]},
    }
    return path, put(path, doc)


def test_cli_keeps_incumbent_across_regression_and_writes_once(
    tmp_path: Path, frozen: tuple[Path, str]
) -> None:
    protocol, digest = frozen
    paths = [tmp_path / b for b in "abcd"]
    for path, score in zip(paths, [0.5, 0.8, 0.7, 0.99], strict=True):
        run = receipt(path.name, score)
        if path.name == "d":
            run["distances"]["lag"] = 90
        put(path, run)
    output = tmp_path / "out"
    argv = [
        "repair-cycle",
        str(protocol),
        *map(str, paths),
        "--protocol-sha256",
        digest,
        "--out",
        str(output),
    ]
    assert __main__.main(argv) == 0
    original = output.read_bytes()
    report = json.loads(original)
    assert [r["decision"] for r in report["attempts"]] == ["IMPROVED", "REGRESSION", "REGRESSION"]
    assert report["retained"] == "b" * 64 and report["selected"] == "candidate-1"
    assert report["protocolSha256"] == digest
    assert not report["acceptanceEligible"] and not report["wholeCloneCertified"]
    assert [r["sha256"] for r in report["inputs"]] == [
        hashlib.sha256(path.read_bytes()).hexdigest() for path in paths
    ]
    assert __main__.main(argv) == 2 and output.read_bytes() == original


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "duplicate",
        "motion",
        "issues",
        "distances",
        "actions",
        "profile",
        "group",
        "unknown-row",
    ],
)
def test_bilateral_gaps_or_unhandled_signals_cannot_pass(
    tmp_path: Path, frozen: tuple[Path, str], problem: str
) -> None:
    path, digest = frozen
    first, second = tmp_path / "base", tmp_path / "proposal"
    for output, record in [(first, receipt("a", 0.6)), (second, receipt("b", 0.9))]:
        if problem == "missing":
            record["rows"].pop()
        elif problem == "duplicate":
            record["rows"].append(record["rows"][0])
        elif problem == "group":
            record["rows"][0]["group"] = "pose"
        elif problem == "unknown-row":
            record["rows"][0]["timing"] = "unknown"
        elif problem in ("actions", "distances"):
            record[problem] = {}
        else:
            record[problem] = "missing-return"
        put(output, record)
    result = evaluate(path, first, [second], digest)
    assert result["selected"] is None and result["retained"] == "a" * 64
    assert result["attempts"][0]["decision"] == "HOLD" and result["inputs"][1]["issues"]


def test_failed_trial_does_not_erase_next_proposal(
    tmp_path: Path, frozen: tuple[Path, str]
) -> None:
    path, digest = frozen
    a, b, c = [tmp_path / s for s in "abc"]
    put(a, receipt("a", 0.5))
    b.write_text('{"site":1,"site":2}')
    put(c, receipt("c", 0.8))
    result = evaluate(path, a, [b, c], digest)
    assert result["selected"] == "candidate-2" and result["retained"] == "c" * 64
    assert [r["decision"] for r in result["attempts"]] == ["HOLD", "IMPROVED"]
    assert "duplicate JSON key" in result["inputs"][1]["issues"][0]
    with pytest.raises(ValueError, match="one to three"):
        evaluate(path, a, [b] * 4, digest)
    path.write_text(path.read_text() + " ")
    with pytest.raises(ValueError, match="SHA-256"):
        evaluate(path, a, [c], digest)
