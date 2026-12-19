"""Real browser entry clocks, raw frame preservation and canonical fallback boundaries."""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from ui_clone.fast.capture_delivery import inspect_delivery

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/extract/native-frames.mjs"
WRAPPER = ROOT / "skills/visual-debug/scripts/video-motion-compare.sh"


@pytest.mark.parametrize(
    "args",
    [
        ["--url", "file:///etc/hosts"],
        ["--url", "https://test.invalid", "--animation-selector", "p"],
        ["--url", "https://test.invalid", "--animation-name", "intro"],
        [
            "--url",
            "https://test.invalid",
            "--animation-selector",
            "p",
            "--animation-name",
            "a",
            "--transition-property",
            "opacity",
        ],
        [
            "--url",
            "https://test.invalid",
            "--animation-selector",
            "p",
            "--animation-name",
            "a",
            "--pseudo-element",
            "::marker",
        ],
        ["--url", "https://user@test.invalid"],
        ["--url", "https://test.invalid", "--duration-ms", "499"],
        ["--url", "https://test.invalid", "--width", "0"],
        ["--url", "https://test.invalid", "--url", "https://duplicate.invalid"],
    ],
)
def test_capture_rejects_bad_options_before_creating_output(
    tmp_path: Path, args: list[str]
) -> None:
    out = tmp_path / "capture"
    proc = subprocess.run(
        ["node", str(SCRIPT), *args, "--out", str(out)], cwd=ROOT, capture_output=True, timeout=10
    )
    assert proc.returncode == 2 and not out.exists()


@pytest.mark.parametrize(
    ("enabled", "cause", "expected"),
    [
        ("0", "recorder stop failed", False),
        ("1", "recorder stop failed", True),
        ("1", "reference recorder start failed", True),
        ("1", "noise-bound reference", False),
    ],
)
def test_fallback_does_not_promote_a_failed_splash(
    tmp_path: Path,
    enabled: str,
    cause: str,
    expected: bool,
) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "motion.json").write_text(
        json.dumps(
            {
                "loadLifecycle": {"hasTransientOverlay": True},
                "intersectionObservers": [],
                "waapi": [],
            }
        )
    )
    compare = tmp_path / "compare.sh"
    compare.write_text(f'echo "UNMEASURABLE: {cause}"\nexit 2\n')
    marker = tmp_path / "calls"
    node = tmp_path / "node"
    node.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CALLS"\necho "Pass: 10"\nexit 0\n')
    node.chmod(0o755)
    env = dict(
        os.environ,
        CALLS=str(marker),
        PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
        UI_CLONE_NATIVE_FALLBACK=enabled,
        UI_CLONE_VMC_COMPARE_SCRIPT=str(compare),
    )
    proc = subprocess.run(
        ["bash", str(WRAPPER), "https://ref.test", "https://clone.test", "unit", str(ref)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        timeout=25,
    )
    result = (ref / "transitions/video-motion-result.txt").read_text()
    assert proc.returncode != 0 and "UNMEASURABLE" in result and "Pass: 10" not in result
    assert marker.exists() is expected
    if expected:
        assert marker.read_text().splitlines()[1:6] == [
            "--url",
            "https://ref.test",
            "--against",
            "https://clone.test",
            "--width",
        ]
        args = marker.read_text().splitlines()
        assert args[args.index("--width") + 1] == "1440"
        assert args[args.index("--height") + 1] == "900"
        assert "canonical result unchanged" in result


def _cadence_evidence(root: Path, invocation: str = "current") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "capture-budget.json").write_text(json.dumps({
        "status": "advisory", "invocationId": invocation,
    }))
    side = root / "ref-video"
    side.mkdir(exist_ok=True)
    raw = side / "raw.webm"
    raw.write_bytes(b"retained raw recording bytes")
    stop = side / "record-stop.json"
    stop.write_text(json.dumps({"success": True, "data": {
        "capturedFrames": 179, "frames": 364, "fps": 60, "path": str(raw.resolve()),
    }}))
    metadata = side / "source-metadata.json"
    metadata.write_text(json.dumps({
        "liveCapture": True, "rawWebmSha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        "sourceFps": 60, "requestedCaptureFps": 60, "validationStatus": "unmeasurable",
        "validationReason": "recorder held browser frames to fill encoded capture cadence",
        "encodedTiming": {"timestampCount": 364},
        "recorderFrameDelivery": {"valid": True,
            "sha256": hashlib.sha256(stop.read_bytes()).hexdigest(),
            "capturedFrames": 179, "writtenFrames": 364},
    }))
    return metadata


