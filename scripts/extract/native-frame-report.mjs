/** Portable, offline viewer. Only the fixed, previously measured slots are shown. */
function show(report) {
  const byId = (id) => document.getElementById(id);
  const tabs = byId('clock'),
    slider = byId('time'),
    grid = byId('grid');
  if (report.eventTarget && report.views.event) {
    const option = document.createElement('option');
    option.value = 'event';
    option.textContent = 'CSS start event';
    tabs.append(option);
  }
  const cards = Array.from(document.querySelectorAll('figure'));
  const keys = ['reference', 'implementation', 'repeat'];
  const pairs = Object.keys(report.views.navigation.counts);
  const labels = ['Reference / implementation', 'Repeat / implementation', 'Reference / repeat'];
  const current = () => report.views[tabs.value];
  const format = (number) => (number == null ? '—' : number.toFixed(6));
  const summary = byId('summary'),
    details = byId('details');
  function select(index) {
    slider.value = String(index);
    const row = current().samples[Number(slider.value)];
    byId('instant').textContent = row.targetMs + ' ms';
    cards.forEach((card, i) => {
      const frame = row.frames[keys[i]],
        image = card.querySelector('img');
      image.hidden = !frame;
      card.querySelector('span').textContent = frame
        ? frame.ptsMs.toFixed(1) + ' ms since navigation'
        : 'Missing frame';
      if (frame) image.src = ['ref/', 'impl/', 'repeat/'][i] + frame.file;
      else image.removeAttribute('src');
    });
    details.textContent = pairs
      .map((key, i) => {
        const pair = row.comparisons[key];
        const value =
          pair.status === 'measured'
            ? 'SSIM ' +
              format(pair.ssim) +
              ' · ' +
              pair.changedPixels.toLocaleString() +
              ' pixels changed · ' +
              (pair.strictTiming ? 'within 8 ms' : 'outside 8 ms')
            : 'Unmeasured · ' + pair.reason;
        return labels[i] + '   ' + value;
      })
      .join('\n');
    Array.from(grid.children).forEach((el, i) => el.classList.toggle('active', i === Number(slider.value)));
  }
  function rebuild() {
    const { samples, counts, anchors, allThree, allStrict } = current();
    byId('overlap').textContent =
      allThree == null
        ? ''
        : 'All three pair comparisons available at ' +
          allThree +
          ' / ' +
          samples.length +
          ' points · ' +
          allStrict +
          ' within 8 ms for all three';
    const explanation = byId('eventInfo');
    explanation.hidden = tabs.value !== 'event';
    if (tabs.value === 'event') {
      const t = report.eventTarget;
      const deltas = current().onsetDeltasMs;
      const timing = pairs
        .map(
          (key, i) =>
            labels[i] +
            ' ' +
            (Number.isFinite(deltas[key]) ? deltas[key].toFixed(1) + ' ms' : 'unresolved'),
        )
        .join(' · ');
      const issues = keys.flatMap((k) => (current().anchorIssues[k] ?? []).map((msg) => k + ' ' + msg));
      explanation.textContent =
        t.kind +
        ' · ' +
        t.selector +
        (t.pseudoElement ?? '') +
        ' · ' +
        t.name +
        '\n' +
        'Onset differences (second minus first)   ' +
        timing +
        '\n' +
        (issues.length
          ? issues.join(' · ')
          : 'The timestamp to listener interval is included. Presentation time can differ.');
      const latency = current().startupLatency;
      if (latency) {
        const range = (v) => (v ? v.map((n) => n.toFixed(1)).join(' to ') + ' ms' : 'unresolved');
        const bracket = latency.candidateBracket;
        explanation.textContent +=
          '\nImplementation ' +
          range(bracket.candidateIntervalMs) +
          ' · Reference range ' +
          range(bracket.referenceEnvelopeMs) +
          ' · ' +
          bracket.status +
          '\nDelta bounds   ' +
          pairs.map((key, i) => labels[i] + ' ' + range(latency.pairs[key].boundsMs)).join(' · ') +
          '\nReady to event   ' +
          Object.entries(latency.sources)
            .map(([key, s]) => key + ' ' + range(s.readyToEventMs))
            .join(' · ') +
          '\nThe reference range describes these visits only. Overlap does not prove matching latency.';
      }
    }
    const pair = pairs[0],
      count = counts[pair];
    slider.max = String(samples.length - 1);
    summary.textContent =
      count.measured +
      ' / ' +
      count.requested +
      ' pairs measured · ' +
      count.strictMeasured +
      ' within 8 ms · ' +
      count.exact +
      ' RGB exact · ' +
      (count.requested - count.measured) +
      ' unmeasured';
    byId('gaps').textContent = Object.entries(current().unmeasuredReasons?.[pair] ?? {})
      .map(([reason, total]) => total + ' × ' + reason)
      .join(' · ');
    grid.replaceChildren();
    byId('anchors').textContent =
      'Anchors in ms   ' +
      keys
        .map(
          (k, i) =>
            ['Reference', 'Implementation', 'Repeat'][i] +
            ' ' +
            (anchors[k]?.map((t) => t.toFixed(1)).join('–') ?? 'missing'),
        )
        .join('   /   ');
    for (const [index, row] of samples.entries()) {
      const c = row.comparisons[pair],
        bar = document.createElement('button');
      bar.className = c.status !== 'measured' ? 'missing' : c.strictTiming ? 'strict' : 'measured';
      bar.title = row.targetMs + ' ms · ' + (c.status === 'measured' ? 'SSIM ' + format(c.ssim) : c.reason);
      bar.setAttribute('aria-label', bar.title);
      bar.onclick = () => select(index);
      grid.append(bar);
    }
    select(Number(slider.value));
  }
  tabs.onchange = rebuild;
  slider.oninput = () => select(Number(slider.value));
  byId('prev').onclick = () => select(Number(slider.value) - 1);
  byId('next').onclick = () => select(Number(slider.value) + 1);
  slider.value = String(
    Math.max(
      0,
      current().samples.findIndex((r) => r.comparisons[pairs[0]].status === 'measured'),
    ),
  );
  rebuild();
}

