/*
 * section-spec.js — per-section compact spec extractor (ORIGINAL TO THIS REPO,
 * not part of the upstream MIT probe set copied alongside it).
 *
 * Purpose: for ONE section root (a selector picked from tokensProbe()'s
 * `page.sections` list, or an index into that same list), produce a compact,
 * builder-ready spec: an element tree with stable selectors, verbatim text,
 * link/media attributes, bounding boxes relative to the section, and — for
 * each element — ONLY the computed-style properties that differ from that
 * tag's browser default. Diffing against the default is what keeps the
 * output compact: a plain <div> has ~300 computed properties and almost none
 * of them are meaningful; the site only ever overrode a handful.
 *
 * The default for a tag is computed once by creating a same-tag element in a
 * detached sandbox iframe (about:blank — no author stylesheets apply there,
 * only user-agent defaults) and reading its computed style. This is an
 * approximation: a real element's "default" also depends on inherited values
 * from its actual ancestors (inherited font-family, color, line-height...),
 * so an inherited-but-unset property may still show up as a "diff" here. That
 * is an acceptable false positive for a builder spec — it just means the
 * builder sees an explicit value where CSS would have inherited one; it never
 * hides a value that matters.
 *
 * width/height are compared the same way as every other property (diffed
 * against the sandboxed default) rather than only when "explicitly set" in
 * the source CSS — there is no reliable, cross-engine way to tell "explicit"
 * apart from "resolved auto" purely from getComputedStyle(). The section-
 * relative `rect` on every node always carries the real rendered box
 * regardless, so box geometry is never lost even when the width/height diff
 * is noisy.
 *
 * Pure DOM read — no mutation of the page itself (the sandbox iframe is
 * detached and thrown away).
 *
 * Usage (after the page has settled, ideally at 1440 viewport where section
 * boundaries were computed by tokensProbe()):
 *   sectionSpec({ selector: '.hero' })
 *   sectionSpec({ index: 0 })   // Nth entry of the same section-picking query
 *   sectionSpec({ selector: '.hero', maxElements: 300 })
 */
