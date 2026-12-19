"""ui_clone.comparative_bench.aggregator — results aggregator for the
comparative benchmark described in docs/comparative-benchmark-run-procedure.md.

Walks a runs directory for per-run pairs of:

  <run-dir>/run-log.json       — operator-recorded run metadata (site, tool,
                                  variant, wall clock, tokens, human
                                  interventions, completion state). See
                                  RUN_LOG_SCHEMA below for the exact keys.
  <run-dir>/scorer-result.json — output of
                                  ``python -m ui_clone.comparative_bench.scorer``
                                  for that run (pixel_diff / motion_ssim /
                                  source_purity).

and produces:

  - a raw per-run CSV (one row per run-dir found), and
  - a Markdown comparison table grouped by (site, tool, variant): mean pixel
    diff per width, mean/min SSIM, mean source purity, mean wall clock,
    mean tokens, mean human interventions, and completion rate.

CLI:
    python -m ui_clone.comparative_bench.aggregator \\
        --runs-dir <dir> --out-csv <results.csv> --out-md <results.md>
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path
from typing import Any

RUN_LOG_SCHEMA = (
    "site",
    "tool",
    "variant",
    "run_id",
    "wall_clock_seconds",
    "tokens_total",
    "human_interventions",
    "completion",  # one of: DONE, INCOMPLETE_MAX_ITER, INCOMPLETE_BUDGET,
    # INCOMPLETE_TIMEOUT, ABORTED — benchmark operator outcomes
)

CSV_COLUMNS = (
    "site",
    "tool",
    "variant",
    "run_id",
    "pixel_diff_1440",
    "pixel_diff_768",
    "pixel_diff_390",
    "ssim_mean",
    "ssim_min",
    "motion_status",
    "motion_matched_frames",
    "motion_reference_frames",
    "motion_implementation_frames",
    "motion_missing_frames",
    "motion_extra_frames",
    "motion_invalid_pairs",
    "motion_coverage",
    "cost_usd",

    "source_purity_fraction",
    "css_rule_overlap_fraction",
    "html_structure_overlap_fraction",
    "byte_identical_fraction",
    "wall_clock_seconds",
    "tokens_total",
    "human_interventions",
    "completion",
)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        loaded: Any = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(loaded, dict):
        return None
    return loaded


def load_run(run_dir: Path) -> dict[str, Any] | None:
    """Load and flatten one run directory's run-log.json + scorer-result.json.

    Returns None if run-log.json is missing or unparseable — a run without a
    log is not a benchmark row, it's an incomplete artifact. scorer-result.json
    is optional (missing scores show up as None columns, not a dropped row) so
    a run that failed before scoring still counts toward completion rate.
    """
    log = _read_json(run_dir / "run-log.json")
    if log is None:
        return None
    score = _read_json(run_dir / "scorer-result.json") or {}

    pixel_diff = score.get("pixel_diff") or {}
    motion_ssim = score.get("motion_ssim") or {}
    source_purity = score.get("source_purity") or {}
    css_overlap = source_purity.get("css_rule_overlap") or {}
    html_overlap = source_purity.get("html_structure_overlap") or {}
    byte_identical = source_purity.get("byte_identical") or {}

    def _mean_diff(width: int) -> float | None:
        entry = pixel_diff.get(str(width))
        if not entry:
            return None
        value = entry.get("mean_diff_fraction")
        return float(value) if value is not None else None

    counts = [motion_ssim.get(key) for key in ("matched_frame_count", "ref_frame_count", "impl_frame_count")]
    motion_complete = (
        motion_ssim.get("comparable") is True and motion_ssim.get("status") == "complete"
        and all(type(count) is int and count > 0 for count in counts)
        and counts[0] == counts[1] == counts[2]
        and motion_ssim.get("invalid_pair_count", 0) == 0
        and motion_ssim.get("missing_frame_count", 0) == 0
        and motion_ssim.get("extra_frame_count", 0) == 0
        and motion_ssim.get("coverage") == 1.0
    )
    row: dict[str, Any] = {
        "site": log.get("site"),
        "tool": log.get("tool"),
        "variant": log.get("variant"),
        "run_id": log.get("run_id"),
        "pixel_diff_1440": _mean_diff(1440),
        "pixel_diff_768": _mean_diff(768),
        "pixel_diff_390": _mean_diff(390),
        "ssim_mean": motion_ssim.get("mean_ssim") if motion_complete else None,
        "ssim_min": motion_ssim.get("min_ssim") if motion_complete else None,
        "motion_status": "complete" if motion_complete else "incomplete" if motion_ssim else "not-measured",
        "motion_matched_frames": motion_ssim.get("matched_frame_count"),
        "motion_reference_frames": motion_ssim.get("ref_frame_count"),
        "motion_implementation_frames": motion_ssim.get("impl_frame_count"),
        "motion_missing_frames": motion_ssim.get("missing_frame_count"),
        "motion_extra_frames": motion_ssim.get("extra_frame_count"),
        "motion_invalid_pairs": motion_ssim.get("invalid_pair_count"),
        "motion_coverage": motion_ssim.get("coverage"),
        "cost_usd": log.get("cost_usd"),
        # source_purity_fraction = css_rule_overlap; html_structure_overlap is structural
        # similarity, not reuse — see
        # ui_clone.comparative_bench.scorer.source_purity_report. byte_identical_fraction
        # is the legacy SHA-256 check, kept for continuity but no longer the headline field.
        "source_purity_fraction": source_purity.get("source_purity"),
        "css_rule_overlap_fraction": css_overlap.get("overlap_fraction"),
        "html_structure_overlap_fraction": html_overlap.get("jaccard_overlap"),
        "byte_identical_fraction": byte_identical.get("identical_fraction"),
        "wall_clock_seconds": log.get("wall_clock_seconds"),
        "tokens_total": log.get("tokens_total"),
        "human_interventions": log.get("human_interventions"),
        "completion": log.get("completion"),
    }
    return row


def collect_runs(runs_dir: Path) -> list[dict[str, Any]]:
    """Find every run-log.json under runs_dir and load its row.

    A run is any directory containing run-log.json, regardless of nesting
    depth, so operators are free to lay runs out as
    ``<runs_dir>/<site>/<tool>/<variant>/<run_id>/`` or any other structure —
    the site/tool/variant/run_id identity comes from run-log.json's own
    fields, not the directory path.
    """
    rows: list[dict[str, Any]] = []
    for log_path in sorted(runs_dir.rglob("run-log.json")):
        row = load_run(log_path.parent)
        if row is not None:
            rows.append(row)
    return rows


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group raw per-run rows by (site, tool, variant) and average metrics.

    ``completion_rate`` is the fraction of a group's runs with
    ``completion == "DONE"`` — every run in the group counts toward the
    denominator, including ones with no scorer-result.json.
    """
    groups: dict[tuple[Any, Any, Any], list[dict[str, Any]]] = {}
    for row in rows:
        key = (row["site"], row["tool"], row["variant"])
        groups.setdefault(key, []).append(row)

    summary: list[dict[str, Any]] = []
    for (site, tool, variant), group_rows in sorted(groups.items(), key=lambda kv: kv[0]):
        n = len(group_rows)
        done = sum(1 for r in group_rows if r.get("completion") == "DONE")

        def _col(name: str) -> list[float]:
            return [r[name] for r in group_rows if r.get(name) is not None]

        summary.append(
            {
                "site": site,
                "tool": tool,
                "variant": variant,
                "run_count": n,
                "motion_complete_runs": sum(r.get("motion_status") == "complete" for r in group_rows),
                "motion_incomplete_runs": sum(r.get("motion_status") == "incomplete" for r in group_rows),
                "motion_not_measured_runs": sum(r.get("motion_status") == "not-measured" for r in group_rows),
                "cost_usd_mean": _mean(_col("cost_usd")),
                "cost_measured_runs": len(_col("cost_usd")),
                "completion_rate": (done / n) if n else None,
                "pixel_diff_1440_mean": _mean(_col("pixel_diff_1440")),
                "pixel_diff_768_mean": _mean(_col("pixel_diff_768")),
                "pixel_diff_390_mean": _mean(_col("pixel_diff_390")),
                "ssim_mean": _mean(_col("ssim_mean")),
                "ssim_min_worst": (min(_col("ssim_min")) if _col("ssim_min") else None),
                "source_purity_fraction_mean": _mean(_col("source_purity_fraction")),
                "css_rule_overlap_fraction_mean": _mean(_col("css_rule_overlap_fraction")),
                "html_structure_overlap_fraction_mean": _mean(
                    _col("html_structure_overlap_fraction")
                ),
                "byte_identical_fraction_mean": _mean(_col("byte_identical_fraction")),
                "wall_clock_seconds_mean": _mean(_col("wall_clock_seconds")),
                "tokens_total_mean": _mean(_col("tokens_total")),
                "human_interventions_mean": _mean(_col("human_interventions")),
            }
        )
    return summary


