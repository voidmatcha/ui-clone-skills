"""The GPU audit retains sampling geometry and missing correspondence."""
from __future__ import annotations

import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/verify/gpu-surface-audit.mjs'


def node(code: str) -> Any:
    if not shutil.which('node'):
        pytest.skip('Node is required')
    run = subprocess.run(['node', '--input-type=module', '-e',
                          "import {clipRect,roundTrip,parseArgs} from './scripts/verify/gpu-surface-audit.mjs';" + code],
                         cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_forward_and_return_preserve_exact_order_and_endpoint() -> None:
    assert node('console.log(JSON.stringify(roundTrip([0,300,900])))') == [
        {'y': 0, 'leg': 'forward'}, {'y': 300, 'leg': 'forward'}, {'y': 900, 'leg': 'forward'},
        {'y': 300, 'leg': 'return'}, {'y': 0, 'leg': 'return'}]


@pytest.mark.parametrize('values', ['[]', '[0,0]', '[0,-1]', '[4,2]', '[true]', '[Infinity]',
                                   'Array.from({length:17},(_,i)=>i)', '[NaN]'])
def test_invalid_scroll_plans_are_rejected(values: str) -> None:
    assert node('let rejected=false;try{roundTrip('+values+')}catch{rejected=true};console.log(JSON.stringify(rejected))')


def test_clip_uses_screen_intersection_and_retains_partial_visibility() -> None:
    assert node('console.log(JSON.stringify(clipRect({x:-12.2,y:850.3,width:200,height:100},1440,900)))') == [0,850,188,900]


@pytest.mark.parametrize('rect', ['null', '{x:0,y:0,width:0,height:30}',
                                 '{x:0,y:0,width:NaN,height:30}', '{x:0,y:910,width:30,height:30}',
                                 '{x:true,y:0,width:30,height:30}'])
def test_invalid_or_unreachable_crops_are_not_measured(rect: str) -> None:
    assert node('console.log(JSON.stringify(clipRect('+rect+',1440,900)))') is None


def test_options_reject_missing_ambiguous_indices_and_existing_outputs(tmp_path: Path) -> None:
    for extra in ['--positions', '--surface-indices', '--bogus']:
        assert node("let rejected=false;try{parseArgs(['" + extra + "'])}catch{rejected=true};console.log(JSON.stringify(rejected))")
    result = subprocess.run(['node', str(SCRIPT), '--reference', 'https://ref.test/', '--implementation',
                             'https://impl.test/', '--recon', str(tmp_path/'missing.json'), '--surface-indices',
                             '0', '--positions', '0', '--out', str(tmp_path)],
                            cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and 'new directory' in result.stderr


@pytest.mark.parametrize("with_baseline", [False, True])
def test_real_canvas_visit_contexts_and_different_pixels_stay_diagnostic(tmp_path: Path, with_baseline: bool) -> None:
    browser = os.environ.get('UI_CLONE_CHROMIUM_PATH') or os.environ.get('AGENT_BROWSER_EXECUTABLE_PATH')
    if not browser or not Path(browser).is_file() or not shutil.which('node'):
        pytest.skip('Local Chromium and Node are required')
    doc = '<style>body{margin:0;height:1900px}canvas{position:fixed;top:20px;left:10px}</style><canvas id="canvas" width="48" height="48"></canvas><script>const c=document.querySelector("canvas").getContext("2d");c.fillStyle="COLOR";c.fillRect(0,0,48,48)</script>'
    (tmp_path/'reference.html').write_text(doc.replace('COLOR','red'))
    (tmp_path/'baseline.html').write_text(doc.replace('COLOR','red'))
    (tmp_path/'candidate.html').write_text(doc.replace('COLOR','blue').replace('left:10px','left:17px'))
    recon = tmp_path/'recon.json'
    recon.write_text(json.dumps({'gpuSurfaces': [{'selector': '#canvas', 'contextType': 'CANVAS2D'}]}))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f'http://127.0.0.1:{server.server_port}'
        out = tmp_path/'audit'
        extra = ['--baseline', origin+'/baseline.html'] if with_baseline else []
        proc = subprocess.run(['node', str(SCRIPT), '--reference', origin+'/reference.html',
                               '--implementation',origin+'/candidate.html', '--recon', str(recon),
                               '--surface-indices', '0', '--positions', '0,100', '--out', str(out),
                               '--executable', browser, '--python',sys.executable,'--settle-ms','0',
                               '--scroll-settle-ms','0', *extra],
                              cwd=ROOT, capture_output=True, text=True, timeout=55)
        assert proc.returncode == 0, proc.stderr[-1200:]
        report = json.loads((out/'gpu-audit.json').read_text())
        assert not report['acceptanceEligible'] and not report['wholeCloneCertified']
        assert report['scrollSettleMs'] == 0
        assert report['settleMs'] == 0
        expected_arms = ['r1', 'baseline', 'candidate', 'r2'] if with_baseline else ['r1', 'candidate', 'r2']
        assert [visit['arm'] for visit in report['visits']] == expected_arms
        assert all(not visit['errors'] for visit in report['visits'])
        assert all([sample['requestedY'] for sample in visit['samples']] == [0, 100, 0]
                   for visit in report['visits'])
        assert [x['leg'] for x in report['comparisons']] == ['forward','forward','return']
        for row in report['comparisons']:
            assert not row['issues']
            assert row['validSurfaceSample']
            assert row['geometryDeltas']['candidate']['x'] == 7
            assert row['referenceClip'] == [10,20,58,68]
            assert all(p['clip']==row['referenceClip'] for p in row['regionPairs'].values())
            assert set(row['regionPairs']) == ({'r1:candidate', 'candidate:r2', 'r1:r2',
                                                'r1:baseline', 'baseline:r2'} if with_baseline else
                                               {'r1:candidate', 'candidate:r2', 'r1:r2'})
            assert row['pairs']['r1:r2']['ssim'] == 1
            if with_baseline:
                assert row['geometryDeltas']['baseline']['x'] == 0
                for pair in ('r1:baseline', 'baseline:r2'):
                    assert row['pairs'][pair]['ssim'] == 1
                    assert row['pairs'][pair]['changedPixels'] == 0
            assert row['pairs']['r1:candidate']['changedPixels'] == 48*48
            assert row['pairs']['candidate:r2']['changedPixels'] == 48*48
            assert row['pairs']['r1:candidate']['ssim'] < 1
            assert all(v['canvas']['requestedContext']=='2d' for v in row['observations'].values())
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def test_ancestor_clipping_overlay_and_pointer_passthrough_keep_region_only(tmp_path: Path) -> None:
    browser = os.environ.get('UI_CLONE_CHROMIUM_PATH') or os.environ.get('AGENT_BROWSER_EXECUTABLE_PATH')
    if not browser or not Path(browser).is_file() or not shutil.which('node'):
        pytest.skip('Local Chromium and Node are required')
    html = '''<style>body{margin:0}.wrap{position:fixed;top:20px;width:48px;height:48px}
    #alpha{left:10px;opacity:0}#hidden{left:90px;content-visibility:hidden}
    #pointer{left:170px}#pointer canvas{pointer-events:none}#cover{left:250px}
    #cover .veil{position:absolute;inset:0;background:#fff;z-index:9}
    </style><div id="alpha" class="wrap"><canvas width="48" height="48"></canvas></div>
    <div id="hidden" class="wrap"><canvas width="48" height="48"></canvas></div>
    <div id="pointer" class="wrap"><canvas width="48" height="48"></canvas></div>
    <div id="cover" class="wrap"><canvas width="48" height="48"></canvas><div class="veil"></div></div>
    <script>for(const e of document.querySelectorAll('canvas')){const c=e.getContext('2d');c.fillStyle='red';c.fillRect(0,0,48,48)}</script>'''
    (tmp_path/'fixture.html').write_text(html)
    recon = tmp_path/'recon.json'
    recon.write_text(json.dumps({'gpuSurfaces': [{'selector': '#'+n+' canvas', 'contextType':'CANVAS2D'}
                                                for n in ('alpha','hidden','pointer','cover')]}))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}/fixture.html'
        out = tmp_path/'audit'
        proc = subprocess.run(['node',str(SCRIPT),'--reference',url,'--implementation',url,
                               '--recon',str(recon),'--surface-indices','0,1,2,3','--positions','0',
                               '--out',str(out),'--executable',browser,'--python',sys.executable,
                               '--settle-ms','0'],cwd=ROOT,capture_output=True,text=True,timeout=45)
        assert proc.returncode == 0,proc.stderr[-1200:]
        result = json.loads((out/'gpu-audit.json').read_text())
        rows = result['comparisons']
        assert len(rows) == 4
        for row in rows:
            assert row['issues'] and not row['validSurfaceSample']
            assert row['rendererAttribution'] == 'unresolved'
            assert not row['pairs'] and len(row['regionPairs']) == 3
            assert all(v['ssim']==1 for v in row['regionPairs'].values())
        assert rows[0]['observations']['r1']['visibility']['status']=='not-contributing'
        assert 'zero-effective-opacity' in rows[0]['observations']['r1']['visibility']['hiddenReasons']
        assert 'content-visibility-hidden' in rows[1]['observations']['r1']['visibility']['hiddenReasons']
        pointer = rows[2]['observations']['r1']['visibility']
        assert pointer['status']=='uncertain' and not pointer['hiddenReasons']
        assert 'pointer-events-none-prevents-hit-evidence' in pointer['uncertainty']
        assert 'occlusion-or-hit-routing-unresolved' in rows[3]['observations']['r1']['visibility']['uncertainty']
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def test_empty_webgl_context_is_not_a_renderer(tmp_path: Path) -> None:
    browser = os.environ.get('UI_CLONE_CHROMIUM_PATH')
    if not browser or not Path(browser).is_file():
        pytest.skip('Requires a Chromium path')
    doc = """<canvas width="48" height="48"></canvas><script>
      const canvas=document.querySelector('canvas'), gl=canvas.getContext('webgl');
      const p=gl.createProgram();
      for(const [type,source] of [
        [gl.VERTEX_SHADER,'void main(){gl_Position=vec4(0.,0.,0.,1.);gl_PointSize=10.;}'],
        [gl.FRAGMENT_SHADER,'void main(){gl_FragColor=vec4(1.,0.,0.,1.);}']
      ]){
        const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);gl.attachShader(p,shader);
      }
      gl.linkProgram(p);gl.useProgram(p);
      gl.drawArrays(gl.POINTS,0,location.search==='?empty'?0:1);
      canvas.getContext('webgl');
    </script>"""
    (tmp_path / 'index.html').write_text(doc)
    recon = tmp_path / 'recon.json'
    recon.write_text(json.dumps({'gpuSurfaces': [{'selector': 'canvas', 'contextType': 'WEBGL1'}]}))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}/'
        out = tmp_path / 'audit'
        proc = subprocess.run(['node', str(SCRIPT), '--reference', url, '--implementation', url + '?empty',
                               '--recon', str(recon), '--surface-indices', '0', '--positions', '0',
                               '--out', str(out), '--executable', browser, '--python', sys.executable,
                               '--settle-ms', '0'], cwd=ROOT, capture_output=True, text=True, timeout=45)
        assert proc.returncode == 0, proc.stderr[-1200:]
        result = json.loads((out / 'gpu-audit.json').read_text())
        row = result['comparisons'][0]
        assert row['observations']['r1']['canvas']['drawCalls'] == 1
        assert row['observations']['r2']['canvas']['drawCalls'] == 1
        candidate = row['observations']['candidate']['canvas']
        assert candidate['contextObserved'] and candidate['drawCalls'] == 0
        assert 'candidate: no WebGL draw submissions observed' in row['issues']
        assert not row['validSurfaceSample'] and not row['pairs']
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.server_close()


