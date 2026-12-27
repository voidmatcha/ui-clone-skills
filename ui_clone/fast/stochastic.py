"""Stochastic-content judgement for fast QA: detection, source evidence, envelope.

A page that re-randomizes on every load (random card tilt or scatter) cannot be
frame-equal to a reference reload, so per-row pixel pass/fail flips between
runs. This module adds a SEPARATE, aggregate judgement for such widths. It never
turns a failing row into a pass: ``envelope-consistent`` means range-consistent,
not frame-equal.

Statistics are defined over "active" slices (some diff above ACTIVE_DIFF_FLOOR),
because static slices are exactly 0 on both sides and carry no information.
Real-data basis (Aardvark Book Club, clone vs reference, 3 reloads): stochastic
rows had worst-reload diff / clone diff of 0.70-1.2 (1024@900 0.1231-0.1292 vs
0.1368; 1280@900 0.1098-0.1676 vs 0.1233); the same row varies 15-35% between
reloads (1440@900 0.0774-0.1023), which sets the relative margin.
"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

from ui_clone.fast import source_ranges

# Absolute envelope margin; equals qa_calibration.NOISE_BOUND_DIFF_MARGIN (a test pins this).
NOISE_BOUND_DIFF_MARGIN = 0.005
# A slice is active when clone-vs-ref or any reload-vs-ref diff exceeds this.
ACTIVE_DIFF_FLOOR = 0.01
# Detection: among reload-measured rows with a clone-vs-ref diff, a row is
# "reload-comparable" when its worst reload diff is at least this share of the
# clone diff (and at least ACTIVE_DIFF_FLOOR). A real defect on a deterministic
# page has reload diff near 0, so its ratio is far below this.
COMPARABLE_RATIO = 0.5
# "Clear majority" of reload-measured rows, with at least MIN_DETECT_ROWS rows.
DETECT_MAJORITY = 2 / 3
MIN_DETECT_ROWS = 2
# Envelope: needs this many active slices carrying ref AND clone reload data, else unmeasurable.
MIN_ENVELOPE_ACTIVE = 3
ENVELOPE_QUANTILES = (0.5, 0.9)
# Clone quantile may exceed the pooled reload quantile by the absolute margin
# plus this fraction of the expected quantile (single-row reload spread is 15-35%).
ENVELOPE_REL_MARGIN = 0.25
# Share of active slices where clone exceeds the WORST reload + margin. For an
# exchangeable clone the expected share is 1/(K+1); allow twice that, capped.
EXCEED_SHARE_CAP = 0.75

RANDOM_PRIMITIVES = source_ranges.RANDOM_PRIMITIVES
_RANGE_ARGS = re.compile(r"random\s*\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")
SCAN_SUFFIXES = (".js", ".mjs", ".ts", ".tsx", ".jsx")
SCAN_SKIP_DIRS = {"node_modules", "dist", "qa-attempts", "slices", "transitions", "_settle", ".git"}
SCAN_MAX_FILES = 400
SCAN_MAX_BYTES = 4_000_000


def scan_random_sources(root: Path | None) -> dict[str, Any]:
    """Count randomness primitives per file under ``root`` (evidence only)."""
    if root is None or not root.is_dir():
        return {"scanned": 0, "count": 0, "files": [], "ranges": []}
    files: list[dict[str, Any]] = []
    ranges: set[str] = set()
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SCAN_SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if scanned >= SCAN_MAX_FILES:
                break
            if path.suffix not in SCAN_SUFFIXES:
                continue
            try:
                if path.stat().st_size > SCAN_MAX_BYTES:
                    continue
                text = path.read_text(errors="ignore")
            except OSError:
                continue
            scanned += 1
            hits = len(RANDOM_PRIMITIVES.findall(text))
            if hits:
                files.append({"file": str(path.relative_to(root)), "count": hits})
                ranges.update(f"{a}..{b}" for a, b in _RANGE_ARGS.findall(text))
    return {"scanned": scanned, "count": sum(f["count"] for f in files), "files": files[:20],
            "ranges": sorted(ranges)[:20]}


def stochastic_source(ref_root: Path | None, impl_root: Path | None) -> dict[str, Any]:
    """Evidence only: never alone enough to classify a width."""
    return {"ref": scan_random_sources(ref_root), "impl": scan_random_sources(impl_root),
            "evidenceOnly": True, "sourceCompare": source_compare(ref_root, impl_root)}


def source_compare(ref_root: Path | None, impl_root: Path | None) -> dict[str, Any]:
    """Deterministic ref-vs-clone comparison of random primitives and literal ranges."""
    def collect(root: Path | None) -> list[dict[str, Any]]:
        return source_ranges.collect_primitives(
            root, suffixes=SCAN_SUFFIXES, skip_dirs=SCAN_SKIP_DIRS, max_files=SCAN_MAX_FILES,
            max_bytes=SCAN_MAX_BYTES)
    return source_ranges.compare_records(
        collect(ref_root), collect(impl_root), impl_scanned=impl_root is not None and impl_root.is_dir(),
        dom_text=captured_dom_text(ref_root))


DOM_ARTIFACTS = ("dom-scaffold.json", "structure.json", "served.html",
                 "capture/served.html")
DOM_MAX_BYTES = 20_000_000


def captured_dom_text(ref_root: Path | None) -> str | None:
    """Concatenated captured DOM artifacts in the ref root; None when none exist (annotation then stays off)."""
    if ref_root is None or not ref_root.is_dir():
        return None
    parts: list[str] = []
    for name in DOM_ARTIFACTS:
        path = ref_root / name
        try:
            if path.is_file() and path.stat().st_size <= DOM_MAX_BYTES:
                parts.append(path.read_text(errors="ignore"))
        except OSError:
            continue
    return "\n".join(parts) if parts else None


def _reload_diffs(row: dict[str, Any], *, graded_only: bool = False) -> list[float]:
    cal = row.get("independentCalibration") or (None if graded_only else row.get("reloadEnvelope"))
    items = ((cal or {}).get("samples") or {}).get("items") or []
    return [float(i["diffFraction"]) for i in items if i.get("diffFraction") is not None]


def detect_stochastic(slices: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify a width from rows that already carry independent-reload samples."""
    rows = []
    for row in slices:
        diffs = _reload_diffs(row, graded_only=True)
        if diffs and row.get("diffFraction") is not None:
            rows.append((float(row["diffFraction"]), max(diffs)))
    comparable = sum(1 for impl, worst in rows if worst >= ACTIVE_DIFF_FLOOR and worst >= COMPARABLE_RATIO * impl)
    share = comparable / len(rows) if rows else 0.0
    return {
        "stochastic": len(rows) >= MIN_DETECT_ROWS and share >= DETECT_MAJORITY,
        "reloadMeasuredRows": len(rows), "comparableRows": comparable, "share": round(share, 3),
        "statistic": f"share of reload-measured rows with worst reload diff >= {COMPARABLE_RATIO} x clone diff "
                     f"(and >= {ACTIVE_DIFF_FLOOR}); stochastic when >= {DETECT_MAJORITY:.2f} of >= {MIN_DETECT_ROWS} rows",
    }


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


