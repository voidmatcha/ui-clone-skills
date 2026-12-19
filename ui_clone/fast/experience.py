"""Additional opt-in evidence for one declared responsive page and its interactions."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from . import checker_limits as limits
from . import motion_receipts as receipts

Record = dict[str, Any]
_ERRORS = (OSError, ValueError, TypeError, KeyError, UnicodeError)


def _read(path: Path) -> Record:
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError("expected an object")
    return value


def _binding(report: Record, spec: str, family: str, urls: list[str], viewport: str) -> str:
    attempt = report["scope"]["artifactRoot"]
    if not attempt or not all(urls) or not report["implementationInputs"].get("files"):
        raise ValueError("missing QA identity")
    payload = [attempt, report["implementationInputs"], spec, family, urls, viewport]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def header(ref: Path, family: str, reference: str, implementation: str) -> str:
    """Wrappers call this before capture. Old or standalone runs remain usable for ordinary QA."""
    try:
        spec = ref / "transition-spec.json"
        if "experience" not in _read(spec):
            return ""
        viewport = (os.getenv("VIEW_W", "") + "x" + os.getenv("VIEW_H", "")
                    if family == "video" else os.getenv("VIEWPORTS", ""))
        stamp = _binding(_read(ref / "fast-qa.json"), hashlib.sha256(spec.read_bytes()).hexdigest(),
                         family, [reference, implementation], viewport)
        return "# experience-sha256: " + stamp
    except (*_ERRORS, AttributeError):
        return ""


def _targets(spec: Record, report: Record) -> tuple[list[str], dict[str, list[str]]]:
    plan = spec["experience"]
    if (not isinstance(plan, dict) or set(plan) != {"refUrl", "viewports"}
            or plan["refUrl"] != report["refUrl"] or spec.get("placeholder")
            or spec.get("source") == "ui_clone.extraction_artifacts"):
        raise ValueError("declare the reference URL and interaction viewports")
    views = plan["viewports"]
    if (not isinstance(views, list) or not views or not all(
        isinstance(v, str) and re.fullmatch(r"[1-9]\d{1,4}x[1-9]\d{1,4}", v) for v in views
    ) or len(set(views)) != len(views)):
        raise ValueError("invalid viewports")
    targets: dict[str, list[str]] = {"click": [], "hover": [], "scroll-input": []}
    ids: set[str] = set()
    if not isinstance(spec["transitions"], list):
        raise ValueError("missing transitions")
    for row in spec["transitions"]:
        if not isinstance(row, dict) or row.get("trigger") not in targets:
            raise ValueError("expected click, hover or scroll-input")
        key = row["id"]
        if not isinstance(key, str) or not re.fullmatch("[A-Za-z0-9_-]+", key) or key in ids:
            raise ValueError("expected unique target ids")
        if row["trigger"] != "scroll-input" and (
            "\n" in str(row.get("selector")) or "\r" in str(row.get("selector"))
            or not isinstance(row.get("selector"), str) or not row["selector"].strip()
            or "," in row["selector"] or "target" in row
        ):
            raise ValueError("one selector per target required")
        ids.add(key)
        targets[row["trigger"]].append(key)
    if not all(targets.values()):
        raise ValueError("declare click, hover and scroll-input targets")
    return views, targets


def _screen(report: Record) -> Record:
    widths = report.get("widths") or {}
    if not isinstance(widths, dict):
        widths = {}
    rows = [s for w in widths.values() if isinstance(w, dict) and isinstance(w.get("slices"), list)
            for s in (w.get("slices") or []) if isinstance(s, dict)]
    matched = sum(limits.passing_slice_agrees(s, require_metrics=True) for s in rows)
    samples = [layer.get("selfCalibration") for row in rows for layer in (row, row.get("rendered"))
               if isinstance(layer, dict)]
    repeat = [s["ssim"] for s in samples if isinstance(s, dict) and s.get("pass") is True
              and type(s.get("ssim")) in (int, float) and -1 <= s["ssim"] <= 1]
    return {"matched": matched, "slices": len(rows), "referenceSamples": len(repeat),
            "expectedSamples": len(samples), "referenceMinSsim": min(repeat, default=None),
            "widened": sum(bool(row.get("widened")) for row in rows)}


def _hover_rows(text: str) -> Counter[tuple[str, str]]:
    # Discovery can retain a different display name for the same selector.
    clean: Counter[tuple[str, str]] = Counter()
    for body in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        row = re.match(r"(.+) \([^)]+\) \[(\d+x\d+)\]\nselector: ([^\n]+)\n", body)
        if row is not None:
            name, viewport, selector = row.groups()
            clean[selector, viewport] += body.splitlines().count(f"✅ {name} clean [{viewport}]")
    return clean


def summarize(ref: Path, report: Record, expected: str) -> Record:
    """Consume a freshly regraded report only. Never raise the canonical tier."""
    completion = report["completion"]
    scope = report["scope"] if isinstance(report.get("scope"), dict) else {}
    widths = report["widths"] if isinstance(report.get("widths"), dict) else {}
    screens = _screen(report)
    checks = {
        "canonical": report["acceptance"]["accepted"] is True and completion["tier"] == "PASS",
        "responsive": scope.get("acceptanceScope") == "responsive" and limits.acceptance_scope_eligible(report)
        and all(isinstance(w, dict) and w.get("heightPass") is True and w.get("scrollStatus") == "measured"
                for w in widths.values()) and {str(w) for w in limits.CANONICAL_WIDTHS} <= widths.keys(),
        "static": 0 < screens["matched"] == screens["slices"],
        "sourceRepeat": 0 < screens["referenceSamples"] == screens["expectedSamples"],
        "plan": False, "hero": False, "scroll": False, "click": False, "hover": False,
    }
    result: Record = {"checks": checks, "screen": screens, "expectedSpecSha256": expected,
                      "wholeCloneCertified": False, "tier": "INCOMPLETE", "missing": []}
    try:
        raw = (ref / "transition-spec.json").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected:
            raise ValueError("transition-spec.json differs from the pinned plan")
        spec = json.loads(raw)
        views, targets = _targets(spec, report)
        urls = [report["refUrl"], report["implUrl"]]
        if _read(ref / "recon.json").get("url") != urls[0]:
            raise ValueError("reference URL mismatch")
        result.update(viewports=views, targets=targets, videoViewport=views[0], refUrl=urls[0])
        checks["plan"] = True
        selectors = {row["id"]: row["selector"] for row in spec["transitions"] if "selector" in row}
        files = ref / "transitions"
        families = completion.get("motionFamilies", {})
        for mode in ("video", "click", "hover"):
            family = "splash" if mode == "video" else mode
            viewport = views[0] if mode == "video" else ",".join(views)
            binding = _binding(report, digest, mode, urls, viewport)
            text = receipts._read_text(files / receipts.RESULT_FILES[family]) or ""
            if text.splitlines().count("# experience-sha256: " + binding) != 1:
                result["missing"].append(mode + " run binding")
                continue
            if mode == "video":
                checks["hero"] = families.get("splash", {}).get("status") == "pass"
                checks["scroll"] = families.get("scroll", {}).get("status") == "pass"
                for key in targets["scroll-input"]:
                    path = files / "video-motion" / "scroll-input" / key / "scroll-input-plan.json"
                    try:
                        view = _read(path)["viewport"]
                        correct = f"{view['width']}x{view['height']}" == views[0]
                    except _ERRORS:
                        correct = False
                    if not correct:
                        checks["scroll"] = False
                        result["missing"].append("scroll-input viewport " + key)
                continue
            if mode == "click":
                observed = Counter((r["id"], r["viewport"]) for r in receipts.click_rows(text)
                                   if r["word"] == "clean" and r["id"] in selectors
                                   and "selector: " + selectors[r["id"]] in r["text"].splitlines()
                                   and "# row experience-sha256: " + binding in r["text"].splitlines()
                                   and receipts._epoch(r["stamp"]) is not None)
            else:
                observed = _hover_rows(text)
            missing = [f"{mode} {key} [{view}]" for key in targets[mode] for view in views
                       if observed[key if mode == "click" else selectors[key], view] != 1]
            result["missing"].extend(missing)
            status = families.get(mode, {})
            sample = status.get("sampled", {})
            checks[mode] = (status.get("status") == "pass" and not missing
                            and sample.get("kept") == sample.get("total"))
        if all(checks.values()):
            result["tier"] = "PASS"
    except (*_ERRORS, AttributeError) as error:
        result["missing"].append(str(error))
    return result


def lines(summary: Record) -> list[str]:
    missing = [k for k, v in summary["checks"].items() if not v]
    return [f"Declared page experience — {summary['tier']}",
            "Unresolved checks — " + (", ".join(missing) or "none"),
            *["- " + item for item in summary["missing"]]]


if __name__ == "__main__":
    value = header(Path(sys.argv[1]), *sys.argv[2:])
    if value:
        print(value)
