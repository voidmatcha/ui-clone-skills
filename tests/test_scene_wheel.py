"""Native wheel measurements keep the input clock, gaps and distinct reference visits."""

import functools
import http.server
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.scene_wheel import compare_wheel

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/extract/scene-wheel.mjs"
MATRIX = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, -3, 1]
TURN = [0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0, 0, 0, -3, 1]


def fixture(distance: int = 100, rotate: bool = False) -> dict[str, Any]:
    plan = dict(
        selector="canvas",
        group="drawElements:4:36",
        stream="off",
        startPx=0,
        delta=100,
        durationMs=500,
        initialWaitMs=100,
        viewport=dict(width=1440, height=900, deviceScaleFactor=1),
    )
    legs = []
    for i, label in enumerate(["forward", "return"]):
        start, end = (0, distance) if i == 0 else (distance, 0)
        t = 1000 + i * 800
        frames = [
            dict(
                frame=n,
                atMs=t + ms,
                lastMs=t + ms + 1,
                draws=2,
                y=start if ms < 50 else end,
                mixed=False,
                modelView=TURN if rotate and ms >= 50 else MATRIX,
                projection=MATRIX,
                viewport=[0, 0, 100, 100],
            )
            for n, ms in enumerate([-100, -40, 0, 50, 100, 150, 200, 250, 300, 350, 400, 450])
        ]
        legs.append(
            dict(
                label=label,
                issues=[],
                startMs=t - 150,
                endMs=t + 600,
                startY=start,
                endY=end,
                hidden=False,
                events=[
                    dict(
                        atMs=t,
                        observedMs=t + 30,
                        y=end,
                        trusted=True,
                        deltaMode=0,
                        deltaX=0,
                        deltaY=100 if i == 0 else -100,
                    )
                ],
                rect={},
                documentHeight=1000,
                origin=20,
                canvas=dict(width=100, height=100),
                context=dict(kind="webgl2"),
                drawCount=2 * len(frames),
                frames=frames,
            )
        )
    return dict(
        kind="wheel-scene",
        schemaVersion=1,
        acceptanceEligible=False,
        wholeCloneCertified=False,
        plan=plan,
        driverSha256="a" * 64,
        observerSha256="b" * 64,
        playwrightVersion="test",
        browserVersion="test",
        issues=[],
        legs=legs,
    )


