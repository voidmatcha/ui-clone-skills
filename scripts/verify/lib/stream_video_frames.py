"""Extract every native PNG frame with bounded scratch and lossless deduplication."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
from pathlib import Path
from typing import IO

MODE = "streamed-lossless-deduplicated"


def read_frame(stream: IO[bytes], limit: int) -> bytes | None:
    """Read one complete PNG without buffering the recording."""
    signature = stream.read(8)
    if not signature:
        return None
    if signature != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG stream signature")
    chunks = [signature]
    size = 8
    while True:
        header = stream.read(8)
        if len(header) != 8:
            raise ValueError("Truncated PNG chunk header")
        length = struct.unpack(">I", header[:4])[0]
        size += length + 12
        if size > limit:
            raise ValueError("PNG frame exceeded the guarded native raster bound")
        data = stream.read(length + 4)
        if len(data) != length + 4:
            raise ValueError("Truncated PNG chunk")
        chunks.extend((header, data))
        if header[4:] == b"IEND":
            return b"".join(chunks)


def _signal_decoder(process: subprocess.Popen[bytes], signum: int) -> None:
    """Only tolerate a failed group signal after confirming the decoder exited."""
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signum)
    except (ProcessLookupError, PermissionError) as error:
        # An exiting process group can disappear or reject a signal between
        # poll and killpg. A live decoder must still surface the original error.
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            raise error from None


def extract(
    root: Path, destination: Path, side: str, limit: int, reserve: int, command: list[str]
) -> int:
    """Guard each write; hardlinks preserve byte-identical frames at every index."""
    if limit <= 0 or reserve < 0:
        raise ValueError("Invalid extraction budget")
    destination.mkdir(parents=True, exist_ok=True)
    receipt: dict[str, object] = {
        "schemaVersion": 1,
        "mode": MODE,
        "side": side,
        "invocationId": os.environ.get("UI_CLONE_VMC_INVOCATION_ID"),
        "spatialDownscale": False,
        "temporalSampling": False,
        "pngEncoding": "lossless",
        "pngCompressionLevel": (
            command[command.index("-compression_level") + 1]
            if "-compression_level" in command
            else None
        ),
        "pngPredictor": (command[command.index("-pred") + 1] if "-pred" in command else None),
        "frames": 0,
        "uniqueFrames": 0,
        "logicalBytes": 0,
        "retainedBytes": 0,
        "scratchBoundBytes": limit,
    }
    seen: dict[bytes, Path] = {}
    frames = unique = logical = retained = 0

    def save(status: str) -> None:
        receipt.update(
            status=status,
            frames=frames,
            uniqueFrames=unique,
            logicalBytes=logical,
            retainedBytes=retained,
            deduplicatedBytes=logical - retained,
        )
        (root / f"frame-storage-{side}.json").write_text(json.dumps(receipt, indent=2) + "\n")

    def check() -> bool:
        available = shutil.disk_usage(root).free
        if available >= reserve + limit:
            return True
        (root / "resource-status.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "status": "INCOMPLETE_RESOURCE_BLOCKED",
                    "mode": MODE,
                    "invocationId": receipt["invocationId"],
                    "phase": f"{side}-extraction",
                    "availableBytes": available,
                    "reserveBytes": reserve,
                    "requiredFreeBytes": reserve + limit,
                    "projectedAdditionalBytes": limit,
                    "recordingStarted": any(root.glob("*-video/raw.*")),
                },
                indent=2,
            )
            + "\n"
        )
        save("INCOMPLETE_RESOURCE_BLOCKED")
        return False

    if not check():
        return 2
    process = subprocess.Popen(command, stdout=subprocess.PIPE, start_new_session=True)
    assert process.stdout is not None

    def stop() -> None:
        _signal_decoder(process, signal.SIGTERM)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            _signal_decoder(process, signal.SIGKILL)
            process.wait(timeout=2)

    def interrupted(signum: int, _frame: object) -> None:
        stop()
        save("interrupted")
        raise SystemExit(128 + signum)

    previous_int = signal.signal(signal.SIGINT, interrupted)
    previous_term = signal.signal(signal.SIGTERM, interrupted)
    try:
        while True:
            if not check():
                stop()
                return 2
            payload = read_frame(process.stdout, limit)
            if payload is None:
                break
            if not check():
                stop()
                return 2
            digest = hashlib.sha256(payload).digest()
            target = destination / f"f-{frames + 1:06d}.png"
            if digest in seen:
                os.link(seen[digest], target)
            else:
                target.write_bytes(payload)
                seen[digest] = target
                unique += 1
                retained += len(payload)
            frames += 1
            logical += len(payload)
        status = process.wait()
        if not check():
            return 2
        save("complete" if status == 0 and frames else "extraction-failed")
        return status if status else (0 if frames else 2)
    except (ValueError, OSError):
        stop()
        save("extraction-failed")
        raise
    finally:
        signal.signal(signal.SIGINT, previous_int)
        signal.signal(signal.SIGTERM, previous_term)
        process.stdout.close()


if __name__ == "__main__":
    raise SystemExit(
        extract(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            sys.argv[3],
            int(sys.argv[4]),
            int(sys.argv[5]),
            sys.argv[6:],
        )
    )
