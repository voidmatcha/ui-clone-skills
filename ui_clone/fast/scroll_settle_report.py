"""Render an offline viewer for fixed and naturally settled scroll samples."""

from __future__ import annotations

import math
from html import escape
from typing import Any

Record = dict[str, Any]
_SIDES = (("ref", "Original"), ("impl", "Clone"), ("repeat", "Original revisit"))
_PAIRS = (
    ("ref:impl", "Original / clone"),
    ("ref:repeat", "Original / revisit"),
    ("repeat:impl", "Revisit / clone"),
)


def _text(value: Any) -> str:
    return escape(str(value), quote=True)


def _number(value: Any, *, signed: bool = False) -> str:
    if type(value) not in (int, float) or not math.isfinite(value):
        return "unknown"
    return f"{value:+.6f}" if signed else f"{value:,.2f}"


def _items(items: list[Any], kind: str = "notes") -> str:
    if not items:
        return ""
    return f'<ul class="{kind}">' + "".join(f"<li>{_text(v)}</li>" for v in items) + "</ul>"


def _video_states(rows: list[Record]) -> str:
    if not rows:
        return ""
    notes = [
        "<details open><summary>Video playback at the fixed sample</summary>",
        "<p>Times in seconds are compared only when all three videos are paused. "
        "Playback state cannot establish media identity or pixel agreement.</p>",
    ]
    for row in rows:
        notes.append(f"<strong>{_text(row['selector'])} · {_text(row['status'])}</strong>")
        observations = row.get("observations", {})
        if not observations:
            notes.append(_items([row.get("reason", "Incomplete video observation")]))
            continue
        lines = []
        for key, observation in observations.items():
            values = observation["values"]
            labels = ", ".join(f"{label} {values[side]}" for side, label in _SIDES)
            lines.append(f"{key} · {observation['status']} · {labels}")
        notes.append(_items(lines))
    return "".join(notes) + "</details>"


def _phase(point: Record, index: int, phase: str, title: str) -> str:
    data = point.get(phase, {})
    output = [f'<section class="phase"><h3>{title}</h3><div class="screens">']
    for side, label in _SIDES:
        visit = point.get("visits", {}).get(side, {})
        interval = visit.get(phase + "Ms")
        clock = (
            " &ndash; ".join(_number(v) for v in interval) + " ms"
            if isinstance(interval, list) and len(interval) == 2
            else "Capture interval unavailable"
        )
        output.append(f"<figure><figcaption><strong>{label}</strong><span>{clock}</span>")
        stable = visit.get(phase + "Stable")
        output.append(
            "<small>Observed stable</small>"
            if stable is True
            else "<small>Stability unconfirmed</small>"
        )
        if data.get("uniformRGB", {}).get(side) is True:
            output.append("<small>Single RGB color. This frame alone cannot verify detail.</small>")
        output.append("</figcaption>")
        if side in data.get("screenshotSha256", {}):
            path = f"{side}/{index}/{phase}.png"
            output.append(
                f'<a href="{path}" aria-label="Open {label.lower()} {phase} screenshot">'
                f'<img src="{path}" loading="lazy" alt="{label} {phase} screenshot"></a>'
            )
        else:
            output.append('<div class="missing">Screenshot unavailable</div>')
        output.append("</figure>")
    output.append('</div><div class="metrics">')
    for key, label in _PAIRS:
        pair = data.get("pairs", {}).get(key, {})
        count = pair.get("changedPixels")
        value = f"{count:,}" if type(count) is int else "unknown"
        output.append(
            f"<div><span>{label}</span><strong>{value}</strong><small>changed RGB pixels</small></div>"
        )
    reveal = data.get("revealCheck")
    if isinstance(reveal, dict):
        count, total = reveal.get("dominantPixels"), reveal.get("totalPixels")
        if type(count) is int and type(total) is int and 0 < count <= total:
            output.append(
                f"<p>Check the content reveal. One color covers {count:,} of {total:,} clone pixels. "
                "Neither original reached 90%. Check loader exit, ancestor visibility and renderer startup "
                "at the same input time. This signal alone cannot identify a loader.</p>"
            )
    repeat = data.get("referenceStable")
    label = "stable" if repeat is True else "varied" if repeat is False else "unavailable"
    output.append(f"</div><p>Reference repeat {label}.</p>")
    agreement = data.get("pixelAgreement")
    if agreement:
        output.append(
            f"<p>Where both originals agree, the clone differs at "
            f"<strong>{agreement['referenceAgreesCloneDiffers']:,}</strong> pixels. "
            f"All three agree at {agreement['allEqual']:,} pixels.</p>"
            f"<p>Where originals vary, the clone matches only the first at "
            f"{agreement['matchesFirstOnly']:,} pixels, only the revisit at "
            f"{agreement['matchesRevisitOnly']:,}, and neither at "
            f"{agreement['allDifferent']:,}. Two samples cannot prove stability.</p>"
        )
    region = data.get("localDifference")
    if isinstance(region, dict):
        fields = ("x", "y", "width", "height", "changedPixels", "referenceVaried")
        if all(type(region.get(k)) is int and region[k] >= 0 for k in fields):
            w, h = region["width"], region["height"]
            output.append(
                f"<p>Most concentrated local difference at ({region['x']}, {region['y']}) "
                f"in a {w} × {h} window. The clone differs where both originals agree at "
                f"<strong>{region['changedPixels']:,} of {w * h:,}</strong> pixels. "
                f"The originals vary at {region['referenceVaried']:,} pixels in this window. "
                "Use this location for inspection. It does not determine severity or cause.</p>"
            )
    output.append(_items(data.get("issues", []), "issues"))
    output.append("</section>")
    return "".join(output)