def test_delivery_reports_raw_counts_without_certifying_native_fps(tmp_path: Path) -> None:
    _cadence_evidence(tmp_path)
    report = inspect_delivery(tmp_path, "current")
    assert report["eligible"] and report["diagnosticOnly"]
    assert report["acceptanceEligible"] is False
    source = report["sources"][0]
    assert source["capturedFrames"] == 179 and source["writtenFrames"] == 364
    assert source["encodedFrameDeficit"] == 185
    assert source["nativeFps"] is None and source["nativeTimestampCadenceKnown"] is False


@pytest.mark.parametrize("defect", ["invocation", "stale", "raw-hash", "stop-hash", "stop-counts",
                                    "seeded", "reason", "missing-time", "bool-counts"])
def test_delivery_requires_current_bound_cadence_failure(tmp_path: Path, defect: str) -> None:
    path = _cadence_evidence(tmp_path)
    data = json.loads(path.read_text())
    if defect == "invocation":
        assert not inspect_delivery(tmp_path, "other")["eligible"]
        return
    if defect == "stale":
        os.utime(path, ns=(1, 1))
    elif defect == "raw-hash":
        data["rawWebmSha256"] = "0" * 64
    elif defect == "stop-hash":
        data["recorderFrameDelivery"]["sha256"] = "0" * 64
    elif defect == "stop-counts":
        data["recorderFrameDelivery"]["capturedFrames"] = 100
    elif defect == "seeded":
        data["liveCapture"] = False
    elif defect == "reason":
        data["validationReason"] = "noise-bound reference"
    elif defect == "missing-time":
        data["encodedTiming"] = {}
    elif defect == "bool-counts":
        stop = path.parent / "record-stop.json"
        stop_data = json.loads(stop.read_text())
        stop_data["data"]["capturedFrames"] = True
        stop.write_text(json.dumps(stop_data))
        data["recorderFrameDelivery"]["sha256"] = hashlib.sha256(stop.read_bytes()).hexdigest()
    if defect != "stale":
        path.write_text(json.dumps(data))
    assert inspect_delivery(tmp_path, "current")["eligible"] is False


def test_delivery_unknown_counts_stay_unknown(tmp_path: Path) -> None:
    path = _cadence_evidence(tmp_path)
    data = json.loads(path.read_text())
    data.pop("recorderFrameDelivery")
    data["sourceFps"] = 30
    data["validationReason"] = "live source cadence does not match requested capture FPS"
    path.write_text(json.dumps(data))
    source = inspect_delivery(tmp_path, "current")["sources"][0]
    assert source["cadenceFailure"]
    assert source["capturedFrames"] is None and source["writtenFrames"] is None
    assert source["encodedFrameDeficit"] is None and source["nativeFps"] is None


@pytest.mark.parametrize("enabled, valid, expected", [("0", True, False), ("1", True, True),
                                                       ("1", False, False)])
