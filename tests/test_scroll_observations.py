"""Validate scroll capture plans and preserve unresolved DOM evidence."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / 'scripts/extract/scroll-observations.mjs').as_uri()


@pytest.mark.parametrize('sidecar', [False, True])
def test_existing_observation_files_are_preserved(tmp_path: Path, sidecar: bool) -> None:
    path = tmp_path / 'sample.json'
    occupied = tmp_path / 'sample.json.meta.json' if sidecar else path
    occupied.write_text('saved')
    result = subprocess.run(['node', 'scripts/extract/scroll-observations.mjs', '--out', str(path)],
                            cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    assert 'unused capture' in result.stderr
    assert occupied.read_text() == 'saved'
    assert list(tmp_path.iterdir()) == [occupied]


def node(source: str) -> Any:
    result = subprocess.run(['node', '--input-type=module', '-e', source], cwd=ROOT,
                            capture_output=True, text=True, timeout=15, check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize('change', [
    {'positions':'0,,10'}, {'positions':[0, 0]}, {'positions':[10, 0]},
    {'positions':[0, -1]}, {'positions':[0, None]}, {'positions':[0]},
    {'url':'file:///tmp/site.html'}, {'selectors':[]}, {'selectors':['a','a']},
    {'settleMs':-1}, {'readyMs':30001}, {'returnTrip':'yes'},
])
def test_rejects_bad_plans(change: dict[str, Any]) -> None:
    result = node(f'''import {{validatePlan}} from {json.dumps(MODULE)};
const plan={{url:'https://example.com',positions:[0,900],selectors:['#card'],...{json.dumps(change)}}};
try{{validatePlan(plan);console.log(false)}}catch{{console.log(true)}}''')
    assert result is True


def test_accepts_explicit_plan_without_implied_return() -> None:
    result = node(f'''import {{validatePlan}} from {json.dumps(MODULE)};
console.log(JSON.stringify(validatePlan({{url:'https://example.com',positions:'0,900,925',selectors:['.card']}})));''')
    assert result['positions'] == [0, 900, 925]
    assert result['returnTrip'] is False


def test_collector_keeps_missing_and_ambiguous_selectors_without_choosing_one() -> None:
    result = node(f'''import {{sampleStyles}} from {json.dumps(MODULE)};
const el={{getBoundingClientRect:()=>({{x:0,y:30,width:50,height:70}})}};
globalThis.window={{scrollY:0}};
globalThis.innerWidth=1440; globalThis.innerHeight=900;
globalThis.location={{href:'https://example.com/'}};
globalThis.document={{querySelectorAll:s=>{{if(s==='[')throw Error('invalid');return s==='#missing'?[]:s==='.multiple'?[el,el]:[el]}}}};
globalThis.getComputedStyle=()=>({{opacity:'.5',transformOrigin:'25px 70px',clipPath:'inset(1px)',inset:'0px',transform:'none',display:'block',visibility:'visible'}});
console.log(JSON.stringify(sampleStyles(['#missing','.multiple','#unique','['])));''')
    assert result['targets']['#missing'] == {'status':'missing', 'count':0}
    assert result['targets']['.multiple'] == {'status':'ambiguous', 'count':2}
    assert result['elements']['.multiple'] == {}
    assert result['elements']['#missing'] == {}
    assert result['elements']['#unique']['transformOrigin'] == '25px 70px'
    assert result['targets']['[']['status'] == 'invalid-selector'
    assert result['y'] == result['finalY'] == 0
    assert result['issues'] == ['invalid selector: [']


@pytest.mark.parametrize(('overrides', 'explicit', 'expected'), [
    ({}, None, {'channel': 'chrome'}),
    ({'UI_CLONE_BROWSER_CHANNEL': 'msedge'}, None, {'channel': 'msedge'}),
    ({'AGENT_BROWSER_EXECUTABLE_PATH': '/agent/browser'}, None,
     {'executablePath': '/agent/browser'}),
    ({'UI_CLONE_CHROMIUM_PATH': '/ui/browser', 'AGENT_BROWSER_EXECUTABLE_PATH': '/agent/browser'},
     None, {'executablePath': '/ui/browser'}),
    ({'UI_CLONE_CHROMIUM_PATH': '/ui/browser'}, '/explicit/browser',
     {'executablePath': '/explicit/browser'}),
])
def test_installed_capture_uses_shared_runtime_and_browser_selection(
    tmp_path: Path, overrides: dict[str, str], explicit: str | None,
    expected: dict[str, str],
) -> None:
    """Run the installed recorder without a checkout node_modules or a browser download."""
    package = tmp_path / 'plugin'
    scripts = package / 'scripts/extract'
    scripts.mkdir(parents=True)
    for name in ('scroll-observations.mjs', 'motion-runtime.mjs', 'motion-runtime-lock.json'):
        shutil.copy2(ROOT / 'scripts/extract' / name, scripts / name)
    for name in ('package.json', 'package-lock.json'):
        shutil.copy2(ROOT / name, package / name)
    pin = json.loads((scripts / 'motion-runtime-lock.json').read_text())
    digest = hashlib.sha256(pin['integrity'].encode()).hexdigest()[:16]
    cache = tmp_path / 'cache' / 'ui-clone-skills' / 'node-runtime'
    runtime = cache / f"{pin['version']}-{digest}" / 'node_modules/playwright-core'
    runtime.mkdir(parents=True)
    (runtime / 'package.json').write_text(json.dumps({'version': pin['version'], 'main': 'index.cjs'}))
    (runtime / 'index.cjs').write_text('''
const {writeFileSync} = require('node:fs');
module.exports = {chromium: {launch: async options => {
  writeFileSync(process.env.LAUNCH_OPTIONS, JSON.stringify(options));
  let y = 0;
  return {
    newPage: async () => ({
      goto: async () => ({ok: () => true}),
      waitForTimeout: async () => {},
      evaluate: async (fn, arg) => {
        if (fn.name === 'sampleStyles') return {
          y, finalY: y, ms: 1, timeOrigin: 1, documentUrl: 'https://example.com/',
          issues: [], elements: {}, targets: {}, viewport: [1440,900]
        };
        if (typeof arg === 'number') { y = arg; return 0; }
        return {timeOrigin: 1, documentUrl: 'https://example.com/'};
      }
    }),
    close: async () => {}
  };
}}};
''')
    env = os.environ.copy()
    for key in ('UI_CLONE_CHROMIUM_PATH', 'AGENT_BROWSER_EXECUTABLE_PATH', 'UI_CLONE_BROWSER_CHANNEL'):
        env.pop(key, None)
    launch = tmp_path / 'launch.json'
    env.update(HOME=str(tmp_path / 'home'), XDG_CACHE_HOME=str(tmp_path / 'cache'),
               LAUNCH_OPTIONS=str(launch), **overrides)
    options = {'url': 'https://example.com/', 'positions': [0, 100], 'selectors': ['#card'],
               'readyMs': 0, 'settleMs': 0, 'returnTrip': True, 'executablePath': explicit}
    source = f'''import {{captureScrollObservations}} from './scripts/extract/scroll-observations.mjs';
console.log(JSON.stringify(await captureScrollObservations({json.dumps(options)})));'''
    result = subprocess.run(['node', '--input-type=module', '-e', source], cwd=package,
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(launch.read_text()) == expected
    observed = json.loads(result.stdout)
    assert observed['metadata']['issues'] == []
    assert observed['metadata']['observedSamples'] == observed['metadata']['expectedSamples'] == 3
    assert observed['metadata']['diagnosticOnly'] is True
    assert observed['metadata']['acceptanceEligible'] is False
    assert [sample['y'] for sample in observed['samples']] == [0, 100, 0]
    assert not (package / 'node_modules').exists()
    if explicit is None:
        entrypoint = tmp_path / 'scroll.mjs'
        entrypoint.symlink_to(scripts / 'scroll-observations.mjs')
        output = tmp_path / 'samples.json'
        cli = subprocess.run([
            'node', str(entrypoint), '--url', 'https://example.com/', '--selector', '#card',
            '--positions', '0,100', '--return', '--ready-ms', '0', '--settle-ms', '0',
            '--out', str(output),
        ], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15)
        assert cli.returncode == 0, cli.stderr
        assert json.loads(launch.read_text()) == expected
        assert len(json.loads(output.read_text())) == 3
        metadata = json.loads(output.with_suffix('.json.meta.json').read_text())
        assert metadata['observedSamples'] == metadata['expectedSamples'] == 3
        assert metadata['issues'] == []
