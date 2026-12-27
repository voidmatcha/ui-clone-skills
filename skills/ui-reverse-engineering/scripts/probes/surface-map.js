/* Runtime inventory for raster, video, iframe, and animated SVG surfaces. */

const UI_CLONE_CONTEXT = Symbol.for('ui-clone.context-kind');
const UI_CLONE_OFFSCREEN = Symbol.for('ui-clone.offscreen');

function instrumentGetContext() {
  if (typeof HTMLCanvasElement === 'undefined') return;
  const proto = HTMLCanvasElement.prototype;
  if (proto.getContext && !proto.getContext.__uiCloneWrapped) {
    const original = proto.getContext;
    const wrapped = function (kind, ...args) {
      const context = original.call(this, kind, ...args);
      if (context && !this[UI_CLONE_CONTEXT]) this[UI_CLONE_CONTEXT] = String(kind || '');
      return context;
    };
    Object.defineProperty(wrapped, '__uiCloneWrapped', { value: true });
    proto.getContext = wrapped;
  }
  if (proto.transferControlToOffscreen && !proto.transferControlToOffscreen.__uiCloneWrapped) {
    const original = proto.transferControlToOffscreen;
    const wrapped = function (...args) {
      this[UI_CLONE_OFFSCREEN] = true;
      return original.apply(this, args);
    };
    Object.defineProperty(wrapped, '__uiCloneWrapped', { value: true });
    proto.transferControlToOffscreen = wrapped;
  }
}