def _geometry(point: Record) -> str:
    rows = point.get("endpoint", {}).get("elements", [])
    if not rows:
        return "<p>No endpoint element observations.</p>"
    overlap = point["endpoint"].get("geometryOverlap", {})
    summary = ""
    if type(overlap.get("inside")) is int and type(overlap.get("outside")) is int:
        summary = (
            f"<p>Changed pixels inside targets with differing geometry <strong>{overlap['inside']:,}</strong>. "
            f"Outside those boxes <strong>{overlap['outside']:,}</strong>. "
            "This total counts overlap once. Location alone cannot prove a cause.</p>"
        )
    output = [
        "<details open><summary>Endpoint element measurements</summary><p>Geometry deltas use "
        "clone minus original in CSS pixels. Changed pixels count the union of both element boxes. "
        "Overlapping regions may count the same pixel more than once.</p>",
        summary,
        '<div class="table"><table><thead><tr><th>Element</th><th>Delta x</th><th>Delta y</th>'
        "<th>Delta width</th><th>Delta height</th><th>Changed pixels in region</th>"
        "<th>Changed properties and observations</th></tr></thead><tbody>",
    ]
    for row in rows:
        delta = row.get("boxDeltas", {}).get("ref:impl", [])
        cells = [_number(v, signed=True) for v in delta] if len(delta) == 4 else ["unknown"] * 4
        changes = row.get("pixelChanges", {}).get("ref:impl", {}).get("changedPixels")
        count = f"{changes:,}" if type(changes) is int else "unknown"
        properties = row.get("styleDifferences", {}).get("ref:impl", [])
        notes = ["Changed property " + str(p) for p in properties] + row.get("findings", [])
        if row.get("passive"):
            notes.append("Passive layer. Visibility unverified.")
        notes += ["Element " + str(row.get("status", "unknown"))]
        output.append(
            f'<tr><th scope="row"><code>{_text(row.get("selector", "unknown"))}</code>'
            f"<small>Match {_text(row.get('index', 'unknown'))}</small></th>"
            + "".join(f'<td class="number">{v}</td>' for v in cells)
            + f'<td class="number">{count}</td><td>{_items(notes)}</td></tr>'
        )
    output.append("</tbody></table></div></details>")
    return "".join(output)


