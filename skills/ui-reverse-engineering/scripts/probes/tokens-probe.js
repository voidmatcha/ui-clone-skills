/* Computed-style inventory used by measured reconstruction. */

function tokensProbe(options) {
  const config = Object.assign({ maxElements: 6000, minCount: 2 }, options || {});
  const W = window;
  const D = document;
  const names = ['colors', 'fonts', 'typeScale', 'lineHeights', 'letterSpacing', 'spacing', 'radii', 'shadows', 'zIndex', 'gradients', 'filters', 'blendModes', 'maxWidths'];
  const maps = Object.fromEntries(names.map((name) => [name, new Map()]));
  const out = {
    url: location.href,
    viewport: { w: W.innerWidth, h: W.innerHeight, dpr: W.devicePixelRatio || 1 },
    fontFaces: [], breakpoints: [], customProps: {}, body: {}, headings: {}, buttons: [], links: {}, notes: [],
  };
  const cssQuote = (value) => "'" + String(value).replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/\0/g, '\uFFFD') + "'";
  const selectorFor = (element) => {
    const resolves = (candidate) => { try { return D.querySelector(candidate) === element; } catch (_) { return false; } };
    if (element.id) {
      const candidate = W.CSS && W.CSS.escape ? '#' + W.CSS.escape(element.id) : '[id=' + cssQuote(element.id) + ']';
      if (resolves(candidate)) return candidate;
    }
    const tag = element.tagName.toLowerCase();
    const classes = typeof element.className === 'string' ? element.className.trim().split(/\s+/).filter(Boolean) : [];
    const classPart = (name) => W.CSS && W.CSS.escape ? '.' + W.CSS.escape(name) : '[class~=' + cssQuote(name) + ']';
    for (const count of Array.from(new Set([Math.min(2, classes.length), Math.min(4, classes.length), classes.length]))) {
      if (!count) continue;
      const candidate = tag + classes.slice(0, count).map(classPart).join('');
      if (resolves(candidate)) return candidate;
    }
    if (resolves(tag)) return tag;
    const parts = [];
    let node = element;
    while (node && node.nodeType === 1) {
      let part = node.tagName.toLowerCase();
      if (node.id) part = '[id=' + cssQuote(node.id) + ']';
      else if (node.parentElement) {
        const peers = Array.from(node.parentElement.children || []).filter((peer) => peer.tagName === node.tagName);
        if (peers.length > 1) part += ':nth-of-type(' + (peers.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      const candidate = parts.join(' > ');
      if (resolves(candidate)) return candidate;
      if (node.id) break;
      node = node.parentElement;
    }
    return parts.join(' > ');
  };
  const record = (name, value, where) => {
    if (!value || /^(none|normal|auto|rgba\(0, 0, 0, 0\))$/.test(value)) return;
    const current = maps[name].get(value) || { count: 0, where: [] };
    current.count += 1;
    if (where && current.where.length < 3 && !current.where.includes(where)) current.where.push(where);
    maps[name].set(value, current);
  };
  const visible = Array.from(D.body.querySelectorAll('*')).filter((element) => {
    if (/^(SCRIPT|STYLE|META|LINK|NOSCRIPT|TEMPLATE|SVG|PATH|G|DEFS)$/i.test(element.tagName)) return false;
    const rect = element.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  });
  if (visible.length > config.maxElements) out.notes.push('sampled ' + config.maxElements + ' of ' + visible.length + ' visible elements');
  for (const element of visible.slice(0, config.maxElements)) {
    let style;
    try { style = getComputedStyle(element); } catch (_) { continue; }
    const selector = selectorFor(element);
    const hasText = /^(H1|H2|H3|H4|H5|H6|P|A|SPAN|LI|BUTTON|LABEL|SMALL|STRONG|EM|BLOCKQUOTE|FIGCAPTION|TD|TH|DT|DD)$/.test(element.tagName) && element.textContent.trim();
    if (hasText) {
      record('colors', style.color, 'text ' + selector);
      record('fonts', style.fontFamily + ' / ' + style.fontWeight, selector);
      record('typeScale', style.fontSize + ' / ' + style.lineHeight + ' / ' + style.fontWeight, selector);
      record('lineHeights', style.lineHeight, selector);
      record('letterSpacing', style.letterSpacing, selector);
    }
    record('colors', style.backgroundColor, 'background ' + selector);
    if (style.borderTopWidth !== '0px') record('colors', style.borderTopColor, 'border ' + selector);
    if (/gradient/i.test(style.backgroundImage || '')) record('gradients', style.backgroundImage, selector);
    for (const property of ['paddingTop', 'paddingBottom', 'paddingLeft', 'paddingRight', 'marginTop', 'marginBottom', 'rowGap', 'columnGap']) {
      const value = style[property];
      if (value && value !== '0px' && value !== 'normal' && !value.startsWith('-')) record('spacing', value, property + ' ' + selector);
    }
    record('radii', style.borderTopLeftRadius, selector);
    record('shadows', style.boxShadow, selector);
    record('filters', style.filter, selector);
    if (style.backdropFilter && style.backdropFilter !== 'none') record('filters', 'backdrop:' + style.backdropFilter, selector);
    record('blendModes', style.mixBlendMode, selector);
    if (style.zIndex !== 'auto' && /^(fixed|sticky|absolute|relative)$/.test(style.position)) record('zIndex', style.zIndex + ' (' + style.position + ')', selector);
    if ((style.maxWidth || '').endsWith('px')) record('maxWidths', style.maxWidth, selector);
  }
  try {
    const body = getComputedStyle(D.body);
    out.body = { fontFamily: body.fontFamily, fontSize: body.fontSize, lineHeight: body.lineHeight, color: body.color, background: body.backgroundColor, letterSpacing: body.letterSpacing };
    for (const tag of ['h1', 'h2', 'h3', 'h4', 'p']) {
      const element = D.querySelector(tag);
      if (!element) continue;
      const style = getComputedStyle(element);
      out.headings[tag] = { fontFamily: style.fontFamily, fontSize: style.fontSize, fontWeight: style.fontWeight, lineHeight: style.lineHeight, letterSpacing: style.letterSpacing, textTransform: style.textTransform, color: style.color, marginBottom: style.marginBottom };
    }
    const signatures = new Set();
    for (const element of Array.from(D.querySelectorAll('button, a[class*=btn], a[class*=button], [role=button], input[type=submit]')).slice(0, 60)) {
      const style = getComputedStyle(element);
      const signature = [style.backgroundColor, style.color, style.borderRadius, style.padding, style.fontSize, style.fontWeight].join('|');
      if (signatures.has(signature)) continue;
      signatures.add(signature);
      out.buttons.push({ example: selectorFor(element), text: element.textContent.trim().slice(0, 30), background: style.backgroundColor, color: style.color, border: style.borderTopWidth + ' ' + style.borderTopStyle + ' ' + style.borderTopColor, radius: style.borderRadius, padding: style.padding, fontSize: style.fontSize, fontWeight: style.fontWeight, letterSpacing: style.letterSpacing, textTransform: style.textTransform, shadow: style.boxShadow, transition: style.transitionProperty + ' ' + style.transitionDuration + ' ' + style.transitionTimingFunction });
      if (out.buttons.length >= 8) break;
    }
    const link = D.querySelector('p a, li a, nav a');
    if (link) {
      const style = getComputedStyle(link);
      out.links = { color: style.color, decoration: style.textDecorationLine, weight: style.fontWeight };
    }
  } catch (_) {}
  try {
    const rootStyle = getComputedStyle(D.documentElement);
    for (const sheet of Array.from(D.styleSheets)) {
      let rules;
      try { rules = sheet.cssRules; } catch (_) { out.notes.push('unreadable stylesheet: ' + (sheet.href || 'inline')); continue; }
      const visit = (list) => {
        for (const rule of Array.from(list || [])) {
          if (typeof CSSRule !== 'undefined' && rule.type === CSSRule.FONT_FACE_RULE) {
            out.fontFaces.push({ family: rule.style.getPropertyValue('font-family').replace(/["']/g, ''), weight: rule.style.getPropertyValue('font-weight'), style: rule.style.getPropertyValue('font-style'), display: rule.style.getPropertyValue('font-display'), src: rule.style.getPropertyValue('src').slice(0, 400), sheet: sheet.href || 'inline' });
          }
          const condition = rule.conditionText || (rule.media && rule.media.mediaText) || '';
          out.breakpoints.push(...(condition.match(/\d+(?:\.\d+)?(?:px|em|rem)/g) || []));
          if (rule.style && /^(?::root|html|body)$/.test(rule.selectorText || '')) {
            for (const property of Array.from(rule.style)) if (property.startsWith('--')) out.customProps[property] = rootStyle.getPropertyValue(property).trim();
          }
          if (rule.cssRules) visit(rule.cssRules);
        }
      };
      visit(rules);
    }
  } catch (error) { out.notes.push('stylesheet scan failed: ' + error.message); }
  out.breakpoints = Array.from(new Set(out.breakpoints)).sort((left, right) => parseFloat(left) - parseFloat(right));
  if (D.fonts) {
    out.loadedFonts = [];
    D.fonts.forEach((font) => { if (font.status === 'loaded') out.loadedFonts.push(font.family.replace(/["']/g, '') + ' ' + font.weight + ' ' + font.style); });
    out.loadedFonts = Array.from(new Set(out.loadedFonts));
  }
  out.fontLinks = Array.from(D.querySelectorAll('link[href*="fonts.googleapis"], link[href*="typekit"], link[href*="fonts.bunny"], link[as=font]')).map((link) => link.href);
  // Repeated blocks share their classes; the first match would then be measured for all of them.
  const exactSelector = (element) => {
    const selector = selectorFor(element);
    if (D.querySelector(selector) === element) return selector;
    const path = [];
    for (let node = element; node && node.tagName; node = node.parentElement) {
      const peers = node.parentElement ? Array.from(node.parentElement.children).filter((peer) => peer.tagName === node.tagName) : [];
      path.unshift(node.tagName.toLowerCase() + (peers.length > 1 ? ':nth-of-type(' + (peers.indexOf(node) + 1) + ')' : ''));
    }
    return path.join(' > ');
  };
  const tall = (element) => element.getBoundingClientRect().height > 120;
  const pageHeight = D.documentElement.scrollHeight;
  // Builders such as Webflow use plain div blocks, so names alone can miss most of a page.
  const sectionElements = () => {
    const named = Array.from(D.querySelectorAll('main > *, body > section, section, [class*=section], footer')).filter((element) => tall(element) && !(element.tagName === 'FOOTER' && element.closest('article')));
    if (pageHeight <= W.innerHeight * 1.5) return named;
    let end = 0;
    let covered = 0;
    named.map((element) => element.getBoundingClientRect()).map((rect) => [rect.top + W.scrollY, rect.top + W.scrollY + rect.height])
      .sort((left, right) => left[0] - right[0]).forEach(([top, bottom]) => {
        covered += Math.max(0, bottom - Math.max(top, end));
        end = Math.max(end, bottom);
      });
    if (covered >= pageHeight / 2) return named;
    let blocks = [D.body];
    for (let depth = 0; depth < 8; depth += 1) {
      const wrapper = blocks.find((element) => element.getBoundingClientRect().height >= pageHeight * 0.8);
      if (!wrapper) break;
      const inner = Array.from(wrapper.children).filter((element) => tall(element) && !/^(fixed|absolute)$/.test(getComputedStyle(element).position));
      if (!inner.length) break;
      blocks = blocks.flatMap((element) => element === wrapper ? inner : [element]);
    }
    const added = blocks.filter((element) => element !== D.body && !named.some((section) => section === element || section.contains(element)));
    return named.concat(added).sort((left, right) => left.getBoundingClientRect().top - right.getBoundingClientRect().top);
  };
  try {
    out.page = {
      scrollHeight: pageHeight,
      sections: sectionElements().slice(0, 40).map((section) => {
        const rect = section.getBoundingClientRect();
        return { selector: exactSelector(section), top: Math.round(rect.top + W.scrollY), height: Math.round(rect.height), background: getComputedStyle(section).backgroundColor };
      }),
      fixed: Array.from(D.querySelectorAll('*')).filter((element) => /^(fixed|sticky)$/.test(getComputedStyle(element).position)).slice(0, 20).map((element) => {
        const rect = element.getBoundingClientRect();
        const style = getComputedStyle(element);
        return { selector: selectorFor(element), position: style.position, rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)], z: style.zIndex };
      }),
    };
  } catch (_) { out.page = { scrollHeight: 0, sections: [], fixed: [] }; }
  for (const name of names) {
    out[name] = Array.from(maps[name], ([value, data]) => ({ value, count: data.count, where: data.where }))
      .filter((row) => row.count >= config.minCount)
      .sort((left, right) => right.count - left.count || left.value.localeCompare(right.value))
      .slice(0, 40);
  }
  return out;
}

if (typeof module !== 'undefined' && module.exports) module.exports = { tokensProbe };
