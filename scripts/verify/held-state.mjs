/** Count video inputs since the last sample. An upload does not prove which pixels were drawn. */
export function observeCanvasVideos() {
  const inputs = new Map();
  const watch = (type, method, sourceIndex) => {
    const proto = type?.prototype;
    const original = proto?.[method];
    if (!original) return;
    proto[method] = function (...args) {
      const result = Reflect.apply(original, this, args);
      const source = args.at(sourceIndex);
      if (source instanceof HTMLVideoElement && source.readyState >= 2) {
        if (!inputs.has(this.canvas)) inputs.set(this.canvas, new Set());
        inputs.get(this.canvas).add(source);
      }
      return result;
    };
  };
  watch(window.CanvasRenderingContext2D, 'drawImage', 0);
  for (const type of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) {
    watch(type, 'texImage2D', -1);
    watch(type, 'texSubImage2D', -1);
  }
  window.__unheldCanvasVideos = (films, inView) => {
    const unseen = new Set();
    for (const [canvas, sources] of inputs) {
      if (!canvas.isConnected || !inView(canvas)) continue;
      for (const source of sources) if (!films.includes(source)) unseen.add(source);
    }
    inputs.clear();
    return unseen.size;
  };
}

/** Native scroll bounds and composed hover ownership, evaluated inside a page. */
export function nativeScrollLimit() {
  const el = document.scrollingElement;
  const maximum = el ? Math.max(0, el.scrollHeight - el.clientHeight) : 0;
  return { kind: 'document', axis: 'y', maximum, viewport: el?.clientHeight ?? 0,
    actual: el?.scrollTop ?? null, valid: maximum > 0 && el.clientHeight > 0 && !document.body.classList.contains('vs') && !window.lenis };
}

export function containerProbe([selector, axis, stop = null, align = false]) {
  let nodes;
  try { nodes = document.querySelectorAll(selector); } catch { return { kind: 'element', axis, valid: false, actual: null, reason: 'invalid-selector' }; }
  if (nodes.length !== 1) return { kind: 'element', axis, valid: false, actual: null, reason: nodes.length ? 'ambiguous' : 'missing' };
  const el = nodes[0];
  if (align) el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  const r = el.getBoundingClientRect(), css = getComputedStyle(el);
  const dimension = axis === 'x' ? 'Width' : 'Height';
  const maximum = el[`scroll${dimension}`] - el[`client${dimension}`];
  const receipt = { kind: 'element', axis, maximum, viewport: el[`client${dimension}`],
    actual: el[axis === 'x' ? 'scrollLeft' : 'scrollTop'], valid: false };
  if (!(maximum > 0) || !receipt.viewport || !['auto', 'scroll', 'overlay'].includes(css[axis === 'x' ? 'overflowX' : 'overflowY']))
    return { ...receipt, reason: 'not-scrollable' };
  if (r.width <= 0 || r.height <= 0 || r.right <= 0 || r.left >= innerWidth || r.bottom <= 0 || r.top >= innerHeight)
    return { ...receipt, reason: 'offscreen' };
  const x = (Math.max(0, r.left) + Math.min(innerWidth, r.right)) / 2;
  const y = (Math.max(0, r.top) + Math.min(innerHeight, r.bottom)) / 2;
  let hit = document.elementFromPoint(x, y);
  while (hit?.shadowRoot?.elementFromPoint) {
    const deep = hit.shadowRoot.elementFromPoint(x, y);
    if (!deep || deep === hit) break;
    hit = deep;
  }
  let inside = false;
  for (let node = hit; node; node = node.parentNode ?? node.getRootNode?.().host) {
    if (node === el) { inside = true; break; }
  }
  if (!inside) return { ...receipt, reason: 'covered' };
  if (stop !== null) el.scrollTo({ [axis === 'x' ? 'left' : 'top']: stop, behavior: 'instant' });
  return { ...receipt, actual: el[axis === 'x' ? 'scrollLeft' : 'scrollTop'], valid: true };
}

export function hoverProbe(element, listen = false) {
  let owner = element;
  if (getComputedStyle(element).pointerEvents === 'none') {
    let interactive;
    for (let node = element; node && !interactive; node = node.getRootNode?.().host) {
      interactive = node.closest('a,button,[role="button"],[role="link"],input,select,textarea,summary');
    }
    if (!interactive || getComputedStyle(interactive).pointerEvents === 'none') return { status: 'no-interactive-owner' };
    owner = interactive;
  }
  const r = owner.getBoundingClientRect();
  // Enter through the part a visitor can see. The middle of a wide target can lie outside the window.
  const left = Math.max(0, r.left), top = Math.max(0, r.top), right = Math.min(innerWidth, r.right), bottom = Math.min(innerHeight, r.bottom);
  if (right - left < 1 || bottom - top < 1) return { status: 'offscreen' };
  const whole = left === r.left && top === r.top && right === r.right && bottom === r.bottom;
  const x = whole ? r.left + r.width * 0.5 : (left + right) / 2, y = whole ? r.top + r.height * 0.5 : (top + bottom) / 2;
  const part = (at, start, size) => Math.round((at - start) / size * 1000) / 1000;
  const anchor = whole ? { x: 0.5, y: 0.5 } : { x: part(x, r.left, r.width), y: part(y, r.top, r.height) };
  let hit = document.elementFromPoint(x, y);
  while (hit?.shadowRoot?.elementFromPoint) {
    const deep = hit.shadowRoot.elementFromPoint(x, y);
    if (!deep || deep === hit) break;
    hit = deep;
  }
  let inside = false;
  for (let node = hit; node; node = node.parentNode ?? node.getRootNode?.().host) {
    if (node === owner) { inside = true; break; }
  }
  if (!inside) return { status: 'covered' };
  const point = { status: 'ready', x, y, anchor,
    owner: { tag: owner.tagName, role: owner.getAttribute('role') ?? '',
      text: (owner.textContent ?? '').replace(/\s+/g, ' ').trim() } };
  if (!listen) return point;
  let delivered = false;
  const receive = event => {
    if (event.isTrusted && event.composedPath().includes(owner) &&
        Math.abs(event.clientX - x) < 1 && Math.abs(event.clientY - y) < 1) delivered = true;
  };
  owner.addEventListener('pointermove', receive, true);
  return {point, finish: () => {
    owner.removeEventListener('pointermove', receive, true);
    return delivered && owner.isConnected;
  }};
}