def _presence(point: Record) -> str:
    early = point.get("earlyPresence")
    if not early:
        return ""
    if early["status"] != "sampled":
        return "<p>First three animation frames unavailable or unreliable.</p>"
    differences = early["differences"]
    if not differences:
        return ""
    rows = []
    for finding in differences:
        counts = ", ".join(f"{label} {finding['counts'][side]}" for side, label in _SIDES)
        rows.append(f"{finding['selector']} — {finding['status']} ({counts})")
    return (
        "<p>In-viewport box counts at the first three animation frame callbacks. "
        "These include transparent or covered boxes. Scroll-relative samples cannot prove "
        "what was painted or establish an endpoint.</p>" + _items(rows)
    )


def _arrival_notes(issues: list[Record]) -> str:
    if not issues:
        return ""
    rows = []
    for issue in issues:
        intervals = ", ".join(
            f"{label} {_number(start)}–{_number(end)} ms"
            for side, label in _SIDES
            for start, end in [issue["windowsMs"][side]]
        )
        rows.append(f"{issue['selector']} [{issue['index']}] — {issue['status']} ({intervals})")
    return (
        "<p>First in-viewport box observations after scroll. Each window extends back "
        "by the largest measured frame gap. Transparent and covered boxes count. "
        "These samples cannot establish when pixels appeared.</p>" + _items(rows)
    )


def _activity_notes(issues: list[Record]) -> list[str]:
    lines = []
    for issue in issues:
        label = f"{issue['selector']} [{issue['index']}]"
        for diff in issue.get("countDifferences", []):
            counts = diff["counts"]
            lines.append(
                f"{label} — {diff['name']} sampled count {diff['status']} "
                f"(original {counts['ref']}, clone {counts['impl']}, revisit {counts['repeat']})"
            )
        if issue["status"] != "first-observation":
            lines.append(f"{label} — effect declarations {issue['status']}")
            continue
        for effect in issue["effects"]:
            intervals = ", ".join(
                f"{side} {_number(start)}–{_number(end)} ms"
                for side, (start, end) in effect["windowsMs"].items()
            )
            lines.append(
                f"{label} — {effect['name']} first observation {effect['status']} ({intervals})"
            )
    return lines


def _timing(animation: Record) -> str:
    t = animation.get("timing")
    if not isinstance(t, dict) or animation.get("timingStable") is not True:
        return "Unconfirmed timing"
    segments = t.get("segments")
    if not isinstance(segments, list):
        return "Unconfirmed timing"
    frames = ", ".join(
        f"{pair[0]} {pair[1]}"
        for pair in segments[:32]
        if isinstance(pair, list) and len(pair) == 2
    )
    return (
        f"Effect {t.get('easing')}, {t.get('direction')}, fill {t.get('fill')}. "
        f"Iterations {t.get('iterations')} from {t.get('iterationStart')}, "
        f"rate {t.get('playbackRate')}, end delay {t.get('endDelayMs')} ms. "
        f"Keyframe easing by offset {frames}"
    )


