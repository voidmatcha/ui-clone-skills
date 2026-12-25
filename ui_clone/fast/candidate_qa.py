"""Nominate a source-bound candidate and run fresh canonical QA against that build."""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import math
import mimetypes
import os
import re
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import unquote, urlsplit

from .clone_regression import compare_runs
from .recon import validate_component, validate_url
from .repair_cycle import _check_plan, _guard, _load

Record = dict[str, Any]
_HASH = re.compile(r"[a-f0-9]{64}\Z")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_build(observation: Path, build: str) -> tuple[Path, Record]:
    """Check every manifest path, including each directory, before serving anything."""
    root = observation.absolute().parent
    if any(p.is_symlink() for p in [root, *root.parents]):
        raise ValueError("build root contains a symlink")
    path = root / "build.json"
    if path.is_symlink():
        raise ValueError("symlink manifest")
    manifest, digest = _load(path)
    if digest != build or not manifest or "dist/index.html" not in manifest:
        raise ValueError("missing entry or manifest does not match observation build")
    for name, expected in manifest.items():
        rel = PurePosixPath(name)
        if (
            not name
            or rel.is_absolute()
            or ".." in rel.parts
            or "\\" in name
            or str(rel) != name
            or not isinstance(expected, str)
            or not _HASH.fullmatch(expected)
        ):
            raise ValueError("unsafe manifest entry")
        target = root / name
        if (
            not target.is_file()
            or any(p.is_symlink() for p in [target, *target.parents])
            or _sha(target) != expected
        ):
            raise ValueError("missing, changed, or symlink build input: " + name)
    return root, manifest


def _record(path: Path, plan: Record) -> tuple[Record, Record]:
    raw, digest = _load(path)
    if _guard(raw, plan) is not raw:
        raise ValueError("observation does not match the frozen plan")
    check = compare_runs(raw, raw)
    allowed = ("before:row-", "after:row-", "unmeasured-distance", "action-still-failing:")
    for reason in check["reasons"]:
        if not (
            reason == "unmeasured-distance"
            or reason.startswith("action-still-failing:")
            or (reason.startswith(allowed[:2]) and ":uncertain:" in reason)
        ):
            raise ValueError("invalid observation: " + reason)
    if raw["errors"]:
        raise ValueError("observation contains runtime or capture errors")
    if any(
        value is not None
        and (
            type(value) not in (int, float)
            or not math.isfinite(value)
            or not 0 <= value <= 2**53 - 1
        )
        for value in raw["distances"].values()
    ):
        raise ValueError("invalid distance measurement")
    root, _ = verify_build(path, raw["build"])
    return raw, dict(
        observation=str(path.absolute()), sha256=digest, root=str(root), build=raw["build"]
    )


