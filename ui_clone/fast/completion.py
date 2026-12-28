"""`python -m ui_clone.fast completion <component>`: the final tier, computed after the motion checks.

Fast QA writes ``completion`` into ``fast-qa.json`` when it finishes, which is usually before
``video-motion-compare``, ``click-state-compare`` and ``hover-state-compare`` have run, so that block
can describe older motion files. Run this last: it re-derives the tier from the stored Fast QA rows and
the ``transitions/*-result.txt`` files as they are now (a result older than the newest implementation
input is stale), verifies final scope and source fingerprints through the shared acceptance checker,
rewrites the block and the report's ``fast-qa.md`` header, and prints the one tier.
Exit 0 only for an accepted ``PASS``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from ui_clone import build_stamp
from ui_clone.completion import check_completion
from ui_clone.fast import checker_limits, experience, motion_inventory
from ui_clone.fast.recon import validate_component
from ui_clone.impl_inputs import snapshot_impl_inputs


def _rewrite(path: Path, text: str) -> None:
    """Write ``text`` and keep the file's modification time, so the refresh cannot hide later source edits."""
    try:
        stat = path.stat()
    except OSError:
        stat = None
    path.write_text(text, encoding="utf-8")
    if stat is not None:
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def refresh_report_files(ref_dir: Path, impl_root: Path | None = None, *,
                         experience_sha256: str | None = None) -> dict[str, Any]:
    from ui_clone.fast import fidelity, gpu_track, qa

    path = ref_dir / "fast-qa.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError(f"{path} is not a Fast QA report")
    inputs = report.get("implementationInputs")
    recorded_root = inputs.get("root") if isinstance(inputs, dict) else None
    root = impl_root
    if root is None:
        project_root = ref_dir.parents[2] if len(ref_dir.parents) > 2 else ref_dir.parent
        root = Path(recorded_root) if isinstance(recorded_root, str) else project_root / "impl"
    acceptance = check_completion(ref_dir, root)
    completion = acceptance["completion"]
    if not isinstance(completion, dict):
        completion = {
            "tier": checker_limits.TIER_INCOMPLETE, "incompleteReasons": [],
            "checkerLimits": [], "notMeasured": [],
        }
    report["completion"] = {**completion, "gradedBy": build_stamp.checker_stamp()}
    report["acceptance"] = {key: acceptance[key] for key in ("accepted", "reason", "wholeCloneCertified")}
    if not acceptance["accepted"]:
        report["completion"]["tier"] = checker_limits.TIER_INCOMPLETE
        reasons = report["completion"].setdefault("incompleteReasons", [])
        if acceptance["reason"] not in reasons:
            reasons.append(acceptance["reason"])
    noise = report.get("noiseBound")
    report["verdict"] = (
        "PASS" if report.get("pass") else "NOISE-BOUND"
        if isinstance(noise, dict) and noise.get("onlyNoiseBound") else "FAIL"
    )
    if report["verdict"] == checker_limits.TIER_PASS or report["completion"]["tier"] == checker_limits.TIER_LIMITS:
        report["verdict"] = report["completion"]["tier"]
    if isinstance(report.get("scope"), dict):
        report["scope"]["completionTier"] = report["completion"]["tier"]
    report["motionReview"] = motion_inventory.review(ref_dir, report)
    report["gpuTrack"] = gpu_track.build_track(qa.load_recon(ref_dir), report)
    # Acceptance can stop at a motion failure before it checks the source snapshot.
    # A separate visual result must still refer to the implementation being reviewed.
    excluded = inputs.get("excludedPaths", []) if isinstance(inputs, dict) else []
    report["visualInputsCurrent"] = acceptance["accepted"] or bool(
        isinstance(inputs, dict) and not inputs.get("error") and inputs.get("files")
        and isinstance(excluded, list) and all(isinstance(path, str) for path in excluded)
        and snapshot_impl_inputs(root, (Path(path) for path in excluded)) == inputs
    )
    report["fidelity"] = fidelity.summarize(report)
    previous = report.pop("experience", None)
    if experience_sha256 is None and isinstance(previous, dict):
        experience_sha256 = previous.get("expectedSpecSha256")
    if experience_sha256 is not None:
        report["experience"] = experience.summarize(ref_dir, report, experience_sha256)
    _rewrite(path, json.dumps(report, indent=2) + "\n")
    _rewrite(ref_dir / "fast-qa.md", qa.build_markdown(report))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast completion")
    parser.add_argument("component")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--impl-root", default=None, help="implementation root when the report did not record one")
    parser.add_argument("--criteria", action="store_true", help="show independent agreement and coverage counts")
    parser.add_argument("--require-experience", metavar="SPEC_SHA256",
                        help="also require responsive QA and bound intro, scroll, click and hover evidence")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        validate_component(args.component)
        ref_dir = Path(args.ref_root) / args.component
        report = refresh_report_files(ref_dir, Path(args.impl_root) if args.impl_root else None,
                                      experience_sha256=args.require_experience)
    except (OSError, ValueError) as exc:
        print(f"completion: {exc}", file=sys.stderr)
        return 2
    from ui_clone.fast import qa_report

    print("\n".join([*qa_report.completion_lines(report["completion"]), *build_stamp.checker_lines(report)]))
    print(motion_inventory.disclosure(report))
    if "experience" in report:
        print("\n".join(experience.lines(report["experience"])))
    if args.criteria:
        from ui_clone.fast import fidelity

        print("\n".join(fidelity.criteria_lines(report["fidelity"])))
    if args.require_experience is not None and report["experience"]["tier"] != "PASS":
        return 1
    return 0 if report["acceptance"]["accepted"] and report["completion"]["tier"] == checker_limits.TIER_PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