def test_current_splash_cadence_failure_can_collect_separate_pngs(
    tmp_path: Path, enabled: str, valid: bool, expected: bool,
) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "motion.json").write_text(json.dumps({
        "loadLifecycle": {"hasTransientOverlay": True}, "intersectionObservers": [], "waapi": [],
    }))
    # The fake producer writes the current invocation and raw byte bindings.
    compare = tmp_path / "compare.py"
    compare.write_text("import os, sys\nfrom pathlib import Path\n"
        + "from tests.test_native_frame_capture import _cadence_evidence\n"
        + "root=Path(sys.argv[4])\n"
        + "_cadence_evidence(root, os.environ['UI_CLONE_VMC_INVOCATION_ID']"
        + ("" if valid else "+'-old'") + ")\n"
        + "print('UNMEASURABLE: ref live splash capture cadence does not support requested FPS')\n"
        + "sys.exit(2)\n")
    shell = tmp_path / "compare.sh"
    shell.write_text(f'exec "{sys.executable}" "{compare}" "$@"\n')
    calls = tmp_path / "calls"
    node = tmp_path / "node"
    node.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CALLS"\necho "Pass: 10"\nexit 0\n')
    node.chmod(0o755)
    proc = subprocess.run(
        ["bash", str(WRAPPER), "https://ref.test", "https://clone.test", "unit", str(ref)],
        cwd=ROOT, capture_output=True, text=True, timeout=25,
        env={**os.environ, "CALLS": str(calls), "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
             "PYTHONPATH": str(ROOT), "UI_CLONE_NATIVE_FALLBACK": enabled,
             "UI_CLONE_VMC_COMPARE_SCRIPT": str(shell), "VIEW_W": "1024", "VIEW_H": "768"},
    )
    result = (ref / "transitions/video-motion-result.txt").read_text()
    assert proc.returncode != 0 and "UNMEASURABLE" in result and "Pass: 10" not in result
    assert calls.exists() is expected
    if valid:
        assert "captured 179, encoded 364, net extra encoded slots 185" in result
        assert "native timestamp cadence unknown" in result
    if expected:
        args = calls.read_text().splitlines()
        assert args[args.index("--width") + 1] == "1024"
        assert args[args.index("--height") + 1] == "768"
        assert "canonical result unchanged" in result


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="Requires a Chromium path")
@pytest.mark.parametrize("mode", ["animation", "transition", "untrusted", "default"])
def test_browser_delivers_real_frames_and_preserves_them(tmp_path: Path, mode: str) -> None:
    (tmp_path / "index.html").write_text("""<!doctype html>
    <style>@keyframes move { to {transform:translateX(145px)} }
    p{background:green;width:90px;animation:move 400ms infinite alternate}
    p::after{content:'loaded';opacity:0;transition:opacity 300ms 100ms}
    .ready p::after{opacity:1}</style>
    <p>Entry</p><script>setTimeout(()=>{
        document.body.classList.add('ready')
        document.querySelector('p').dispatchEvent(
            new AnimationEvent('animationstart', {animationName:'synthetic'}))
    },220)</script>""")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        out = tmp_path / "entry"
        command = [
            "node",
            str(SCRIPT),
            "--url",
            url,
            "--against",
            url,
            "--out",
            str(out),
            "--duration-ms",
            "1000",
            "--width",
            "320",
            "--height",
            "180",
            "--ready-selector",
            "body.ready",
        ]
        if mode != "default":
            command += ["--animation-selector", "p"]
            if mode == "transition":
                command += ["--transition-property", "opacity", "--pseudo-element", "::after"]
            else:
                command += ["--animation-name", "synthetic" if mode == "untrusted" else "move"]
        run = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=55,
            cwd=ROOT,
            env=dict(os.environ, PYTHON=sys.executable),
        )
        assert run.returncode == 0, run.stdout + run.stderr
        viewer = (out / "comparison.html").read_text()
        assert (
            "Native frame comparison" in viewer
            and str(tmp_path) not in viewer
            and url not in viewer
        )
        report = json.loads((out / "comparison.json").read_bytes())
        assert set(report["views"]) == {"navigation", "ready", "event"}
        assert report["status"] == "observed"
        onsets = report["views"]["event"]["nominalOnsetsMs"].values()
        if mode in ("untrusted", "default"):
            assert all(v is None for v in onsets)
            assert report["views"]["event"]["allThree"] == 0
        else:
            assert all(v is not None for v in onsets)
        assert not report["acceptanceEligible"] and not report["wholeCloneCertified"]
        for name in ["ref", "impl", "repeat"]:
            root = out / name
            stream = json.loads((root / "manifest.json").read_bytes())
            receipt = json.loads((root / "receipt.json").read_bytes())
            assert stream["complete"] and stream["syntheticFrames"] == 0
            assert stream["anchors"]["ready"][1] >= 200
            observation = json.loads((root / "observation.json").read_text())["observation"]
            if mode == "default":
                assert not observation.get("events") and stream["anchors"]["event"] is None
            elif mode == "untrusted":
                assert observation["events"][0]["isTrusted"] is False
                assert stream["anchors"]["event"] is None
            else:
                (event,) = observation["events"]
                if mode == "transition":
                    assert event["name"] == "opacity" and event["pseudoElement"] == "::after"
                    assert event["atMs"] >= 300
                else:
                    assert event["name"] == "move"
                assert event["isTrusted"] is True
                assert stream["anchors"]["event"] == [event["atMs"], event["atMs"]]
                assert 0 <= event["atMs"] <= event["observedMs"] <= 1000
            assert receipt["retainedFrames"] == stream["rawFrames"] > len(stream["frames"]) >= 2
            raw = [json.loads(line) for line in (root / "frames.jsonl").read_text().splitlines()]
            assert len(raw) == receipt["receivedFrames"] == receipt["acknowledgedFrames"]
            # Include the initial blank surface, before the document commits.
            assert {(row["width"], row["height"]) for row in raw} == {(320, 180)}
            for row in stream["frames"]:
                assert stream["anchors"]["firstPaint"][0] <= row["ptsMs"] <= 1000
                original = raw[row["rawIndex"] - 1]
                assert row["timestamp"] == original["metadata"]["timestamp"]
                assert (
                    row["sha256"]
                    == hashlib.sha256((root / original["file"]).read_bytes()).hexdigest()
                )
        saved = (out / "comparison.json").read_bytes()
        rerun = subprocess.run(command, capture_output=True, timeout=10, cwd=ROOT)
        assert rerun.returncode == 2 and (out / "comparison.json").read_bytes() == saved
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
