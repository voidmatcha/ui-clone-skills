"""Offline presentation of input timing and separately aligned pixel evidence."""

from __future__ import annotations

import html
import json
import math
import re
from pathlib import PurePosixPath
from typing import Any, TypeGuard


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> TypeGuard[int | float]:
    return type(value) in (int, float) and math.isfinite(value)


def _display(value: Any, suffix: str = "") -> str:
    return str(round(value, 3)) + suffix if _number(value) else "Unknown"


def _safe_json(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): _safe_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe_json(v) for v in value]
    return value


def _file(value: Any) -> str | None:
    if not isinstance(value, str) or not value or any(c in value for c in ":\\%?#\x00"):
        return None
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".png":
        return None
    return value


def _measurement(value: Any) -> dict[str, Any] | None:
    obj = _dict(value)
    pairs = _dict(obj.get("pairs"))
    for name in ("ab", "ac", "bc"):
        pair = _dict(pairs.get(name))
        ae, ssim = pair.get("ae"), pair.get("ssim")
        if type(ae) is not int or ae < 0 or not _number(ssim) or not -1 <= ssim <= 1:
            return None
        if (ae == 0) != (ssim == 1):
            return None
    return {"pairs": pairs, "exact": all(pairs[k]["ae"] == 0 for k in ("ab", "ac", "bc"))}


def _rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    rows = []
    for item in value:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row["files"] = {k: _file(_dict(row.get("files")).get(k)) for k in "abc"}
        row["comparison"] = _measurement(row.get("comparison"))
        crop = _dict(_dict(item.get("comparison")).get("crop"))
        row["cropComparison"] = _measurement(crop)
        rows.append(row)
    return rows


