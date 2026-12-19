"""Counterexamples for conservative scroll observation inference."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.scroll_inference import infer_scroll


def rows(ys: list[float], values: list[float]) -> list[dict[str, Any]]:
    return [{"y": y, "ms": i * 100, "elements": {".card": {"opacity": v}}}
            for i, (y, v) in enumerate(zip(ys, values, strict=True))]


def opacity(result: dict[str, Any]) -> dict[str, Any]:
    item = result["targets"][".card"]["properties"]["opacity"]
    assert isinstance(item, dict)
    return item


def test_bounds_an_observed_switch_without_inventing_exact_trigger() -> None:
    result = infer_scroll(rows([0, 30, 31, 60], [0, 0, 1, 1]))
    prop = opacity(result)
    assert prop["classification"] == "switch-candidate"
    assert prop["changes"][0]["positionBracketPx"] == [30, 31]
    assert "triggerPx" not in prop
    assert result["acceptanceEligible"] is False
    assert result["wholeCloneCertified"] is False
    assert result["diagnosticOnly"] is True


def test_sparse_transition_cannot_be_claimed_as_switch() -> None:
    prop = opacity(infer_scroll(rows([0, 900], [0, 1])))
    assert prop["classification"] == "unresolved"
    assert prop["changes"][0]["spanPx"] == 900


def test_continuous_samples_do_not_invent_easing() -> None:
    prop = opacity(infer_scroll(rows([0, 100, 200, 300, 400], [0, .1, .5, .9, 1])))
    assert prop["classification"] == "continuous-candidate"
    assert prop["continuousObservations"][0]["sampleIndices"] == [1, 2, 3]
    assert "easing" not in prop


def test_reversal_retains_original_order_and_all_same_position_conflicts() -> None:
    raw = rows([0, 20, 40, 20, 0, 20, 40, 20], [0, 0, 1, .6, .2, .1, 1, .8])
    result = infer_scroll(raw)
    target = result["targets"][".card"]
    assert target["historyDependentCandidate"] is True
    diffs = target["directionDifferences"]
    assert {(x["forwardIndex"], x["returnIndex"])for x in diffs} == {
        (0, 4), (1, 3), (1, 7), (5, 3), (5, 7)}
    assert [s["index"] for s in opacity(result)["sampledValues"]] == list(range(8))
    assert [s["leg"] for s in opacity(result)["sampledValues"]] == [
        "forward", "forward", "forward", "return", "return", "forward", "forward", "return"]


def test_return_interpolation_is_never_used_to_hide_position_gaps() -> None:
    result = infer_scroll(rows([0, 100, 200, 155, 55], [0, .5, 1, 0, 0]))
    assert result["targets"][".card"]["directionDifferences"] == []
    assert result["targets"][".card"]["directionComparison"]["status"] == "no-overlap"


def test_missing_values_and_recording_gaps_are_explicit() -> None:
    raw = rows([0, 10, 20, 21], [0, 0, 0, 1])
    del raw[1]["elements"][".card"]["opacity"]
    raw[3]["gapBefore"] = True
    p = opacity(infer_scroll(raw))
    assert p["missing"] == 1
    assert p["classification"] == "unresolved"
    assert p["changes"][0]["kind"] == "unresolved-gap"


def test_same_position_time_changes_are_not_scroll_thresholds() -> None:
    p = opacity(infer_scroll(rows([0, 0, 0], [0, .5, 1])))
    assert p["classification"] == "unresolved"
    assert {c["kind"] for c in p["changes"]} == {"same-position-change"}


@pytest.mark.parametrize("gap_kind", ["missing-value", "missing-target", "gapBefore", "reason"])
def test_direction_pairs_include_intervening_gaps_in_either_acquisition_order(
    gap_kind: str,
) -> None:
    raw = rows([0, 20, 40, 20, 0, 20], [0, 0, 1, .6, .2, .1])
    if gap_kind == "missing-value":
        del raw[4]["elements"][".card"]["opacity"]
    elif gap_kind == "missing-target":
        raw[4]["elements"] = {}
    else:
        raw[4][gap_kind] = True if gap_kind == "gapBefore" else "capture omitted"
    target = infer_scroll(raw)["targets"][".card"]
    differences = {(d["forwardIndex"], d["returnIndex"]): d
                   for d in target["directionDifferences"]}
    assert differences[(5, 3)]["gapAffected"] is True
    assert differences[(1, 3)]["gapAffected"] is False
    assert target["directionComparison"]["gapAffectedPairs"] == (
        1 if gap_kind.startswith("missing") else 2)
    assert target["historyDependentCandidate"] is True


@pytest.mark.parametrize("missing", [False, True])
def test_equal_direction_values_still_count_an_intervening_gap(missing: bool) -> None:
    raw = rows([0, 20, 40, 20], [0, 1, 1, 1])
    if missing:
        del raw[2]["elements"][".card"]["opacity"]
    else:
        raw[2]["gapBefore"] = True
    target = infer_scroll(raw)["targets"][".card"]
    assert target["directionDifferences"] == []
    assert target["directionComparison"] == {
        "status": "no-observed-difference",
        "propertyPairsCompared": 1,
        "gapAffectedPairs": 1,
    }


def test_direction_gap_is_specific_to_property_and_acquisition_span() -> None:
    raw = rows([0, 20, 40, 20], [0, 1, 1, .5])
    for row in raw:
        row["elements"][".card"]["transform"] = "none"
    del raw[2]["elements"][".card"]["transform"]
    raw[0]["gapBefore"] = True
    target = infer_scroll(raw)["targets"][".card"]
    assert target["directionComparison"]["propertyPairsCompared"] == 2
    assert target["directionComparison"]["gapAffectedPairs"] == 1
    assert len(target["directionDifferences"]) == 1
    assert target["directionDifferences"][0]["property"] == "opacity"
    assert target["directionDifferences"][0]["gapAffected"] is False


def test_pivot_clipping_and_legacy_browser_rows_retain_units() -> None:
    raw = [{"y": 0, "ts": 0, "out": {"img": {"op": "0", "o": "720px 450px", "clip": "none"}}},
           {"y": 10, "ts": 100, "out": {"img": {"op": "1", "o": "720px 900px", "clip": "inset(2px 3px 4px 5px round 3px)"}}},
           {"y": 0, "ts": 200, "out": {"img": {"op": "1", "o": "50% 100%", "clip": "inset(2px 3px 4px 5px round 3px)"}}}]
    preserved = copy.deepcopy(raw)
    result = infer_scroll(raw)
    p = result["targets"]["img"]["properties"]
    assert p["transformOrigin"]["changes"][0]["to"] == "720px 900px"
    assert p["clipPath"]["changes"][0]["to"] == "inset(2px 3px 4px 5px round 3px)"
    assert {x["property"] for x in result["targets"]["img"]["directionDifferences"]} == {
        "opacity", "clipPath", "transformOrigin"}
    assert raw == preserved


@pytest.mark.parametrize("bad", [None, [], [{}], [{"y": True}, {"y": 1}],
    [{"y": float("nan")}, {"y": 1}],
    [{"y": 0, "elements": {}}, {"y": 1, "elements": [],}],
    [{"y": 0, "ms": 2, "elements": {}}, {"y": 1, "ms": 1, "elements": {}}]])
def test_rejects_corrupt_acquisition(bad: Any) -> None:
    with pytest.raises(ValueError):
        infer_scroll(bad)


@pytest.mark.parametrize("value", [None, True, "NaN", "inf", -0.1, 1.01])
def test_invalid_opacity_is_missing(value: Any) -> None:
    raw = rows([0, 20], [0, 1])
    raw[1]["elements"][".card"]["opacity"] = value
    p = opacity(infer_scroll(raw))
    assert p["missing"] == 1
    assert p["classification"] == "insufficient-observations"


def test_explicit_direction_conflict_is_reported() -> None:
    raw = rows([0, 20], [0, 1])
    raw[1]["leg"] = "return"
    assert infer_scroll(raw)["issues"] == ["sample 1: declared leg conflicts with position order"]


def test_cli_preserves_input_and_hashes_source(tmp_path: Path) -> None:
    src = tmp_path / "observations.json"
    src.write_text(json.dumps(rows([0, 10, 20], [0, .5, 1])))
    original = src.read_bytes()
    out = tmp_path / "report.json"
    process = subprocess.run([sys.executable, "-m", "ui_clone.fast.scroll_inference", str(src),
                              "--out", str(out)], capture_output=True, text=True, timeout=15)
    assert process.returncode == 0, process.stderr
    report = json.loads(out.read_text())
    assert len(report["sourceSha256"]) == 64
    assert report["acceptanceEligible"] is False
    assert src.read_bytes() == original


@pytest.mark.parametrize("alias", [False, True])
def test_cli_rejects_output_that_would_overwrite_source(tmp_path: Path, alias: bool) -> None:
    src = tmp_path / "observations.json"
    src.write_text(json.dumps(rows([0, 10], [0, 1])))
    original = src.read_bytes()
    dest = tmp_path / "alias.json" if alias else src
    if alias:
        dest.hardlink_to(src)
    result = subprocess.run([sys.executable, "-m", "ui_clone.fast.scroll_inference", str(src),
                             "--out", str(dest)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 2
    assert src.read_bytes() == original


@pytest.mark.parametrize("value", ["matrix(NaN,0,0,1,0,0)", "inset(inf px)"])
def test_nonfinite_css_is_missing(value: str) -> None:
    raw = rows([0, 10], [0, 1])
    for r in raw:
        r["elements"][".card"]["transform"] = value
    p = infer_scroll(raw)["targets"][".card"]["properties"]["transform"]
    assert p["measured"] == 0
    assert p["missing"] == 2