def nominate(protocol: Path, baseline: Path, candidates: list[Path], digest: str) -> Record:
    """Choose a QA subject. A provisional nomination cannot authorize adoption."""
    plan, actual = _load(protocol)
    if actual != digest:
        raise ValueError("protocol SHA-256 mismatch")
    _check_plan(plan)
    validate_url(plan["site"])
    if not candidates:
        raise ValueError("at least one candidate is required")
    original, source = _record(baseline, plan)
    old = {(r["id"], r["group"], r["ref"]): r for r in original["rows"]}
    required = {k for k, r in old.items() if not r["issues"]}
    seen = {original["build"]}
    report: Record = dict(
        protocol=str(protocol.absolute()),
        protocolSha256=actual,
        site=plan["site"],
        baseline=source,
        candidates=[],
        nomination=None,
        adopted=False,
        acceptanceEligible=False,
        wholeCloneCertified=False,
        nominationReason="no candidate has a measured improvement without known losses",
        adoptionReason="no eligible candidate was nominated",
    )
    ranked = []
    for path in candidates:
        item: Record = dict(
            observation=str(path.absolute()),
            eligible=False,
            diagnosticOnly=True,
        )
        try:
            raw, receipt = _record(path, plan)
            item.update(receipt)
            if raw["build"] in seen:
                raise ValueError("reused build")
            seen.add(raw["build"])
            if not all(raw["actions"].values()):
                raise ValueError("candidate actions failed")
            new = {(r["id"], r["group"], r["ref"]): r for r in raw["rows"]}
            if set(old) != set(new):
                raise ValueError("different reference identity or frame coverage")
            valid = {k for k, r in new.items() if not r["issues"]}
            if not required.issubset(valid) or not required:
                raise ValueError("lost or absent common measured coverage")
            comparison = compare_runs(original, raw)
            pairs = [
                comparison_row
                for comparison_row in comparison["rows"]
                if comparison_row.get("status") in {"gain", "loss", "unchanged"}
            ]
            scores = [r["after"]["ssim"] - r["before"]["ssim"] for r in pairs]
            pixels = [r["before"]["ae"] - r["after"]["ae"] for r in pairs]
            score = math.fsum(scores) / len(scores)
            pixel = math.fsum(pixels) / len(pixels)
            losses = [r for r in comparison["reasons"] if "loss:" in r or r == "after:errors"]
            item.update(
                comparison=comparison,
                losses=losses,
                commonPairs=len(pairs),
                meanSsimGain=score,
                meanPixelGain=pixel,
                provisional=comparison["decision"] != "IMPROVED",
            )
            eligible = not losses and (
                comparison["decision"] == "IMPROVED"
                or (comparison["decision"] == "HOLD" and (score > 0 or score == 0 and pixel > 0))
            )
            item["eligible"] = eligible
            item["diagnosticOnly"] = item["provisional"] or not eligible
            if losses:
                item["nominationReason"] = "known paired losses prevent nomination"
            elif comparison["decision"] == "IMPROVED":
                item["nominationReason"] = "paired improvement is eligible for fresh QA"
            elif eligible:
                item["nominationReason"] = (
                    "positive measured pairs with unresolved evidence allow diagnostic QA only"
                )
            else:
                item["nominationReason"] = "no positive paired improvement"
            if eligible:
                ranked.append(((comparison["decision"] == "IMPROVED", score, pixel), item))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            item["rejected"] = str(exc)
            item["nominationReason"] = "invalid candidate evidence: " + str(exc)
        report["candidates"].append(item)
    if ranked:
        report["nomination"] = max(ranked, key=lambda item: item[0])[1]
        report["nominationReason"] = report["nomination"]["nominationReason"]
        report["adoptionReason"] = (
            "provisional comparison is diagnostic-only"
            if report["nomination"]["provisional"]
            else "fresh QA is required before adoption"
        )
    return report


