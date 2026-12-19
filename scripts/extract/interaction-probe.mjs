/** Diagnostic input evidence only; never certifies fidelity or changes page clocks/assets. */
export async function probeInteractions(page, {
  selector, reload = true, settleMs = 80, pauseMs = 180,
  wheelDelta = 120, fastWheelDelta = 240, burstCount = 3,
  reloadTimeoutMs = 15000, returnReadyMs = 1500,
} = {}) {
  const started = Date.now();
  const startUrl = page.url();
  const origin = new URL(startUrl).origin;
  if (!/^https?:/.test(startUrl)) throw new Error('An already-loaded HTTP(S) page is required');
  const clamp = (value, low, high) => Math.min(high, Math.max(low, Number(value) || low));
  settleMs = clamp(settleMs, 16, 180);
  pauseMs = clamp(pauseMs, 16, 350);
  returnReadyMs = clamp(returnReadyMs, 0, 5000);
  burstCount = Math.floor(clamp(burstCount, 1, 4));
  wheelDelta = clamp(wheelDelta, 1, 400);
  fastWheelDelta = clamp(fastWheelDelta, 1, 400);
  const key = `__interaction_probe_${Math.random().toString(36).slice(2)}`;
  let reloadMs = 0;
  const result = {schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
    startUrl, status: 'observed', issues: [], cycles: [], navigation: {blocked: []}};
  // Let Chromium load the document itself. Replaying a fetched HTML response
  // can lose the server address space and block local stylesheets and scripts.
  let session, mainFrame;
  const guard = async event => {
    const {requestId, frameId, request, responseStatusCode, responseHeaders} = event;
    let block = false;
    try {
      if (frameId === mainFrame) {
        const location = responseHeaders?.find(h => h.name.toLowerCase() === 'location');
        const redirect = [301, 302, 303, 307, 308].includes(responseStatusCode) && location;
        const target = new URL(redirect ? location.value : request.url, request.url);
        if (target.origin !== origin) {
          result.navigation.blocked.push(target.href);
          block = true;
        } else if (redirect || event.redirectedRequestId) {
          result.issues.push('Navigation redirect not followed during diagnostic: ' + target.href);
          block = true;
        }
      }
      if (block) await session.send('Fetch.failRequest', {requestId, errorReason: 'BlockedByClient'});
      else await session.send('Fetch.continueRequest', {requestId});
    } catch (error) {
      result.issues.push('Navigation inspection failed: ' + String(error.message ?? error));
      await session.send('Fetch.failRequest', {requestId, errorReason: 'Failed'}).catch(() => {});
    }
  };
  const failedResources = [];
  const recordFailure = (request, reason) => {
    const type = request.resourceType();
    if (!['stylesheet', 'script'].includes(type) || new URL(request.url()).origin !== origin) return;
    if (failedResources.length < 32) failedResources.push({type, reason});
  };
  const failed = request => recordFailure(request, request.failure()?.errorText ?? 'request failed');
  const rejected = response => {
    if (response.status() >= 400) recordFailure(response.request(), 'HTTP ' + response.status());
  };
  const safe = () => {
    if (page.isClosed()) throw new Error('Page closed during probe');
    if (new URL(page.url()).origin !== origin || result.navigation.blocked.length)
      throw new Error('External navigation blocked; probe stopped');
  };
  const install = () => page.evaluate(({key, selector}) => (() => {
    const events = [];
    const handler = event => {
      const subject = selector ? document.querySelector(selector) : null;
      const row = {type: event.type, at: performance.now(), trusted: event.isTrusted,
        onTarget: subject ? event.composedPath().includes(subject) : null,
        target: event.target instanceof Element ? event.target.tagName.toLowerCase() : null,
        deltaY: event.deltaY ?? null, defaultPrevented: event.defaultPrevented};
      events.push(row);
      if (events.length > 160) events.shift();
      setTimeout(() => {row.defaultPrevented = event.defaultPrevented}, 0);
    };
    const names = ['wheel', 'pointerover', 'pointerout', 'pointerenter', 'pointerleave', 'mouseover', 'mouseout'];
    names.forEach(name => document.addEventListener(name, handler, {capture: true, passive: true}));
    window[key] = {events, cleanup: () => names.forEach(name => document.removeEventListener(name, handler, true))};
  })(), {key, selector});
  const snapshot = () => page.evaluate(({selector, key}) => (() => {
    const target = selector ? document.querySelector(selector) : document.body;
    const identify = el => {
      const parts = [];
      for (let node = el; node && parts.length < 6; node = node.parentElement) {
        parts.unshift(`${node.tagName.toLowerCase()}${node.id ? '#' + node.id : ':' + ([...node.parentElement?.children ?? []].indexOf(node) + 1)}`);
        if (node.id) break;
      }
      return parts.join('>');
    };
    const rect = target?.getBoundingClientRect();
    const style = target ? getComputedStyle(target) : null;
    const owners = [{owner: 'window', x: scrollX, y: scrollY,
      maxY: Math.max(0, document.documentElement.scrollHeight - innerHeight)}];
    const nodes = document.querySelectorAll('*');
    for (let i = 0; i < Math.min(nodes.length, 6000) && owners.length < 25; i++) {
      const el = nodes[i];
      if (el === document.documentElement || el === document.body || el.scrollHeight <= el.clientHeight + 1) continue;
      const css = getComputedStyle(el);
      if (/auto|scroll|overlay/.test(css.overflowY)) owners.push({owner: identify(el), x: el.scrollLeft, y: el.scrollTop, maxY: el.scrollHeight - el.clientHeight});
    }
    const nav = performance.getEntriesByType('navigation')[0];
    return {at: performance.now(), url: location.href, viewport: {width: innerWidth, height: innerHeight},
      navigation: {type: nav?.type ?? null, timeOrigin: performance.timeOrigin,
        dcl: nav?.domContentLoadedEventEnd || null, load: nav?.loadEventEnd || null,
        x: scrollX, y: scrollY},
      target: target ? {found: true, rect: rect.toJSON(), hover: target.matches(':hover'),
        active: target.matches(':active'), className: target.getAttribute('class'),
        ariaExpanded: target.getAttribute('aria-expanded'), opacity: style.opacity,
        transform: style.transform, visibility: style.visibility, backgroundColor: style.backgroundColor} : {found: false},
      scrollOwners: owners,
      animations: document.getAnimations().slice(0, 24).map(a => ({playState: a.playState, currentTime: typeof a.currentTime === 'number' ? a.currentTime : null,
        progress: a.effect?.getComputedTiming().progress ?? null})),
      videos: [...document.querySelectorAll('video')].slice(0, 8).map(v => ({src: v.currentSrc, readyState: v.readyState, paused: v.paused, currentTime: v.currentTime, width: v.videoWidth, height: v.videoHeight})),
      gpuHints: [...document.querySelectorAll('canvas')].slice(0, 8).map(c => ({width: c.width, height: c.height, visible: c.getBoundingClientRect().width > 0 && c.getBoundingClientRect().height > 0})),
      events: [...(window[key]?.events ?? [])]};
  })(), {selector, key});
  const cleanup = async () => {
    if (!page.isClosed()) await page.evaluate(({key}) => (() => {window[key]?.cleanup(); delete window[key]})(), {key}).catch(() => {});
  };
  try {
    session = await page.context().newCDPSession(page);
    mainFrame = (await session.send('Page.getFrameTree')).frameTree.frame.id;
    session.on('Fetch.requestPaused', guard);
    await session.send('Fetch.enable', {patterns: [
      {resourceType: 'Document', requestStage: 'Request'},
      {resourceType: 'Document', requestStage: 'Response'},
    ]});
    result.navigation.transport = 'chromium-native';
    for (const name of reload ? ['initial', 'return'] : ['initial']) {
      safe();
      const controlled = await page.evaluate(() => (() => !!navigator.serviceWorker?.controller)());
      if (controlled) throw new Error('Service-worker controlled navigation cannot be safely probed');
      if (name === 'return') {
        await cleanup();
        page.on('requestfailed', failed);
        page.on('response', rejected);
        const reloadStarted = Date.now();
        const response = await page.reload({waitUntil: 'domcontentloaded', timeout: reloadTimeoutMs});
        if (!response?.ok()) throw new Error('Reload did not return a successful document');
        reloadMs += Date.now() - reloadStarted;
        safe();
      }
      await install();
      const cycle = {name, url: page.url(), steps: []};
      result.cycles.push(cycle);
      let initial = await snapshot();
      cycle.navigation = initial.navigation;
      if (name === 'return' && initial.navigation.type !== 'reload')
        throw new Error('Unexpected navigation type on reload');
      if (selector) {
        const state = ({target, viewport}) => {
          if (!target.found) return 'missing';
          const r = target.rect;
          return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < viewport.height
            && r.right > 0 && r.left < viewport.width && target.visibility === 'visible'
            && Number(target.opacity) > 0 ? 'visible' : 'hidden';
        };
        // Retain the first observation. Never scroll, change targets or seek an
        // animation to make an offscreen control available after a reload.
        const ready = cycle.readiness = {first: state(initial), last: state(initial),
          firstAt: initial.at, lastAt: initial.at,
          budgetMs: name === 'return' ? returnReadyMs : 0, elapsedMs: 0, samples: 1};
        const began = performance.now();
        while (ready.last !== 'visible' && ready.elapsedMs < ready.budgetMs) {
          await page.waitForTimeout(Math.min(50, ready.budgetMs - ready.elapsedMs));
          safe();
          initial = await snapshot();
          if (initial.navigation.timeOrigin !== cycle.navigation.timeOrigin)
            throw new Error('Navigation changed during return wait');
          ready.lastAt = initial.at;
          ready.elapsedMs = performance.now() - began;
          ready.last = state(initial);
          ready.samples++;
        }
        if (ready.last === 'missing') throw new Error(`Selector not found: ${selector}`);
        if (ready.last !== 'visible') throw new Error(`Selector is not visible: ${selector}`);
        if (ready.elapsedMs > ready.budgetMs) throw new Error('Selector appeared after the return deadline');
      }
      const viewport = initial.viewport;
      const rect = initial.target.rect;
      const point = selector ? {x: Math.max(1, Math.min(viewport.width - 2, rect.x + rect.width / 2)), y: Math.max(1, Math.min(viewport.height - 2, rect.y + rect.height / 2))}
        : {x: viewport.width / 2, y: viewport.height / 2};
      const corners = [{x: 1, y: 1}, {x: viewport.width - 2, y: 1}, {x: 1, y: viewport.height - 2}, {x: viewport.width - 2, y: viewport.height - 2}];
      const outside = corners.find(p => !rect || p.x < rect.left || p.x > rect.right || p.y < rect.top || p.y > rect.bottom) ?? corners[0];
      const step = async (name, action, run, wait = settleMs) => {
        safe();
        const before = await snapshot();
        const began = Date.now();
        await run();
        safe();
        const immediate = await snapshot();
        await page.waitForTimeout(wait);
        safe();
        const after = await snapshot();
        if ([before, immediate, after].some(s => s.navigation.timeOrigin !== cycle.navigation.timeOrigin))
          throw new Error('Navigation changed during interaction');
        const delivered = after.events.filter(e => e.at > before.at);
        const changedOwners = after.scrollOwners.filter(owner => {
          const previous = before.scrollOwners.find(p => p.owner === owner.owner);
          return previous && (owner.y !== previous.y || owner.x !== previous.x);
        }).map(owner => owner.owner);
        const issues = [];
        if (name === 'hover-in' && selector && (!after.target.hover ||
            !delivered.some(e => e.trusted && e.type === 'pointerover' && e.onTarget))) {
          issues.push('No confirmed pointer entry on the intended target');
        }
        if (name === 'hover-leave' && selector && after.target.hover)
          issues.push('No reachable non-hover point; leave unconfirmed');
        if (issues.length) {
          result.status = 'incomplete';
          result.issues.push(...issues);
        }
        cycle.steps.push({name, action, before, after, samples: [immediate, after],
          eventDelivery: delivered, scrollOwnersChanged: changedOwners,
          timingMs: Date.now() - began, issues});
      };
      // A known starting pointer position prevents a prior caller hover from suppressing enter delivery.
      await page.mouse.move(outside.x, outside.y);
      await step('hover-in', {type: 'move', point}, () => page.mouse.move(point.x, point.y));
      await step('hover-leave', {type: 'move', point: outside}, () => page.mouse.move(outside.x, outside.y));
      await page.mouse.move(point.x, point.y);
      await step('wheel-short', {type: 'wheel', deltaY: wheelDelta, count: 1}, () => page.mouse.wheel(0, wheelDelta));
      await step('wheel-fast', {type: 'wheel', deltaY: fastWheelDelta, count: burstCount}, async () => {
        for (let i = 0; i < burstCount; i++) await page.mouse.wheel(0, fastWheelDelta);
      });
      await step('pause', {type: 'pause', durationMs: pauseMs}, async () => {}, pauseMs);
      await step('wheel-reverse', {type: 'wheel', deltaY: -wheelDelta, count: 1}, () => page.mouse.wheel(0, -wheelDelta));
      await cleanup();
    }
  } catch (error) {
    result.status = 'incomplete';
    result.issues.push(String(error.message ?? error));
  } finally {
    await cleanup();
    page.off('requestfailed', failed);
    page.off('response', rejected);
    result.navigation.failedResources = failedResources;
    if (failedResources.length) result.issues.push('Same-origin stylesheet or script failed during reload');
    if (result.issues.length || result.navigation.blocked.length) result.status = 'incomplete';
    if (session) await session.detach().catch(() => {});
  }
  result.durationMs = Date.now() - started;
  result.reloadMs = reloadMs;
  result.interactionDurationMs = result.durationMs - reloadMs;
  result.options = {selector: selector ?? null, reload, returnReadyMs, settleMs, pauseMs, wheelDelta, fastWheelDelta, burstCount};
  return result;
}
