"""Passive media observations retain missing and already-ready distinctions."""
from __future__ import annotations

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.environ.get('UI_CLONE_INTEGRATION') != '1', reason='opt-in live browser test')
def test_readiness_media_and_stop_without_decode(tmp_path: Path) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith('/broken'):
                self.send_response(404)
                self.end_headers()
                return
            data = b'''<!doctype html><style>img,video{width:30px;height:30px}#off{position:absolute;top:3000px}
body{background-image:url("/broken-mask?privateQuery=never-export")}</style>
<img id="delayed"><img id="broken" src="/broken?privateQuery=never-export"><img id="off"><video id="video"></video>
<script>
window.decodeCalls=0;HTMLImageElement.prototype.decode=function(){window.decodeCalls++;return Promise.resolve()};
const detached=new Image();detached.src='/broken-preload?privateQuery=never-export';
addEventListener('DOMContentLoaded',()=>setTimeout(()=>{
 document.querySelector('#delayed').src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==';
},170));
</script>'''
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    output = tmp_path / 'readiness.json'
    program = r'''
import fs from 'node:fs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {installHeroReadiness} from './scripts/extract/hero-readiness.mjs';
const browser = await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try {
 const page=await browser.newPage({viewport:{width:600,height:400}});
 await page.addInitScript(installHeroReadiness,{token:'probe'});
 await page.goto(process.env.READINESS_TEST_URL,{waitUntil:'load'});
 await page.waitForTimeout(500);
 await page.evaluate(()=>(()=>{window.probe={done:true}})());
 await page.waitForTimeout(150);
 const result=await page.evaluate(()=>(()=>({report:window.probereadiness,decodeCalls:window.decodeCalls}))());
 const frozen=JSON.stringify(result.report);
 await page.waitForTimeout(150);
 const after=await page.evaluate(()=>(()=>JSON.stringify(window.probereadiness))());
 fs.writeFileSync(process.env.READINESS_TEST_OUT,JSON.stringify({...result,frozen:frozen===after}));
}finally{await browser.close()}
'''
    env = os.environ.copy()
    env.update(READINESS_TEST_URL=f'http://127.0.0.1:{server.server_port}', READINESS_TEST_OUT=str(output))
    try:
        proc = subprocess.run(['node', '--input-type=module', '-e', program], cwd=ROOT,
                                env=env, capture_output=True, text=True, timeout=40)
        assert proc.returncode == 0, proc.stderr
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    raw = output.read_text()
    result = json.loads(raw)
    report = result['report']
    assert result['frozen'] and result['decodeCalls'] == 0
    assert report['acceptanceEligible'] is False and report['diagnosticOnly'] is True
    assert report['decodeObserved'] is False
    assert report['stopReason'] == 'capture-complete'
    assert report['dclAt'] <= report['loadAt'] <= report['stoppedAt']
    assert not report['issues'] and not report['truncated']
    timing = report['assetTiming']
    assert timing['supported'] and not timing['truncated']
    assert sum(r['initiatorType'] == 'img' for r in timing['entries']) >= 2
    assert any(r['initiatorType'] == 'css' for r in timing['entries'])
    assert all(r['responseEnd'] >= r['startTime'] >= 0 for r in timing['entries'])
    assert len(report['media']) == 3
    image = next(item for item in report['media'] if item['tag'] == 'img' and item['errorAt'] is None)
    assert image['firstObservedReady'] is False and image['readyAt'] is not None
    assert image['readyAt'] >= report['dclAt'] + 140
    assert image['sourceChanges'] == 1 and image['resource'] is None
    broken = next(item for item in report['media'] if item['errorAt'] is not None)
    assert broken['readyAt'] is None and broken['decodeObserved'] is False
    assert broken['resource'] is not None
    video = next(item for item in report['media'] if item['tag'] == 'video')
    assert video['readyAt'] is None and video['observations'][0]['readyState'] == 0
    assert any(event['type'] == 'ready' for event in report['fontEvents'])
    assert 'privateQuery' not in raw and 'data:image' not in raw and '/broken' not in raw


def test_asset_timings_are_local_bounded_and_detached_after_stop() -> None:
    program = r"""
import assert from 'node:assert/strict';
import {installHeroReadiness} from './scripts/extract/hero-readiness.mjs';
const root=globalThis.window=new EventTarget();
root.top=root;
globalThis.document=Object.assign(new EventTarget(),{readyState:'loading',querySelectorAll:()=>[]});
const entry=(kind,key)=>({initiatorType:kind,name:'https://example.org/private-'+key,startTime:0,responseEnd:42});
let deliver,closed=false;
globalThis.PerformanceObserver=class {
 static supportedEntryTypes=['resource'];
 constructor(callback){deliver=xs=>callback({getEntries:()=>xs})}
 observe(options){assert.deepEqual(options,{type:'resource',buffered:true})}
 takeRecords(){return [entry('css',3)]}
 disconnect(){closed=true}
};
installHeroReadiness({token:'a'});
deliver([entry('img',1),entry('css',1),entry('fetch',2),entry('image',2)]);
root.a={done:true};
document.dispatchEvent(new Event('DOMContentLoaded'));
const timing=root.areadiness.assetTiming;
assert.equal(closed,true);
assert.deepEqual(timing.entries.map(x=>x.resourceId),[1,1,2,3]);
assert.equal(JSON.stringify(timing).includes('private'),false);
deliver([entry('img',4)]);
assert.equal(timing.entries.length,4);
installHeroReadiness({token:'b'});
deliver(Array.from({length:800},(_,i)=>entry('img',i)));
root.b={done:true};
document.dispatchEvent(new Event('DOMContentLoaded'));
assert.equal(root.breadiness.assetTiming.entries.length,512);
assert.equal(root.breadiness.assetTiming.omitted,289);
assert.equal(root.breadiness.assetTiming.truncated,true);
assert.equal(root.breadiness.truncated,false);
delete globalThis.PerformanceObserver;
installHeroReadiness({token:'c'});
root.c={done:true};
document.dispatchEvent(new Event('DOMContentLoaded'));
assert.equal(root.creadiness.assetTiming.supported,false);
"""
    proc = subprocess.run(
        ['node', '--input-type=module', '-e', program], cwd=ROOT,
        capture_output=True, text=True, timeout=8,
    )
    assert proc.returncode == 0, proc.stderr
