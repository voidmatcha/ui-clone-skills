// Pre-navigation evidence for overlays that disappear before settled recon.
// Observe native/CSS/rAF loaders without depending on an animation library.
(() => {
  const records = new Map();
  const postExitStates = new Map();
  const started = performance.now();
  let stopped = false;
  let finalRecord = null;
  let dirty = true;
  let scanLimited = false;
  const stamp = () => performance.now() - started;
  const visibleArea = r => Math.max(0, Math.min(innerWidth, r.right) - Math.max(0, r.left)) *
    Math.max(0, Math.min(innerHeight, r.bottom) - Math.max(0, r.top));
  function selectorOf(el) {
    if (el.id) return '#' + CSS.escape(el.id);
    if (el.classList.length) return el.tagName.toLowerCase() +
      [...el.classList].map(name => '.' + CSS.escape(name)).join('');
    // A bare tag cannot identify an anonymous overlay after it disappears.
    const parts = [];
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      let nth = 1;
      for (let sibling = node.previousElementSibling; sibling; sibling = sibling.previousElementSibling) {
        if (sibling.tagName === node.tagName) nth++;
      }
      parts.unshift(node.tagName.toLowerCase() + ':nth-of-type(' + nth + ')');
    }
    return parts.join(' > ');
  }
  function identityOf(el) {
    // Exclude text, inline styles, progress values, and animation state.
    const attributes = {};
    for (const name of ['role', 'type', 'name']) {
      const value = el.getAttribute && el.getAttribute(name);
      if (value) attributes[name] = value;
    }
    const children = Array.from(el.children || []).slice(0, 32);
    return { schemaVersion: 1, tag: el.tagName.toLowerCase(), id: el.id || '',
      classes: Array.from(el.classList).sort(), attributes,
      childTags: children.map(child => child.tagName.toLowerCase()),
      truncated: (el.children || []).length > 32 };
  }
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
  // Keep callback order and sampled geometry separate. Neither implies causality.
  const timeline = {
    schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
    sampleIntervalMs: 100, sampling: 'periodic-and-insertion-rAF', coordinateSpace: 'document',
    limits: { nodes: 128, insertions: 256, geometryChanges: 256, milestones: 32,
      layoutShifts: 64, selectorCharacters: 512, mutationCandidatesPerBatch: 256 },
    nodes: [], insertions: [], geometryChanges: [], milestones: [], layoutShifts: [],
    truncated: [], layoutShiftStatus: 'unsupported',
  };
  const tracked = new Map();
  let sequence = 0, timelineFrame = 0;
  const cap = (key, row) => {
    if (timeline[key].length < timeline.limits[key]) timeline[key].push(row);
    else if (!timeline.truncated.includes(key)) timeline.truncated.push(key);
  };
  const describe = node => {
    const el = node.nodeType === 1 ? node : node.parentElement;
    if (!el) return { selector: null, nodeType: node.nodeType };
    const value = selectorOf(el);
    return { selector: value.slice(0, timeline.limits.selectorCharacters),
      selectorTruncated: value.length > timeline.limits.selectorCharacters,
      tag: el.tagName.toLowerCase(), nodeType: node.nodeType };
  };
  const milestone = (kind, details = {}) => cap('milestones', { sequence: ++sequence,
    observedMs: stamp(), kind, ...details });
  const candidate = el => el && el.nodeType === 1 &&
    /^(MAIN|HEADER|NAV|FOOTER|SECTION|ARTICLE|ASIDE|FIGURE|IMG|SVG|CANVAS|VIDEO)$/i.test(el.tagName);
  function added(el, batch) {
    if (!candidate(el) || tracked.has(el)) return;
    if (tracked.size >= timeline.limits.nodes) {
      if (!timeline.truncated.includes('nodes')) timeline.truncated.push('nodes');
      return;
    }
    const index = timeline.nodes.length;
    const record = { nodeIndex: index, ...describe(el), firstObservedMs: stamp(),
      firstObservedSequence: ++sequence, lastObservedMs: stamp(), removedMs: null };
    timeline.nodes.push(record);
    tracked.set(el, { record, geometry: null });
    cap('insertions', { nodeIndex: index, sequence, observedMs: stamp(), batch });
  }
  function observeAdded(mutations = []) {
    let inspected = 0;
    const batch = ++sequence;
    for (const mutation of mutations) for (const root of mutation.addedNodes || []) {
      if (root.nodeType !== 1) continue;
      added(root, batch);
      // Parser callbacks also report descendants. This bounded path covers innerHTML inserts.
      if (typeof root.querySelectorAll !== 'function') continue;
      for (const child of root.querySelectorAll('main,header,nav,footer,section,article,aside,figure,img,svg,canvas,video')) {
        if (++inspected > timeline.limits.mutationCandidatesPerBatch) {
          if (!timeline.truncated.includes('mutationCandidates')) timeline.truncated.push('mutationCandidates');
          return;
        }
        added(child, batch);
      }
    }
  }
  let fontStatus = null;
  function sampleTimeline() {
    if (document.fonts && document.fonts.status !== fontStatus) {
      fontStatus = document.fonts.status; milestone('font-status', { status: fontStatus });
    }
    for (const [el, state] of tracked) {
      const { record } = state;
      if (!el.isConnected) {
        if (record.removedMs === null) record.removedMs = stamp();
        continue;
      }
      if (el.tagName.toUpperCase() === 'IMG' && el.complete && el.naturalWidth && !record.imageReady) {
        record.imageReady = { observedMs: stamp(), naturalWidth: el.naturalWidth,
          naturalHeight: el.naturalHeight, currentSrc: (el.currentSrc || el.src || '').slice(0, 512),
          sourceTruncated: (el.currentSrc || el.src || '').length > 512 };
      }
      const rect = el.getBoundingClientRect();
      const geometry = { x: Math.round((rect.left + (globalThis.scrollX || 0)) * 1000) / 1000,
        y: Math.round((rect.top + (globalThis.scrollY || 0)) * 1000) / 1000,
        width: Math.round(rect.width * 1000) / 1000,
        height: Math.round(rect.height * 1000) / 1000 };
      // A periodic sample and the insertion rAF can share a clock tick.
      // Preserve their order independently of the browser's timer resolution.
      const observedMs = stamp(), sampleSequence = ++sequence;
      record.lastObservedMs = observedMs;
      if (!state.geometry) record.initialGeometry = geometry;
      else if (Object.keys(geometry).some(key => geometry[key] !== state.geometry[key])) {
        cap('geometryChanges', { nodeIndex: record.nodeIndex, sequence: sampleSequence,
          observedMs, previousSampleMs: state.sampleMs, previousSampleSequence: state.sampleSequence,
          timingResolved: observedMs > state.sampleMs,
          before: state.geometry, after: geometry });
      }
      state.geometry = geometry; state.sampleMs = observedMs; state.sampleSequence = sampleSequence;
      record.finalGeometry = geometry;
    }
  }
  let shiftObserver = null;
  if (typeof PerformanceObserver === 'function' &&
      PerformanceObserver.supportedEntryTypes?.includes('layout-shift')) {
    try {
      shiftObserver = new PerformanceObserver(list => {
        for (const entry of list.getEntries()) cap('layoutShifts', {
          sequence: ++sequence, observedMs: stamp(), startMs: entry.startTime - started,
          value: entry.value, hadRecentInput: entry.hadRecentInput,
          sources: (entry.sources || []).slice(0, 5).map(source => ({
            ...(source.node ? describe(source.node) : { selector: null }),
            previousRect: source.previousRect?.toJSON(), currentRect: source.currentRect?.toJSON(),
          })), sourcesTruncated: (entry.sources || []).length > 5,
        });
      });
      shiftObserver.observe({ type: 'layout-shift', buffered: true });
      timeline.layoutShiftStatus = 'observing';
    } catch (error) { timeline.layoutShiftStatus = 'unavailable'; }
  }
  const listeners = [];
  const listen = (target, kind, event) => {
    if (typeof target?.addEventListener !== 'function') return;
    const callback = () => milestone(kind);
    target.addEventListener(event, callback, { once: true });
    listeners.push(() => target.removeEventListener(event, callback));
  };
  milestone('probe-start', { readyState: document.readyState || 'unknown' });
  listen(document, 'dom-content-loaded', 'DOMContentLoaded');
  listen(globalThis, 'window-load', 'load');
  if (document.fonts?.ready?.then) document.fonts.ready.then(() => {
    if (!stopped) milestone('fonts-ready', { status: document.fonts.status });
  });
  function visibilityOf(el) {
    // Detached nodes can reject style/layout reads. Keep the original visibility rules.
    if (!el.isConnected) return { visible: false, reason: 'detached' };
    const cs = getComputedStyle(el);
    if (cs.display === 'none') return { visible: false, reason: 'display' };
    if (cs.visibility === 'hidden') return { visible: false, reason: 'visibility' };
    if (Number(cs.opacity) <= 0) return { visible: false, reason: 'opacity' };
    if (visibleArea(el.getBoundingClientRect()) <= 0) return { visible: false, reason: 'viewport' };
    return { visible: true, reason: 'visible' };
  }
  function samplePostExit(el, row, state, ms) {
    if (!row.postExit) row.postExit = {
      schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
      events: [], truncated: false, visibleAtStop: false,
      firstReturnMs: null, lastReturnMs: null, returnCount: 0,
      lastSampleMs: ms, maxGapMs: 0, visibleSamples: 0,
    };
    const evidence = row.postExit;
    evidence.maxGapMs = Math.max(evidence.maxGapMs, ms - evidence.lastSampleMs);
    evidence.lastSampleMs = ms;
    if (state.visible) {
      evidence.visibleSamples++;
      if (!evidence.visibleAtStop) {
        if (evidence.firstReturnMs === null) evidence.firstReturnMs = ms;
        evidence.lastReturnMs = ms;
        evidence.returnCount++;
      }
    } else evidence.visibleSamples = 0;
    const previous = postExitStates.get(el);
    if (!previous || previous.visible !== state.visible || previous.reason !== state.reason) {
      if (evidence.events.length < 12) evidence.events.push({ ms, ...state });
      else evidence.truncated = true;
    }
    postExitStates.set(el, state);
    evidence.visibleAtStop = state.visible;
  }
  function sample() {
    if (stopped || !document.documentElement) return;
    sampleTimeline();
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
        selector: selectorOf(el),
        identity: identityOf(el),
        firstSeenMs: stamp(), lastSeenMs: stamp(), exitMs: null,
        initialStyle: { opacity: cs.opacity, transform: cs.transform, zIndex: cs.zIndex,
          pointerEvents: cs.pointerEvents },
        bbox: { x: r.left, y: r.top, width: r.right - r.left, height: r.bottom - r.top },
        ...snapshot(el), markupSampleMs: stamp(), markupSamples: 1, markupDirty: false,
      });
    }
    for (const [el, row] of records) {
      const state = visibilityOf(el);
      if (row.exitMs !== null) { samplePostExit(el, row, state, stamp()); continue; }
      if (!state.visible) {
        row.exitMs = stamp();
        samplePostExit(el, row, state, row.exitMs);
      }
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
  const observer = new MutationObserver(mutations => {
    dirty = true;
    const before = tracked.size;
    observeAdded(mutations);
    if (tracked.size > before && !timelineFrame && typeof requestAnimationFrame === 'function') {
      timelineFrame = requestAnimationFrame(() => { timelineFrame = 0; if (!stopped) sampleTimeline(); });
    }
  });
  observer.observe(document, { childList: true, subtree: true });
  const stop = (selfStopped = false) => {
    if (finalRecord) return finalRecord;
    sample(); stopped = true; clearInterval(timer); observer.disconnect();
    shiftObserver?.disconnect(); listeners.forEach(remove => remove());
    if (timelineFrame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(timelineFrame);
    timeline.observedUntilMs = stamp(); timeline.selfStopped = selfStopped;
    if (timeline.layoutShiftStatus === 'observing') timeline.layoutShiftStatus = 'captured';
    const stoppedAtMs = stamp();
    const overlays = [...records.values()];
    finalRecord = { schemaVersion: 1, observedUntilMs: stoppedAtMs, stoppedAtMs,
      selfStopped, scanLimited, lifecycleTimeline: timeline, hasTransientOverlay: overlays.some(row => row.exitMs !== null), overlays };
    return finalRecord;
  };
  globalThis.__uiCloneLoadLifecycle = { stop: () => stop() };
  setTimeout(() => { if (!stopped) stop(true); }, 15000);
})();