def test_baseline_and_scroll_settle_defaults_and_boundaries() -> None:
    base = ['--reference', 'https://ref.test/', '--implementation', 'https://impl.test/',
            '--recon', 'unused.json', '--surface-indices', '0', '--positions', '0', '--out', 'unused']
    for extra, expected in [([], 900), (['--scroll-settle-ms', '0'], 0),
                            (['--baseline', 'https://baseline.test/', '--scroll-settle-ms', '10000'], 10000)]:
        result = node('console.log(JSON.stringify(parseArgs('+json.dumps(base+extra)+')))')
        assert result['scrollSettle'] == expected
        assert result.get('baseline') == ('https://baseline.test/' if '--baseline' in extra else None)


@pytest.mark.parametrize('extra', [
    ['--baseline', 'file:///tmp/site.html'], ['--baseline', 'not-a-url'],
    ['--baseline', 'https://user:password@baseline.test/'],
    ['--baseline', 'https://baseline.test/', '--baseline', 'https://other.test/'],
    ['--baseline'], ['--scroll-settle-ms'], ['--scroll-settle-ms', '-1'],
    ['--scroll-settle-ms', '10001'], ['--scroll-settle-ms', '0.5'],
    ['--scroll-settle-ms', 'NaN'], ['--scroll-settle-ms', 'Infinity'],
    ['--scroll-settle-ms', '9007199254740992'],
    ['--scroll-settle-ms', '0', '--scroll-settle-ms', '1'],
])
def test_invalid_baseline_and_scroll_settle_options_are_rejected(extra: list[str]) -> None:
    base = ['--reference', 'https://ref.test/', '--implementation', 'https://impl.test/',
            '--recon', 'unused.json', '--surface-indices', '0', '--positions', '0', '--out', 'unused']
    assert node('let rejected=false;try{parseArgs('+json.dumps(base+extra)+')}catch{rejected=true};'
                'console.log(JSON.stringify(rejected))')