@contextmanager
def preview(root: Path, manifest: Record) -> Iterator[str]:
    """Serve only unchanged files explicitly declared under dist in this manifest."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_HEAD(self) -> None:
            self._serve(False)

        def do_GET(self) -> None:
            self._serve(True)

        def _serve(self, body: bool) -> None:
            path = unquote(urlsplit(self.path).path)
            rel = PurePosixPath(path.lstrip("/"))
            if ".." in rel.parts or "\\" in path or path.startswith("//"):
                self.send_error(404)
                return
            key = "dist/" + (str(rel) if str(rel) != "." else "index.html")
            try:
                target = root / key
                if key not in manifest or any(p.is_symlink() for p in [target, *target.parents]):
                    raise ValueError("undeclared path")
                raw = target.read_bytes()
                if hashlib.sha256(raw).hexdigest() != manifest[key]:
                    raise ValueError("changed file")
            except (ValueError, OSError):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header(
                "Content-Type", mimetypes.guess_type(key)[0] or "application/octet-stream"
            )
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body:
                self.wfile.write(raw)

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def _save(path: Path, report: Record) -> None:
    with NamedTemporaryFile(dir=path.parent, mode="w") as temp:
        json.dump(report, temp, indent=2, allow_nan=False)
        temp.flush()
        os.link(temp.name, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidates", nargs="+", type=Path)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--component", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--scope", choices=("desktop", "responsive"), default="desktop")
    parser.add_argument("--ref-root", type=Path, default=Path("tmp/ref"))
    parser.add_argument("--entry-selector")
    parser.add_argument("--entry-target")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    owned_lock: Path | None = None
    try:
        validate_component(args.component)
        validate_component(args.session)
        ref = args.ref_root / args.component
        if args.out.exists() or (ref / "fast-qa.json").exists():
            raise ValueError("output or QA report already exists; use a new evidence directory")
        report = nominate(args.protocol, args.baseline, args.candidates, args.protocol_sha256)
        nominated = report["nomination"]
        if nominated is None:
            _save(args.out, report)
            print("candidate-qa: no eligible nomination")
            return 1
        recon, recon_digest = _load(ref / "recon.json")
        if recon.get("url") != report["site"]:
            raise ValueError("recon URL does not match the frozen protocol")
        observation = Path(nominated["observation"])
        root, manifest = verify_build(observation, nominated["build"])
        if args.out.resolve().is_relative_to(root) or ref.resolve().is_relative_to(root):
            raise ValueError("QA evidence must be outside the implementation inputs")
        if not args.out.parent.is_dir():
            raise ValueError("output directory does not exist")
        lock = ref / ".candidate-qa.lock"
        lock.mkdir()
        owned_lock = lock
        if (ref / "fast-qa.json").exists():
            raise ValueError("QA report already exists")
        from . import completion, qa

        with preview(root, manifest) as url:
            argv_qa = [
                report["site"],
                url,
                args.component,
                args.session,
                "--scope",
                args.scope,
                "--ref-root",
                str(args.ref_root),
                "--impl-root",
                str(root),
                "--jobs",
                "1",
            ]
            if args.entry_selector:
                argv_qa += ["--entry-selector", args.entry_selector]
            if args.entry_target:
                argv_qa += ["--entry-target", args.entry_target]
            qa_exit = qa.main(argv_qa)
            completion_exit = completion.main(
                [
                    args.component,
                    "--ref-root",
                    str(args.ref_root),
                    "--impl-root",
                    str(root),
                    "--criteria",
                ]
            )
        verify_build(observation, nominated["build"])
        verify_build(Path(report["baseline"]["observation"]), report["baseline"]["build"])
        if (
            _sha(observation) != nominated["sha256"]
            or _sha(ref / "recon.json") != recon_digest
            or _sha(args.protocol) != report["protocolSha256"]
            or _sha(Path(report["baseline"]["observation"])) != report["baseline"]["sha256"]
        ):
            raise ValueError("protocol, observation, or recon changed during final QA")
        result, stamp = _load(ref / "fast-qa.json")
        passed = (
            qa_exit == 0
            and completion_exit == 0
            and result.get("acceptance", {}).get("accepted") is True
            and result.get("completion", {}).get("tier") == "PASS"
        )
        adoption_reasons = []
        if qa_exit != 0:
            adoption_reasons.append("fresh QA did not pass")
        if completion_exit != 0:
            adoption_reasons.append("completion check did not pass")
        if result.get("acceptance", {}).get("accepted") is not True:
            adoption_reasons.append("fresh QA acceptance was not granted")
        if result.get("completion", {}).get("tier") != "PASS":
            adoption_reasons.append("fresh completion tier is not PASS")
        if nominated["provisional"]:
            adoption_reasons.append("provisional comparison is diagnostic-only")
        if nominated["losses"]:
            adoption_reasons.append("known paired losses prevent adoption")
        report.update(
            qaPassed=passed,
            adopted=passed and not nominated["provisional"] and not nominated["losses"],
            scope=args.scope,
            qa=dict(
                exit=qa_exit,
                completionExit=completion_exit,
                report=str((ref / "fast-qa.json").absolute()),
                sha256=stamp,
                reconSha256=recon_digest,
            ),
            adoptionReason=", ".join(adoption_reasons)
            or "fresh QA passed with a loss-free paired improvement",
            adoptionReasons=adoption_reasons,
        )
        _save(args.out, report)
        print("candidate-qa: QA", "PASS" if passed else "INCOMPLETE", "adopted", report["adopted"])
        return 0 if report["adopted"] else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print("candidate-qa: " + str(exc), file=sys.stderr)
        return 2
    finally:
        if owned_lock is not None:
            owned_lock.rmdir()


if __name__ == "__main__":
    raise SystemExit(main())
