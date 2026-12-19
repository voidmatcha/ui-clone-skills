"""Release traffic comparisons preserve missing data and reject invalid periods."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify/compare-referrals.py"


def module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("compare_referrals", SCRIPT)
    assert spec is not None and spec.loader is not None
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def snapshot(candidate: bool = False) -> dict[str, Any]:
    first, last, retrieved = (
        ("2026-12-21", "2027-01-03", "2027-01-04")
        if candidate
        else ("2026-12-05", "2026-12-18", "2026-12-19")
    )
    return {
        "repository": "voidmatcha/ui-clone-skills",
        "version": "0.9.0" if candidate else "0.8.16",
        "revision": "candidate-sha" if candidate else "baseline-sha",
        "published_at": "2026-12-20T12:00:00Z" if candidate else "2026-09-26T12:00:00Z",
        "retrieved_at": retrieved + "T10:19:31Z",
        "period": {
            "first": first + "T00:00:00Z",
            "last": last + "T00:00:00Z",
            "days": 14,
            "count": 203,
            "uniques": 132,
        },
        "referrers": {
            "retrieved_at": retrieved + "T10:19:32Z",
            "window_first": first + "T00:00:00Z",
            "window_last": last + "T00:00:00Z",
            "reported_sources": 6,
            "selected": [
                {"referrer": "Google", "count": 90 if candidate else 75, "uniques": 56},
                {"referrer": "chatgpt.com", "count": 29, "uniques": 25},
            ],
        },
    }


def test_before_only_retains_incomplete() -> None:
    result = module().compare(snapshot(), None)
    assert result["status"] == "INCOMPLETE"
    assert "referrers" not in result


def test_paired_periods_and_missing_top_referrer() -> None:
    after = snapshot(True)
    after["referrers"]["selected"].pop()
    result = module().compare(snapshot(), after)
    assert result["status"] == "COMPLETE"
    rows = {r["referrer"]: r for r in result["referrers"]}
    assert rows["google"]["count_delta"] == 15
    assert rows["chatgpt.com"]["candidate"] is None
    assert rows["chatgpt.com"]["count_delta"] is None


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("period", "days", 13),
        ("period", "days", True),
        ("period", "last", "2027-01-04T00:00:00Z"),
        ("period", "count", -1),
        ("referrers", "window_last", "2027-01-02T00:00:00Z"),
        ("referrers", "retrieved_at", "2027-01-04T11:00:00Z"),
        ("root", "retrieved_at", "2027-01-03T10:00:00Z"),
        ("root", "retrieved_at", "2027-01-05T10:00:00Z"),
        ("root", "published_at", "2026-12-21T00:00:00Z"),
        ("root", "published_at", "2026-12-20T12:00:00"),
        ("root", "repository", "another/repo"),
        ("root", "version", "0.8.16"),
        ("root", "revision", "baseline-sha"),
    ],
)
def test_invalid_evidence_fails_closed(section: str, key: str, value: object) -> None:
    after = snapshot(True)
    target = after if section == "root" else after[section]
    target[key] = value
    with pytest.raises(ValueError):
        module().compare(snapshot(), after)


def test_baseline_overlaps_publication_rejected() -> None:
    after = snapshot(True)
    after["published_at"] = "2026-12-18T12:00:00Z"
    with pytest.raises(ValueError, match="before candidate"):
        module().compare(snapshot(), after)


def test_duplicate_sources_and_invalid_shapes_rejected() -> None:
    after = snapshot(True)
    after["referrers"]["selected"].append(deepcopy(after["referrers"]["selected"][0]))
    with pytest.raises(ValueError):
        module().compare(snapshot(), after)
    after["referrers"] = None
    with pytest.raises(ValueError):
        module().compare(snapshot(), after)


def test_cli_records_hash_and_incomplete_exit(tmp_path: Path) -> None:
    path = tmp_path / "before.json"
    path.write_text(json.dumps(snapshot()))
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--baseline", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    result = json.loads(run.stdout)
    assert run.returncode == 2
    assert result["status"] == "INCOMPLETE"
    assert len(result["evidenceSHA256"][str(path)]) == 64
    path.write_text("[]")
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--baseline", str(path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert run.returncode == 2
    assert json.loads(run.stdout)["status"] == "INCOMPLETE"
