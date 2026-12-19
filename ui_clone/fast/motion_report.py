"""Offline, interactive presentation of observed motion evidence."""

from __future__ import annotations

import html
import json
import math
from typing import Any


def _numeric(value: Any, prefix: str = "") -> dict[str, float]:
    if isinstance(value, bool):
        return {}
    if isinstance(value, int | float) and math.isfinite(value):
        return {prefix: float(value)}
    result: dict[str, float] = {}
    if isinstance(value, dict):
        for key, child in value.items():
            result.update(_numeric(child, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            result.update(_numeric(child, f"{prefix}[{index}]"))
    return result


def _json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): _json_safe(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_json_safe(child) for child in value]
    return value


def _samples(track: Any) -> list[dict[str, Any]]:
    if not isinstance(track, dict) or not isinstance(track.get("samples"), list):
        return []
    return [sample for sample in track["samples"] if isinstance(sample, dict)]


def _box_state(sample: dict[str, Any]) -> dict[str, str]:
    box = sample.get("box")
    if (
        not isinstance(box, dict)
        or box.get("visibility") not in ("visible", "hidden", "collapse")
        or type(box.get("zeroOpacity")) is not bool
    ):
        return {}
    return {"visibility": box["visibility"], "zeroOpacity": "yes" if box["zeroOpacity"] else "no"}


def render_report(report: dict[str, Any]) -> str:
    """Render recorded data only. No page scripts or remote resources are loaded."""
    reference = _samples(report.get("reference"))
    candidate = _samples(report.get("candidate"))
    comparison = report.get("comparison")
    comparison = comparison if isinstance(comparison, dict) else {}
    failures = comparison.get("failures")
    failures = failures if isinstance(failures, list) else []
    status = str(report.get("status", "unmeasurable"))
    if status not in {"observed", "match", "different", "unmeasurable"}:
        status = "unmeasurable"
    by_index = {sample.get("index"): sample for sample in candidate}
    rows = []
    for ordinal, sample in enumerate(reference):
        other = by_index.get(sample.get("index"), {})
        rows.append({
            "index": sample.get("index", ordinal),
            "coordinate": sample.get("elapsedMs", sample.get("progress", ordinal)),
            "candidateCoordinate": other.get("elapsedMs", other.get("progress")),
            "reference": _numeric({"properties": sample.get("properties"), "box": sample.get("box")}),
            "candidate": _numeric({"properties": other.get("properties"), "box": other.get("box")}),
            "referenceBox": _box_state(sample),
            "candidateBox": _box_state(other),
            "referenceState": sample.get("properties", {}),
            "candidateState": other.get("properties", {}),
        })
    keys = sorted({key for row in rows for side in ("reference", "candidate") for key in row[side]})
    suggestion = (
        "Inspect the first recorded mismatch, reproduce the reference input, and adjust only the "
        "affected property or trigger. Re-record both versions after the change."
        if failures else
        "Retain these recordings. Capture additional required inputs and rendered evidence before "
        "making a broader fidelity claim."
    )
    if any(".box.visibility" in str(item) or ".box.zeroOpacity" in str(item) for item in failures):
        suggestion = (
            "Check inherited CSS visibility and zero opacity on the target and its ancestors. "
            "Replay the same scroll input and inspect the rendered frames around the change."
        )
    if status == "unmeasurable":
        suggestion = "Resolve the capture issue above and repeat the same input before drawing a conclusion."
    if not failures and report.get("reason") and status == "different":
        failures = [report["reason"]]
    if failures:
        suggestion = f"First recorded mismatch — {failures[0]}. {suggestion}"
    esc = lambda value: html.escape(str(value), quote=True)  # noqa: E731
    details = "".join(f"<li>{esc(failure)}</li>" for failure in failures[:12])
    timings = report.get("timings")
    timing_rows = []
    if isinstance(timings, dict):
        for side in ("reference", "candidate"):
            entries = timings.get(side)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                timing_rows.append("<tr>" + "".join(
                    f"<td>{esc(value)}</td>" for value in (
                        side, entry.get("property", ""), entry.get("durationMs", ""),
                        entry.get("delayMs", ""), entry.get("easing", ""),
                        ", ".join(map(str, entry.get("keyframeEasings") or [])),
                    )
                ) + "</tr>")
    timing_html = (
        '<section class="card"><h2>Observed animation timing</h2><div class="scroll">'
        '<table><thead><tr><th>Recording</th><th>Property</th><th>Duration (ms)</th>'
        '<th>Delay (ms)</th><th>Easing</th><th>Keyframe easings</th></tr></thead><tbody>'
        + "".join(timing_rows) + '</tbody></table></div>'
        '<small>These values describe observed animation objects. Driver sampling and '
        'timeline comparison remain separate evidence.</small></section>'
        if timing_rows else ""
    )
    matched = comparison.get("matchedPairs")
    total = comparison.get("totalPairs")
    coverage = (f"{esc(matched)} / {esc(total)} measured property and box pairs" if total
                else "No aligned pair score" if report.get("implementationUrl") else "Observation only")
    if reference:
        tracks = [*reference, *candidate]
        if all(_box_state(item) for item in tracks):
            coverage += " · Boxes include CSS visibility and zero opacity on the target or an ancestor."
        else:
            coverage += " · CSS visibility or ancestor opacity evidence is incomplete."
    kind = "Elapsed time (ms)" if reference and "elapsedMs" in reference[0] else "Scroll progress"
    settings = report.get("settings") or {}
    conditions = ""
    if settings:
        conditions = esc(f"{settings.get('width')} × {settings.get('height')} px · "
                         f"{settings.get('mode')} · {settings.get('start_px')} → {settings.get('end_px')} px · "
                         f"{settings.get('transport')} · {settings.get('driver')}")
    payload = json.dumps(
        _json_safe({"rows": rows, "keys": keys, "axis": kind, "hasCandidate": bool(candidate)}),
        ensure_ascii=True, allow_nan=False,
    ).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (_HTML.replace("__TITLE__", esc(report.get("selector", "Motion evidence")))
            .replace("__STATUS__", status.upper())
            .replace("__CONDITIONS__", conditions)
            .replace("__SOURCE__", esc(report.get("referenceUrl", "")))
            .replace("__TARGET__", esc(report.get("implementationUrl") or "No candidate recorded"))
            .replace("__COUNTS__", f"{len(reference)} reference samples · {len(candidate)} candidate samples")
            .replace("__COVERAGE__", coverage)
            .replace("__REASON__", esc(report.get("reason") or ""))
            .replace("__FAILURES__", details or "<li>No mismatches reported in the supplied result.</li>")
            .replace("__REPAIR__", esc(suggestion))
            .replace("__TIMINGS__", timing_html)
            .replace("__PAYLOAD__", payload))


_HTML = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion evidence · __TITLE__</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f2;color:#183334;font:16px/1.6 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1120px;margin:auto;padding:30px 24px}header{display:flex;justify-content:space-between;border-bottom:1px solid #b9ccc5;padding-bottom:14px;font-size:12px;letter-spacing:.1em}
h1{font-size:clamp(26px,4vw,44px);line-height:1.2;margin:28px 0 14px}h2{font-size:20px;margin:0 0 12px}p{margin:8px 0;color:#506967}
.card{background:white;border:1px solid #d8e3dc;border-radius:14px;padding:24px;margin:22px 0}
.badge{font-weight:700;color:#087e72}.grid{display:grid;grid-template-columns:1fr 1fr;gap:24px}
label{font-weight:600}input{width:100%;accent-color:#00796b;margin:18px 0}button,select{font:inherit;background:white;color:inherit;border:1px solid #adc5ba;border-radius:6px;padding:5px 12px;max-width:100%}button{cursor:pointer}button:hover{background:#e4eee6}
svg{display:block;width:100%;font:11px monospace}.legend{font-size:14px}.ref{color:#00796b}.candidate{color:#b34c24}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:9px;text-align:left;border-bottom:1px solid #dde5df}
.value{font-family:monospace;font-variant-numeric:tabular-nums}small,footer{font-size:13px;color:#506967}textarea{display:block;width:100%;min-height:110px;resize:vertical;font:14px/1.6 monospace;border:1px solid #adc5ba;padding:12px;border-radius:7px}
pre{white-space:pre-wrap;overflow-wrap:anywhere}.scroll{overflow:auto}code{font-family:monospace}li{margin:7px 0}.meta{font-size:14px}
@media(max-width:650px){main{padding:20px 14px}.grid{grid-template-columns:1fr}.card{padding:16px}}
</style>
<main><header><span>UI CLONE SKILLS / MOTION EVIDENCE</span><span class="badge">__STATUS__</span></header>
<h1>__TITLE__</h1><p>__CONDITIONS__</p>
<p class="meta">Reference — __SOURCE__<br>Candidate — __TARGET__</p>
<section class="card"><h2>Measured coverage</h2><p><strong>__COUNTS__</strong><br>__COVERAGE__</p><p>__REASON__</p>
<small>Pairs include individual properties and the bounding box. Several mismatches can share one cause.
Missing samples and incompatible contracts remain unresolved. Lines connect observed samples.</small></section>
__TIMINGS__
<section class="card" id="timeline"><h2>Explore the recording</h2>
<label for="property">Measured property</label> <select id="property"></select>
<p class="legend"><span class="ref">━ Reference</span> · <span class="candidate">┄ Candidate</span></p>
<svg id="chart" viewBox="0 0 640 240" role="img" aria-label="Measured motion property over the recording"></svg>
<label for="step">Sample <output id="clock" class="value"></output></label>
<input id="step" type="range" min="0" step="1" value="0">
<button id="first">Start</button> <button id="middle">Middle</button> <button id="last">End</button>
<p id="delta" class="value" aria-live="polite"></p>
<div class="scroll"><table><thead><tr><th>Measured property</th><th>Reference</th><th>Candidate</th><th>Delta</th></tr></thead><tbody id="values"></tbody></table></div>
<details><summary>Discrete and raw property values at this sample</summary><pre id="raw"></pre></details>
</section><div class="grid"><section class="card"><h2>First reported mismatches</h2><ul>__FAILURES__</ul></section>
<section class="card"><h2>Next repair</h2><textarea readonly aria-label="Repair suggestion">__REPAIR__</textarea>
<p><small>Select and copy the suggestion. Verify the cause against the recorded input before editing.</small></p></section></div>
<footer>Diagnostic evidence applies to the declared element, input, and samples. A matching track alone does not certify rendered pixels, native interaction coverage, all routes, or whole-site completion.
Animation pause and virtual clock drivers measure controlled replay. They do not measure real-time frame delivery.</footer>
<noscript><p>Enable JavaScript to explore samples. Coverage and comparison findings remain visible above.</p></noscript>
</main><script type="application/json" id="motion-data">__PAYLOAD__</script>
<script>
(() => {
const d=JSON.parse(document.getElementById('motion-data').textContent), el=id=>document.getElementById(id);
const slider=el('step'), select=el('property'), ns='http://www.w3.org/2000/svg';
const finite=v=>typeof v==='number'&&Number.isFinite(v), fmt=v=>finite(v)?Number(v.toFixed(4)).toString():'—';
for(const key of d.keys){const option=document.createElement('option');option.value=key;option.textContent=key;select.append(option)}
const preferred=['properties.transform.translateY','properties.transform.translateX','properties.opacity',...d.keys];
const active=preferred.find(k=>d.rows.some(r=>finite(r.reference[k])&&r.reference[k]!==d.rows[0].reference[k]));
if(active)select.value=active;
slider.max=Math.max(0,d.rows.length-1);slider.value=Math.floor((d.rows.length-1)/2);
function node(tag,attrs,text){const n=document.createElementNS(ns,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;el('chart').append(n)}
function update(){
const i=Number(slider.value),row=d.rows[i],key=select.value;el('chart').replaceChildren();el('values').replaceChildren();
if(!row){el('delta').textContent='No measurable samples recorded.';slider.disabled=true;return}
el('clock').textContent=row.index+' · '+d.axis+' '+fmt(row.coordinate);
const aligned=row.coordinate===row.candidateCoordinate;
const vals=d.rows.flatMap(r=>[r.reference[key],r.candidate[key]]).filter(finite);
if(vals.length){let min=Math.min(...vals),max=Math.max(...vals);if(max===min){min-=.5;max+=.5}
const coordinates=d.rows.flatMap(r=>[r.coordinate,r.candidateCoordinate]).filter(finite),lo=Math.min(...coordinates),hi=Math.max(...coordinates);
const x=(r,j)=>hi>lo&&finite(r.coordinate)?56+(r.coordinate-lo)/(hi-lo)*550:56+j/Math.max(1,d.rows.length-1)*550;
const y=v=>194-(v-min)/(max-min)*170;
for(let j=0;j<5;j++){const v=min+(max-min)*j/4;node('path',{d:'M56 '+y(v)+'H606',stroke:'#dde5df'});node('text',{x:48,y:y(v)+4,'text-anchor':'end',fill:'#506967'},fmt(v))}
for(const [side,color,dash]of [['reference','#00796b','none'],['candidate','#b34c24','6 5']]){
let points=[];function flush(){if(points.length)node('polyline',{points:points.join(' '),fill:'none',stroke:color,'stroke-width':2.5,'stroke-dasharray':dash});points=[]}
d.rows.forEach((r,j)=>{if(finite(r[side][key]))points.push(x(side==='candidate'?{coordinate:r.candidateCoordinate}:r,j)+','+y(r[side][key]));else flush()});flush();
if(finite(row[side][key]))node('circle',{cx:x(side==='candidate'?{coordinate:row.candidateCoordinate}:row,i),cy:y(row[side][key]),r:side==='reference'?6:3.5,fill:color,stroke:'white'});
}
node('path',{d:'M'+x(row,i)+' 18V201',stroke:'#78958d','stroke-dasharray':'2 4'});
for(const j of [0,d.rows.length-1])node('text',{x:x(d.rows[j],j),y:222,'text-anchor':'middle',fill:'#506967'},fmt(d.rows[j].coordinate));
}
const a=row.reference[key],b=row.candidate[key];el('delta').textContent=key+' · reference '+fmt(a)+' · candidate '+fmt(b)+' · delta '+fmt(aligned&&finite(a)&&finite(b)?b-a:null);
for(const k of d.keys){const tr=document.createElement('tr'),a=row.reference[k],b=row.candidate[k];for(const v of [k,fmt(a),fmt(b),fmt(aligned&&finite(a)&&finite(b)?b-a:null)]){const td=document.createElement('td');td.textContent=v;tr.append(td)}el('values').append(tr)}
for(const [field,label] of [['visibility','CSS visibility'],['zeroOpacity','Zero opacity on target or ancestor']]){
const a=row.referenceBox[field],b=row.candidateBox[field];
if(!a&&!b)continue;
const tr=document.createElement('tr');
for(const value of [label,a||'—',b||'—',aligned&&a&&b?(a===b?'same':'different'):'—']){
const td=document.createElement('td');td.textContent=value;tr.append(td)}
el('values').append(tr)}
if(d.hasCandidate&&!aligned)el('delta').textContent+=' · Sample coordinates differ. Delta unavailable.';
el('raw').textContent=JSON.stringify({reference:row.referenceState,candidate:row.candidateState},null,2);
}
for(const [id,index]of [['first',0],['middle',Math.floor((d.rows.length-1)/2)],['last',d.rows.length-1]])el(id).onclick=()=>{slider.value=Math.max(0,index);update()};
slider.oninput=update;select.onchange=update;update();
})();
</script></html>"""