def _clone_diffs(row: dict[str, Any]) -> list[float]:
    items = ((row.get("cloneReload") or {}).get("samples") or {}).get("items") or []
    return [float(i["diffFraction"]) for i in items if i.get("diffFraction") is not None]


def expected_spread(ref_diffs: list[float], clone_diffs: list[float]) -> list[float]:
    """What two independent random sources produce between one ref and one clone frame.

    With a common base frame b, pixels that differ between ref r and clone c
    differ from b on at least one side: D(r,c) <= d(r,b) + d(c,b). Two
    independent draws differ by about twice their distance to b, so
    d(r,b) ~ D(r,r')/2 and d(c,b) ~ D(c,c')/2, giving
    D(r,c) <~ (D(r,r') + D(c,c')) / 2. A clone as variable as the reference
    gives exactly D(r,r'); a clone with extra per-load randomness raises the
    bound by its own spread; a clone with none lowers it. Reloads are paired by
    index, so each element is one plausible clone-vs-ref diff.
    """
    return [(r + c) / 2 for r, c in zip(ref_diffs, clone_diffs, strict=False)]


def envelope_verdict(slices: list[dict[str, Any]], *, requested: int | None = None) -> dict[str, Any]:
    """Aggregate containment of clone-vs-ref diffs in ref-vs-reload variation."""
    active: list[tuple[float, list[float]]] = []
    for row in slices:
        diffs = expected_spread(_reload_diffs(row), _clone_diffs(row))
        if diffs and row.get("diffFraction") is not None:
            clone = float(row["diffFraction"])
            if clone > ACTIVE_DIFF_FLOOR or max(diffs) > ACTIVE_DIFF_FLOOR:
                active.append((clone, diffs))
    block: dict[str, Any] = {
        "status": "unmeasurable", "sliceCount": len(slices), "activeSlices": len(active),
        "minActive": MIN_ENVELOPE_ACTIVE, "activeDiffFloor": ACTIVE_DIFF_FLOOR,
        "margin": {"absolute": NOISE_BOUND_DIFF_MARGIN, "relative": ENVELOPE_REL_MARGIN},
        "note": "range-consistent, not frame-equal, not a pass",
        "model": "clone-vs-ref judged against (ref-vs-ref + clone-vs-clone)/2 per paired reload",
    }
    if len(active) < MIN_ENVELOPE_ACTIVE:
        return block
    clone_vals = [c for c, _ in active]
    pooled = [d for _, ds in active for d in ds]
    samples = min(len(ds) for _, ds in active)
    quant: dict[str, Any] = {}
    contained = True
    for q in ENVELOPE_QUANTILES:
        cq, rq = _quantile(clone_vals, q), _quantile(pooled, q)
        limit = rq * (1 + ENVELOPE_REL_MARGIN) + NOISE_BOUND_DIFF_MARGIN
        quant[f"p{int(q * 100)}"] = {"clone": round(cq, 4), "expected": round(rq, 4), "limit": round(limit, 4)}
        contained = contained and cq <= limit
    beyond = sum(1 for c, ds in active
                 if c > max(ds) * (1 + ENVELOPE_REL_MARGIN) + NOISE_BOUND_DIFF_MARGIN)
    share_cap = min(EXCEED_SHARE_CAP, 2 / (samples + 1))
    exceed_share = beyond / len(active)
    block.update({
        "status": "envelope-consistent" if contained and exceed_share <= share_cap else "envelope-exceeded",
        "quantiles": quant, "reloadSamples": samples, "requestedReloads": requested,
        "exceedWorstReload": {"count": beyond, "share": round(exceed_share, 3), "maxShare": round(share_cap, 3)},
    })
    return block
