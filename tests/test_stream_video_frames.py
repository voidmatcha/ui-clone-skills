"""Streaming extraction preserves complete native frames with bounded scratch."""

import importlib.util
import io
import json
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

HELPER = Path(__file__).resolve().parents[1] / "scripts/verify/lib/stream_video_frames.py"
spec = importlib.util.spec_from_file_location("stream_video_frames", HELPER)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def png(color: str) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (48, 32), color).save(output, format="PNG")
    return output.getvalue()


def test_stream_keeps_complete_cadence_and_losslessly_shares_repeated_frames(
    tmp_path: Path,
) -> None:
    frames = [png("red"), png("blue"), png("red")]
    stream = tmp_path / "input.pngs"
    stream.write_bytes(b"".join(frames))
    destination = tmp_path / "frames"
    proc = subprocess.run(
        [
            sys.executable,
            str(HELPER),
            str(tmp_path),
            str(destination),
            "ref",
            "100000",
            "0",
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())",
            str(stream),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    kept = sorted(destination.glob("f-*.png"))
    assert [path.read_bytes() for path in kept] == frames
    assert kept[0].stat().st_ino == kept[2].stat().st_ino
    receipt = json.loads((tmp_path / "frame-storage-ref.json").read_text())
    assert receipt["frames"] == 3
    assert receipt["uniqueFrames"] == 2
    assert receipt["deduplicatedBytes"] == len(frames[0])
    assert receipt["spatialDownscale"] is False
    assert receipt["temporalSampling"] is False
    assert receipt["mode"] == module.MODE


def test_stream_guard_stops_before_starting_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: SimpleNamespace(free=1000))
    result = module.extract(tmp_path, tmp_path / "frames", "ref", 1000, 1, ["never-start"])
    assert result == 2
    receipt = json.loads((tmp_path / "resource-status.json").read_text())
    assert receipt["projectedAdditionalBytes"] == 1000
    assert receipt["requiredFreeBytes"] == 1001
    assert receipt["mode"] == module.MODE
    assert not list((tmp_path / "frames").glob("*.png"))


@pytest.mark.parametrize("failure", [PermissionError, ProcessLookupError])
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGKILL])
def test_decoder_exit_during_group_signal(
    monkeypatch: pytest.MonkeyPatch, failure: type[OSError], signum: int
) -> None:
    child = Mock(pid=123)
    child.poll.return_value = None
    child.wait.return_value = 0
    signal_group = Mock(side_effect=failure("exiting decoder"))
    monkeypatch.setattr(module.os, "killpg", signal_group)
    module._signal_decoder(child, signum)
    signal_group.assert_called_once_with(child.pid, signum)
    child.wait.assert_called_once_with(timeout=0.25)


def test_live_decoder_permission_failure_is_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    child = Mock(pid=123)
    child.poll.return_value = None
    child.wait.side_effect = subprocess.TimeoutExpired("decoder", 0.25)
    monkeypatch.setattr(module.os, "killpg", Mock(side_effect=PermissionError("live decoder")))
    with pytest.raises(PermissionError, match="live decoder"):
        module._signal_decoder(child, signal.SIGTERM)


def test_stream_checks_reserve_after_decoder_before_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = tuple(signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM))
    available = iter([10**9, 10**9, 0])
    monkeypatch.setattr(
        module.shutil, "disk_usage", lambda _: SimpleNamespace(free=next(available))
    )
    stream = tmp_path / "input.pngs"
    stream.write_bytes(png("red"))
    result = module.extract(
        tmp_path,
        tmp_path / "frames",
        "impl",
        100000,
        1024,
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())",
            str(stream),
        ],
    )
    assert result == 2
    assert not list((tmp_path / "frames").glob("*.png"))
    assert json.loads((tmp_path / "frame-storage-impl.json").read_text())["frames"] == 0
    assert tuple(signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)) == prior


@pytest.mark.parametrize(
    "payload", [png("red")[:-1], b"not png", b"\x89PNG\r\n\x1a\n" + b"\xff" * 8]
)
def test_invalid_or_unbounded_stream_is_never_measured(payload: bytes) -> None:
    with pytest.raises(ValueError):
        module.read_frame(io.BytesIO(payload), 100000)


def test_initial_projection_uses_one_native_frame_and_keeps_full_estimate(tmp_path: Path) -> None:
    source = (HELPER.parents[1] / "video-transition-compare.sh").read_text()
    body = (
        source.split("preflight_capture_space() {", 1)[1]
        .split("<<'PY'\n", 1)[1]
        .split("\nPY\n", 1)[0]
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import shutil\nfrom types import SimpleNamespace\n"
            "shutil.disk_usage = lambda _: SimpleNamespace(free=2 * 1024**3)\n" + body,
            str(tmp_path),
            "initial",
            str(512 * 1024**2),
            "splash",
            "1440",
            "900",
            "60",
            "5",
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads((tmp_path / "frame-budget.json").read_text())
    assert receipt["projectedAdditionalBytes"] == 1440 * 900 * 8 + 65536
    assert receipt["requiredFreeBytes"] == 512 * 1024**2 + 1440 * 900 * 8 + 65536
    assert receipt["totalBytes"] > receipt["projectedAdditionalBytes"]
    assert receipt["mode"] == module.MODE


def test_optimized_png_encoding_preserves_native_decoded_pixels(tmp_path: Path) -> None:
    import shutil

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is unavailable")
    original = Image.new("RGB", (48, 32))
    original.putdata([(x * 5, y * 7, (x * y) % 256) for y in range(32) for x in range(48)])
    source = tmp_path / "source.png"
    original.save(source)
    payload = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "png",
            "-compression_level",
            "9",
            "-pred",
            "mixed",
            "pipe:1",
        ],
        timeout=20,
    )
    frame = module.read_frame(io.BytesIO(payload), 100000)
    assert frame is not None
    decoded = Image.open(io.BytesIO(frame))
    assert decoded.size == original.size
    assert decoded.tobytes() == original.tobytes()