def _animations(point: Record) -> str:
    output = [
        "<details><summary>Animation observations</summary><p>Declared delay and duration come "
        "from the browser animation API. First and last active times use each visit's independent "
        "scroll clock. First observation windows run from the previous sample to the first active sample. They do not identify exact onset. Short effects can fall between samples.</p>"
    ]
    for side, label in _SIDES:
        visit = point.get("visits", {}).get(side, {})
        output.append(f"<h4>{label}</h4>")
        output.append(
            f"<p>Sampled frames {_text(visit.get('frames', 'unknown'))}. "
            f"Largest sampling gap {_number(visit.get('maxGapMs'))} ms.</p>"
        )
        if visit.get("issue"):
            output.append(_items([visit["issue"]], "issues"))
        output.append(_items(["Missing target " + str(v) for v in visit.get("missing", [])]))
        for target in visit.get("targets", []):
            output.append(
                f"<p><code>{_text(target['selector'])}</code> match {_text(target['index'])} "
                f"recorded {_text(target['quietFrames'])} quiet frames "
                f"over {_number(target['quietMs'])} ms. "
                f"Combined opacity {_number(target['opacity'])}. "
                f"Hit test {'visible' if target['hit'] else 'unconfirmed'}.</p>"
            )
        animations = visit.get("animations", [])
        if not isinstance(animations, list) or not animations:
            output.append("<p>No active animations recorded.</p>")
            continue
        output.append(
            '<div class="table"><table><thead><tr><th>Animation</th><th>Declared delay ms</th>'
            "<th>Declared duration ms</th><th>First observed ms</th><th>Last active ms</th>"
            "<th>Last state</th></tr></thead><tbody>"
        )
        for animation in animations:
            if not isinstance(animation, dict):
                continue
            matches = [
                f"{target['selector']} [{target['index']}]"
                for target in visit.get("targets", [])
                if isinstance(target.get("animationIds"), list)
                and animation.get("id") in target["animationIds"]
            ]
            output.append(
                f'<tr><th scope="row">{_text(animation.get("name", "unknown"))}'
                f"<small>{_text(', '.join(matches))}</small>"
                f"<small>{_text(_timing(animation))}</small></th>"
            )
            for field in ("delayMs", "durationMs", "firstObservedMs", "lastActiveMs"):
                output.append(f'<td class="number">{_number(animation.get(field))}</td>')
            output.append(f"<td>{_text(animation.get('state', 'unknown'))}</td></tr>")
        output.append("</tbody></table></div>")
    output.append("</details>")
    return "".join(output)


def _step_link(index: Any, points: int) -> str:
    if type(index) is int and 0 <= index < points:
        return f'<a href="#step-{index}">Step {index}</a>'
    return "Step unavailable"


def _history_value(value: Any) -> str:
    return _number(value, signed=True) if type(value) in (int, float) else _text(value)


def _history_events(events: list[Record], points: int) -> str:
    output = [
        '<div class="table"><table><caption>Observed target changes</caption><thead><tr>'
        '<th scope="col">Target and property</th><th scope="col">Steps</th>'
        '<th scope="col">Original</th><th scope="col">Clone</th>'
        '<th scope="col">Original revisit</th><th scope="col">Comparison</th>'
        '<th scope="col">Evidence limits</th></tr></thead><tbody>'
    ]
    for event in events:
        output.append(
            f'<tr><th scope="row"><code>{_text(event.get("selector", "unknown"))}</code>'
            f"<small>Match {_text(event.get('index', 'unknown'))}</small>"
            f"{_text(event.get('property', 'unknown'))}"
            f"<small>{_text(event.get('kind', 'unknown'))}</small></th>"
            f"<td>{_step_link(event.get('start'), points)} &rarr; "
            f"{_step_link(event.get('end'), points)}</td>"
        )
        values = event.get("values", {})
        for side, _ in _SIDES:
            pair = values.get(side)
            value = (
                " &rarr; ".join(_history_value(v) for v in pair)
                if isinstance(pair, list) and len(pair) == 2
                else "unknown"
            )
            output.append(f'<td class="number">{value}</td>')
        notes = []
        if event.get("reason"):
            notes.append(_text(event["reason"]))
        if event.get("passive"):
            notes.append("Passive layer. Visibility unverified.")
        gaps = event.get("gaps", [])
        if gaps:
            notes.append(
                "Missing intervening observations "
                + ", ".join(_step_link(gap, points) for gap in gaps)
                + ". Only the endpoints were compared."
            )
        output.append(
            f"<td>{_text(event.get('status', 'unknown'))}</td>"
            "<td>" + "<br>".join(notes) + "</td></tr>"
        )
    output.append("</tbody></table></div>")
    return "".join(output)


