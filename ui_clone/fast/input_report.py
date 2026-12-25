"""Offline presentation of input-clock frames and native wheel observations."""

from __future__ import annotations

import html
import json
import re
from typing import Any

from ui_clone.fast.timing_report import _dict, _display, _file, _measurement, _safe_json


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _count(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def render_input_report(report: dict[str, Any]) -> str:
    """Render observations without upgrading their verdict or certifying a clone."""
    esc = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    clock = _dict(report.get("clock"))
    options = _dict(report.get("options"))
    timing = _dict(clock.get("timing"))
    wheel = _dict(report.get("wheel"))
    status = report.get("status")
    if status not in ("observed", "different", "unmeasurable", "incomplete"):
        status = "unmeasurable"
    rows = []
    for item in _list(clock.get("rows")):
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row["files"] = {k: _file(_dict(row.get("files")).get(k)) for k in "abc"}
        row["comparison"] = _measurement(row.get("comparison"))
        rows.append(row)
    measured = [r for r in rows if r["comparison"] is not None]
    requested = max(len(rows), _count(clock.get("requested")) or 0)
    exact = sum(r["comparison"]["exact"] for r in measured)
    repeat = sum(r["comparison"]["pairs"]["ab"]["ae"] == 0 for r in measured)
    active = [r for r in measured if r.get("phase") == "active"]
    motion = _dict(timing.get("motionObserved"))
    active_supported = all(motion.get(k) is True for k in "abc")
    active_exact = sum(r["comparison"]["exact"] for r in active) if active_supported else 0
    active_measured = len(active) if active_supported else 0
    active_requested = max(
        sum(r.get("phase") == "active" for r in rows),
        _count(_dict(clock.get("active")).get("requested")) or 0,
    )
    mismatch = next(
        (
            i
            for i, r in enumerate(rows)
            if r["comparison"] is not None and not r["comparison"]["exact"]
        ),
        None,
    )
    unresolved = next((i for i, r in enumerate(rows) if r["comparison"] is None), 0)
    initial = mismatch if mismatch is not None else unresolved
    issues = [s for s in _list(clock.get("issues")) if isinstance(s, str)]
    issues += [s for s in _list(wheel.get("issues")) if isinstance(s, str)]
    advice = [s for s in _list(report.get("advice")) if isinstance(s, str)]
    timing_rows = []
    for side, label in (("a", "Reference A"), ("b", "Reference B"), ("c", "Candidate")):
        bracket = _dict(timing.get("bracketMs")).get(side)
        interval = (
            " – ".join(_display(v, " ms") for v in bracket)
            if isinstance(bracket, list) and len(bracket) == 2
            else "Unknown"
        )
        values = [
            label,
            _display(_dict(timing.get("onsetMs")).get(side), " ms"),
            interval,
            str(motion.get(side)) if type(motion.get(side)) is bool else "Unknown",
        ]
        timing_rows.append("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in values) + "</tr>")
    event_sections = []
    for side, label in (("a", "Reference A"), ("b", "Reference B"), ("c", "Candidate")):
        entries = _list(_dict(report.get("events")).get(side))
        body = []
        for i, e in enumerate(entries):
            if not isinstance(e, dict):
                continue
            details = {k: v for k, v in e.items() if k not in ("type", "ms")}
            text = json.dumps(_safe_json(details), ensure_ascii=False, allow_nan=False)
            body.append(
                f"<tr><td>{i + 1}</td><td>{esc(_display(e.get('ms'), ' ms'))}</td><td>{esc(e.get('type', 'Unknown'))}</td><td>{esc(text)}</td></tr>"
            )
        event_sections.append(
            f'<details><summary>{label} · {len(body)} events</summary><div class="scroll"><table><thead><tr><th>Order</th><th>Input time</th><th>Event</th><th>Details</th></tr></thead><tbody>{"".join(body)}</tbody></table></div></details>'
        )
    wheel_details = json.dumps(
        _safe_json(wheel.get("coverage")), ensure_ascii=False, allow_nan=False
    )
    wheel_onsets = json.dumps(_safe_json(wheel.get("onsetMs")), ensure_ascii=False, allow_nan=False)
    payload = json.dumps(
        _safe_json({"rows": rows, "initial": initial}), ensure_ascii=False, allow_nan=False
    )
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    css = "CSS control unspecified"
    if options.get("controlCss") is True:
        css = "CSS control requested"
        counts = _dict(clock.get("controlledAnimations"))
        if all(_count(counts.get(k)) is not None for k in "abc"):
            css += " · verified counts A/B/C " + "/".join(str(counts[k]) for k in "abc")
    elif options.get("controlCss") is False:
        css = "CSS control off"
    fragments = {
        "STATUS": esc(status.upper()),
        "REASON": esc(
            report.get("reason")
            or "Review input timing, frame differences and unresolved observations."
        ),
        "SCOPE": esc(
            f"{options.get('selector', 'Unknown')} · {_display(options.get('width'))} × {_display(options.get('height'))} · scroll {_display(options.get('startPx'))} → {_display(options.get('endPx'))} px · step {_display(options.get('stepMs', 16), ' ms')}"
            f" · setup dwell {_display(options.get('setupMs'), ' ms')} · {css}"
        ),
        "COUNTS": esc(
            f"{exact} / {requested} exact frames · {len(measured)} measured · {requested - len(measured)} unresolved"
        ),
        "REPEAT": esc(f"{repeat} / {requested} exact reference repeats"),
        "ACTIVE": esc(
            f"{active_exact} / {active_requested} exact active frames · {active_measured} measured"
        ),
        "FIRST": esc(
            "First measured mismatch at " + _display(rows[mismatch].get("ms"), " ms")
            if mismatch is not None
            else "No measured mismatch. Review missing coverage before drawing a conclusion."
        ),
        "TIMING": "".join(timing_rows),
        "DELTA": esc(_display(timing.get("deltaMs"), " ms")),
        "SPREAD": esc(_display(timing.get("referenceSpreadMs"), " ms")),
        "WHEEL": esc(wheel.get("status", "unmeasurable")),
        "WHEEL_ONSET": esc(wheel_onsets),
        "WHEEL_SCROLL": esc(_display(wheel.get("peakScrollDeltaPx"), " px")),
        "WHEEL_TOP": esc(_display(wheel.get("peakTopDeltaPx"), " px")),
        "COVERAGE": esc(wheel_details),
        "DELIVERY": esc(json.dumps(_safe_json({
            "delivery": wheel.get("delivery"),
            "wheelBoundaryPx": options.get("wheelBoundaryPx"),
            "referenceJitter": wheel.get("referenceJitter"),
            "trajectoryDifferences": wheel.get("trajectoryDifferences"),
            "legs": [
                {"name": leg.get("name"), "checkpointMs": leg.get("checkpointMs"), "receipts": leg.get("receipts")}
                for leg in _list(wheel.get("legs")) if isinstance(leg, dict)
            ],
        }), indent=2, allow_nan=False)),
        "EVENTS": "".join(event_sections),
        "ISSUES": "".join(f"<li>{esc(s)}</li>" for s in issues + advice)
        or "<li>No additional observations recorded.</li>",
        "PAYLOAD": payload,
    }
    return re.sub(r"__([A-Z_]+)__", lambda m: fragments.get(m[1], m[0]), _DOCUMENT)


_DOCUMENT = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Input-time motion audit</title><style>
*{box-sizing:border-box}body{margin:0;background:#f5f5ef;color:#19372c;font:16px/1.55 system-ui,sans-serif}main{max-width:1440px;margin:auto;padding:4vw}h1{font-size:clamp(36px,6vw,76px);line-height:1.08;letter-spacing:-.05em;margin:15px 0 25px}h2{font-size:28px;letter-spacing:-.035em}.scope,.note,figcaption{color:#485f53;overflow-wrap:anywhere}.status{border:1px solid;padding:5px 13px;border-radius:30px;font:600 12px ui-monospace,monospace}section,footer{border-top:1px solid #b5c0b7;margin-top:35px;padding-top:20px}.summary{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:25px 0}.summary p{border-top:1px solid #b5c0b7;padding-top:10px}.photos{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px}figure{margin:0}img{width:100%;height:auto;border:1px solid #c5cdc5}figure h3{font-size:16px;margin-bottom:8px}figcaption{white-space:pre-line;font:12px/1.6 ui-monospace,monospace}.scroll{overflow:auto}table{border-collapse:collapse;min-width:100%;font-size:13px;text-align:left}td,th{border-bottom:1px solid #c3ccc3;padding:9px;white-space:nowrap}th{background:#e7ece4}input[type=range]{width:100%;accent-color:#28684c}button{font:inherit;border:1px solid #8aa595;border-radius:25px;padding:6px 15px;background:none;color:inherit;cursor:pointer}button:disabled{opacity:.4}.controls{display:flex;gap:12px;align-items:center;margin:15px 0}.empty{border:1px dashed #8ca492;padding:30px 12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}details{margin:15px 0}summary{cursor:pointer}a{color:inherit;text-underline-offset:4px}#frame-note{min-height:24px}.warning{color:#9b401a}@media(max-width:700px){.summary{grid-template-columns:1fr}.photos{grid-template-columns:1fr}main{padding:6vw}}
</style></head><body><main><small>LOCAL EVIDENCE · FIXED INPUT TIME</small><h1>Compare every recorded frame.</h1><span class="status">__STATUS__</span><p>__REASON__</p><p class="scope">__SCOPE__</p><p>This report is diagnostic only. It cannot certify whole-site completion. Exact frames require zero changed RGB pixels across reference A, reference B and the candidate. Missing evidence remains unresolved. Controlled clocks and native wheel playback have separate coverage.</p>
<div class="summary"><p><strong>__COUNTS__</strong></p><p><strong>__REPEAT__</strong></p><p><strong>__ACTIVE__</strong></p></div>
<section><h2>Fixed input-time frames</h2><p id="first" class="warning">__FIRST__</p><label for="frame-slider">Recorded frame</label><input id="frame-slider" type="range" min="0" max="0" step="1" value="0"><div class="controls"><button id="previous">Previous</button><output id="frame-time" for="frame-slider"></output><button id="next">Next</button><button id="first-mismatch">First mismatch</button></div><p id="frame-note" aria-live="polite"></p><div id="photos" class="photos"></div><div class="scroll"><table><thead><tr><th>Pair</th><th>Changed RGB pixels</th><th>Unrounded SSIM</th></tr></thead><tbody id="pairs"></tbody></table></div></section>
<section><h2>Response onset</h2><p>First observed change is bounded by the preceding sample and the first changed sample. Candidate delta is __DELTA__. Reference repeat spread is __SPREAD__.</p><div class="scroll"><table><thead><tr><th>Visit</th><th>First observed change</th><th>Observation bracket</th><th>Motion observed</th></tr></thead><tbody>__TIMING__</tbody></table></div></section>
<section><h2>Native wheel playback</h2><p>Status <strong>__WHEEL__</strong></p><p>Peak scroll difference __WHEEL_SCROLL__ · peak target top difference __WHEEL_TOP__</p><p>Recorded onset values</p><pre>__WHEEL_ONSET__</pre><p>Coverage</p><pre>__COVERAGE__</pre><details><summary>Delivery, reference variation and response by direction</summary><p>Input times use the first trusted wheel event as zero. Each delay to the next scroll event and first subject change is relative to its own delivered input. These values do not shift the comparison grid. Reference drift leaves the attribution unresolved. Each checkpoint is sampled one response duration after the last reference input in that direction. Opacity lag intervals are relative to the declared scroll crossing. Missing intervals and identical endpoints cannot certify the transition.</p><pre>__DELIVERY__</pre></details></section>
<section><h2>Input and callback order</h2><p>Events retain their recorded order and elapsed time from the input. Equal timestamps can contain multiple callbacks.</p>__EVENTS__</section><section><h2>Unresolved observations and next checks</h2><ul>__ISSUES__</ul></section><footer><a href="motion.json">Raw motion.json</a> · Select a screenshot to open its original PNG.</footer></main>
<script type="application/json" id="input-data">__PAYLOAD__</script><script>
(()=>{
const data=JSON.parse(document.getElementById('input-data').textContent),rows=data.rows,$=id=>document.getElementById(id),slider=$('frame-slider');
const el=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n};
const number=(v,suffix='')=>typeof v==='number'&&Number.isFinite(v)?String(v)+suffix:'Unknown';
const first=rows.findIndex(r=>r.comparison&&!r.comparison.exact);
function show(index){
 if(!rows.length){$('frame-note').textContent='No frame observations available.';slider.disabled=true;$('previous').disabled=$('next').disabled=$('first-mismatch').disabled=true;return}
 index=Math.max(0,Math.min(rows.length-1,index));slider.value=String(index);const row=rows[index];
 $('previous').disabled=index===0;$('next').disabled=index===rows.length-1;$('first-mismatch').disabled=first<0;
 $('frame-time').textContent=(index+1)+' / '+rows.length+' · '+number(row.ms,' ms')+' · '+(row.phase||'Unknown');
 $('frame-note').textContent=row.reason||(!row.comparison?'Comparison unavailable.':row.comparison.exact?'All three recorded frames have identical RGB pixels.':row.comparison.pairs.ab.ae?'Reference repeats differ. Inspect candidate differences alongside repeat variation.':'Reference repeats agree and candidate pixels differ.');
 $('photos').replaceChildren();
 for(const [side,label]of [['a','Reference A'],['b','Reference B'],['c','Candidate']]){
  const f=el('figure'),obs=(row.observations||{})[side]||{},file=row.files[side];f.append(el('h3',label));
  if(file){const a=el('a'),img=el('img');a.href=file;img.src=file;img.alt=label+' at '+number(row.ms,' ms');a.append(img);f.append(a)}else f.append(Object.assign(el('div','Image unavailable'),{className:'empty'}));
  f.append(el('figcaption','Input time '+number(obs.ms,' ms')+' – '+number(obs.endMs,' ms')+'\nTop '+number(obs.top,' px')+' · opacity '+number(obs.opacity)+'\n'+String(obs.translation||obs.transform||'Transform unknown')));$('photos').append(f);
 }
 $('pairs').replaceChildren();for(const [pair,label]of [['ab','A ↔ B'],['ac','A ↔ candidate'],['bc','B ↔ candidate']]){const tr=el('tr'),p=row.comparison?.pairs[pair];for(const v of [label,p?number(p.ae):'Unknown',p?number(p.ssim):'Unknown'])tr.append(el('td',v));$('pairs').append(tr)}
}
slider.max=String(Math.max(0,rows.length-1));slider.addEventListener('input',()=>show(Number(slider.value)));$('previous').onclick=()=>show(Number(slider.value)-1);$('next').onclick=()=>show(Number(slider.value)+1);$('first-mismatch').onclick=()=>show(first);show(data.initial);
})();
</script></body></html>"""
