"""A local WebGL control proves clock replay captures moving, stable pixels."""

import functools
import hashlib
import http.server
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ui_clone.fast.scene_clock import audit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/extract/scene-clock.mjs"

PAGE = """<!doctype html><style>body{margin:0;height:4000px}canvas{position:fixed;top:0;left:0}</style>
<canvas width="320" height="180"></canvas><script>
const gl=document.querySelector('canvas').getContext('webgl'),p=gl.createProgram();
for(const [type,src] of [[gl.VERTEX_SHADER,'uniform mat4 projectionMatrix,modelViewMatrix;void main(){gl_Position=projectionMatrix*modelViewMatrix*vec4(0.,0.,0.,1.);gl_PointSize=8.;}'],[gl.FRAGMENT_SHADER,'void main(){gl_FragColor=vec4(1.,0.,0.,1.);}']]){
 const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);gl.attachShader(p,s)
}
gl.linkProgram(p);gl.useProgram(p);
const m=new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);
for(const k of ['projectionMatrix','modelViewMatrix'])gl.uniformMatrix4fv(gl.getUniformLocation(p,k),false,m);
let goal=null;
addEventListener('wheel',e=>{e.preventDefault();goal=scrollY+e.deltaY},{passive:false});
function draw(){
 if(goal!==null){const distance=goal-scrollY;scrollTo({top:scrollY+Math.sign(distance)*Math.min(6,Math.abs(distance)),behavior:'instant'});if(scrollY===goal)goal=null}
 gl.clearColor(scrollY/1000,.2,.3,1);gl.clear(gl.COLOR_BUFFER_BIT);gl.drawArrays(gl.POINTS,0,1);requestAnimationFrame(draw)
}requestAnimationFrame(draw)
</script>"""


def _capture(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)


def _audit_real_capture(folder: Path) -> None:
    receipt = folder / "clock.json"
    original = receipt.read_bytes()
    visit = json.loads(original)
    info, legs = audit(folder)
    assert info["issues"] == [] and info["unstablePoints"] == 0
    assert [len(rows) for rows in legs] == [len(visit["plan"]["targetsMs"])] * 2
    for key, error in (("first", "PNG hash mismatch"), ("second", "PNG hash mismatch")):
        broken = json.loads(original)
        broken["legs"][0]["samples"][1][key]["sha256"] = "0" * 64
        receipt.write_text(json.dumps(broken))
        info, legs = audit(folder)
        assert info["issues"] == [error] and legs == []
    broken = json.loads(original)
    broken["legs"][0]["samples"][1]["first"]["file"] = "../escape.png"
    receipt.write_text(json.dumps(broken))
    info, legs = audit(folder)
    assert info["issues"] == ["Missing or redirected PNG"] and legs == []

    # Preserve valid PNG encoding and integrity while introducing visible drift
    # at exactly one declared tick using a real image from its neighbor.
    changed = json.loads(original)
    samples = changed["legs"][0]["samples"]
    destination = folder / samples[1]["second"]["file"]
    saved_png = destination.read_bytes()
    other_png = (folder / samples[2]["first"]["file"]).read_bytes()
    assert saved_png != other_png
    try:
        destination.write_bytes(other_png)
        samples[1]["second"]["sha256"] = hashlib.sha256(other_png).hexdigest()
        receipt.write_text(json.dumps(changed))
        info, legs = audit(folder)
        assert info["issues"] == [] and info["unstablePoints"] == 1
        assert legs[0][1]["targetMs"] == 16
        assert legs[0][1]["issues"] == ["Pixels changed while paused"]
        assert sum(bool(row["issues"]) for rows in legs for row in rows) == 1
        assert len(legs[0]) == len(visit["plan"]["targetsMs"])
    finally:
        destination.write_bytes(saved_png)
        receipt.write_bytes(original)

    changed = json.loads(original)
    changed["legs"][0]["samples"][1]["after"]["draws"] += 1
    try:
        receipt.write_text(json.dumps(changed))
        info, legs = audit(folder)
        assert info["issues"] == [] and info["unstablePoints"] == 1
        assert legs[0][1]["issues"] == ["State changed while paused"]
        assert len(legs[0]) == len(visit["plan"]["targetsMs"])
    finally:
        receipt.write_bytes(original)


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_trusted_wheel_clock_repeats_stable_moving_pixels(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(PAGE)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = [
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
        "800",
    ]
    visits: list[dict[str, Any]] = []
    try:
        for name in ("first", "repeat"):
            out = tmp_path / name
            proc = _capture([*base, "--out", str(out)])
            assert proc.returncode == 0, proc.stdout + proc.stderr
            visit = json.loads((out / "clock.json").read_bytes())
            visits.append(visit)
            assert visit["issues"] == []
            assert visit["realTime"] is False and visit["acceptanceEligible"] is False
            assert [leg["endY"] for leg in visit["legs"]] == [400, 100]
            for leg in visit["legs"]:
                assert leg["issues"] == []
                assert len(leg["events"]) == 1 and leg["events"][0]["trusted"] is True
                assert leg["input"]["now"] == leg["preInput"]["now"]
                assert len(leg["frames"]) > 40
                values = []
                for sample in leg["samples"]:
                    before, middle, after = (sample[key] for key in ("before", "middle", "after"))
                    assert before == middle == after
                    assert before["now"] - leg["input"]["now"] == sample["targetMs"]
                    assert sample["targetMs"] % 16 == 0
                    assert sample["elapsedRealMs"] >= 100
                    assert sample["first"]["sha256"] == sample["second"]["sha256"]
                    for image in (sample["first"], sample["second"]):
                        raw = (out / image["file"]).read_bytes()
                        assert hashlib.sha256(raw).hexdigest() == image["sha256"]
                        with Image.open(out / image["file"]) as png:
                            assert png.size == (1440, 900)
                    values.append(sample["first"]["sha256"])
                assert len(set(values)) > 30
                assert leg["samples"][0]["before"]["y"] == leg["startY"]
            unchanged = (out / "clock.json").read_bytes()
            again = _capture([*base, "--out", str(out)])
            assert again.returncode == 2
            assert (out / "clock.json").read_bytes() == unchanged
            if name == "first":
                _audit_real_capture(out)
        assert visits[0]["visitId"] != visits[1]["visitId"]
        for first, repeat in zip(visits[0]["legs"], visits[1]["legs"]):
            assert [s["before"]["now"] for s in first["samples"]] == [
                s["before"]["now"] for s in repeat["samples"]
            ]
            assert [s["before"]["y"] for s in first["samples"]] == [
                s["before"]["y"] for s in repeat["samples"]
            ]
            assert [s["first"]["sha256"] for s in first["samples"]] == [
                s["first"]["sha256"] for s in repeat["samples"]
            ]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


@pytest.mark.parametrize(
    "option", [["--stream", "png"], ["--dispatch", "raf"], ["--duration-ms", "816"]]
)
def test_native_options_and_unaligned_duration_fail_before_capture(
    tmp_path: Path, option: list[str]
) -> None:
    out = tmp_path / "invalid"
    proc = _capture(
        [
            "node",
            str(SCRIPT),
            "--url",
            "http://127.0.0.1:1/",
            "--out",
            str(out),
            "--selector",
            "canvas",
            "--group",
            "drawArrays:0:1",
            *option,
        ]
    )
    assert proc.returncode == 2
    assert not out.exists()