def _selector_states(rows: list[Record], points: int = 0) -> str:
    if not rows:
        return ""
    timed = "startMs" in rows[0]
    caption = "Fixed-sample paths" if points else "Selector states at the fixed sample"
    if timed:
        caption = "Box states by time since scroll"
    output = [
        f'<div class="table"><table><caption>{caption}</caption><thead><tr>'
        '<th scope="col">Selector</th><th scope="col">Original</th>'
        '<th scope="col">Clone</th><th scope="col">Original revisit</th>'
        '<th scope="col">Comparison</th></tr></thead><tbody>'
    ]
    for row in rows:
        output.append(f'<tr><th scope="row"><code>{_text(row["selector"])}</code>')
        if points:
            output.append(
                f"<small>{_text(row['kind'])} · {_step_link(row['start'], points)} "
                f"&rarr; {_step_link(row['end'], points)}</small>"
            )
        if timed:
            start, end = _text(row["startMs"]), _text(row["endMs"])
            label = start if start == end else f"{start}–{end}"
            output.append(f"<small>{label} ms</small>")
        output.append("</th>")
        for side, _ in _SIDES:
            value = row["values"][side]
            labels = value if isinstance(value, list) else [value]
            output.append("<td>" + " &rarr; ".join(_text(v) for v in labels) + "</td>")
        output.append(f"<td>{_text(row['status'])}")
        if row.get("reason"):
            output.append(f"<small>{_text(row['reason'])}</small>")
        output.append("</td></tr>")
    output.append("</tbody></table></div>")
    return "".join(output)


def _time_grid(grid: Record) -> str:
    runs = grid.get("runs", [])
    if not runs:
        return ""
    counts = grid["counts"]
    summary = ", ".join(
        f"{_text(counts[k])} {k}"
        for k in ("different", "reference-varied", "unresolved", "same")
        if counts.get(k)
    )
    opened = " open" if counts.get("different") else ""
    return (
        f"<details{opened}><summary>Pre-capture samples · {summary}</summary>"
        "<p>Every 50 ms before the planned wait, up to 2 seconds. Each comparison needs "
        "two consecutive callbacks bracketing that time with the same box state. "
        "Ranges group adjacent ticks. Positive means an in-viewport box above zero opacity. "
        "No box includes offscreen and hidden elements. Check painted pixels separately.</p>"
        + _selector_states(runs)
        + "</details>"
    )


def _transitions(events: list[Record], points: int) -> str:
    output = [
        '<section class="point" aria-labelledby="paths-title">'
        '<h2 id="paths-title">Exits and returns</h2>'
        "<p>Each path includes every planned stop between its links. States are sampled "
        "around fixed screenshots. They cannot establish continuous motion or an endpoint. "
        "A missed hit test can also reflect pointer settings. It cannot prove occlusion. "
        "A lost selector still has a connected node.</p>"
    ]
    for status, title in (
        ("different", "Clone differences"),
        ("reference-varied", "Original visits disagree"),
        ("unresolved", "Unresolved paths"),
        ("same", "Same sampled states"),
    ):
        rows = [e for e in events if e["status"] == status]
        if rows:
            opened = " open" if status == "different" else ""
            output.append(
                f"<details{opened}><summary>{title} ({len(rows)})</summary>"
                + _selector_states(rows, points)
                + "</details>"
            )
    output.append("</section>")
    return "".join(output)


