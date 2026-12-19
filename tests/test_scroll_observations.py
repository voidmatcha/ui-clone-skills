"""Validate scroll capture plans and preserve unresolved DOM evidence."""
from __future__ import annotations

import json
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