function sectionSpec(opts) {
  const o = Object.assign({ maxElements: 600, maxDepth: 60 }, opts || {});
  const D = document;

  // The selector may come straight from tokensProbe()'s simple `tag.class1.class2`
  // builder, which can emit an invalid CSS selector for Tailwind arbitrary-value
  // classes (e.g. `div.px-[60px].max-sm:px-0` — brackets/colons break
  // querySelector). Fall back to index-based lookup rather than failing the
  // whole spec when that happens.
  let root = null;
  if (o.selector) {
    try { root = D.querySelector(o.selector); } catch (_) { root = null; }
  }
  if (!root) root = pickSectionByIndex(o.index);
  if (!root) {
    return { error: 'section root not found', selector: o.selector || null, index: o.index == null ? null : o.index };
  }

  const state = { count: 0, hiddenCount: 0, truncated: false, assets: [] };
  const rootRect = root.getBoundingClientRect();
  const tree = buildNode(root, rootRect, state, 0);

  return {
    url: location.href,
    selector: o.selector || cssPath(root),
    index: o.index == null ? null : o.index,
    rect: round(rootRect),
    elementCount: state.count,
    hiddenCount: state.hiddenCount,
    truncated: state.truncated,
    maxElements: o.maxElements,
    assets: dedupeAssets(state.assets),
    tree,
  };

  /* ---------- section picking (mirrors tokensProbe's page.sections query) ---------- */
  function pickSectionByIndex(index) {
    if (index == null) return null;
    const candidates = [...D.querySelectorAll('main > *, body > section, section, [class*=section]')].filter(
      (s) => s.getBoundingClientRect().height > 120
    );
    return candidates[index] || null;
  }

  /* ---------- tree walk ---------- */
  function buildNode(el, sectionRect, st, depth) {
    if (st.count >= o.maxElements) { st.truncated = true; return null; }
    let cs;
    try { cs = getComputedStyle(el); } catch (_) { return null; }
    if (cs.display === 'none') {
      st.hiddenCount++;
      return null; // skip invisible nodes, but they were counted
    }
    st.count++;

    const r = el.getBoundingClientRect();
    const node = {
      tag: el.tagName.toLowerCase(),
      selector: cssPath(el, root),
      rect: {
        x: round1(r.left - sectionRect.left),
        y: round1(r.top - sectionRect.top),
        w: round1(r.width),
        h: round1(r.height),
      },
    };
    const classes = classesOf(el);
    if (classes.length) node.classes = classes;
    const text = directOrLeafText(el);
    if (text) node.text = text;
    const attrs = attrsOf(el);
    if (attrs) node.attrs = attrs;
    const style = diffStyle(el, cs);
    if (style) node.style = style;

    collectAssets(el, cs, st.assets);

    if (depth < o.maxDepth) {
      const children = [];
      for (const child of el.children) {
        if (st.count >= o.maxElements) { st.truncated = true; break; }
        const cn = buildNode(child, sectionRect, st, depth + 1);
        if (cn) children.push(cn);
      }
      if (children.length) node.children = children;
    } else {
      st.truncated = true;
    }
    return node;
  }

  function classesOf(el) {
    if (typeof el.className !== 'string' || !el.className.trim()) return [];
    return el.className.trim().split(/\s+/).slice(0, 8);
  }

  function directOrLeafText(el) {
    if (el.children.length === 0) {
      const t = (el.textContent || '').trim();
      return t ? t.slice(0, 500) : null;
    }
    // Container with children: only its own direct text nodes, verbatim.
    let own = '';
    for (const n of el.childNodes) {
      if (n.nodeType === 3) own += n.textContent;
    }
    own = own.trim();
    return own ? own.slice(0, 500) : null;
  }

  function attrsOf(el) {
    let out = null;
    for (const k of ATTR_KEYS) {
      if (el.hasAttribute(k)) {
        if (!out) out = {};
        out[k] = el.getAttribute(k).slice(0, 800);
      }
    }
    return out;
  }

  function collectAssets(el, cs, sink) {
    const tag = el.tagName;
    if (tag === 'IMG') {
      const src = el.currentSrc || el.src;
      if (src) sink.push({ type: 'image', url: src, selector: cssPath(el, root) });
      if (el.srcset) sink.push({ type: 'srcset', url: el.srcset, selector: cssPath(el, root) });
    } else if (tag === 'VIDEO') {
      const src = el.currentSrc || el.src;
      if (src) sink.push({ type: 'video', url: src, selector: cssPath(el, root) });
      if (el.poster) sink.push({ type: 'poster', url: el.poster, selector: cssPath(el, root) });
    } else if (tag === 'SOURCE') {
      if (el.src) sink.push({ type: 'source', url: el.src, selector: cssPath(el, root) });
      if (el.srcset) sink.push({ type: 'srcset', url: el.srcset, selector: cssPath(el, root) });
    }
    const bg = cs.backgroundImage;
    if (bg && bg !== 'none') {
      const urls = bg.match(/url\((['"]?)(.*?)\1\)/g) || [];
      for (const u of urls) {
        const m = u.match(/url\((['"]?)(.*?)\1\)/);
        if (m && m[2] && !m[2].startsWith('data:')) sink.push({ type: 'background-image', url: m[2], selector: cssPath(el, root) });
      }
    }
  }

  function dedupeAssets(list) {
    const seen = new Set();
    const out = [];
    for (const a of list) {
      const key = a.type + '|' + a.url;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(a);
    }
    return out;
  }

  /* ---------- computed-style diffing ---------- */
  function diffStyle(el, cs) {
    const def = getDefaultStyle(el.tagName.toLowerCase());
    const diff = {};
    let any = false;
    for (const prop of STYLE_PROPS) {
      let v;
      try { v = cs[prop]; } catch (_) { continue; }
      if (v === undefined || v === '') continue;
      const d = def[prop];
      if (d !== undefined && v === d) continue;
      diff[prop] = v;
      any = true;
    }
    return any ? diff : null;
  }

  function cssPath(el, stopAt) {
    if (el.id) return '#' + el.id;
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== stopAt && parts.length < 8) {
      let sel = node.nodeName.toLowerCase();
      if (typeof node.className === 'string' && node.className.trim()) {
        sel += '.' + node.className.trim().split(/\s+/).slice(0, 2).join('.');
      }
      const parent = node.parentNode;
      if (parent) {
        const sameTag = [...parent.children].filter((c) => c.nodeName === node.nodeName);
        if (sameTag.length > 1) sel += `:nth-of-type(${sameTag.indexOf(node) + 1})`;
      }
      parts.unshift(sel);
      if (node === stopAt) break;
      node = node.parentNode;
    }
    return parts.join(' > ');
  }

  function round(r) {
    return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
  }
  function round1(n) {
    return Math.round(n * 10) / 10;
  }
}

/* ---------- module-level constants (must live outside sectionSpec: a const
 * declared inside the function body stays in the temporal dead zone until its
 * own line executes, so a nested helper called earlier in the same call would
 * throw — module scope runs once, at bundle-load time, well before any call). */
const ATTR_KEYS = ['href', 'src', 'srcset', 'alt', 'aria-label', 'role', 'title'];

/* ---------- default-style sandbox (module-level, cached across calls) ---------- */
const STYLE_PROPS = [
  // layout
  'display', 'position', 'top', 'right', 'bottom', 'left', 'zIndex', 'overflow', 'overflowX', 'overflowY',
  'flexDirection', 'flexWrap', 'justifyContent', 'alignItems', 'alignContent', 'alignSelf',
  'gap', 'rowGap', 'columnGap', 'flexGrow', 'flexShrink', 'flexBasis', 'order',
  'gridTemplateColumns', 'gridTemplateRows', 'gridColumn', 'gridRow', 'gridAutoFlow', 'placeItems',
  'width', 'height',
  'marginTop', 'marginRight', 'marginBottom', 'marginLeft',
  'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
  // typography
  'fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'textTransform', 'color', 'textAlign',
  // visuals
  'backgroundColor', 'backgroundImage', 'backgroundSize', 'backgroundPosition', 'backgroundRepeat',
  'borderTopWidth', 'borderTopStyle', 'borderTopColor', 'borderRadius',
  'boxShadow', 'opacity', 'transform', 'filter', 'backdropFilter', 'mixBlendMode',
  // transitions/animations
  'transitionProperty', 'transitionDuration', 'transitionTimingFunction', 'transitionDelay',
  'animationName', 'animationDuration', 'animationTimingFunction', 'animationDelay',
];

let __sectionSpecSandboxDoc = null;
function getSandboxDoc() {
  if (__sectionSpecSandboxDoc) return __sectionSpecSandboxDoc;
  try {
    const ifr = document.createElement('iframe');
    ifr.setAttribute('aria-hidden', 'true');
    ifr.style.cssText = 'position:absolute;top:-9999px;left:-9999px;width:0;height:0;border:0;visibility:hidden;pointer-events:none;';
    ifr.src = 'about:blank';
    document.documentElement.appendChild(ifr);
    __sectionSpecSandboxDoc = ifr.contentDocument;
  } catch (_) {
    __sectionSpecSandboxDoc = null;
  }
  return __sectionSpecSandboxDoc;
}

const __sectionSpecDefaultCache = new Map();
function getDefaultStyle(tag) {
  if (__sectionSpecDefaultCache.has(tag)) return __sectionSpecDefaultCache.get(tag);
  let result = {};
  try {
    const doc = getSandboxDoc();
    if (doc && doc.body) {
      const el = doc.createElement(tag);
      doc.body.appendChild(el);
      const cs = doc.defaultView.getComputedStyle(el);
      for (const prop of STYLE_PROPS) {
        try { result[prop] = cs[prop]; } catch (_) {}
      }
      doc.body.removeChild(el);
    }
  } catch (_) {}
  __sectionSpecDefaultCache.set(tag, result);
  return result;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { sectionSpec };
}