def _history(history: Record, points: int) -> str:
    output = [
        '<section class="point" aria-labelledby="history-title">'
        '<h2 id="history-title">Scroll state history</h2>'
        f"<p>History status <strong>{_text(history.get('status', 'unknown'))}</strong>.</p>"
        "<p>Steps follow capture order, including repeated positions. Per-target comparisons "
        "are separate from whole-frame reference variation. A same-position change may also "
        "reflect elapsed time. These observations cannot change final QA acceptance.</p>",
        _items(history.get("issues", []), "issues"),
    ]
    steps = history.get("steps", [])
    if steps:
        output.append(
            '<nav aria-label="Scroll capture steps"><div class="table"><table>'
            "<caption>Ordered capture steps</caption><thead><tr>"
            '<th scope="col">Step</th><th scope="col">Scroll px</th>'
            '<th scope="col">Direction</th><th scope="col">Observation</th>'
            '<th scope="col">Whole-frame reference repeat</th></tr></thead><tbody>'
        )
        for step in steps:
            repeat = step.get("referenceStable")
            label = "stable" if repeat is True else "varied" if repeat is False else "unknown"
            output.append(
                f'<tr><th scope="row">{_step_link(step.get("index"), points)}</th>'
                f'<td class="number">{_number(step.get("position"))}</td>'
                f"<td>{_text(step.get('leg', 'unknown'))}</td>"
                f"<td>{_text(step.get('status', 'unknown'))}</td><td>{label}</td></tr>"
            )
        output.append("</tbody></table></div></nav>")
    events = history.get("events", [])
    visible = [
        e for e in events if not (e.get("kind") == "scroll-motion" and e.get("status") == "same")
    ]
    matched = [e for e in events if e.get("kind") == "scroll-motion" and e.get("status") == "same"]
    if visible:
        output.append(_history_events(visible, points))
    if matched:
        output.append(
            f"<details><summary>Matching scroll motion observations ({len(matched)})</summary>"
            + _history_events(matched, points)
            + "</details>"
        )
    if not events:
        output.append("<p>No target history comparisons available.</p>")
    output.append("</section>")
    return "".join(output)


_STYLE = """
:root{color-scheme:dark;font:15px/1.55 system-ui,sans-serif;background:#101922;color:#e3ebef}
*{box-sizing:border-box}body{margin:0}main{max-width:1600px;margin:auto;padding:36px 24px 64px}
h1{font-size:clamp(28px,4vw,48px);line-height:1.1;margin:12px 0 20px;letter-spacing:-.035em}
h2{font-size:25px;margin:0 0 6px}h3{margin:0 0 14px;font-size:18px}h4{font-size:16px}
p{max-width:88ch;color:#b7c9d5}a{color:#70dfce}code{overflow-wrap:anywhere;font-size:13px}
.badge{display:inline-block;font-size:12px;letter-spacing:.07em;text-transform:uppercase;
border:1px solid #467b78;color:#86e6d6;border-radius:4px;padding:4px 9px}
.point{background:#16232e;border:1px solid #304352;border-radius:12px;padding:24px;margin-top:30px}
.phase{margin-top:26px}.screens{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
figure{margin:0;background:#0c151d;border:1px solid #314553;border-radius:7px;overflow:hidden}
figcaption{padding:12px;display:grid;gap:3px}figcaption span,small{display:block;color:#a5b9c8;font-size:12px}
img{display:block;width:100%;height:auto}.missing{padding:45px 12px;color:#dfb58a;text-align:center}
.metrics{display:flex;gap:30px;flex-wrap:wrap;padding:16px 0}.metrics span{font-size:12px;color:#b7c9d5}
.metrics strong{display:block;font-variant-numeric:tabular-nums;font-size:24px}
.issues{border-left:3px solid #e6ac77;padding:10px 10px 10px 30px;background:#302923}
.notes{padding-left:18px}.notes li{margin:3px 0}details{border-top:1px solid #304352;padding:16px 0}
summary{cursor:pointer;color:#81dece;font-weight:600}.table{overflow-x:auto}table{width:100%;border-collapse:collapse}
th,td{text-align:left;border-bottom:1px solid #304352;padding:12px 10px;vertical-align:top;font-size:13px}
thead th{color:#a7bcc9;font-weight:500}td.number{font-variant-numeric:tabular-nums;white-space:nowrap}
a:focus-visible,summary:focus-visible{outline:3px solid #81dece;outline-offset:3px}
@media(max-width:700px){main{padding:24px 12px}.point{padding:16px}.screens{grid-template-columns:1fr}}
"""


