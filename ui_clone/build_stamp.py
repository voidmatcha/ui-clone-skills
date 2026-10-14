"""Checker build stamp: which verdict-bearing code captured or graded a report.

``checker_stamp()`` hashes the code that produces Fast QA / recon verdicts so a stored report can be
attributed to a build even when the checker runs from the installed Claude snapshot (no ``.git``).

Hashed (relative to the checker root, sorted by POSIX path):
  ui_clone/**/*.py, scripts/verify/**, scripts/lib/**, skills/visual-debug/scripts/**,
  skills/visual-debug/prompts/**, skills/ui-reverse-engineering/scripts/**
  (the last is the recon probe bundle ``ui_clone.fast.recon`` injects into the browser).
Skipped: __pycache__, .venv, venv, node_modules, .git, tool caches, .DS_Store, *.pyc/*.pyo, and everything
outside those four trees (tests, docs, README, manifests). These trees exist, with the same layout and bytes,
in a ``git archive`` extraction, the ``cp -RL`` snapshot ``install.sh`` stages (``ui_clone``, ``scripts`` and the
public skills) and a checkout, so all three hash alike. The visual-debug prompts are hashed although no
Fast QA or motion verdict path was found to read them (the judge prompt the dispatcher names does not exist);
a prompt edit is cheap to attribute and the stamp errs toward more coverage.
File bytes are hashed, never mtimes or modes; symlinks are followed like ``cp -RL`` does. An unreadable file or
broken link is skipped and counted in ``skippedUnreadable``; ``checker_stamp`` never raises (a failure yields a stamp
with ``error`` and no ``treeSha256``) so a stamp problem cannot stop a run before its report is written. Files that exist
only in a checkout (untracked scratch under those trees) do change the hash: they are code the checker can run.

Stdlib only and Python 3.9 compatible (the Stop-hook modules import this on system Python).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess  # noqa: S404 - fixed-arg git invocation, no shell
import sys
from pathlib import Path
from typing import Any

SCHEMA = 1
HASHED_TREES = (
    "ui_clone",
    "scripts/verify",
    "scripts/lib",
    "skills/visual-debug/scripts",
    "skills/visual-debug/prompts",
    "skills/ui-reverse-engineering/scripts",
)
PY_ONLY_TREES = ("ui_clone",)
SKIP_DIRS = frozenset({
    "__pycache__", ".venv", "venv", "node_modules", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})
SKIP_FILES = frozenset({".DS_Store"})
SKIP_SUFFIXES = (".pyc", ".pyo")
SHORT = 12


def package_root() -> Path:
    """The root this module runs from: the checkout or snapshot directory holding ``ui_clone/``."""
    return Path(__file__).resolve().parent.parent


def _tree_files(root: Path, tree: str) -> list[tuple[str, Path]]:
    top = root.joinpath(*tree.split("/"))
    if not top.is_dir():
        return []
    py_only = tree in PY_ONLY_TREES
    found: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(top, followlinks=True):
        real = os.path.realpath(dirpath)
        if real in seen:  # a symlink loop must not hang the stamp
            dirnames[:] = []
            continue
        seen.add(real)
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in filenames:
            if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES) or (py_only and not name.endswith(".py")):
                continue
            path = Path(dirpath) / name
            found.append((path.relative_to(root).as_posix(), path))
    return found


def tree_files(root: Path) -> list[tuple[str, Path]]:
    files = [item for tree in HASHED_TREES for item in _tree_files(root, tree)]
    return sorted(files, key=lambda item: item[0])


def tree_sha256(root: Path) -> tuple[str, int, int]:
    """``(hex digest, files hashed, files skipped as unreadable)``."""
    digest = hashlib.sha256()
    count = skipped = 0
    for rel, path in tree_files(root):
        try:
            data = path.read_bytes()  # follows symlinks
        except OSError:
            skipped += 1  # a broken link or unreadable file: counted, never fatal
            continue
        # surrogateescape: a file name that is not valid UTF-8 must hash, not abort the run
        digest.update(rel.encode("utf-8", "surrogateescape") + b"\0" + str(len(data)).encode("ascii") + b"\0" + data)
        count += 1
    return digest.hexdigest(), count, skipped


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def checker_stamp(root: Path | str | None = None) -> dict[str, Any]:
    """``{"schema", "treeSha256", "fileCount", "skippedUnreadable"}`` plus ``gitHead``/``dirty`` next to a ``.git``.

    Never raises: a missing ``.git`` or git failure leaves those keys out, and any other failure returns
    ``{"schema", "error"}`` without ``treeSha256``. ``dirty`` is computed over the hashed trees only, and
    ``gitHead`` names a commit only when ``dirty`` is false.
    """
    try:
        return _checker_stamp(root)
    except Exception as exc:  # noqa: BLE001 - a stamp failure must never stop a run before its report is written
        message = f"{type(exc).__name__}: {exc}".encode("utf-8", "replace").decode("utf-8")
        return {"schema": SCHEMA, "error": message}


def _checker_stamp(root: Path | str | None) -> dict[str, Any]:
    base = package_root() if root is None else Path(root).expanduser().resolve()
    digest, count, skipped = tree_sha256(base)
    stamp: dict[str, Any] = {"schema": SCHEMA, "treeSha256": digest, "fileCount": count, "skippedUnreadable": skipped}
    if (base / ".git").exists():
        head = _git(base, "rev-parse", "HEAD")
        if head and head.strip():
            stamp["gitHead"] = head.strip()
        status = _git(base, "status", "--porcelain", "--", *HASHED_TREES)
        if status is not None:
            stamp["dirty"] = bool(status.strip())
    return stamp


def short_hash(stamp: Any) -> str | None:
    """First 12 hex of a stored stamp, or None for a missing or malformed (older-report) value."""
    digest = stamp.get("treeSha256") if isinstance(stamp, dict) else None
    return digest[:SHORT] if isinstance(digest, str) and digest else None


def run_stamps(start: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(captured, graded)`` for one run that took ``start`` before capturing.

    An unchanged tree grades with ``start`` itself, so a single run never reports a grader different from
    its capturer. If the tree hash changed during the run, ``captured`` records ``treeChangedDuringRun: true``
    and ``graded`` is the stamp of the code on disk now.
    """
    end = checker_stamp()
    began, ended = start.get("treeSha256"), end.get("treeSha256")
    if isinstance(began, str) and isinstance(ended, str) and began != ended:
        return {**start, "treeChangedDuringRun": True}, end
    return start, start


