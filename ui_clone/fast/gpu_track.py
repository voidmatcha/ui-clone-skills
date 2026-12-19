"""Per-surface GPU reconstruction plans and scoped evidence diagnostics.

The existing QA verdict remains authoritative. A live context and matching
stationary palette describe a sample, while GPU input and scroll fidelity
require additional observations.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, TypeGuard

LIVE_CONTEXTS = frozenset({"WEBGL1", "WEBGL2", "WEBGPU"})
RASTER_CONTEXTS = frozenset({"2D", "VIDEO", "CANVAS2D"})


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> TypeGuard[int | float]:
    return type(value) in (int, float) and math.isfinite(value)


def _rect(value: Any) -> dict[str, float] | None:
    raw = _dict(value)
    if not all(_number(raw.get(k)) for k in ("x", "y", "width", "height")):
        return None
    if raw["width"] <= 0 or raw["height"] <= 0:
        return None
    return {k: float(raw[k]) for k in ("x", "y", "width", "height")}


def _positions(surface: dict[str, Any], rect: dict[str, float] | None) -> list[float]:
    if rect is None:
        return []
    span = _dict(surface.get("range"))
    if surface.get("fixed") is True:
        if not all(_number(span.get(k)) for k in ("top", "bottom")):
            return []
        start = max(0.0, float(span["top"]))
        end = float(span["bottom"]) - rect["height"]
        if end < start:
            return []
        return sorted(set((start, (start + end) / 2, end)))
    return [max(0.0, rect["y"] - 150)]


def _frame_count(value: Any) -> int | None:
    return value if type(value) is int and value >= 2 else None


def _surface_plan(surface: dict[str, Any], index: int, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    selector = surface.get("selector")
    kind = surface.get("contextType")
    kind = kind if isinstance(kind, str) else "unknown"
    context_required = kind in LIVE_CONTEXTS
    driver = surface.get("driver") if isinstance(surface.get("driver"), str) else "unknown"
    rect = _rect(surface.get("bbox"))
    issues: list[str] = []
    matched = [r for r in candidates if type(r.get("surfaceIndex")) is int and r["surfaceIndex"] == index
               and isinstance(selector, str) and r.get("selector") == selector]
    result = matched[0] if len(matched) == 1 else {}
    if not isinstance(selector, str) or not selector:
        issues.append("reference selector missing")
    if rect is None:
        issues.append("reference surface geometry missing or invalid")
    if len(matched) != 1:
        issues.append("surface QA result missing" if not matched else "surface QA result ambiguous")
    source_verdict = result.get("verdict", "unknown")
    if source_verdict not in {"pass", "fail", "incomplete", "skip"}:
        source_verdict = "unknown"
    runtime: dict[str, Any] = {"required": context_required, "status": "unknown"}
    if context_required:
        live = result.get("implLive")
        runtime["status"] = "pass" if live is True else "fail" if live is False else "unknown"
        if live is not True:
            issues.append("rebuild a live implementation renderer" if live is False
                          else "implementation context was not measured")
    else:
        runtime["status"] = "not-required" if kind in RASTER_CONTEXTS else "unknown"
    summaries = _dict(result.get("motionSummaries"))
    ref, impl = _dict(summaries.get("ref")), _dict(summaries.get("impl"))
    contexts = _dict(result.get("samplingContext"))
    visible = all(_dict(contexts.get(side)).get("visibility") == "visible-at-boundaries" for side in ("ref", "impl"))
    counts = [_frame_count(s.get("frameCount")) for s in (ref, impl)]
    sampled = bool(all(counts) and visible)
    sample_status = source_verdict if sampled and source_verdict in {"pass", "fail"} else "unknown"
    if not sampled:
        issues.append("paired visible frame sampling incomplete")
    if ref.get("animates") is False:
        issues.append("stationary reference sample does not establish response to input")
    requested_positions = _positions(surface, rect)
    if surface.get("fixed") is True and not requested_positions:
        issues.append("fixed surface visibility interval invalid or missing")
    observed = result.get("captureScrollY")
    capture_position = float(observed) if _number(observed) and observed >= 0 else None
    steps = ["capture the visible bounds and compositing with surrounding DOM"]
    if context_required:
        steps += ["extract shader programs, textures and uniforms from the reference renderer",
                  "rebuild camera, geometry, materials and resize behavior using local implementation code"]
        if driver == "three":
            steps.append("recover Three.js scene, camera, renderer pixel ratio and material configuration")
    elif kind == "VIDEO":
        steps.append("recover the video asset, playback state and its visible DOM composition")
    elif kind in {"2D", "CANVAS2D"}:
        steps.append("recover Canvas 2D draw commands, assets and device pixel ratio")
    else:
        steps.append("identify the context and drawing mechanism before choosing a renderer")
    steps += ["sample the planned visible positions on the forward and return path",
              "repeat trusted wheel and pointer input against the reference and local renderer",
              "compare synchronized visible pixels and retain reference repeat variability"]
    return {"surfaceIndex": index, "id": surface.get("id"), "selector": selector,
            "track": "gpu" if context_required else "media" if kind == "VIDEO" else "canvas",
            "contextType": kind, "driver": driver, "referenceBounds": rect,
            "scope": "surface-sample", "sourceVerdict": source_verdict,
            "sourceReason": result.get("reason"), "artifactDir": result.get("artifactDir"),
            "runtimeContext": runtime,
            "sampledMotion": {"status": sample_status, "referenceFrameCount": counts[0],
                              "implementationFrameCount": counts[1], "visibleAtBoundaries": visible,
                              "referenceAnimates": ref.get("animates"), "implementationAnimates": impl.get("animates"),
                              "scope": "palette-and-motion-character"},
            "pixelFidelity": {"status": "unknown", "reason": "surface pixel identity was not evaluated by this diagnostic"},
            "inputResponse": {"status": "unknown", "reason": "trusted input trajectory evidence is required"},
            "scrollTrajectory": {"status": "unknown", "plannedOffsets": requested_positions,
                                 "observedCaptureOffset": capture_position, "requiresReturn": True},
            "reconstructionSteps": steps, "issues": issues}


def build_track(recon: dict[str, Any] | None, report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build reconstruction guidance from reference surfaces and exact QA identities.

    No scores or acceptance fields are modified. Historical input remains
    historical. Missing, reordered or duplicate QA results never gain credit
    through an index-only match.
    """
    raw = _dict(recon).get("gpuSurfaces")
    results = _dict(report).get("gpu")
    candidates = [row for row in results if isinstance(row, dict)] if isinstance(results, list) else []
    rows = [_surface_plan(_dict(surface), index, candidates) for index, surface in enumerate(raw)] \
        if isinstance(raw, list) else []
    expected = {(i, r.get("selector")) for i, r in enumerate(raw or []) if isinstance(r, dict)
                and isinstance(r.get("selector"), str)} if isinstance(raw, list) else set()
    unassigned = [r for r in candidates if type(r.get("surfaceIndex")) is not int
                  or not isinstance(r.get("selector"), str)
                  or (r["surfaceIndex"], r["selector"]) not in expected]
    return {"schemaVersion": 1, "informationalOnly": True, "wholeCloneCertified": False,
            "scope": "GPU reconstruction and existing surface sample diagnostics",
            "inventoryStatus": "recorded" if isinstance(raw, list) else "unknown",
            "surfaceCount": len(rows), "surfaces": rows,
            "unassignedResultCount": len(unassigned),
            "counts": {k: sum(row["sourceVerdict"] == k for row in rows)
                       for k in ("pass", "fail", "incomplete", "skip", "unknown")}}


