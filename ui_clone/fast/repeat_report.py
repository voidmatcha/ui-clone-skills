"""Present repeat capture evidence without deriving an acceptance verdict."""

from __future__ import annotations

import html
import json
import math
from pathlib import PurePosixPath
from typing import Any

_RUNS = ("r1", "r2", "r3", "c1", "c2", "c3")
_KINDS = {"static", "time", "phase", "controlled"}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    return value


def _file(value: Any) -> str | None:
    if not isinstance(value, str) or not value or any(c in value for c in ":\\%?#\x00"):
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".png":
        return None
    return value


def _payload(report: dict[str, Any]) -> dict[str, Any]:
    slots = []
    for raw in _list(report.get("slots")):
        item = _dict(raw)
        frames = {}
        for name, raw_frame in _dict(item.get("frames")).items():
            if name not in _RUNS:
                continue
            frame = dict(_dict(raw_frame))
            frame["file"] = _file(frame.get("file"))
            frames[name] = frame
        slots.append({
            "id": item.get("id", "Unknown"),
            "kind": item.get("kind") if item.get("kind") in _KINDS else "unknown",
            "frames": frames,
            "measurement": _dict(item.get("measurement")),
            "issues": _list(item.get("issues")),
        })
    actions = [_dict(v) for v in _list(report.get("actions"))]
    return _dict(_safe({
        "slots": slots, "actions": actions, "issues": _list(report.get("issues")),
        "status": report.get("status") if report.get("status") in {"observed", "incomplete"} else "incomplete",
    }))


def render_repeat(report: dict[str, Any]) -> str:
    """Render every recorded slot and pair, retaining unknown observations."""
    data = _payload(report)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return _DOCUMENT.replace("__STATUS__", html.escape(data["status"].upper())).replace(
        "__PAYLOAD__", payload
    )


