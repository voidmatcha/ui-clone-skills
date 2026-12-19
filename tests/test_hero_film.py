"""Check time-only film selection and retain every received local browser frame."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_film_selects_only_by_time_and_rejects_sparse_or_invalid_clocks() -> None:
    program = r"""
import {selectHeroFrames} from './scripts/extract/hero-film-selection.mjs';
(() => {
 const run=()=>({start:{origin:1000000,dcl:100,fcp:100},issues:[],frames:Array.from({length:33},(_,i)=>({index:i+1,file:'f'+i,sha256:'hash'+i,metadata:{timestamp:1000.1+(i-1)*.016}}))});
 const a=run(), b=run(), c=run();
 const call=(candidate,origin='dcl')=>selectHeroFrames({r1:a,c1:candidate,r2:c},[0,180,360],origin);
 const dense=call(b);
 const noClock=call({...b,start:{...b.start,fcp:null}},'fcp');
 const sparse=call({...b,frames:b.frames.filter((_,i)=>i%8===0).map((f,i)=>({...f,index:i+1}))});
 const wrong=call({...b,issues:['Navigation changed']});
 const duplicate=call({...b,frames:b.frames.map((f,i)=>i===3?{...f,metadata:b.frames[2].metadata}:f)});
 const ties={start:{origin:1000000,dcl:100,fcp:100},issues:[],frames:[{index:1,file:'early',metadata:{timestamp:1000.26}},{index:2,file:'later',metadata:{timestamp:1000.3}}]};
 console.log(JSON.stringify({dense,noClock,sparse,wrong,duplicate,ties:call(ties)}));
})();
"""
    result = subprocess.run(
        ['node', '--input-type=module', '-e', program], cwd=ROOT,
        capture_output=True, text=True, check=True, timeout=15,
    )
    data = json.loads(result.stdout)
    assert data['dense']['measured'] == 3
    chosen = data['dense']['slots'][1]['frames']['c1']
    assert chosen['file'] == 'f12'
    assert abs(chosen['offsetMs'] - (-4)) < 0.001
    for name in ('noClock', 'sparse', 'wrong', 'duplicate'):
        assert data[name]['measured'] == 0
        assert all(row['issues'] for row in data[name]['slots'])
    assert data['ties']['slots'][1]['frames']['c1']['file'] == 'early'


def test_film_records_local_png_stream_and_refuses_overwrite(tmp_path: Path) -> None:
    if not os.environ.get('UI_CLONE_CHROMIUM_PATH'):
        pytest.skip('Set UI_CLONE_CHROMIUM_PATH for the browser-backed recorder')

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == '/slow.svg':
                # Keep load pending beyond the requested DCL window.
                time.sleep(1.3)
                self.send_response(200)
                self.send_header('Content-Type', 'image/svg+xml')
                self.end_headers()
                self.wfile.write(b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
                return
            content = b'''<!doctype html><html><style>body{margin:0;background:#123456}
@keyframes entrance{from{transform:translateX(0)}to{transform:translateX(180px)}}
.hero{width:120px;height:100px;background:#ffc400;animation:entrance 1s linear infinite alternate}</style>
<div class="hero">First visit</div>'''
            if self.path == '/history':
                # This update starts after the document load and emits no second load.
                content += b'''<script>addEventListener("load", () => {
                  setTimeout(() => history.replaceState({}, "", location.href), 160)
                })</script>'''
            else:
                content += b'<img src="/slow.svg" alt="">'
            content += b'</html>'
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    out = tmp_path / 'film'
    url = f'http://127.0.0.1:{server.server_port}/'
    command = ['node', str(ROOT / 'scripts/extract/hero-film.mjs'), url, url + 'history', str(out), '600',
               '--timezone', 'America/New_York', '--locale', 'en-US']
    try:
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=90)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        report = json.loads((out / 'audit.json').read_bytes())
        assert report['diagnosticOnly'] and not report['acceptanceEligible']
        assert set(report['runs']) == {'r1', 'c1', 'r2'}
        assert set(report['selection']) == {'dcl', 'fcp'}
        assert report['options']['targets'][-1] == 600
        assert report['environment'] == {'timezoneId': 'America/New_York', 'locale': 'en-US'}
        for arm, run in report['runs'].items():
            assert not run['issues'], run['issues']
            for phase in ('start', 'end'):
                assert run[phase]['environment']['timezoneId'] == 'America/New_York'
                assert run[phase]['environment']['locale'] == 'en-US'
            assert run['start']['origin'] == run['end']['origin']
            assert run['end']['now'] - run['start']['dcl'] >= 600
            if arm != 'c1':
                assert run['end']['now'] >= 1200
            assert run['start']['fcp'] > 0
            assert run['receipt']['status'] == 'captured'
            assert run['receipt']['sameDocumentStops'] == int(arm == 'c1')
            assert run['receipt']['retainedFrames'] == len(run['frames'])
            assert run['receipt']['receivedFrames'] == run['receipt']['acknowledgedFrames']
            assert run['receipt']['retainedBytes'] < 96 * 1024 * 1024
            assert len(run['frames']) > 1
            for frame in run['frames']:
                file = out / frame['file']
                assert frame['file'].startswith(arm + '/frames/')
                assert (frame['width'], frame['height']) == (1440, 900)
                assert hashlib.sha256(file.read_bytes()).hexdigest() == frame['sha256']
        before = (out / 'audit.json').read_bytes()
        repeat = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=15)
        assert repeat.returncode == 2
        assert (out / 'audit.json').read_bytes() == before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
