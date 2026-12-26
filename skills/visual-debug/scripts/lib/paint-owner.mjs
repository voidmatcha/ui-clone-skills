#!/usr/bin/env node
/**
 * Name what each page paints at the same viewport points, and which clone
 * subtree lies over the content the reference shows there. Diagnostic only.
 *
 *   node paint-owner.mjs probe <points.json> [reference.json]   print a page script
 *   node paint-owner.mjs compare <reference.json> <clone.json>  print the findings
 */
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

/** Runs in the page. Reads only, apart from one temporary pointer-events rule. */
function readPaint(points, wanted) {
  const squash = (value) => (value || '').replace(/\s+/g, ' ').trim();
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); };
  const parent = (e) => e.parentElement || e.getRootNode().host || null;
  const chain = (e) => { const list = []; for (let at = e; at; at = parent(at)) list.unshift(at); return list; };
  const shown = (e) => getComputedStyle(e).visibility === 'visible'
    && chain(e).reduce((all, at) => all * Number(getComputedStyle(at).opacity), 1) > 0.05;
  const asset = (e) => {
    const url = e.currentSrc || e.src || e.querySelector?.('source')?.src
      || /url\(["']?([^"')]+)/.exec(getComputedStyle(e).backgroundImage)?.[1] || '';
    return url.startsWith('data:') || url.startsWith('blob:') ? '' : url.split(/[?#]/)[0].split('/').pop();
  };
  const ownText = (e) => [...e.childNodes].filter((n) => n.nodeType === 3 && squash(n.data));
  const mark = (e) => ({ tag: e.tagName.toLowerCase(), id: e.id || '', classes: [...e.classList],
    text: ownText(e).length ? squash(e.textContent).slice(0, 200) : '', asset: asset(e) });
  const paints = (e, x, y) => {
    if (/^(img|video|canvas|svg|iframe)$/i.test(e.tagName)) return true;
    const style = getComputedStyle(e);
    if (style.backgroundImage !== 'none' || !/^(transparent|rgba\(.*, 0\))$/.test(style.backgroundColor)) return true;
    return ownText(e).some((node) => {
      const range = document.createRange(); range.selectNodeContents(node);
      return [...range.getClientRects()].some((r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom);
    });
  };
  const same = (a, b) => (a.asset || b.asset ? a.asset === b.asset
    : a.text || b.text ? a.text === b.text : Boolean(a.id) && a.id === b.id);
  const reach = document.createElement('style');
  reach.textContent = '*{pointer-events:auto!important}';
  document.documentElement.append(reach);
  const ids = new Map(), nodes = [];
  const node = (e) => {
    if (!ids.has(e)) {
      ids.set(e, nodes.length); nodes.push(null);
      const style = getComputedStyle(e);
      nodes[ids.get(e)] = { ...mark(e), position: style.position, zIndex: style.zIndex, box: box(e),
        parents: chain(e).slice(0, -1).map(node) };
    }
    return ids.get(e);
  };
  const samples = points.map(({ x, y }) => ({ x, y, stack: document.elementsFromPoint(x, y)
    .filter((e) => shown(e) && paints(e, x, y)).slice(0, 12).map(node) }));
  reach.remove();
  // Where the reference's content went when it is not under the point at all.
  const everything = wanted.length ? [...document.body.querySelectorAll('*')].slice(0, 20000).map((e) => [e, mark(e)]) : [];
  const found = wanted.map((want) => {
    const hits = everything.filter(([, have]) => same(want, have));
    return { count: hits.length, ...(hits.length === 1 ? { box: box(hits[0][0]), visible: shown(hits[0][0]) } : {}) };
  });
  return { scrollY: Math.round(scrollY), samples, nodes, found };
}

const stem = (name) => name.replace(/\.[^.]+$/, '');
/** The same content on both pages: its file, its words, its id, or its full class list. */
export function sameContent(a, b) {
  if (a.asset || b.asset) {
    const [short, long] = [stem(a.asset), stem(b.asset)].sort((x, y) => x.length - y.length);
    return short.length > 0 && (short === long || (short.length > 5 && long.endsWith(short)));
  }
  if (a.text || b.text) {
    // One page may split a heading into lines that the other keeps whole.
    const [part, whole] = [a.text.toLowerCase(), b.text.toLowerCase()].sort((x, y) => x.length - y.length);
    return part === whole || (part.length >= 8 && whole.includes(part));
  }
  if (a.id || b.id) return a.id === b.id;
  return a.classes.length > 0 && a.tag === b.tag && a.classes.join(' ') === b.classes.join(' ');
}
const named = (node) => Boolean(node.asset || node.text || node.id || node.classes.length);
export const label = (node) => node.tag + (node.id ? `#${node.id}` : node.classes.slice(0, 2).map((c) => `.${c}`).join(''))
  + (node.asset ? ` (${node.asset})` : node.text ? ` "${node.text.slice(0, 40)}"` : '');

export function topReference(reference) {
  return reference.samples.map(({ stack }) => (stack.length ? reference.nodes[stack[0]] : null));
}

export function comparePaint(reference, clone) {
  const rows = reference.samples.map(({ x, y, stack }, index) => {
    const want = stack.length ? reference.nodes[stack[0]] : null;
    const over = clone.samples[index]?.stack ?? [];
    const top = over.length ? clone.nodes[over[0]] : null;
    const row = { x, y, reference: want && label(want), clone: top && label(top) };
    if (!want || !named(want)) return { ...row, status: 'unpaired' };
    if (top && sameContent(want, top)) return { ...row, status: 'same' };
    const below = over.findIndex((id) => sameContent(want, clone.nodes[id]));
    if (below > 0) {
      const kept = new Set([over[below], ...clone.nodes[over[below]].parents]);
      const path = [...clone.nodes[over[0]].parents, over[0]];
      const cover = path.find((id) => !kept.has(id));
      // The clone nests its own child on the wanted element: normal markup, not a cover.
      if (cover === undefined || kept.has(over[0]) || clone.nodes[over[0]].parents.includes(over[below])) {
        return { ...row, status: 'different' };
      }
      return { ...row, status: 'covered', cover };
    }
    const place = clone.found[index];
    if (place?.box && want.box) {
      return { ...row, status: place.visible ? 'moved' : 'hidden',
        shift: [place.box[0] - want.box[0], place.box[1] - want.box[1]] };
    }
    return { ...row, status: 'different' };
  });
  const covers = new Map();
  for (const row of rows.filter((r) => r.status === 'covered')) {
    const node = clone.nodes[row.cover];
    const entry = covers.get(row.cover) ?? { element: label(node), position: node.position, zIndex: node.zIndex, box: node.box, points: 0, hides: [] };
    entry.points += 1;
    if (!entry.hides.includes(row.reference)) entry.hides.push(row.reference);
    covers.set(row.cover, entry);
  }
  return { diagnosticOnly: true, scrollY: { reference: reference.scrollY, clone: clone.scrollY }, points: rows.length,
    covers: [...covers.values()].sort((a, b) => b.points - a.points), rows };
}

export function describe(report) {
  const lines = [];
  const { reference, clone } = report.scrollY;
  if (Math.abs(reference - clone) > 1) lines.push(`The pages stopped at different scroll positions: reference ${reference}px, clone ${clone}px. Settle that first.`);
  for (const c of report.covers) {
    lines.push(`COVERED at ${c.points}/${report.points} points: the clone paints ${c.element} (position ${c.position}, z-index ${c.zIndex}, `
      + `box ${c.box.join(',')}) over ${c.hides.slice(0, 3).join('; ')}. Check when it should release, move or hide.`);
  }
  const seen = new Set();
  for (const row of report.rows) {
    const line = row.status === 'moved' ? `MOVED ${row.reference} by ${row.shift.join(',')}px`
      : row.status === 'hidden' ? `HIDDEN in the clone: ${row.reference}`
        : row.status === 'different' ? `DIFFERENT reference ${row.reference}, clone ${row.clone ?? 'paints nothing'}` : '';
    if (line && !seen.has(line)) { seen.add(line); lines.push(line); }
  }
  return lines.length ? lines : ['The same named content is on top at every point. Look at its styles, size or motion phase.'];
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const [mode, first, second] = process.argv.slice(2);
  // agent-browser prints an eval result as a JSON string of the JSON the page returned.
  const read = (path) => { const value = JSON.parse(readFileSync(path, 'utf8')); return typeof value === 'string' ? JSON.parse(value) : value; };
  if (mode === 'probe' && first) {
    const wanted = second ? topReference(read(second)).map((n) => n ?? { tag: '', id: '', classes: [], text: '', asset: '' }) : [];
    console.log(`(() => JSON.stringify((${readPaint})(${JSON.stringify(read(first))}, ${JSON.stringify(wanted)})))()`);
  } else if (mode === 'compare' && second) {
    const report = comparePaint(read(first), read(second));
    console.log(process.argv.includes('--json') ? JSON.stringify(report, null, 1) : describe(report).join('\n'));
  } else {
    console.error('Usage: paint-owner.mjs probe <points.json> [reference.json] | compare <reference.json> <clone.json> [--json]');
    process.exit(2);
  }
}
