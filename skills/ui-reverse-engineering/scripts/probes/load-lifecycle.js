// Pre-navigation evidence for overlays that disappear before settled recon.
// Observe native/CSS/rAF loaders without depending on an animation library.
(() => {
  const records = new Map();
  const started = performance.now();
  let stopped = false;
  let finalRecord = null;
  let dirty = true;
  let scanLimited = false;
  const stamp = () => Math.round(performance.now() - started);
  const visibleArea = r => Math.max(0, Math.min(innerWidth, r.right) - Math.max(0, r.left)) *
    Math.max(0, Math.min(innerHeight, r.bottom) - Math.max(0, r.top));
  function snapshot(root) {
    let nodes = 0, size = 0, truncated = false;
    const escape = value => String(value).replace(/[&"<>]/g, char =>
      ({'&':'&amp;', '"':'&quot;', '<':'&lt;', '>':'&gt;'}[char]));
    function emit(node) {
      if (++nodes > 512 || size >= 65536) { truncated = true; return ''; }
      if (node.nodeType === 3) {
        const value = node.textContent || '';
        const text = escape(value.slice(0, Math.max(0, 65536 - size)));
        if (text.length + size > 65536 || value.length > text.length) truncated = true;
        size += text.length; return text;
      }
      if (node.nodeType !== 1 || node.tagName.toLowerCase() === 'script') return '';
      const tag = node.tagName.toLowerCase();
      let html = '<' + tag;
      for (const attr of node.attributes) {
        if (size + html.length + attr.value.length > 65536) { truncated = true; break; }
        html += ' ' + attr.name + '="' + escape(attr.value) + '"';
      }
      html += '>'; size += html.length;
      for (const child of node.childNodes) {
        html += emit(child);
        if (nodes >= 512 || size >= 65536) { truncated = true; break; }
      }
      html += '</' + tag + '>'; size += tag.length + 3;
      return html;
    }
    const html = emit(root);
    return { markup: html.slice(0, 65536), markupTruncated: truncated || html.length > 65536 };
  }
  function sample() {
    if (stopped || !document.documentElement) return;
    const treeChanged = dirty;
    dirty = false;
    const walker = document.body && document.createTreeWalker(document.body, 1);
    let scanned = 0;
    for (let el = treeChanged && walker ? walker.nextNode() : null; el; el = walker.nextNode()) {
      if (++scanned > 1200 || records.size >= 24) { scanLimited = true; break; }
      if (records.has(el)) continue;
      const cs = getComputedStyle(el);
      if (!['fixed', 'absolute'].includes(cs.position) || cs.display === 'none' ||
          cs.visibility === 'hidden' || Number(cs.opacity) <= 0) continue;
      const r = el.getBoundingClientRect();
      const area = visibleArea(r);
      if (area < innerWidth * innerHeight * 0.9) continue;
      records.set(el, {
        selector: el.id ? '#' + CSS.escape(el.id) : el.tagName.toLowerCase() +
          [...el.classList].map(name => '.' + CSS.escape(name)).join(''),
        firstSeenMs: stamp(), lastSeenMs: stamp(), exitMs: null,
        initialStyle: { opacity: cs.opacity, transform: cs.transform, zIndex: cs.zIndex,
          pointerEvents: cs.pointerEvents },
        bbox: { x: r.left, y: r.top, width: r.right - r.left, height: r.bottom - r.top },
        ...snapshot(el), markupSampleMs: stamp(), markupSamples: 1, markupDirty: false,
      });
    }
    for (const [el, row] of records) {
      if (row.exitMs !== null) continue;
      const cs = getComputedStyle(el);
      if (!el.isConnected || cs.display === 'none' || cs.visibility === 'hidden' ||
          Number(cs.opacity) <= 0 || visibleArea(el.getBoundingClientRect()) <= 0) row.exitMs = stamp();
      else {
        row.lastSeenMs = stamp();
        if (treeChanged) row.markupDirty = true;
        if (row.markupDirty && row.markupSamples < 3 && stamp() - row.markupSampleMs >= 250) {
          Object.assign(row, snapshot(el)); row.markupSampleMs = stamp(); row.markupSamples++;
          row.markupDirty = false;
        }
      }
    }
  }
  const timer = setInterval(sample, 100);
  // Coalesce parser mutations; never force layout in each mutation callback.
  const observer = new MutationObserver(() => { dirty = true; });
  observer.observe(document, { childList: true, subtree: true });
  const stop = (selfStopped = false) => {
    if (finalRecord) return finalRecord;
    sample(); stopped = true; clearInterval(timer); observer.disconnect();
    const stoppedAtMs = stamp();
    const overlays = [...records.values()];
    finalRecord = { schemaVersion: 1, observedUntilMs: stoppedAtMs, stoppedAtMs,
      selfStopped, scanLimited, hasTransientOverlay: overlays.some(row => row.exitMs !== null), overlays };
    return finalRecord;
  };
  globalThis.__uiCloneLoadLifecycle = { stop: () => stop() };
  setTimeout(() => { if (!stopped) stop(true); }, 15000);
})();