export function frameReport(report) {
  // Only embed comparison data. Local paths, source URLs and receipt details stay private.
  const eventTarget = Object.values(report.sources ?? {}).find((s) => s.eventTarget)?.eventTarget ?? null;
  const data = JSON.stringify({ views: report.views, eventTarget }).replaceAll('<', '\\u003c');
  return `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Native frame comparison</title>
<style>
*{box-sizing:border-box}body{margin:3vw auto;max-width:1680px;padding:0 3vw;font:16px/1.6 system-ui;color:#182723;background:#f5f5ef}
h1{font-size:clamp(26px,4vw,54px);letter-spacing:-.05em;margin:0 0 .25em}small,output{font:600 14px ui-monospace,monospace}
select,button{background:white;padding:.55em .9em;border:1px solid #bbc7bf;border-radius:6px;color:inherit;font:inherit;cursor:pointer}
section,nav,#grid{display:flex;align-items:center;gap:12px}section{align-items:start;margin:1.6em 0}
figure{flex:1;min-width:0;margin:0}figure>div{aspect-ratio:1.6;background:#dedfd9;display:grid;place-items:center}
img{width:100%;max-height:100%;object-fit:contain}span{display:block;font-size:.83em;color:#445a53}a{color:inherit}
#grid{gap:2px;overflow:auto;padding:4px}#grid button{border:none;flex:1;min-width:4px;border-radius:1px;height:28px;padding:0}
.strict{background:#076657}.measured{background:#cc963d}.missing{background:#d4d6cf}.active{outline:2px solid #17241c;outline-offset:1px}
input{flex:1;min-width:45px;accent-color:#076657}nav{flex-wrap:wrap}output{min-width:85px}
#details,#eventInfo{white-space:pre-wrap;overflow-wrap:anywhere;font-variant-numeric:tabular-nums;padding:16px 0;border-block:1px solid #ccd1c8}
@media(max-width:760px){section{display:block}figure{margin-bottom:1rem}nav label{width:100%}body{font-size:14px}}
</style>
<small>UI CLONE SKILLS / DIAGNOSTIC ONLY</small><h1>Native frame comparison</h1>
<p id="summary"></p><p id="gaps"></p><p id="overlap"></p>
<nav><label>Clock <select id="clock"><option value="navigation">Navigation</option><option value="ready">Readiness</option></select></label>
<button id="prev" aria-label="Previous sample">←</button><input type="range" id="time" min="0" aria-label="Time sample">
<button id="next" aria-label="Next sample">→</button><output id="instant"></output></nav>
<div id="grid"></div><span>Green within 8 ms · Gold measured outside 8 ms · Gray unmeasured</span>
<section>${['Reference', 'Implementation', 'Repeat'].map((label) => `<figure><b>${label}</b><div><img hidden alt="${label}"></div><figcaption><span></span></figcaption></figure>`).join('')}</section>
<p id="anchors"></p><p id="eventInfo" hidden></p><p id="details" aria-live="polite"></p>
<span>Coverage refers to the reference and implementation. Missing samples remain empty. Timing agreement and RGB equality are independent. Browser delivery can be sparse.</span>
<script>(${show.toString()})(${data})</script></html>`;
}
