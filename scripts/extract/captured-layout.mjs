// Run on the detached copy before sanitization. This replaces only proven
// nonvisual HTML siblings. The caller must still sanitize the complete tree.
export function preserveCapturedSlots(source, copy) {
  if (!source?.isConnected || !copy || copy.isConnected || source.localName !== copy.localName)
    throw Error('Expected a live source and its detached clone');
  const html = 'http://www.w3.org/1999/xhtml';
  const originals = [...source.querySelectorAll('*')];
  const targets = [...copy.querySelectorAll('*')];
  if (targets.length !== originals.length) throw Error('Snapshot structure changed');
  const pairs = new Map([[source, copy]]);
  const pending = [];
  for (const [i, node] of originals.entries()) {
    const other = targets[i];
    if (pairs.get(node.parentElement) !== other.parentElement || node.localName !== other.localName
        || node.namespaceURI !== other.namespaceURI || node.id !== other.id)
      throw Error('Snapshot identity changed');
    pairs.set(node, other);
    if (node.namespaceURI !== html || node.parentElement.namespaceURI !== html ||
        !['script', 'style', 'noscript'].includes(node.localName)) continue;
    if (node.ownerDocument.defaultView.getComputedStyle(node).display !== 'none') continue;
    // A sole child prevents :empty from matching its parent.
    pending.push(other);
  }
  for (const node of pending) {
    const slot = copy.ownerDocument.createElement('template');
    slot.style.setProperty('display', 'none', 'important');
    node.replaceWith(slot);
  }
  return pending.length;
}

// Generate a fresh Tailwind v4 entry, never rewrite an existing application's
// utilities. Only scan locally authored code. Do not include a global reset.
export function capturedUtilityEntry(copy, source = './motion.ts') {
  if (!/^\.\/(?:[\w-]+\/)*[\w-]+\.[cm]?[jt]sx?$/.test(source)) throw Error('Invalid utility source');
  const tokens = new Set();
  for (const node of [copy, ...copy.querySelectorAll('[class]')]) {
    for (const token of node.classList) tokens.add(token.split(':', 1)[0]);
  }
  let prefix = 'ucs';
  while (tokens.has(prefix)) prefix += 'x';
  const css = [
    '@layer theme, utilities;',
    `@import "tailwindcss/theme.css" layer(theme) prefix(${prefix});`,
    `@import "tailwindcss/utilities.css" layer(utilities) prefix(${prefix}) source(none);`,
    `@source "${source}";`,
    '',
  ].join('\n');
  return { prefix, css };
}

// Repair a *sanitized detached* implementation when the original DOM copy
// is no longer available. Require two independent reference measurements.
export function repairCapturedFlex(copy, reference, implementation, revisit) {
  if (!copy?.ownerDocument || copy.isConnected || !copy.querySelectorAll)
    throw Error('Expected a detached implementation');
  const maps = [reference, implementation, revisit].map(report => {
    if (!report || report.flexStartsClipped !== false || !Array.isArray(report.flexStarts)
        || report.flexStarts.length > 512 || !['viewportHeight', 'viewportWidth'].every(k =>
          Number.isInteger(report[k]) && report[k] > 0 && report[k] === reference[k]))
      throw Error('Incomplete or incompatible layout measurements');
    const map = new Map(report.flexStarts.map(row => [row.key, row]));
    if (map.size !== report.flexStarts.length) throw Error('Duplicate layout identity');
    return map;
  });
  if (reference === revisit) throw Error('Expected a second reference capture');
  const identity = node => [node.tagName, node.id || '', [...new Set(node.classList)].sort()];
  const matches = new Map();
  for (const parent of [copy, ...copy.querySelectorAll('*')]) {
    const child = parent.firstElementChild;
    if (!child || parent.namespaceURI !== 'http://www.w3.org/1999/xhtml' ||
        child.namespaceURI !== parent.namespaceURI) continue;
    const key = JSON.stringify([identity(parent), identity(child)]);
    matches.set(key, matches.has(key) ? null : child);
  }
  const pending = [];
  for (const [key, before] of maps[0]) {
    const after = maps[1].get(key), again = maps[2].get(key);
    if (!after || !again || ![before, after, again].every(row => row.count === 1 &&
        typeof row.flex === 'string' && row.flex && Number.isInteger(row.height)) ||
        before.first !== false || again.first !== false || after.first !== true ||
        !Number.isInteger(before.hiddenBefore) || before.hiddenBefore < 1 || before.hiddenBefore > 32 ||
        after.hiddenBefore !== 0 || before.hiddenBefore !== again.hiddenBefore ||
        before.flex !== again.flex || before.height !== again.height || before.flex === after.flex) continue;
    const child = matches.get(key);
    if (!child) throw Error('Missing or ambiguous repair target');
    pending.push({ child, count: before.hiddenBefore });
  }
  for (const { child, count } of pending) {
    for (let i = 0; i < count; i++) {
      const slot = copy.ownerDocument.createElement('template');
      slot.style.setProperty('display', 'none', 'important');
      child.before(slot);
    }
  }
  return pending.reduce((total, row) => total + row.count, 0);
}

// Reverse only the marker produced by protect_paragraphs.py. Run after
// sanitization, on the final detached DOM. Do not serialize the result again.
export function restoreCapturedParagraphs(root) {
  if (!root?.ownerDocument || root.isConnected) throw Error('Expected a detached sanitized tree');
  const marker = 'data-ucs-paragraph';
  const wrappers = [...root.querySelectorAll('[' + marker + ']')];
  if (wrappers.some(node => node.localName !== 'div' || node.getAttribute(marker) !== '' ||
      node.namespaceURI !== 'http://www.w3.org/1999/xhtml' ||
      node.parentElement?.closest('[' + marker + ']') ||
      [...node.attributes].some(attr => /^on/i.test(attr.name) || attr.name === 'is'))) {
    throw Error('Invalid paragraph marker');
  }
  for (const node of wrappers) {
    const p = root.ownerDocument.createElement('p');
    for (const { name, value } of node.attributes) {
      if (name !== marker) p.setAttribute(name, value);
    }
    while (node.firstChild) p.append(node.firstChild);
    node.replaceWith(p);
  }
  return wrappers.length;
}
