#!/usr/bin/env python3
"""Measure seeded local scroll states with strict endpoint acceptance preserved."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sys
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SIDES = ("ref", "impl", "repeat")
POSITIONS = (0, 360, 0)
STATES = frozenset(
    (
        "hit",
        "no-hit",
        "transparent",
        "offscreen",
        "zero-size",
        "display-none",
        "visibility-hidden",
        "detached",
        "selector-lost",
        "absent",
    )
)
GROUPS = {
    "appearance": ("faded", "display", "visibility", "outside", "size", "hit", "absent"),
    "lifecycle": (
        "detach",
        "lost",
        "wrong-exit",
        "wrong-return",
        "varied",
        "replace",
        "persistent",
    ),
}
Record = dict[str, Any]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def input_hashes(paths: list[Path]) -> Record:
    result: Record = {}
    for path in paths:
        try:
            result[str(path)] = digest(path)
        except OSError:
            result[str(path)] = None
    return result


def input_changes(before: Record, after: Record) -> list[str]:
    return sorted(
        k
        for k in before.keys() | after.keys()
        if not before.get(k) or before.get(k) != after.get(k)
    )


def fixture(group: str, side: str) -> str:
    """Build one self-contained document with one isolated subject per selector."""
    if group not in GROUPS or side not in SIDES:
        raise ValueError("unknown local fixture")
    subjects = []
    for index, name in enumerate(GROUPS[group]):
        if name == "absent":
            continue
        subjects.append(
            f'<div class="holder" style="top:{100 + index * 70}px">'
            f'<div id="{name}" class="subject">Order item {index + 1}</div></div>'
        )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Order details</title>
<style>
*{box-sizing:border-box}body{height:2200px;margin:0;background:#152839;color:#edf6fc;font:16px system-ui}
#anchor{position:fixed;top:16px;left:24px;width:190px;height:45px;background:#3879a4;color:white;border:0}
.holder{position:fixed;left:24px;width:260px;height:52px}.subject{width:260px;height:52px;padding:12px;background:#244c6b}
</style><button id="anchor">Review order</button>"""
        + "".join(subjects)
        + """<script>(() => {
const group = """
        + json.dumps(group)
        + "; const side = "
        + json.dumps(side)
        + ";\n"
        + """
const names = """
        + json.dumps(GROUPS[group])
        + """;
const nodes = new Map(names.map(name => [name, document.getElementById(name)]));
const holders = new Map(names.map(name => [name, nodes.get(name)?.parentElement]));
let departed = false;
addEventListener('scroll', () => {
 const away = scrollY === 360;
 if (scrollY !== 0 && !away) return;
 for (const name of names) {
  const node = nodes.get(name), holder = holders.get(name);
  if (!node || !holder) continue;
  if (name === 'replace' && side === 'impl' && away && !departed) {
   const replacement = node.cloneNode(true);
   node.replaceWith(replacement); nodes.set(name, replacement); continue;
  }
  node.style.cssText = ''; holder.style.opacity = '';
  if (name === 'wrong-return' && side === 'impl' && !away && departed) {
   node.style.display = 'none'; continue;
  }
  if (!away) {
   if (!node.isConnected) holder.append(node);
   node.className = 'subject'; continue;
  }
  if (name === 'faded') holder.style.opacity = '0';
  if (name === 'display' || name === 'wrong-return') node.style.display = 'none';
  if (name === 'visibility') {
   if (side === 'impl') node.style.display = 'none'; else node.style.visibility = 'hidden';
  }
  if (name === 'outside') {
   if (side === 'impl') holder.style.opacity = '0'; else node.style.transform = 'translateX(-3000px)';
  }
  if (name === 'size') {
   if (side === 'impl') holder.style.opacity = '0';
   else {node.style.width = '0'; node.style.padding = '0'; node.style.overflow = 'hidden';}
  }
  if (name === 'hit' && side !== 'impl') node.style.pointerEvents = 'none';
  if (name === 'detach') node.remove();
  if (name === 'lost') node.className = 'unmatched';
  if (name === 'wrong-exit') {
   if (side === 'impl') node.style.display = 'none'; else node.remove();
  }
  if (name === 'varied') {
   if (side === 'repeat') holder.style.opacity = '0'; else node.style.display = 'none';
  }
 }
 departed ||= away;
});
})();</script></html>"""
    )


