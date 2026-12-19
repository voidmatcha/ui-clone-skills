"""Replay source-observed state obligations with real inputs, independent of pixel QA.

Run with ``python -m ui_clone.fast.runtime_states --help``. Specifications are
site-specific evidence: selectors and actions must come from reference observation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess  # noqa: S404 - exception handling for the existing browser wrapper
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard

from ui_clone.fast.recon import AgentBrowser
from ui_clone.impl_inputs import snapshot_impl_inputs


def sample_script(case: dict[str, Any]) -> str:
    """Read only declared state; never dispatch events or modify media playback."""
    config = json.dumps({key: case.get(key, []) for key in ("selector", "styles", "attributes")})
    return """(() => {
      const c = CONFIG, nodes = document.querySelectorAll(c.selector);
      if (nodes.length !== 1) return {count: nodes.length};
      const e = nodes[0], s = getComputedStyle(e);
      return {count: 1, styles: Object.fromEntries(c.styles.map(k => [k,s.getPropertyValue(k)])),
        attributes: Object.fromEntries(c.attributes.map(k => [k,e.getAttribute(k)])),
        video: e instanceof HTMLVideoElement ? {paused:e.paused, ended:e.ended,
          currentTime:e.currentTime, duration:e.duration, readyState:e.readyState,
          playbackRate:e.playbackRate, loop:e.loop} : null};
    })()""".replace("CONFIG", config)


def validate_spec(spec: Any) -> list[dict[str, Any]]:
    """Reject silent omissions, duplicate ids, and unsupported actions before capture."""
    if not isinstance(spec, dict) or spec.get("schemaVersion") != 1:
        raise ValueError("runtime-state spec requires schemaVersion 1")
    cases = spec.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must contain source-observed obligations")
    ids: set[str] = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"] \
                or case["id"] in ids:
            raise ValueError("case ids must be nonempty and unique")
        ids.add(case["id"])
        if not isinstance(case.get("sourceEvidence"), str) or not case["sourceEvidence"].strip():
            raise ValueError("each case needs a reference observation sourceEvidence")
        if not isinstance(case.get("selector"), str) or not case["selector"].strip():
            raise ValueError("each case needs one unique target selector")
        for key in ("styles", "attributes"):
            values = case.get(key, [])
            if not isinstance(values, list) or any(not isinstance(v, str) or not v for v in values):
                raise ValueError(f"{key} must be a string list")
        if not (case.get("styles") or case.get("attributes") or case.get("video")):
            raise ValueError("declare styles, attributes, or video evidence")
        if not isinstance(case.get("steps"), list) or len(case["steps"]) < 2:
            raise ValueError("retain at least baseline and action samples")
        for step in case["steps"]:
            if not isinstance(step, dict) or step.get("action") not in {"wait", "scroll", "hover", "click", "move"}:
                raise ValueError("steps require supported native input actions")
            wait = step.get("waitMs", 500)
            if type(wait) is not int or not 0 <= wait <= 30000:
                raise ValueError("waitMs must be 0..30000")
            action = step["action"]
            if action in {"hover", "click"} and not isinstance(step.get("selector"), str):
                raise ValueError("hover/click requires selector")
            if action == "scroll" and (step.get("direction") not in {"up", "down"}
                                       or type(step.get("pixels")) is not int or step["pixels"] < 0):
                raise ValueError("scroll requires direction and nonnegative pixels")
            if action == "move" and any(type(step.get(k)) is not int for k in ("x", "y")):
                raise ValueError("move requires integer x/y")
    return cases


def bind_source_evidence(cases: list[dict[str, Any]], base: Path) -> dict[str, Any]:
    """Bind each prior reference observation to bytes, resolving against the spec."""
    evidence = {}
    for case in cases:
        name, _, locator = case["sourceEvidence"].partition("#")
        path = (base / name).expanduser().resolve()
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        evidence[case["id"]] = {"path": str(path), "sha256": digest.hexdigest(),
                                "size": path.stat().st_size, "locator": locator}
    return evidence


def capture(browser: Any, url: str, case: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Fresh navigation per case retains reset behavior inside its declared steps."""
    trace: dict[str, Any] = {"url": url, "samples": []}
    try:
        browser.open(url)
        browser.set_viewport(width, height)
        browser.reload()
        browser.wait_ms(1000)
        trace["document"] = browser.eval_json("(() => ({url:location.href,title:document.title}))()")
        for step in case["steps"]:
            action = step["action"]
            args = {"scroll": ["scroll", str(step.get("direction")), str(step.get("pixels"))],
                    "hover": ["hover", str(step.get("selector"))],
                    "click": ["click", str(step.get("selector"))],
                    "move": ["mouse", "move", str(step.get("x")), str(step.get("y"))]}.get(action)
            if args:
                result = browser._run(args)
                if result.returncode:
                    raise RuntimeError(f"native {action} failed: {result.stderr[:300]}")
            browser.wait_ms(step.get("waitMs", 500))
            trace["samples"].append(browser.eval_json(sample_script(case)))
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        trace["error"] = str(exc)
    return trace