def checker_lines(report: Any) -> list[str]:
    """``checker <h12>`` for a report, plus ``graded by <h12> (captured by <h12>)`` when they differ.

    Informational only. The capture stamp is ``report["checker"]``; the grader is ``completion.gradedBy``.
    A report without either field (older runs) yields no lines.
    """
    if not isinstance(report, dict):
        return []
    captured = short_hash(report.get("checker"))
    completion = report.get("completion")
    graded = short_hash(completion.get("gradedBy")) if isinstance(completion, dict) else None
    current = graded or captured
    if not current:
        return []
    lines = [f"checker {current}"]
    if graded and graded != captured:
        lines.append(f"graded by {graded} (captured by {captured or 'unknown'})")
    capture = report.get("checker")
    if isinstance(capture, dict) and capture.get("treeChangedDuringRun") is True:
        lines.append("checker code changed during the capture run")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ui_clone.fast stamp",
        description="Print the checker build stamp (JSON) of this checkout/snapshot or of --root.",
    )
    parser.add_argument("--root", default=None, help="checker root (default: the root this package runs from)")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.root is not None and not Path(args.root).expanduser().is_dir():
        print(f"stamp: not a directory: {args.root}", file=sys.stderr)
        return 2
    stamp = checker_stamp(args.root)
    print(json.dumps(stamp, indent=2))
    return 1 if "error" in stamp else 0


if __name__ == "__main__":
    raise SystemExit(main())
