"""Check reviewed route states before and after a repair, outside acceptance."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PIL import Image

from ui_clone.fast.frame_uniformity import frame_stats
from ui_clone.fast.held import compare

Row = dict[str, Any]
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/verify/capture-states.mjs"
ROLES = ("source", "current", "candidate")
VIEWPORTS = (1440, 768, 390)


def _object(items: list[tuple[str, Any]]) -> Row:
    if len(dict(items)) != len(items):
        raise ValueError("duplicate JSON key")
    return dict(items)


def _origin(raw: str) -> str:
    url = urlsplit(raw)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.port == 0
        or not re.fullmatch(r"https?://[A-Za-z0-9.\[\]:-]+/?", raw)
    ):
        raise ValueError("expected an HTTP(S) origin without credentials or path")
    port = url.port
    return (
        f"{url.scheme}://{url.netloc.lower()}"
        if port != {"https": 443, "http": 80}[url.scheme]
        else f"{url.scheme}://{url.netloc.lower().rsplit(':', 1)[0]}"
    )


def _integer(n: Any, low: int, high: int) -> bool:
    return type(n) is int and low <= n <= high


def prepare(plan: Row, origins: list[str]) -> list[list[Row]]:
    """Freeze the complete Cartesian product before the browser starts."""
    if not isinstance(plan, dict) or set(plan) - {"states", "widths", "height", "settleMs"}:
        raise ValueError("expected states, widths, height and settleMs")
    states, widths = plan.get("states"), plan.get("widths", list(VIEWPORTS))
    height, settle = plan.get("height", 900), plan.get("settleMs", 1000)
    if (
        not isinstance(states, list)
        or not isinstance(widths, list)
        or not 1 <= len(states) * len(widths) <= 36
        or not all(_integer(w, 240, 2560) for w in widths)
        or len(set(widths)) != len(widths)
        or not _integer(height, 240, 1600)
        or not _integer(settle, 0, 30000)
    ):
        raise ValueError("invalid viewport, delay or state count (1 to 36 cases)")
    bases = [_origin(s) for s in origins]
    if not 1 <= len(bases) <= 3 or len(set(bases)) != len(bases):
        raise ValueError("use distinct source, current and optional candidate origins")
    sites = dict(zip(ROLES, bases, strict=False))
    seen = set()
    groups: list[list[Row]] = []
    for state in states:
        if not isinstance(state, dict) or set(state) - {"path", "offset", "landmark", "text"}:
            raise ValueError("invalid state fields")
        path, y = state.get("path"), state.get("offset", 0)
        if (
            not isinstance(path, str)
            or not re.fullmatch(r"/[A-Za-z0-9_.~/-]*", path)
            or "//" in path
            or any(x in (".", "..") for x in path.split("/"))
            or not _integer(y, 0, 1000000)
        ):
            raise ValueError("expected a plain same-origin path and nonnegative integer offset")
        if (path, y) in seen:
            raise ValueError("duplicate path and offset")
        seen.add((path, y))
        if any(
            not isinstance(state.get(k), str) or not state[k].strip() or len(state[k]) > 512
            for k in ("landmark", "text")
        ):
            raise ValueError("require a unique landmark selector and visible identifying text")
        for width in widths:
            visits = []
            for turn, roles in enumerate([list(sites), list(reversed(sites))]):
                for role in roles:
                    visits.append(
                        dict(
                            id=f"{len(groups):02}-{role}-{turn}",
                            role=role,
                            url=sites[role] + path,
                            path=path,
                            y=y,
                            width=width,
                            height=height,
                            settleMs=settle,
                            text=state["text"],
                            landmark=state["landmark"],
                            pauseMs=1500 if role == "source" else 0,
                        )
                    )
            groups.append(visits)
    return groups


def _problems(v: Row, receipt: Row, image: Path) -> list[str]:
    if any(receipt.get(k) != value for k, value in v.items()):
        return ["unbound-visit"]
    if receipt.get("error") or not image.exists():
        return ["capture-error"]
    problems = []
    if not _integer(receipt.get("status"), 200, 299):
        problems.append("http-status")
    with Image.open(image) as im:
        if im.size != (v["width"], v["height"]):
            problems.append("image-size")
        if frame_stats(im)["uniform"]:
            problems.append("flat-frame")
    for key in ("before", "after"):
        s = receipt[key]
        if (
            not isinstance(s["userAgent"], str)
            or not _integer(s["documentHeight"], 1, 100000000)
            or not isinstance(s["landmarkBox"], list)
            or len(s["landmarkBox"]) != 4
        ):
            problems.append("layout")
        if s["url"] != v["url"]:
            problems.append("redirect")
        if (s["width"], s["height"], s["dpr"]) != (v["width"], v["height"], 1):
            problems.append("viewport")
        if s["x"] != 0 or abs(s["y"] - v["y"]) > 1:
            problems.append("offset")
        if s["ready"] != "complete" or s["fonts"] != "loaded" or s["pendingImages"]:
            problems.append("not-ready")
        if (
            s["matches"] != 1
            or not s["visible"]
            or not s["textFound"]
            or s["unobstructed"] is False
        ):
            problems.append("landmark")
    if (
        receipt["before"]["atMs"] < receipt["scrollMs"] + v["settleMs"] - 2
        or receipt["after"]["atMs"] < receipt["before"]["atMs"]
    ):
        problems.append("clock")
    return sorted(set(problems))


def _layout(s: Row) -> tuple[Any, ...]:
    return s["x"], s["y"], s["landmarkBox"], s["userAgent"]


def _sha(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _timing_review(states: dict[str, list[Row]]) -> list[Row]:
    """Compare repeatable declarations on the same unique named controls.

    Do not turn changes in selectors, moving elements, or clipped inventories
    into a timing prescription. Replay the actual control before editing.
    """
    fields = ("transitionProperty", "duration", "delay", "easing")

    def unique(frame: Row) -> dict[tuple[str, str], Row]:
        matches: dict[tuple[str, str], list[Row]] = {}
        for item in frame.get("controls", []):
            if item.get("label"):
                matches.setdefault((item["tag"], item["label"]), []).append(item)
        return {
            key: {f: rows[0][f] for f in fields} for key, rows in matches.items() if len(rows) == 1
        }

    def repeated(role: str) -> dict[tuple[str, str], Row]:
        captures = states.get(role, [])
        if len(captures) != 4 or any(s.get("controlsTruncated") for s in captures):
            return {}
        first, *others = map(unique, captures)
        return {k: v for k, v in first.items() if all(snapshot.get(k) == v for snapshot in others)}

    source = repeated("source")
    hints = []
    for role in ("current", "candidate"):
        other = repeated(role)
        for key in sorted(source.keys() & other.keys()):
            if source[key] != other[key]:
                hints.append(
                    {
                        "role": role,
                        "control": list(key),
                        "source": source[key],
                        "observed": other[key],
                        "nextStep": "Trigger the control on both pages. Check actual property changes before using source timing.",
                    }
                )
    return hints


def inspect_group(group: list[Row], out: Path) -> Row:
    """Retain every visit. A different source never erases a missing clone landmark."""
    evidence: dict[str, Row] = {}
    files: dict[str, list[Path]] = {}
    states: dict[str, list[Row]] = {}
    problems: dict[str, list[str]] = {}
    for visit in group:
        key, role = visit["id"], visit["role"]
        image, receipt = out / (key + ".png"), out / (key + ".json")
        try:
            data = json.loads(receipt.read_bytes(), object_pairs_hook=_object)
            issues = _problems(visit, data, image)
            evidence[key] = {"receiptSha256": _sha(receipt), "issues": issues}
            if image.is_file():
                evidence[key]["imageSha256"] = _sha(image)
            if not issues:
                files.setdefault(role, []).append(image)
                states.setdefault(role, []).extend([data["before"], data["after"]])
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            issues = ["missing-or-malformed"]
            evidence[key] = {"issues": issues}
        problems.setdefault(role, []).extend(issues)

    repeats = {}
    gaps: dict[str, Row] = {}
    for role, issues in problems.items():
        if issues:
            continue
        a, b = files[role]
        repeats[role] = compare(a, b)
        if repeats[role]["changedPixels"] or any(
            _layout(s) != _layout(states[role][0]) for s in states[role]
        ):
            issues.append("repeat-variation")
        if role != "source" and len(files.get("source", [])) == 2:
            pairs = [compare(ref, impl) for ref in files["source"] for impl in files[role]]
            gaps[role] = {
                "pairs": pairs,
                "sameLayout": _layout(states[role][0]) == _layout(states["source"][0]),
            }

    per_build = {}
    for role in problems.keys() - {"source"}:
        if problems["source"] or problems[role]:
            per_build[role] = "unresolved"
        else:
            paired = gaps[role]
            exact = paired["sameLayout"] and all(p["changedPixels"] == 0 for p in paired["pairs"])
            per_build[role] = "identical-samples" if exact else "difference"
    v = group[0]
    status = "repeatable-source"
    if problems["source"]:
        status = (
            "source-variable"
            if problems["source"] == ["repeat-variation"]
            else "source-unavailable"
        )
    elif any(problems.values()):
        status = "implementation-unresolved"
    elif gaps:
        status = per_build["current"]
        if "candidate" in per_build:
            if per_build["current"] != per_build["candidate"]:
                status = (
                    "resolved-sample"
                    if per_build["candidate"] == "identical-samples"
                    else "regressed-sample"
                )
            elif status == "difference":
                status = "residual-difference"
    return {
        "path": v["path"],
        "width": v["width"],
        "offset": v["y"],
        "status": status,
        "issues": problems,
        "visits": evidence,
        "repeats": repeats,
        "comparisons": gaps,
        "timingReview": _timing_review(states),
        "animationEvidence": {
            role: max(s.get("animationCount", 0) for s in snapshots)
            for role, snapshots in states.items()
        },
        "documentHeights": {role: [s["documentHeight"] for s in frames] for role, frames in states.items()},
        "captureWindowsMs": {
            role: [[a["atMs"], b["atMs"]] for a, b in zip(frames[::2], frames[1::2], strict=True)]
            for role, frames in states.items()
        },
        "buildObservations": per_build,
        "linksTruncated": any(s.get("linksTruncated") for s in states.get("source", [])),
        "occlusionUnknown": [
            role
            for role, frames in states.items()
            if any(s["unobstructed"] is None for s in frames)
        ],
        "sourcePaths": sorted(
            {path for row in states.get("source", []) for path in row.get("links", [])}
        ),
    }


def summarize(groups: list[list[Row]], out: Path) -> Row:
    rows = [inspect_group(group, out) for group in groups]
    planned = {r["path"] for r in rows}
    links = {link for r in rows for link in r.pop("sourcePaths")}
    unresolved = [i for i, row in enumerate(rows) if any(row["issues"].values())]
    regressions = [i for i, row in enumerate(rows) if row["status"] == "regressed-sample"]
    remaining = [
        i for i, row in enumerate(rows) if row["status"] in ("difference", "residual-difference")
    ]
    final_role = "candidate" if any(v["role"] == "candidate" for v in groups[0]) else "current"
    timing = [
        i for i, row in enumerate(rows) if any(t["role"] == final_role for t in row["timingReview"])
    ]
    queue = [
        {"case": i, "action": action}
        for cases, action in (
            (unresolved, "check-capture-and-repeatability"),
            (regressions, "inspect-regression"),
            (remaining, "compare-landmark-and-diff-box"),
            (timing, "replay-control-and-verify-timing"),
        )
        for i in cases
    ]
    return {
        "schemaVersion": 1,
        "diagnosticOnly": True,
        "acceptanceEligible": False,
        "planSha256": _sha(out / "visits.json"),
        "expected": len(groups),
        "rows": rows,
        "unverifiedLinks": sorted(links - planned),
        "unverifiedStandardWidths": sorted(set(VIEWPORTS) - {r["width"] for r in rows}),
        "reviewQueue": queue,
        "recheck": "Repeat the same plan in a fresh directory, then run full QA and motion checks.",
        "limits": "Desktop Chromium at requested CSS widths. Natural clocks, no phase alignment. Two exact samples cannot certify motion or any unlisted state.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ui-clone state-check", description=__doc__)
    parser.add_argument("source")
    parser.add_argument("current", nargs="?")
    parser.add_argument("--candidate")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.candidate and not args.current:
            raise ValueError("--candidate needs the current implementation")
        groups = prepare(
            json.loads(args.plan.read_bytes(), object_pairs_hook=_object),
            [v for v in (args.source, args.current, args.candidate) if v is not None],
        )
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=False)
        visits = [v for group in groups for v in group]
        payload = json.dumps({"visits": visits, "out": str(out)}, allow_nan=False)
        (out / "visits.json").write_text(payload)
        try:
            result = subprocess.run(
                ["node", str(SCRIPT)],
                input=payload,
                text=True,
                timeout=30 + sum(75 + v["settleMs"] / 1000 for v in visits),
                check=False,
            )
            code = result.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"capture interrupted: {exc}", file=sys.stderr)
            code = -1
        report = summarize(groups, out)
        report["captureExit"] = code
        (out / "states.json").write_text(json.dumps(report, allow_nan=False, indent=2) + "\n")
        print(
            f"{len(groups)} states, {len(report['reviewQueue'])} to review. Diagnostic only. {out / 'states.json'}"
        )
        if code or any(any(r["issues"].values()) for r in report["rows"]):
            return 2
        return 1 if report["reviewQueue"] else 0
    except (ValueError, OSError) as exc:
        print(f"state-check: {exc}", file=sys.stderr)
        return 2