def render_timing_report(report: dict[str, Any]) -> str:
    """Render saved evidence without deriving or upgrading a completion verdict."""
    esc = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    options = _dict(report.get("options"))
    status = report.get("status")
    if not isinstance(status, str) or status not in {
        "different",
        "observed",
        "unmeasurable",
        "incomplete",
    }:
        status = "unmeasurable"
    checks = _dict(report.get("pixelChecks"))
    rows = {k: _rows(checks.get(k)) for k in ("native", "pose")}
    payload = json.dumps(_safe_json(rows), ensure_ascii=False, allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    timing = _dict(report.get("timing"))
    onset_rows = []
    for leg in ("entry", "reverse", "reentry"):
        row = _dict(timing.get(leg))
        onset = _dict(row.get("onsetMs"))
        values = [leg, row.get("status", "Unknown"), row.get("property") or "—"]
        values += [_display(onset.get(k), " ms") for k in "abc"]
        values += [
            _display(row.get("deltaMs"), " ms"),
            _display(row.get("referenceSpreadMs"), " ms"),
            _display(row.get("peakTopDeltaPx"), " px"),
            _display(row.get("peakOpacityDelta")),
        ]
        onset_rows.append("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in values) + "</tr>")
    sections = []
    for key, title, description in (
        (
            "native",
            "Native playback",
            "Screenshots use live playback. Each image retains its actual capture window after the input.",
        ),
        (
            "pose",
            "Aligned pose diagnostic",
            "Frames use equal elapsed time from each independently estimated onset. Read the native onset differences alongside these comparisons.",
        ),
    ):
        valid = [row for row in rows[key] if row["comparison"] is not None]
        exact = sum(row["comparison"]["exact"] for row in valid)
        missing = len(rows[key]) - len(valid)
        active = [row for row in valid if row.get("phase") == "active"]
        active_exact = sum(row["comparison"]["exact"] for row in active)
        settled = [r for r in valid if r.get("phase") == "settled"]
        rest = (
            f" · {sum(r['comparison']['exact'] for r in settled)} / {len(settled)} exact settled frames"
            if key == "native"
            else ""
        )
        body = []
        for index, row in enumerate(rows[key]):
            comp = row["comparison"]
            cells = []
            for pair in ("ab", "ac", "bc"):
                val = comp["pairs"][pair] if comp else None
                cells.append("Unknown" if val is None else f"{val['ssim']} / {val['ae']} px")
            phase = row.get("phase") if row.get("phase") in {"active", "settled"} else "Unknown"
            body.append(
                f'<tr><td><button data-case="{key}" data-row="{index}">{esc(_display(row.get("ms"), " ms"))}</button></td>'
                + f"<td>{phase}</td>"
                + "".join(f"<td>{esc(c)}</td>" for c in cells)
                + "</tr>"
            )
        sections.append(
            f'<section id="{key}"><small>{esc(title.upper())}</small><h2>{esc(title)}</h2><p>{esc(description)}</p>'
            + f'<p class="count"><strong>{exact} / {len(valid)} exact evaluated frames</strong> · {missing} unresolved frames · '
            + f'{active_exact} / {len(active)} exact active frames{rest}</p><p data-note="{key}" class="note"></p>'
            + f'<div class="photos" data-photos="{key}"></div><div class="scroll"><table><thead><tr><th>Requested point</th>'
            + "<th>Phase</th><th>A ↔ B SSIM / AE</th><th>A ↔ candidate SSIM / AE</th><th>B ↔ candidate SSIM / AE</th>"
            + "</tr></thead><tbody>"
            + "".join(body)
            + "</tbody></table></div></section>"
        )
    advice = report.get("advice")
    advice_html = (
        "".join(f"<li>{esc(v)}</li>" for v in advice if isinstance(v, str))
        if isinstance(advice, list)
        else ""
    )
    fragments = {
        "STATUS": esc(status.upper()),
        "REASON": esc(
            report.get("reason") or "Review input timing and the recorded intermediate frames."
        ),
        "SCOPE": esc(
            f"Target {options.get('selector', 'Unknown')} · {_display(options.get('width'))} × {_display(options.get('height'))} · scroll {_display(options.get('startPx'))} → {_display(options.get('endPx'))} px · {_display(options.get('durationMs'), ' ms')}"
        ),
        "ONSETS": "".join(onset_rows),
        "SECTIONS": "".join(sections),
        "ADVICE": advice_html,
        "PAYLOAD": payload,
    }
    return re.sub(
        r"__(STATUS|REASON|SCOPE|ONSETS|SECTIONS|ADVICE|PAYLOAD)__",
        lambda match: fragments[match[1]],
        _DOCUMENT,
    )


_DOCUMENT = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion timing audit</title><style>
:root{color-scheme:light;--ink:#1c3027;--paper:#f6f5ef;--line:#c9ccbf;--green:#04765c}*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,sans-serif}main{max-width:1320px;margin:auto;padding:5vw}
a{color:inherit;text-underline-offset:4px}small{font:600 12px ui-monospace,monospace;letter-spacing:.08em}h1{font-size:clamp(38px,6vw,76px);line-height:1.05;letter-spacing:-.05em;max-width:850px;margin:20px 0 28px}h2{font-size:30px;letter-spacing:-.04em;margin:10px 0}p{max-width:940px}section{border-top:1px solid var(--line);margin-top:45px;padding-top:28px}.status{display:inline-block;border:1px solid var(--ink);border-radius:30px;padding:5px 14px;font:600 12px ui-monospace,monospace}.scope,.note{color:#526056;overflow-wrap:anywhere}.count strong{color:var(--green)}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;white-space:nowrap}th,td{border-bottom:1px solid var(--line);padding:12px 8px;text-align:left;vertical-align:top}th{background:#e9ecdf}button{cursor:pointer;border:1px solid var(--line);background:transparent;color:inherit;font:inherit;padding:5px 10px;border-radius:20px}button:hover,button[aria-pressed=true]{background:var(--ink);color:white}.photos{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:24px 0}figure{margin:0;min-width:0}figure img{width:100%;display:block;border:1px solid var(--line)}figcaption{font:12px/1.65 ui-monospace,monospace;overflow-wrap:anywhere;white-space:pre-line}figure h3{font-size:15px}.empty{border:1px dashed var(--line);padding:35px 12px;color:#526056}footer{border-top:1px solid var(--line);margin-top:50px;padding-top:20px}@media(max-width:640px){.photos{grid-template-columns:1fr}main{padding:7vw}h2{font-size:26px}}
</style></head><body><main>
<small>LOCAL EVIDENCE · MOTION TIMING AUDIT</small><h1>When does the movement begin?</h1>
<span class="status">__STATUS__</span><p>__REASON__</p><p class="scope">__SCOPE__</p>
<p>This diagnostic does not establish whole-site completion. An exact result requires zero changed RGB pixels in both reference captures and the candidate. Missing comparisons remain unresolved. Aligned pose results cannot certify native playback timing.</p>
<section><small>INPUT RESPONSE</small><h2>Entry, reversal and return</h2><p>Onset is measured from each input. Candidate delta compares its onset with the reference. Reference spread describes repeat variation. Missing observations remain unknown.</p><div class="scroll"><table><thead><tr><th>Leg</th><th>Observation</th><th>Property</th><th>Reference A</th><th>Reference B</th><th>Candidate</th><th>Candidate delta</th><th>Reference spread</th><th>Peak top error</th><th>Peak opacity error</th></tr></thead><tbody>__ONSETS__</tbody></table></div></section>
__SECTIONS__
<section><h2>Next checks</h2><ul>__ADVICE__</ul><p>Keep onset, duration, displacement, transform rounding and intermediate pixels visible when investigating a mismatch.</p></section>
<footer><a href="motion.json">Raw motion.json</a> · Open an image to inspect its full resolution. Displayed SSIM values retain their recorded precision.</footer>
</main><script type="application/json" id="timing-data">__PAYLOAD__</script><script>
(() => {
 const data=JSON.parse(document.querySelector('#timing-data').textContent);
 const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n};
 const display=(v,unit='')=>typeof v==='number'&&Number.isFinite(v)?String(v)+unit:'Unknown';
 function show(key,index){
  const row=data[key][index],container=document.querySelector('[data-photos="'+key+'"]');
  container.replaceChildren();
  document.querySelectorAll('[data-case="'+key+'"]').forEach(button=>button.setAttribute('aria-pressed',String(Number(button.dataset.row)===index)));
  document.querySelector('[data-note="'+key+'"]').textContent=row.reason||'Full viewport metrics are shown below. The target crop uses the union of the three observed bounds at this point.';
  for(const [side,label] of [['a','Reference A'],['b','Reference B'],['c','Candidate']]){
   const figure=el('figure'),source=row.files[side],obs=(row.observations||{})[side]||{};
   figure.append(el('h3',label));
   if(source){const a=el('a'),img=el('img');a.href=source;img.src=source;img.alt=label+' at requested '+display(row.ms,' ms');img.loading='lazy';a.append(img);figure.append(a)}
   else figure.append(Object.assign(el('div','Image unavailable'),{className:'empty'}));
   const lines=['Capture window '+display(obs.ms,' ms')+' – '+display(obs.endMs,' ms'),'Top '+display(obs.top,' px')+' · opacity '+display(obs.opacity),String(obs.translation||obs.transform||'Transform unknown')];
   const pair=side==='b'?'ab':side==='c'?'ac':null;
   if(pair&&row.comparison){const p=row.comparison.pairs[pair];lines.push('Full frame SSIM '+p.ssim+' · AE '+p.ae+' px')}
   if(pair&&row.cropComparison){const p=row.cropComparison.pairs[pair];lines.push('Target crop SSIM '+p.ssim+' · AE '+p.ae+' px')}
   figure.append(el('figcaption',lines.join('\n')));container.append(figure);
  }
 }
 document.querySelectorAll('[data-case]').forEach(button=>button.addEventListener('click',()=>show(button.dataset.case,Number(button.dataset.row))));
 for(const key of ['native','pose'])if(data[key].length)show(key,0);
})();
</script></body></html>"""
