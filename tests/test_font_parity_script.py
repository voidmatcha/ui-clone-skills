from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/visual-debug/scripts/font-parity-check.sh"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")

# Execute the shipped in-page probe against a small DOM model, without a
# browser or network. Wrappers contain descendant text but no direct text.
HARNESS = r"""
const scenario = process.argv[2];
function element(tag, parent, family = 'Graphik, sans-serif', size = '20px', extra = {}) {
  return {tagName:tag, parentElement:parent, id:'', classList:[],
    style:{fontFamily:family, fontSize:size, opacity:'1', display:'block',
      visibility:'visible', contentVisibility:'visible', position:'static',
      clip:'auto', clipPath:'none'},
    getBoundingClientRect:() => ({width:100,height:20}), ...extra};
}
const body = element('BODY', null);
let parent = body;
if (scenario === 'wrapped') {
  parent = element('DIV', element('DIV', body, undefined, undefined, {id:'root'}));
}
const owner = element('SPAN', parent, scenario === 'changed' ? 'Graphik' : 'Mono',
  scenario === 'resized' ? '20px' : '10px',
  {classList:[scenario === 'different-owner' ? 'unrelated-caption' : 'caption']});
const nodes = [];
if (scenario.startsWith('clipped-') || scenario === 'announcer') {
  const clipped = element('SPAN', body, 'WrongFont', '1px', {
    id:'nuxt-route-announcer',
    getBoundingClientRect:() => ({width:1,height:1,x:-1,y:-1})});
  const clipper = scenario.includes('ancestor') ? element('DIV', body) : clipped;
  if (clipper !== clipped) clipped.parentElement = clipper;
  if (scenario.includes('rect') || scenario === 'announcer') {
    clipper.style.position = 'absolute';
    clipper.style.clip = 'rect(0px, 0px, 0px, 0px)';
  }
  if (scenario.includes('inset') || scenario === 'announcer') {
    clipper.style.clipPath = 'inset(50%)';
  }
  if (scenario === 'clipped-inset-horizontal') clipper.style.clipPath = 'inset(0 75% 0 25%)';
  if (scenario === 'clipped-inset-rounded') clipper.style.clipPath = 'inset(50% round 2px)';
  nodes.push({nodeValue:'Route announcement', parentElement:clipped});
}
if (scenario === 'tiny-visible') owner.getBoundingClientRect = () => ({width:1,height:1});
if (scenario === 'visible-rect') {
  owner.style.position = 'absolute';
  owner.style.clip = 'rect(0px, 10px, 10px, 0px)';
}
if (scenario === 'ignored-static-rect') owner.style.clip = 'rect(0px, 0px, 0px, 0px)';
if (scenario === 'visible-inset') owner.style.clipPath = 'inset(49%)';
if (scenario === 'visible-circle') owner.style.clipPath = 'circle(50%)';
if (scenario === 'visible-ancestor-inset') {
  owner.parentElement = element('DIV', body);
  owner.parentElement.style.clipPath = 'inset(10% 20%)';
}
if (scenario === 'hidden') {
  const hiddenParent = element('DIV', body);
  hiddenParent.style.opacity = '0';
  nodes.push({nodeValue:'Hidden cursor', parentElement:element('SPAN', hiddenParent, 'WrongFont')});
  const hiddenOwner = element('SPAN', body, 'WrongFont');
  hiddenOwner.style.visibility = 'hidden';
  nodes.push({nodeValue:'Hidden label', parentElement:hiddenOwner});
}
nodes.push({nodeValue:' \n ', parentElement:parent});
if (scenario !== 'empty' && !scenario.includes('only')) nodes.push({nodeValue:scenario === 'different' ? 'Other label' : '  Visible\n label  ', parentElement:owner});
global.NodeFilter = {SHOW_TEXT:4};
global.getComputedStyle = el => el.style;
global.document = {body, createTreeWalker:() => {
  let index = 0; return {nextNode:() => nodes[index++] || null};
}, fonts:{check:value => !value.includes('GeistMono')},
styleSheets:[{cssRules:['Graphik','SemiSqueezed','GeistMono','Mono'].map(family =>
  ({type:5,style:{getPropertyValue:() => family}}))}]};
console.log(eval(process.argv[1]));
"""