def write(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(json.dumps(data))
    return path


def test_full_history_and_event_clock(tmp_path: Path) -> None:
    ref = write(tmp_path / "ref", fixture())
    old = write(tmp_path / "old", fixture(300, True))
    impl = write(tmp_path / "impl", fixture(110))
    repeat = write(tmp_path / "repeat", fixture(110))
    report = compare_wheel(ref, impl, repeat, baseline=old, positions=(100,))
    assert not report["wholeCloneCertified"] and not report["acceptanceEligible"]
    up, down = report["legs"]
    assert up["observations"]["reference"]["travelAtDeliveryPx"] == 100
    assert down["observations"]["baseline"]["travelPx"] == -300
    event = up["views"]["event"]
    assert event["requested"] == 11 and event["shared"] == 10
    assert event["samples"][1]["comparisons"]["reference:baseline"][
        "rotationDegrees"
    ] == pytest.approx(90)
    assert event["pairs"]["reference:implementation"]["scrollPx"] == 9
    assert event["pairs"]["repeat:implementation"]["scrollPx"] == 0
    assert up["views"]["position"]["pairs"]["reference:baseline"]["measured"] == 0
    assert up["views"]["delivery"]["samples"][0]["samples"]["reference"]["y"] == 100
    assert event["samples"][0]["samples"]["reference"]["y"] == 0


@pytest.mark.parametrize(
    "change",
    [
        "stationary",
        "repeat",
        "fake",
        "drift",
        "missing",
        "wrong-sign",
        "plan",
        "event-clock",
        "frames",
        "group",
        "hidden",
    ],
)
def test_bad_input_does_not_replace_first_reference(tmp_path: Path, change: str) -> None:
    ref = write(tmp_path / "r", fixture())
    bad = fixture(0 if change == "stationary" else 100)
    leg = bad["legs"][0]
    if change == "fake":
        leg["events"][0]["trusted"] = False
    elif change == "repeat":
        leg["events"] *= 2
    elif change == "wrong-sign":
        leg["events"][0]["deltaY"] = -100
    elif change == "event-clock":
        leg["events"][0]["observedMs"] = 0
    elif change == "missing":
        bad["legs"] = []
    elif change == "drift":
        leg["frames"][1]["y"] = 5
    elif change == "plan":
        bad["plan"]["stream"] = "png"
    elif change == "frames":
        leg["frames"][1]["frame"] = 0
    elif change == "hidden":
        leg["hidden"] = True
    elif change == "group":
        bad["plan"]["group"] = "drawElements:4:6"
    report = compare_wheel(ref, write(tmp_path / "bad", bad), ref)
    for row in report["legs"]:
        view = row["views"]["event"]
        assert view["shared"] == 0 and view["pairs"]["reference:repeat"]["measured"] == 10
        assert row["observations"]["implementation"]["issues"]


@pytest.mark.parametrize(
    "field,value",
    [("mixed", True), ("projection", None), ("viewport", None), ("modelView", [0] * 16)],
)
def test_invalid_matrix_does_not_erase_observed_scroll(
    tmp_path: Path, field: str, value: Any
) -> None:
    ref = write(tmp_path / "r", fixture())
    bad = fixture()
    bad["legs"][0]["frames"][3][field] = value
    report = compare_wheel(ref, write(tmp_path / "bad", bad), ref)
    view = report["legs"][0]["views"]["event"]
    assert view["shared"] == 9
    invalid = view["samples"][1]["comparisons"]["reference:implementation"]
    assert invalid["scrollPx"] == 0 and "rotationDegrees" not in invalid


def test_raf_mark_is_required_and_precedes_event(tmp_path: Path) -> None:
    data = fixture()
    data["plan"]["dispatch"] = "raf"
    for leg in data["legs"]:
        t = leg["events"][0]["atMs"]
        leg["dispatchFrame"] = dict(stampMs=t - 12, callbackMs=t - 4)
    path = write(tmp_path / "ref", data)
    for value in (None, dict(stampMs=999, callbackMs=1001), dict(stampMs=999, callbackMs=997)):
        data["legs"][0]["dispatchFrame"] = value
        report = compare_wheel(path, write(tmp_path / "bad", data), path)
        for result in report["legs"]:
            assert (
                "Invalid wheel dispatch clock" in result["observations"]["implementation"]["issues"]
            )
            assert result["views"]["event"]["shared"] == 0
            assert result["observations"]["reference"]["callbackToEventMs"] == 4


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
@pytest.mark.parametrize("dispatch", ["timer", "raf"])
def test_browser_uses_trusted_wheel_and_real_draws(tmp_path: Path, dispatch: str) -> None:
    (tmp_path / "index.html").write_text("""<!doctype html><body style="height:4000px">
    <canvas style="position:fixed"></canvas><script>
    const gl=document.querySelector('canvas').getContext('webgl'),p=gl.createProgram();
    for(const [type,src] of [[gl.VERTEX_SHADER,'uniform mat4 projectionMatrix,modelViewMatrix;void main(){gl_Position=projectionMatrix*modelViewMatrix*vec4(0.,0.,0.,1.);gl_PointSize=3.;}'],[gl.FRAGMENT_SHADER,'void main(){gl_FragColor=vec4(1.,0.,0.,1.);}']]){
     const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);gl.attachShader(p,s)
    }
    gl.linkProgram(p);gl.useProgram(p);
    const m=new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);
    for(const k of ['projectionMatrix','modelViewMatrix'])gl.uniformMatrix4fv(gl.getUniformLocation(p,k),false,m);
    function draw(){gl.drawArrays(gl.POINTS,0,1);requestAnimationFrame(draw)}draw()
    </script>""")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        cmd = [
            "node",
            str(SCRIPT),
            "--url",
            f"http://127.0.0.1:{server.server_port}/",
            "--selector",
            "canvas",
            "--group",
            "drawArrays:0:1",
            "--start-px",
            "100",
            "--delta",
            "300",
            "--initial-wait-ms",
            "100",
            "--duration-ms",
            "500",
            "--out",
            str(tmp_path / "trace"),
        ]
        if dispatch == "raf":
            cmd.extend(["--dispatch", "raf"])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25, cwd=ROOT)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        path = tmp_path / "trace/visit.json"
        data = json.loads(path.read_bytes())
        assert [leg["endY"] for leg in data["legs"]] == [400, 100]
        assert all(leg["events"][0]["trusted"] for leg in data["legs"])
        assert data["plan"]["dispatch"] == dispatch
        assert all(("dispatchFrame" in leg) == (dispatch == "raf") for leg in data["legs"])
        report = compare_wheel(path, path, path)
        assert all(leg["views"]["event"]["shared"] > 0 for leg in report["legs"])
        second = subprocess.run(cmd, capture_output=True, timeout=10, cwd=ROOT)
        assert second.returncode == 2 and json.loads(path.read_bytes()) == data
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
