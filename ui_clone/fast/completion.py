"""`python -m ui_clone.fast completion <component>`: the final tier, computed after the motion checks.

Fast QA writes ``completion`` into ``fast-qa.json`` when it finishes, which is usually before
``video-motion-compare``, ``click-state-compare`` and ``hover-state-compare`` have run, so that block
can describe older motion files. Run this last: it re-derives the tier from the stored Fast QA rows and
the ``transitions/*-result.txt`` files as they are now (a result older than the newest implementation
input is stale), rewrites the block and the report's ``fast-qa.md`` header, and prints the one tier.
Exit 0 only for ``PASS``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from ui_clone import build_stamp
from ui_clone.fast import checker_limits
from ui_clone.fast.recon import validate_component


def _rewrite(path: Path, text: str) -> None:
    """Write ``text`` and keep the file's modification time, so the refresh cannot hide later source edits."""
    try:
        stat = path.stat()
    except OSError:
        stat = None
    path.write_text(text, encoding="utf-8")
    if stat is not None:
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def refresh_report_files(ref_dir: Path, impl_root: Path | None = None) -> dict[str, Any]:
    from ui_clone.fast import qa

    path = ref_dir / "fast-qa.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError(f"{path} is not a Fast QA report")
    qa.refresh_completion(report, ref_dir, impl_root)
    _rewrite(path, json.dumps(report, indent=2) + "\n")
    _rewrite(ref_dir / "fast-qa.md", qa.build_markdown(report))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ui_clone.fast completion")
    parser.add_argument("component")
    parser.add_argument("--ref-root", default="tmp/ref")
    parser.add_argument("--impl-root", default=None, help="implementation root when the report did not record one")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        validate_component(args.component)
        ref_dir = Path(args.ref_root) / args.component
        report = refresh_report_files(ref_dir, Path(args.impl_root) if args.impl_root else None)
    except (OSError, ValueError) as exc:
        print(f"completion: {exc}", file=sys.stderr)
        return 2
    from ui_clone.fast import qa

    print("\n".join([*qa.completion_lines(report["completion"]), *build_stamp.checker_lines(report)]))
    return 0 if report["completion"]["tier"] == checker_limits.TIER_PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