def render(report: Record) -> str:
    """Build a standalone viewer without exposing the complete capture configuration."""
    output = [
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Scroll endpoint comparison</title><style>" + _STYLE + "</style><main>"
        '<header><span class="badge">Diagnostic only</span><h1>Scroll endpoint comparison</h1>'
        "<p>Compare the fixed sample with a naturally observed endpoint on each page. "
        "Each screenshot shows its capture interval in milliseconds after that visit's scroll. "
        "Endpoint times can differ between visits. Matching endpoints alone cannot establish "
        "matching motion or change final QA acceptance.</p>"
        f"<p>Observation status <strong>{_text(report.get('status', 'unknown'))}</strong>.</p>"
        "</header>"
    ]
    timing_summary = report.get("documentTiming")
    if timing_summary:
        cadence = report["plan"].get("cadenceMs")
        output.append(
            f"<p>Document timing within window for {_text(timing_summary['withinWindow'])}/"
            f"{_text(timing_summary['total'])} scroll steps. "
            "This measures synchronization only.</p>"
        )
        if cadence is not None:
            output.append(f"<p>Fixed interval from DOMContentLoaded: {_text(cadence)} ms.</p>")
        elif timing_summary["unresolved"]:
            output.append(
                "<p>For document-timed motion, keep this run and record a separate "
                "<code>--cadence-ms auto</code> sweep. A matching scroll offset alone "
                "cannot establish the same animation phase.</p>"
            )
    root = report.get("plan", {}).get("scrollRoot")
    if root:
        output.append(
            f"<p>Offsets use <code>scrollTop</code> inside <code>{_text(root)}</code>. "
            "The outer window stays at its initial position.</p>"
        )
    output.append(_items(report.get("issues", []), "issues"))
    events = report.get("stateTransitions", {}).get("events", [])
    if events:
        output.append(_transitions(events, len(report["points"])))
    if isinstance(report.get("history"), dict):
        output.append(_history(report["history"], len(report.get("points", []))))
    for index, point in enumerate(report.get("points", [])):
        output.append(
            f'<article class="point" id="step-{index}"><h2>Step {index} '
            f"&middot; Scroll {_text(point.get('position', 'unknown'))} px</h2>"
            f"<p>Observation {_text(point.get('status', 'unknown'))}.</p>"
        )
        output.append(_items(point.get("signals", [])))
        output.append(_items(point.get("issues", []), "issues"))
        clock = point.get("fixedClock")
        if clock:
            target = clock.get("scheduledMs")
            schedule = (
                f"Requested {_number(target)} ms after DOMContentLoaded."
                if target is not None
                else "No document schedule requested."
            )
            output.append(
                f"<p>{schedule} Document timing {_text(clock.get('status'))}. "
                f"Scroll start spread {_number(clock.get('actionSpreadMs'))} ms. "
                f"Combined screenshot span {_number(clock.get('bracketSpanMs'))} ms.</p>"
            )
            output.append(_items(clock.get("issues", []), "issues"))
            for key, label in (("documentPhase", "Document"), ("entryPhase", "Entry click")):
                phase = clock.get(key)
                if not phase:
                    continue
                if phase["status"] == "overlap":
                    left, right = phase["commonMs"]
                    detail = f"shared interval {_number(left)}–{_number(right)} ms"
                elif phase["status"] == "disjoint":
                    detail = f"disjoint by {_number(phase['gapMs'])} ms"
                else:
                    detail = "unavailable"
                output.append(f"<p>{label} clock: {detail}. "
                              "Treat disjoint or missing phases as unverified on this clock.</p>")
        timing = point.get("fixedTiming", {})
        if timing:
            start, end = timing["windowMs"]
            note = (
                "All three screenshots fit the scroll-relative window. Animation phase can still vary."
                if timing["status"] == "within-window"
                else "Timing unresolved. Treat pixel counts as raw observations only."
            )
            output.append(f"<p>Fixed capture window {_number(start)}–{_number(end)} ms. {note}</p>")
            if timing.get("commonMs") is not None:
                left, right = timing["commonMs"]
                output.append(
                    f"<p>Shared scroll-relative interval {_number(left)}–{_number(right)} ms. "
                    "The exact compositor timestamp is unknown.</p>"
                )
            elif timing.get("gapMs") is not None:
                output.append(
                    f"<p>No shared scroll-relative interval. Minimum gap {_number(timing['gapMs'])} ms.</p>"
                )
            explanations = {
                "early-start": "capture started too early",
                "late-start": "capture started after the deadline",
                "late-finish": "capture ended after the deadline",
            }
            delays = []
            costs = []
            for side, label in _SIDES:
                diagnostic = point["visits"].get(side, {}).get("captureTiming")
                if not isinstance(diagnostic, dict):
                    continue
                phases = diagnostic.get("hostMs")
                if isinstance(phases, dict):
                    costs.append(
                        f"{label} · before read {_number(phases.get('beforeRead'))} ms · "
                        f"screenshot {_number(phases.get('screenshot'))} ms · "
                        f"after read {_number(phases.get('afterRead'))} ms"
                    )
                if side not in timing.get("outside", []):
                    continue
                if diagnostic.get("status") != "outside-window":
                    continue
                reasons = diagnostic.get("reasons")
                if not isinstance(reasons, list):
                    continue
                for reason in reasons:
                    if isinstance(reason, str) and reason in explanations:
                        duration = _number(diagnostic.get("durationMs"))
                        delays.append(f"{label} {explanations[reason]} (interval {duration} ms)")
            output.append(_items(delays, "issues"))
            if costs:
                output.append(
                    "<details><summary>Host durations including transport</summary>"
                    "<p>The page clock determines the capture window. These durations also "
                    "include work outside that window.</p>" + _items(costs) + "</details>"
                )
            pending = [
                label
                for side, label in _SIDES
                if any(
                    isinstance(assets, dict) and assets.get("fonts") == "loading"
                    for assets in point["visits"].get(side, {}).get("fixedAssets", [])
                )
            ]
            if pending:
                output.append(_items([f"{label} had pending fonts" for label in pending], "issues"))
        blockers = [
            f"{b['side']} {b['selector']} [{b['index']}] — {', '.join(b['reasons'])}"
            for b in point.get("endpointBlockers", [])
        ]
        output.append(_items(blockers, "issues"))
        output.append(_selector_states(point.get("selectorStates", [])))
        output.append(_video_states(point.get("videoStates", [])))
        output.append(_time_grid(point.get("timeGrid", {})))
        output.append(_presence(point))
        output.append(_arrival_notes(point.get("boxArrivalDifferences", [])))
        differences = point.get("animationDifferences", [])
        if differences:
            output.append(
                "<p>Observed animation differences before settling. Check the target, its ancestors "
                "and descendants in the timing details. Matching endpoints cannot prove motion.</p>"
            )
            output.append(_items(_activity_notes(differences)))
        output.append(_phase(point, index, "fixed", "Fixed sample"))
        output.append(_phase(point, index, "endpoint", "Observed endpoint"))
        output.append(_geometry(point))
        output.append(_animations(point))
        output.append("</article>")
    if not report.get("points"):
        output.append("<p>No scroll points were observed.</p>")
    output.append("</main></html>\n")
    return "".join(output)