def sample(scenario: str) -> dict[str, object]:
    source = SCRIPT.read_text(encoding="utf-8")
    match = re.search(r"EVAL_PRIMARY_FAMILY='([\s\S]*?)'\n\nextract_family", source)
    assert match is not None
    result = subprocess.run(
        ["node", "-e", HARNESS, match.group(1), scenario],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return cast(dict[str, object], json.loads(result.stdout))


def report(tmp_path: Path, ref: dict[str, object], impl: dict[str, object]) -> dict[str, object]:
    """Run the production shell report writer with captured eval responses."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, payload in (("ref", ref), ("impl", impl)):
        (tmp_path / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
    cli = bin_dir / "agent-browser"
    cli.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, pathlib, sys\n"
        "with (pathlib.Path(os.environ['FONT_TEST_ROOT']) / 'calls.jsonl').open('a') as log:\n"
        "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if 'eval' in sys.argv:\n"
        "    session = sys.argv[sys.argv.index('--session') + 1]\n"
        "    side = 'ref' if session.endswith('-ref') else 'impl'\n"
        "    raw = (pathlib.Path(os.environ['FONT_TEST_ROOT']) / (side + '.json')).read_text()\n"
        "    print(json.dumps(raw))\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FONT_TEST_ROOT": str(tmp_path),
    }
    subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "font-test",
            "https://ref.invalid",
            "https://impl.invalid",
            str(tmp_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return cast(dict[str, object], json.loads((tmp_path / "font-parity.json").read_text(encoding="utf-8")))


def test_font_parity_waits_for_measured_intro_on_both_sides(tmp_path: Path) -> None:
    (tmp_path / "recon.json").write_text(json.dumps({"introSettleMs": 5940}), encoding="utf-8")
    report(tmp_path, sample("plain"), sample("plain"))
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    waits = [args for args in calls if "wait" in args]
    assert len(waits) == 2
    assert all(args[-2:] == ["wait", "5940"] for args in waits)


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("wrapped", "match"),
        ("changed", "mismatch"),
        ("resized", "mismatch"),
        ("hidden", "match"),
        ("different", "inconclusive"),
        ("different-owner", "inconclusive"),
        ("empty", "inconclusive"),
        ("announcer", "match"),
        ("clipped-rect", "match"),
        ("clipped-inset", "match"),
        ("clipped-ancestor-rect", "match"),
        ("clipped-ancestor-inset", "match"),
        ("clipped-inset-horizontal", "match"),
        ("clipped-inset-rounded", "match"),
        ("clipped-only-rect", "inconclusive"),
        ("clipped-only-inset", "inconclusive"),
        ("tiny-visible", "match"),
        ("visible-rect", "match"),
        ("ignored-static-rect", "match"),
        ("visible-inset", "match"),
        ("visible-circle", "match"),
        ("visible-ancestor-inset", "match"),
    ],
)
def test_font_parity_uses_corresponding_visible_direct_text(
    tmp_path: Path,
    scenario: str,
    expected: str,
) -> None:
    ref, impl = sample("plain"), sample(scenario)
    result = report(tmp_path, ref, impl)
    assert result["parity"] == expected
    assert ref["family"] == "Mono"
    assert ref["sampleText"] == "Visible label"
    assert ref["targetIdentity"] == {"tag": "span", "id": None, "classes": ["caption"]}
    assert ref["fontSize"] == "10px"
    assert ref["loaded"] is True
    assert (
        impl["families"]
        == ref["families"]
        == [
            {"family": "Graphik", "loaded": True},
            {"family": "SemiSqueezed", "loaded": True},
            {"family": "GeistMono", "loaded": False},
            {"family": "Mono", "loaded": True},
        ]
    )
    if expected == "inconclusive":
        assert "not corresponding" in str(result["reason"])
    else:
        assert impl["sampleText"] == ref["sampleText"]
        assert impl["targetIdentity"] == ref["targetIdentity"]
    if scenario == "changed":
        assert impl["family"] == "Graphik"
    if scenario == "resized":
        assert impl["family"] == ref["family"]
        assert impl["fontSize"] == "20px"
    if scenario == "empty" or "only" in scenario:
        assert impl["sampled"] is False


def test_font_parity_stays_inconclusive_when_both_samples_are_fully_clipped(tmp_path: Path) -> None:
    result = report(tmp_path, sample("clipped-only-rect"), sample("clipped-only-inset"))
    assert result["parity"] == "inconclusive"
