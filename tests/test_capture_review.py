"""Reference and optional hover diagnostics are independent of acceptance."""

import json
from pathlib import Path

import pytest

from ui_clone.fast.repair_plan import build_repair_plan


@pytest.mark.parametrize("bound", [True, False])
def test_risky_capture_and_hover_are_not_repair_successes(tmp_path: Path, bound: bool) -> None:
    folder = tmp_path / "site"
    folder.mkdir()
    source, clone = "https://source.test/", "http://127.0.0.1:8000/"
    raw = {
        "refUrl": source if bound else "https://stale.test/",
        "implUrl": clone,
        "pass": False,
        "health": {"pass": True, "checks": []},
        "gpu": [],
        "widths": {
            "390": {
                "width": 390,
                "pass": False,
                "heightPass": False,
                "slices": [],
                "referenceQuality": {
                    "status": "at-risk",
                    "findings": [{"code": "reference-height-collapse"}],
                },
                "checks": [
                    {
                        "name": "transition-fires",
                        "status": "not-measured",
                        "pass": True,
                        "entries": [
                            {
                                "outcome": "skip",
                                "selector": "#shop",
                                "responseDiagnostic": {
                                    "classification": "clone-only-observed-response"
                                },
                            }
                        ],
                    }
                ],
            }
        },
    }
    (folder / "fast-qa.json").write_text(json.dumps(raw))
    plan = build_repair_plan(source, clone, "site", "repair", ref_root=tmp_path)
    if bound:
        assert [(r["width"], r["review"]) for r in plan["captureReview"]] == [
            ("390", "reference"),
            ("390", "hover"),
        ]
    else:
        assert "captureReview" not in plan
    assert plan["completion"]["tier"] == "INCOMPLETE"