def markdown(track: dict[str, Any]) -> list[str]:
    """Render measured GPU dimensions without assigning a whole-site verdict."""
    rows = track.get("surfaces", [])
    lines = ["## GPU reconstruction", "",
             "Each surface keeps its context, sampled motion, pixels and input evidence separately. "
             "Palette and motion character do not certify surface pixel fidelity.", ""]
    if not rows:
        lines.append("No GPU surface inventory was recorded." if track.get("inventoryStatus") == "unknown"
                     else "The recorded inventory contains no GPU surfaces.")
    for row in rows:
        lines.append(f"- Surface {row['surfaceIndex']} `{row['selector']}` uses {row['contextType']} "
                     f"with driver {row['driver']}. Existing sample verdict {row['sourceVerdict']}.")
        lines.append(f"  - Runtime context {row['runtimeContext']['status']}, "
                     f"sampled motion {row['sampledMotion']['status']}, pixels unknown, input response unknown.")
        lines.append(f"  - Forward and return capture offsets {row['scrollTrajectory']['plannedOffsets']} CSS px.")
        lines.extend(f"  - {issue}." for issue in row["issues"])
        lines.extend(f"  - Next step {step}." for step in row["reconstructionSteps"])
    if track.get("unassignedResultCount"):
        lines.append(f"Unassigned QA results {track['unassignedResultCount']}.")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recon", required=True, type=Path)
    parser.add_argument("--qa", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    summary = args.out.with_suffix(".md")
    if args.out.suffix.lower() != ".json":
        parser.error("--out must name a new .json file")
    if any(path.exists() or path.is_symlink() for path in (args.out, summary)):
        parser.error("Choose unused JSON and Markdown paths to preserve existing evidence")
    recon = json.loads(args.recon.read_text())
    report = json.loads(args.qa.read_text()) if args.qa else None
    if not isinstance(recon, dict) or report is not None and not isinstance(report, dict):
        parser.error("reference and QA inputs must be JSON objects")
    track = build_track(recon, report)
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf-8") as output:
        output.write(json.dumps(track, indent=2, allow_nan=False) + "\n")
    with summary.open("x", encoding="utf-8") as report_file:
        report_file.write("\n".join(markdown(track)) + "\n")
    print(f"GPU plan written for {track['surfaceCount']} surfaces")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
