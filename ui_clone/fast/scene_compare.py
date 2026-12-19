"""Compare ordered WebGL observations without using local GPU handles as identities."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

Row = dict[str, Any]
Basis = tuple[float, ...]
Groups = dict[str, list[Basis | None]]


def _load(path: Path) -> Row:
    if path.stat().st_size > 192 * 1024 * 1024:
        raise ValueError("Trace exceeds 192 MiB")
    raw = path.read_bytes()
    data = json.loads(raw)
    if (
        not isinstance(data, dict)
        or data.get("schemaVersion") != 1
        or data.get("status") != "OBSERVATION_ONLY"
        or data.get("acceptanceEligible") is not False
        or not isinstance(data.get("phases"), list)
        or not 1 <= len(data["phases"]) <= 16
    ):
        raise ValueError("Expected a bounded scene-trace.json")
    data["sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def _number(x: Any) -> bool:
    return type(x) in (int, float) and math.isfinite(x)


def _matrix(pool: list[Row], refs: list[int], name: str) -> tuple[float, ...] | None:
    if any(type(i) is not int or not 0 <= i < len(pool) for i in refs):
        raise ValueError("Invalid draw matrix reference")
    matches = [pool[i] for i in refs if pool[i]["name"] == name]
    if len(matches) != 1:
        return None
    m = matches[0]
    values = m["values"]
    if (
        m["dimension"] != 4
        or m["transpose"] is not False
        or len(values) != 16
        or not all(map(_number, values))
    ):
        return None
    return tuple(values)


def _rotation(matrix: Basis) -> Basis | None:
    """Remove translation and positive scale. Shear/reflection have no rigid basis here."""
    if matrix[3::4] != (0, 0, 0, 1):
        return None
    columns: list[float] = []
    for start in (0, 4, 8):
        col = matrix[start : start + 3]
        length = math.hypot(*col)
        if not math.isfinite(length) or length < 1e-9:
            return None
        columns.extend(v / length for v in col)
    a, b, c, d, e, f, g, h, i = columns
    cross = (b * f - c * e, c * d - a * f, a * e - b * d)
    if abs(a * d + b * e + c * f) > 1e-5 or math.dist(cross, (g, h, i)) > 1e-5:
        return None
    return tuple(columns)


def _majority(group: list[Basis | None]) -> tuple[Basis | None, int]:
    # Quantize only for grouping. Keep the first unrounded basis in that group.
    counts: Counter[Basis] = Counter()
    first: dict[Basis, Basis] = {}
    for basis in group:
        if basis is not None:
            key = tuple(round(x, 5) for x in basis)
            first.setdefault(key, basis)
            counts[key] += 1
    if not counts:
        return None, 0
    key, n = counts.most_common(1)[0]
    return (first[key] if n * 2 > len(group) else None), n


def _angles(left: Groups, right: Groups) -> Row:
    result: Row = {}
    for key in sorted(left.keys() | right.keys()):
        one, two = left.get(key, []), right.get(key, [])
        a, n = _majority(one)
        b, m = _majority(two)
        angle = None
        if a and b:
            cosine = (sum(x * y for x, y in zip(a, b)) - 1) / 2
            angle = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
        result[key] = dict(
            degrees=angle, leftSupport=n, leftTotal=len(one), rightSupport=m, rightTotal=len(two)
        )
    return result


def _phase(phase: Row) -> Row:
    """Check actual scroll and the full transform chain at each sampled draw."""
    context, canvas = phase["context"], phase["canvas"]
    issues = list(phase["issues"]) + list(phase["observerIssues"])
    if any(
        not _number(y) or abs(y - phase["requestedScroll"]) > 2
        for y in [phase["scrollStart"], phase["scrollEnd"]]
    ):
        issues.append("Scroll did not settle at the requested position")
    view = context.get("viewport")
    if (
        not isinstance(view, list)
        or len(view) != 4
        or not all(map(_number, view))
        or min(view[2:]) <= 0
        or context.get("kind") not in ("webgl", "webgl2", "experimental-webgl")
    ):
        issues.append("Missing WebGL viewport or context")
    draws = phase["drawSamples"]
    if not draws or not len(draws) <= phase["drawCount"] or len(draws) > 4000:
        issues.append("Missing or inconsistent draw inventory")
    projections: set[tuple[float, ...]] = set()
    poses: dict[int, Counter[tuple[float, ...]]] = {}
    groups: dict[int, Groups] = {}
    command_counts: Counter[str] = Counter()
    missing = 0
    for draw in draws:
        if draw.get("viewport") != view:
            issues.append("Multiple or missing draw viewports")
        model = _matrix(phase["matrices"], draw["matrices"], "modelViewMatrix")
        projection = _matrix(phase["matrices"], draw["matrices"], "projectionMatrix")
        if model is None or projection is None:
            missing += 1
            continue
        geometry = draw["geometry"]
        method, args = geometry["method"], geometry["args"]
        count = args[2] if "Arrays" in method else args[1]
        signature = f"{method}:{args[0]}:{count}"
        frame = groups.setdefault(draw["frame"], {})
        frame.setdefault(signature, []).append(_rotation(model))
        command_counts[geometry["method"]] += 1
        projections.add(projection)
        poses.setdefault(draw["frame"], Counter())[model] += 1
    if missing:
        issues.append("Incomplete projection or model-view evidence")
    if list(poses) != phase["sampledFrames"] or not poses:
        issues.append("Incomplete frame inventory")
    projection = next(iter(projections)) if len(projections) == 1 else None
    if projection is None:
        issues.append("A single projection could not be established")
    fov = None
    if (
        projection
        and projection[11] == -1
        and projection[15] == 0
        and projection[5] > 0
        and projection[9] == 0
    ):
        fov = math.degrees(2 * math.atan(1 / projection[5]))
    rect = canvas["rect"]
    return dict(
        label=phase["label"],
        y=phase["requestedScroll"],
        actualY=phase["scrollEnd"],
        context=context.get("kind"),
        attributes=context["attributes"],
        viewport=view,
        backing=[canvas["width"], canvas["height"]],
        rect=[rect[k] for k in ("x", "y", "width", "height")],
        drawCount=phase["drawCount"],
        sampledDraws=len(draws),
        missingMatrices=missing,
        commandCounts=command_counts,
        frames=[sum(counter.values()) for counter in poses.values()],
        projection=projection,
        verticalFovDegrees=fov,
        issues=sorted(set(issues)),
        _poses=list(poses.values()),
        _groups=list(groups.values()),
    )


def _pair(left: Row, right: Row, limits: list[str]) -> Row:
    issues = [*limits, *left["issues"], *right["issues"]]
    for key in ["label", "y", "context", "backing", "viewport", "rect"]:
        if left[key] != right[key]:
            issues.append("Different " + key)
    if len(left["_poses"]) != len(right["_poses"]):
        issues.append("Sampled frame count differs")
    attrs = sorted(
        k
        for k in left["attributes"].keys() | right["attributes"].keys()
        if left["attributes"].get(k) != right["attributes"].get(k)
    )
    a, b = left["verticalFovDegrees"], right["verticalFovDegrees"]
    result: Row = dict(
        issues=sorted(set(issues)),
        contextAttributeDifferences=attrs,
        fovDeltaDegrees=None,
        maxProjectionDelta=None,
        frames=[],
    )
    if issues:
        return result
    result["maxProjectionDelta"] = max(
        abs(x - y) for x, y in zip(left["projection"], right["projection"])
    )
    if a is not None and b is not None:
        result["fovDeltaDegrees"] = b - a
    for idx, (one, two) in enumerate(zip(left["_poses"], right["_poses"])):
        # Draw submission order and GL object handles vary between contexts.
        # Multiset overlap preserves duplicate transforms, including repeated faces.
        result["frames"].append(
            dict(
                sample=idx,
                leftDraws=sum(one.values()),
                rightDraws=sum(two.values()),
                exactModelViewDraws=sum((one & two).values()),
                uniqueLeft=len(one),
                uniqueRight=len(two),
                orientationDeltas=_angles(left["_groups"][idx], right["_groups"][idx]),
            )
        )
    return result


def compare_scenes(reference: Path, implementation: Path, repeat: Path | None = None) -> Row:
    traces = {"reference": _load(reference), "implementation": _load(implementation)}
    pairs = [("reference", "implementation")]
    if repeat:
        traces["repeat"] = _load(repeat)
        pairs.extend([("repeat", "implementation"), ("reference", "repeat")])
    rows: list[Row] = []
    for index in range(max(len(t["phases"]) for t in traces.values())):
        arms = {
            key: _phase(t["phases"][index]) for key, t in traces.items() if index < len(t["phases"])
        }
        comparisons: Row = {}
        for left, right in pairs:
            key = left + ":" + right
            if left not in arms or right not in arms:
                comparisons[key] = dict(issues=["Missing corresponding phase"], frames=[])
                continue
            limits = []
            for k in ["selector", "viewport", "observerSha256", "playwrightVersion", "timing"]:
                if not traces[left].get(k) or traces[left].get(k) != traces[right].get(k):
                    limits.append("Missing or different " + k)
            timing = traces[left].get("timing")
            if not isinstance(timing, dict) or any(
                type(timing.get(key)) is not int or not low <= timing[key] <= high
                for key, low, high in (
                    ("initialWaitMs", 0, 20000),
                    ("settleMs", 0, 5000),
                    ("sampleMs", 100, 2000),
                )
            ):
                limits.append("Invalid visit timing")
            if traces[left]["errors"] or traces[right]["errors"]:
                limits.append("Browser errors recorded")
            comparisons[key] = _pair(arms[left], arms[right], limits)
        for sample in arms.values():
            del sample["_poses"]
            del sample["_groups"]
        rows.append(dict(index=index, observations=arms, comparisons=comparisons))
    measured = sum(not r["comparisons"]["reference:implementation"]["issues"] for r in rows)
    return dict(
        schemaVersion=1,
        scope="Ordered scene diagnostics",
        acceptanceEligible=False,
        wholeCloneCertified=False,
        measured=measured,
        requested=len(rows),
        phases=rows,
        sources={
            k: {
                field: t.get(field)
                for field in (
                    "sha256",
                    "selector",
                    "viewport",
                    "timing",
                    "observerSha256",
                    "playwrightVersion",
                )
            }
            for k, t in traces.items()
        },
        limitations=[
            "Frame indices are visit-local. Phases can differ in animation time.",
            "Model-view overlap does not identify meshes, material, occlusion or presentation.",
            "Projection differences and context attributes must be inspected separately.",
            "Angles compare strict majority model-view rotations by method, mode and vertex/index count. Missing or ambiguous groups have null angles. These angles cannot isolate camera motion.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("implementation", type=Path)
    parser.add_argument("--repeat", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = compare_scenes(args.reference, args.implementation, args.repeat)
        encoded = json.dumps(result, indent=2, allow_nan=False)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
    except (
        ValueError,
        TypeError,
        OSError,
        KeyError,
        AttributeError,
        OverflowError,
        IndexError,
    ) as exc:
        parser.error(str(exc))
    print("Scene observations compared", result["measured"], "of", result["requested"])
    return 0 if result["measured"] == result["requested"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
