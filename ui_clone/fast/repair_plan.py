"""Build a compact, machine-readable repair queue from default-flow QA artifacts.

This does not edit a clone. It removes the manual routing step between a failed
checker and the smallest diagnostic/rerun command, so an implementation agent
can fix one source defect and immediately remeasure only that signal.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
VISUAL_DEBUG_SCRIPTS = REPO_ROOT / "skills" / "visual-debug" / "scripts"


def _q(value: str | Path) -> str:
    return shlex.quote(str(value))


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _failed_fast_qa(
    qa: dict[str, Any],
    *,
    qa_path: Path,
    ref_url: str,
    impl_url: str,
    component: str,
    session: str,
    ref_root: Path,
    impl_root: Path | None,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    health_value = qa.get("health")
    health: dict[str, Any] = health_value if isinstance(health_value, dict) else {}
    for check in health.get("checks", []):
        if isinstance(check, dict) and check.get("pass") is False:
            issues.append(
                {
                    "kind": "health",
                    "target": str(check.get("name") or "unknown"),
                    "detail": str(check.get("detail") or "health check failed"),
                    "evidence": str(qa_path),
                }
            )

    widths_value = qa.get("widths")
    widths: dict[str, Any] = widths_value if isinstance(widths_value, dict) else {}
    for width, report in widths.items():
        if not isinstance(report, dict) or report.get("pass") is not False:
            continue
        failed_slices = [
            row
            for row in report.get("slices", [])
            if isinstance(row, dict) and row.get("pass") is False
        ]
        worst = max(
            failed_slices,
            key=lambda row: float(row.get("diffFraction") or 0.0),
            default=None,
        )
        rerun = (
            f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
            f"{_q(component)} {_q(session + '-repair-' + str(width))} "
            f"--ref-root {_q(ref_root)} --widths {_q(str(width))}"
        )
        if impl_root is not None:
            rerun += f" --impl-root {_q(impl_root)}"
        issue: dict[str, Any] = {
            "kind": "static-width",
            "target": str(width),
            "detail": (
                f"document heights ref={report.get('docHeightRef')} impl={report.get('docHeightImpl')}; "
                f"{len(failed_slices)} failing slice(s)"
            ),
            "evidence": str(qa_path),
            "rerunCommand": rerun,
        }
        if worst and worst.get("diffPath"):
            diff_path = Path(str(worst["diffPath"]))
            issue["diffPath"] = str(diff_path)
            offset = int(worst.get("offset") or 0)
            issue["diagnosisCommand"] = (
                f"VIEW_W={_q(str(width))} VIEW_H=900 SCROLL_Y={offset} "
                f"bash {_q(VISUAL_DEBUG_SCRIPTS / 'auto-diagnose.sh')} "
                f"{_q(session + '-diag-' + str(width))} {_q(ref_url)} {_q(impl_url)} {_q(diff_path)}"
            )
        issues.append(issue)

    for index, gpu in enumerate(qa.get("gpu", [])):
        if isinstance(gpu, dict) and gpu.get("verdict") == "fail":
            issues.append(
                {
                    "kind": "gpu",
                    "target": str(gpu.get("selector") or index),
                    "detail": str(gpu.get("reason") or "GPU check failed"),
                    "evidence": str(qa_path),
                    "rerunCommand": (
                        f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
                        f"{_q(component)} {_q(session + '-repair-gpu')} --ref-root {_q(ref_root)}"
                        + (f" --impl-root {_q(impl_root)}" if impl_root is not None else "")
                    ),
                }
            )
    if qa.get("pass") is False and not issues:
        rerun = (
            f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
            f"{_q(component)} {_q(session + '-repair-qa')} --ref-root {_q(ref_root)}"
        )
        if impl_root is not None:
            rerun += f" --impl-root {_q(impl_root)}"
        issues.append(
            {
                "kind": "qa-unclassified",
                "target": "fast-qa.json",
                "detail": "Fast QA failed without a routable failing row; rerun to refresh evidence",
                "evidence": str(qa_path),
                "rerunCommand": rerun,
            }
        )
    return issues


_CLICK_RESULT_RE = re.compile(
    r"^(?P<icon>❌|⚠️)\s+(?P<target>.+?)\s+(?P<status>divergence|UNMEASURABLE)\b",
    re.MULTILINE,
)
_TRAJECTORY_FAIL_RE = re.compile(r"^\|\s*([0-9]+)%\s*\|.*?❌", re.MULTILINE)


def _failed_clicks(
    path: Path,
    *,
    ref_url: str,
    impl_url: str,
    session: str,
    ref_dir: Path,
) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for match in _CLICK_RESULT_RE.finditer(text):
        target_id = match.group("target")
        status = match.group("status")
        key = (target_id, status)
        if key in seen:
            continue
        seen.add(key)
        safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", target_id)
        target_dir = ref_dir / "transitions" / "click-state" / safe_name
        issues.append(
            {
                "kind": "click" if status == "divergence" else "click-unmeasurable",
                "target": target_id,
                "detail": (
                    "measured click-state video divergence"
                    if status == "divergence"
                    else "click-state capture was unmeasurable; rerun before judging fidelity"
                ),
                "evidence": str(target_dir / "result.txt"),
                "diffPath": str(target_dir / "diff-frames"),
                "rerunCommand": (
                    f"CLICK_TARGET_IDS={_q(target_id)} bash "
                    f"{_q(VISUAL_DEBUG_SCRIPTS / 'click-state-compare.sh')} {_q(ref_url)} {_q(impl_url)} "
                    f"{_q(session + '-repair-click')} {_q(ref_dir)}"
                ),
            }
        )
    return issues


def _failed_trajectory(
    path: Path,
    *,
    ref_url: str,
    impl_url: str,
    session: str,
    ref_dir: Path,
) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    issues: list[dict[str, Any]] = []
    for point in dict.fromkeys(_TRAJECTORY_FAIL_RE.findall(text)):
        diff_path = ref_dir / "transitions" / "trajectory" / "diff" / f"{point}.png"
        issue: dict[str, Any] = {
                "kind": "scroll-trajectory",
                "target": f"{point}%",
                "detail": "scroll trajectory sample exceeded the AE ceiling",
                "evidence": str(path),
                "rerunCommand": (
                    f"bash {_q(VISUAL_DEBUG_SCRIPTS / 'video-motion-compare.sh')} "
                    f"{_q(ref_url)} {_q(impl_url)} {_q(session + '-repair-motion')} {_q(ref_dir)}"
                ),
            }
        if diff_path.is_file():
            issue["diffPath"] = str(diff_path)
            issue["diagnosisCommand"] = (
                f"SCROLL_PCT={point} bash {_q(VISUAL_DEBUG_SCRIPTS / 'auto-diagnose.sh')} "
                f"{_q(session + '-diag-scroll-' + point)} {_q(ref_url)} {_q(impl_url)} {_q(diff_path)}"
            )
        issues.append(issue)
    return issues


def build_repair_plan(
    ref_url: str,
    impl_url: str,
    component: str,
    session: str,
    *,
    ref_root: Path,
    impl_root: Path | None = None,
) -> dict[str, Any]:
    ref_dir = ref_root / component
    qa_path = ref_dir / "fast-qa.json"
    qa = _load_json(qa_path)
    issues: list[dict[str, Any]] = []
    qa_valid = (
        qa is not None
        and isinstance(qa.get("pass"), bool)
        and isinstance(qa.get("health"), dict)
        and isinstance(qa.get("widths"), dict)
        and bool(qa.get("widths"))
        and isinstance(qa.get("gpu"), list)
    )
    if qa_valid and qa is not None:
        issues.extend(
            _failed_fast_qa(
                qa,
                qa_path=qa_path,
                ref_url=ref_url,
                impl_url=impl_url,
                component=component,
                session=session,
                ref_root=ref_root,
                impl_root=impl_root,
            )
        )
    else:
        rerun = (
            f"python -m ui_clone.fast qa {_q(ref_url)} {_q(impl_url)} "
            f"{_q(component)} {_q(session + '-repair-qa')} --ref-root {_q(ref_root)}"
        )
        if impl_root is not None:
            rerun += f" --impl-root {_q(impl_root)}"
        issues.append(
            {
                "kind": "missing-evidence",
                "target": "fast-qa.json",
                "detail": "required Fast QA evidence is missing, malformed, or has no width results",
                "evidence": str(qa_path),
                "rerunCommand": rerun,
            }
        )
    issues.extend(
        _failed_clicks(
            ref_dir / "transitions" / "click-state-result.txt",
            ref_url=ref_url,
            impl_url=impl_url,
            session=session,
            ref_dir=ref_dir,
        )
    )
    issues.extend(
        _failed_trajectory(
            ref_dir / "transitions" / "trajectory-result.txt",
            ref_url=ref_url,
            impl_url=impl_url,
            session=session,
            ref_dir=ref_dir,
        )
    )
    return {
        "schemaVersion": 2,
        "component": component,
        "queueEmpty": not issues,
        "needsFullVerification": True,
        "issueCount": len(issues),
        "issues": issues,
        "nextCommand": next(
            (
                str(issue.get("diagnosisCommand") or issue.get("rerunCommand"))
                for issue in issues
                if issue.get("diagnosisCommand") or issue.get("rerunCommand")
            ),
            None,
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast repair-plan")
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("component")
    parser.add_argument("session")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--impl-root", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    ref_root = Path(args.ref_root)
    plan = build_repair_plan(
        args.ref_url,
        args.impl_url,
        args.component,
        args.session,
        ref_root=ref_root,
        impl_root=Path(args.impl_root) if args.impl_root else None,
    )
    output = ref_root / args.component / "repair-plan.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {output}: {plan['issueCount']} issue(s)")
    if plan["nextCommand"]:
        print(f"Next: {plan['nextCommand']}")
    return 0 if plan["queueEmpty"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
