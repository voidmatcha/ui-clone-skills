"""Archive the previous transition invocation under ``attempts/prior-*``.

Keeps every verdict-bearing artifact (result text, receipts, JSON, logs,
recordings) and a bounded set of representative frames per frame directory. The
bulk frames are not copied: a retry used to duplicate the whole prior tree, and
a few such snapshots exhausted the disk before the recorders could run. What was
dropped is recorded, with per-frame sizes and sha256 digests, in
``attempt-retention.json`` inside the snapshot so the evidence trail stays
honest. The live paths are never touched; chunk resumes and seeded recording
comparisons keep reading them until the new invocation rewrites them.

``UI_CLONE_VMC_ATTEMPT_FRAME_SAMPLES`` sets the frames kept per directory
(default 5; ``all`` copies every frame as before). The free-space guard always
covers the bytes actually copied.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
SAMPLES_ENV = "UI_CLONE_VMC_ATTEMPT_FRAME_SAMPLES"
DEFAULT_FRAME_SAMPLES = 5
# A directory is a frame directory once it holds this many images; smaller
# directories (a lone screenshot, a diff pair) are always copied whole.
FRAME_DIRECTORY_MIN_IMAGES = 8
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
SKIPPED_ENTRIES = {"attempts", ".transition-compare.lock", ".compare.lock"}
RECEIPT_NAME = "attempt-retention.json"


def frame_samples_from_env(raw: str | None) -> int | None:
    """Return the per-directory sample count, or None to keep every frame."""
    if raw is None or raw.strip() == "":
        return DEFAULT_FRAME_SAMPLES
    if raw.strip().lower() == "all":
        return None
    try:
        value = int(raw)
    except ValueError:
        value = -1
    if value < 0:
        raise ValueError(f"invalid {SAMPLES_ENV}={raw!r}; use a nonnegative integer or 'all'")
    return value


def select_samples(count: int, limit: int) -> list[int]:
    """Evenly spaced indices across ``count`` frames, first and last included."""
    keep = min(limit, count)
    if keep <= 0:
        return []
    if keep == 1:
        return [0]
    return sorted({(i * (count - 1)) // (keep - 1) for i in range(keep)})


def _is_plain_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _ranges(numbers: list[int]) -> list[list[int]]:
    result: list[list[int]] = []
    for number in sorted(numbers):
        if result and number == result[-1][1] + 1:
            result[-1][1] = number
        else:
            result.append([number, number])
    return result


def _frame_number(name: str) -> int | None:
    digits = "".join(ch for ch in Path(name).stem if ch.isdigit())
    return int(digits) if digits else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build_plan(root: Path, samples: int | None) -> dict[str, Any]:
    """Decide what to copy; nothing is written."""
    copies: list[tuple[Path, Path]] = []
    links: list[tuple[Path, Path]] = []
    dirs: list[Path] = []
    frame_dirs: list[dict[str, Any]] = []

    def visit(src: Path, rel: Path) -> None:
        dirs.append(rel)
        entries = sorted(src.iterdir(), key=lambda p: p.name)
        images = [e for e in entries if _is_plain_file(e) and e.suffix.lower() in IMAGE_SUFFIXES]
        dropped: set[Path] = set()
        dropped_links: list[str] = []
        if samples is not None and len(images) >= FRAME_DIRECTORY_MIN_IMAGES:
            keep = set(select_samples(len(images), samples))
            dropped = {image for index, image in enumerate(images) if index not in keep}
            frame_dirs.append({"rel": rel, "images": images, "dropped": dropped, "droppedLinks": dropped_links})
        dropped_targets = {p.resolve() for p in dropped}
        for entry in entries:
            target = rel / entry.name
            if entry.is_symlink():
                # A link into a dropped frame would dangle in the snapshot.
                if dropped_targets and entry.resolve() in dropped_targets:
                    dropped_links.append(entry.name)
                else:
                    links.append((entry, target))
            elif entry.is_dir():
                visit(entry, target)
            elif entry.is_file() and entry not in dropped:
                copies.append((entry, target))

    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.name in SKIPPED_ENTRIES:
            continue
        rel = Path(entry.name)
        if entry.is_symlink():
            links.append((entry, rel))
        elif entry.is_dir():
            visit(entry, rel)
        elif entry.is_file():
            copies.append((entry, rel))
    return {
        "copies": copies,
        "links": links,
        "dirs": dirs,
        "frameDirs": frame_dirs,
        "copyBytes": sum(src.stat().st_size for src, _ in copies),
        "droppedBytes": sum(p.stat().st_size for item in frame_dirs for p in item["dropped"]),
    }


def _frame_directory_receipt(item: dict[str, Any]) -> dict[str, Any]:
    images: list[Path] = item["images"]
    dropped: set[Path] = item["dropped"]
    frames = [{"name": p.name, "bytes": p.stat().st_size, "sha256": _sha256(p)} for p in images]
    numbers = [n for p in dropped if (n := _frame_number(p.name)) is not None]
    return {
        "directory": item["rel"].as_posix(),
        "beforeFrames": len(images),
        "retainedFrames": len(images) - len(dropped),
        "retainedNames": [p.name for p in images if p not in dropped],
        "droppedFrames": len(dropped),
        "droppedBytes": sum(p.stat().st_size for p in dropped),
        "droppedFrameNumberRanges": _ranges(numbers),
        "droppedLinks": item["droppedLinks"],
        "frames": frames,
    }


def execute_plan(plan: dict[str, Any], snapshot: Path) -> list[dict[str, Any]]:
    receipts = [_frame_directory_receipt(item) for item in plan["frameDirs"]]
    for rel in plan["dirs"]:
        (snapshot / rel).mkdir(parents=True, exist_ok=True)
    for src, rel in plan["copies"]:
        shutil.copy2(src, snapshot / rel, follow_symlinks=False)
    for src, rel in plan["links"]:
        target = snapshot / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(os.readlink(src), target)
    return receipts


def archive(root: Path, invocation: str) -> int:
    resource_path = root / "resource-status.json"
    if resource_path.exists():
        # Rename rather than overwrite prior evidence, even when no copy fits.
        resource_path.rename(root / f"resource-status-prior-{invocation}.json")
    try:
        samples = frame_samples_from_env(os.environ.get(SAMPLES_ENV))
    except ValueError as exc:
        print(f"INCOMPLETE: {exc}", file=sys.stderr)
        return 2
    if not any(entry.name not in SKIPPED_ENTRIES for entry in root.iterdir()):
        return 0
    plan = build_plan(root, samples)
    estimated_bytes = plan["copyBytes"]
    free_bytes = shutil.disk_usage(root).free
    reserve_bytes = max(256 * 1024 * 1024, estimated_bytes // 2)
    if free_bytes < estimated_bytes + reserve_bytes:
        resource_path.write_text(json.dumps({
            "schemaVersion": 1, "status": "INCOMPLETE_RESOURCE_BLOCKED",
            "invocationId": invocation, "phase": "archive",
            "availableBytes": free_bytes,
            "requiredFreeBytes": estimated_bytes + reserve_bytes,
            "reserveBytes": reserve_bytes,
            "projectedAdditionalBytes": estimated_bytes,
            "recordingStarted": False,
        }, indent=2) + "\n")
        print(
            f"INCOMPLETE: insufficient free disk to retain prior transition evidence "
            f"(need {estimated_bytes + reserve_bytes} bytes, free {free_bytes} bytes)",
            file=sys.stderr,
        )
        return 2
    history = root / "attempts"
    history.mkdir(exist_ok=True)
    snapshot = Path(tempfile.mkdtemp(prefix="prior-", dir=history))
    receipts = execute_plan(plan, snapshot)
    mode = "all-frames" if samples is None else "representative-frames"
    (snapshot / RECEIPT_NAME).write_text(json.dumps({
        "schemaVersion": SCHEMA_VERSION, "mode": mode,
        "frameSamplesPerDirectory": samples,
        "invocationId": invocation,
        "frameDirectoryMinImages": FRAME_DIRECTORY_MIN_IMAGES,
        "copiedBytes": estimated_bytes,
        "droppedFrames": sum(r["droppedFrames"] for r in receipts),
        "droppedBytes": plan["droppedBytes"],
        "note": (
            "Dropped frames were not copied into this snapshot; they remain at the live "
            "paths only until the next invocation rewrites them. Per-frame sha256 digests "
            "of every frame present at archive time are listed below."
        ),
        "directories": receipts,
    }, indent=2) + "\n")
    print(f"Previous invocation evidence: {snapshot}")
    return 0


def main(argv: list[str]) -> int:
    root = Path(argv[1])
    return archive(root, os.environ["UI_CLONE_VMC_INVOCATION_ID"])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
