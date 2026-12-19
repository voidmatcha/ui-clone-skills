"""Tests for ui_clone.comparative_bench.aggregator — tiny fixture run dirs."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.comparative_bench import aggregator


def _write_run(
    run_dir: Path,
    *,
    site: str = "static-landing",
    tool: str = "ui-clone-skills",
    variant: str = "default",
    run_id: str = "run-1",
    wall_clock_seconds: float = 100.0,
    tokens_total: int = 1000,
    human_interventions: int = 0,
    completion: str = "DONE",
    scorer_result: dict[str, Any] | None = None,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    log = {
        "site": site,
        "tool": tool,
        "variant": variant,
        "run_id": run_id,
        "wall_clock_seconds": wall_clock_seconds,
        "tokens_total": tokens_total,
        "human_interventions": human_interventions,
        "completion": completion,
    }
    (run_dir / "run-log.json").write_text(json.dumps(log), encoding="utf-8")
    if scorer_result is not None:
        (run_dir / "scorer-result.json").write_text(json.dumps(scorer_result), encoding="utf-8")
    return run_dir


_SAMPLE_SCORE: dict[str, Any] = {
    "pixel_diff": {
        "1440": {"mean_diff_fraction": 0.02, "worst_slice_diff_fraction": 0.05},
        "768": {"mean_diff_fraction": 0.03, "worst_slice_diff_fraction": 0.06},
        "390": {"mean_diff_fraction": 0.04, "worst_slice_diff_fraction": 0.07},
    },
    "motion_ssim": {
        "mean_ssim": 0.95, "min_ssim": 0.90, "status": "complete", "comparable": True,
        "matched_frame_count": 2, "ref_frame_count": 2, "impl_frame_count": 2,
        "missing_frame_count": 0, "extra_frame_count": 0, "coverage": 1.0,
    },
    "source_purity": {
        "source_purity": 0.8,
        "css_rule_overlap": {"overlap_fraction": 0.8},
        "html_structure_overlap": {"jaccard_overlap": 0.3},
        "byte_identical": {"identical_fraction": 0.1},
    },
}


# ---------------------------------------------------------------------------
# load_run / collect_runs
# ---------------------------------------------------------------------------


def test_load_run_missing_log_returns_none(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    assert aggregator.load_run(run_dir) is None


def test_load_run_without_scorer_result(tmp_path: Path) -> None:
    run_dir = _write_run(tmp_path / "run", scorer_result=None)
    row = aggregator.load_run(run_dir)
    assert row is not None
    assert row["site"] == "static-landing"
    assert row["pixel_diff_1440"] is None
    assert row["ssim_mean"] is None
    assert row["completion"] == "DONE"


def test_load_run_with_scorer_result(tmp_path: Path) -> None:
    run_dir = _write_run(tmp_path / "run", scorer_result=_SAMPLE_SCORE)
    row = aggregator.load_run(run_dir)
    assert row is not None
    assert row["pixel_diff_1440"] == pytest.approx(0.02)
    assert row["pixel_diff_768"] == pytest.approx(0.03)
    assert row["pixel_diff_390"] == pytest.approx(0.04)
    assert row["ssim_mean"] == pytest.approx(0.95)
    assert row["ssim_min"] == pytest.approx(0.90)
    assert row["source_purity_fraction"] == pytest.approx(0.8)
    assert row["css_rule_overlap_fraction"] == pytest.approx(0.8)
    assert row["html_structure_overlap_fraction"] == pytest.approx(0.3)
    assert row["byte_identical_fraction"] == pytest.approx(0.1)


def test_collect_runs_finds_nested_run_dirs(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    _write_run(
        runs_dir / "site-a" / "tool-x" / "default" / "run-1",
        site="site-a",
        tool="tool-x",
        run_id="run-1",
        scorer_result=_SAMPLE_SCORE,
    )
    _write_run(
        runs_dir / "site-a" / "tool-x" / "default" / "run-2",
        site="site-a",
        tool="tool-x",
        run_id="run-2",
        scorer_result=_SAMPLE_SCORE,
    )
    (runs_dir / "not-a-run").mkdir(parents=True)

    rows = aggregator.collect_runs(runs_dir)

    assert len(rows) == 2
    assert {r["run_id"] for r in rows} == {"run-1", "run-2"}


# ---------------------------------------------------------------------------
# summarize
# ---------------------------------------------------------------------------


def test_summarize_groups_and_averages() -> None:
    rows = [
        {
            "site": "s1",
            "tool": "t1",
            "variant": "default",
            "run_id": "r1",
            "pixel_diff_1440": 0.10,
            "pixel_diff_768": 0.10,
            "pixel_diff_390": 0.10,
            "ssim_mean": 0.9,
            "ssim_min": 0.8,
            "source_purity_fraction": 0.0,
            "wall_clock_seconds": 100.0,
            "tokens_total": 1000,
            "human_interventions": 0,
            "completion": "DONE",
        },
        {
            "site": "s1",
            "tool": "t1",
            "variant": "default",
            "run_id": "r2",
            "pixel_diff_1440": 0.20,
            "pixel_diff_768": 0.20,
            "pixel_diff_390": 0.20,
            "ssim_mean": 0.7,
            "ssim_min": 0.6,
            "source_purity_fraction": 0.0,
            "wall_clock_seconds": 200.0,
            "tokens_total": 2000,
            "human_interventions": 2,
            "completion": "INCOMPLETE_TIMEOUT",
        },
    ]

    summary = aggregator.summarize(rows)

    assert len(summary) == 1
    row = summary[0]
    assert row["site"] == "s1"
    assert row["tool"] == "t1"
    assert row["run_count"] == 2
    assert row["completion_rate"] == pytest.approx(0.5)
    assert row["pixel_diff_1440_mean"] == pytest.approx(0.15)
    assert row["ssim_mean"] == pytest.approx(0.8)
    assert row["ssim_min_worst"] == pytest.approx(0.6)
    assert row["wall_clock_seconds_mean"] == pytest.approx(150.0)
    assert row["tokens_total_mean"] == pytest.approx(1500.0)
    assert row["human_interventions_mean"] == pytest.approx(1.0)


def test_summarize_keeps_variants_separate() -> None:
    rows = [
        {
            "site": "s1",
            "tool": "baseline-cloner",
            "variant": "fidelity_fast_path_on",
            "run_id": "r1",
            "pixel_diff_1440": 0.01,
            "pixel_diff_768": None,
            "pixel_diff_390": None,
            "ssim_mean": None,
            "ssim_min": None,
            "source_purity_fraction": 1.0,
            "wall_clock_seconds": 50.0,
            "tokens_total": 100,
            "human_interventions": 0,
            "completion": "DONE",
        },
        {
            "site": "s1",
            "tool": "baseline-cloner",
            "variant": "fidelity_fast_path_off",
            "run_id": "r1",
            "pixel_diff_1440": 0.10,
            "pixel_diff_768": None,
            "pixel_diff_390": None,
            "ssim_mean": None,
            "ssim_min": None,
            "source_purity_fraction": 0.0,
            "wall_clock_seconds": 500.0,
            "tokens_total": 900,
            "human_interventions": 1,
            "completion": "DONE",
        },
    ]

    summary = aggregator.summarize(rows)

    assert len(summary) == 2
    variants = {row["variant"] for row in summary}
    assert variants == {"fidelity_fast_path_on", "fidelity_fast_path_off"}
    on_row = next(r for r in summary if r["variant"] == "fidelity_fast_path_on")
    off_row = next(r for r in summary if r["variant"] == "fidelity_fast_path_off")
    assert on_row["source_purity_fraction_mean"] == pytest.approx(1.0)
    assert off_row["source_purity_fraction_mean"] == pytest.approx(0.0)


def test_summarize_empty_rows() -> None:
    assert aggregator.summarize([]) == []


# ---------------------------------------------------------------------------
# write_csv / write_markdown
# ---------------------------------------------------------------------------


def test_write_csv_roundtrip(tmp_path: Path) -> None:
    rows = [
        {
            "site": "s1",
            "tool": "t1",
            "variant": "default",
            "run_id": "r1",
            "pixel_diff_1440": 0.1,
            "pixel_diff_768": 0.2,
            "pixel_diff_390": 0.3,
            "ssim_mean": 0.9,
            "ssim_min": 0.8,
            "source_purity_fraction": 0.0,
            "wall_clock_seconds": 100.0,
            "tokens_total": 1000,
            "human_interventions": 0,
            "completion": "DONE",
        }
    ]
    out_path = tmp_path / "out" / "results.csv"

    aggregator.write_csv(rows, out_path)

    assert out_path.is_file()
    with out_path.open(newline="", encoding="utf-8") as fh:
        reader = list(csv.DictReader(fh))
    assert len(reader) == 1
    assert reader[0]["site"] == "s1"
    assert reader[0]["completion"] == "DONE"


def test_write_markdown_contains_expected_columns(tmp_path: Path) -> None:
    summary = [
        {
            "site": "s1",
            "tool": "t1",
            "variant": "default",
            "run_count": 3,
            "completion_rate": 1.0,
            "pixel_diff_1440_mean": 0.02,
            "pixel_diff_768_mean": 0.03,
            "pixel_diff_390_mean": 0.04,
            "ssim_mean": 0.95,
            "ssim_min_worst": 0.9,
            "source_purity_fraction_mean": 0.0,
            "wall_clock_seconds_mean": 120.0,
            "tokens_total_mean": 5000.0,
            "human_interventions_mean": 0.5,
        }
    ]
    out_path = tmp_path / "out" / "results.md"

    aggregator.write_markdown(summary, out_path)

    text = out_path.read_text(encoding="utf-8")
    assert "| site | tool | variant" in text
    assert "s1" in text
    assert "t1" in text
    assert "1.0000" in text  # completion_rate formatted


def test_write_markdown_handles_none_values(tmp_path: Path) -> None:
    summary = [
        {
            "site": "s1",
            "tool": "t1",
            "variant": "default",
            "run_count": 1,
            "completion_rate": None,
            "pixel_diff_1440_mean": None,
            "pixel_diff_768_mean": None,
            "pixel_diff_390_mean": None,
            "ssim_mean": None,
            "ssim_min_worst": None,
            "source_purity_fraction_mean": None,
            "wall_clock_seconds_mean": None,
            "tokens_total_mean": None,
            "human_interventions_mean": None,
        }
    ]
    out_path = tmp_path / "results.md"

    aggregator.write_markdown(summary, out_path)

    text = out_path.read_text(encoding="utf-8")
    assert "-" in text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_main_end_to_end(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    _write_run(
        runs_dir / "s1" / "t1" / "default" / "r1",
        site="s1",
        tool="t1",
        run_id="r1",
        scorer_result=_SAMPLE_SCORE,
    )
    out_csv = tmp_path / "results.csv"
    out_md = tmp_path / "results.md"

    exit_code = aggregator.main(
        [
            "--runs-dir",
            str(runs_dir),
            "--out-csv",
            str(out_csv),
            "--out-md",
            str(out_md),
        ]
    )

    assert exit_code == 0
    assert out_csv.is_file()
    assert out_md.is_file()


@pytest.mark.parametrize("mutation", ["truncated", "legacy", "forged", "invalid", "coverage"])
def test_aggregate_excludes_unproven_motion_scores(tmp_path: Path, mutation: str) -> None:
    score = json.loads(json.dumps(_SAMPLE_SCORE))
    motion = score["motion_ssim"]
    if mutation == "truncated":
        motion.update(status="incomplete", comparable=False, impl_frame_count=1,
                      matched_frame_count=1, missing_frame_count=1, coverage=0.5)
    elif mutation == "legacy":
        score["motion_ssim"] = {"mean_ssim": 1.0, "min_ssim": 1.0}
    elif mutation == "invalid":
        motion["invalid_pair_count"] = 1
    elif mutation == "coverage":
        motion["coverage"] = 0.5
    else:
        motion["impl_frame_count"] = 1
    run = _write_run(tmp_path / "run", scorer_result=score)
    row = aggregator.load_run(run)
    assert row is not None
    assert row["completion"] == "DONE"
    assert row["ssim_mean"] is None
    assert row["motion_status"] == "incomplete"
    summary = aggregator.summarize([row])[0]
    assert summary["motion_complete_runs"] == 0
    assert summary["motion_incomplete_runs"] == 1
    assert summary["ssim_mean"] is None
    aggregator.write_csv([row], tmp_path / "out.csv")
    aggregator.write_markdown([summary], tmp_path / "out.md")
    assert "motion_reference_frames" in (tmp_path / "out.csv").read_text()
    assert "0/1/0" in (tmp_path / "out.md").read_text()


def test_aggregate_preserves_cost_and_missing_measurement_denominators(tmp_path: Path) -> None:
    run = _write_run(tmp_path / "run", scorer_result=_SAMPLE_SCORE)
    path = run / "run-log.json"
    log = json.loads(path.read_text())
    log["cost_usd"] = 0.25
    path.write_text(json.dumps(log))
    row = aggregator.load_run(run)
    missing = aggregator.load_run(_write_run(tmp_path / "missing", scorer_result=None))
    assert row is not None and missing is not None
    summary = aggregator.summarize([row, missing])[0]
    assert summary["run_count"] == 2
    assert summary["motion_complete_runs"] == 1
    assert summary["motion_not_measured_runs"] == 1
    assert summary["cost_usd_mean"] == 0.25
    assert summary["cost_measured_runs"] == 1
