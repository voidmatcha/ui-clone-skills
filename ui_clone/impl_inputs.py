"""Implementation input fingerprints shared by QA and its completion guard."""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

EXCLUDED_DIRS = frozenset({
    "node_modules", "dist", ".git", "build", ".next", "tmp", "coverage",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", ".vite",
})


MAX_FILE_HASH_BYTES = 16 * 1024 * 1024
MAX_HASH_BYTES = 64 * 1024 * 1024
SNAPSHOT_TIMEOUT_SECONDS = 10.0


def implementation_files(
    root: Path, excluded_paths: Iterable[Path] = (), *, deadline: float | None = None,
) -> list[Path]:
    """Include source, public assets and entry/config files, excluding outputs."""
    if not root.is_dir():
        raise FileNotFoundError(f"implementation directory is missing: {root}")
    root = root.expanduser().resolve()
    excluded = {path.resolve() for path in excluded_paths}
    if root.resolve() in excluded:
        raise OSError("implementation root cannot also be the QA evidence directory")
    files: list[Path] = []

    def fail(error: OSError) -> None:
        raise error

    for directory, names, filenames in os.walk(root, onerror=fail, followlinks=True):
        if deadline is not None and time.monotonic() >= deadline:
            raise OSError("implementation input traversal is unmeasurable: time budget exceeded")
        current = Path(directory)
        physical = current.resolve()
        for parent in current.parents:
            if not parent.is_relative_to(root):
                break
            if parent.resolve() == physical:
                raise OSError(f"cyclic implementation directory link: {current}")
        names[:] = sorted(name for name in names if name not in EXCLUDED_DIRS
                          and (current / name).resolve() not in excluded
                          and (current / name).resolve().is_relative_to(root))
        for name in sorted(filenames):
            path = current / name
            if path.resolve().is_relative_to(root) and path.resolve() not in excluded:
                if not path.is_file():
                    raise OSError(f"implementation input is not a regular file: {path}")
                files.append(path)
    return files


def snapshot_impl_inputs(root: Path, excluded_paths: Iterable[Path] = ()) -> dict[str, Any]:
    """Record paths and SHA-256 digests so additions and deletions count too.

    Read failures are explicit evidence gaps, never an empty valid snapshot.
    Large media must not make a valid clone permanently unmeasurable: a file
    over ``MAX_FILE_HASH_BYTES``, or one that would push the hashed total past
    ``MAX_HASH_BYTES``, is fingerprinted by size and mtime instead. That choice
    depends only on sorted paths and sizes, so two snapshots of unchanged
    inputs stay equal. Only a wall-time overrun is an unmeasurable error.
    """
    root = root.expanduser().resolve()
    result: dict[str, Any] = {"root": str(root), "files": {}}
    deadline = time.monotonic() + SNAPSHOT_TIMEOUT_SECONDS
    hashed = 0
    try:
        excluded = sorted({str(path.resolve()) for path in excluded_paths})
        if excluded:
            result["excludedPaths"] = excluded
        for path in implementation_files(root, (Path(path) for path in excluded), deadline=deadline):
            stat = path.stat()
            key = path.relative_to(root).as_posix()
            if stat.st_size > MAX_FILE_HASH_BYTES or hashed + stat.st_size > MAX_HASH_BYTES:
                result["files"][key] = {"size": stat.st_size, "mtimeNs": stat.st_mtime_ns}
                continue
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    if time.monotonic() >= deadline:
                        raise OSError("implementation inputs unmeasurable: time budget exceeded")
                    digest.update(block)
            hashed += stat.st_size
            result["files"][key] = digest.hexdigest()
    except (OSError, RuntimeError) as exc:
        result["error"] = str(exc)
    return result