def _finite(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _valid_video(value: Any) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict) and all(type(value.get(k)) is bool for k in ("paused", "ended", "loop")) \
        and type(value.get("readyState")) is int and 0 <= value["readyState"] <= 4 \
        and _finite(value.get("currentTime")) and _finite(value.get("playbackRate"))


def _media_delta(before: dict[str, Any], after: dict[str, Any]) -> float | None:
    start, end = before.get("currentTime"), after.get("currentTime")
    if not _finite(start) or not _finite(end):
        return None
    assert isinstance(start, int | float) and isinstance(end, int | float)
    delta = float(end) - float(start)
    if delta < 0 and after.get("loop") and _finite(after.get("duration")):
        delta += float(after["duration"])
    return delta if delta >= 0 else None


def compare_case(case: dict[str, Any], reference: dict[str, Any], implementation: dict[str, Any]) -> dict[str, Any]:
    """Derive expectations only from valid reference changes and media observations."""
    row: dict[str, Any] = {"id": case["id"], "status": "PASS", "issues": []}
    def issue(status: str, reason: str) -> None:
        row["issues"].append(reason)
        # Missing evidence takes precedence over a negative behavioral observation.
        rank = {"PASS": 0, "MISMATCH": 1, "MISSING": 2, "UNMEASURABLE": 3}
        if rank[status] > rank[row["status"]]:
            row["status"] = status
    ref, impl = reference.get("samples", []), implementation.get("samples", [])
    if reference.get("error") or len(ref) != len(case["steps"]):
        issue("UNMEASURABLE", "reference capture incomplete")
        return row
    if any(not isinstance(sample, dict) for sample in ref):
        issue("UNMEASURABLE", "reference samples malformed")
        return row
    if implementation.get("error") or len(impl) != len(ref):
        issue("MISSING", "implementation capture incomplete")
        return row
    changed = False
    for index, (a, b) in enumerate(zip(ref, impl, strict=True)):
        if not isinstance(a, dict) or a.get("count") != 1:
            issue("UNMEASURABLE", f"reference target missing or ambiguous at step {index}")
            continue
        for group in ("styles", "attributes"):
            if index and any(a.get(group, {}).get(key) != ref[0].get(group, {}).get(key)
                             for key in case.get(group, [])):
                changed = True
        if not isinstance(b, dict) or b.get("count") != 1:
            issue("MISSING", f"implementation target missing or ambiguous at step {index}")
            continue
        for group in ("styles", "attributes"):
            for key in case.get(group, []):
                if key not in a.get(group, {}):
                    issue("UNMEASURABLE", f"reference {group}.{key} missing at step {index}")
                    continue
                expected = a[group][key]
                if key not in b.get(group, {}) or b[group][key] != expected:
                    issue("MISMATCH", f"{group}.{key} differs at step {index}")
                if index and expected != ref[0].get(group, {}).get(key):
                    changed = True
        if case.get("video"):
            va, vb = a.get("video"), b.get("video")
            if not _valid_video(va) or (va.get("readyState", 0) < 2 and not va.get("paused")):
                issue("UNMEASURABLE", f"reference video not ready at step {index}")
                continue
            if not _valid_video(vb) or (vb.get("readyState", 0) < 2 and not vb.get("paused")):
                issue("MISSING", f"implementation video not ready at step {index}")
                continue
            assert isinstance(va, dict) and isinstance(vb, dict)
            for field in ("paused", "ended", "loop", "playbackRate"):
                if index and va.get(field) != (ref[0].get("video") or {}).get(field):
                    changed = True
                if va.get(field) != vb.get(field):
                    issue("MISMATCH", f"video.{field} differs at step {index}")
            if index and isinstance(ref[index - 1].get("video"), dict) \
                    and isinstance(impl[index - 1].get("video"), dict):
                previous_ref, previous_impl = ref[index - 1]["video"], impl[index - 1]["video"]
                da, db = _media_delta(previous_ref, va), _media_delta(previous_impl, vb)
                # Progress is meaningful only for an interval with no intervening input.
                if case["steps"][index]["action"] == "wait":
                    if da is None or db is None:
                        issue("UNMEASURABLE", f"video interval unavailable at step {index}")
                    elif va.get("paused") and previous_ref.get("paused"):
                        if da > .08:
                            issue("UNMEASURABLE", f"reference paused video still progresses at step {index}")
                        elif db > .08:
                            issue("MISMATCH", f"paused video progresses at step {index}")
                    elif not va.get("paused") and not previous_ref.get("paused"):
                        changed = True
                        if da < .1:
                            issue("UNMEASURABLE", f"reference video makes no progress at step {index}")
                        elif db < .1 or abs(db - da) > max(.25, da * .5):
                            issue("MISMATCH", f"video progress differs at step {index}")
    if not changed and row["status"] == "PASS":
        issue("UNMEASURABLE", "no source state change or stable media interval established")
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference_url")
    parser.add_argument("implementation_url")
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--session", required=True)
    parser.add_argument("--impl-root", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args(argv)
    try:
        raw = args.spec.read_bytes()
        cases = validate_spec(json.loads(raw))
        evidence = bind_source_evidence(cases, args.spec.resolve().parent)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    fingerprint = snapshot_impl_inputs(args.impl_root, [args.output])
    report: dict[str, Any] = {"schemaVersion": 1, "kind": "runtime-states", "scope": "declared-cases-only",
        "capturedAt": datetime.now(UTC).isoformat(), "referenceUrl": args.reference_url,
        "implementationFingerprint": fingerprint, "sourceEvidence": evidence,
        "implementationUrl": args.implementation_url, "specPath": str(args.spec.resolve()), "specSha256": hashlib.sha256(raw).hexdigest(),
        "viewport": {"width": args.width, "height": args.height}, "cases": []}
    for case in cases:
        traces = []
        for role, url in (("ref", args.reference_url), ("impl", args.implementation_url)):
            browser = AgentBrowser(f"{args.session}-{role}")
            try:
                traces.append(capture(browser, url, case, args.width, args.height))
            finally:
                try:
                    browser.close()
                except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    traces[-1]["cleanupError"] = str(exc)
        report["cases"].append({**compare_case(case, *traces), "sourceEvidence": case["sourceEvidence"],
                                "definition": case, "reference": traces[0], "implementation": traces[1]})
    try:
        evidence_stable = evidence == bind_source_evidence(cases, args.spec.resolve().parent) \
            and raw == args.spec.read_bytes()
    except OSError:
        evidence_stable = False
    report["inputsStable"] = evidence_stable and not fingerprint.get("error") \
        and fingerprint == snapshot_impl_inputs(args.impl_root, [args.output])
    report["status"] = "PASS" if report["inputsStable"] and all(
        row["status"] == "PASS" for row in report["cases"]) else "INCOMPLETE"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"runtime-states: {report['status']}; report: {args.output}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