def selector(name: str) -> str:
    return ".subject#lost" if name == "lost" else "#" + name


def expectations(group: str) -> list[Record]:
    """Ground truth from the named mutation operators, fixed before measurement."""
    rows = []
    appearance = {
        "faded": ("transparent", "transparent", "transparent"),
        "display": ("display-none", "display-none", "display-none"),
        "visibility": ("visibility-hidden", "display-none", "visibility-hidden"),
        "outside": ("offscreen", "transparent", "offscreen"),
        "size": ("zero-size", "transparent", "zero-size"),
        "hit": ("no-hit", "hit", "no-hit"),
        "absent": ("absent", "absent", "absent"),
    }
    lifecycle = {
        "detach": ("detached", "detached", "detached"),
        "lost": ("selector-lost", "selector-lost", "selector-lost"),
        "wrong-exit": ("detached", "display-none", "detached"),
        "wrong-return": ("display-none", "display-none", "display-none"),
        "varied": ("display-none", "display-none", "transparent"),
        "replace": ("hit", "hit", "hit"),
        "persistent": ("hit", "hit", "hit"),
    }
    for step in range(3):
        for name in GROUPS[group]:
            values = dict.fromkeys(SIDES, "hit")
            if step == 1:
                values = dict(
                    zip(
                        SIDES,
                        (appearance if group == "appearance" else lifecycle)[name],
                        strict=True,
                    )
                )
            elif name == "absent":
                values = dict.fromkeys(SIDES, "absent")
            elif step == 2 and name == "wrong-return":
                values["impl"] = "display-none"
            status = (
                "reference-varied"
                if values["ref"] != values["repeat"]
                else "different"
                if values["ref"] != values["impl"]
                else "same"
            )
            if name == "absent" or (name == "replace" and step > 0):
                status = "unresolved"
            rows.append(dict(step=step, selector=selector(name), status=status, values=values))
    return rows


def score_report(report: Any, expected: list[Record], exit_code: int) -> Record:
    """Count missing cells as inconclusive, preserving definite assertion failures."""
    missing: list[Record] = []
    failed: list[Record] = []
    checked = 0
    if not isinstance(report, dict) or not isinstance(report.get("points"), list):
        return dict(
            status="inconclusive", checked=0, expected=len(expected), failed=[], missing=expected
        )
    if report.get("acceptanceEligible") is not False or report.get("diagnosticOnly") is not True:
        failed.append(dict(reason="diagnostic acceptance envelope changed"))
    if report.get("status") != "incomplete" or exit_code != 2:
        failed.append(dict(reason="hidden subjects must retain an incomplete strict endpoint"))
    points = report["points"]
    if len(points) != 3 or [p.get("position") for p in points if isinstance(p, dict)] != list(
        POSITIONS
    ):
        missing = expected
    else:
        for want in expected:
            point = points[want["step"]]
            actual = point.get("selectorStates")
            if not isinstance(actual, list):
                missing.append(want)
                continue
            matches = [
                v for v in actual if isinstance(v, dict) and v.get("selector") == want["selector"]
            ]
            if len(matches) != 1:
                missing.append(want)
                continue
            row = matches[0]
            values = row.get("values")
            if (
                not isinstance(values, dict)
                or set(values) != set(SIDES)
                or any(not isinstance(v, str) or v not in STATES for v in values.values())
                or row.get("status") not in ("same", "different", "reference-varied", "unresolved")
            ):
                missing.append(want)
                continue
            checked += 1
            if row["status"] != want["status"] or values != want["values"]:
                failed.append(dict(expected=want, observed=row))
            if point.get("acceptanceEligible") is not False:
                failed.append(dict(step=want["step"], reason="point acceptance envelope changed"))
    status = "failed" if failed else "inconclusive" if missing else "passed"
    return dict(
        status=status, checked=checked, expected=len(expected), failed=failed, missing=missing
    )


