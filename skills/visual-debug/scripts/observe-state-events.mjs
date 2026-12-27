import { randomUUID } from 'node:crypto';

/** Observe one drag from the start of this capture-phase pointerdown listener.
 * Event time and prior listener delay remain separate from the observation clock.
 * Baseline state is read synchronously at listener start, with readback cost kept.
 * State labels describe the selected state. They do not establish item identity.
 * Geometry belongs to one stable layer node and never proves clone fidelity.
 * The caller supplies an existing Playwright page and action, then owns the page.
 */
export async function observeStateEvents(page, options, action) {
  const allowed = ['selector', 'layerSelector', 'attribute', 'settleMs', 'maxDurationMs', 'maxSamples'];
  if (!options || typeof options !== 'object' || Array.isArray(options) ||
      Object.keys(options).some((k) => !allowed.includes(k)) || typeof action !== 'function')
    throw new TypeError('Expected observation options and an action callback');
  const { selector, layerSelector, attribute, settleMs = 250, maxDurationMs = 5000, maxSamples = 2000 } = options;
  if ([selector, layerSelector].some((s) => typeof s !== 'string' || !s.trim()) ||
      (attribute !== undefined && (typeof attribute !== 'string' || !attribute.trim())) ||
      !Number.isFinite(settleMs) || settleMs < 0 || settleMs > 10000 ||
      !Number.isFinite(maxDurationMs) || maxDurationMs <= settleMs || maxDurationMs > 30000 ||
      !Number.isInteger(maxSamples) || maxSamples < 2 || maxSamples > 10000)
    throw new TypeError('Invalid selector or bounded observation limits');
  const key = '__uiCloneState_' + randomUUID().replaceAll('-', '');
  await page.evaluate(({ key, selector, layerSelector, attribute, settleMs, maxDurationMs, maxSamples }) => (() => {
    const reasons = new Set(), observations = [];
    let stateNode, layerNode, start, release, pointerId, pointerEventMs, processingDelayMs, raf, deadline, stopped = false;
    let finishAt, finishResolve, releaseReadMs;
    const find = (css) => {
      const matches = document.querySelectorAll(css);
      if (matches.length !== 1) {
        reasons.add(matches.length ? 'ambiguous-target' : 'missing-target');
        return null;
      }
      return matches[0];
    };
    const visible = (node, rect) => {
      if ([rect.x, rect.y, rect.width, rect.height, rect.right, rect.bottom].some((v) => !Number.isFinite(v)))
        reasons.add('nonfinite-geometry');
      if (rect.width <= 0 || rect.height <= 0) { reasons.add('hidden-layer'); return; }
      let limits = { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
      for (let ancestor = node; ancestor; ancestor = ancestor.parentElement) {
        const style = getComputedStyle(ancestor);
        if (style.display === 'none' || (ancestor === node && style.visibility !== 'visible') || Number(style.opacity) === 0 ||
            ancestor.hidden || ancestor.getAttribute('aria-hidden') === 'true') reasons.add('hidden-layer');
        if (style.clipPath !== 'none' || style.maskImage !== 'none' || style.clip !== 'auto') reasons.add('unverified-clip');
        if (ancestor !== node) {
          const box = ancestor.getBoundingClientRect();
          if (style.transform !== 'none' && (style.overflowX !== 'visible' || style.overflowY !== 'visible'))
            reasons.add('unverified-transformed-clip');
          const left = box.left + ancestor.clientLeft, top = box.top + ancestor.clientTop;
          if (style.overflowX !== 'visible') {
            limits.left = Math.max(limits.left, left);
            limits.right = Math.min(limits.right, left + ancestor.clientWidth);
          }
          if (style.overflowY !== 'visible') {
            limits.top = Math.max(limits.top, top);
            limits.bottom = Math.min(limits.bottom, top + ancestor.clientHeight);
          }
        }
      }
      if (rect.left < limits.left || rect.top < limits.top || rect.right > limits.right || rect.bottom > limits.bottom)
        reasons.add('clipped-layer');
    };
    const read = () => {
      const target = find(selector), layer = find(layerSelector);
      if (!target || !layer) return;
      if (stateNode && (stateNode !== target || layerNode !== layer)) reasons.add('node-replaced');
      stateNode ??= target;
      layerNode ??= layer;
      const state = attribute === undefined ? target.textContent?.trim() : target.getAttribute(attribute);
      if (typeof state !== 'string' || !state.trim()) { reasons.add('missing-state'); return; }
      const rect = layer.getBoundingClientRect(), targetRect = target.getBoundingClientRect();
      visible(layer, rect);
      visible(target, targetRect);
      return { state, rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
        transform: getComputedStyle(layer).transform };
    };
    const stop = () => {
      stopped = true;
      cancelAnimationFrame(raf);
      clearTimeout(deadline);
      document.removeEventListener('pointerdown', down, true);
      document.removeEventListener('pointerup', up, true);
      document.removeEventListener('pointercancel', cancel, true);
      finishResolve?.();
    };
    const sample = (zero = false) => {
      if (observations.length >= maxSamples) { reasons.add('sample-overflow'); stop(); return; }
      if (performance.now() - start >= maxDurationMs) { reasons.add('duration-overflow'); stop(); return; }
      const observation = read();
      const ms = zero ? 0 : performance.now() - start;
      if (observations.length && ms <= observations.at(-1).ms) reasons.add('duplicate-or-reversed-time');
      if (observation) observations.push({ ms, readbackMs: performance.now() - start, ...observation });
      if (performance.now() - start >= maxDurationMs) { reasons.add('duration-overflow'); stop(); }
    };
    const tick = () => {
      if (stopped) return;
      sample();
      if (finishAt !== undefined && observations.at(-1)?.ms >= finishAt) finishResolve?.();
      if (!stopped) raf = requestAnimationFrame(tick);
    };
    function down(event) {
      if (start !== undefined) { reasons.add('multiple-pointer-starts'); return; }
      if (!event.isTrusted) reasons.add('untrusted-pointer-start');
      start = performance.now();
      if (!Number.isFinite(event.timeStamp) || event.timeStamp < 0 || event.timeStamp > start)
        reasons.add('pointer-clock-unverified');
      pointerEventMs = event.timeStamp;
      processingDelayMs = reasons.has('pointer-clock-unverified') ? null : start - event.timeStamp;
      pointerId = event.pointerId;
      sample(true);
      if (!stopped) {
        raf = requestAnimationFrame(tick);
        deadline = setTimeout(() => { reasons.add('duration-overflow'); stop(); }, maxDurationMs);
      }
    }
    function up(event) {
      if (event.pointerId === pointerId && start !== undefined) {
        if (!event.isTrusted) reasons.add('untrusted-pointer-release');
        const received = performance.now();
        releaseReadMs = received - start;
        if (!Number.isFinite(event.timeStamp) || event.timeStamp < start || event.timeStamp > received)
          reasons.add('pointer-clock-unverified');
        release = (reasons.has('pointer-clock-unverified') ? received : event.timeStamp) - start;
      }
    }
    function cancel() { reasons.add('pointer-cancelled'); }
    read();
    document.addEventListener('pointerdown', down, true);
    document.addEventListener('pointerup', up, true);
    document.addEventListener('pointercancel', cancel, true);
    globalThis[key] = {
      stop,
      async finish() {
        if (start !== undefined && performance.now() - start >= maxDurationMs) reasons.add('duration-overflow');
        if (start === undefined) reasons.add('pointer-start-missing');
        else if (release === undefined) reasons.add('pointer-release-missing');
        else if (!stopped && !(observations.at(-1)?.ms >= releaseReadMs + settleMs))
          await new Promise((resolve) => { finishAt = releaseReadMs + settleMs; finishResolve = resolve; });
        stop();
        if (observations.length < 2) reasons.add('insufficient-observations');
        if (release !== undefined && !observations.some(row => row.ms > 0 && row.readbackMs < release))
          reasons.add('drag-interior-unobserved');
        if (releaseReadMs !== undefined && !(observations.at(-1)?.ms >= releaseReadMs + settleMs))
          reasons.add('settle-unobserved');
        const ready = reasons.size === 0;
        return { diagnosticOnly: true, acceptanceEligible: false, status: ready ? 'ready' : 'inconclusive',
          reasons: [...reasons], samples: ready ? observations.map(({ ms, state }) => ({ ms, state })) : [],
          observations, releaseMs: release ?? null, releaseReadMs: releaseReadMs ?? null,
          timingOrigin: 'pointerdown-listener-start', pointerEventMs: pointerEventMs ?? null,
          processingDelayMs: processingDelayMs ?? null,
          stateNodeStable: !!stateNode && !!layerNode && !reasons.has('node-replaced') && !reasons.has('missing-target'),
          limitations: ['state-label-is-not-item-identity', 'prior-pointer-handlers-may-have-run', 'unobserved-between-animation-frames', 'occlusion-unverified'] };
      },
    };
  })(), { key, selector, layerSelector, attribute, settleMs, maxDurationMs, maxSamples });
  try {
    await action();
    return await page.evaluate((key) => (async () => {
      const observer = globalThis[key];
      if (!observer) throw new Error('Observation context disappeared');
      return await observer.finish();
    })(), key);
  } finally {
    // Preserve a caller exception even if navigation also destroys cleanup context.
    await page.evaluate((key) => (() => {
      globalThis[key]?.stop();
      delete globalThis[key];
    })(), key).catch(() => {});
  }
}