def write_csv(rows: list[dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col) for col in CSV_COLUMNS})


def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def write_markdown(summary_rows: list[dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "site",
        "tool",
        "variant",
        "runs",
        "completion_rate",
        "pixel_diff@1440",
        "pixel_diff@768",
        "pixel_diff@390",
        "ssim_mean",
        "ssim_worst",
        "motion_complete/incomplete/not-measured",
        "cost_usd",
        "cost_measured_runs",
        "source_purity",
        "css_overlap",
        "html_overlap",
        "byte_identical",
        "wall_clock_s",
        "tokens",
        "interventions",
    ]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in summary_rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    _fmt(row["site"]),
                    _fmt(row["tool"]),
                    _fmt(row["variant"]),
                    _fmt(row["run_count"]),
                    _fmt(row["completion_rate"]),
                    _fmt(row["pixel_diff_1440_mean"]),
                    _fmt(row["pixel_diff_768_mean"]),
                    _fmt(row["pixel_diff_390_mean"]),
                    _fmt(row["ssim_mean"]),
                    _fmt(row["ssim_min_worst"]),
                    "/".join(str(row.get(key, 0)) for key in (
                        "motion_complete_runs", "motion_incomplete_runs", "motion_not_measured_runs"
                    )),
                    _fmt(row.get("cost_usd_mean")),
                    _fmt(row.get("cost_measured_runs", 0)),
                    _fmt(row["source_purity_fraction_mean"]),
                    _fmt(row.get("css_rule_overlap_fraction_mean")),
                    _fmt(row.get("html_structure_overlap_fraction_mean")),
                    _fmt(row.get("byte_identical_fraction_mean")),
                    _fmt(row["wall_clock_seconds_mean"]),
                    _fmt(row["tokens_total_mean"]),
                    _fmt(row["human_interventions_mean"]),
                ]
            )
            + " |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ui_clone.comparative_bench.aggregator",
        description="Aggregate comparative-benchmark run logs + scorer results into a comparison table.",
    )
    parser.add_argument("--runs-dir", required=True, type=Path)
    parser.add_argument("--out-csv", required=True, type=Path)
    parser.add_argument("--out-md", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    rows = collect_runs(args.runs_dir)
    write_csv(rows, args.out_csv)
    write_markdown(summarize(rows), args.out_md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