_DOCUMENT = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Repeated motion audit</title><style>
*{box-sizing:border-box}body{margin:0 auto;padding:0 4vw 48px;max-width:1600px;background:#f5f5f0;color:#202721;font:15px/1.6 system-ui,sans-serif;font-variant-numeric:tabular-nums}a{color:inherit}header,.line,.controls{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}header{padding:22px 0;border-bottom:1px solid #c5ccc1;font:12px ui-monospace,monospace;letter-spacing:.08em}h1{font-size:clamp(32px,4vw,60px);line-height:1.1;letter-spacing:-.06em;margin:32px 0 16px;font-weight:650}h2{font-size:22px;margin:0 0 8px;font-weight:620}h3{font-size:16px;margin:0 0 8px}.intro{max-width:950px;margin-bottom:26px;color:#535d53}.grid{display:grid;grid-template-columns:1fr 1fr;gap:24px}.card{border-top:1px solid #c5ccc1;padding-top:18px}.kinds{display:grid;grid-template-columns:repeat(4,1fr);gap:18px;margin:24px 0 32px}.kinds p{font-size:13px;margin:0;color:#566054}p{margin:6px 0 14px}label{font-size:13px;font-weight:600}select{display:block;background:#fff;border:1px solid #adb7a8;color:inherit;border-radius:4px;padding:10px;font:inherit;max-width:100%;margin:5px 0 16px;width:100%}label:first-child{flex:2;min-width:220px}label:last-child{flex:1;min-width:180px}.photos{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start;margin:20px 0}figure{margin:0;min-width:0}img{display:block;width:100%;height:auto;border:1px solid #d1d6cd;background:#fff}figcaption{font:12px/1.65 ui-monospace,monospace;overflow-wrap:anywhere;margin-top:7px}.unavailable{min-height:160px;display:grid;place-content:center;background:#e8ebe3;border:1px dashed #b5bcb0;padding:20px;font-size:13px}.score{font:clamp(26px,3vw,44px) ui-monospace,monospace;letter-spacing:-.06em;color:#27563d}.note{color:#5d6257;font-size:13px}.alert{color:#7b3e16;background:#efebe0;border-left:3px solid #ab6f2b;padding:10px 14px;margin:14px 0;overflow-wrap:anywhere}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:13px;margin:12px 0 20px}th,td{text-align:left;vertical-align:top;border-bottom:1px solid #d5d9d0;padding:9px 10px 9px 0;white-space:normal;overflow-wrap:anywhere}th{font-weight:600;color:#5a6457;font-size:12px}td:first-child{font-weight:600}button{font:inherit;background:none;border:0;color:#24563b;text-align:left;cursor:pointer;padding:0;text-decoration:underline;text-underline-offset:3px}button:focus-visible,select:focus-visible{outline:3px solid #2f684c}tr[data-selected=true]{background:#e0e8dc}ul{padding-left:20px}.empty{color:#737a6f;font-style:italic}footer{margin-top:32px;border-top:1px solid #c5ccc1;padding-top:16px;color:#626b5d;font-size:13px}section{margin-top:28px}.details{font:12px ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;max-height:320px;overflow:auto}details{margin:12px 0}summary{cursor:pointer;font-size:13px;font-weight:600}
@media(max-width:780px){.grid,.kinds{grid-template-columns:1fr 1fr}.kinds{gap:16px}.grid{display:block}.card{margin:18px 0}.photos{gap:8px}body{padding:0 4vw 30px}header{font-size:10px}th,td{padding-right:8px}table{min-width:580px}.controls label{min-width:100%;margin:0}.score{font-size:30px}}
</style></head><body>
<header><strong>UI CLONE / REPEAT AUDIT</strong><span>__STATUS__ · DIAGNOSTIC</span></header>
<h1>Does the motion repeat?</h1>
<p class="intro">Three independent reference visits and three candidate visits reveal capture variation. Every available pair stays visible. This report presents measurements and unresolved observations. It does not establish whole-site completion.</p>
<div class="kinds">
<div class="card"><h3>Static</h3><p>Compare stable repeated captures at the same reachable state.</p></div>
<div class="card"><h3>Fixed input time</h3><p>Compare declared times after input. Actual shutter intervals remain attached.</p></div>
<div class="card"><h3>Observed phase</h3><p>Compare the same declared state. Read the elapsed input time beside it.</p></div>
<div class="card"><h3>Controlled pose</h3><p>Compare explicitly supported animation progress. Live response timing is measured separately.</p></div>
</div>
<div id="issues"></div>
<section aria-label="Screenshot evidence"><div class="controls"><label>Capture slot<select id="slots"></select></label><label>Recorded pair<select id="pairs"></select></label></div>
<div class="line"><h2 id="slot-name">No captured slots</h2><span id="slot-status" class="note"></span></div>
<p id="slot-note" class="note"></p><div id="pair-score" class="score" aria-live="polite"></div><p id="pair-note"></p>
<div class="photos" id="photos"></div>
<div class="grid"><div class="card"><h3>Repeated pair distributions</h3><p class="note">Reference and candidate repeat variation remain separate from cross comparisons. Distributions include unresolved pairs. Check the eligible count before interpreting a score.</p><div class="scroll"><table><thead><tr><th>Group</th><th>Eligible / measured / expected</th><th>SSIM min / median / max</th><th>Changed px min / median / max</th></tr></thead><tbody id="distribution"></tbody></table></div></div>
<div class="card"><h3>All pair measurements</h3><p class="note">Select a pair to inspect its images and actual capture intervals. An unavailable or ineligible measurement stays unresolved.</p><div class="scroll"><table><thead><tr><th>Pair</th><th>Group</th><th>SSIM</th><th>Changed pixels</th><th>Eligible</th></tr></thead><tbody id="pair-table"></tbody></table></div></div></div></section>
<section><h2>Input timing and trajectory</h2><p class="note">These traces use the input origin. A positive fixed shift means the second visit is later. Both RMS values use the same interior time range. A limit flag means the shift reached the search boundary. The bounded DTW diagnostic describes a possible time correspondence. Its lag remains visible and it provides no pixel or timing acceptance verdict.</p><div id="actions"></div></section>
<footer>Original viewport pixels · All available pairings · Missing samples remain unresolved · No automatic acceptance decision</footer>
<script type="application/json" id="repeat-data">__PAYLOAD__</script>
<script>(()=>{
'use strict';
const data=JSON.parse(document.querySelector('#repeat-data').textContent),$=s=>document.querySelector(s);
const obj=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{},arr=v=>Array.isArray(v)?v:[];
const num=v=>typeof v==='number'&&Number.isFinite(v),fmt=v=>!num(v)?'Unknown':v!==1&&Math.abs(v-1)<0.000001?String(v):v.toLocaleString('en-US',{maximumFractionDigits:9});
const text=(tag,value,cls)=>{const el=document.createElement(tag);el.textContent=String(value);if(cls)el.className=cls;return el};
const label={r1:'Reference 1',r2:'Reference 2',r3:'Reference 3',c1:'Candidate 1',c2:'Candidate 2',c3:'Candidate 3'};
const kinds={static:'Static',time:'Fixed input time',phase:'Observed phase',controlled:'Controlled pose',unknown:'Unknown capture kind'};
const addIssues=(parent,items)=>{arr(items).forEach(v=>parent.append(text('div',v,'alert')))};
const triple=o=>{o=obj(o);return [o.min,o.median,o.max].map(fmt).join(' / ')};
const tableRow=(parent,values)=>{const tr=document.createElement('tr');values.forEach(v=>tr.append(text('td',v)));parent.append(tr);return tr};
const option=(parent,name,value)=>{const o=text('option',name);o.value=String(value);parent.append(o)};
let slotIndex=0,pairIndex=0;
addIssues($('#issues'),data.issues);
arr(data.slots).forEach((s,i)=>option($('#slots'),(kinds[s.kind]||kinds.unknown)+' · '+s.id,i));
function renderPair(){
 const slot=obj(data.slots[slotIndex]),measurement=obj(slot.measurement),pair=obj(arr(measurement.pairs)[pairIndex]);
 $('#pair-score').textContent=num(pair.ssim)?'SSIM '+fmt(pair.ssim):'SSIM unavailable';
 $('#pair-note').textContent=num(pair.ae)?fmt(pair.ae)+' changed pixels · '+(pair.eligible===true?'Eligible recorded pair':'Unresolved recorded pair'):'No measured pair is available.';
 if(arr(pair.issues).length)$('#pair-note').textContent+=' '+pair.issues.join(' · ');
 $('#photos').replaceChildren();
 [pair.left||'r1',pair.right||'c1'].forEach(side=>{
  const f=obj(obj(slot.frames)[side]),figure=document.createElement('figure');
  if(f.file){const image=document.createElement('img');image.src=f.file;image.alt=(label[side]||side)+' captured screenshot';image.loading='lazy';image.addEventListener('error',()=>{image.replaceWith(text('div','Screenshot file unavailable','unavailable'))},{once:true});figure.append(image)}
  else figure.append(text('div','No screenshot available','unavailable'));
  const interval=arr(f.window),windowText=num(f.localTimeMs)?fmt(f.localTimeMs)+' ms local / '+fmt(f.activeDurationMs)+' ms active':interval.length===2?interval.map(fmt).join(' – ')+' ms':'Unknown capture interval';
  figure.append(text('figcaption',(label[side]||side)+' · '+windowText+' · State '+(f.state||'Unknown')+' · '+(f.eligible===true?'eligible':'unresolved')));
  if(num(f.ms))figure.append(text('p','Compositor timestamp '+fmt(f.ms)+' ms after input. Interval above brackets the observed state.','note'));
  if(arr(f.values).length)figure.append(text('p','Metric during capture '+f.values.map(fmt).join(' → '),'note'));
  addIssues(figure,f.issues);$('#photos').append(figure);
 });
 [...$('#pair-table').children].forEach((tr,i)=>tr.dataset.selected=String(i===pairIndex));
}
function renderSlot(){
 const slot=obj(data.slots[slotIndex]),measurement=obj(slot.measurement),pairs=arr(measurement.pairs);
 $('#slot-name').textContent=(kinds[slot.kind]||kinds.unknown)+' · '+(slot.id||'No captured slots');
 $('#slot-status').textContent=measurement.status||'Unmeasurable';
 const missing=arr(measurement.issues).length;
 $('#slot-note').textContent=[...arr(slot.issues),missing?missing+' unresolved observations. Individual reasons appear with each selected pair.':''].join(' · ');
 $('#pairs').replaceChildren();$('#pair-table').replaceChildren();$('#distribution').replaceChildren();
 pairs.forEach((p,i)=>{
  option($('#pairs'),(label[p.left]||p.left)+' ↔ '+(label[p.right]||p.right),i);
  const tr=tableRow($('#pair-table'),['',p.group||'Unknown',fmt(p.ssim),fmt(p.ae),p.eligible===true?'Yes':'Unresolved']);
  const b=text('button',String(p.left)+' ↔ '+String(p.right));b.type='button';b.onclick=()=>{pairIndex=i;$('#pairs').value=String(i);renderPair()};tr.firstChild.append(b);
 });
 for(const group of ['reference','candidate','cross']){
  const d=obj(obj(measurement.distributions)[group]);
  tableRow($('#distribution'),[group,[d.eligibleCount,d.count,d.expected].map(fmt).join(' / '),triple(d.ssim),triple(d.ae)]);
 }
 pairIndex=pairs.findIndex(p=>p.left==='r1'&&p.right==='c1');if(pairIndex<0)pairIndex=0;
 $('#pairs').value=String(pairIndex);renderPair();
}
$('#slots').onchange=()=>{slotIndex=Number($('#slots').value);renderSlot()};
$('#pairs').onchange=()=>{pairIndex=Number($('#pairs').value);renderPair()};
arr(data.actions).forEach(action=>{
 const section=document.createElement('section');section.className='card';section.append(text('h3',action.id||'Unnamed action'));section.append(text('p',[action.status,action.metric].filter(Boolean).join(' · ')||'Unknown','note'));addIssues(section,action.issues);
 const counts=obj(action.stateTiming);
 const groups=Object.entries(counts);
 if(groups.some(([,v])=>Object.keys(obj(v)).some(key=>key!=='unavailable'))){
  section.append(text('h4','Discrete state timing'));
  for(const [group,values] of groups){
   const row=Object.entries(obj(values)).map(([status,n])=>fmt(n)+' '+status).join(' · ');
   section.append(text('p',group+' pairs · '+row));
  }
  section.append(text('p','Later and earlier refer to the second visit. Overlap means the observations allow either timing. Each pair reuses two of the six visits.','note'));
 }
 const scroll=document.createElement('div');scroll.className='scroll';const table=document.createElement('table'),head=document.createElement('thead'),body=document.createElement('tbody');
 tableRow(head,['Visit','First change (ms)','Last change (ms)','Largest frame gap (ms)','Initial state','Final state','Metric start / last sample','Held (ms)']);
 Object.entries(obj(action.runs)).forEach(([key,run])=>{run=obj(run);tableRow(body,[label[key]||key,fmt(run.onsetMs),fmt(run.lastChangeMs),fmt(run.maxGapMs),run.startState||'Unknown',run.endState||'Unknown',[run.initialValue,run.lastValue].map(fmt).join(' / '),num(run.heldMs)?fmt(run.heldMs):'—'])});table.append(head,body);scroll.append(table);section.append(scroll);
 const pairs=document.createElement('div');pairs.className='scroll';const pt=document.createElement('table'),ph=document.createElement('thead'),pb=document.createElement('tbody');
 tableRow(ph,['Pair / group','Trajectory mean / max','Observed state sequence','State timing / lag bounds (ms)','State samples compared / requested','State mismatches / missing','State mismatch / covered / missing (ms)','State transition uncertainty (ms)','Fixed shift (ms)','RMS raw / residual','DTW mean / max','DTW maximum lag (ms)','Availability']);
 arr(action.pairs).forEach(p=>{
  const t=obj(p.trajectory),a=obj(p.alignment),s=obj(p.state),f=obj(p.fixedShift),st=obj(s.sameTime),tt=obj(s.transitionTiming);
  const bounds=arr(tt.changes).slice(0,3).map(c=>arr(obj(c).lagBoundsMs).map(fmt).join(' to '));
  const stateTiming=[tt.status||'Unknown',...bounds,arr(tt.changes).length>3?'See recorded values':''].filter(Boolean).join(' · ');
  tableRow(pb,[String(p.left)+' ↔ '+String(p.right)+' / '+(p.group||'Unknown'),fmt(t.meanAbsoluteError)+' / '+fmt(t.maxAbsoluteError),s.sameSequence===true?'Same':s.sameSequence===false?'Different':'Unknown',stateTiming,[st.comparedSamples,st.requestedSamples].map(fmt).join(' / '),[st.mismatchedSamples,st.missingSamples].map(fmt).join(' / '),[st.mismatchedDurationMs,st.coveredDurationMs,st.missingDurationMs].map(fmt).join(' / '),fmt(st.transitionUncertaintyDurationMs),fmt(f.shiftMs)+(f.boundaryHit?' (limit)':''),fmt(f.rawRms)+' / '+fmt(f.residualRms),fmt(a.meanAbsoluteError)+' / '+fmt(a.maxAbsoluteError),fmt(a.maxLagMs),[t.status,st.status,a.status,a.reason,f.reason,...arr(p.issues)].filter(Boolean).join(' · ')||'Unknown']);
 });pt.append(ph,pb);pairs.append(pt);section.append(pairs);section.append(text('p','State sample counts use the raw 16 ms grid. Duration is estimated separately at raw observation boundaries using the preceding label, with named bounding observations no more than 100 ms apart. Off-grid blanks reduce duration coverage even when no grid sample is missing. Off-grid mismatches can have duration with zero mismatched samples. Transition uncertainty is the union of supported changed-label brackets. It does not identify an exact transition time. Original brackets remain in recorded action values.','note'));
 const detail=document.createElement('details');detail.append(text('summary','Recorded action values'));detail.append(text('pre',JSON.stringify(action,null,2),'details'));section.append(detail);$('#actions').append(section);
});
if(!arr(data.actions).length)$('#actions').append(text('p','No input timing or trajectory observations were recorded.','empty'));
if(!arr(data.slots).length){$('#slots').disabled=true;$('#pairs').disabled=true}
renderSlot();
})();</script></body></html>'''
