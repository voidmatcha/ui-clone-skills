"""Diagnostic repair proposals and paired remeasurement, separate from Fast QA."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from copy import deepcopy
from html.parser import HTMLParser
from math import isfinite, log
from statistics import median
from typing import Any

from .clone_regression import compare_runs
from .input_wheel import event_wheel_progress

Record = dict[str, Any]


def _on_capture_clock(frame: Record) -> bool:
    """Bound the whole screenshot interval, including API call and delivery."""
    for key in ("target", "start", "end"):
        value = frame.get(key)
        if isinstance(value, bool) or not isinstance(value, float | int):
            return False
        if value < 0 or (isinstance(value, float) and not isfinite(value)):
            return False
    target: float = frame["target"]
    start: float = frame["start"]
    end: float = frame["end"]
    # Leave 4 ms of early jitter. Require dispatch within one 60 Hz frame
    # and delivery within three, keeping the 100 and 190 ms windows disjoint.
    return (
        target - 4 <= start <= target + 17
        and start <= end <= target + 50
        and end - start <= 50
    )


def diagnose_frame(ref: Record, clone: Record) -> list[str]:
    """Return possible causes, without correcting the score or shifting frames."""
    clues: set[str] = set()
    if ref.get("fonts") != clone.get("fonts") or "loading" in (
        ref.get("fonts"),
        clone.get("fonts"),
    ):
        clues.add("font-loading")
    if ref.get("visibleText", "").split() != clone.get("visibleText", "").split():
        clues.add("content")
    if ref.get("broken") or clone.get("broken"):
        clues.add("asset")
    if ref.get("canvas") or clone.get("canvas"):
        clues.add("canvas-unverified")
    if ref.get("owner") != clone.get("owner"):
        clues.add("scroll-owner")
    if any(abs(ref.get(k, 0) - clone.get(k, 0)) > 2 for k in ("y", "ownerY")):
        clues.add("scroll-position")
    if (ref.get("target") is not None or clone.get("target") is not None) and (
        ref.get("target") != clone.get("target")
        or not _on_capture_clock(ref)
        or not _on_capture_clock(clone)
    ):
        clues.add("capture-clock")
    video, other = (x.get("media", []) for x in (ref, clone))
    if len(video) != len(other):
        clues.add("video-count")
    for (ready, t, stopped), (ready2, t2, stopped2) in zip(video, other):
        if min(ready, ready2) < 2 or stopped != stopped2:
            clues.add("video-playback")
        if abs(t - t2) > 0.05:
            clues.add("video-phase")
    left, right = (x.get("geometry", []) for x in (ref, clone))
    if [x["tag"] for x in left] != [x["tag"] for x in right]:
        clues.add("structure")
    if ref.get("h") != clone.get("h"):
        clues.add("layout")
    for a, b in zip(left, right):
        if a["tag"] != b["tag"]:
            continue
        if a.get("font") != b.get("font"):
            clues.add("font")
        if any(abs(a[k] - b[k]) > 1 for k in ("x", "y", "w", "h")):
            clues.add("layout")
        if (
            a.get("transform") != b.get("transform")
            or abs(float(a["opacity"]) - float(b["opacity"])) > 0.01
        ):
            clues.add("animation-state")
    return sorted(clues)


def progress_gap(left: Record, right: Record) -> dict[str, float] | None:
    """Minimum separation of *observed brackets*, never a fitted crossing time."""
    if left.get("reason") or right.get("reason"):
        return None
    result = {}
    for key in ("t50Ms", "t90Ms"):
        a, b = left.get(key, []), right.get(key, [])
        for pair in (a, b):
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(type(v) in (float, int) and isfinite(v) and v >= 0 for v in pair)
                or not 0 <= pair[1] - pair[0] <= 34
            ):
                return None
        result[key] = max(0.0, a[0] - b[1], b[0] - a[1])
    return result


def _fit_samples(
    wheel: Record, delta: int
) -> tuple[list[tuple[float, float]], float] | None:
    samples, events = wheel.get("samples"), wheel.get("events")
    if not isinstance(samples, list) or not isinstance(events, list):
        return None
    measured = event_wheel_progress(samples, events, delta=delta, duration_ms=1900)
    if measured["reason"]:
        return None
    origin, travel = measured["originPx"], measured["travelPx"]
    limit = wheel.get("maxY", -1)
    if (
        type(limit) not in (int, float)
        or not isfinite(limit)
        or limit <= origin + travel + 2
        or not 0.15 < travel / delta < 2
    ):
        return None
    delivery = events[0]["ms"]
    if any(p.get("ownerY", p["y"]) != p["y"] for p in samples):
        return None
    points = [
        (p["ms"] - delivery, (p["y"] - origin) / travel)
        for p in samples
        if p["ms"] >= delivery
    ]
    tail = [f for ms, f in points if ms + measured["deliveryMs"] >= 1500]
    if not tail or any(abs(1 - f) * travel > 1 for f in tail):
        return None
    return points, travel / delta


def _fit(wheel: Record, delta: int) -> tuple[float, float] | None:
    data = _fit_samples(wheel, delta)
    if data is None:
        return None
    points, scale = data
    # A single-exponential response has the same log slope on both halves.
    halves = []
    for lo, hi in ((0.14, 0.5), (0.5, 0.86)):
        span = [(ms, log(1 - f)) for ms, f in points if lo <= f <= hi]
        fits = [(tb - ta) / (a - b) for ta, a in span for tb, b in span if tb - ta >= 45 and a > b]
        if len(fits) < 2:
            return None
        halves.append(median(fits))
    if max(halves) > 1.2 * min(halves) or not 25 <= median(halves) <= 580:
        return None
    return median(halves), scale


def _independent_inputs(first: Record, second: Record, delta: int) -> bool:
    if type(delta) is not int or delta <= 0:
        return False
    # Callers check the digests against the raw visits. Renaming a copy is insufficient.
    receipts = []
    for arm in (first, second):
        if not isinstance(arm, dict):
            return False
        receipt = arm.get("receipt")
        if not isinstance(receipt, str) or not re.fullmatch("[0-9a-fA-F]{64}", receipt):
            return False
        receipts.append(receipt.lower())
    return receipts[0] != receipts[1] and not (
        first.get("events") == second.get("events")
        and first.get("samples") == second.get("samples")
    )


def wheel_proposal(first: Record, second: Record, delta: int = 640) -> Record | None:
    """Suggest damping only for two independent, complete, unclamped pixel inputs."""
    if not _independent_inputs(first, second, delta):
        return None
    a, b = _fit(first, delta), _fit(second, delta)
    if a is None or b is None or abs(a[1] - b[1]) * delta > 2:
        return None
    if max(a[0], b[0]) > min(a[0], b[0]) * 1.15:
        return None
    return {"tau": round((a[0] + b[0]) / 2), "wheelScale": (a[1] + b[1]) / 2}


def _linear_fit(wheel: Record, delta: int) -> tuple[float, float] | None:
    data = _fit_samples(wheel, delta)
    if data is None:
        return None
    points, scale = data
    # Fit time as a function of travel. Validate both ends, including samples
    # outside the fit window. A jump, long flat lead-in or eased tail must fail.
    ramp = [(ms, f) for ms, f in points if 0.08 <= f <= 0.92]
    if len(ramp) < 10 or ramp[-1][1] - ramp[0][1] < 0.7:
        return None
    center = sum(f for _, f in ramp) / len(ramp)
    duration = sum((f - center) * t for t, f in ramp) / sum((f - center) ** 2 for _, f in ramp)
    phase = median(t - f * duration for t, f in ramp)
    if not 120 <= duration <= 1200 or abs(phase) > 34:
        return None
    if any(abs(f - max(0, min(1, (t - phase) / duration))) > 0.03 for t, f in points):
        return None
    return duration, scale


def linear_wheel_proposal(first: Record, second: Record, delta: int = 640) -> Record | None:
    """Propose a constant-velocity duration. Never shift comparison timestamps."""
    if not _independent_inputs(first, second, delta):
        return None
    a, b = _linear_fit(first, delta), _linear_fit(second, delta)
    if a is None or b is None or abs(a[1] - b[1]) * delta > 2:
        return None
    if abs(a[0] - b[0]) > min(17, 0.05 * min(a[0], b[0])):
        return None
    return {"durationMs": round((a[0] + b[0]) / 2), "wheelScale": (a[1] + b[1]) / 2}


def repair_cycle(
    baseline: Record,
    proposals: Iterable[str],
    measure: Callable[[str], Record],
    *,
    limit: int = 3,
) -> Record:
    """Retain every decision. A measured challenger can only replace a clean incumbent."""
    incumbent = deepcopy(baseline)
    seen = {str(baseline.get("build")).lower()}
    attempts: list[Record] = []
    for name in proposals:
        if len(attempts) >= limit:
            break
        candidate = deepcopy(measure(name))
        review = compare_runs(incumbent, candidate)
        previous, build = incumbent.get("build"), candidate.get("build")
        if isinstance(build, str) and build.lower() in seen:
            review["decision"] = "HOLD"
            review["reasons"].append("reused-build")
            review["summary"]["held"] = True
        if isinstance(build, str):
            seen.add(build.lower())
        if review["decision"] == "IMPROVED":
            incumbent = candidate
        attempts.append({"proposal": name, "previous": previous, "build": build, **review})
    return {"attempts": attempts, "retained": incumbent.get("build"), "acceptanceEligible": False}


class _Layers(HTMLParser):
    def __init__(self, marker: str) -> None:
        super().__init__()
        self.marker = marker
        self.found: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if self.marker in values:
            self.found.append((tag, values.get("id") or ""))


def check_startup_layers(prior: str, output: str, *, marker: str = "data-lab-retire") -> list[str]:
    """Compare an implementation's startup-layer inventory before serving a repair.

    Use the local build's marker (not a selector inferred from the live host).
    Ignore durations and script/comment text. Keep multiplicity and paint order.
    """
    if (
        not marker.startswith("data-")
        or marker != marker.lower()
        or any(ch.isspace() for ch in marker)
    ):
        raise ValueError("Expected a lowercase data attribute")
    layers = []
    for markup in (prior, output):
        parser = _Layers(marker)
        parser.feed(markup)
        parser.close()
        layers.append(parser.found)
    return [] if layers[0] == layers[1] else ["startup-layer-inventory-changed"]


RETURN_STEPS = tuple(
    f"{cycle}-{step}"
    for cycle in ("initial", "return")
    for step in ("hover-in", "hover-leave", "wheel-short", "wheel-fast", "pause", "wheel-reverse")
)


def _reload_observed(probe: Record) -> bool:
    """A synthesized document or failed runtime can change both geometry and input."""
    nav = probe.get("navigation")
    return (
        isinstance(nav, dict)
        and nav.get("transport") == "chromium-native"
        and nav.get("blocked") == []
        and nav.get("failedResources") == []
    )


def interaction_responses(probe: Record) -> dict[str, Record]:
    """Summarize the actual effect separately from trusted event delivery.

    Keep forward inertia during a reverse command. The response at the observed
    deadline is evidence, not an inference about eventual direction.
    """
    result: dict[str, Record] = {}
    for cycle in probe.get("cycles", []):
        unresolved = cycle["name"] == "return" and not _reload_observed(probe)
        for step in cycle["steps"]:
            identity = f"{cycle['name']}-{step['name']}"
            if identity in result:
                raise ValueError("Repeated probe step identity")
            start, end = step["before"], step["after"]
            earlier = {x["owner"]: x["y"] for x in start["scrollOwners"]}
            later = {x["owner"]: x["y"] for x in end["scrollOwners"]}
            if len(earlier) != len(start["scrollOwners"]) or len(later) != len(end["scrollOwners"]):
                raise ValueError("Ambiguous scroll owner")
            movement = []
            for name in sorted(earlier.keys() & later.keys()):
                delta = later[name] - earlier[name]
                if not isfinite(delta):
                    raise ValueError("Invalid scroll position")
                if abs(delta) > 1:
                    movement.append({"owner": name, "pixels": delta})
            keys = (
                "hover",
                "visibility",
                "opacity",
                "transform",
                "backgroundColor",
                "ariaExpanded",
            )
            target = start["target"].get("found") and end["target"].get("found")
            action = step.get("action", {})
            result[identity] = {
                "input": {k: action.get(k) for k in ("type", "deltaY", "count", "durationMs")},
                "movement": movement,
                "ownerChange": earlier.keys() != later.keys(),
                "unresolvedReload": unresolved,
                "targetChanges": [k for k in keys if start["target"].get(k) != end["target"].get(k)]
                if target
                else None,
                "elapsedMs": end["at"] - start["at"],
            }
    return result


def response_differences(
    first: dict[str, Record], second: dict[str, Record], candidate: dict[str, Record],
    *, expected_steps: Iterable[str] = (),
) -> list[str]:
    """Flag divergent response signatures without equating similar effects with parity."""

    def signature(row: Record) -> tuple[Any, ...]:
        return (
            [(entry["owner"], entry["pixels"] > 0) for entry in row["movement"]],
            row["targetChanges"],
        )

    issues = []
    expected = tuple(expected_steps)
    if expected and any(
        set(arm) == set(expected) and tuple(arm) != expected for arm in (first, second, candidate)
    ):
        issues.append("different-step-order")
    for key in sorted(first.keys() | second.keys() | candidate.keys() | set(expected)):
        if key not in first or key not in second or key not in candidate:
            issues.append(f"missing-step:{key}")
            continue
        if expected and key not in expected:
            issues.append(f"unexpected-step:{key}")
        if first[key].get("input") != second[key].get("input") or (
            first[key].get("input") != candidate[key].get("input")
        ):
            issues.append(f"different-input:{key}")
        if any(arm[key].get("unresolvedReload") for arm in (first, second, candidate)):
            issues.append(f"unresolved-reload:{key}")
            continue
        if any(
            r["ownerChange"] or r["targetChanges"] is None
            for r in (first[key], second[key], candidate[key])
        ):
            issues.append(f"unresolved-subject:{key}")
        elif signature(first[key]) != signature(second[key]):
            issues.append(f"variable-reference:{key}")
        elif signature(first[key]) != signature(candidate[key]):
            issues.append(f"different-response:{key}")
    return issues or ([] if first else ["empty-probe"])


def reload_differences(first: Record, second: Record, candidate: Record) -> list[str]:
    """Check restoration and final viewport separately, even when hover was blocked."""

    def positions(probe: Record) -> tuple[tuple[float, float] | None, ...]:
        cycles = [c for c in probe.get("cycles", []) if c.get("name") == "return"]
        if len(cycles) != 1 or not _reload_observed(probe):
            return None, None
        cycle = cycles[0]
        start = cycle.get("navigation") or {}
        steps = cycle.get("steps", [])
        last = steps[-1] if steps and steps[-1].get("name") == "wheel-reverse" else {}
        end = last.get("after", {}).get("navigation") or {}

        def offset(nav: Record) -> tuple[float, float] | None:
            if nav.get("type") != "reload" or nav.get("timeOrigin") != start.get("timeOrigin"):
                return None
            if not all(
                type(nav.get(k)) in (int, float) and isfinite(nav[k])
                for k in ("timeOrigin", "x", "y")
            ):
                return None
            return nav["x"], nav["y"]

        return offset(start), offset(end)

    issues = []
    for name, a, b, c in zip(
        ("restored-position", "after-reverse"),
        positions(first), positions(second), positions(candidate), strict=True,
    ):
        if a is None or b is None or c is None:
            issues.append(f"unresolved-reload:{name}")
        elif a != b:
            issues.append(f"variable-reference:{name}")
        elif a != c:
            issues.append(f"different-reload:{name}")
    return issues