def path_expectations(group: str) -> list[Record]:
    points = expectations(group)
    rows = []
    for start, end in ((0, 1), (1, 2), (0, 2)):
        for name in GROUPS[group]:
            path = [
                r for r in points if start <= r["step"] <= end and r["selector"] == selector(name)
            ]
            values = {side: [r["values"][side] for r in path] for side in SIDES}
            status = (
                "unresolved"
                if any(r["status"] == "unresolved" for r in path)
                else "reference-varied"
                if values["ref"] != values["repeat"]
                else "different"
                if values["ref"] != values["impl"]
                else "same"
            )
            rows.append(
                dict(
                    kind="return" if end - start > 1 else "step",
                    start=start,
                    end=end,
                    selector=selector(name),
                    values=values,
                    status=status,
                )
            )
    return rows


def score_paths(report: Any, group: str, exit_code: int) -> Record:
    """Score full state paths independently of individual fixed samples."""
    expected = path_expectations(group)
    failed: list[Record] = []
    missing: list[Record] = []
    checked = 0
    transition = report.get("stateTransitions") if isinstance(report, dict) else None
    if isinstance(transition, dict) and (
        transition.get("diagnosticOnly") is not True
        or transition.get("acceptanceEligible") is not False
    ):
        failed.append(dict(reason="path acceptance envelope changed"))
    if not isinstance(transition, dict) or not isinstance(transition.get("events"), list):
        missing = expected
    else:
        events = transition["events"]
        for want in expected:
            matches = [
                r
                for r in events
                if isinstance(r, dict)
                and type(r.get("start")) is int
                and type(r.get("end")) is int
                and all(r.get(k) == want[k] for k in ("kind", "start", "end", "selector"))
            ]
            if len(matches) != 1:
                missing.append(want)
                continue
            row = matches[0]
            values = row.get("values")
            if (
                not isinstance(values, dict)
                or set(values) != set(SIDES)
                or any(
                    not isinstance(v, list)
                    or len(v) != want["end"] - want["start"] + 1
                    or any(not isinstance(s, str) or s not in STATES for s in v)
                    for v in values.values()
                )
                or row.get("status") not in ("same", "different", "reference-varied", "unresolved")
            ):
                missing.append(want)
                continue
            checked += 1
            if any(row[k] != want[k] for k in want):
                failed.append(dict(expected=want, observed=row))
        if len(events) != len(expected) + 3:
            missing.append(dict(reason="expected seeded paths and three anchor paths"))
        for start, end in ((0, 1), (1, 2), (0, 2)):
            anchor = [
                r
                for r in events
                if isinstance(r, dict)
                and type(r.get("start")) is int
                and type(r.get("end")) is int
                and r.get("selector") == "#anchor"
                and r.get("start") == start
                and r.get("end") == end
            ]
            if (
                len(anchor) != 1
                or anchor[0].get("status") != "same"
                or anchor[0].get("kind") != ("return" if end - start > 1 else "step")
                or anchor[0].get("values") != {s: ["hit"] * (end - start + 1) for s in SIDES}
            ):
                missing.append(dict(reason="anchor path unavailable", start=start, end=end))
    if isinstance(report, dict):
        if (
            report.get("acceptanceEligible") is not False
            or report.get("diagnosticOnly") is not True
            or report.get("status") != "incomplete"
            or exit_code != 2
        ):
            failed.append(dict(reason="strict diagnostic envelope changed"))
        if not isinstance(report.get("issues"), list) or report["issues"]:
            missing.append(dict(reason="visit or capture integrity unavailable"))
    return dict(
        status="failed" if failed else "inconclusive" if missing else "passed",
        checked=checked,
        expected=len(expected),
        failed=failed,
        missing=missing,
    )


def summarize(cases: list[Record]) -> Record:
    states = Counter(
        result["status"] for case in cases for result in (case["result"], case["pathResult"])
    )
    groups = Counter(case.get("group") for case in cases)
    status = (
        "failed"
        if states["failed"]
        else "inconclusive"
        if groups != Counter(GROUPS.keys()) or states["inconclusive"]
        else "passed"
    )
    return dict(
        status=status,
        pages=len(cases),
        requiredPages=len(GROUPS),
        checked=sum(c["result"]["checked"] for c in cases),
        failed=sum(len(c["result"]["failed"]) for c in cases),
        missing=sum(len(c["result"]["missing"]) for c in cases),
        pathChecked=sum(c["pathResult"]["checked"] for c in cases),
        pathFailed=sum(len(c["pathResult"]["failed"]) for c in cases),
        pathMissing=sum(len(c["pathResult"]["missing"]) for c in cases),
    )


