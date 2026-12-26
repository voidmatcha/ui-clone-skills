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
  const x = r.left + r.width * 0.5, y = r.top + r.height * 0.5;
  if (!r.width || !r.height || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return { status: 'offscreen' };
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
  const point = { status: 'ready', x, y, anchor: { x: 0.5, y: 0.5 },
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
