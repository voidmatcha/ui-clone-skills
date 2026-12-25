"""Standalone diagnostic presentation of sampled video displacement."""

from __future__ import annotations

import html
import json
import math
import re
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _fmt(value: Any) -> str:
    number = _number(value)
    return f"{number:.3f}".rstrip("0").rstrip(".") if number is not None else "—"


def _axis_values(
    report: dict[str, Any], time_bounds: tuple[float, float] | None = None, suffix: str = ""
) -> dict[str, str]:
    """Prepare one axis with optional shared timestamp bounds."""
    esc = lambda value: html.escape(str(value), quote=True)  # noqa: E731
    raw = report.get("samples")
    samples: list[dict[str, Any]] = []
    for sample in raw if isinstance(raw, list) else []:
        if not isinstance(sample, dict):
            continue
        samples.append(
            {
                **{key: _number(sample.get(key)) for key in ("ms", "px", "expectedPx", "deltaPx")},
                "reason": str(sample.get("reason") or ""),
                "gapBefore": bool(sample.get("gapBefore")),
                "expectedGapBefore": bool(sample.get("expectedGapBefore")),
            }
        )
    axis = str(report.get("axis")) if report.get("axis") in {"x", "y"} else "unknown"
    status = (
        str(report.get("status"))
        if report.get("status") in {"observed", "unresolved"}
        else "unresolved"
    )
    measured = sum(s["ms"] is not None and s["px"] is not None for s in samples)
    comparison = report.get("comparison")
    comparison = comparison if isinstance(comparison, dict) else {}
    worst = _number(comparison.get("maxAbsPx"))
    when = _number(comparison.get("worstMs"))
    summary = (
        f"Worst measured delta {_fmt(worst)} px at {_fmt(when)} ms"
        if worst is not None and when is not None
        else "Worst measured delta unavailable"
    )
    curve = report.get("curve")
    curve_html = (
        f"<p>Closest of five CSS curves · {esc(curve.get('name', ''))} · RMSE {_fmt(curve.get('rmsePx'))} px. This fit depends on the clip boundaries.</p>"
        if isinstance(curve, dict)
        else ""
    )
    issues = report.get("issues")
    issues_html = (
        "".join(f"<li>{esc(issue)}</li>" for issue in issues) if isinstance(issues, list) else ""
    )
    times = [s["ms"] for s in samples if s["ms"] is not None]
    values = [s[key] for s in samples for key in ("px", "expectedPx") if s[key] is not None]
    t0, t1 = (min(times), max(times)) if times else (0, 1)
    if time_bounds is not None:
        t0, t1 = time_bounds
    y0, y1 = (min(values), max(values)) if values else (0, 1)

    def point(sample: dict[str, Any], key: str) -> tuple[float, float] | None:
        if sample["ms"] is None or sample[key] is None:
            return None
        return (
            50 + 550 * (sample["ms"] - t0) / (t1 - t0 or 1),
            190 - 160 * (sample[key] - y0) / (y1 - y0 or 1),
        )

    tracks = []
    for key, color, dash in (
        ("px", "#00796b", ""),
        ("expectedPx", "#b34c24", ' stroke-dasharray="6 4"'),
    ):
        commands = []
        connected = False
        dots = []
        for sample in samples:
            xy = point(sample, key)
            if xy is None:
                connected = False
                continue
            if sample["gapBefore"] or (key == "expectedPx" and sample["expectedGapBefore"]):
                connected = False
            x, y = xy
            commands.append(f"{'L' if connected else 'M'}{x:.3f},{y:.3f}")
            dots.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="3" fill="{color}"/>')
            connected = True
        tracks.append(
            f'<path data-series="{key}" d="{" ".join(commands)}" fill="none" '
            f'stroke="{color}" stroke-width="2"{dash}/>' + "".join(dots)
        )
    rows = "".join(
        "<tr>"
        + "".join(
            f"<td>{esc(value)}</td>"
            for value in (
                index + 1,
                _fmt(s["ms"]),
                _fmt(s["px"]),
                _fmt(s["expectedPx"]),
                _fmt(s["deltaPx"]),
                s["reason"],
            )
        )
        + "</tr>"
        for index, s in enumerate(samples)
    )
    payload = (
        json.dumps(samples, ensure_ascii=True, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    replacements: dict[str, str] = {
        "STATUS": status.upper(),
        "AXIS": axis,
        "SUMMARY": summary,
        "COUNTS": f"{len(samples)} sampled frames · {measured} measured · {len(samples) - measured} missing",
        "SCOPE": esc(report.get("scope") or "One-axis displacement in the supplied video samples."),
        "CURVE": curve_html,
        "SPRING": _spring_html(report.get("spring")),
        "SUFFIX": suffix,
        "ISSUES": issues_html or "<li>No issues supplied.</li>",
        "TRACKS": "".join(tracks),
        "ROWS": rows,
        "PAYLOAD": payload,
        "START": _fmt(t0),
        "END": _fmt(t1),
        "LOW": _fmt(y0),
        "HIGH": _fmt(y1),
        "MAX": str(max(0, len(samples) - 1)),
        "DISABLED": "" if samples else "disabled",
    }
    replacements["PLOT"] = _sub(_PLOT, replacements)
    return replacements


_HTML = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Video displacement evidence · UI Clone Skills</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f2;color:#183334;font:16px/1.6 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1000px;margin:auto;padding:30px 24px}header{display:flex;justify-content:space-between;border-bottom:1px solid #b9ccc5;font-size:12px;gap:16px}
h1{font-size:clamp(26px,4vw,44px);line-height:1.2}h2{font-size:20px}.card{background:white;border:1px solid #d8e3dc;border-radius:14px;padding:24px;margin:22px 0}
p,footer{color:#506967}svg,input{width:100%;display:block}input{accent-color:#00796b;margin:18px 0}.observed{color:#00796b}.expected{color:#b34c24}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:9px;text-align:left;border-bottom:1px solid #dde5df}output{font-variant-numeric:tabular-nums}
@media(max-width:650px){main{padding:20px 14px}.card{padding:16px}}
</style><main><header><span>UI CLONE SKILLS / VIDEO EVIDENCE</span><strong>__STATUS__</strong></header>
<h1>Video displacement · __AXIS__ axis</h1>
<section class="card"><h2>Recorded coverage</h2><p>__COUNTS__</p><p>__SUMMARY__</p>__CURVE____SPRING__<p>__SCOPE__</p>
<ul>__ISSUES__</ul></section>
<section class="card"><h2>Explore sampled displacement</h2>
<p><span class="observed">━ Observed</span> · <span class="expected">┄ Unshifted track</span></p>
__PLOT__
<p>Lines connect recorded samples. Gaps remain unmeasured.</p>
<label for="sample">Sample scrubber</label><input id="sample" type="range" min="0" max="__MAX__" step="1" value="0" __DISABLED__>
<output id="reading" for="sample" aria-live="polite">No samples selected.</output>
<div class="scroll"><table><caption>Per-frame displacement</caption><thead><tr><th scope="col">Frame</th><th scope="col">Time (ms)</th><th scope="col">Observed (px)</th><th scope="col">Unshifted (px)</th><th scope="col">Delta (px)</th><th scope="col">Reason</th></tr></thead><tbody>__ROWS__</tbody></table></div></section>
<footer>Diagnostic evidence covers the supplied axis and samples. It does not establish rendered pixel fidelity, other axes, interaction coverage or whole-site completion.</footer>
<noscript>The plot, sample table and coverage remain available without JavaScript.</noscript>
</main><script type="application/json" id="video-data">__PAYLOAD__</script><script>
(() => {
const samples=JSON.parse(document.getElementById('video-data').textContent);
const slider=document.getElementById('sample'), output=document.getElementById('reading');
const fmt=v=>typeof v==='number'&&Number.isFinite(v)?String(Math.round(v*1000)/1000):'—';
function update(){const i=Number(slider.value),s=samples[i];
if(s){
 const line=document.getElementById('cursor'), start=samples[0].ms, end=samples[samples.length-1].ms;
 const x=50+550*(s.ms-start)/(end-start||1);
 line.setAttribute('x1',x);line.setAttribute('x2',x);
}
output.textContent=s?`Frame ${i+1} · ${fmt(s.ms)} ms · Observed ${fmt(s.px)} px · Unshifted ${fmt(s.expectedPx)} px · Delta ${fmt(s.deltaPx)} px${s.reason?' · '+s.reason:''}`:'No samples recorded.';}
slider.addEventListener('input',update);update();
})();
</script></html>
"""


_PLOT = '<svg viewBox="0 0 640 240" role="img" aria-labelledby="chart-title__SUFFIX__ chart-description__SUFFIX__">\n<title id="chart-title__SUFFIX__">Displacement over elapsed time</title>\n<desc id="chart-description__SUFFIX__">Observed displacement and optional unshifted track. Missing samples break lines. Units are milliseconds and pixels.</desc>\n<path d="M50,20V190H610" fill="none" stroke="#adc5ba"/>\n<g font-size="11" fill="#506967"><text x="50" y="212">__START__ ms</text><text x="550" y="212">__END__ ms</text>\n<text x="3" y="35">__HIGH__ px</text><text x="3" y="190">__LOW__ px</text></g>__TRACKS__<line id="cursor__SUFFIX__" x1="50" x2="50" y1="20" y2="190" stroke="#345" stroke-width="1"/></svg>'


def _sub(template: str, values: dict[str, str]) -> str:
    return re.sub(r"__([A-Z]+)__", lambda match: values[match[1]], template)


def _spring_html(spring: Any) -> str:
    if not isinstance(spring, dict):
        return '<section class="spring"><h3>Spring diagnostic</h3><p>Unavailable: no supported spring candidate supplied. No physical parameters inferred.</p></section>'
    esc = lambda value: html.escape(str(value), quote=True)  # noqa: E731
    fields = (
        ("omegaNPerSecond", "Natural angular frequency", "rad/s"),
        ("dampingRatio", "Damping ratio", "dimensionless"),
        ("stiffnessPerUnitMass", "Stiffness per unit mass", "1/s²"),
        ("dampingPerUnitMass", "Damping per unit mass", "1/s"),
        ("dampedFrequencyPerSecond", "Damped angular frequency", "rad/s"),
        ("decayPerSecond", "Decay rate", "1/s"),
        ("rmsePx", "RMSE", "px"),
        ("maxResidualPx", "Maximum sampled residual", "px"),
        ("initialPx", "Initial displacement", "px"),
        ("equilibriumPx", "Equilibrium", "px"),
        ("durationMs", "Observed duration", "ms"),
    )
    rows = "".join(
        f'<tr><th scope="row">{label}</th><td>{_fmt(spring.get(key))}</td><td>{unit}</td></tr>'
        for key, label, unit in fields
    )
    notes = []
    for field, title in (("assumptions", "Assumptions"), ("limitations", "Limits")):
        supplied = spring.get(field)
        items = (
            "".join(f"<li>{esc(note)}</li>" for note in supplied)
            if isinstance(supplied, list) and supplied
            else "<li>Not supplied; the candidate cannot establish these conditions.</li>"
        )
        notes.append(f"<h4>{title}</h4><ul>{items}</ul>")
    return (
        '<section class="spring"><h3>Spring diagnostic candidate</h3>'
        f"<p>Model: {esc(spring.get('model', 'unspecified'))}. Sample count: {_fmt(spring.get('sampleCount'))}.</p>"
        "<p>Mass is unknown; stiffness and damping are per unit mass. This numerical candidate does not identify the implementation or establish physical dynamics.</p>"
        '<div class="scroll"><table><caption>Diagnostic parameters, not exact recovered settings</caption>'
        "<thead><tr><th>Parameter</th><th>Value</th><th>Unit</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>{''.join(notes)}</section>"
    )


def render_video_report(report: dict[str, Any]) -> str:
    """Render supplied axis observations; no interpolation or fidelity decision."""
    if report.get("axis") != "xy":
        return _sub(_HTML, _axis_values(report))
    raw_axes = report.get("axes")
    axes = raw_axes if isinstance(raw_axes, dict) else {}
    top_samples = report.get("samples")
    timestamps = (
        {
            value
            for row in top_samples
            if isinstance(row, dict)
            if (value := _number(row.get("ms"))) is not None
        }
        if isinstance(top_samples, list)
        else set()
    )
    for axis in ("x", "y"):
        arm = axes.get(axis)
        rows = arm.get("samples") if isinstance(arm, dict) else None
        if isinstance(rows, list):
            timestamps.update(
                value
                for row in rows
                if isinstance(row, dict)
                if (value := _number(row.get("ms"))) is not None
            )
    timeline = sorted(timestamps)
    bounds = (timeline[0], timeline[-1]) if timeline else (0.0, 1.0)
    payload: dict[str, Any] = {"timeline": timeline, "axes": {}}
    panels = []
    unresolved = report.get("status") != "observed"
    for axis in ("x", "y"):
        supplied = axes.get(axis)
        arm = dict(supplied) if isinstance(supplied, dict) else {}
        raw_rows = arm.get("samples")
        axis_issues = list(arm["issues"]) if isinstance(arm.get("issues"), list) else []
        if not isinstance(supplied, dict):
            axis_issues.append(f"Missing {axis.upper()} axis evidence.")
        indexed: dict[float, dict[str, Any]] = {}
        duplicate: set[float] = set()
        for row in raw_rows if isinstance(raw_rows, list) else []:
            if not isinstance(row, dict) or (ms := _number(row.get("ms"))) is None:
                axis_issues.append("Invalid sample timestamp; observation omitted.")
                continue
            if ms in indexed:
                duplicate.add(ms)
            indexed[ms] = row
        if duplicate:
            axis_issues.append("Duplicate timestamps are ambiguous and remain unmeasured.")
        synchronized = []
        for ms in timeline:
            if ms in duplicate:
                synchronized.append(
                    {"ms": ms, "px": None, "reason": "Ambiguous duplicate timestamp"}
                )
            elif ms in indexed:
                synchronized.append(indexed[ms])
            else:
                synchronized.append(
                    {"ms": ms, "px": None, "reason": f"No {axis.upper()} sample at this timestamp"}
                )
        if any(ms not in indexed for ms in timeline):
            axis_issues.append("Timestamp coverage differs; absent frames remain unmeasured.")
        axis_unresolved = bool(axis_issues) or any(
            _number(row.get("px")) is None for row in synchronized
        )
        unresolved = unresolved or axis_unresolved
        arm.update(
            axis=axis,
            samples=synchronized,
            issues=axis_issues,
            status="unresolved" if axis_unresolved else report.get("status", "unresolved"),
        )
        values = _axis_values(arm, bounds, "-" + axis)
        payload["axes"][axis] = json.loads(values["PAYLOAD"])
        panels.append(_sub(_XY_PANEL, values))
    issues = report.get("issues")
    global_issues = (
        "".join(f"<li>{html.escape(str(issue), quote=True)}</li>" for issue in issues)
        if isinstance(issues, list)
        else ""
    )
    values = {
        "STATUS": "UNRESOLVED" if unresolved else "OBSERVED",
        "SCOPE": html.escape(
            str(report.get("scope") or "Simultaneous XY displacement in supplied samples."),
            quote=True,
        ),
        "ISSUES": global_issues or "<li>No global issues supplied; inspect both axes.</li>",
        "PANELS": "".join(panels),
        "MAX": str(max(0, len(timeline) - 1)),
        "DISABLED": "" if timeline else "disabled",
        "PAYLOAD": json.dumps(payload, ensure_ascii=True, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026"),
    }
    return _sub(_XY_HTML, values)


_XY_PANEL = """<section class="card" data-axis="__AXIS__"><h2>__AXIS__ axis · __STATUS__</h2>
<p>__COUNTS__</p><p>__SUMMARY__</p>__CURVE____SPRING__<ul>__ISSUES__</ul>
__PLOT__<output id="reading-__AXIS__" for="sample" aria-live="polite">No sample selected.</output>
<div class="scroll"><table><caption>__AXIS__ per-frame displacement</caption><thead><tr><th>Frame</th><th>Time (ms)</th><th>Observed (px)</th><th>Unshifted (px)</th><th>Delta (px)</th><th>Reason</th></tr></thead><tbody>__ROWS__</tbody></table></div></section>"""

_XY_HTML = (
    _HTML[: _HTML.index("<main>")]
    + """<main><header><span>UI CLONE SKILLS / VIDEO EVIDENCE</span><strong>__STATUS__</strong></header>
<h1>Video displacement · synchronized XY axes</h1><section class="card"><h2>Recorded coverage</h2><p>__SCOPE__</p><ul>__ISSUES__</ul>
<p>Both plots use the same recorded timestamps. Missing observations remain gaps; no interpolation or time shift is applied.</p>
<p><span class="observed">━ Observed</span> · <span class="expected">┄ Unshifted track</span></p>
<label for="sample">Synchronized sample scrubber</label><input id="sample" type="range" min="0" max="__MAX__" step="1" value="0" __DISABLED__>
<output id="reading" for="sample" aria-live="polite">No sample selected.</output></section>__PANELS__
<footer>Diagnostic evidence covers supplied axes and samples. It does not establish rendered pixel fidelity, interaction coverage or whole-site completion. Independent per-axis spring candidates do not establish coupled XY dynamics.</footer>
<noscript>Plots, sample tables and diagnostics remain available without JavaScript.</noscript></main>
<script type="application/json" id="video-data">__PAYLOAD__</script><script>
(() => {
const data=JSON.parse(document.getElementById('video-data').textContent), slider=document.getElementById('sample');
const fmt=v=>typeof v==='number'&&Number.isFinite(v)?String(Math.round(v*1000)/1000):'—';
function update(){const index=Number(slider.value),ms=data.timeline[index];
document.getElementById('reading').textContent=typeof ms==='number'?`Frame ${index+1} · ${fmt(ms)} ms`:'No samples recorded.';
for(const axis of ['x','y']){const row=data.axes[axis][index],cursor=document.getElementById('cursor-'+axis);
if(typeof ms==='number'){const first=data.timeline[0],last=data.timeline[data.timeline.length-1],x=50+550*(ms-first)/(last-first||1);cursor.setAttribute('x1',x);cursor.setAttribute('x2',x);}
document.getElementById('reading-'+axis).textContent=row?`${axis.toUpperCase()} · ${fmt(row.ms)} ms · Observed ${fmt(row.px)} px · Unshifted ${fmt(row.expectedPx)} px · Delta ${fmt(row.deltaPx)} px${row.reason?' · '+row.reason:''}`:'No samples recorded.';
}}
slider.addEventListener('input',update);update();
})();</script></html>"""
)
