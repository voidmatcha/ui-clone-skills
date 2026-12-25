"""Independent clock fixtures for authored displays, including minute rollover."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_node(script: str) -> None:
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, check=True, timeout=30)


def test_wall_time_and_overlapping_minutes() -> None:
    run_node(r"""
import assert from 'node:assert/strict';
import {clockReading,elapsedSeconds} from './scripts/extract/clock-face.mjs';
const t=Date.UTC(2026,11,31,23,59,59,999);
assert.equal(clockReading(t,{utc:true,seconds:true}),'23:59:59');
assert.equal(clockReading(t+1,{utc:true,separator:' . '}),'00 . 00');
assert.equal(elapsedSeconds(t).length,60);
assert.deepEqual(elapsedSeconds(t+1),[{startMs:t+1,second:0,ageMs:0}]);
const overlap=elapsedSeconds(t+300,500);
assert.equal(overlap.length,61);
assert.equal(overlap[0].second,overlap.at(-1).second);
assert.equal(overlap[0].ageMs,60299);
assert.equal(overlap.at(-1).ageMs,299);
assert.equal(new Set(overlap.map(s=>s.startMs)).size,61);
assert.equal(elapsedSeconds(t+501,500).length,1);
for(const value of [NaN,Infinity,true,null,1.1,Number.MAX_SAFE_INTEGER]) {
  assert.throws(()=>clockReading(value));
  assert.throws(()=>elapsedSeconds(value));
}
assert.throws(()=>elapsedSeconds(t,60000));
""")


def test_stagger_survives_overlap_without_a_second_shuffle() -> None:
    run_node(r"""
import assert from 'node:assert/strict';
import {createCycleRanks, elapsedSeconds} from './scripts/extract/clock-face.mjs';
let calls=0;
const rank=createCycleRanks(60,()=>++calls%17/17);
const start=Date.UTC(2026,0,1);
const order=t=>elapsedSeconds(t,600).map(s=>rank(s.startMs-s.second*1000,s.second));
const first=order(start+59999);
assert.equal(new Set(first).size,60);
const next=rank(start+60000,0);
for(const ms of [0,15,345,599])
  assert.deepEqual(order(start+60000+ms),[...first,next]);
assert.equal(calls,118);
assert.notDeepEqual(order(start+119999),first);
assert.equal(order(start+120015).at(-1),rank(start+120000,0));
assert.equal(calls,177);
for (const key of [NaN,Infinity,null]) assert.throws(()=>rank(key,0));
for (const index of [-1,60,2.2]) assert.throws(()=>rank(start,index));
for (const n of [0,0.1,1e10]) assert.throws(()=>createCycleRanks(n));
assert.throws(()=>createCycleRanks(2,()=>1)(start,0));
""")


def test_daily_theme_boundaries_and_overnight_intervals() -> None:
    run_node(r"""
import assert from 'node:assert/strict';
import {clockTheme} from './scripts/extract/clock-face.mjs';
const base=Date.UTC(2026,0,1);
const day={lightMinute:395,darkMinute:1215,utc:true};
const night={lightMinute:1215,darkMinute:395,utc:true};
for (const [offset,expected] of [[0,'dark'],[395*60000-1,'dark'],[395*60000,'light'],
                                [1215*60000-1,'light'],[1215*60000,'dark'],[86400000,'dark']]) {
  assert.equal(clockTheme(base+offset, day),expected);
  assert.notEqual(clockTheme(base+offset, night),expected);
}
for(const lightMinute of [undefined,1215,-1,0.2,1440,true])
  assert.throws(()=>clockTheme(base,{...day,lightMinute}));
assert.throws(()=>clockTheme(base,{...day,utc:1}));
""")


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_live_digits_rollover_and_cleanup() -> None:
    run_node(r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadMotionRuntime} from './scripts/extract/motion-runtime.mjs';
const browser=await loadMotionRuntime().chromium.launch({executablePath:process.env.UI_CLONE_CHROMIUM_PATH});
const code=readFileSync('./scripts/extract/clock-face.mjs','utf8');
try {
  for(const timezoneId of ['UTC','Asia/Seoul']){
    const page=await browser.newPage({timezoneId});
    await page.setContent('<main>'+Array.from('88:88',s=>'<b><span>'+s+'</span></b>').join('')+'</main>');
    const result=await page.evaluate(async code=>(async()=>{
      const {bindClockDigits,clockTheme}=await import('data:text/javascript;charset=utf-8,'+encodeURIComponent(code));
      const digits=Array.from(document.querySelectorAll('span'));
      const fails=fn=>{try{fn();return false}catch{return true}};
      const transition={durationMs:800,staggerMs:50,offsetPercent:100,easing:'linear',outgoingClass:'old'};
      const invalid=[fails(()=>bindClockDigits([...digits,digits[0]])),
        fails(()=>bindClockDigits(digits,{transition:{...transition,easing:'invalid'}}))];
      const face=bindClockDigits(digits,{transition});
      const t=Date.UTC(2026,8,1,14,59,59,999);
      const state=()=>[digits.map(x=>x.textContent).join(''),document.querySelectorAll('.old[aria-hidden=true]').length];
      face.update(t);
      const before=state();
      face.update(t+1);
      const after=state();
      face.update(t+2,true);
      const reduced=state();
      face.update(t+60001);
      const changed=state();
      face.dispose();
      const theme=clockTheme(t,{lightMinute:420,darkMinute:1200});
      return {before,after,reduced,changed,invalid,theme,left:document.querySelectorAll('.old').length};
    })(),code);
    const local=timezoneId==='Asia/Seoul';
    assert.equal(result.theme,local?'dark':'light');
    assert.deepEqual(result.before,[local?'23:59':'14:59',0]);
    assert.deepEqual(result.after,[local?'00:00':'15:00',local?4:3]);
    assert.deepEqual(result.reduced,[local?'00:00':'15:00',0]);
    assert.deepEqual(result.changed,[local?'00:01':'15:01',1]);
    assert.deepEqual(result.invalid,[true,true]);
    assert.equal(result.left,0);
    await page.close();
  }
}finally{await browser.close()}
""")
