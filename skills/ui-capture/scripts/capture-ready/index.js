// This function runs in the inspected page. Keep it self-contained.
function sample(selector) {
  return (() => {
    const sampledAtMs = performance.now();
    const blockers = new Set(),
      unknowns = new Set();
    const result = (metrics = null) => ({
      sampledAtMs,
      status: blockers.size ? 'blocked' : unknowns.size ? 'inconclusive' : 'clear',
      reasons: [...blockers, ...unknowns],
      metrics,
    });
    let matches;
    try {
      matches = document.querySelectorAll(selector);
    } catch {
      unknowns.add('invalid-selector');
      return result();
    }
    if (matches.length !== 1) {
      unknowns.add(matches.length ? 'ambiguous-target' : 'missing-target');
      return result();
    }
    const el = matches[0],
      rect = el.getBoundingClientRect();
    if (document.hidden) blockers.add('document-hidden');
    if (document.readyState === 'loading') blockers.add('document-loading');
    if (!document.fonts) unknowns.add('fonts-unavailable');
    else if (document.fonts.status === 'loading') blockers.add('fonts-loading');
    if (!rect.width || !rect.height) blockers.add('empty-geometry');
    else if (rect.right <= 0 || rect.bottom <= 0 || rect.left >= innerWidth || rect.top >= innerHeight)
      blockers.add('outside-viewport');
    if (getComputedStyle(el).visibility !== 'visible') blockers.add('hidden-target');

    // A nonempty DOMRect can still be completely behind a scrollport edge.
    // Intersect rectangular clips in viewport coordinates, one axis at a time.
    const clipped = (element, rect = element.getBoundingClientRect()) => {
      if (!rect.width || !rect.height) return false;
      // When the target is already outside the viewport, test its ancestor
      // clips independently so one cause neither implies nor hides the other.
      let { left, top, right, bottom } = rect;
      if (element !== el || !blockers.has('outside-viewport')) {
        left = Math.max(0, left);
        top = Math.max(0, top);
        right = Math.min(innerWidth, right);
        bottom = Math.min(innerHeight, bottom);
      }
      let skipUntil = null;
      const clip = (node, css) => {
        if (css.display === 'contents' || css.display === 'inline') return;
        if (css.overflowX === 'visible' && css.overflowY === 'visible') return;
        if (node === document.documentElement || node === document.body) return;
        const box = node.getBoundingClientRect();
        const sx = node.offsetWidth ? box.width / node.offsetWidth : 1;
        const sy = node.offsetHeight ? box.height / node.offsetHeight : 1;
        const x = box.left + node.clientLeft * sx,
          y = box.top + node.clientTop * sy;
        // A positive clip margin can paint beyond the padding edge.
        const margin = Number.parseFloat(css.overflowClipMargin) || 0;
        if (css.overflowX !== 'visible') {
          const pad = css.overflowX === 'clip' ? margin * sx : 0;
          left = Math.max(left, x - pad);
          right = Math.min(right, x + node.clientWidth * sx + pad);
        }
        if (css.overflowY !== 'visible') {
          const pad = css.overflowY === 'clip' ? margin * sy : 0;
          top = Math.max(top, y - pad);
          bottom = Math.min(bottom, y + node.clientHeight * sy + pad);
        }
      };
      let depth = 0;
      for (let node = element; node; node = node.parentElement) {
        if (++depth > 128) {
          unknowns.add('ancestor-limit');
          return false;
        }
        // Absolute and fixed descendants escape clips up to their containing block.
        if (node === skipUntil) skipUntil = null;
        if (skipUntil) continue;
        const css = getComputedStyle(node);
        if (node !== element) clip(node, css);
        if (right <= left || bottom <= top) return true;
        if (css.position === 'absolute' || css.position === 'fixed')
          skipUntil = node.offsetParent || document.documentElement;
      }
      return false;
    };
    if (clipped(el, rect)) blockers.add('clipped-target');
    const animations = new Set();
    let depth = 0;
    for (let node = el; node; node = node.parentElement) {
      if (++depth > 128) {
        unknowns.add('ancestor-limit');
        break;
      }
      const css = getComputedStyle(node);
      if (css.display === 'none' || css.contentVisibility === 'hidden' || Number(css.opacity) === 0)
        blockers.add('hidden-target');
      if (node.getAttribute('aria-busy') === 'true') blockers.add('aria-busy');
      if (typeof node.getAnimations !== 'function') unknowns.add('animations-unavailable');
      else
        for (const animation of node.getAnimations({ subtree: node === el })) {
          if (animations.size === 256) {
            unknowns.add('animation-limit');
            break;
          }
          animations.add(animation);
        }
    }
    const hidden = (node) =>
      typeof node.checkVisibility === 'function' &&
      !node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
    let activeAnimations = 0,
      infiniteAnimations = 0;
    for (const a of animations) {
      if (!a.pending && a.playState !== 'running') continue;
      if (!a.pending && a.playbackRate === 0) continue;
      // A hidden subtree's spinner need not explain a visible card mismatch.
      // Count effects that can reveal their own subject, including fade-ins.
      const target = a.effect?.target;
      if (target && target !== el && el.contains(target) && clipped(target)) {
        // An offscreen slide can be at the first frame of its entrance.
        // Only discard effects whose keyframes cannot move it into view.
        const frames = a.effect.getKeyframes?.();
        const paintOnly = (key) =>
          /^(?:offset|computedOffset|easing|composite|opacity|color|backgroundColor|fill|stroke)$/.test(key);
        if (frames?.length && frames.every((f) => Object.keys(f).every(paintOnly))) continue;
      }
      if (target && target !== el && el.contains(target) && hidden(target)) {
        const frames = a.effect.getKeyframes?.();
        if (
          getComputedStyle(target).visibility !== 'visible' &&
          frames &&
          !frames.some((f) => 'visibility' in f)
        )
          continue;
        if (frames && !frames.some((f) => 'opacity' in f || 'visibility' in f || 'display' in f)) continue;
        if (target.parentElement && target.parentElement !== el && hidden(target.parentElement)) continue;
      }
      activeAnimations++;
      if (a.effect?.getTiming().iterations === Infinity) infiniteAnimations++;
    }
    if (activeAnimations) blockers.add('active-animation');

    // SMIL is absent from getAnimations() in Chromium. Its source element has
    // no rendered box, so visibility must be checked on its animated subject.
    const inspectSvgAnimation = (node) => {
      if (
        node.namespaceURI !== 'http://www.w3.org/2000/svg' ||
        !['animate', 'animateMotion', 'animateTransform', 'set'].includes(node.localName)
      )
        return;
      const href = node.getAttribute('href') ?? node.getAttributeNS('http://www.w3.org/1999/xlink', 'href');
      const subject = href
        ? href.startsWith('#')
          ? document.getElementById(href.slice(1))
          : null
        : node.parentElement;
      if (!subject) {
        unknowns.add('svg-animation');
        return;
      }
      if (subject !== el && !el.contains(subject) && !subject.contains(el)) return;
      const revealing = ['opacity', 'visibility', 'display'].includes(node.getAttribute('attributeName'));
      if (!revealing && hidden(subject)) return;
      const attribute = node.getAttribute('attributeName');
      if (clipped(subject) && ['opacity', 'fill', 'stroke', 'color'].includes(attribute)) return;
      unknowns.add('svg-animation');
    };
    const containingSvg = el.closest('svg');
    if (containingSvg && containingSvg !== el) {
      const svgWalker = document.createTreeWalker(containingSvg, NodeFilter.SHOW_ELEMENT);
      let visited = 0;
      for (let node = containingSvg; node; node = svgWalker.nextNode()) {
        if (visited++ === 512) {
          unknowns.add('svg-animation-limit');
          break;
        }
        inspectSvgAnimation(node);
      }
    }
    // CSS exposes the image source but no completion/error bit for a painted
    // image. Resource timing is neither a decode result nor reliable for data
    // URLs and cross-origin images. Preserve that uncertainty without loading.
    const hasUnverifiedImage = (value) => {
      if (!value || value === 'none') return false;
      if (value.length > 65536) return true;
      const layers = [];
      let depth = 0,
        quote = '',
        start = 0;
      for (let i = 0; i < value.length; i++) {
        const ch = value[i];
        if (ch === '\\') {
          i++;
          continue;
        }
        if (quote) {
          if (ch === quote) quote = '';
          continue;
        }
        if (ch === '"' || ch === "'") {
          quote = ch;
          continue;
        }
        if (ch === '(') depth++;
        else if (ch === ')') depth--;
        else if (ch === ',' && depth === 0) {
          layers.push(value.slice(start, i).trim());
          start = i + 1;
        }
      }
      if (depth !== 0 || quote) return true;
      layers.push(value.slice(start).trim());
      return layers.some(
        (layer) => layer !== 'none' && !/^(?:repeating-)?(?:linear|radial|conic)-gradient\(/i.test(layer),
      );
    };
    const inspectCssImages = (node) => {
      for (const pseudo of [null, '::before', '::after']) {
        const css = getComputedStyle(node, pseudo);
        if (
          pseudo &&
          (css.content === 'none' ||
            css.content === 'normal' ||
            css.display === 'none' ||
            css.visibility !== 'visible' ||
            Number(css.opacity) === 0)
        )
          continue;
        const content = (css.content || '').replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, '');
        if (
          [css.backgroundImage, css.maskImage, css.borderImageSource, css.listStyleImage].some(
            hasUnverifiedImage,
          ) ||
          /(?:^|[^\w-])(?:url|image-set|-webkit-image-set|cross-fade|image|paint|element)\(/i.test(content)
        )
          unknowns.add('css-image-unverified');
      }
    };
    let nodes = 0,
      pendingImages = 0,
      failedImages = 0;
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_ELEMENT);
    for (let node = el; node; node = walker.nextNode()) {
      if (nodes === 512) {
        unknowns.add('subtree-limit');
        break;
      }
      nodes++;
      inspectSvgAnimation(node);
      const busy = node.getAttribute('aria-busy') === 'true';
      if (node !== el && (hidden(node) || clipped(node))) continue;
      inspectCssImages(node);
      if (node !== el && !busy && !node.shadowRoot && !node.matches('img,canvas,iframe,video,object,embed'))
        continue;
      if (busy) blockers.add('aria-busy');
      if (node.shadowRoot) unknowns.add('shadow-content');
      if (node instanceof HTMLImageElement && node.getClientRects().length) {
        if (!node.complete) pendingImages++;
        else if (!node.naturalWidth) failedImages++;
      }
      if (node instanceof HTMLVideoElement) {
        if (node.error) blockers.add('video-error');
        if (node.seeking) blockers.add('video-seeking');
        if (!node.paused || node.seeking) {
          blockers.add('active-video');
          if (node.readyState < node.HAVE_CURRENT_DATA) blockers.add('video-frame-pending');
        }
      }
      if (node.matches('canvas,iframe,video,object,embed')) unknowns.add('opaque-content');
    }
    if (pendingImages) blockers.add('pending-image');
    if (failedImages) blockers.add('failed-image');
    return result({ nodes, activeAnimations, infiniteAnimations, pendingImages, failedImages });
  })();
}

