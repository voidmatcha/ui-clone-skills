"""Exercise the startup diagnostic in the actual position command."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/verify/video-transition-compare.sh"


@pytest.mark.parametrize("kind", ["native", "lenis", "unavailable"])
def test_entry_receipt_does_not_change_scroll(kind: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node required to exercise the position command")
    script = SCRIPT.read_text()
    entry = script.split("SCROLL_ENTRY_JS='", 1)[1].split("\n  })()'", 1)[0] + "\n  })()"
    command = (
        script.split('entry_js="$SCROLL_ENTRY_JS"', 1)[1]
        .split('eval "(() => {', 1)[1]
        .split('})()" >"$entry_file"', 1)[0]
    )
    body = command.replace("$entry_js", entry).replace("$i/$SCROLL_SAMPLES", "2/4")
    js = (
        """
const kind=process.argv[1];
const globalPage=globalThis;
const calls=[];
const layer={textContent:"private",getAttribute:n=>n==="data-frequency"?"session":null,
  getBoundingClientRect:()=>({left:0,right:1200,top:0,bottom:900})};
Object.assign(globalPage,{
 window:globalPage,innerHeight:900,innerWidth:1200,scrollY:31,
 performance:{now:()=>4000,getEntriesByType:()=>[
  {domContentLoadedEventStart:500,loadEventEnd:0,type:"navigate"}]},
 document:{documentElement:{scrollHeight:2900},readyState:"interactive",hidden:false,
  querySelectorAll:()=>{if(kind==="unavailable")throw new Error();return Array(120).fill(layer)}},
 getComputedStyle:()=>({position:"fixed",opacity:"0.7",visibility:"visible"}),
 scrollTo:o=>calls.push(o.top),
 lenis:kind==="lenis"?{limit:3000,scrollTo:y=>calls.push(y)}:null
});
const result=(() => {"""
        + body
        + """})();
console.log(JSON.stringify({result,calls}));
"""
    )
    output = json.loads(subprocess.check_output([node, "-e", js, kind], text=True, timeout=10))
    assert output["calls"] == [1500 if kind == "lenis" else 1000]
    receipt = output["result"]
    if kind == "unavailable":
        assert receipt == {"observed": False}
        return
    assert "private" not in str(output)
    assert receipt["observed"] and receipt["truncated"]
    assert receipt["dclAgeMs"] == 3500 and receipt["loadAgeMs"] is None
    assert receipt["y"] == 31 and len(receipt["layers"]) == 96
    assert receipt["layers"][0]["sessionHint"] is True
