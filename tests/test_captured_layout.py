"""Preserve selector positions in detached HTML and isolate new utilities."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_isolated_v4_utility_entry() -> None:
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            r"""
import {capturedUtilityEntry} from './scripts/extract/captured-layout.mjs';
import assert from 'node:assert/strict';
const tree = {classList:['hidden','ucs:flex'],querySelectorAll:()=>[{classList:['ucsx:grid']}]};
const entry=capturedUtilityEntry(tree);
assert.equal(entry.prefix,'ucsxx');
assert.equal(entry.css.split('prefix(ucsxx)').length,3);
assert.ok(entry.css.includes('source(none)'));
assert.ok(entry.css.includes('@source "./motion.ts";'));
assert.doesNotMatch(entry.css,/preflight/);
for(const value of ['../all.ts','./../all.ts','./bad";.ts','./**/*.jsx','https://example.test/a.js']){
  assert.throws(()=>capturedUtilityEntry(tree,value),/Invalid/);
}
""",
        ],
        cwd=ROOT,
        check=True,
        timeout=10,
    )


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_nonvisual_slots_prevent_empty_and_sibling_regressions() -> None:
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            r"""
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {preserveCapturedSlots,repairCapturedFlex} from './scripts/extract/captured-layout.mjs';
import assert from 'node:assert/strict';
const browser=await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try {
 const page=await browser.newPage();
 await page.setContent('<!doctype html><style>p{height:70px}p:empty{height:0}section{display:flex}article:first-child{flex:1}article:nth-child(2){height:300px}</style><main><p><script type="application/json">42</script></p><section><script type="application/json" id="secret">12</script><article></article><style></style></section><script type="application/json" style="display:block">22</script></main>');
 await page.addScriptTag({content:'(()=>{window.place='+preserveCapturedSlots.toString()+'})()'});
 const result=await page.evaluate(()=>(()=> {
   const fn=window.place;
   const source=document.querySelector('main');
   const copy=source.cloneNode(true);
   const measure=root=>[root.querySelector('p').offsetHeight,root.querySelector('article').offsetHeight,getComputedStyle(root.querySelector('article')).flex];
   const before=measure(source);
   const failed=source.cloneNode(true);
   failed.lastElementChild.remove();
   let caught=false;
   try { fn(source,failed); } catch { caught=true; }
   const count=fn(source,copy);
   const unproven=copy.querySelectorAll('script').length;
   copy.querySelectorAll('script,style').forEach(n=>n.remove());
   document.body.append(copy);
   const after=measure(copy);
   const safe=[...copy.querySelectorAll('template')].every(t=>!t.id&&!t.content.childNodes.length&&t.attributes.length===1);
   copy.querySelectorAll('template').forEach(n=>n.remove());
   return {before,after,broken:measure(copy),count,unproven,safe,caught,intact:failed.querySelectorAll('template').length===0};
 })());
 assert.deepEqual(result.before,[70,300,'0 1 auto']);
 assert.deepEqual(result.after,result.before);
 assert.deepEqual(result.broken,[0,0,'1 1 0%']);
 assert.equal(result.count,3);
 assert.equal(result.unproven,1);
 assert.ok(result.safe && result.caught && result.intact);
 await page.addScriptTag({content:'(()=>{window.repair='+repairCapturedFlex.toString()+'})()'});
 const applied=await page.evaluate(()=> (()=>{
   const key = JSON.stringify([['SECTION','',[]],['ARTICLE','',[]]]);
   const report = (impl, extra={})=>({viewportWidth:1440,viewportHeight:900,flexStartsClipped:false,
     flexStarts:[{key,count:1,first:impl,hiddenBefore:impl?0:2,height:impl?900:2700,flex:impl?'1 1 0%':'0 1 auto',...extra}]});
   const root=document.createElement('main');
   root.innerHTML='<section><article></article></section>';
   const values=[];
   for (const change of [{hiddenBefore:null},{hiddenBefore:1},{height:900},{count:2},{flex:'none'}]){
     values.push(window.repair(root,report(false),report(true),report(false,change)));
   }
   for (const change of [{flexStartsClipped:true},{viewportWidth:390}]) {
     try{window.repair(root,report(false),report(true),{...report(false),...change})}catch{values.push('rejected')}
   }
   values.push(window.repair(root,report(false),report(true),report(false)),root.querySelectorAll('template').length);
   try{window.repair(root,report(false),report(true),report(false))}catch{values.push('stale')}
   return values;
 })());
 assert.deepEqual(applied,[0,0,0,0,0,'rejected','rejected',2,2,'stale']);
} finally { await browser.close(); }
""",
        ],
        cwd=ROOT,
        check=True,
        timeout=30,
    )


@pytest.mark.parametrize(
    "invalid",
    [
        "<p><p></p></p>",
        "<p>open",
        "</p>",
        '<p data-ucs-paragraph="">x</p>',
        "<script>hello()</script>",
        "<iframe></iframe>",
    ],
)
def test_reject_untrusted_or_incomplete_paragraph_markup(tmp_path: Path, invalid: str) -> None:
    source, candidate = tmp_path / "source.html", tmp_path / "new.html"
    source.write_text(invalid)
    result = subprocess.run(
        [
            "python3",
            str(ROOT / "scripts/extract/protect_paragraphs.py"),
            str(source),
            str(candidate),
        ],
        capture_output=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert not candidate.exists()


def test_round_trip_captured_block_in_paragraph(tmp_path: Path) -> None:
    source, candidate = tmp_path / "source.html", tmp_path / "new.html"
    body = '<main>é &amp;\n<p title="a > b"><span><div>Split</div></span></p>\n<p>Normal</p></main>'
    source.write_text(body)
    args = [
        "python3",
        str(ROOT / "scripts/extract/protect_paragraphs.py"),
        str(source),
        str(candidate),
    ]
    subprocess.run(args, check=True, timeout=10)
    expected = body.replace("<p title", '<div data-ucs-paragraph="" title').replace(
        "</span></p>", "</span></div>"
    )
    assert candidate.read_text() == expected
    assert subprocess.run(args, capture_output=True, timeout=10).returncode != 0
    assert source.read_text() == body
    if not os.getenv("UI_CLONE_CHROMIUM_PATH"):
        return
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            r"""
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
import {readFileSync} from 'node:fs';
import {restoreCapturedParagraphs} from './scripts/extract/captured-layout.mjs';
import assert from 'node:assert/strict';
const browser=await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
try {
 const page=await browser.newPage();
 await page.addScriptTag({content:'(()=>{window.restore='+restoreCapturedParagraphs.toString()+'})()'});
 const result=await page.evaluate(html=>(()=> {
   const t=document.createElement('template');
   t.innerHTML=html;
   const count=window.restore(t.content);
   document.body.append(t.content);
   const inner=document.querySelector('main > p > span > div');
   return [count,document.querySelectorAll('p').length,inner?.textContent,inner?.closest('p').title,
     document.querySelectorAll('[data-ucs-paragraph]').length];
 })(),readFileSync(process.argv[1],'utf8'));
 assert.deepEqual(result,[1,2,'Split','a > b',0]);
} finally { await browser.close(); }
""",
            str(candidate),
        ],
        cwd=ROOT,
        check=True,
        timeout=30,
    )
