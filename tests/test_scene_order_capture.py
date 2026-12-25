"""Local WebGL controls distinguish callback ordering from final page position."""

from __future__ import annotations

import functools
import http.server
import json
import os
import subprocess
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast.scene_order import examine

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/extract/scene-order.mjs"

PAGE = """<!doctype html><style>
body{margin:0;height:4000px}canvas{position:fixed;left:0;top:0}
</style><canvas width="320" height="180"></canvas><script>
const mode=new URL(location.href).searchParams.get('order');
const gl=document.querySelector('canvas').getContext('webgl'),p=gl.createProgram();
for(const [type,src] of [
 [gl.VERTEX_SHADER,'void main(){gl_Position=vec4(0.,0.,0.,1.);gl_PointSize=8.;}'],
 [gl.FRAGMENT_SHADER,'void main(){gl_FragColor=vec4(1.,0.,0.,1.);}']
]){
 const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);gl.attachShader(p,s);
}
gl.linkProgram(p);gl.useProgram(p);
let goal=null;
addEventListener('wheel',e=>{e.preventDefault();goal=scrollY+e.deltaY},{passive:false});
function render(){
 gl.clearColor(scrollY/1000,.2,.3,1);gl.clear(gl.COLOR_BUFFER_BIT);
 gl.drawArrays(gl.POINTS,0,1);
}
function move(){
 if(goal===null)return;
 const distance=goal-scrollY;
 scrollTo({top:scrollY+Math.sign(distance)*Math.min(6,Math.abs(distance)),behavior:'instant'});
 if(scrollY===goal)goal=null;
 // The observer must preserve cancellation, including a request made in a callback.
 const canceled=requestAnimationFrame(()=>{throw Error('Canceled callback executed')});
 cancelAnimationFrame(canceled);
}
function draw(){render();requestAnimationFrame(draw)}
function motor(){move();requestAnimationFrame(motor)}
function combined(){render();move();requestAnimationFrame(combined)}
// Start both loops on the first input. During page startup the running clock
// can put the two callbacks on different ticks before controlled replay begins.
addEventListener('wheel',()=>{
 if(mode==='draw-first'){requestAnimationFrame(draw);requestAnimationFrame(motor)}
 else if(mode==='scroll-first'){requestAnimationFrame(motor);requestAnimationFrame(draw)}
 else if(mode==='combined'){requestAnimationFrame(combined)}
 else throw Error('Unknown fixture order');
},{once:true});
const canceled=requestAnimationFrame(()=>{throw Error('Canceled initial callback executed')});
cancelAnimationFrame(canceled);
</script>"""


def _capture(url: str, output: Path, clock: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "node",
            str(SCRIPT),
            "--url",
            url,
            "--out",
            str(output),
            "--selector",
            "canvas",
            "--group",
            "drawArrays:0:1",
            "--start-px",
            "100",
            "--delta",
            "180",
            "--initial-wait-ms",
            "500",
            "--duration-ms",
            "800",
            "--clock",
            clock,
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=45,
    )


@pytest.mark.skipif(not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
@pytest.mark.parametrize(
    "clock,mode",
    [
        ("controlled", "draw-first"),
        ("controlled", "scroll-first"),
        ("controlled", "combined"),
        ("native", "draw-first"),
    ],
)
def test_callback_trace_retains_render_scroll_order_and_cancellation(
    tmp_path: Path, clock: str, mode: str
) -> None:
    (tmp_path / "index.html").write_text(PAGE)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    output = tmp_path / "capture"
    url = f"http://127.0.0.1:{server.server_port}/?order={mode}"
    try:
        proc = _capture(url, output, clock)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        receipt = output / "order.json"
        original = receipt.read_bytes()
        visit = json.loads(original)
        assert visit["kind"] == "wheel-callback-order"
        assert visit["acceptanceEligible"] is False and visit["wholeCloneCertified"] is False
        assert visit["plan"]["clock"] == clock and visit["issues"] == []
        assert [leg["label"] for leg in visit["legs"]] == ["forward", "return"]
        audited = examine(visit)
        assert not audited["unresolved"]
        expected = "combined-draw-first" if mode == "combined" else mode
        assert all(set(leg["orders"]) == {expected} for leg in audited["legs"])
        request_ids = set()
        for leg, delta in zip(visit["legs"], (180, -180)):
            assert leg["issues"] == []
            assert len(leg["events"]) == 1
            event = leg["events"][0]
            assert event["trusted"] is True and event["deltaY"] == delta
            assert event["deltaX"] == 0 and event["deltaMode"] == 0
            callbacks = leg["callbacks"]
            assert callbacks
            by_stamp: dict[float, list[dict[str, Any]]] = defaultdict(list)
            for callback in callbacks:
                assert callback["requestId"] not in request_ids
                request_ids.add(callback["requestId"])
                assert isinstance(callback["callbackId"], int)
                assert isinstance(callback["stampMs"], int | float)
                by_stamp[callback["stampMs"]].append(callback)
            moving = 0
            for rows in by_stamp.values():
                motors = [row for row in rows if row["enterY"] != row["exitY"]]
                if not motors:
                    continue
                assert len(motors) == 1
                motor = motors[0]
                assert motor["exitY"] - motor["enterY"] == (6 if delta > 0 else -6)
                draws = [(row, draw) for row in rows for draw in row["draws"]]
                assert len(draws) == 1
                rendered, draw = draws[0]
                if mode == "combined":
                    assert rendered is motor
                    assert draw["y"] == motor["enterY"]
                elif mode == "draw-first":
                    assert rows.index(rendered) < rows.index(motor)
                    assert draw["y"] == motor["enterY"]
                else:
                    assert rows.index(motor) < rows.index(rendered)
                    assert draw["y"] == motor["exitY"]
                moving += 1
            if clock == "controlled":
                assert moving == 30
            else:
                # Native delivery can slow under load. Every observed moving
                # frame must still preserve the declared callback order.
                assert moving >= 1
        again = _capture(url, output, clock)
        assert again.returncode == 2
        assert receipt.read_bytes() == original
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
