"""Audit captured browser frames and compare fixed raw and readiness timelines."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from bisect import bisect_left
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Any, TypeGuard

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity


def _number(value: Any) -> TypeGuard[int | float]:
    return type(value) in (int, float) and math.isfinite(value)


def _anchor(value: Any) -> list[float] | None:
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(_number(v) and v >= 0 for v in value)
        and value[0] <= value[1]
    ):
        return [float(value[0]), float(value[1])]
    return None


def _event_anchor(report: dict[str, Any], observed: dict[str, Any]) -> dict[str, Any]:
    """An optional onset clock requires one trusted, unique native start event."""
    target = observed.get("eventTarget")
    errors: list[str] = []
    anchor = None
    interval = None
    if (
        not isinstance(target, dict)
        or set(target)
        not in ({"selector", "kind", "name"}, {"selector", "kind", "name", "pseudoElement"})
        or ("pseudoElement" in target and target["pseudoElement"] not in ("::before", "::after"))
        or not all(
            isinstance(target.get(k), str) and target[k] for k in ("selector", "kind", "name")
        )
        or target.get("kind") not in ("animationstart", "transitionstart")
    ):
        errors.append("event target absent or malformed")
    elif report.get("eventTarget") != target:
        errors.append("indexed event target differs from observation")
    else:
        observation = observed.get("observation")
        events = observation.get("events") if isinstance(observation, dict) else None
        if not isinstance(events, list) or len(events) != 1 or not isinstance(events[0], dict):
            errors.append("expected one native event; missing or repeated events")
        else:
            event = events[0]
            if any(event.get(k) != target[k] for k in ("selector", "kind", "name")):
                errors.append("native event target identity differs")
            if event.get("isTrusted") is not True:
                errors.append("native event is not trusted")
            if type(event.get("matchCount")) is not int or event["matchCount"] != 1:
                errors.append("native event target is ambiguous")
            if not _number(event.get("elapsedMs")) or event["elapsedMs"] != 0:
                errors.append("native event onset is only a lower bound")
            if event.get("pseudoElement") != target.get("pseudoElement", ""):
                errors.append(
                    "native event pseudo element differs from explicitly requested target"
                )
            at, delivered = event.get("atMs"), event.get("observedMs")
            if (
                not _number(at)
                or not _number(delivered)
                or not 0 <= at <= delivered <= report["durationMs"]
            ):
                errors.append("native event clock is missing or outside capture window")
            if not errors and _number(at) and _number(delivered):
                anchor = [float(at), float(at)]
                interval = [float(at), float(delivered)]
    if report.get("anchors", {}).get("event") != anchor:
        errors.append("indexed event anchor differs from native observation")
    return dict(
        anchor=None if errors else anchor,
        interval=None if errors else interval,
        target=target,
        issues=errors,
    )


def _raw_provenance(directory: Path, report: dict[str, Any]) -> list[str]:
    """Bind the analysis index to the full retained native recorder inventory."""
    errors: list[str] = []
    if any(
        (directory / name).is_symlink()
        for name in ("manifest.json", "receipt.json", "frames.jsonl", "observation.json")
    ):
        raise ValueError("Provenance files must not be symlinks")
    receipt_bytes = (directory / "receipt.json").read_bytes()
    raw_bytes = (directory / "frames.jsonl").read_bytes()
    if max(len(receipt_bytes), len(raw_bytes)) > 32 * 1024 * 1024:
        raise ValueError("Raw provenance exceeds byte limit")
    receipt = json.loads(receipt_bytes)
    rows = [json.loads(line) for line in raw_bytes.splitlines() if line.strip()]
    if (
        len(rows) > 10000
        or not isinstance(receipt, dict)
        or any(not isinstance(r, dict) for r in rows)
    ):
        raise ValueError("Invalid raw provenance structure")
    report["_provenanceHashes"] = {
        "receipt": hashlib.sha256(receipt_bytes).hexdigest(),
        "frames": hashlib.sha256(raw_bytes).hexdigest(),
    }
    if (
        type(receipt.get("schemaVersion")) is not int
        or receipt.get("schemaVersion") != 1
        or receipt.get("kind") != "cdp-png-diagnostic"
        or receipt.get("status") != "captured"
        or receipt.get("stopReason") != "stop-file"
        or receipt.get("error") is not None
        or receipt.get("validForCanonicalComparison") is not False
    ):
        errors.append("invalid raw capture status or diagnostic flags")
    if (
        any(
            type(receipt.get(k)) is not int or receipt[k] != len(rows)
            for k in ("receivedFrames", "retainedFrames", "acknowledgedFrames")
        )
        or type(report.get("rawFrames")) is not int
        or report.get("rawFrames") != len(rows)
    ):
        errors.append("raw capture counts disagree")
    if (
        report.get("acceptanceEligible") is not False
        or report.get("wholeCloneCertified") is not False
        or type(report.get("syntheticFrames")) is not int
        or report.get("syntheticFrames") != 0
    ):
        errors.append("required diagnostic flags missing or invalid")
    if report.get("requestedFps") != 60:
        errors.append("native capture target frame rate differs")
    if report.get("format") != "png":
        errors.append("native recorder must retain PNG bytes")
    stamps = []
    for key in (
        "started",
        "startCommand",
        "startAcknowledged",
        "ready",
        "stopRequested",
        "stopAcknowledged",
        "finished",
    ):
        stamp = receipt.get(key)
        if not isinstance(stamp, dict) or not _number(stamp.get("monotonicMs")):
            raise ValueError("Missing recorder clock: " + key)
        stamps.append(stamp["monotonicMs"])
    if stamps != sorted(stamps):
        errors.append("recorder lifecycle clocks are out of order")
    navigations = receipt.get("navigationEvents")
    if not isinstance(navigations, list) or len(navigations) != 1:
        raise ValueError("Expected one raw navigation fence")
    fence = navigations[0].get("monotonicMs")
    if not _number(fence) or not stamps[3] <= fence <= stamps[4]:
        raise ValueError("Invalid raw navigation fence")
    duration, origin = report["durationMs"], report["timeOriginMs"]
    anchors = report.get("anchors")
    if not isinstance(anchors, dict):
        raise ValueError("Missing anchors")
    paint = _anchor(anchors.get("firstPaint"))
    if (
        paint is None
        or paint[0] != paint[1]
        or not 0 < paint[0] <= duration
        or anchors.get("navigation") != [0, 0]
    ):
        raise ValueError("Invalid paint or navigation anchor")
    clocks = report.get("clocks")
    if not isinstance(clocks, dict):
        raise ValueError("Missing document clocks")
    start, end = clocks.get("start"), clocks.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict):
        raise ValueError("Incomplete document clock")
    for clock in (start, end):
        if not isinstance(clock, dict) or any(
            not _number(clock.get(k)) for k in ("origin", "now", "wall", "dcl")
        ):
            raise ValueError("Incomplete document clock")
        if (
            clock["origin"] != origin
            or clock["visible"] != "visible"
            or clock["url"] != report.get("documentUrl")
            or abs(clock["wall"] - origin - clock["now"]) > 10
        ):
            errors.append("document clock identity or visibility mismatch")
    if (
        not isinstance(start, dict)
        or not isinstance(end, dict)
        or end["now"] < duration
        or end["now"] < start["now"]
        or not _number(end.get("fcp"))
        or not 0 < paint[0] <= end["fcp"] <= end["now"]
        or start["fcp"] not in (None, end["fcp"])
        or not 0 < start["dcl"] == end["dcl"] <= end["now"]
    ):
        errors.append("document lifecycle timing disagreement")
    if navigations[0].get("frame", {}).get("url") != report.get("documentUrl"):
        errors.append("committed document URL disagrees")
    if receipt.get("finalState", {}).get("visibility") != "visible" or receipt.get(
        "finalState", {}
    ).get("url") != report.get("documentUrl"):
        errors.append("raw final document identity differs")
    if report.get("schemaVersion") == 1 and (directory / "observation.json").exists():
        errors.append("observation present but schema downgraded")
    if report.get("schemaVersion") in (2, 3):
        observed_bytes = (directory / "observation.json").read_bytes()
        observed = json.loads(observed_bytes)
        observation = observed.get("observation", {})
        if (
            observed.get("start") != start
            or observed.get("end") != end
            or observed.get("durationMs") != duration
            or observation.get("origin") != origin
            or observation.get("firstPaint") != paint[0]
            or observation.get("error") is not None
        ):
            errors.append("observation and indexed clocks or paint disagree")
        if report.get("schemaVersion") == 3:
            report["_eventAudit"] = _event_anchor(report, observed)
        selector = observed.get("selector")
        basis = "selector:" + selector if isinstance(selector, str) else "first-contentful-paint"
        ready = observation.get("ready") if selector else [end["fcp"], end["fcp"]]
        if ready and ready[1] > duration:
            ready = None
        if report.get("readinessBasis") != basis or anchors.get("ready") != ready:
            errors.append("readiness observation and indexed anchor disagree")
        if report.get("rafMs") != [
            t for t in observation.get("callbacks", []) if _number(t) and 0 <= t <= duration
        ]:
            errors.append("rAF observation and index disagree")
        report["_provenanceHashes"]["observation"] = hashlib.sha256(observed_bytes).hexdigest()
    expected: list[dict[str, Any]] = []
    total_bytes = 0
    previous_received = -1.0
    seen: set[str] = set()
    for i, row in enumerate(rows, 1):
        filename = row.get("file")
        if (
            type(row.get("index")) is not int
            or row.get("index") != i
            or filename != f"frames/f-{i:06}.png"
            or filename in seen
        ):
            raise ValueError("Raw frame identity or numbering differs")
        seen.add(filename)
        path = directory / filename
        if path.is_symlink() or path.resolve().parent != directory / "frames":
            raise ValueError("Invalid raw frame path")
        if path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Raw frame exceeds byte limit")
        content = path.read_bytes()
        total_bytes += len(content)
        if (
            row.get("bytes") != len(content)
            or row.get("sha256") != hashlib.sha256(content).hexdigest()
        ):
            errors.append(f"raw frame {i}: byte identity mismatch")
        with Image.open(BytesIO(content)) as image:
            image.verify()
            if (
                image.format != "PNG"
                or image.size != (row.get("width"), row.get("height"))
                or image.size != (report["viewport"]["width"], report["viewport"]["height"])
            ):
                errors.append(f"raw frame {i}: geometry or format mismatch")
        metadata, received = row.get("metadata"), row.get("received")
        if not isinstance(metadata, dict) or not isinstance(received, dict):
            raise ValueError("Missing raw frame clocks")
        timestamp, monotonic = metadata.get("timestamp"), received.get("monotonicMs")
        if (
            not _number(timestamp)
            or not _number(monotonic)
            or not max(stamps[0], previous_received) <= monotonic <= stamps[-1]
        ):
            raise ValueError("Invalid raw frame clocks")
        previous_received = monotonic
        pts = timestamp * 1000 - origin
        if monotonic >= fence and paint[0] <= pts <= duration:
            expected.append(
                dict(
                    index=len(expected),
                    rawIndex=i,
                    file=filename,
                    sha256=row["sha256"],
                    bytes=row["bytes"],
                    ptsMs=pts,
                    timestamp=timestamp,
                )
            )
    if receipt.get("retainedBytes") != total_bytes:
        errors.append("raw retained byte total differs")
    frames = report.get("frames")
    if (
        not isinstance(frames, list)
        or len(frames) != len(expected)
        or any(
            not isinstance(actual, dict)
            or any(actual.get(k) != value for k, value in wanted.items())
            for actual, wanted in zip(frames or [], expected)
        )
    ):
        errors.append("analysis index omits or substitutes retained in-window frames")
    return errors


def _audit_directory(directory: Path) -> dict[str, Any]:
    """Validate immutable frame identities and report native cadence gaps."""
    directory = directory.resolve()
    path = directory / "manifest.json"
    raw = path.read_bytes()
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("Frame manifest exceeds 32 MiB")
    report = json.loads(raw)
    if not isinstance(report, dict):
        raise ValueError("Frame manifest must be an object")
    issues: list[str] = []
    if (
        type(report.get("schemaVersion")) is not int
        or report.get("schemaVersion") not in (1, 2, 3)
        or report.get("kind") != "browser-frame-stream"
        or report.get("source") != "Page.screencastFrame"
    ):
        issues.append("unsupported frame source or schema")
    if report.get("complete") is not True:
        issues.append("capture did not complete")
    if report.get("syntheticFrames", 0) != 0:
        issues.append("synthetic frames declared")
    producer_issues = report.get("issues")
    if not isinstance(producer_issues, list) or any(
        not isinstance(v, str) for v in producer_issues
    ):
        issues.append("invalid producer issues")
    elif producer_issues:
        issues.extend("producer: " + v for v in producer_issues)
    duration, origin, fps = (report.get(k) for k in ("durationMs", "timeOriginMs", "requestedFps"))
    if not _number(duration) or not 0 < duration <= 600000:
        raise ValueError("Invalid capture duration")
    if not _number(origin) or origin <= 0:
        raise ValueError("Invalid document time origin")
    if not _number(fps) or not 0 < fps <= 240:
        raise ValueError("Invalid requested frame rate")
    viewport = report.get("viewport")
    if not isinstance(viewport, dict) or any(
        type(viewport.get(k)) is not int or not 0 < viewport[k] <= 16384
        for k in ("width", "height")
    ):
        raise ValueError("Invalid viewport")
    frames = report.get("frames")
    if not isinstance(frames, list) or len(frames) > 10000:
        raise ValueError("Invalid or excessive frame inventory")
    issues.extend(_raw_provenance(directory, report))
    checked: list[dict[str, Any]] = []
    prior = -1.0
    paths: set[Path] = set()
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            issues.append(f"frame {index}: invalid row")
            continue
        row = dict(frame)
        reasons: list[str] = []
        pts, timestamp = frame.get("ptsMs"), frame.get("timestamp")
        if frame.get("index") != index or type(frame.get("index")) is not int:
            reasons.append("nonsequential frame index")
        if not _number(pts) or not 0 <= pts <= duration or pts <= prior:
            reasons.append("invalid or nonincreasing frame timestamp")
        else:
            prior = float(pts)
        if not _number(timestamp) or not _number(pts) or abs(timestamp * 1000 - origin - pts) > 2:
            reasons.append("timestamp and document clock disagree")
        filename = frame.get("file")
        candidate: Path | None = None
        if isinstance(filename, str):
            proposed = Path(filename)
            if (
                len(proposed.parts) == 2
                and proposed.parts[0] == "frames"
                and proposed.suffix in (".png", ".jpg", ".jpeg")
                and not proposed.is_absolute()
            ):
                candidate = directory / proposed
        if (
            candidate is None
            or candidate.is_symlink()
            or candidate.resolve().parent != directory / "frames"
        ):
            reasons.append("invalid frame path")
        elif candidate in paths:
            reasons.append("frame file reused")
        else:
            paths.add(candidate)
            try:
                content = candidate.read_bytes()
                if not 0 < len(content) <= 32 * 1024 * 1024:
                    raise ValueError("frame byte limit")
                if type(frame.get("bytes")) is not int or frame["bytes"] != len(content):
                    reasons.append("frame byte count differs")
                if hashlib.sha256(content).hexdigest() != frame.get("sha256"):
                    reasons.append("frame hash differs")
                with Image.open(BytesIO(content)) as image:
                    if image.size != (viewport["width"], viewport["height"]):
                        reasons.append("frame dimensions differ")
                    if image.format != {"png": "PNG", "jpeg": "JPEG"}.get(
                        str(report.get("format"))
                    ):
                        reasons.append("frame format differs")
                    image.verify()
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                reasons.append("unreadable frame: " + str(exc)[:150])
        row.update(valid=not reasons, issues=reasons)
        checked.append(row)
        issues.extend(f"frame {index}: {r}" for r in reasons)
    if not checked:
        issues.append("no captured frames")
    valid = [r for r in checked if r["valid"]]
    intervals = [b["ptsMs"] - a["ptsMs"] for a, b in zip(valid, valid[1:])]
    gaps = [
        {
            "afterIndex": a["index"],
            "fromMs": a["ptsMs"],
            "toMs": b["ptsMs"],
            "gapMs": b["ptsMs"] - a["ptsMs"],
        }
        for a, b in zip(valid, valid[1:])
        if b["ptsMs"] - a["ptsMs"] > 1.5 * 1000 / fps
    ]
    anchors: dict[str, Any] = report["anchors"] if isinstance(report.get("anchors"), dict) else {}
    return dict(
        directory=str(directory),
        manifestSha256=hashlib.sha256(raw).hexdigest(),
        valid=not issues,
        issues=issues,
        producer=report,
        frames=checked,
        ready=_anchor(anchors.get("ready")),
        event=report.get("_eventAudit", {}).get("anchor"),
        eventInterval=report.get("_eventAudit", {}).get("interval"),
        eventTarget=report.get("_eventAudit", {}).get("target"),
        eventIssues=report.get("_eventAudit", {}).get(
            "issues", ["schema does not provide a verified native event"]
        ),
        durationMs=duration,
        cadence=dict(
            requestedFps=fps,
            frameCount=len(checked),
            validFrames=len(valid),
            firstMs=valid[0]["ptsMs"] if valid else None,
            lastMs=valid[-1]["ptsMs"] if valid else None,
            maxGapMs=max(intervals) if intervals else None,
            gaps=gaps,
            observedFps=(len(valid) - 1) * 1000 / (valid[-1]["ptsMs"] - valid[0]["ptsMs"])
            if len(valid) > 1
            else None,
            identicalAdjacentHashes=sum(
                a["sha256"] == b["sha256"] for a, b in zip(valid, valid[1:])
            ),
            nativeFpsCertified=False,
        ),
    )


def audit_directory(directory: Path) -> dict[str, Any]:
    """Keep malformed or incomplete sources visible without losing other pairs."""
    try:
        return _audit_directory(directory)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        IndexError,
        Image.DecompressionBombError,
    ) as exc:
        return dict(
            directory=str(directory.resolve()),
            valid=False,
            issues=[str(exc)[:250]],
            producer={},
            frames=[],
            ready=None,
            event=None,
            eventInterval=None,
            eventTarget=None,
            eventIssues=["invalid source"],
            durationMs=0,
            cadence={},
        )


def _sample(
    audit: dict[str, Any], targets: list[float], shift: list[float], skew: float
) -> list[dict[str, Any] | None]:
    rows = [f for f in audit["frames"] if f["valid"]]
    times = [f["ptsMs"] - sum(shift) / 2 for f in rows]
    used: set[int] = set()
    results: list[dict[str, Any] | None] = []
    for target in targets:
        at = bisect_left(times, target)
        choices = [i for i in (at - 1, at) if 0 <= i < len(rows)]
        # Temporal correspondence is fixed before any image is decoded.
        selected = (
            min(choices, key=lambda i: (abs(times[i] - target), times[i])) if choices else None
        )
        if (
            selected is None
            or selected in used
            or abs(times[selected] - target) + (shift[1] - shift[0]) / 2 > skew
        ):
            results.append(None)
            continue
        used.add(selected)
        row = rows[selected]
        results.append(
            {
                "index": row["index"],
                "file": row["file"],
                "sha256": row["sha256"],
                "ptsMs": row["ptsMs"],
                "relativeIntervalMs": [row["ptsMs"] - shift[1], row["ptsMs"] - shift[0]],
                "offsetMs": times[selected] - target,
            }
        )
    return results


def _metric(first: Path, second: Path, hashes: tuple[str, str]) -> dict[str, Any]:
    images = []
    for path, expected in zip((first, second), hashes):
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError("Frame changed after source audit")
        with Image.open(BytesIO(content)) as image:
            images.append(np.asarray(image.convert("RGB")))
    a, b = images
    if a.shape != b.shape:
        return {"status": "unmeasurable", "reason": "frame dimensions differ"}
    ae = int(np.any(a != b, axis=2).sum())
    small = min(a.shape[:2])
    ssim = (
        1.0
        if ae == 0
        else float(
            structural_similarity(
                a,
                b,
                channel_axis=-1,
                data_range=255,
                win_size=min(7, small if small % 2 else small - 1),
            )
        )
        if small >= 3
        else None
    )
    return dict(
        status="measured",
        ssim=ssim,
        changedPixels=ae,
        totalPixels=int(a.shape[0] * a.shape[1]),
        exact=ae == 0,
    )


def _startup_latency(sources: dict[str, Any], pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Describe signed startup timing without changing frame comparison verdicts."""
    arms: dict[str, Any] = {}
    for key, source in sources.items():
        usable = (
            source["valid"] and source["event"] is not None and source["eventInterval"] is not None
        )
        interval = source["eventInterval"] if usable else None
        ready = source["ready"]
        arms[key] = dict(
            status="observed" if usable else "missing-or-untrusted",
            onsetMs=source["event"][0] if usable else None,
            deliveryIntervalMs=interval,
            deliveryLatencyMs=interval[1] - interval[0] if interval else None,
            readyToEventMs=[interval[0] - ready[1], interval[1] - ready[0]]
            if interval and ready
            else None,
            readyToEventStatus="observed"
            if interval and ready
            else "missing-ready"
            if interval
            else "missing-or-untrusted",
            issues=[] if usable else source["issues"] + source["eventIssues"],
        )
    differences: dict[str, Any] = {}
    for left, right in pairs:
        one, two = arms[left], arms[right]
        status = (
            "missing-or-untrusted"
            if one["status"] != "observed" or two["status"] != "observed"
            else "target-conflict"
            if sources[left]["eventTarget"] != sources[right]["eventTarget"]
            else "observed"
        )
        intervals = (one["deliveryIntervalMs"], two["deliveryIntervalMs"])
        differences[left + ":" + right] = dict(
            status=status,
            nominalDeltaMs=two["onsetMs"] - one["onsetMs"] if status == "observed" else None,
            boundsMs=[intervals[1][0] - intervals[0][1], intervals[1][1] - intervals[0][0]]
            if status == "observed"
            else None,
        )
    references = ["reference"] + (["repeat"] if "repeat" in sources else [])
    candidate = arms["implementation"]["deliveryIntervalMs"]
    envelope = None
    if any(arms[key]["status"] != "observed" for key in references + ["implementation"]):
        bracket = "missing-or-untrusted"
    elif any(
        sources[key]["eventTarget"] != sources["reference"]["eventTarget"]
        for key in references + ["implementation"]
    ):
        bracket = "target-conflict"
    else:
        envelope = [
            min(arms[key]["deliveryIntervalMs"][0] for key in references),
            max(arms[key]["deliveryIntervalMs"][1] for key in references),
        ]
        bracket = (
            "earlier"
            if candidate[1] < envelope[0]
            else "later"
            if candidate[0] > envelope[1]
            else "overlap"
        )
    return dict(
        clock="navigation",
        deltaConvention="right onset minus left onset; bounds include listener delivery intervals",
        sources=arms,
        pairs=differences,
        candidateBracket=dict(
            status=bracket,
            referenceArms=references,
            referenceEnvelopeMs=envelope,
            candidateIntervalMs=candidate,
        ),
    )


