/** Passive diagnostic. Geometry reads add work and do not prove pixel exposure or decode. */
export function installHeroReadiness({ token }) {
  return (() => {
    if (window !== window.top) return;
    const report = window[token + 'readiness'] = {
      schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
      clock: 'performance.now', startedAt: performance.now(), dclAt: null, loadAt: null,
      stoppedAt: null, stopReason: null, fontEvents: [], media: [], truncated: false,
      assetTiming: { supported: false, limit: 512, truncated: false, omitted: 0, entries: [] },
      decodeObserved: false, issues: [],
    };
    const ids = new WeakMap(), states = new WeakMap();
    const cleanup = [];
    let timer, deadline, stopped = false, serial = 0, fontRound = 0;
    function listen(target, type, callback) {
      target.addEventListener(type, callback, true);
      cleanup.push(() => target.removeEventListener(type, callback, true));
    }
    // CSS masks and preloads created with new Image() can release a paused
    // intro without any visible <img>. Keep resource IDs local to this visit.
    const timing = report.assetTiming;
    const resources = new Map();
    function recordAssets(rows) {
      for (const { name, initiatorType, startTime, responseEnd } of rows) {
        if (!['css', 'img', 'image'].includes(initiatorType) || !/^https?:/i.test(name)) continue;
        if (timing.entries.length >= timing.limit) {
          timing.truncated = true;
          timing.omitted++;
          continue;
        }
        if (!resources.has(name)) resources.set(name, resources.size + 1);
        timing.entries.push({ resourceId: resources.get(name), initiatorType, startTime, responseEnd });
      }
    }
    if (typeof PerformanceObserver === 'function' &&
        PerformanceObserver.supportedEntryTypes?.includes('resource')) {
      try {
        const observer = new PerformanceObserver(list => {
          if (!stopped) recordAssets(list.getEntries());
        });
        observer.observe({ type: 'resource', buffered: true });
        timing.supported = true;
        cleanup.push(() => {
          recordAssets(observer.takeRecords());
          observer.disconnect();
          resources.clear();
        });
      } catch { timing.supported = false; }
    }
    function fontEvent(type, round = fontRound) {
      if (window[token]?.done) return stop('capture-complete');
      if (stopped) return;
      if (report.fontEvents.length >= 80) { report.truncated = true; return; }
      report.fontEvents.push({ type, round, at: performance.now(), status: document.fonts.status });
    }
    function fontsReady() {
      const round = ++fontRound;
      document.fonts.ready.then(() => fontEvent('ready', round), () => fontEvent('ready-error', round));
    }
    function stop(reason) {
      if (stopped) return;
      stopped = true;
      report.stoppedAt = performance.now();
      report.stopReason = reason;
      clearTimeout(timer);
      clearTimeout(deadline);
      for (const remove of cleanup) remove();
    }
    function viewport(el) {
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0 || r.bottom <= 0 || r.right <= 0 ||
          r.top >= innerHeight || r.left >= innerWidth) return false;
      for (let ancestor = el; ancestor; ancestor = ancestor.parentElement) {
        const css = getComputedStyle(ancestor);
        if ((ancestor === el && css.visibility !== 'visible') || css.display === 'none' || Number(css.opacity) === 0) return false;
      }
      return true;
    }
    function resource(url) {
      if (!url || !/^https?:/i.test(url)) return null;
      const rows = performance.getEntriesByName(url, 'resource');
      const row = rows.at(-1);
      if (!row) return null;
      return {
        startTime: row.startTime, responseEnd: row.responseEnd, duration: row.duration,
        transferSize: row.transferSize, encodedBodySize: row.encodedBodySize,
      };
    }
    function observe(el, event = null) {
      if (!(el instanceof HTMLImageElement || el instanceof HTMLVideoElement)) return;
      const visible = viewport(el);
      if (!ids.has(el)) {
        if (!visible) return;
        if (report.media.length >= 24) { report.truncated = true; return; }
        const item = {
          id: ++serial, tag: el.localName, firstObservedAt: performance.now(), firstViewportAt: null,
          firstObservedReady: null, readyAt: null, errorAt: null, resource: null,
          sourceChanges: 0, observations: [], decodeObserved: false,
        };
        ids.set(el, item);
        states.set(el, { source: el.currentSrc || el.src, signature: '' });
        report.media.push(item);
      }
      const item = ids.get(el), state = states.get(el), at = performance.now();
      const source = el.currentSrc || el.src;
      if (source !== state.source) {
        item.sourceChanges++;
        item.readyAt = null;
        item.errorAt = null;
        item.resource = null;
        state.source = source;
      }
      const image = el instanceof HTMLImageElement;
      const ready = image ? el.complete && el.naturalWidth > 0 : el.readyState >= 2;
      const failed = image ? el.complete && !!source && el.naturalWidth === 0 : !!el.error;
      item.firstObservedReady ??= ready;
      if (visible) item.firstViewportAt ??= at;
      if (ready) item.readyAt ??= at;
      if (failed || event === 'error') item.errorAt ??= at;
      item.resource = resource(source) ?? item.resource;
      const signature = [visible, ready, failed, image ? 0 : el.readyState, item.sourceChanges].join('/');
      if (signature !== state.signature || event) {
        if (item.observations.length < 32) item.observations.push({
          at, event, viewport: visible, ready, failed, sourceVersion: item.sourceChanges,
          readyState: image ? null : el.readyState,
          playbackTime: image ? null : el.currentTime,
        });
        else report.truncated = true;
        state.signature = signature;
      }
    }
    function poll() {
      if (stopped) return;
      if (window[token]?.done) return stop('capture-complete');
      try {
        const elements = document.querySelectorAll('img,video');
        // A large gallery should not turn this diagnostic into a layout benchmark.
        if (elements.length > 128) report.truncated = true;
        for (let i = 0; i < Math.min(128, elements.length); i++) observe(elements[i]);
      } catch (error) {
        report.issues.push(String(error).slice(0, 160));
        return stop('probe-error');
      }
      timer = setTimeout(poll, 100);
    }
    function dcl() {
      if (report.dclAt !== null) return;
      clearTimeout(timer);
      report.dclAt = performance.now();
      deadline = setTimeout(() => stop('duration-limit'), 15000);
      poll();
    }
    listen(document, 'DOMContentLoaded', dcl);
    listen(window, 'load', event => { if (event.target === document) report.loadAt = performance.now(); });
    for (const type of ['load', 'loadedmetadata', 'loadeddata', 'canplay', 'error'])
      listen(document, type, event => {
        if (window[token]?.done) return stop('capture-complete');
        if (stopped) return;
        try { observe(event.target, type); }
        catch (error) { report.issues.push(String(error).slice(0, 160)); stop('probe-error'); }
      });
    if (document.fonts) {
      fontEvent('initial');
      fontsReady();
      listen(document.fonts, 'loading', () => { fontEvent('loading'); fontsReady(); });
      listen(document.fonts, 'loadingdone', () => fontEvent('loadingdone'));
      listen(document.fonts, 'loadingerror', () => fontEvent('loadingerror'));
    }
    if (document.readyState !== 'loading') dcl();
    else poll();
  })();
}