// A page adapter can discard fields or return unrelated data. Only expose
// the diagnostic fields and never interpret a partial response as clear.
function observationFrom(data) {
  const { sampledAtMs, status, reasons, metrics } = data ?? {};
  if (!Number.isFinite(sampledAtMs) || sampledAtMs < 0) return null;
  if (!['blocked', 'clear', 'inconclusive'].includes(status)) return null;
  if (!Array.isArray(reasons) || !reasons.every((r) => typeof r === 'string' && r.length)) return null;
  if ((status === 'clear') !== (reasons.length === 0)) return null;
  if (metrics === null && status === 'inconclusive') return { sampledAtMs, status, reasons, metrics };
  const { nodes, activeAnimations, infiniteAnimations, pendingImages, failedImages } = metrics ?? {};
  const counts = { nodes, activeAnimations, infiniteAnimations, pendingImages, failedImages };
  if (!Object.values(counts).every((n) => Number.isSafeInteger(n) && n >= 0)) return null;
  if (!nodes || infiniteAnimations > activeAnimations || pendingImages + failedImages > nodes) return null;
  if (status !== 'blocked' && (activeAnimations || pendingImages || failedImages)) return null;
  return { sampledAtMs, status, reasons, metrics: counts };
}

/** Observe once. A diagnostic cannot grant visual or motion acceptance. */
export async function inspectCapture(page, { selector, timeoutMs = 1000 } = {}) {
  if (typeof page?.evaluate !== 'function') throw new TypeError('Expected a page with evaluate()');
  if (typeof selector !== 'string' || !selector.trim() || selector.length > 4096)
    throw new TypeError('Expected a CSS selector of 1 to 4096 characters');
  if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 30000)
    throw new RangeError('timeoutMs must be an integer between 1 and 30000');
  const flags = { schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false };
  const unavailable = (reason) => ({
    ...flags,
    sampledAtMs: null,
    status: 'inconclusive',
    reasons: [reason],
    metrics: null,
  });
  let timer;
  try {
    const timeout = new Promise((resolve) => {
      timer = setTimeout(() => resolve(unavailable('evaluation-timeout')), timeoutMs);
    });
    const observation = Promise.resolve(page.evaluate(sample, selector)).then((data) => {
      const reading = observationFrom(data);
      return reading ? { ...reading, ...flags } : unavailable('invalid-observation');
    });
    return await Promise.race([observation, timeout]);
  } catch {
    return unavailable('evaluation-failed');
  } finally {
    clearTimeout(timer);
  }
}

/** Bound a screenshot by the two observations on its original monotonic clock. */
export function inspectCaptureTiming({ requestedMs, beforeMs, afterMs, earlyMs, lateMs }) {
  const valid = (n) => Number.isFinite(n) && n >= 0;
  if (!valid(earlyMs) || !valid(lateMs))
    throw new RangeError('Expected finite nonnegative timing tolerances');
  const flags = { schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false };
  if (![requestedMs, beforeMs, afterMs].every(valid) || beforeMs > afterMs) {
    return {
      ...flags,
      status: 'inconclusive',
      reasons: ['invalid-clock'],
      startOffsetMs: null,
      finishOffsetMs: null,
      durationMs: null,
    };
  }
  const reasons = [];
  if (beforeMs < requestedMs - earlyMs) reasons.push('early-start');
  if (beforeMs > requestedMs + lateMs) reasons.push('late-start');
  else if (afterMs > requestedMs + lateMs) reasons.push('late-finish');
  return {
    ...flags,
    status: reasons.length ? 'outside-window' : 'within-window',
    reasons,
    startOffsetMs: beforeMs - requestedMs,
    finishOffsetMs: afterMs - requestedMs,
    durationMs: afterMs - beforeMs,
  };
}