def compare_streams(
    reference: Path,
    implementation: Path,
    repeat: Path | None = None,
    *,
    step_ms: float = 100,
    max_skew_ms: float = 25,
    start_ms: float = 0,
    end_ms: float | None = None,
) -> dict[str, Any]:
    """Compare each clock on a fixed grid using single-use temporal samples."""
    for value in (step_ms, max_skew_ms, start_ms):
        if not _number(value):
            raise ValueError("Timeline settings must be finite numbers")
    if step_ms < 1 or max_skew_ms < 0 or start_ms < 0:
        raise ValueError("Invalid timeline settings")
    sources = {
        "reference": audit_directory(reference),
        "implementation": audit_directory(implementation),
    }
    if repeat is not None:
        sources["repeat"] = audit_directory(repeat)
    duration = max(a["durationMs"] for a in sources.values()) if end_ms is None else end_ms
    if (
        not _number(duration)
        or not start_ms <= duration <= 600000
        or (duration - start_ms) / step_ms > 1000
    ):
        raise ValueError("Invalid timeline end or more than 1001 comparison points")
    targets = [
        start_ms + i * step_ms for i in range(math.floor((duration - start_ms) / step_ms) + 1)
    ]
    views: dict[str, Any] = {}
    pairs = [("reference", "implementation")]
    if repeat is not None:
        pairs += [("repeat", "implementation"), ("reference", "repeat")]
    for basis in ("navigation", "ready", "event"):
        shifts = {
            key: [0.0, 0.0]
            if basis == "navigation"
            else a["eventInterval" if basis == "event" else basis]
            for key, a in sources.items()
        }
        selected = {
            key: _sample(a, targets, shifts[key], max_skew_ms)
            if shifts[key] is not None and a["valid"]
            else [None] * len(targets)
            for key, a in sources.items()
        }
        result: list[dict[str, Any]] = []
        for i, target in enumerate(targets):
            frames = {key: rows[i] for key, rows in selected.items()}
            comparisons: dict[str, Any] = {}
            for left, right in pairs:
                one, two = frames[left], frames[right]
                if basis == "event" and (
                    not sources[left]["eventTarget"]
                    or sources[left]["eventTarget"] != sources[right]["eventTarget"]
                ):
                    comparisons[left + ":" + right] = {
                        "status": "unmeasurable",
                        "reason": "missing or mismatched native event target",
                    }
                elif basis == "ready" and (
                    not sources[left]["producer"].get("readinessBasis")
                    or sources[left]["producer"].get("readinessBasis")
                    != sources[right]["producer"].get("readinessBasis")
                ):
                    comparisons[left + ":" + right] = {
                        "status": "unmeasurable",
                        "reason": "missing or mismatched readiness basis",
                    }
                elif one is None or two is None:
                    missing = [key for key in (left, right) if frames[key] is None]
                    if any(not sources[key]["valid"] for key in missing):
                        reason = "invalid capture"
                    elif any(shifts[key] is None for key in missing):
                        reason = "missing clock anchor"
                    else:
                        reason = "no unique sample within tolerance for " + " and ".join(missing)
                    comparisons[left + ":" + right] = {
                        "status": "unmeasurable",
                        "reason": "; ".join(
                            sources[left]["eventIssues"] + sources[right]["eventIssues"]
                        )
                        if basis == "event"
                        and (sources[left]["eventIssues"] or sources[right]["eventIssues"])
                        else reason,
                    }
                elif (
                    max(one["relativeIntervalMs"][1], two["relativeIntervalMs"][1])
                    - min(one["relativeIntervalMs"][0], two["relativeIntervalMs"][0])
                    > max_skew_ms
                ):
                    comparisons[left + ":" + right] = {
                        "status": "unmeasurable",
                        "reason": "pair exceeds temporal uncertainty bound",
                    }
                else:
                    comparisons[left + ":" + right] = _metric(
                        Path(sources[left]["directory"]) / one["file"],
                        Path(sources[right]["directory"]) / two["file"],
                        (one["sha256"], two["sha256"]),
                    )
                    comparisons[left + ":" + right]["strictTiming"] = (
                        max(one["relativeIntervalMs"][1], two["relativeIntervalMs"][1], target)
                        - min(one["relativeIntervalMs"][0], two["relativeIntervalMs"][0], target)
                        <= 8
                    )
            result.append(dict(targetMs=target, frames=frames, comparisons=comparisons))
        counts = {
            left + ":" + right: {
                "requested": len(targets),
                "measured": sum(
                    r["comparisons"][left + ":" + right]["status"] == "measured" for r in result
                ),
                "exact": sum(
                    r["comparisons"][left + ":" + right].get("exact") is True for r in result
                ),
                "strictMeasured": sum(
                    r["comparisons"][left + ":" + right]["status"] == "measured"
                    and r["comparisons"][left + ":" + right].get("strictTiming") is True
                    for r in result
                ),
            }
            for left, right in pairs
        }
        views[basis] = dict(
            anchors=shifts,
            samples=result,
            counts=counts,
            unmeasuredReasons={
                pair: dict(
                    Counter(
                        row["comparisons"][pair]["reason"]
                        for row in result
                        if row["comparisons"][pair]["status"] == "unmeasurable"
                    )
                )
                for pair in counts
            },
            allThree=sum(
                all(c["status"] == "measured" for c in row["comparisons"].values())
                for row in result
            )
            if len(pairs) == 3
            else 0,
            allStrict=sum(
                all(
                    c["status"] == "measured" and c.get("strictTiming") is True
                    for c in row["comparisons"].values()
                )
                for row in result
            )
            if len(pairs) == 3
            else 0,
        )

        if basis == "event":
            views[basis]["startupLatency"] = _startup_latency(sources, pairs)
            views[basis]["anchorIssues"] = {key: a["eventIssues"] for key, a in sources.items()}
            views[basis]["onsetDeltaConvention"] = (
                "right onset minus left onset on navigation clock"
            )
            views[basis]["nominalOnsetsMs"] = {
                key: a["event"][0] if a["event"] is not None else None for key, a in sources.items()
            }
            views[basis]["deliveryLatencyMs"] = {
                key: a["eventInterval"][1] - a["eventInterval"][0]
                if a["eventInterval"] is not None
                else None
                for key, a in sources.items()
            }
            views[basis]["onsetDeltasMs"] = {
                left + ":" + right: sources[right]["event"][0] - sources[left]["event"][0]
                if sources[left]["valid"]
                and sources[right]["valid"]
                and shifts[left] is not None
                and shifts[right] is not None
                and sources[left]["eventTarget"] == sources[right]["eventTarget"]
                else None
                for left, right in pairs
            }
    return dict(
        schemaVersion=1,
        scope="fixed-time native browser frame diagnostics",
        acceptanceEligible=False,
        wholeCloneCertified=False,
        status="observed"
        if all(a["valid"] for a in sources.values())
        and any(view["counts"]["reference:implementation"]["measured"] for view in views.values())
        else "unresolved",
        stepMs=step_ms,
        maxSkewMs=max_skew_ms,
        strictTimingBoundMs=8,
        startMs=start_ms,
        endMs=duration,
        sources=sources,
        views=views,
        limitations=[
            "Version 1 paint/readiness anchors are not independently bound to a saved observation.",
            "Screencast delivery does not certify every compositor frame.",
            "Cadence gaps are retained without padding or frame reuse.",
            "Readiness alignment reports a second clock and preserves raw navigation time.",
            "A matching sampled frame cannot establish motion equivalence.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("implementation", type=Path)
    parser.add_argument("--repeat", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--step-ms", type=float, default=100)
    parser.add_argument("--max-skew-ms", type=float, default=25)
    parser.add_argument("--start-ms", type=float, default=0)
    parser.add_argument("--end-ms", type=float)
    args = parser.parse_args()
    try:
        if args.out.exists() or args.out.is_symlink():
            raise ValueError("Choose a new output path to preserve evidence")
        output = compare_streams(
            args.reference,
            args.implementation,
            args.repeat,
            step_ms=args.step_ms,
            max_skew_ms=args.max_skew_ms,
            start_ms=args.start_ms,
            end_ms=args.end_ms,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(output, indent=2, allow_nan=False) + "\n")
        print("Native frame diagnostic written to", args.out)
        return 0 if output["status"] == "observed" else 2
    except (OSError, ValueError, TypeError, Image.DecompressionBombError) as exc:
        parser.error(str(exc))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