def run_case(base: str, group: str, out: Path) -> Record:
    sys.path.insert(0, str(ROOT))
    from ui_clone.fast import scroll_settle

    args = [
        base + group + "/ref",
        base + group + "/impl",
        "--positions",
        "0,360",
        "--return",
        "--selector",
        "#anchor",
        "--width",
        "800",
        "--height",
        "740",
        "--ready-ms",
        "300",
        "--wait-ms",
        "450",
        "--quiet-ms",
        "100",
        "--timeout-ms",
        "1400",
        "--out",
        str(out),
    ]
    for name in GROUPS[group]:
        args += ["--inspect", selector(name)]
    expected = expectations(group)
    try:
        with (
            out.with_suffix(".log").open("x") as log,
            contextlib.redirect_stdout(log),
            contextlib.redirect_stderr(log),
        ):
            code = scroll_settle.main(args)
        report = json.loads((out / "report.json").read_bytes())
        result = score_report(report, expected, code)
        return dict(
            group=group,
            exitCode=code,
            result=result,
            pathResult=score_paths(report, group, code),
            report="report.json",
            args=args,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return dict(
            group=group,
            result=score_report(None, expected, 2),
            pathResult=score_paths(None, group, 2),
            error=type(exc).__name__ + ": " + str(exc),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for every attempt")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be a new directory")
    out.mkdir(parents=True)
    pages = out / "fixtures"
    pages.mkdir()
    bodies = {}
    for group in GROUPS:
        for side in SIDES:
            raw = fixture(group, side).encode()
            (pages / (group + "-" + side + ".html")).write_bytes(raw)
            bodies[(group, side)] = raw
    reference_calls: Counter[str] = Counter()
    visits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            parts = self.path.strip("/").split("/")
            if len(parts) != 2 or parts[0] not in GROUPS or parts[1] not in ("ref", "impl"):
                self.send_error(404)
                return
            group, side = parts
            if side == "ref":
                reference_calls[group] += 1
                side = "ref" if reference_calls[group] == 1 else "repeat"
            visits.append([group, side])
            raw = bodies[(group, side)]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

    cases = []
    sources = [
        Path(__file__),
        ROOT / "scripts/extract/scroll-settle.mjs",
        *sorted((ROOT / "ui_clone/fast").glob("scroll_*.py")),
        *sorted(pages.glob("*.html")),
    ]
    before = input_hashes(sources)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}/"
            for group in GROUPS:
                case = run_case(base, group, out / group)
                wanted = [[group, side] for side in SIDES]
                if [v for v in visits if v[0] == group] != wanted:
                    case["result"]["missing"].append({"reason": "visit sequence differs"})
                    if case["result"]["status"] != "failed":
                        case["result"]["status"] = "inconclusive"
                    case["pathResult"]["missing"].append({"reason": "visit sequence differs"})
                    if case["pathResult"]["status"] != "failed":
                        case["pathResult"]["status"] = "inconclusive"
                    case["visitIssue"] = (
                        "expected one reference, one implementation and one reference revisit"
                    )
                cases.append(case)
                print(group, case["result"]["status"], flush=True)
        finally:
            server.shutdown()
            thread.join(timeout=5)
    after = input_hashes(sources)
    changed = input_changes(before, after)
    summary = summarize(cases)
    if changed and summary["status"] != "failed":
        summary["status"] = "inconclusive"
    report: Record = dict(
        schemaVersion=1,
        diagnosticOnly=True,
        acceptanceEligible=False,
        cases=cases,
        summary=summary,
        visits=visits,
        inputs=dict(before=before, after=after, changed=changed),
        evidence={
            str(p.relative_to(out)): digest(p) for p in sorted(out.rglob("*")) if p.is_file()
        },
        limits=[
            "Seeded local DOM examples only. No live-site success rate or full clone acceptance is established.",
            "State observations do not prove painted pixels or animation equivalence.",
        ],
    )
    (out / "benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
    return {"passed": 0, "failed": 1, "inconclusive": 2}[report["summary"]["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