function surfaceMap() {
  const W = window;
  const D = document;
  const viewport = { w: W.innerWidth, h: W.innerHeight, dpr: W.devicePixelRatio || 1 };
  const surfaces = [];
  const quote = (value) => "'" + String(value).replace(/\\/g, '\\\\').replace(/'/g, "\\'") + "'";
  const selectorFor = (element) => {
    if (!element || !element.tagName) return null;
    const owner = element.ownerDocument || D;
    const unique = (selector) => {
      try {
        const matches = owner.querySelectorAll(selector);
        return matches.length === 1 && matches[0] === element;
      } catch (_) { return false; }
    };
    if (element.id) {
      const selector = '[id=' + quote(element.id) + ']';
      if (unique(selector)) return selector;
    }
    const tag = element.tagName.toLowerCase();
    const classes = typeof element.className === 'string' ? element.className.trim().split(/\s+/).filter(Boolean) : [];
    // Canvas classes can describe a transient intro/scroll state. Their
    // identity must survive that state ending before QA samples the surface.
    if (tag !== 'canvas' && classes.length) {
      const selector = tag + classes.slice(0, 3).map((name) => '[class~=' + quote(name) + ']').join('');
      if (unique(selector)) return selector;
    }
    if (unique(tag)) return tag;
    // Sibling indices alone are not document-unique across separate sections.
    const path = [];
    for (let node = element; node && node.tagName; node = node.parentElement) {
      const parent = node.parentElement;
      const peers = parent ? Array.from(parent.children || []).filter((peer) => peer.tagName === node.tagName) : [];
      path.unshift(node.tagName.toLowerCase() + (parent ? ':nth-of-type(' + (peers.indexOf(node) + 1) + ')' : ''));
    }
    const selector = path.join(' > ');
    return unique(selector) ? selector : null;
  };
  const roundedRect = (rect) => ({ x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height) });
  const semanticIdentity = (canvas) => {
    const owner = canvas.ownerDocument || D;
    const candidates = [];
    if (canvas.id) candidates.push('[id=' + quote(canvas.id) + ']');
    const classes = typeof canvas.className === 'string' ? canvas.className.trim().split(/\s+/).filter(Boolean) : [];
    for (const name of classes) candidates.push('canvas[class~=' + quote(name) + ']');
    // Overlapping layers often have anonymous canvases in named hosts. Keep
    // the direct-child constraint and counts, never infer identity by position.
    const host = canvas.parentElement;
    if (!candidates.length && host && host.tagName) {
      if (host.id) candidates.push('[id=' + quote(host.id) + '] > canvas');
      if (typeof host.className === 'string') {
        for (const name of host.className.trim().split(/\s+/).filter(Boolean)) {
          candidates.push(host.tagName.toLowerCase() + '[class~=' + quote(name) + '] > canvas');
        }
      }
    }
    const matches = [];
    for (const selector of Array.from(new Set(candidates)).sort()) {
      try {
        const nodes = Array.from(owner.querySelectorAll(selector));
        if (nodes.includes(canvas)) matches.push({ selector, count: nodes.length });
      } catch (_) {}
    }
    return {
      semanticAliases: matches.filter((match) => match.count === 1).map((match) => match.selector),
      // Retain ambiguous matches too: consumers must not silently ignore a
      // conflicting alias merely because another alias is unique.
      semanticAliasMatches: matches,
    };
  };
  const coverage = (rect) => {
    const width = Math.max(0, Math.min(rect.right, viewport.w) - Math.max(rect.left, 0));
    const height = Math.max(0, Math.min(rect.bottom, viewport.h) - Math.max(rect.top, 0));
    return Math.round((width * height * 1000) / Math.max(1, viewport.w * viewport.h)) / 10;
  };
  const normalizeContext = (kind) => {
    const value = String(kind || '').toLowerCase();
    if (value === 'webgpu') return 'WEBGPU';
    if (value === 'webgl2') return 'WEBGL2';
    if (value === 'webgl' || value === 'experimental-webgl') return 'WEBGL1';
    if (value === '2d') return 'CANVAS2D';
    if (value === 'bitmaprenderer') return 'BITMAP';
    return 'CANVAS_UNKNOWN';
  };
  const classifyCanvas = (canvas) => {
    if (canvas[UI_CLONE_CONTEXT]) return normalizeContext(canvas[UI_CLONE_CONTEXT]);
    // Classification must be observational. getContext() can create a new
    // context on an otherwise unused canvas and fabricate GPU liveness.
    return 'CANVAS_UNKNOWN';
  };
  const detectDriver = (canvas) => {
    const root = canvas.closest && canvas.closest('[data-engine],[data-renderer],[class]');
    const hints = ((root && root.getAttribute && root.getAttribute('data-engine')) || '') + ' ' + ((root && root.className) || '');
    if (W.THREE || /three/i.test(hints)) return 'three';
    if (W.PIXI || /pixi/i.test(hints)) return 'pixi';
    if (W.BABYLON || /babylon/i.test(hints)) return 'babylon';
    if (W.regl || /regl/i.test(hints)) return 'regl';
    return 'unknown';
  };
  const canvasRow = (canvas, id, offset) => {
    const rect = canvas.getBoundingClientRect();
    const x = (offset && offset.x || 0) + rect.x;
    const y = (offset && offset.y || 0) + rect.y;
    const mapped = { x, y, left: x, top: y, right: x + rect.width, bottom: y + rect.height, width: rect.width, height: rect.height };
    const kind = classifyCanvas(canvas);
    const style = getComputedStyle(canvas);
    return {
      id, surface: kind, route: kind.startsWith('WEBG') ? 'gpu-rebuild' : 'inspect-raster-runtime',
      selector: selectorFor(canvas), rect: roundedRect(mapped), coveragePct: coverage(mapped),
      ...semanticIdentity(canvas),
      fullscreenHero: coverage(mapped) > 70 && mapped.top < viewport.h / 2,
      zIndex: style.zIndex, position: style.position, pointerEvents: style.pointerEvents,
      offscreen: !!canvas[UI_CLONE_OFFSCREEN], requestedType: canvas[UI_CLONE_CONTEXT] || null,
      driver: detectDriver(canvas), animated: null,
    };
  };

  Array.from(D.querySelectorAll('canvas')).forEach((canvas, index) => surfaces.push(canvasRow(canvas, 'canvas-' + index)));
  // A web component can draw in its own tree, which document queries never enter.
  const shadowHosts = [];
  const findHosts = (tree) => Array.from(tree.querySelectorAll('*')).forEach((element) => {
    if (!element.shadowRoot || shadowHosts.length >= 200) return;
    shadowHosts.push(element);
    findHosts(element.shadowRoot);
  });
  findHosts(D);
  let shadowCanvas = 0;
  shadowHosts.forEach((host) => Array.from(host.shadowRoot.querySelectorAll('canvas')).forEach((canvas) => {
    const row = canvasRow(canvas, 'shadow-canvas-' + shadowCanvas++);
    row.selector = selectorFor(host) + ' >> canvas';
    row.inShadowRoot = host.tagName.toLowerCase();
    surfaces.push(row);
  }));
  Array.from(D.querySelectorAll('video')).forEach((video, index) => {
    const rect = video.getBoundingClientRect();
    surfaces.push({
      id: 'video-' + index, surface: 'VIDEO', route: 'dom-rebuild', selector: selectorFor(video),
      rect: roundedRect(rect), coveragePct: coverage(rect), src: video.currentSrc || video.src || null,
      autoplay: !!video.autoplay, loop: !!video.loop, muted: !!video.muted, poster: video.poster || null,
    });
  });
  Array.from(D.querySelectorAll('iframe')).forEach((frame, index) => {
    const frameRect = frame.getBoundingClientRect();
    let childDocument = null;
    try { childDocument = frame.contentDocument; } catch (_) {}
    if (!childDocument) {
      surfaces.push({ id: 'iframe-' + index, surface: 'IFRAME_OPAQUE', route: 'inspect-frame-source', selector: selectorFor(frame), rect: roundedRect(frameRect), coveragePct: coverage(frameRect), src: frame.src || null });
      return;
    }
    Array.from(childDocument.querySelectorAll('canvas')).forEach((canvas, childIndex) => {
      const row = canvasRow(canvas, 'iframe-' + index + '-canvas-' + childIndex, { x: frameRect.x, y: frameRect.y });
      row.selector = selectorFor(frame) + ' >> ' + selectorFor(canvas);
      row.inIframe = frame.src || true;
      surfaces.push(row);
    });
  });
  Array.from(D.querySelectorAll('svg')).forEach((svg, index) => {
    if (!svg.querySelector('animate, animateTransform, animateMotion, set')) return;
    surfaces.push({ id: 'svg-animated-' + index, surface: 'SVG_ANIMATED', route: 'dom-rebuild', selector: selectorFor(svg), rect: roundedRect(svg.getBoundingClientRect()) });
  });

  const gpu = surfaces.filter((row) => /^(WEBGL1|WEBGL2|WEBGPU)$/.test(row.surface));
  const raster = surfaces.filter((row) => /^(CANVAS2D|CANVAS_UNKNOWN|BITMAP)$/.test(row.surface));
  return {
    url: location.href, title: D.title, viewport,
    captureState: { width: W.innerWidth, height: W.innerHeight, scrollX: W.scrollX || 0, scrollY: W.scrollY || 0 },
    globals: { three: !!W.THREE, babylon: !!W.BABYLON, pixi: !!W.PIXI, regl: !!W.regl, gsap: !!W.gsap, spline: !!D.querySelector('spline-viewer'), rive: !!W.rive },
    scroll: {
      lenis: !!W.Lenis || D.documentElement.classList.contains('lenis'),
      locomotive: !!D.querySelector('[data-scroll-container]'),
      scrollTimelineCSS: !!(W.CSS && W.CSS.supports && W.CSS.supports('animation-timeline: scroll()')),
      scrollSnap: getComputedStyle(D.documentElement).scrollSnapType !== 'none' || getComputedStyle(D.body).scrollSnapType !== 'none',
    },
    counts: { canvas: D.querySelectorAll('canvas').length, shadowCanvas, gpuCanvas: gpu.length, video: D.querySelectorAll('video').length, iframe: D.querySelectorAll('iframe').length, opaqueIframe: surfaces.filter((row) => row.surface === 'IFRAME_OPAQUE').length },
    surfaces,
    routingSummary: {
      gpuRebuild: gpu.map((row) => row.selector), inspectRasterRuntime: raster.map((row) => row.selector),
      domRebuild: surfaces.filter((row) => row.route === 'dom-rebuild').map((row) => row.selector),
      opaqueFrames: surfaces.filter((row) => row.surface === 'IFRAME_OPAQUE').map((row) => row.selector),
    },
  };
}

async function isCanvasAnimating(selector, sampleMs) {
  const canvas = typeof selector === 'string' ? document.querySelector(selector) : selector;
  if (!canvas || canvas.tagName !== 'CANVAS') return false;
  const fingerprint = () => { try { return canvas.toDataURL('image/png'); } catch (_) { return null; } };
  const before = fingerprint();
  await new Promise((resolve) => setTimeout(resolve, sampleMs == null ? 500 : sampleMs));
  const after = fingerprint();
  return before !== null && after !== null && before !== after;
}

if (typeof module !== 'undefined' && module.exports) module.exports = { instrumentGetContext, surfaceMap, isCanvasAnimating };
